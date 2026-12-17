"""Idempotent first-run defaults. Safe to call on every startup."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Category, Setting

# (name, score, icon)
DEFAULT_CATEGORIES: list[tuple[str, int, str]] = [
    ("Deep work", 2, "💻"),
    ("Learning", 2, "📚"),
    ("Exercise", 1, "🏃"),
    ("Chores", 1, "🧹"),
    ("Admin / errands", 1, "📋"),
    ("Meeting", 0, "👥"),
    ("Commute", 0, "🚌"),
    ("Eating", 0, "🍽️"),
    ("Social", 0, "💬"),
    ("Rest", 0, "🛋️"),
    ("Entertainment", -1, "🎮"),
    ("Social media", -2, "📱"),
]

DEFAULT_SETTINGS: dict[str, object] = {
    # Default sleep window; crosses midnight. Times are local ("HH:MM").
    "sleep_window": {"sleep_start": "23:00", "wake_time": "07:00"},
    "dashboard_widgets": {
        "score_trend": True,
        "time_per_category": True,
        "heatmap": True,
        "goals": True,
        "coverage": True,
    },
}


def seed_defaults(session: Session) -> None:
    if session.scalar(select(func.count()).select_from(Category)) == 0:
        session.add_all(
            Category(name=name, score=score, icon=icon, sort_order=i)
            for i, (name, score, icon) in enumerate(DEFAULT_CATEGORIES)
        )
    for key, value in DEFAULT_SETTINGS.items():
        if session.get(Setting, key) is None:
            session.add(Setting(key=key, value=value))
    session.commit()
