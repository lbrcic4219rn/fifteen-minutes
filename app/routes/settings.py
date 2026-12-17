from datetime import date, datetime, time, timedelta
from typing import Annotated
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from sqlalchemy.orm import Session

from app import catalog
from app.config import get_settings
from app.db import get_session
from app.notify import Message, publish
from app.services import (
    ValidationError,
    active_categories,
    current_night,
    delete_sleep_override,
    load_sleep_config,
    set_default_sleep,
    set_sleep_override,
    sleep_overrides_from,
)
from app.slots import SleepWindow, local_to_utc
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


# --- categories -----------------------------------------------------------


def _redirect(path: str, notice: str) -> RedirectResponse:
    return RedirectResponse(f"{path}?{urlencode({'notice': notice})}", status_code=303)


@router.get("/categories", response_class=HTMLResponse)
def categories_page(request: Request, session: SessionDep, notice: str | None = None):
    return templates.TemplateResponse(
        request,
        "settings_categories.html",
        {
            "categories": catalog.all_categories(session),
            "counts": catalog.entry_counts(session),
            "notice": notice,
            "scores": [2, 1, 0, -1, -2],
        },
    )


@router.post("/categories")
def add_category(
    session: SessionDep,
    name: Annotated[str, Form()],
    color: Annotated[str, Form()],
    score: Annotated[int, Form()],
    icon: Annotated[str, Form()] = "",
):
    cat = catalog.create_category(session, name, icon, color, score)
    return _redirect("/settings/categories", f"Added {cat.name}")


@router.post("/categories/{category_id}")
def edit_category(
    session: SessionDep,
    category_id: int,
    name: Annotated[str, Form()],
    color: Annotated[str, Form()],
    score: Annotated[int, Form()],
    icon: Annotated[str, Form()] = "",
):
    cat = catalog.update_category(session, category_id, name, icon, color, score)
    return _redirect("/settings/categories", f"Saved {cat.name}")


@router.post("/categories/{category_id}/move")
def reorder_category(session: SessionDep, category_id: int, direction: Annotated[int, Form()]):
    catalog.move_category(session, category_id, -1 if direction < 0 else 1)
    return RedirectResponse(f"/settings/categories#cat-{category_id}", status_code=303)


@router.post("/categories/{category_id}/archive")
def archive_category(session: SessionDep, category_id: int, archived: Annotated[bool, Form()]):
    catalog.set_archived(session, category_id, archived)
    return _redirect("/settings/categories", "Archived" if archived else "Restored")


@router.post("/categories/{category_id}/delete")
def remove_category(session: SessionDep, category_id: int):
    catalog.delete_category(session, category_id)
    return _redirect("/settings/categories", "Category deleted")


# --- goals ----------------------------------------------------------------


@router.get("/goals", response_class=HTMLResponse)
def goals_page(request: Request, session: SessionDep, notice: str | None = None):
    return templates.TemplateResponse(
        request,
        "settings_goals.html",
        {
            "goals": catalog.all_goals(session),
            "categories": active_categories(session),
            "notice": notice,
        },
    )


@router.post("/goals")
def add_goal(
    session: SessionDep,
    category_id: Annotated[int, Form()],
    comparator: Annotated[str, Form()],
    hours: Annotated[float, Form()],
    period: Annotated[str, Form()],
):
    catalog.create_goal(session, category_id, comparator, hours, period)
    return _redirect("/settings/goals", "Goal added")


@router.post("/goals/{goal_id}/active")
def toggle_goal(session: SessionDep, goal_id: int, active: Annotated[bool, Form()]):
    catalog.set_goal_active(session, goal_id, active)
    return _redirect("/settings/goals", "Goal resumed" if active else "Goal paused")


@router.post("/goals/{goal_id}/delete")
def remove_goal(session: SessionDep, goal_id: int):
    catalog.delete_goal(session, goal_id)
    return _redirect("/settings/goals", "Goal deleted")


# --- export ---------------------------------------------------------------


@router.get("/export.csv")
def export(
    session: SessionDep,
    tz: TzDep,
    start: str | None = None,
    end: str | None = None,
):
    first = local_to_utc(_date(start), time(0), tz) if start else None
    last = local_to_utc(_date(end) + timedelta(days=1), time(0), tz) if end else None
    name = f"fifteen-minutes-{start or 'all'}-{end or 'today'}.csv"
    return StreamingResponse(
        catalog.export_csv(session, tz, first, last),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
