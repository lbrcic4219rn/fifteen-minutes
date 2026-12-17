from datetime import datetime, time, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.db import get_session
from app.services import ValidationError, create_snooze, end_snooze, snooze_end_for_until
from app.web import get_now, get_tz

router = APIRouter(prefix="/snooze")

SessionDep = Annotated[Session, Depends(get_session)]
NowDep = Annotated[datetime, Depends(get_now)]
TzDep = Annotated[ZoneInfo, Depends(get_tz)]

QUICK_MINUTES = {30, 60, 120}


def _back(next_url: str) -> str:
    # Only redirect within this app.
    return next_url if next_url.startswith("/") and not next_url.startswith("//") else "/log"


@router.post("")
def start_snooze(
    session: SessionDep,
    now: NowDep,
    tz: TzDep,
    minutes: Annotated[int | None, Form()] = None,
    until: Annotated[str, Form()] = "",
    category_id: Annotated[str, Form()] = "",
    next: Annotated[str, Form()] = "/log",
):
    if minutes is not None:
        if minutes not in QUICK_MINUTES:
            raise ValidationError("Unknown snooze length")
        end = now + timedelta(minutes=minutes)
    elif until:
        try:
            end = snooze_end_for_until(time.fromisoformat(until), now, tz)
        except ValueError as e:
            raise ValidationError(f"Invalid time: {until!r}") from e
    else:
        raise ValidationError("Pick how long to snooze")
    create_snooze(session, now, end, tz, int(category_id) if category_id else None)
    return RedirectResponse(_back(next), status_code=303)


@router.post("/end")
def stop_snooze(
    session: SessionDep,
    now: NowDep,
    tz: TzDep,
    next: Annotated[str, Form()] = "/log",
):
    end_snooze(session, now, tz)
    return RedirectResponse(_back(next), status_code=303)
