from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, TelegramObject
from redis.asyncio import Redis
from sqlalchemy import select

from app.config import Settings
from app.db.models import Setting, User
from app.db.session import Database


class DbMiddleware(BaseMiddleware):
    def __init__(self, db: Database) -> None:
        self.db = db

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        async with self.db.sessions() as session:
            data["session"] = session
            result = await handler(event, data)
            await session.commit()
            return result


class AdminOnlyMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        settings = data.get("settings")
        if not user or not isinstance(settings, Settings) or user.id not in settings.admin_ids:
            if isinstance(event, CallbackQuery):
                await event.answer("Unauthorized", show_alert=True)
            elif isinstance(event, Message):
                await event.answer("Unauthorized")
            return None
        return await handler(event, data)


class RedisRateLimitMiddleware(BaseMiddleware):
    def __init__(self, redis_url: str, milliseconds: int = 450) -> None:
        self.milliseconds = milliseconds
        self.redis = Redis.from_url(redis_url, decode_responses=True)

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user:
            action = "message"
            if isinstance(event, CallbackQuery):
                action = (event.data or "callback").split(":", 1)[0]
            ttl = 5000 if action == "check" else self.milliseconds
            accepted = await self.redis.set(f"monk:rate:{user.id}:{action}", "1", nx=True, px=ttl)
            if not accepted:
                if isinstance(event, CallbackQuery):
                    await event.answer("Please wait a moment.")
                return None
        return await handler(event, data)

    async def close(self) -> None:
        await self.redis.aclose()


class StoreAccessMiddleware(BaseMiddleware):
    def __init__(self, db: Database, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if not user or user.id in self.settings.admin_ids:
            return await handler(event, data)
        async with self.db.sessions() as session:
            account = await session.scalar(select(User).where(User.telegram_id == user.id))
            setting = await session.get(Setting, "maintenance_mode")
        message = event.message if isinstance(event, CallbackQuery) else event
        if account and account.is_blocked:
            if isinstance(message, Message):
                await message.answer("Access to this store is restricted.")
            if isinstance(event, CallbackQuery):
                await event.answer("Access restricted", show_alert=True)
            return None
        if setting and setting.value.lower() == "true":
            if isinstance(message, Message):
                await message.answer("The store is under maintenance. Please try again soon.")
            if isinstance(event, CallbackQuery):
                await event.answer("Store under maintenance", show_alert=True)
            return None
        return await handler(event, data)


class NavigationStateMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        state = data.get("state")
        if (
            isinstance(event, CallbackQuery)
            and event.data
            in {
                "home",
                "cart",
                "categories",
                "orders",
                "profile",
                "support",
                "search",
                "best",
                "new",
                "trending",
                "wishlist",
                "rewards",
                "policies",
            }
            and isinstance(state, FSMContext)
        ):
            await state.clear()
        return await handler(event, data)
