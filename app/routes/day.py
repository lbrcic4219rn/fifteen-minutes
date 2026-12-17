from datetime import date, datetime, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.db import get_session
from app.services import (
    ValidationError,
    active_categories,
    active_snooze,
    apply_snooze_prefills,
    build_day,
    clear_range,
    fill_range,
)
from app.web import get_now, get_tz, parse_slot, templates

router = APIRouter()

SessionDep = Annotated[Session, Depends(get_session)]
NowDep = Annotated[datetime, Depends(get_now)]
TzDep = Annotated[ZoneInfo, Depends(get_tz)]


def _parse_day(value: str | None, now: datetime, tz: ZoneInfo) -> date:
    if not value:
        return now.astimezone(tz).date()
    try:
        return date.fromisoformat(value)
    except ValueError as e:
        raise ValidationError("Invalid date") from e


@router.get("/day", response_class=HTMLResponse)
def day_page(
    request: Request,
    session: SessionDep,
    now: NowDep,
    tz: TzDep,
    date: str | None = None,
):
    day = _parse_day(date, now, tz)
    apply_snooze_prefills(session, now, tz)
    today = now.astimezone(tz).date()
    return templates.TemplateResponse(
        request,
        "day.html",
        {
            "view": build_day(session, day, tz, now),
            "categories": active_categories(session),
            "prev_day": (day - timedelta(days=1)).isoformat(),
            "next_day": (day + timedelta(days=1)).isoformat() if day < today else None,
            "is_today": day == today,
            "snooze": active_snooze(session, now),
        },
    )


@router.post("/day/fill")
def day_fill(
    session: SessionDep,
    now: NowDep,
    tz: TzDep,
    first: Annotated[str, Form()],
    last: Annotated[str, Form()],
    category_id: Annotated[int, Form()],
    day: Annotated[str, Form()],
    note: Annotated[str, Form()] = "",
):
    fill_range(session, parse_slot(first), parse_slot(last), category_id, note, tz, now)
    return RedirectResponse(f"/day?date={day}", status_code=303)


@router.post("/day/clear")
def day_clear(
    session: SessionDep,
    first: Annotated[str, Form()],
    last: Annotated[str, Form()],
    day: Annotated[str, Form()],
):
    clear_range(session, parse_slot(first), parse_slot(last))
    return RedirectResponse(f"/day?date={day}", status_code=303)
