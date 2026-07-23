from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Category, Order, OrderItem, Product, SupportTicket, User
from app.services.reviews import upsert_verified_review
from app.services.support import add_ticket_message, user_ticket


@pytest.mark.asyncio
async def test_only_verified_buyer_can_review(session: AsyncSession) -> None:
    user = User(telegram_id=1, referral_code="user")
    category = Category(name="C")
    session.add_all([user, category])
    await session.flush()
    product = Product(category_id=category.id, name="P", description="D", price=Decimal("1"))
    session.add(product)
    await session.flush()
    with pytest.raises(PermissionError):
        await upsert_verified_review(session, user, product.id, 5, "Great")
    order = Order(
        user_id=user.id,
        status="delivered",
        subtotal=Decimal("1"),
        total=Decimal("1"),
        reservation_expires_at=datetime.now(UTC),
    )
    session.add(order)
    await session.flush()
    session.add(
        OrderItem(
            order_id=order.id,
            product_id=product.id,
            product_name=product.name,
            unit_price=product.price,
            quantity=1,
        )
    )
    await session.flush()
    review = await upsert_verified_review(session, user, product.id, 5, "Great")
    assert review.rating == 5


@pytest.mark.asyncio
async def test_ticket_thread_authorization(session: AsyncSession) -> None:
    owner = User(telegram_id=1, referral_code="owner")
    stranger = User(telegram_id=2, referral_code="stranger")
    session.add_all([owner, stranger])
    await session.flush()
    ticket = SupportTicket(user_id=owner.id, subject="Help", message="First")
    session.add(ticket)
    await session.flush()
    await add_ticket_message(session, ticket.id, "First", user=owner)
    with pytest.raises(PermissionError):
        await add_ticket_message(session, ticket.id, "Spy", user=stranger)
    assert await user_ticket(session, ticket.id, stranger) is None
