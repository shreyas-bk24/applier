from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from telegram import Update

from ...config import settings
from ...db import get_session
from ...services.telegram_bot import handle_update


router = APIRouter(prefix="/telegram", tags=["telegram"])


@router.post(
    "/webhook",
    status_code=status.HTTP_200_OK,
    summary="Telegram webhook endpoint.",
)
async def telegram_webhook(
    request: Request,
    session: AsyncSession = Depends(get_session),
    x_telegram_bot_api_secret_token: str | None = Header(
        default=None,
        alias="X-Telegram-Bot-Api-Secret-Token",
        description="Optional secret token used to validate Telegram webhooks.",
    ),
) -> Dict[str, Any]:
    """
    Primary Telegram webhook endpoint.

    Telegram will POST all updates (messages, callback queries, etc.) here.
    We optionally validate the secret token header when configured, then
    delegate handling to the telegram_bot service.
    """
    expected_secret = settings.telegram_webhook_secret
    if expected_secret and x_telegram_bot_api_secret_token != expected_secret:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid webhook secret.")

    body: Dict[str, Any] = await request.json()

    # Parse the Update using python-telegram-bot helpers. We don't keep a global
    # Application instance; instead we construct Update objects on demand and
    # route them through our own service layer.
    update = Update.de_json(body, bot=None)  # type: ignore[arg-type]

    await handle_update(session, update)
    return {"ok": True}

