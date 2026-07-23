from datetime import UTC, datetime
from decimal import Decimal
from typing import cast
from unittest.mock import AsyncMock

import pytest
from aiogram import Bot
from cryptography.fernet import Fernet
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.models import Category, InventoryItem, Order, OrderItem, Product, User
from app.services.delivery import deliver_order


@pytest.mark.asyncio
async def test_delivery_is_idempotent(session: AsyncSession) -> None:
    user = User(telegram_id=1, referral_code="u")
    category = Category(name="C")
    session.add_all([user, category])
    await session.flush()
    product = Product(category_id=category.id, name="Key", description="D", price=Decimal("1"))
    session.add(product)
    await session.flush()
    order = Order(
        user_id=user.id,
        status="paid",
        subtotal=Decimal("1"),
        total=Decimal("1"),
        reservation_expires_at=datetime.now(UTC),
    )
    session.add(order)
    await session.flush()
    item = OrderItem(
        order_id=order.id,
        product_id=product.id,
        product_name=product.name,
        unit_price=product.price,
        quantity=1,
    )
    session.add(item)
    await session.flush()
    key = Fernet.generate_key()
    encrypted = Fernet(key).encrypt(b"license-key").decode()
    session.add(
        InventoryItem(product_id=product.id, payload_encrypted=encrypted, order_item_id=item.id)
    )
    await session.flush()
    bot_mock = AsyncMock()
    bot_mock.send_message.return_value.message_id = 99
    bot = cast(Bot, bot_mock)
    assert await deliver_order(session, bot, order.id, Settings(encryption_key=key.decode()))
    assert not await deliver_order(session, bot, order.id, Settings(encryption_key=key.decode()))
    assert bot_mock.send_message.await_count == 2  # secret plus completion notice
