from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app


def test_root_endpoint():
    client = TestClient(app)
    resp = client.get("/")
    assert resp.status_code == 200
    data = resp.json()
    assert "name" in data
    assert "environment" in data


def test_health_endpoint_ok(monkeypatch):
    # Avoid actually creating tables during this simple smoke test by
    # monkeypatching the DB call inside the route handler.
    from app import main as main_module

    async def _fake_execute(query):
        return None

    async def _fake_get_session():
        class _FakeSession:
            async def execute(self, _q):
                return await _fake_execute(_q)

        yield _FakeSession()

    app.dependency_overrides[main_module.get_session] = _fake_get_session

    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}

    app.dependency_overrides.clear()

