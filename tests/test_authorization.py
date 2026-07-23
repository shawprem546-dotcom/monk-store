from app.bot.handlers.admin import authorized
from app.config import Settings


def test_admin_authorization_is_server_side() -> None:
    settings = Settings(admin_ids={10, 20})
    assert authorized(10, settings)
    assert not authorized(30, settings)
