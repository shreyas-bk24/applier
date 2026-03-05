"""
Job source integrations for discovering job listings.

The main abstraction is defined in `base.JobSource`. Concrete implementations
can live in this package (e.g. API-based sources, browser-driven scrapers, or
in-memory/test sources).
"""

from .base import JobListing, JobRegion, JobSearchFilters, JobSource

__all__ = [
    "JobListing",
    "JobRegion",
    "JobSearchFilters",
    "JobSource",
]

