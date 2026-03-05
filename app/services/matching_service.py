from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..llm.client import llm_client
from ..models import Job, JobMatch, JobMatchStatus, Profile, User
from .keyword_matcher import keyword_match_profile_job
from . import match_cache


async def score_job_for_user(
    session: AsyncSession,
    *,
    user_id: int,
    job_id: int,
) -> JobMatch:
    """
    Compute and persist a JobMatch for a single (user, job) pair.

    - Loads the User, Profile, and Job.
    - Calls the LLM client (or heuristic fallback) to compute a match.
    - Creates or updates the corresponding JobMatch row with status `pending`.
    """
    user = await session.get(User, user_id)
    if user is None:
        raise ValueError(f"User {user_id} does not exist")

    profile: Optional[Profile] = user.profile
    if profile is None:
        raise ValueError(f"User {user_id} does not have a profile yet")

    job = await session.get(Job, job_id)
    if job is None:
        raise ValueError(f"Job {job_id} does not exist")

    match_data = await _compute_match(user, profile, job)

    # Either create or refresh the JobMatch row for this (user, job) pair.
    stmt: Select[Tuple[JobMatch]] = select(JobMatch).where(
        JobMatch.user_id == user.id,
        JobMatch.job_id == job.id,
    )
    result = await session.execute(stmt)
    existing: Optional[JobMatch] = result.scalar_one_or_none()

    if existing is None:
        match = JobMatch(
            user_id=user.id,
            job_id=job.id,
            match_score=match_data["match_score"],
            explanation=match_data["explanation"],
            missing_points=match_data["missing_points"],
            status=JobMatchStatus.PENDING,
        )
        session.add(match)
    else:
        existing.match_score = match_data["match_score"]
        existing.explanation = match_data["explanation"]
        existing.missing_points = match_data["missing_points"]
        existing.status = JobMatchStatus.PENDING
        match = existing

    await session.commit()
    await session.refresh(match)
    return match


async def score_jobs_for_user(
    session: AsyncSession,
    *,
    user_id: int,
    job_ids: Sequence[int],
) -> List[JobMatch]:
    """
    Bulk variant of score_job_for_user for convenience in orchestrators.
    """
    matches: List[JobMatch] = []
    for job_id in job_ids:
        match = await score_job_for_user(session, user_id=user_id, job_id=job_id)
        matches.append(match)
    return matches


async def _compute_match(user: User, profile: Profile, job: Job) -> Dict[str, object]:
    """
    Core matching logic combining a cheap keyword-based engine with the LLM.

    - Always computes a keyword-based score and keyword sets.
    - Optionally calls the LLM (or its heuristic fallback) and caches the result
      on disk to avoid repeated LLM calls for the same (user, job) pair.
    """
    profile_summary: Dict[str, object] = profile.parsed_data or {}
    profile_resume_text = profile.raw_resume_text or ""

    keyword_result = keyword_match_profile_job(profile, job)

    cache_entry = match_cache.get_match_cache_entry(user.id, job.id) or {}

    # If we already have an LLM-backed score cached for this (user, job),
    # reuse it to avoid another LLM call.
    llm_score = cache_entry.get("llm_score")
    llm_explanation = cache_entry.get("llm_explanation")
    llm_missing_points = cache_entry.get("llm_missing_points")

    if llm_score is None or llm_explanation is None or llm_missing_points is None:
        # Call the LLM client, which may either hit a real provider or its own
        # internal heuristic fallback depending on configuration.
        llm_result = await llm_client.score_job_match(
            profile_summary=profile_summary,
            profile_resume_text=profile_resume_text,
            job_title=job.title,
            job_company=job.company,
            job_description=job.raw_description,
        )

        llm_score = llm_result.get("match_score")
        llm_explanation = llm_result.get("explanation")
        llm_missing_points = llm_result.get("missing_points")

        match_cache.upsert_match_cache_entry(
            user.id,
            job.id,
            {
                "llm_score": llm_score,
                "llm_explanation": llm_explanation,
                "llm_missing_points": llm_missing_points,
                "keyword_score": keyword_result.get("keyword_score"),
                "overlap_keywords": keyword_result.get("overlap_keywords"),
                "missing_keywords": keyword_result.get("missing_keywords"),
            },
        )

    # Ensure required keys are present and correctly typed.
    primary_score_raw = llm_score if llm_score is not None else keyword_result.get(
        "keyword_score", 0
    )
    try:
        match_score = float(primary_score_raw)
    except (TypeError, ValueError):
        match_score = 0.0
    match_score = max(0.0, min(100.0, match_score))

    explanation_raw = llm_explanation
    if explanation_raw is None:
        # Fall back to a generic explanation based on keyword-only matching.
        explanation_raw = (
            "Keyword-based match score using overlap between the profile and the job description. "
            "Configure an LLM provider for richer, semantic explanations."
        )

    explanation = explanation_raw or ""
    if not isinstance(explanation, str):
        explanation = str(explanation)

    missing_points_raw = llm_missing_points
    if missing_points_raw is None:
        # Use keyword-level missing tokens as a reasonable proxy when no LLM data.
        missing_points_raw = keyword_result.get("missing_keywords") or []

    # Treat strings as a single item, not a character sequence.
    if isinstance(missing_points_raw, str):
        missing_points_seq: Sequence[object] = [missing_points_raw]
    elif isinstance(missing_points_raw, Sequence):
        missing_points_seq = missing_points_raw
    else:
        missing_points_seq = [missing_points_raw]

    missing_points: List[str] = [str(p) for p in missing_points_seq]

    return {
        "match_score": match_score,
        "explanation": explanation,
        "missing_points": missing_points,
    }

