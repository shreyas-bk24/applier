from __future__ import annotations

import pytest

from app.llm.client import LLMClient, LLMClientError


@pytest.mark.asyncio
async def test_extract_profile_raises_on_empty_text():
    client = LLMClient()
    with pytest.raises(LLMClientError):
        await client.extract_profile("")


@pytest.mark.asyncio
async def test_extract_profile_fallback_parses_basic_keywords():
    client = LLMClient()
    resume = "Jane Doe\nExperienced Python and FastAPI developer with Docker and AWS."

    profile = await client.extract_profile(resume)

    assert profile["full_name"] == "Jane Doe"
    # Fallback should detect some of the tech keywords.
    assert "python" in profile["tech_stack"]
    assert "fastapi" in profile["tech_stack"]


@pytest.mark.asyncio
async def test_embed_text_returns_normalized_vector():
    client = LLMClient()
    vec = await client.embed_text("abc123")

    assert vec is not None
    assert len(vec) == 8
    assert all(isinstance(v, float) for v in vec)
    assert max(vec) == 1.0


@pytest.mark.asyncio
async def test_score_job_match_raises_on_empty_description():
    client = LLMClient()
    with pytest.raises(LLMClientError):
        await client.score_job_match(
            profile_summary={},
            profile_resume_text="",
            job_title="Backend Engineer",
            job_company="Example Co",
            job_description="",
        )


@pytest.mark.asyncio
async def test_score_job_match_fallback_heuristic():
    client = LLMClient()
    result = await client.score_job_match(
        profile_summary={"skills": ["python", "fastapi"]},
        profile_resume_text="Python and FastAPI developer.",
        job_title="Senior Backend Engineer (Python)",
        job_company="Example Co",
        job_description="Work with Python and microservices.",
    )

    assert 0.0 <= result["match_score"] <= 100.0
    assert isinstance(result["explanation"], str)
    assert isinstance(result["missing_points"], list)


def test_normalize_match_response_clamps_score():
    client = LLMClient()

    data = {
        "match_score": 150,  # deliberately out of range
        "explanation": 123,  # non-string
        "missing_points": "python",  # non-sequence
    }

    normalized = client._normalize_match_response(data)

    assert normalized["match_score"] == 100.0
    assert isinstance(normalized["explanation"], str)
    assert normalized["missing_points"] == ["python"]

