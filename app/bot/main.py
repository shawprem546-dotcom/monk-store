import asyncio

import structlog
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.redis import RedisStorage
from aiogram.types import ErrorEvent
from aiohttp import web
from sqlalchemy import text

from app.bot.handlers import admin, customer
from app.bot.middleware import (
    AdminOnlyMiddleware,
    DbMiddleware,
    NavigationStateMiddleware,
    RedisRateLimitMiddleware,
    StoreAccessMiddleware,
)
from app.config import get_settings
from app.db.session import Database
from app.logging import configure_logging


async def health(_: web.Request) -> web.Response:
    request = _
    try:
        async with request.app["db"].sessions() as session:
            await session.execute(text("SELECT 1"))
        await request.app["redis"].ping()
    except Exception:
        return web.json_response({"status": "not_ready", "service": "monk-store-bot"}, status=503)
    return web.json_response({"status": "ok", "service": "monk-store-bot"})


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    bot = Bot(settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=RedisStorage.from_url(settings.redis_url))
    db = Database(settings)

    @dp.errors()
    async def on_error(event: ErrorEvent) -> bool:
        update = event.update
        structlog.get_logger().exception(
            "telegram_update_failed",
            update_id=update.update_id,
            error_type=type(event.exception).__name__,
        )
        try:
            if update.callback_query:
                await update.callback_query.answer(
                    "Something went wrong. Please try again.", show_alert=True
                )
            elif update.message:
                await update.message.answer(
                    "Something went wrong. Please try again or contact support."
                )
        except Exception:
            structlog.get_logger().warning("safe_error_response_failed", update_id=update.update_id)
        return True

    admin.router.message.outer_middleware(AdminOnlyMiddleware())
    admin.router.callback_query.outer_middleware(AdminOnlyMiddleware())
    dp.include_router(admin.router)
    dp.include_router(customer.router)
    rate_limit = RedisRateLimitMiddleware(settings.redis_url)
    dp.update.outer_middleware(StoreAccessMiddleware(db, settings))
    dp.update.outer_middleware(DbMiddleware(db))
    dp.update.outer_middleware(NavigationStateMiddleware())
    dp.update.outer_middleware(rate_limit)
    dp["settings"] = settings
    app = web.Application()
    app["db"] = db
    app["redis"] = rate_limit.redis
    app.router.add_get("/health", health)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", settings.health_port).start()
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await runner.cleanup()
        await rate_limit.close()
        await bot.session.close()
        await db.engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
