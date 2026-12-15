from datetime import UTC, datetime, timedelta

import pytest

from app.services.fine_rules import calculate_fine_paise, days_late

DUE = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
PER_DAY = 500  # Rs 5
CAP = 50_000  # Rs 500


def fine(returned_at):
    return calculate_fine_paise(DUE, returned_at, PER_DAY, CAP)


def test_on_time_is_free():
    assert fine(DUE - timedelta(days=3)) == 0
    assert fine(DUE) == 0


def test_within_first_24_hours_late_is_free():
    assert fine(DUE + timedelta(hours=23, minutes=59)) == 0


def test_one_day_late_is_rs_5():
    assert fine(DUE + timedelta(days=1)) == 500


def test_ten_days_late_is_rs_50():
    assert fine(DUE + timedelta(days=10)) == 5_000


def test_99_days_late_is_just_under_the_cap():
    assert fine(DUE + timedelta(days=99)) == 49_500


def test_exactly_at_the_cap():
    assert fine(DUE + timedelta(days=100)) == 50_000


def test_beyond_the_cap_stays_at_rs_500():
    assert fine(DUE + timedelta(days=101)) == 50_000
    assert fine(DUE + timedelta(days=5000)) == 50_000


def test_money_is_integer_paise():
    assert isinstance(fine(DUE + timedelta(days=2)), int)


@pytest.mark.parametrize(("hours", "expected"), [(0, 0), (24, 1), (47, 1), (48, 2), (-5, 0)])
def test_days_late_counts_whole_24_hour_periods(hours, expected):
    assert days_late(DUE, DUE + timedelta(hours=hours)) == expected
