"""Shared web plumbing: templates, filters, request-scoped dependencies."""

from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi.templating import Jinja2Templates

from app.config import get_settings
from app.services import ValidationError
from app.slots import SLOT, floor_slot

HERE = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=HERE / "templates")


def get_now() -> datetime:
    """Current time; overridden in tests."""
    return datetime.now(UTC)


def get_tz() -> ZoneInfo:
    return get_settings().zone


def slot_key(dt: datetime) -> str:
    """Compact URL/form representation of a slot, e.g. 2026-12-17T09:00Z."""
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%MZ")


def parse_slot(value: str) -> datetime:
    try:
        dt = datetime.fromisoformat(value)
    except ValueError as e:
        raise ValidationError("Invalid slot") from e
    if dt.tzinfo is None:
        raise ValidationError("Slot must include a timezone")
    dt = dt.astimezone(UTC)
    if floor_slot(dt) != dt:
        raise ValidationError("Slot must start on a 15-minute boundary")
    return dt


def _hm(dt: datetime) -> str:
    return dt.astimezone(get_tz()).strftime("%H:%M")


def _slot_range(dt: datetime) -> str:
    return f"{_hm(dt)}–{_hm(dt + SLOT)}"


def _long_date(dt: datetime) -> str:
    return dt.astimezone(get_tz()).strftime("%a %-d %b")


templates.env.filters["hm"] = _hm
templates.env.filters["slot_range"] = _slot_range
templates.env.filters["long_date"] = _long_date
templates.env.filters["slot_key"] = slot_key
