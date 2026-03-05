from __future__ import annotations

import pytest
from sqlalchemy import select

from app.models import Profile, User
from app.services import profile_service


class _FakeLLMClient:
    async def extract_profile(self, resume_text: str):
        return {
            "preferred_locations": ["Remote", "India"],
            "preferred_titles": ["Backend Engineer"],
            "salary_expectation": "100",
        }

    async def embed_text(self, resume_text: str):
        return [0.1] * 8


@pytest.mark.asyncio
async def test_ingest_resume_creates_user_and_profile(db_session, monkeypatch):
    monkeypatch.setattr(profile_service, "llm_client", _FakeLLMClient())

    profile = await profile_service.ingest_resume_and_create_or_update_profile(
        db_session,
        telegram_user_id=123,
        telegram_username="jane_doe",
        timezone="Asia/Kolkata",
        resume_text="Jane Doe\nBackend engineer experienced with Python.",
    )

    assert profile.id is not None
    assert profile.user_id is not None
    assert profile.preferred_locations == ["Remote", "India"]
    assert profile.preferred_titles == ["Backend Engineer"]
    assert profile.salary_expectation == "100"

    # User should exist and be linked.
    result = await db_session.execute(
        select(User).where(User.telegram_user_id == 123)
    )
    user = result.scalar_one()
    assert user.profile is not None


@pytest.mark.asyncio
async def test_ingest_resume_updates_existing_profile(db_session, monkeypatch):
    monkeypatch.setattr(profile_service, "llm_client", _FakeLLMClient())

    # First ingestion creates user/profile.
    first_profile = await profile_service.ingest_resume_and_create_or_update_profile(
        db_session,
        telegram_user_id=456,
        telegram_username="john_doe",
        timezone=None,
        resume_text="Initial resume text.",
    )

    # Second ingestion should update in-place, not create a new profile.
    second_profile = await profile_service.ingest_resume_and_create_or_update_profile(
        db_session,
        telegram_user_id=456,
        telegram_username="johnny",
        timezone="UTC",
        resume_text="Updated resume text.",
    )

    assert second_profile.id == first_profile.id
    assert second_profile.raw_resume_text == "Updated resume text."
    assert second_profile.user.telegram_username == "johnny"
    assert second_profile.user.timezone == "UTC"


@pytest.mark.asyncio
async def test_ingest_resume_rejects_empty_text(db_session):
    with pytest.raises(ValueError):
        await profile_service.ingest_resume_and_create_or_update_profile(
            db_session,
            telegram_user_id=999,
            telegram_username=None,
            timezone=None,
            resume_text="   ",
        )

