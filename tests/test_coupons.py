from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.models import Category, Coupon, CouponPolicy, InventoryItem, Product, User
from app.services.store import add_cart, create_order


@pytest.mark.asyncio
async def test_coupon_policy_minimum_cap_and_per_user_limit(
    session: AsyncSession,
) -> None:
    user = User(telegram_id=1, referral_code="u")
    category = Category(name="C")
    session.add_all([user, category])
    await session.flush()
    product = Product(category_id=category.id, name="P", description="D", price=Decimal("20"))
    coupon = Coupon(code="SAVE", percent_off=50, max_uses=10)
    session.add_all([product, coupon])
    await session.flush()
    session.add_all(
        [
            InventoryItem(product_id=product.id, payload_encrypted="x"),
            CouponPolicy(
                coupon_id=coupon.id,
                valid_from=datetime.now(UTC),
                per_user_limit=1,
                minimum_order=Decimal("10"),
                maximum_discount=Decimal("3"),
            ),
        ]
    )
    await session.flush()
    await add_cart(session, user.id, product.id)
    order = await create_order(session, user, Settings(), "SAVE")
    assert order.discount == Decimal("3")
    assert order.total == Decimal("17")
