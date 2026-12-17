from datetime import datetime
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Entry
from app.services import (
    active_categories,
    active_snooze,
    apply_snooze_prefills,
    current_night,
    load_sleep_config,
    log_slot,
    pending_slots,
    previous_entry,
)
from app.slots import floor_slot
from app.web import get_now, get_tz, parse_slot, slot_key, templates

router = APIRouter()

SessionDep = Annotated[Session, Depends(get_session)]
NowDep = Annotated[datetime, Depends(get_now)]
TzDep = Annotated[ZoneInfo, Depends(get_tz)]


@router.get("/log", response_class=HTMLResponse)
def log_page(
    request: Request,
    session: SessionDep,
    now: NowDep,
    tz: TzDep,
    slot: str | None = None,
    logged: str | None = None,
):
    apply_snooze_prefills(session, now, tz)
    pending = pending_slots(session, now, tz)
    if slot:
        target = parse_slot(slot)
    elif pending:
        target = pending[0]
    else:
        target = None

    just_logged = session.get(Entry, parse_slot(logged)) if logged else None
    existing = session.get(Entry, target) if target else None
    previous = previous_entry(session, target) if target else None
    sleep = load_sleep_config(session)
    night = current_night(now, tz)
    return templates.TemplateResponse(
        request,
        "log.html",
        {
            "target": target,
            "existing": existing,
            "previous": previous,
            "pending_count": len([p for p in pending if p != target]),
            "categories": active_categories(session),
            "just_logged": just_logged,
            "current_slot": floor_slot(now),
            "today": now.astimezone(tz).date().isoformat(),
            "tonight_window": sleep.overrides.get(night, sleep.default),
            "snooze": active_snooze(session, now),
        },
    )


@router.post("/log")
def log_submit(
    session: SessionDep,
    now: NowDep,
    slot: Annotated[str, Form()],
    category_id: Annotated[int, Form()],
    note: Annotated[str, Form()] = "",
):
    target = parse_slot(slot)
    log_slot(session, target, category_id, note, "manual", now)
    return RedirectResponse(f"/log?logged={slot_key(target)}", status_code=303)
