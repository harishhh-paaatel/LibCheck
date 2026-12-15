from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.models.base import UTCDateTime

IST = timezone(timedelta(hours=5, minutes=30))


def test_converts_other_timezones_to_utc_on_save():
    stored = UTCDateTime().process_bind_param(datetime(2026, 1, 1, 12, 0, tzinfo=IST), None)
    assert stored == datetime(2026, 1, 1, 6, 30)  # naive, but in UTC


def test_returns_timezone_aware_utc():
    loaded = UTCDateTime().process_result_value(datetime(2026, 1, 1, 6, 30), None)
    assert loaded == datetime(2026, 1, 1, 6, 30, tzinfo=UTC)


def test_refuses_naive_datetimes():
    with pytest.raises(ValueError):
        UTCDateTime().process_bind_param(datetime(2026, 1, 1), None)
