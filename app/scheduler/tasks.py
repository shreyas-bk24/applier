from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..db import AsyncSessionLocal
from ..models import Job
from ..services.job_sources.base import JobListing, JobSearchFilters
from ..services.job_sources.in_memory import (
    InMemoryIndiaOnlyJobSource,
    InMemoryJobSource,
)


@dataclass
class SchedulerState:
    """
    In-memory snapshot of the scheduler's recent activity.

    This is intentionally lightweight and resettable on process restart. It is
    used only for basic observability via the /metrics endpoint.
    """

    enabled: bool = False
    interval_seconds: int = 0

    searches_run: int = 0
    last_search_started_at: datetime | None = None
    last_search_finished_at: datetime | None = None
    last_search_new_jobs: int = 0
    last_search_error: str | None = None

    sources: List[str] = field(default_factory=list)


_scheduler_state = SchedulerState()


def get_scheduler_state() -> SchedulerState:
    return _scheduler_state


async def _run_single_search_cycle() -> None:
    """
    Perform a single end-to-end search cycle across configured job sources.

    For the MVP, this uses only the in-memory sources. As real sources are
    added, this function can be extended to include them.
    """
    if not settings.scheduler_enabled:
        return

    sources = [InMemoryJobSource(), InMemoryIndiaOnlyJobSource()]
    _scheduler_state.sources = [s.name for s in sources]

    _scheduler_state.searches_run += 1
    _scheduler_state.last_search_started_at = datetime.now(timezone.utc)
    _scheduler_state.last_search_error = None
    _scheduler_state.last_search_new_jobs = 0

    filters = JobSearchFilters(
        text_query=None,
        regions=None,
        remote_only=True,
        limit=50,
    )

    new_jobs = 0

    async with AsyncSessionLocal() as session:
        for source in sources:
            try:
                listings = await source.search_jobs(filters)
            except Exception as exc:  # noqa: BLE001
                _scheduler_state.last_search_error = (
                    f"Error searching source {source.name}: {exc!r}"
                )
                continue

            for listing in listings:
                created = await _upsert_job_from_listing(session, listing)
                if created:
                    new_jobs += 1

        await session.commit()

    _scheduler_state.last_search_new_jobs = new_jobs
    _scheduler_state.last_search_finished_at = datetime.now(timezone.utc)


async def _upsert_job_from_listing(
    session: AsyncSession,
    listing: JobListing,
) -> bool:
    """
    Insert a new Job row for the given listing if it does not already exist.

    Returns True when a new row was created, False when an existing row was
    found (and left unchanged for the MVP).
    """
    # Prefer (external_id, source) for identity where available, with URL as a
    # fallback when no external_id is present.
    stmt: Select[Job] = select(Job).where(
        Job.source == listing.source,
        Job.external_id == listing.external_id,
    )
    result = await session.execute(stmt)
    existing = result.scalar_one_or_none()

    if existing is not None:
        return False

    job = Job(
        external_id=listing.external_id,
        source=listing.source,
        title=listing.title,
        company=listing.company,
        location=listing.location,
        is_remote=listing.is_remote,
        salary=listing.salary,
        url=listing.url,
        raw_description=listing.raw_description,
        posted_at=listing.posted_at,
    )
    session.add(job)
    return True


async def scheduler_loop(stop_event: asyncio.Event) -> None:
    """
    Long-running scheduler loop.

    This runs a search cycle, then waits for the configured interval or until
    the stop_event is set. It is designed to be started once at application
    startup and stopped during shutdown.
    """
    _scheduler_state.enabled = settings.scheduler_enabled
    _scheduler_state.interval_seconds = settings.scheduler_search_interval_seconds

    if not settings.scheduler_enabled:
        return

    interval = max(60, int(settings.scheduler_search_interval_seconds))

    while not stop_event.is_set():
        try:
            await _run_single_search_cycle()
        except Exception as exc:  # noqa: BLE001
            _scheduler_state.last_search_error = f"Scheduler loop error: {exc!r}"

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
        except asyncio.TimeoutError:
            # Normal path: timeout elapsed, loop again.
            continue

