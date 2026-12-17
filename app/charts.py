"""Chart geometry for the dashboard, in percent units.

Line charts render as an SVG with viewBox 0..100 stretched to the container
(`preserveAspectRatio="none"`); strokes use `vector-effect: non-scaling-stroke`, so lines
stay 2px and dots (zero-length round-capped lines) stay round at any size. All text is
HTML positioned in percent, so it never scales with the drawing.
"""

from dataclasses import dataclass

from app.stats import DayStat


@dataclass(frozen=True)
class Point:
    x: float  # 0..100 from the left
    y: float  # 0..100 from the top


@dataclass(frozen=True)
class DayBand:
    """A hover target covering one day of the x axis."""

    left: float
    width: float
    tip: str


@dataclass(frozen=True)
class TrendChart:
    dots: list[Point]
    rolling_path: str  # SVG path "d"; breaks where data is missing
    bands: list[DayBand]
    x_labels: list[tuple[float, str]]


def _x(i: int, n: int) -> float:
    """Centre of day i of n, with half a band of padding at each end."""
    return (i + 0.5) * 100 / n


def _y(score: float) -> float:
    return 100 - score


def _fmt(v: float | None, suffix: str = "") -> str:
    return "–" if v is None else f"{v:.0f}{suffix}"


def x_labels(days: list[DayStat]) -> list[tuple[float, str]]:
    """First, middle and last day (de-duplicated for short ranges)."""
    n = len(days)
    picks = sorted({0, n // 2, n - 1}) if n > 2 else list(range(n))
    return [(_x(i, n), days[i].day.strftime("%-d %b")) for i in picks]


def trend_chart(days: list[DayStat]) -> TrendChart:
    n = len(days)
    dots = [Point(_x(i, n), _y(d.score)) for i, d in enumerate(days) if d.score is not None]

    segments: list[str] = []
    pen_down = False
    for i, d in enumerate(days):
        if d.rolling is None:
            pen_down = False
            continue
        cmd = "L" if pen_down else "M"
        segments.append(f"{cmd}{_x(i, n):.3f},{_y(d.rolling):.3f}")
        pen_down = True

    bands = [
        DayBand(
            left=i * 100 / n,
            width=100 / n,
            tip=(
                f"{_fmt(d.score)} daily score · {_fmt(d.rolling)} 7-day average · "
                f"{d.productive_hours:g} h productive · {d.day.strftime('%a %-d %b')}"
            ),
        )
        for i, d in enumerate(days)
    ]
    return TrendChart(dots, " ".join(segments), bands, x_labels(days))
