from __future__ import annotations

from app.services import telegram_bot


def test_get_bot_returns_none_when_token_missing(monkeypatch):
    # Ensure telegram_bot_token is not set.
    monkeypatch.setattr(telegram_bot.settings, "telegram_bot_token", None)

    assert telegram_bot.get_bot() is None


def test_format_missing_points_handles_none_and_list():
    assert telegram_bot._format_missing_points(None) == "None called out explicitly."

    points = ["Missing Python", "Missing FastAPI"]
    formatted = telegram_bot._format_missing_points(points)

    for p in points:
        assert p in formatted

