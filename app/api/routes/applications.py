from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ...db import get_session
from ...models import Application
from ...services.application_service import run_application_workflow


router = APIRouter(prefix="/applications", tags=["applications"])


class ApplicationResponse(BaseModel):
    id: int
    user_id: int
    job_id: int
    method: str
    status: str
    external_application_id: Optional[str] = None
    error_message: Optional[str] = None

    class Config:
        from_attributes = True


@router.post(
    "/{application_id}/run",
    response_model=ApplicationResponse,
    status_code=status.HTTP_200_OK,
    summary="Run the application workflow for an existing Application.",
)
async def run_application(
    application_id: int,
    session: AsyncSession = Depends(get_session),
) -> ApplicationResponse:
    """
    Trigger the application coordinator for a given Application row.

    This is primarily intended for internal/admin or worker-style usage where
    Applications may be created ahead of time and executed asynchronously.
    """
    application = await session.get(Application, application_id)
    if application is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Application {application_id} not found.",
        )

    try:
        application = await run_application_workflow(
            session,
            application_id=application.id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    return ApplicationResponse.model_validate(application)

