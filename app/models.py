from datetime import UTC, datetime, time
from datetime import date as Date_
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    String,
    Time,
    TypeDecorator,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class UTCDateTime(TypeDecorator):
    """Stores naive UTC in the DB; always returns timezone-aware UTC datetimes.

    Rejects naive datetimes on write so local times can never sneak in unconverted.
    """

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetime passed to UTCDateTime column")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=UTC)


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


SCORE_COLORS = {
    -2: "var(--lvl-n2)",
    -1: "var(--lvl-n1)",
    0: "var(--lvl-0)",
    1: "var(--lvl-p1)",
    2: "var(--lvl-p2)",
}


class Category(Base):
    __tablename__ = "categories"
    __table_args__ = (CheckConstraint("score BETWEEN -2 AND 2", name="score_range"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    icon: Mapped[str] = mapped_column(String(16), default="")
    score: Mapped[int] = mapped_column(default=0)
    sort_order: Mapped[int] = mapped_column(default=0)
    archived: Mapped[bool] = mapped_column(default=False)

    @property
    def color(self) -> str:
        """CSS color for this category, set by its score (red -2 ... gray 0 ... blue +2).

        A CSS variable, so it follows the light/dark theme (see style.css)."""
        return SCORE_COLORS[self.score]


class Entry(Base):
    """What was done during one 15-minute slot."""

    __tablename__ = "entries"
    __table_args__ = (
        CheckConstraint(
            "source IN ('manual', 'notification', 'range', 'snooze')", name="source_valid"
        ),
    )

    slot_start: Mapped[datetime] = mapped_column(UTCDateTime, primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="RESTRICT"))
    note: Mapped[str] = mapped_column(String(500), default="")
    source: Mapped[str] = mapped_column(String(16), default="manual")
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    category: Mapped[Category] = relationship(lazy="joined")


class Snooze(Base):
    __tablename__ = "snoozes"
    __table_args__ = (CheckConstraint('"end" > start', name="end_after_start"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    start: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    end: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    # When set, slots covered by the snooze are auto-logged with this category.
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    category: Mapped[Category | None] = relationship(lazy="joined")


class SleepOverride(Base):
    """Overrides the default sleep window for the night that starts on `date`."""

    __tablename__ = "sleep_overrides"

    date: Mapped[Date_] = mapped_column(Date, primary_key=True)
    sleep_start: Mapped[time] = mapped_column(Time)
    wake_time: Mapped[time] = mapped_column(Time)


class Goal(Base):
    __tablename__ = "goals"
    __table_args__ = (
        CheckConstraint("period IN ('day', 'week', 'month')", name="period_valid"),
        CheckConstraint("comparator IN ('gte', 'lte')", name="comparator_valid"),
        CheckConstraint("hours >= 0", name="hours_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="CASCADE"))
    period: Mapped[str] = mapped_column(String(8))
    comparator: Mapped[str] = mapped_column(String(4))
    hours: Mapped[float]
    active: Mapped[bool] = mapped_column(default=True)

    category: Mapped[Category] = relationship(lazy="joined")


class Setting(Base):
    """Key/value store for user preferences (JSON values)."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)
