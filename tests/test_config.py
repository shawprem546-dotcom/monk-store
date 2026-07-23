import pytest

from app.config import Settings


def test_railway_database_url_is_normalized() -> None:
    settings = Settings(database_url="postgresql://user:pass@host/db")
    assert settings.database_url == "postgresql+asyncpg://user:pass@host/db"


def test_admin_ids_parse() -> None:
    settings = Settings(admin_ids="1, 2,3")
    assert settings.admin_ids == {1, 2, 3}


def test_railway_port_alias() -> None:
    import os

    os.environ["PORT"] = "9123"
    try:
        assert Settings().health_port == 9123
    finally:
        os.environ.pop("PORT", None)


def test_production_fails_fast_for_missing_secrets() -> None:
    with pytest.raises(ValueError, match="production configuration missing"):
        Settings(bot_mode="production")
