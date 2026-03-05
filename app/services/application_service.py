from __future__ import annotations

import asyncio
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Application, ApplicationStatus


async def run_application_workflow(
    session: AsyncSession,
    *,
    application_id: int,
) -> Application:
    """
    Core application coordinator.

    For the MVP, this implements two concrete flows (API-style and browser-style)
    for the in-memory demo job sources. Other sources will currently fail with a
    clear error message.
    """
    application = await session.get(Application, application_id)
    if application is None:
        raise ValueError(f"Application {application_id} does not exist")

    # Ensure related entities are loaded for routing decisions.
    await session.refresh(application, attribute_names=["job", "user"])

    job = application.job
    user = application.user
    if job is None or user is None:
        raise ValueError("Application is missing associated job or user")

    method = (application.method or "api").lower()

    try:
        if job.source in {"in_memory_demo", "in_memory_india"}:
            if method == "api":
                external_id = await _apply_in_memory_via_api(application)
            elif method == "browser":
                external_id = await _apply_in_memory_via_browser(application)
            else:
                raise NotImplementedError(
                    f"Application method '{application.method}' is not supported for source '{job.source}'."
                )
        else:
            raise NotImplementedError(
                f"No automated application workflow implemented for source '{job.source}'."
            )
    except Exception as exc:
        application.status = ApplicationStatus.FAILED
        application.error_message = str(exc)
    else:
        application.status = ApplicationStatus.SUCCEEDED
        application.external_application_id = external_id
        application.error_message = None

    await session.commit()
    await session.refresh(application)
    return application


async def _apply_in_memory_via_api(application: Application) -> Optional[str]:
    """
    Simulated API-based application flow for in-memory demo job sources.

    In a real implementation, this would make HTTP requests to a job board API,
    constructing payloads from the user's profile and the job data, and then
    parse the resulting application id / URL.
    """
    # Simulate some I/O latency to better resemble an API call.
    await asyncio.sleep(0)

    job = application.job
    if job is None:
        return None

    external_id = job.external_id or f"{job.source}-{job.id}"
    return f"{job.source}-api-{external_id}"


async def _apply_in_memory_via_browser(application: Application) -> Optional[str]:
    """
    Simulated browser-automation application flow for in-memory demo job sources.

    In a real implementation, this would drive a headless browser (e.g. Playwright)
    to open the job URL, fill out forms, upload the resume, and submit the
    application, returning any external confirmation id when available.
    """
    # Simulate some I/O / browser automation latency.
    await asyncio.sleep(0)

    job = application.job
    if job is None:
        return None

    external_id = job.external_id or f"{job.source}-{job.id}"
    return f"{job.source}-browser-{external_id}"

