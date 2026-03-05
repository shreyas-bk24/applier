from __future__ import annotations

from pathlib import Path

from app.services import match_cache


def test_get_match_cache_entry_round_trip(tmp_path, monkeypatch):
    cache_file = tmp_path / "match_cache.json"
    monkeypatch.setattr(match_cache, "_CACHE_FILE", cache_file)

    # Initially empty
    assert match_cache.get_match_cache_entry(1, 2) is None

    # Upsert and read back
    match_cache.upsert_match_cache_entry(1, 2, {"foo": "bar", "score": 42})
    entry = match_cache.get_match_cache_entry(1, 2)

    assert entry == {"foo": "bar", "score": 42}


def test_upsert_match_cache_entry_merges_existing(tmp_path, monkeypatch):
    cache_file = tmp_path / "match_cache.json"
    cache_file.write_text('{"1:2": {"foo": "bar", "keep": true}}', encoding="utf-8")

    monkeypatch.setattr(match_cache, "_CACHE_FILE", cache_file)

    match_cache.upsert_match_cache_entry(1, 2, {"foo": "baz", "new": 1})
    entry = match_cache.get_match_cache_entry(1, 2)

    # Existing keys should be merged with new data, new values overwriting old ones.
    assert entry == {"foo": "baz", "keep": True, "new": 1}


def test_get_match_cache_entry_handles_corrupted_file(tmp_path, monkeypatch):
    cache_file = tmp_path / "match_cache.json"
    cache_file.write_text("this is not json", encoding="utf-8")

    monkeypatch.setattr(match_cache, "_CACHE_FILE", cache_file)

    # Corrupted file should behave like an empty cache.
    assert match_cache.get_match_cache_entry(1, 2) is None

