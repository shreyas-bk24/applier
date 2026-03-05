from __future__ import annotations

from app.models import Job, Profile, User
from app.services.keyword_matcher import keyword_match_profile_job, _simple_tokenize


def _make_profile(parsed_data=None, resume_text=""):
    user = User(id=1, telegram_user_id=123)  # type: ignore[arg-type]
    profile = Profile(
        id=1,
        user_id=user.id,
        raw_resume_text=resume_text,
        parsed_data=parsed_data or {},
    )
    profile.user = user  # type: ignore[assignment]
    return profile


def _make_job(title="", company="", location="", description=""):
    return Job(
        id=1,
        external_id="ext-1",
        source="in_memory_demo",
        title=title,
        company=company,
        location=location,
        is_remote=True,
        salary=None,
        url="https://example.com",
        raw_description=description,
    )


def test_keyword_matcher_empty_inputs():
    profile = _make_profile(parsed_data={}, resume_text="")
    job = _make_job()

    result = keyword_match_profile_job(profile, job)

    assert result["keyword_score"] == 0.0
    assert result["overlap_keywords"] == []
    assert result["missing_keywords"] == []


def test_keyword_matcher_with_overlap():
    profile = _make_profile(
        parsed_data={"skills": ["Python", "FastAPI"]},
        resume_text="Experienced Python and FastAPI developer.",
    )
    job = _make_job(
        title="Senior Backend Engineer (Python, FastAPI)",
        company="RemoteFirst",
        location="Remote",
        description="Work with Python, FastAPI and PostgreSQL.",
    )

    result = keyword_match_profile_job(profile, job)

    assert 0.0 <= result["keyword_score"] <= 100.0
    assert "python" in result["overlap_keywords"]
    assert "fastapi" in result["overlap_keywords"]
    # There should be at least one missing keyword from the JD side (e.g. postgres).
    assert "postgresql" in {k.replace("postgres", "postgresql") for k in result["missing_keywords"]} or "postgres" in result["missing_keywords"]


def test_simple_tokenize_normalizes_tokens():
    tokens = _simple_tokenize("Python, FastAPI+Postgres!!  ")
    assert tokens == {"python", "fastapi", "postgres"}

