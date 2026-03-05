from contextlib import asynccontextmanager
import asyncio

from fastapi import Depends, FastAPI
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from .config import settings
from .db import Base, engine, get_session
from .api.routes.profile import router as profile_router
from .api.routes.telegram import router as telegram_router
from .api.routes.applications import router as applications_router
from .models import Application, ApplicationStatus, Job, JobMatch, JobMatchStatus
from .scheduler.tasks import get_scheduler_state, scheduler_loop


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Ensure database tables exist on startup for MVP
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Start background scheduler loop
    stop_event = asyncio.Event()
    scheduler_task = asyncio.create_task(scheduler_loop(stop_event))

    try:
        yield
    finally:
        # Signal the scheduler to stop and wait for it to exit gracefully.
        stop_event.set()
        await scheduler_task


app = FastAPI(title=settings.app_name, lifespan=lifespan)


@app.get("/health", tags=["system"])
async def health(session: AsyncSession = Depends(get_session)):
    # Simple query to ensure DB connectivity
    await session.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.get("/metrics", tags=["system"])
async def metrics(session: AsyncSession = Depends(get_session)):
    """
    Lightweight JSON metrics endpoint for basic observability.

    This is intentionally minimal and tailored for quick inspection or simple
    dashboards, not for full Prometheus scraping.
    """
    jobs_total = (
        await session.execute(select(func.count()).select_from(Job))
    ).scalar_one()

    matches_total = (
        await session.execute(select(func.count()).select_from(JobMatch))
    ).scalar_one()
    matches_by_status = {}
    for status in [
        JobMatchStatus.PENDING,
        JobMatchStatus.USER_REJECTED,
        JobMatchStatus.USER_APPROVED,
        JobMatchStatus.APPLIED,
        JobMatchStatus.FAILED,
    ]:
        count = (
            await session.execute(
                select(func.count()).select_from(JobMatch).where(
                    JobMatch.status == status
                )
            )
        ).scalar_one()
        matches_by_status[status] = count

    applications_total = (
        await session.execute(select(func.count()).select_from(Application))
    ).scalar_one()
    applications_by_status = {}
    for status in [
        ApplicationStatus.PENDING,
        ApplicationStatus.SUCCEEDED,
        ApplicationStatus.FAILED,
    ]:
        count = (
            await session.execute(
                select(func.count()).select_from(Application).where(
                    Application.status == status
                )
            )
        ).scalar_one()
        applications_by_status[status] = count

    scheduler_state = get_scheduler_state()

    return {
        "app": {
            "name": settings.app_name,
            "environment": settings.environment,
        },
        "db": {
            "jobs_total": jobs_total,
            "job_matches_total": matches_total,
            "job_matches_by_status": matches_by_status,
            "applications_total": applications_total,
            "applications_by_status": applications_by_status,
        },
        "scheduler": {
            "enabled": scheduler_state.enabled,
            "interval_seconds": scheduler_state.interval_seconds,
            "searches_run": scheduler_state.searches_run,
            "last_search_started_at": (
                scheduler_state.last_search_started_at.isoformat()
                if scheduler_state.last_search_started_at
                else None
            ),
            "last_search_finished_at": (
                scheduler_state.last_search_finished_at.isoformat()
                if scheduler_state.last_search_finished_at
                else None
            ),
            "last_search_new_jobs": scheduler_state.last_search_new_jobs,
            "last_search_error": scheduler_state.last_search_error,
            "sources": scheduler_state.sources,
        },
    }


@app.get("/", tags=["system"])
async def root():
    return {
        "name": settings.app_name,
        "environment": settings.environment,
    }


app.include_router(profile_router, prefix="/api")
app.include_router(telegram_router, prefix="/api")
app.include_router(applications_router, prefix="/api")

