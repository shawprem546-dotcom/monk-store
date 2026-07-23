from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.models import Category, InventoryItem, Product, User
from app.services.store import add_cart, create_order, expire_orders


async def seed(session: AsyncSession, stock: int = 1) -> tuple[User, Product]:
    user = User(telegram_id=1, referral_code="one")
    category = Category(name="Streaming")
    session.add_all([user, category])
    await session.flush()
    product = Product(
        category_id=category.id, name="Premium", description="Digital", price=Decimal("5")
    )
    session.add(product)
    await session.flush()
    session.add_all(
        [
            InventoryItem(product_id=product.id, payload_encrypted=f"secret-{index}")
            for index in range(stock)
        ]
    )
    await session.flush()
    return user, product


@pytest.mark.asyncio
async def test_cart_rejects_quantity_beyond_real_stock(session: AsyncSession) -> None:
    user, product = await seed(session)
    await add_cart(session, user.id, product.id)
    with pytest.raises(ValueError, match="available stock"):
        await add_cart(session, user.id, product.id)


@pytest.mark.asyncio
async def test_repeated_checkout_returns_same_active_order(session: AsyncSession) -> None:
    user, product = await seed(session)
    await add_cart(session, user.id, product.id)
    first = await create_order(session, user, Settings())
    second = await create_order(session, user, Settings())
    assert second.id == first.id


@pytest.mark.asyncio
async def test_expired_reservation_is_released(session: AsyncSession) -> None:
    user, product = await seed(session)
    await add_cart(session, user.id, product.id)
    order = await create_order(session, user, Settings())
    order.reservation_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    await session.flush()
    assert await expire_orders(session) == 1
    inventory = await session.scalar(
        select(InventoryItem).where(InventoryItem.product_id == product.id)
    )
    assert inventory is not None and inventory.order_item_id is None
    assert order.status == "cancelled"
