from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    CouponRedemption,
    Order,
    OrderStatus,
    OrderStatusHistory,
    Payment,
    PaymentEvent,
)


async def finalize_paid_order(
    session: AsyncSession,
    order: Order,
    payment: Payment | None,
    *,
    source: str,
) -> bool:
    if order.status != OrderStatus.PENDING:
        return False
    order.status = OrderStatus.PAID
    if payment:
        payment.status = "confirmed"
        session.add(
            PaymentEvent(
                payment_id=payment.id,
                event_type="confirmed",
                event_key=f"confirmed:{payment.id}",
                amount=payment.expected_amount,
                confirmations=payment.confirmations,
                details={"source": source},
            )
        )
    redemption = await session.scalar(
        select(CouponRedemption).where(CouponRedemption.order_id == order.id).with_for_update()
    )
    if redemption:
        redemption.finalized = True
    session.add(
        OrderStatusHistory(
            order_id=order.id,
            status=OrderStatus.PAID,
            note=f"Payment confirmed by {source}",
            event_key=f"paid:{order.id}",
        )
    )
    return True
