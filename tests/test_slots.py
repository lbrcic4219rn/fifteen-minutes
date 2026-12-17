from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.slots import (
    SLOT,
    SleepWindow,
    awake_slots,
    day_slots,
    floor_slot,
    is_asleep,
    is_snoozed,
    iter_slots,
    local_to_utc,
    night_interval,
    previous_slot,
)

TZ = ZoneInfo("Europe/Belgrade")
DEFAULT = SleepWindow(time(23, 0), time(7, 0))
NO_OVERRIDES: dict = {}


def local(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=TZ)


# --- flooring -------------------------------------------------------------


@pytest.mark.parametrize(
    ("minute", "second", "expected_minute"),
    [(0, 0, 0), (14, 59, 0), (15, 0, 15), (29, 1, 15), (44, 30, 30), (59, 59, 45)],
)
def test_floor_slot(minute, second, expected_minute):
    got = floor_slot(local(2026, 12, 17, 10, minute).replace(second=second, microsecond=123))
    assert got == local(2026, 12, 17, 10, expected_minute).astimezone(UTC)
    assert got.tzinfo is UTC


def test_floor_slot_rejects_naive():
    with pytest.raises(ValueError):
        floor_slot(datetime(2026, 12, 17, 10, 7))


def test_previous_slot_is_the_one_that_just_ended():
    assert previous_slot(local(2026, 12, 17, 10, 15)) == local(2026, 12, 17, 10, 0)
    assert previous_slot(local(2026, 12, 17, 10, 16)) == local(2026, 12, 17, 10, 0)
    assert previous_slot(local(2026, 12, 17, 0, 5)) == local(2026, 12, 16, 23, 45)


def test_iter_slots_half_open():
    slots = list(iter_slots(local(2026, 12, 17, 14), local(2026, 12, 17, 16)))
    assert len(slots) == 8
    assert slots[0] == local(2026, 12, 17, 14)
    assert slots[-1] == local(2026, 12, 17, 15, 45)


# --- days and DST ---------------------------------------------------------


def test_normal_day_has_96_slots():
    slots = day_slots(date(2026, 12, 17), TZ)
    assert len(slots) == 96
    assert slots[0] == local(2026, 12, 17, 0)
    assert all(b - a == SLOT for a, b in zip(slots, slots[1:], strict=False))


def test_spring_forward_day_has_92_slots():
    assert len(day_slots(date(2027, 3, 28), TZ)) == 92


def test_fall_back_day_has_100_slots():
    assert len(day_slots(date(2027, 10, 31), TZ)) == 100


def test_slots_stay_aligned_across_dst():
    for d in (date(2027, 3, 28), date(2027, 10, 31)):
        for s in day_slots(d, TZ):
            assert s.astimezone(TZ).minute % 15 == 0


# --- sleep ----------------------------------------------------------------


def test_night_interval_crossing_midnight():
    start, end = night_interval(date(2026, 12, 17), DEFAULT, TZ)
    assert start == local(2026, 12, 17, 23)
    assert end == local(2026, 12, 18, 7)


def test_night_interval_bedtime_after_midnight_belongs_to_previous_evening():
    start, end = night_interval(date(2026, 12, 17), SleepWindow(time(1, 0), time(9, 0)), TZ)
    assert start == local(2026, 12, 18, 1)
    assert end == local(2026, 12, 18, 9)


def test_night_interval_equal_times_means_no_sleep():
    start, end = night_interval(date(2026, 12, 17), SleepWindow(time(7), time(7)), TZ)
    assert start == end


def test_night_interval_across_dst_is_one_hour_shorter():
    start, end = night_interval(date(2027, 3, 27), DEFAULT, TZ)
    assert end - start == timedelta(hours=7)


@pytest.mark.parametrize(
    ("when", "asleep"),
    [
        (local(2026, 12, 17, 22, 45), False),
        (local(2026, 12, 17, 23, 0), True),
        (local(2026, 12, 18, 0, 0), True),
        (local(2026, 12, 18, 6, 45), True),
        (local(2026, 12, 18, 7, 0), False),
        (local(2026, 12, 17, 3, 0), True),  # previous night still applies
        (local(2026, 12, 17, 12, 0), False),
    ],
)
def test_is_asleep_default_window(when, asleep):
    assert is_asleep(floor_slot(when), DEFAULT, NO_OVERRIDES, TZ) is asleep


def test_override_changes_only_its_own_night():
    late_night = {date(2026, 12, 17): SleepWindow(time(1, 30), time(9, 0))}
    # Night of the 17th: awake until 01:30, sleeps in until 09:00.
    assert not is_asleep(floor_slot(local(2026, 12, 17, 23, 30)), DEFAULT, late_night, TZ)
    assert not is_asleep(floor_slot(local(2026, 12, 18, 1, 15)), DEFAULT, late_night, TZ)
    assert is_asleep(floor_slot(local(2026, 12, 18, 1, 30)), DEFAULT, late_night, TZ)
    assert is_asleep(floor_slot(local(2026, 12, 18, 8, 45)), DEFAULT, late_night, TZ)
    assert not is_asleep(floor_slot(local(2026, 12, 18, 9, 0)), DEFAULT, late_night, TZ)
    # Night of the 18th is back to default.
    assert is_asleep(floor_slot(local(2026, 12, 18, 23, 0)), DEFAULT, late_night, TZ)


def test_non_aligned_bedtime():
    window = SleepWindow(time(23, 10), time(7, 0))
    assert not is_asleep(local(2026, 12, 17, 23, 0), window, NO_OVERRIDES, TZ)
    assert is_asleep(local(2026, 12, 17, 23, 15), window, NO_OVERRIDES, TZ)


def test_awake_slots_default_is_16_hours():
    assert len(awake_slots(date(2026, 12, 17), DEFAULT, NO_OVERRIDES, TZ)) == 16 * 4


def test_awake_slots_on_fall_back_day():
    # The extra hour on 2027-10-31 falls at 02:00-03:00, i.e. during sleep.
    assert len(awake_slots(date(2027, 10, 31), DEFAULT, NO_OVERRIDES, TZ)) == 16 * 4


def test_sleep_window_from_setting():
    assert SleepWindow.from_setting({"sleep_start": "23:00", "wake_time": "07:00"}) == DEFAULT


# --- snooze ---------------------------------------------------------------


def test_is_snoozed_half_open():
    snoozes = [(local(2026, 12, 17, 18), local(2026, 12, 17, 20))]
    assert not is_snoozed(local(2026, 12, 17, 17, 45), snoozes)
    assert is_snoozed(local(2026, 12, 17, 18), snoozes)
    assert is_snoozed(local(2026, 12, 17, 19, 45), snoozes)
    assert not is_snoozed(local(2026, 12, 17, 20), snoozes)
    assert not is_snoozed(local(2026, 12, 17, 18), [])


def test_local_to_utc_in_dst_gap_shifts_forward():
    # 02:30 does not exist on 2027-03-28 in Belgrade; it becomes 03:30 CEST.
    got = local_to_utc(date(2027, 3, 28), time(2, 30), TZ)
    assert got.astimezone(TZ).hour == 3
