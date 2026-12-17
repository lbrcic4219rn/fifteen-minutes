from datetime import date, datetime, timedelta
from typing import Annotated
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.charts import trend_chart, x_labels
from app.db import get_session
from app.services import ValidationError
from app.stats import WIDGETS, build_dashboard, goal_progress, load_widgets, save_widgets
from app.web import get_now, get_tz, templates

router = APIRouter(prefix="/dashboard")

SessionDep = Annotated[Session, Depends(get_session)]
NowDep = Annotated[datetime, Depends(get_now)]
TzDep = Annotated[ZoneInfo, Depends(get_tz)]

PRESETS = {"today": 1, "7d": 7, "30d": 30, "90d": 90}
PRESET_LABELS = {"today": "Today", "7d": "7 days", "30d": "30 days", "90d": "90 days"}

LEVELS = [
    (2, "Very productive"),
    (1, "Productive"),
    (0, "Neutral"),
    (-1, "Unproductive"),
    (-2, "Very unproductive"),
]


def _resolve_range(
    preset: str, start: str | None, end: str | None, today: date
) -> tuple[str, date, date]:
    if preset == "custom":
        try:
            first, last = date.fromisoformat(start or ""), date.fromisoformat(end or "")
        except ValueError as e:
            raise ValidationError("Pick a start and end date") from e
        first, last = sorted((first, last))
        return preset, first, min(last, today)
    days = PRESETS.get(preset)
    if days is None:
        raise ValidationError("Unknown range")
    return preset, today - timedelta(days=days - 1), today


@router.get("", response_class=HTMLResponse)
def dashboard_page(
    request: Request,
    session: SessionDep,
    now: NowDep,
    tz: TzDep,
    range: str = "7d",
    start: str | None = None,
    end: str | None = None,
):
    today = now.astimezone(tz).date()
    preset, first, last = _resolve_range(range, start, end, today)
    dash = build_dashboard(session, first, last, tz, now)
    widgets = load_widgets(session)
    query = urlencode(
        {"range": preset, **({"start": first, "end": last} if preset == "custom" else {})}
    )
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "dash": dash,
            "trend": trend_chart(dash.days) if len(dash.days) > 1 else None,
            "x_labels": x_labels(dash.days),
            "goals": goal_progress(session, now, tz) if widgets["goals"] else [],
            "widgets": widgets,
            "widget_names": WIDGETS,
            "levels": LEVELS,
            "preset": preset,
            "presets": PRESET_LABELS,
            "query": query,
            "today": today,
        },
    )


@router.post("/widgets")
async def update_widgets(request: Request, session: SessionDep, query: Annotated[str, Form()] = ""):
    form = await request.form()
    save_widgets(session, {k for k in WIDGETS if form.get(k)})
    return RedirectResponse(f"/dashboard?{query}" if query else "/dashboard", status_code=303)
