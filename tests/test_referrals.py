from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.models import BalanceLedger, Order, User
from app.services.referrals import award_referral, reverse_referral


@pytest.mark.asyncio
async def test_referral_reward_and_reversal_are_idempotent(session: AsyncSession) -> None:
    referrer = User(telegram_id=1, referral_code="ref")
    buyer = User(telegram_id=2, referral_code="buyer")
    session.add_all([referrer, buyer])
    await session.flush()
    buyer.referred_by_id = referrer.id
    order = Order(
        user_id=buyer.id,
        subtotal=Decimal("10"),
        total=Decimal("10"),
        reservation_expires_at=__import__("datetime").datetime.now(__import__("datetime").UTC),
    )
    session.add(order)
    await session.flush()
    settings = Settings(referral_reward_percent=5)
    assert await award_referral(session, order, buyer, settings) == Decimal("0.50000000")
    await session.flush()
    assert await award_referral(session, order, buyer, settings) == 0
    assert await reverse_referral(session, order) == Decimal("-0.50000000")
    await session.flush()
    assert await reverse_referral(session, order) == 0
    assert await session.scalar(select(func.count(BalanceLedger.id))) == 2
