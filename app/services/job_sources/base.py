from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Iterable, List, Protocol


class JobRegion(str, Enum):
    """Geographic focus for remote roles."""

    INDIA = "india"
    EU = "eu"
    US = "us"


@dataclass(slots=True)
class JobSearchFilters:
    """
    High-level search filters that job sources should support.

    These are intentionally generic so that different providers can map them
    onto their own query DSLs or APIs.
    """

    text_query: str | None = None
    regions: List[JobRegion] | None = None
    remote_only: bool = True
    limit: int = 50


@dataclass(slots=True)
class JobListing:
    """
    Normalized job listing returned by a job source.

    This is a transport model; the orchestrator can translate it into the
    persisted SQLAlchemy `Job` model when storing in the database.
    """

    external_id: str | None
    source: str
    title: str
    company: str
    location: str | None
    is_remote: bool
    salary: str | None
    url: str
    raw_description: str
    posted_at: datetime | None = None


class JobSource(Protocol):
    """
    Abstraction for a job source (API, scraper, in-memory, etc.).

    Implementations should be lightweight and side-effect free: fetch and
    normalize job listings based on the provided filters, letting higher-level
    orchestration handle persistence and matching.
    """

    name: str

    async def search_jobs(self, filters: JobSearchFilters) -> list[JobListing]:
        """
        Search for jobs based on the provided filters.

        Implementations should:
        - Prefer remote roles.
        - Honour regional filters (India / EU / US) where possible.
        - Enforce the `limit` parameter (best-effort is acceptable).
        """

    def supports_regions(self) -> Iterable[JobRegion]:
        """
        Return the regions this source is tuned for.

        This allows orchestrators to choose the most appropriate sources per
        user profile / preference set.
        """

