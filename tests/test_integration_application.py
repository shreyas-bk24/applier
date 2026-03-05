from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app import db as db_module
from app import main as main_module
from app.models import (
    Application,
    ApplicationStatus,
    Job,
    JobMatch,
    JobMatchStatus,
    User,
)


@pytest.mark.asyncio
async def test_application_end_to_end_integration(tmp_path, monkeypatch):
    """
    Full integration test that wires the FastAPI app to a real async database,
    exercises the health and metrics endpoints, and verifies that persisted
    entities are correctly reflected in the observability surface.
    """

    # Create an isolated SQLite database for this test.
    db_path = tmp_path / "integration.db"
    test_engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_path}",
        echo=False,
        future=True,
    )
    TestSessionLocal = async_sessionmaker(
        test_engine,
        expire_on_commit=False,
        class_=AsyncSession,
    )

    # Patch the application to use the test engine and session factory.
    monkeypatch.setattr(db_module, "engine", test_engine)
    monkeypatch.setattr(db_module, "AsyncSessionLocal", TestSessionLocal)
    monkeypatch.setattr(main_module, "engine", test_engine)

    # Make the scheduler loop a no-op so the lifespan can run without
    # background side effects during this integration test.
    async def _noop_scheduler(stop_event):
        return

    monkeypatch.setattr(main_module, "scheduler_loop", _noop_scheduler)

    # Explicitly create tables up front; the FastAPI lifespan will also call
    # Base.metadata.create_all against the patched engine.
    async with test_engine.begin() as conn:
        await conn.run_sync(db_module.Base.metadata.create_all)

    # Seed a minimal slice of data that should be surfaced by /metrics.
    async with TestSessionLocal() as session:
        user = User(telegram_user_id=42)
        job = Job(
            external_id="ext-int-1",
            source="integration_source",
            title="Integration Test Engineer",
            company="Example Co",
            location="Remote",
            is_remote=True,
            salary=None,
            url="https://example.com/integration-job",
            raw_description="End-to-end integration test role.",
        )
        match = JobMatch(
            user=user,
            job=job,
            match_score=90.0,
            explanation="High match for integration testing.",
            missing_points=[],
            status=JobMatchStatus.PENDING,
        )
        application = Application(
            user=user,
            job=job,
            method="api",
            status=ApplicationStatus.SUCCEEDED,
            external_application_id="integration-api-1",
        )

        session.add_all([user, job, match, application])
        await session.commit()

    transport = ASGITransport(app=main_module.app)

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Health check should exercise real DB connectivity against the
        # patched async engine.
        health_resp = await client.get("/health")
        assert health_resp.status_code == 200
        assert health_resp.json() == {"status": "ok"}

        # Metrics should reflect the data we seeded above.
        metrics_resp = await client.get("/metrics")
        assert metrics_resp.status_code == 200
        metrics = metrics_resp.json()

        assert metrics["db"]["jobs_total"] == 1
        assert metrics["db"]["job_matches_total"] == 1
        assert metrics["db"]["applications_total"] == 1
        assert metrics["db"]["job_matches_by_status"][JobMatchStatus.PENDING] == 1
        assert (
            metrics["db"]["applications_by_status"][ApplicationStatus.SUCCEEDED] == 1
        )

        # Root endpoint should still expose the basic app identity.
        root_resp = await client.get("/")
        assert root_resp.status_code == 200
        root_data = root_resp.json()
        assert root_data.get("name")
        assert root_data.get("environment")

