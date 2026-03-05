from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ...db import get_session
from ...models import Profile
from ...services.profile_service import ingest_resume_and_create_or_update_profile

router = APIRouter(prefix="/profiles", tags=["profiles"])


class ProfileResponse(BaseModel):
    id: int
    user_id: int
    parsed_data: Dict[str, Any]
    preferred_locations: Optional[list[str]] = None
    preferred_titles: Optional[list[str]] = None
    salary_expectation: Optional[str] = None

    class Config:
        from_attributes = True


def _serialize_profile(profile: Profile) -> ProfileResponse:
    return ProfileResponse(
        id=profile.id,
        user_id=profile.user_id,
        parsed_data=profile.parsed_data,
        preferred_locations=profile.preferred_locations or None,
        preferred_titles=profile.preferred_titles or None,
        salary_expectation=profile.salary_expectation,
    )


@router.post(
    "/resume",
    response_model=ProfileResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Ingest a resume and create/update the user's profile.",
)
async def ingest_resume(
    telegram_user_id: int = Form(..., description="Telegram user id for this profile"),
    telegram_username: Optional[str] = Form(
        None, description="Telegram username (for convenience)"
    ),
    timezone: Optional[str] = Form(None, description="User timezone, e.g. 'Asia/Kolkata'"),
    resume_text: Optional[str] = Form(
        None,
        description="Plain-text resume content. If provided together with a file, text takes precedence.",
    ),
    resume_file: Optional[UploadFile] = File(
        None, description="Optional resume file (e.g. PDF or DOCX) whose text has been pre-extracted."
    ),
    session: AsyncSession = Depends(get_session),
) -> ProfileResponse:
    """
    MVP resume ingestion endpoint.

    For now, this endpoint accepts either:
    - `resume_text` as raw text, or
    - a `resume_file` whose text the caller has already extracted (MVP does not parse PDFs).
    """
    text: Optional[str] = None
    if resume_text and resume_text.strip():
        text = resume_text
    elif resume_file is not None:
        content = await resume_file.read()
        decoded = content.decode("utf-8", errors="ignore")
        if decoded.strip():
            text = decoded

    if not text or not text.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Either non-empty resume_text or a non-empty resume_file must be provided.",
        )

    try:
        profile = await ingest_resume_and_create_or_update_profile(
            session,
            telegram_user_id=telegram_user_id,
            telegram_username=telegram_username,
            timezone=timezone,
            resume_text=text,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    return _serialize_profile(profile)

