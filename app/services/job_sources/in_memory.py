from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, List

from .base import JobListing, JobRegion, JobSearchFilters, JobSource


@dataclass(slots=True)
class _SeedJob:
    title: str
    company: str
    location: str | None
    region: JobRegion
    url: str
    description: str
    salary: str | None = None


class InMemoryJobSource(JobSource):
    """
    Simple in-memory job source.

    This is primarily intended for early development and testing of the
    orchestrator and matching logic. It mimics what a real source would do,
    including:
    - Filtering by text query.
    - Respecting regional filters for remote roles in India / EU / US.
    """

    name = "in_memory_demo"

    def __init__(self) -> None:
        self._jobs: List[_SeedJob] = [
            _SeedJob(
                title="Senior Backend Engineer (Python, FastAPI)",
                company="RemoteFirst Labs",
                location="Remote - India",
                region=JobRegion.INDIA,
                url="https://example.com/jobs/senior-backend-engineer-india",
                description=(
                    "Work on high-scale backend systems using Python, FastAPI, "
                    "and PostgreSQL. Remote from India with global teammates."
                ),
                salary="₹35-45L",
            ),
            _SeedJob(
                title="Staff Platform Engineer",
                company="EU Cloud Co",
                location="Remote - EU",
                region=JobRegion.EU,
                url="https://example.com/jobs/staff-platform-engineer-eu",
                description=(
                    "Own core platform architecture, CI/CD, and observability "
                    "for a European SaaS company. EU remote only."
                ),
                salary="€110k-140k",
            ),
            _SeedJob(
                title="Senior Full-Stack Engineer (React/Node)",
                company="US Remote Startup",
                location="Remote - US",
                region=JobRegion.US,
                url="https://example.com/jobs/senior-full-stack-us",
                description=(
                    "Join a fast-growing US startup building a modern web "
                    "platform. React, Node.js, and cloud-native experience."
                ),
                salary="$150k-180k",
            ),
            _SeedJob(
                title="Machine Learning Engineer",
                company="Global AI Inc.",
                location="Remote - Global (India/EU/US overlap)",
                region=JobRegion.EU,
                url="https://example.com/jobs/ml-engineer-global",
                description=(
                    "Build and deploy ML models for production workloads. "
                    "Python, PyTorch, and MLOps experience desired."
                ),
                salary=None,
            ),
        ]

    async def search_jobs(self, filters: JobSearchFilters) -> list[JobListing]:
        text_query = (filters.text_query or "").lower().strip()
        regions = set(filters.regions or [])

        def matches_region(seed: _SeedJob) -> bool:
            if not regions:
                return True
            return seed.region in regions

        def matches_query(seed: _SeedJob) -> bool:
            if not text_query:
                return True
            haystack = " ".join(
                [
                    seed.title.lower(),
                    (seed.company or "").lower(),
                    (seed.description or "").lower(),
                ]
            )
            return text_query in haystack

        results: list[JobListing] = []
        for idx, seed in enumerate(self._jobs):
            if not matches_region(seed):
                continue
            if not matches_query(seed):
                continue

            results.append(
                JobListing(
                    external_id=f"{self.name}-{idx}",
                    source=self.name,
                    title=seed.title,
                    company=seed.company,
                    location=seed.location,
                    is_remote=True,
                    salary=seed.salary,
                    url=seed.url,
                    raw_description=seed.description,
                    posted_at=datetime.utcnow(),
                )
            )

            if len(results) >= max(filters.limit, 1):
                break

        return results

    def supports_regions(self) -> Iterable[JobRegion]:
        return {job.region for job in self._jobs}


class InMemoryIndiaOnlyJobSource(InMemoryJobSource):
    """
    Variant of the in-memory source that is explicitly tuned for Indian remote roles.

    This demonstrates how the same underlying implementation can be specialized
    for a particular geography / job board.
    """

    name = "in_memory_india"

    def supports_regions(self) -> Iterable[JobRegion]:
        return [JobRegion.INDIA]

