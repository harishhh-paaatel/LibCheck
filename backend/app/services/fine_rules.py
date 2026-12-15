"""Pure fine arithmetic. No database, no clock: easy to test."""

from datetime import datetime, timedelta


def days_late(due_at: datetime, returned_at: datetime) -> int:
    """Whole 24-hour periods after the due time. Returned on time or within the first
    24 hours late counts as 0 days late."""
    if returned_at <= due_at:
        return 0
    return (returned_at - due_at) // timedelta(days=1)


def calculate_fine_paise(
    due_at: datetime, returned_at: datetime, per_day_paise: int, cap_paise: int
) -> int:
    """Rs 5 per day late (500 paise), never more than the cap (Rs 500 = 50000 paise)."""
    return min(days_late(due_at, returned_at) * per_day_paise, cap_paise)
