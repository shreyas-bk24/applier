from __future__ import annotations

from typing import Iterable, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from telegram import (
    Bot,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
)
from telegram.constants import ParseMode

from ..config import settings
from ..models import Application, ApplicationStatus, JobMatch, JobMatchStatus, User
from .application_service import run_application_workflow


_bot: Optional[Bot] = None


def get_bot() -> Optional[Bot]:
    """
    Lazily construct a Telegram Bot instance if a token is configured.

    Returns None when telegram_bot_token is not set, allowing the rest of the
    application to run without Telegram enabled.
    """
    global _bot
    token = settings.telegram_bot_token
    if not token:
        return None

    if _bot is None:
        _bot = Bot(token=token)
    return _bot


async def ensure_user_for_update(session: AsyncSession, update: Update) -> Optional[User]:
    """
    Ensure there is a User row corresponding to the Telegram user in this update.

    This is primarily used during onboarding (/start command) so that the user
    exists before they upload a resume via the HTTP API.
    """
    if update.effective_user is None:
        return None

    tg_user = update.effective_user
    telegram_user_id = tg_user.id
    telegram_username = tg_user.username

    result = await session.execute(
        select(User).where(User.telegram_user_id == telegram_user_id)
    )
    user: Optional[User] = result.scalar_one_or_none()

    if user is None:
        user = User(
            telegram_user_id=telegram_user_id,
            telegram_username=telegram_username,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
    else:
        # Keep username reasonably fresh when it changes.
        if telegram_username and telegram_username != user.telegram_username:
            user.telegram_username = telegram_username
            await session.commit()
            await session.refresh(user)

    return user


async def handle_update(session: AsyncSession, update: Update) -> None:
    """
    Entry point invoked by the FastAPI webhook route.

    Handles:
    - /start onboarding command
    - callback queries for job match approval / rejection / save-for-later
    """
    if update.message and update.message.text:
        await _handle_message(session, update)
    elif update.callback_query:
        await _handle_callback_query(session, update)


async def _handle_message(session: AsyncSession, update: Update) -> None:
    bot = get_bot()
    if bot is None or update.message is None or update.message.text is None:
        return

    text = update.message.text.strip()

    if text.startswith("/start"):
        user = await ensure_user_for_update(session, update)

        lines = [
            "👋 Welcome to the Agentic Job Applier.",
            "",
            "Step 1: Upload your resume so I can build your profile.",
            "",
            "For now, please open the web UI or call the HTTP endpoint:",
            "`POST /api/profiles/resume`",
            "",
            "Include your Telegram user id in the `telegram_user_id` field so I can link your profile.",
        ]

        if user is not None:
            lines.append("")
            lines.append("Once your profile is ready, I'll start sending you high-signal job matches here for approval.")

        await bot.send_message(
            chat_id=update.message.chat_id,
            text="\n".join(lines),
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    # Additional commands can be added here later (e.g. /settings).


async def _handle_callback_query(session: AsyncSession, update: Update) -> None:
    bot = get_bot()
    if bot is None or update.callback_query is None:
        return

    query = update.callback_query
    data = (query.data or "").strip()

    if not data:
        await bot.answer_callback_query(callback_query_id=query.id)
        return

    action, _, id_part = data.partition(":")
    if not id_part.isdigit():
        await bot.answer_callback_query(
            callback_query_id=query.id,
            text="Sorry, I couldn't understand that action.",
            show_alert=False,
        )
        return

    match_id = int(id_part)

    result = await session.execute(
        select(JobMatch).where(JobMatch.id == match_id)
    )
    match: Optional[JobMatch] = result.scalar_one_or_none()

    if match is None:
        await bot.answer_callback_query(
            callback_query_id=query.id,
            text="This job match is no longer available.",
            show_alert=False,
        )
        return

    # Ensure we have the related job and user loaded for messaging.
    await session.refresh(match, attribute_names=["job", "user"])

    if action == "approve":
        match.status = JobMatchStatus.USER_APPROVED
        await session.commit()
        await session.refresh(match, attribute_names=["job", "user"])

        # For the MVP, treat "Apply" as a trigger for an automated application
        # attempt using the application coordinator. We default to an API-style
        # flow but this can be extended per-source later.
        application = Application(
            user_id=match.user_id,
            job_id=match.job_id,
            method="api",
            status=ApplicationStatus.PENDING,
        )
        session.add(application)
        await session.commit()
        await session.refresh(application)

        # Run the coordinator to perform the actual application attempt.
        application = await run_application_workflow(
            session,
            application_id=application.id,
        )

        status_text = "✅ Application submitted successfully."
        if application.status == ApplicationStatus.FAILED:
            status_text = "⚠️ Application attempt failed."

        await bot.answer_callback_query(
            callback_query_id=query.id,
            text=status_text,
            show_alert=False,
        )

        # Update the original job message to remove inline buttons and append a
        # short status line so the user can see what happened.
        if query.message:
            message = query.message
            text_lines = [message.text or ""]
            if application.status == ApplicationStatus.SUCCEEDED:
                extra = "Application status: *Succeeded*"
            else:
                extra = "Application status: *Failed*"
                if application.error_message:
                    extra += f"\n\nError: `{application.error_message}`"

            text_lines.extend(["", extra])

            await bot.edit_message_text(
                chat_id=message.chat_id,
                message_id=message.message_id,
                text="\n".join(text_lines),
                parse_mode=ParseMode.MARKDOWN,
                reply_markup=None,
            )
        return

    if action == "skip":
        match.status = JobMatchStatus.USER_REJECTED
        await session.commit()

        await bot.answer_callback_query(
            callback_query_id=query.id,
            text="❌ Marked as 'Skipped'. I won't surface this job again.",
            show_alert=False,
        )

        if query.message:
            await bot.edit_message_reply_markup(
                chat_id=query.message.chat_id,
                message_id=query.message.message_id,
                reply_markup=None,
            )
        return

    if action == "save":
        # Keep the match in pending status but acknowledge the action.
        await bot.answer_callback_query(
            callback_query_id=query.id,
            text="📌 Saved for later. You can revisit this job later.",
            show_alert=False,
        )
        return

    await bot.answer_callback_query(
        callback_query_id=query.id,
        text="Unknown action.",
        show_alert=False,
    )


def _format_missing_points(missing_points: Optional[Iterable[str]]) -> str:
    if not missing_points:
        return "None called out explicitly."
    bullets = "\n".join(f"- {point}" for point in missing_points)
    return bullets


async def send_job_match_notification(
    session: AsyncSession,
    match: JobMatch,
) -> None:
    """
    Send a single job match notification to the associated Telegram user.

    Intended to be called by the job orchestrator / scheduler when new high-signal
    matches are created.
    """
    bot = get_bot()
    if bot is None:
        return

    await session.refresh(match, attribute_names=["job", "user"])

    job = match.job
    user = match.user

    if job is None or user is None or user.telegram_user_id is None:
        return

    missing_points_str = _format_missing_points(match.missing_points)

    text_lines = [
        f"*{job.title}* at *{job.company}*",
        "",
        f"Location: {job.location or 'N/A'}",
        f"Remote: {'Yes' if job.is_remote else 'No'}",
        f"Match score: *{match.match_score:.1f}*",
        "",
        f"[View job posting]({job.url})",
    ]

    if match.explanation:
        text_lines.extend(["", f"*Why this matches you:*", match.explanation])

    text_lines.extend(
        [
            "",
            "*Potential gaps / missing points:*",
            missing_points_str,
        ]
    )

    keyboard = [
        [
            InlineKeyboardButton(
                text="✅ Apply",
                callback_data=f"approve:{match.id}",
            ),
            InlineKeyboardButton(
                text="❌ Skip",
                callback_data=f"skip:{match.id}",
            ),
        ],
        [
            InlineKeyboardButton(
                text="📌 Save for later",
                callback_data=f"save:{match.id}",
            ),
        ],
    ]

    await bot.send_message(
        chat_id=user.telegram_user_id,
        text="\n".join(text_lines),
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=InlineKeyboardMarkup(keyboard),
        disable_web_page_preview=False,
    )

