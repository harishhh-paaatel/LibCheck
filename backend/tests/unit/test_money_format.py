import pytest

from app.services.email import rupees


@pytest.mark.parametrize(
    ("paise", "text"), [(0, "Rs 0.00"), (5, "Rs 0.05"), (500, "Rs 5.00"), (50_000, "Rs 500.00")]
)
def test_paise_are_shown_as_rupees_without_floats(paise, text):
    assert rupees(paise) == text
