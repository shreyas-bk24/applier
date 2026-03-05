from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

import json


_CACHE_FILE = Path(__file__).resolve().parent.parent / "match_cache.json"


def _load_cache() -> Dict[str, Any]:
    if not _CACHE_FILE.exists():
        return {}
    try:
        text = _CACHE_FILE.read_text(encoding="utf-8")
        if not text.strip():
            return {}
        data = json.loads(text)
        if isinstance(data, dict):
            return data
        return {}
    except Exception:
        # If the cache is corrupted, start afresh.
        return {}


def _save_cache(cache: Dict[str, Any]) -> None:
    _CACHE_FILE.write_text(json.dumps(cache, indent=2, sort_keys=True), encoding="utf-8")


def get_match_cache_entry(user_id: int, job_id: int) -> Optional[Dict[str, Any]]:
    cache = _load_cache()
    key = f"{user_id}:{job_id}"
    entry = cache.get(key)
    if isinstance(entry, dict):
        return entry
    return None


def upsert_match_cache_entry(user_id: int, job_id: int, data: Dict[str, Any]) -> None:
    cache = _load_cache()
    key = f"{user_id}:{job_id}"
    existing = cache.get(key) or {}
    if not isinstance(existing, dict):
        existing = {}

    merged = {**existing, **data}
    cache[key] = merged
    _save_cache(cache)

