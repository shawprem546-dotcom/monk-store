from decimal import ROUND_DOWN, Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.models import BalanceLedger, Order, Setting, User
from app.services.store import MONEY


async def award_referral(
    session: AsyncSession, order: Order, buyer: User, settings: Settings
) -> Decimal:
    if not buyer.referred_by_id or buyer.referred_by_id == buyer.id:
        return Decimal("0")
    key = f"referral:order:{order.id}"
    existing = await session.scalar(
        select(BalanceLedger.id).where(BalanceLedger.idempotency_key == key)
    )
    if existing:
        return Decimal("0")
    referrer = await session.get(User, buyer.referred_by_id, with_for_update=True)
    if not referrer:
        return Decimal("0")
    rate_row = await session.get(Setting, "referral_rate")
    rate = int(rate_row.value) if rate_row else settings.referral_reward_percent
    amount = (order.total * Decimal(rate) / Decimal(100)).quantize(MONEY, rounding=ROUND_DOWN)
    if amount <= 0:
        return Decimal("0")
    referrer.balance += amount
    session.add(
        BalanceLedger(
            user_id=referrer.id,
            amount=amount,
            balance_after=referrer.balance,
            kind="referral_reward",
            reason=f"Referral reward for order #{order.id}",
            order_id=order.id,
            idempotency_key=key,
        )
    )
    return amount


async def reverse_referral(session: AsyncSession, order: Order) -> Decimal:
    award_key = f"referral:order:{order.id}"
    award = await session.scalar(
        select(BalanceLedger).where(BalanceLedger.idempotency_key == award_key)
    )
    if not award:
        return Decimal("0")
    reversal_key = f"referral-reversal:order:{order.id}"
    if await session.scalar(
        select(BalanceLedger.id).where(BalanceLedger.idempotency_key == reversal_key)
    ):
        return Decimal("0")
    user = await session.get(User, award.user_id, with_for_update=True)
    if not user:
        return Decimal("0")
    amount = -award.amount
    user.balance += amount
    session.add(
        BalanceLedger(
            user_id=user.id,
            amount=amount,
            balance_after=user.balance,
            kind="referral_reversal",
            reason=f"Referral reversal for refunded order #{order.id}",
            order_id=order.id,
            idempotency_key=reversal_key,
        )
    )
    return amount
