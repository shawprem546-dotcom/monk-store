from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request

from app.bot.main import health


class FakeSession:
    async def execute(self, statement: object) -> None:
        return None


class FakeDatabase:
    @asynccontextmanager
    async def sessions(self) -> AsyncIterator[FakeSession]:
        yield FakeSession()


class FakeRedis:
    async def ping(self) -> bool:
        return True


@pytest.mark.asyncio
async def test_health_checks_database_and_redis() -> None:
    app = web.Application()
    app["db"] = FakeDatabase()
    app["redis"] = FakeRedis()
    request = make_mocked_request("GET", "/health", app=app)
    response = await health(request)
    assert response.status == 200
