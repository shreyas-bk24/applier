from __future__ import annotations

import asyncio

import pytest

from app.models import Application, ApplicationStatus, Job, User
from app.services import application_service


@pytest.mark.asyncio
async def test_run_application_workflow_api_success(db_session):
    user = User(telegram_user_id=1)
    job = Job(
        external_id="ext-1",
        source="in_memory_demo",
        title="Backend Engineer",
        company="Example Co",
        location="Remote",
        is_remote=True,
        salary=None,
        url="https://example.com/job",
        raw_description="Work with Python.",
    )
    application = Application(
        user=user,
        job=job,
        method="api",
        status=ApplicationStatus.PENDING,
    )
    db_session.add_all([user, job, application])
    await db_session.commit()

    result = await application_service.run_application_workflow(
        db_session,
        application_id=application.id,
    )

    assert result.status == ApplicationStatus.SUCCEEDED
    assert result.external_application_id is not None
    assert "api" in result.external_application_id


@pytest.mark.asyncio
async def test_run_application_workflow_browser_success(db_session):
    user = User(telegram_user_id=1)
    job = Job(
        external_id="ext-1",
        source="in_memory_demo",
        title="Backend Engineer",
        company="Example Co",
        location="Remote",
        is_remote=True,
        salary=None,
        url="https://example.com/job",
        raw_description="Work with Python.",
    )
    application = Application(
        user=user,
        job=job,
        method="browser",
        status=ApplicationStatus.PENDING,
    )
    db_session.add_all([user, job, application])
    await db_session.commit()

    result = await application_service.run_application_workflow(
        db_session,
        application_id=application.id,
    )

    assert result.status == ApplicationStatus.SUCCEEDED
    assert result.external_application_id is not None
    assert "browser" in result.external_application_id


@pytest.mark.asyncio
async def test_run_application_workflow_unsupported_method_fails(db_session):
    user = User(telegram_user_id=1)
    job = Job(
        external_id="ext-1",
        source="in_memory_demo",
        title="Backend Engineer",
        company="Example Co",
        location="Remote",
        is_remote=True,
        salary=None,
        url="https://example.com/job",
        raw_description="Work with Python.",
    )
    application = Application(
        user=user,
        job=job,
        method="manual",  # unsupported for demo sources
        status=ApplicationStatus.PENDING,
    )
    db_session.add_all([user, job, application])
    await db_session.commit()

    result = await application_service.run_application_workflow(
        db_session,
        application_id=application.id,
    )

    assert result.status == ApplicationStatus.FAILED
    assert "not supported" in (result.error_message or "").lower()


@pytest.mark.asyncio
async def test_run_application_workflow_unsupported_source_fails(db_session):
    user = User(telegram_user_id=1)
    job = Job(
        external_id="ext-1",
        source="unknown_source",
        title="Backend Engineer",
        company="Example Co",
        location="Remote",
        is_remote=True,
        salary=None,
        url="https://example.com/job",
        raw_description="Work with Python.",
    )
    application = Application(
        user=user,
        job=job,
        method="api",
        status=ApplicationStatus.PENDING,
    )
    db_session.add_all([user, job, application])
    await db_session.commit()

    result = await application_service.run_application_workflow(
        db_session,
        application_id=application.id,
    )

    assert result.status == ApplicationStatus.FAILED
    assert "no automated application workflow" in (result.error_message or "").lower()


@pytest.mark.asyncio
async def test_run_application_workflow_missing_entities_raises(db_session):
    with pytest.raises(ValueError):
        await application_service.run_application_workflow(
            db_session,
            application_id=999,
        )


@pytest.mark.asyncio
async def test_run_application_workflow_captcha_like_failure(db_session, monkeypatch):
    """
    Simulate a browser-based application failing due to a captcha or similar barrier.
    The workflow should mark the application as FAILED and capture the error message.
    """

    async def _raise_captcha_error(application: Application):
        await asyncio.sleep(0)
        raise RuntimeError("Captcha detected on application form")

    monkeypatch.setattr(
        application_service,
        "_apply_in_memory_via_browser",
        _raise_captcha_error,
    )

    user = User(telegram_user_id=1)
    job = Job(
        external_id="ext-1",
        source="in_memory_demo",
        title="Backend Engineer",
        company="Example Co",
        location="Remote",
        is_remote=True,
        salary=None,
        url="https://example.com/job",
        raw_description="Work with Python.",
    )
    application = Application(
        user=user,
        job=job,
        method="browser",
        status=ApplicationStatus.PENDING,
    )
    db_session.add_all([user, job, application])
    await db_session.commit()

    result = await application_service.run_application_workflow(
        db_session,
        application_id=application.id,
    )

    assert result.status == ApplicationStatus.FAILED
    assert result.error_message is not None
    assert "captcha" in result.error_message.lower()

