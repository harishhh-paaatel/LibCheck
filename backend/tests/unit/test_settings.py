import pytest
from pydantic import ValidationError

from app.main import create_app
from app.settings import DEFAULT_JWT_SECRET, Settings


def make(**overrides) -> Settings:
    return Settings(_env_file=None, **overrides)


def test_development_allows_default_secret():
    assert make(env="development").jwt_secret == DEFAULT_JWT_SECRET


def test_production_rejects_default_secret():
    with pytest.raises(ValidationError, match="must be set in production"):
        make(env="production")


def test_production_rejects_short_secret():
    with pytest.raises(ValidationError, match="at least 32"):
        make(env="production", jwt_secret="too-short")


def test_production_accepts_strong_secret():
    assert make(env="production", jwt_secret="x" * 40).env == "production"


def test_app_refuses_to_start_in_production_with_default_secret(monkeypatch):
    """create_app() with no explicit settings reads the environment, like a real start."""
    monkeypatch.setenv("LIBCHECK_ENV", "production")
    monkeypatch.delenv("LIBCHECK_JWT_SECRET", raising=False)
    from app.settings import get_settings

    get_settings.cache_clear()
    try:
        with pytest.raises(ValidationError):
            create_app()
    finally:
        get_settings.cache_clear()


def test_business_rule_defaults_match_the_spec():
    s = make()
    assert s.max_active_loans == 5
    assert s.loan_days == 14
    assert s.max_renewals == 2
    assert s.fine_per_day_paise == 500  # Rs 5
    assert s.fine_cap_paise == 50_000  # Rs 500
    assert s.borrow_block_over_paise == 10_000  # Rs 100
    assert s.hold_hours == 24
    assert s.access_token_minutes == 30
    assert s.max_page_size == 100
    assert s.email_max_retries == 3
    assert s.email_backend == "file"  # development never sends real email
