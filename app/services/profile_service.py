from __future__ import annotations

from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..llm.client import llm_client
from ..models import Profile, User


async def ingest_resume_and_create_or_update_profile(
    session: AsyncSession,
    *,
    telegram_user_id: int,
    telegram_username: Optional[str],
    timezone: Optional[str],
    resume_text: str,
) -> Profile:
    """
    Core workflow for resume ingestion:
    - find or create the User by telegram_user_id
    - call LLM-backed extractor to get structured profile data
    - compute/refresh an embedding for the resume text
    - create or update the Profile row
    """
    if not resume_text.strip():
        raise ValueError("resume_text must not be empty")

    result = await session.execute(
        select(User).where(User.telegram_user_id == telegram_user_id)
    )
    user: Optional[User] = result.scalar_one_or_none()

    if user is None:
        user = User(
            telegram_user_id=telegram_user_id,
            telegram_username=telegram_username,
            timezone=timezone,
        )
        session.add(user)
        await session.flush()
    else:
        # Keep username/timezone reasonably up to date when provided.
        if telegram_username is not None:
            user.telegram_username = telegram_username
        if timezone is not None:
            user.timezone = timezone

    structured: Dict[str, Any] = await llm_client.extract_profile(resume_text)
    embedding = await llm_client.embed_text(resume_text)

    # Avoid relationship-based lazy loading with AsyncSession to prevent
    # greenlet-related issues; load Profile explicitly instead.
    profile_result = await session.execute(
        select(Profile).where(Profile.user_id == user.id)
    )
    profile: Optional[Profile] = profile_result.scalar_one_or_none()
    if profile is None:
        profile = Profile(
            user_id=user.id,
            raw_resume_text=resume_text,
            parsed_data=structured,
            embedding=embedding,
        )
        preferred_locations = _safe_list(structured.get("preferred_locations"))
        preferred_titles = _safe_list(structured.get("preferred_titles"))
        salary_expectation = structured.get("salary_expectation")

        profile.preferred_locations = preferred_locations or None
        profile.preferred_titles = preferred_titles or None
        profile.salary_expectation = (
            str(salary_expectation) if salary_expectation is not None else None
        )

        session.add(profile)
    else:
        profile.raw_resume_text = resume_text
        profile.parsed_data = structured
        profile.embedding = embedding

        preferred_locations = _safe_list(structured.get("preferred_locations"))
        preferred_titles = _safe_list(structured.get("preferred_titles"))
        salary_expectation = structured.get("salary_expectation")

        profile.preferred_locations = preferred_locations or None
        profile.preferred_titles = preferred_titles or None
        profile.salary_expectation = (
            str(salary_expectation) if salary_expectation is not None else None
        )

    await session.commit()
    await session.refresh(profile)

    return profile


def _safe_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v) for v in value]
    return [str(value)]

