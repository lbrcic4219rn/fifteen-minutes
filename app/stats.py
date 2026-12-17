"""Aggregations for the dashboard. Pure reads; no writes."""

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Category, Goal, Setting
from app.seed import DEFAULT_SETTINGS
from app.services import entries_between, load_sleep_config
from app.slots import SLOT, day_bounds, day_slots, local_to_utc

SCORES = (-2, -1, 0, 1, 2)
ROLLING_DAYS = 7
MAX_RANGE_DAYS = 366


def score_to_pct(avg_score: float) -> float:
    """Map an average category score in [-2, 2] to 0-100."""
    return (avg_score + 2) * 25


# --- per-day stats --------------------------------------------------------


@dataclass
class DayStat:
    day: date
    awake: int = 0  # awake slots that have ended
    logged: int = 0  # of those, how many have an entry
    score_total: int = 0
    levels: Counter = field(default_factory=Counter)  # score -> slots
    rolling: float | None = None  # slot-weighted score over the last 7 days

    @property
    def score(self) -> float | None:
        return score_to_pct(self.score_total / self.logged) if self.logged else None

    @property
    def coverage(self) -> float | None:
        return 100 * self.logged / self.awake if self.awake else None

    @property
    def productive_hours(self) -> float:
        return (self.levels[1] + self.levels[2]) / 4


@dataclass
class HeatCell:
    state: str  # "sleep" | "future" | "empty" | "logged"
    start: datetime | None = None
    score: int | None = None
    category: str = ""
    icon: str = ""
    note: str = ""


@dataclass
class HeatRow:
    day: date
    cells: list[HeatCell]


@dataclass
class CategoryTotal:
    category: Category
    slots: int

    @property
    def hours(self) -> float:
        return self.slots / 4


@dataclass
class GoalProgress:
    goal: Goal
    hours: float
    period_label: str
    status: str  # done | on_track | behind | ok | close | over

    @property
    def pct(self) -> float:
        return min(100.0, 100 * self.hours / self.goal.hours) if self.goal.hours else 100.0

    @property
    def tone(self) -> str:
        return {
            "done": "good",
            "on_track": "good",
            "ok": "good",
            "behind": "warning",
            "close": "warning",
            "over": "critical",
        }[self.status]

    @property
    def label(self) -> str:
        return {
            "done": "✓ Done",
            "on_track": "↗ On track",
            "behind": "⚠ Behind",
            "ok": "✓ Within limit",
            "close": "⚠ Close to limit",
            "over": "✕ Over limit",
        }[self.status]


@dataclass
class Dashboard:
    start: date
    end: date
    days: list[DayStat]
    categories: list[CategoryTotal]
    heat_columns: list[str]
    heat_rows: list[HeatRow]

    @property
    def logged(self) -> int:
        return sum(d.logged for d in self.days)

    @property
    def awake(self) -> int:
        return sum(d.awake for d in self.days)

    @property
    def score(self) -> float | None:
        return (
            score_to_pct(sum(d.score_total for d in self.days) / self.logged)
            if self.logged
            else None
        )

    @property
    def coverage(self) -> float | None:
        return 100 * self.logged / self.awake if self.awake else None

    @property
    def logged_hours(self) -> float:
        return self.logged / 4

    @property
    def productive_hours(self) -> float:
        return sum(d.productive_hours for d in self.days)

    @property
    def max_category_hours(self) -> float:
        return max((c.hours for c in self.categories), default=0)

    @property
    def max_day_hours(self) -> float:
        return max((d.logged / 4 for d in self.days), default=0)


def build_dashboard(
    session: Session, start: date, end: date, tz: ZoneInfo, now: datetime
) -> Dashboard:
    if end < start:
        start, end = end, start
    if (end - start).days >= MAX_RANGE_DAYS:
        start = end - timedelta(days=MAX_RANGE_DAYS - 1)

    # Load a week before the range too, for the rolling average.
    load_start = start - timedelta(days=ROLLING_DAYS - 1)
    lo, _ = day_bounds(load_start, tz)
    _, hi = day_bounds(end, tz)
    entries = entries_between(session, lo, hi)
    sleep = load_sleep_config(session)

    all_days: list[DayStat] = []
    heat_by_day: list[tuple[date, dict[str, HeatCell]]] = []
    awake_times: set[str] = set()
    cat_slots: Counter = Counter()
    categories: dict[int, Category] = {}

    d = load_start
    while d <= end:
        stat = DayStat(d)
        cells: dict[str, HeatCell] = {}
        in_range = d >= start
        for s in day_slots(d, tz):
            key = s.astimezone(tz).strftime("%H:%M")
            if sleep.asleep(s, tz):
                cells[key] = HeatCell("sleep", s)
                continue
            if in_range:
                awake_times.add(key)
            if s + SLOT > now:
                cells[key] = HeatCell("future", s)
                continue
            stat.awake += 1
            entry = entries.get(s)
            if entry is None:
                cells[key] = HeatCell("empty", s)
                continue
            cat = entry.category
            stat.logged += 1
            stat.score_total += cat.score
            stat.levels[cat.score] += 1
            cells[key] = HeatCell("logged", s, cat.score, cat.name, cat.icon, entry.note)
            if in_range:
                cat_slots[cat.id] += 1
                categories[cat.id] = cat
        all_days.append(stat)
        if in_range:
            heat_by_day.append((d, cells))
        d += timedelta(days=1)

    # Rolling slot-weighted score over the last 7 days (including the day itself).
    for i, stat in enumerate(all_days):
        window = all_days[max(0, i - ROLLING_DAYS + 1) : i + 1]
        n = sum(w.logged for w in window)
        stat.rolling = score_to_pct(sum(w.score_total for w in window) / n) if n else None

    # Heatmap columns: every time of day that is awake on at least one day in range.
    columns = sorted(awake_times)
    heat = [
        HeatRow(day, [cells.get(k, HeatCell("sleep")) for k in columns])
        for day, cells in heat_by_day
    ]

    totals = sorted(
        (CategoryTotal(categories[cid], n) for cid, n in cat_slots.items()),
        key=lambda c: (-c.slots, c.category.sort_order),
    )
    return Dashboard(
        start=start,
        end=end,
        days=[s for s in all_days if s.day >= start],
        categories=totals,
        heat_columns=columns,
        heat_rows=heat,
    )


# --- goals ----------------------------------------------------------------


def period_bounds(period: str, now: datetime, tz: ZoneInfo) -> tuple[datetime, datetime, str]:
    today = now.astimezone(tz).date()
    if period == "day":
        first, last, label = today, today + timedelta(days=1), "today"
    elif period == "week":
        first = today - timedelta(days=today.weekday())  # Monday
        last, label = first + timedelta(days=7), "this week"
    elif period == "month":
        first = today.replace(day=1)
        last = (first + timedelta(days=32)).replace(day=1)
        label = "this month"
    else:
        raise ValueError(f"unknown period {period!r}")
    return (
        local_to_utc(first, datetime.min.time(), tz),
        local_to_utc(last, datetime.min.time(), tz),
        label,
    )


def goal_progress(session: Session, now: datetime, tz: ZoneInfo) -> list[GoalProgress]:
    goals = session.scalars(
        select(Goal).where(Goal.active.is_(True)).order_by(Goal.period, Goal.id)
    ).all()
    result = []
    for goal in goals:
        start, end, label = period_bounds(goal.period, now, tz)
        slots = sum(
            1
            for e in entries_between(session, start, min(end, now)).values()
            if e.category_id == goal.category_id
        )
        hours = slots / 4
        if goal.comparator == "gte":
            if hours >= goal.hours:
                status = "done"
            else:
                elapsed = (now - start) / (end - start)
                status = "on_track" if hours >= goal.hours * elapsed else "behind"
        else:
            if hours > goal.hours:
                status = "over"
            elif hours >= 0.8 * goal.hours:
                status = "close"
            else:
                status = "ok"
        result.append(GoalProgress(goal, hours, label, status))
    return result


# --- dashboard widget toggles ---------------------------------------------

WIDGETS: dict[str, str] = {
    "score_trend": "Daily score + trend",
    "time_per_category": "Time per category",
    "heatmap": "Day heatmap",
    "goals": "Goals",
    "coverage": "Coverage",
}


def load_widgets(session: Session) -> dict[str, bool]:
    setting = session.get(Setting, "dashboard_widgets")
    stored = setting.value if setting else {}
    defaults = DEFAULT_SETTINGS["dashboard_widgets"]
    return {k: bool(stored.get(k, defaults.get(k, True))) for k in WIDGETS}


def save_widgets(session: Session, enabled: set[str]) -> None:
    value = {k: k in enabled for k in WIDGETS}
    setting = session.get(Setting, "dashboard_widgets")
    if setting is None:
        session.add(Setting(key="dashboard_widgets", value=value))
    else:
        setting.value = value
    session.commit()


def all_categories(session: Session) -> list[Category]:
    return list(session.scalars(select(Category).order_by(Category.sort_order, Category.id)))
