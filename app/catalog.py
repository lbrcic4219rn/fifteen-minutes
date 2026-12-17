"""Managing categories and goals, and exporting entries."""

import csv
import io
import re
from collections.abc import Iterator
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Category, Entry, Goal
from app.services import ValidationError
from app.slots import SLOT

COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
MAX_GOAL_HOURS = 24 * 31


# --- categories -----------------------------------------------------------


def all_categories(session: Session) -> list[Category]:
    return list(session.scalars(select(Category).order_by(Category.sort_order, Category.id)))


def entry_counts(session: Session) -> dict[int, int]:
    rows = session.execute(select(Entry.category_id, func.count()).group_by(Entry.category_id))
    return {cat_id: n for cat_id, n in rows}


def _clean_category(
    session: Session, name: str, icon: str, color: str, score: int, own_id: int | None = None
) -> tuple[str, str, str, int]:
    name = name.strip()
    icon = icon.strip()
    if not name:
        raise ValidationError("Category name can't be empty")
    if len(name) > 60:
        raise ValidationError("Category name can be at most 60 characters")
    if len(icon) > 16:
        raise ValidationError("Icon is too long; use one emoji")
    if not COLOR_RE.match(color):
        raise ValidationError("Color must look like #2563eb")
    if score not in (-2, -1, 0, 1, 2):
        raise ValidationError("Score must be between -2 and +2")
    clash = session.scalars(
        select(Category).where(func.lower(Category.name) == name.lower())
    ).first()
    if clash is not None and clash.id != own_id:
        raise ValidationError(f"A category called {name!r} already exists")
    return name, icon, color.lower(), score


def create_category(session: Session, name: str, icon: str, color: str, score: int) -> Category:
    name, icon, color, score = _clean_category(session, name, icon, color, score)
    last = session.scalar(select(func.max(Category.sort_order))) or 0
    cat = Category(name=name, icon=icon, color=color, score=score, sort_order=last + 1)
    session.add(cat)
    session.commit()
    return cat


def _get_category(session: Session, category_id: int) -> Category:
    cat = session.get(Category, category_id)
    if cat is None:
        raise ValidationError("Unknown category")
    return cat


def update_category(
    session: Session, category_id: int, name: str, icon: str, color: str, score: int
) -> Category:
    cat = _get_category(session, category_id)
    cat.name, cat.icon, cat.color, cat.score = _clean_category(
        session, name, icon, color, score, own_id=cat.id
    )
    session.commit()
    return cat


def set_archived(session: Session, category_id: int, archived: bool) -> None:
    cat = _get_category(session, category_id)
    if archived and not cat.archived:
        active = session.scalar(
            select(func.count()).select_from(Category).where(Category.archived.is_(False))
        )
        if active <= 1:
            raise ValidationError("Keep at least one active category")
    cat.archived = archived
    session.commit()


def move_category(session: Session, category_id: int, direction: int) -> None:
    """Swap a category with its neighbour above (-1) or below (+1)."""
    cats = all_categories(session)
    for i, c in enumerate(cats):  # normalise so every position is unique
        c.sort_order = i
    idx = next((i for i, c in enumerate(cats) if c.id == category_id), None)
    if idx is None:
        raise ValidationError("Unknown category")
    other = idx + direction
    if 0 <= other < len(cats):
        cats[idx].sort_order, cats[other].sort_order = other, idx
    session.commit()


def delete_category(session: Session, category_id: int) -> None:
    """Delete a category that has never been logged. Used ones can only be archived, so
    past entries and stats keep their meaning."""
    cat = _get_category(session, category_id)
    if entry_counts(session).get(cat.id):
        raise ValidationError(f"{cat.name!r} has logged time; archive it instead")
    if not cat.archived:
        active = session.scalar(
            select(func.count()).select_from(Category).where(Category.archived.is_(False))
        )
        if active <= 1:
            raise ValidationError("Keep at least one active category")
    session.delete(cat)  # its goals go with it (ON DELETE CASCADE)
    session.commit()


# --- goals ----------------------------------------------------------------


def all_goals(session: Session) -> list[Goal]:
    return list(session.scalars(select(Goal).order_by(Goal.period, Goal.id)))


def create_goal(
    session: Session, category_id: int, comparator: str, hours: float, period: str
) -> Goal:
    _get_category(session, category_id)
    if comparator not in ("gte", "lte"):
        raise ValidationError("Pick 'at least' or 'at most'")
    if period not in ("day", "week", "month"):
        raise ValidationError("Pick a day, week or month")
    if not 0 < hours <= MAX_GOAL_HOURS:
        raise ValidationError("Hours must be more than 0")
    goal = Goal(category_id=category_id, comparator=comparator, hours=hours, period=period)
    session.add(goal)
    session.commit()
    return goal


def _get_goal(session: Session, goal_id: int) -> Goal:
    goal = session.get(Goal, goal_id)
    if goal is None:
        raise ValidationError("Unknown goal")
    return goal


def set_goal_active(session: Session, goal_id: int, active: bool) -> None:
    _get_goal(session, goal_id).active = active
    session.commit()


def delete_goal(session: Session, goal_id: int) -> None:
    session.delete(_get_goal(session, goal_id))
    session.commit()


# --- CSV export -----------------------------------------------------------

CSV_COLUMNS = [
    "date",
    "start",
    "end",
    "slot_start_utc",
    "category",
    "score",
    "note",
    "source",
]


def _safe(value: str) -> str:
    """Stop spreadsheet apps from running a note as a formula (CSV injection)."""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def export_csv(
    session: Session, tz: ZoneInfo, start: datetime | None, end: datetime | None
) -> Iterator[str]:
    query = select(Entry).order_by(Entry.slot_start)
    if start is not None:
        query = query.where(Entry.slot_start >= start)
    if end is not None:
        query = query.where(Entry.slot_start < end)

    buf = io.StringIO()
    writer = csv.writer(buf)

    def flush() -> str:
        text = buf.getvalue()
        buf.seek(0)
        buf.truncate()
        return text

    writer.writerow(CSV_COLUMNS)
    yield flush()
    for e in session.scalars(query).yield_per(500):
        local = e.slot_start.astimezone(tz)
        writer.writerow(
            [
                local.date().isoformat(),
                local.strftime("%H:%M"),
                (e.slot_start + SLOT).astimezone(tz).strftime("%H:%M"),
                e.slot_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                _safe(e.category.name),
                e.category.score,
                _safe(e.note),
                e.source,
            ]
        )
        yield flush()
