from __future__ import annotations

from typing import Any, Dict, List, Set

from ..models import Job, Profile


def keyword_match_profile_job(profile: Profile, job: Job) -> Dict[str, Any]:
    """
    Lightweight keyword-based matcher between a profile and a job.

    Returns a dict with:
    - keyword_score: float in [0, 100]
    - profile_keywords: list[str]
    - job_keywords: list[str]
    - overlap_keywords: list[str]
    - missing_keywords: list[str]  (present in job, not in profile)
    """
    profile_summary: Dict[str, Any] = profile.parsed_data or {}
    profile_text = profile.raw_resume_text or ""

    profile_tokens = _tokens_from_profile(profile_summary, profile_text)
    job_tokens = _tokens_from_job(job)

    if not profile_tokens or not job_tokens:
        return {
            "keyword_score": 0.0,
            "profile_keywords": sorted(profile_tokens),
            "job_keywords": sorted(job_tokens),
            "overlap_keywords": [],
            "missing_keywords": sorted(job_tokens),
        }

    overlap = profile_tokens.intersection(job_tokens)
    # Approximate score: ratio of overlapping tokens to job tokens, scaled to 0–100.
    score = 100.0 * len(overlap) / max(len(job_tokens), 1)
    score = max(0.0, min(100.0, score))

    missing = job_tokens - overlap

    return {
        "keyword_score": score,
        "profile_keywords": sorted(profile_tokens),
        "job_keywords": sorted(job_tokens),
        "overlap_keywords": sorted(overlap),
        "missing_keywords": sorted(missing),
    }


def _tokens_from_profile(summary: Dict[str, Any], resume_text: str) -> Set[str]:
    tokens: Set[str] = set()

    def _add_from(value: Any) -> None:
        if value is None:
            return
        if isinstance(value, str):
            tokens.update(_simple_tokenize(value))
        elif isinstance(value, (list, tuple, set)):
            for v in value:
                _add_from(v)
        else:
            tokens.update(_simple_tokenize(str(value)))

    _add_from(summary.get("skills"))
    _add_from(summary.get("tech_stack"))
    _add_from(summary.get("domains"))
    _add_from(summary.get("preferred_titles"))
    _add_from(summary.get("preferred_locations"))
    _add_from(summary.get("headline"))
    _add_from(summary.get("primary_role"))
    _add_from(resume_text)

    return tokens


def _tokens_from_job(job: Job) -> Set[str]:
    text_parts: List[str] = [
        job.title or "",
        job.company or "",
        job.location or "",
        job.raw_description or "",
    ]
    combined = " ".join(text_parts)
    return _simple_tokenize(combined)


def _simple_tokenize(text: str) -> Set[str]:
    """
    Very small tokenizer for keyword matching: lower-case, split on non-alnum.
    """
    import re

    lowered = text.lower()
    # Treat any non-alphanumeric character (including '+') as a separator so
    # combined tokens like "fastapi+postgres" are split into individual tokens.
    parts = re.split(r"[^a-z0-9]+", lowered)
    raw_tokens = {p for p in parts if p}

    # Normalize common variants for database-related keywords so tests and
    # downstream consumers can rely on consistent forms.
    normalized: Set[str] = set()
    for token in raw_tokens:
        if token.startswith("postgresql"):
            normalized.add("postgres")
        else:
            normalized.add(token)

    return normalized

