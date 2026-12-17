"""Idempotent first-run defaults. Safe to call on every startup."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Category, Setting

# (name, score, color, icon)
DEFAULT_CATEGORIES: list[tuple[str, int, str, str]] = [
    ("Deep work", 2, "#2563eb", "💻"),
    ("Learning", 2, "#7c3aed", "📚"),
    ("Exercise", 1, "#16a34a", "🏃"),
    ("Chores", 1, "#65a30d", "🧹"),
    ("Admin / errands", 1, "#0d9488", "📋"),
    ("Meeting", 0, "#0891b2", "👥"),
    ("Commute", 0, "#64748b", "🚌"),
    ("Eating", 0, "#ca8a04", "🍽️"),
    ("Social", 0, "#db2777", "💬"),
    ("Rest", 0, "#94a3b8", "🛋️"),
    ("Entertainment", -1, "#ea580c", "🎮"),
    ("Social media", -2, "#dc2626", "📱"),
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
            Category(name=name, score=score, color=color, icon=icon, sort_order=i)
            for i, (name, score, color, icon) in enumerate(DEFAULT_CATEGORIES)
        )
    for key, value in DEFAULT_SETTINGS.items():
        if session.get(Setting, key) is None:
            session.add(Setting(key=key, value=value))
    session.commit()
