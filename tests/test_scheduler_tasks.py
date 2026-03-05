from __future__ import annotations

import pytest
from sqlalchemy import select

from app.models import Job
from app.scheduler import tasks
from app.services.job_sources.base import JobListing, JobSearchFilters


class _FakeJobSource:
    def __init__(self, name: str, listings: list[JobListing]):
        self.name = name
        self._listings = listings

    async def search_jobs(self, filters: JobSearchFilters) -> list[JobListing]:
        # Ignore filters for this simple test; just return our seed listings.
        return list(self._listings)


@pytest.mark.asyncio
async def test_run_single_search_cycle_inserts_jobs(monkeypatch, async_engine):
    # Patch AsyncSessionLocal used inside scheduler tasks to point to the test engine.
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    async_session = async_sessionmaker(
        async_engine,
        expire_on_commit=False,
        class_=AsyncSession,
    )

    monkeypatch.setattr(tasks, "AsyncSessionLocal", async_session)

    # Construct a couple of fake listings.
    listing1 = JobListing(
        external_id="demo-1",
        source="fake_source",
        title="Backend Engineer",
        company="Example Co",
        location="Remote",
        is_remote=True,
        salary=None,
        url="https://example.com/job1",
        raw_description="Python backend role.",
    )
    listing2 = JobListing(
        external_id="demo-2",
        source="fake_source",
        title="Platform Engineer",
        company="Example Co",
        location="Remote",
        is_remote=True,
        salary=None,
        url="https://example.com/job2",
        raw_description="Kubernetes and cloud.",
    )

    # Patch the in-memory sources to use our fake ones.
    monkeypatch.setattr(
        tasks,
        "InMemoryJobSource",
        lambda: _FakeJobSource("source1", [listing1]),
    )
    monkeypatch.setattr(
        tasks,
        "InMemoryIndiaOnlyJobSource",
        lambda: _FakeJobSource("source2", [listing2]),
    )

    # Ensure scheduler is enabled.
    monkeypatch.setattr(tasks.settings, "scheduler_enabled", True)
    monkeypatch.setattr(tasks.settings, "scheduler_search_interval_seconds", 60)

    # Run a single search cycle.
    await tasks._run_single_search_cycle()

    # Validate jobs were inserted.
    async with async_session() as session:
        result = await session.execute(select(Job))
        jobs = result.scalars().all()

    assert {job.external_id for job in jobs} == {"demo-1", "demo-2"}
    state = tasks.get_scheduler_state()
    assert state.searches_run >= 1
    assert state.last_search_new_jobs == 2
    assert state.last_search_error is None


@pytest.mark.asyncio
async def test_run_single_search_cycle_noop_when_disabled(monkeypatch, async_engine):
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    async_session = async_sessionmaker(
        async_engine,
        expire_on_commit=False,
        class_=AsyncSession,
    )

    monkeypatch.setattr(tasks, "AsyncSessionLocal", async_session)
    monkeypatch.setattr(tasks.settings, "scheduler_enabled", False)

    # Should return quickly without touching DB.
    previous_runs = tasks.get_scheduler_state().searches_run
    await tasks._run_single_search_cycle()
    assert tasks.get_scheduler_state().searches_run == previous_runs

