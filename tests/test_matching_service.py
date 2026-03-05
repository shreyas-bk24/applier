from __future__ import annotations

from typing import Any, Dict, List, Optional

import pytest
from sqlalchemy import select

from app.models import Job, JobMatch, JobMatchStatus, Profile, User
from app.services import match_cache, matching_service


class _FakeLLMClient:
    def __init__(self, *, score: Any = 75, explanation: Any = "Good fit", missing: Any = None):
        self._score = score
        self._explanation = explanation
        self._missing = missing if missing is not None else ["docker"]

    async def score_job_match(
        self,
        *,
        profile_summary: Dict[str, Any],
        profile_resume_text: str,
        job_title: str,
        job_company: str,
        job_description: str,
    ) -> Dict[str, Any]:
        return {
            "match_score": self._score,
            "explanation": self._explanation,
            "missing_points": self._missing,
        }


@pytest.mark.asyncio
async def test_score_job_for_user_creates_match(db_session, monkeypatch):
    # Set up fixtures: user, profile, job.
    user = User(telegram_user_id=123)
    profile = Profile(
        user=user,
        raw_resume_text="Python developer.",
        parsed_data={"skills": ["python"]},
    )
    job = Job(
        external_id="ext-1",
        source="in_memory_demo",
        title="Backend Engineer",
        company="Example Co",
        location="Remote",
        is_remote=True,
        salary=None,
        url="https://example.com/job",
        raw_description="Work with Python services.",
    )
    db_session.add_all([user, profile, job])
    await db_session.commit()

    # Ensure cache is empty and llm_client is deterministic.
    monkeypatch.setattr(matching_service, "llm_client", _FakeLLMClient())
    monkeypatch.setattr(match_cache, "get_match_cache_entry", lambda *_args, **_kw: None)
    monkeypatch.setattr(match_cache, "upsert_match_cache_entry", lambda *_args, **_kw: None)

    match = await matching_service.score_job_for_user(
        db_session,
        user_id=user.id,
        job_id=job.id,
    )

    assert match.user_id == user.id
    assert match.job_id == job.id
    assert match.status == JobMatchStatus.PENDING
    assert 0.0 <= match.match_score <= 100.0
    assert isinstance(match.explanation, str)
    assert isinstance(match.missing_points, list)


@pytest.mark.asyncio
async def test_score_job_for_user_updates_existing_match(db_session, monkeypatch):
    user = User(telegram_user_id=1)
    profile = Profile(
        user=user,
        raw_resume_text="Python dev",
        parsed_data={"skills": ["python"]},
    )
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
    match = JobMatch(
        user=user,
        job=job,
        match_score=10.0,
        explanation="Old",
        missing_points=["old"],
        status=JobMatchStatus.USER_REJECTED,
    )
    db_session.add_all([user, profile, job, match])
    await db_session.commit()

    monkeypatch.setattr(matching_service, "llm_client", _FakeLLMClient(score=85, explanation="Updated", missing=["kubernetes"]))
    monkeypatch.setattr(match_cache, "get_match_cache_entry", lambda *_args, **_kw: None)
    monkeypatch.setattr(match_cache, "upsert_match_cache_entry", lambda *_args, **_kw: None)

    updated = await matching_service.score_job_for_user(
        db_session,
        user_id=user.id,
        job_id=job.id,
    )

    assert updated.id == match.id
    assert updated.match_score == pytest.approx(85.0)
    assert updated.status == JobMatchStatus.PENDING
    assert "Updated" in updated.explanation


@pytest.mark.asyncio
async def test_compute_match_uses_cache_and_handles_bad_types(db_session, monkeypatch):
    user = User(telegram_user_id=1)
    profile = Profile(
        user=user,
        raw_resume_text="Developer",
        parsed_data={"skills": ["python"]},
    )
    job = Job(
        external_id="ext-1",
        source="in_memory_demo",
        title="Backend Engineer",
        company="Example Co",
        location="Remote",
        is_remote=True,
        salary=None,
        url="https://example.com/job",
        raw_description="Python services.",
    )
    db_session.add_all([user, profile, job])
    await db_session.commit()

    # Cache entry with odd types to exercise normalization and fallbacks.
    cache_entry = {
        "llm_score": "not-a-number",
        "llm_explanation": None,
        "llm_missing_points": "python",
    }

    monkeypatch.setattr(
        match_cache,
        "get_match_cache_entry",
        lambda _uid, _jid: cache_entry,
    )
    monkeypatch.setattr(
        match_cache,
        "upsert_match_cache_entry",
        lambda *_args, **_kw: None,
    )
    # llm_client should not be called when cache entry is present.
    async def _fail_score_job_match(**_kwargs):
        raise AssertionError("llm_client.score_job_match should not be called when cache has required fields")

    monkeypatch.setattr(matching_service, "llm_client", type("X", (), {"score_job_match": _fail_score_job_match})())

    match = await matching_service.score_job_for_user(
        db_session,
        user_id=user.id,
        job_id=job.id,
    )

    # Score should fall back to keyword score (non-zero) and explanation to a default string.
    assert 0.0 <= match.match_score <= 100.0
    assert isinstance(match.explanation, str) and match.explanation
    assert isinstance(match.missing_points, list)


@pytest.mark.asyncio
async def test_score_job_for_user_raises_on_missing_entities(db_session):
    with pytest.raises(ValueError):
        await matching_service.score_job_for_user(
            db_session,
            user_id=999,
            job_id=1,
        )

