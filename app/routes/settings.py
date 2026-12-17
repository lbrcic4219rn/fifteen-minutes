from datetime import date, datetime, time
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_session
from app.notify import Message, publish
from app.services import (
    ValidationError,
    current_night,
    delete_sleep_override,
    load_sleep_config,
    set_default_sleep,
    set_sleep_override,
    sleep_overrides_from,
)
from app.slots import SleepWindow
from app.web import get_now, get_tz, templates

router = APIRouter(prefix="/settings")

SessionDep = Annotated[Session, Depends(get_session)]
NowDep = Annotated[datetime, Depends(get_now)]
TzDep = Annotated[ZoneInfo, Depends(get_tz)]


def _time(value: str) -> time:
    try:
        return time.fromisoformat(value)
    except ValueError as e:
        raise ValidationError(f"Invalid time: {value!r}") from e


def _date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as e:
        raise ValidationError(f"Invalid date: {value!r}") from e


@router.get("", response_class=HTMLResponse)
def settings_page(
    request: Request,
    session: SessionDep,
    now: NowDep,
    tz: TzDep,
    notice: str | None = None,
    error: str | None = None,
):
    night = current_night(now, tz)
    sleep = load_sleep_config(session)
    return templates.TemplateResponse(
        request,
        "settings.html",
        {
            "default": sleep.default,
            "tonight": night,
            "tonight_window": sleep.overrides.get(night, sleep.default),
            "overrides": sleep_overrides_from(session, night),
            "config": get_settings(),
            "notice": notice,
            "error": error,
        },
    )


@router.post("/sleep/default")
def save_default_sleep(
    session: SessionDep,
    sleep_start: Annotated[str, Form()],
    wake_time: Annotated[str, Form()],
):
    set_default_sleep(session, SleepWindow(_time(sleep_start), _time(wake_time)))
    return RedirectResponse("/settings?notice=Default+sleep+window+saved#sleep", status_code=303)


@router.post("/sleep/override")
def save_override(
    session: SessionDep,
    night: Annotated[str, Form()],
    sleep_start: Annotated[str, Form()],
    wake_time: Annotated[str, Form()],
):
    set_sleep_override(session, _date(night), SleepWindow(_time(sleep_start), _time(wake_time)))
    return RedirectResponse("/settings?notice=Override+saved#sleep", status_code=303)


@router.post("/sleep/override/delete")
def remove_override(session: SessionDep, night: Annotated[str, Form()]):
    delete_sleep_override(session, _date(night))
    return RedirectResponse("/settings?notice=Override+removed#sleep", status_code=303)


@router.post("/notify-test")
def notify_test():
    settings = get_settings()
    msg = Message(
        title="fifteen-minutes",
        message="Test notification: reminders are working 🎉",
        click=f"{settings.base_url}/log",
        tags=["white_check_mark"],
    )
    try:
        publish(msg, settings)
    except Exception as e:  # show any connection/HTTP error to the user
        return RedirectResponse(
            f"/settings?error=Could+not+reach+ntfy:+{type(e).__name__}#notifications",
            status_code=303,
        )
    return RedirectResponse(
        "/settings?notice=Test+notification+sent#notifications", status_code=303
    )
