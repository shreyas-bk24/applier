from __future__ import annotations

from app.services.job_sources.base import JobRegion, JobSearchFilters
from app.services.job_sources.in_memory import (
    InMemoryIndiaOnlyJobSource,
    InMemoryJobSource,
)


async def test_in_memory_job_source_respects_text_query():
    source = InMemoryJobSource()
    filters = JobSearchFilters(text_query="backend", regions=None, remote_only=True, limit=10)

    results = await source.search_jobs(filters)

    assert results
    assert all("backend" in (job.title.lower() + job.raw_description.lower()) for job in results)


async def test_in_memory_job_source_respects_limit():
    source = InMemoryJobSource()
    filters = JobSearchFilters(text_query=None, regions=None, remote_only=True, limit=1)

    results = await source.search_jobs(filters)

    assert len(results) == 1


async def test_in_memory_india_only_source_regions():
    source = InMemoryIndiaOnlyJobSource()
    supported = set(source.supports_regions())

    assert supported == {JobRegion.INDIA}

