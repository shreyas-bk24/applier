from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

import httpx

from ..config import settings


class LLMClientError(Exception):
    pass


class LLMClient:
    """
    Minimal, pluggable LLM client for resume/profile extraction.

    For now it supports:
    - "openai" via HTTP API when `settings.llm_provider == 'openai'`
    - a lightweight heuristic fallback when no provider is configured
    """

    def __init__(self) -> None:
        self._provider = (settings.llm_provider or "").lower().strip()
        self._api_key = settings.llm_api_key
        self._model = settings.llm_model

    async def extract_profile(self, resume_text: str) -> Dict[str, Any]:
        """
        Return a structured profile dict suitable for storing in Profile.parsed_data.
        """
        if not resume_text.strip():
            raise LLMClientError("Resume text is empty.")

        if self._provider == "openai" and self._api_key:
            return await self._extract_profile_openai(resume_text)

        # Fallback: very simple heuristic-based extraction for local/dev usage
        return self._fallback_extract_profile(resume_text)

    async def embed_text(self, text: str) -> Optional[List[float]]:
        """
        Produce an embedding for the given text.

        For MVP, return a cheap, deterministic pseudo-embedding so we have
        something to persist even without a real embeddings provider.
        """
        if not text:
            return None

        # Simple, deterministic 8-dim "embedding" based on character ord sums.
        buckets = [0.0] * 8
        for i, ch in enumerate(text):
            buckets[i % 8] += float(ord(ch))

        max_val = max(buckets) if buckets else 1.0
        if max_val == 0:
            return buckets

        return [v / max_val for v in buckets]

    async def score_job_match(
        self,
        *,
        profile_summary: Dict[str, Any],
        profile_resume_text: str,
        job_title: str,
        job_company: str,
        job_description: str,
    ) -> Dict[str, Any]:
        """
        Compute a semantic match between a candidate profile and a job.

        Returns a dict with keys:
        - match_score: float in [0, 100]
        - explanation: short natural language rationale
        - missing_points: list[str] of gaps / weak points
        """
        if not job_description.strip():
            raise LLMClientError("Job description is empty.")

        if self._provider == "openai" and self._api_key:
            return await self._score_job_match_openai(
                profile_summary=profile_summary,
                profile_resume_text=profile_resume_text,
                job_title=job_title,
                job_company=job_company,
                job_description=job_description,
            )

        # Fallback heuristic when no real LLM provider is configured.
        return await self._fallback_score_job_match(
            profile_summary=profile_summary,
            profile_resume_text=profile_resume_text,
            job_title=job_title,
            job_company=job_company,
            job_description=job_description,
        )

    async def _extract_profile_openai(self, resume_text: str) -> Dict[str, Any]:
        """
        Use OpenAI Chat Completions API with JSON output to extract a profile.
        """
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        system_prompt = (
            "You are an assistant that extracts structured job applicant profiles "
            "from resumes. Respond ONLY with a single JSON object."
        )
        user_prompt = (
            "Extract a concise, structured profile from this resume text. "
            "Return JSON with keys: full_name, headline, years_experience, "
            "primary_role, skills (list of strings), tech_stack (list of strings), "
            "domains (list of strings), preferred_locations (list of strings), "
            "preferred_titles (list of strings), salary_expectation (string or null). "
            "If something is not explicitly stated, make a reasonable best-effort guess "
            "or use null.\n\n"
            f"RESUME TEXT:\n{resume_text}"
        )

        body: Dict[str, Any] = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "response_format": {"type": "json_object"},
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers=headers,
                json=body,
            )
            resp.raise_for_status()
            data = resp.json()

        return self._parse_openai_json_response(data)

    async def _score_job_match_openai(
        self,
        *,
        profile_summary: Dict[str, Any],
        profile_resume_text: str,
        job_title: str,
        job_company: str,
        job_description: str,
    ) -> Dict[str, Any]:
        """
        Use OpenAI Chat Completions API to score profile–JD fit with JSON output.
        """
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        system_prompt = (
            "You are an assistant that evaluates how well a candidate fits a job. "
            "Respond ONLY with a single JSON object."
        )
        user_prompt = (
            "Given the following candidate profile and resume text, and a job "
            "description, rate the match.\n\n"
            "Return JSON with keys:\n"
            "- match_score: integer 0-100 (higher is better)\n"
            "- explanation: short 2-4 sentence rationale\n"
            "- missing_points: array of short strings describing key missing or weak skills\n\n"
            f"CANDIDATE_PROFILE_JSON:\n{profile_summary}\n\n"
            f"RESUME_TEXT:\n{profile_resume_text[:4000]}\n\n"
            f"JOB_TITLE: {job_title}\n"
            f"JOB_COMPANY: {job_company}\n"
            f"JOB_DESCRIPTION:\n{job_description[:4000]}"
        )

        body: Dict[str, Any] = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "response_format": {"type": "json_object"},
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers=headers,
                json=body,
            )
            resp.raise_for_status()
            data = resp.json()

        parsed = self._parse_openai_json_response(data)
        return self._normalize_match_response(parsed)

    def _parse_openai_json_response(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Shared helper to extract and parse the JSON content from OpenAI responses.
        """
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError) as exc:  # pragma: no cover - defensive
            raise LLMClientError("Unexpected response from LLM provider") from exc

        import json

        try:
            parsed = json.loads(content)
        except json.JSONDecodeError as exc:  # pragma: no cover - defensive
            raise LLMClientError("Failed to parse LLM JSON response") from exc

        if not isinstance(parsed, dict):
            raise LLMClientError("LLM response is not a JSON object")

        return parsed

    def _normalize_match_response(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Ensure match response has the expected keys and types.
        """
        raw_score = data.get("match_score", 0)
        try:
            score = float(raw_score)
        except (TypeError, ValueError):
            score = 0.0

        score = max(0.0, min(100.0, score))

        explanation = data.get("explanation") or ""
        if not isinstance(explanation, str):
            explanation = str(explanation)

        missing_points_raw = data.get("missing_points") or []
        # Treat strings as a single item, not a character sequence.
        if isinstance(missing_points_raw, str):
            missing_points_seq: Sequence[object] = [missing_points_raw]
        elif isinstance(missing_points_raw, Sequence):
            missing_points_seq = missing_points_raw
        else:
            missing_points_seq = [missing_points_raw]

        missing_points: List[str] = [str(p) for p in missing_points_seq]

        return {
            "match_score": score,
            "explanation": explanation,
            "missing_points": missing_points,
        }

    def _fallback_extract_profile(self, resume_text: str) -> Dict[str, Any]:
        """
        Very lightweight heuristic parser used when no LLM provider is set.
        """
        lines = [l.strip() for l in resume_text.splitlines() if l.strip()]
        full_name = lines[0] if lines else None

        lower_text = resume_text.lower()
        skills: List[str] = []
        tech_stack: List[str] = []

        keywords = [
            "python",
            "fastapi",
            "django",
            "flask",
            "sql",
            "postgres",
            "mysql",
            "redis",
            "kubernetes",
            "docker",
            "aws",
            "azure",
            "gcp",
            "react",
            "node",
            "golang",
            "java",
        ]
        for kw in keywords:
            if kw in lower_text:
                tech_stack.append(kw)

        skills = tech_stack.copy()

        return {
            "full_name": full_name,
            "headline": None,
            "years_experience": None,
            "primary_role": None,
            "skills": skills,
            "tech_stack": tech_stack,
            "domains": [],
            "preferred_locations": [],
            "preferred_titles": [],
            "salary_expectation": None,
        }

    async def _fallback_score_job_match(
        self,
        *,
        profile_summary: Dict[str, Any],
        profile_resume_text: str,
        job_title: str,
        job_company: str,
        job_description: str,
    ) -> Dict[str, Any]:
        """
        Cheap heuristic scoring using overlap between resume/profile and JD text.

        This is deliberately simple but deterministic, suitable for local dev
        without an LLM provider configured.
        """
        _ = profile_resume_text  # currently unused, kept for signature symmetry

        profile_tokens = self._tokens_from_profile(profile_summary)
        jd_tokens = self._simple_tokenize(job_title + " " + job_company + " " + job_description)

        if not profile_tokens or not jd_tokens:
            return {
                "match_score": 0.0,
                "explanation": "Insufficient information to compute a match score.",
                "missing_points": [],
            }

        overlap = profile_tokens.intersection(jd_tokens)
        # Approximate score: ratio of overlapping tokens to JD tokens, scaled to 0–100.
        score = 100.0 * len(overlap) / max(len(jd_tokens), 1)
        score = max(0.0, min(100.0, score))

        missing = sorted(jd_tokens - overlap)[:10]

        explanation = (
            "Heuristic match score based on keyword overlap between the profile and the job description. "
            "Configure a real LLM provider for higher-quality scoring."
        )

        return {
            "match_score": score,
            "explanation": explanation,
            "missing_points": list(missing),
        }

    def _tokens_from_profile(self, profile_summary: Dict[str, Any]) -> set[str]:
        """
        Build a lightweight token set from the structured profile data.
        """
        tokens: set[str] = set()

        def _add_from(value: Any) -> None:
            if value is None:
                return
            if isinstance(value, str):
                tokens.update(self._simple_tokenize(value))
            elif isinstance(value, (list, tuple, set)):
                for v in value:
                    _add_from(v)
            else:
                tokens.update(self._simple_tokenize(str(value)))

        _add_from(profile_summary.get("skills"))
        _add_from(profile_summary.get("tech_stack"))
        _add_from(profile_summary.get("domains"))
        _add_from(profile_summary.get("preferred_titles"))
        _add_from(profile_summary.get("preferred_locations"))
        _add_from(profile_summary.get("headline"))
        _add_from(profile_summary.get("primary_role"))

        return tokens

    def _simple_tokenize(self, text: str) -> set[str]:
        """
        Very small tokenizer for heuristic scoring: lower-case, split on non-alnum.
        """
        import re

        lowered = text.lower()
        parts = re.split(r"[^a-z0-9+]+", lowered)
        return {p for p in parts if p}


llm_client = LLMClient()

