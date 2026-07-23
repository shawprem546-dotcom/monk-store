import secrets
from datetime import UTC, datetime, timedelta
from decimal import ROUND_DOWN, Decimal

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import Settings
from app.db.models import (
    CartItem,
    Coupon,
    CouponPolicy,
    CouponRedemption,
    InventoryItem,
    Order,
    OrderItem,
    OrderStatus,
    OrderStatusHistory,
    Payment,
    PaymentEvent,
    Product,
    Setting,
    User,
    WishlistItem,
)

MONEY = Decimal("0.00000001")


def utc_datetime(value: datetime) -> datetime:
    """Normalize database datetimes; SQLite drops timezone metadata in tests."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def payment_amount(total: Decimal, provider: str, settings: Settings) -> Decimal:
    if provider != "ltc":
        return total.quantize(MONEY)
    if settings.ltc_usd_rate <= 0:
        raise ValueError("LTC_USD_RATE must be greater than zero")
    return (total / settings.ltc_usd_rate).quantize(MONEY, rounding=ROUND_DOWN)


async def get_or_create_user(
    session: AsyncSession, telegram_id: int, username: str | None, referral: str | None = None
) -> User:
    user = await session.scalar(select(User).where(User.telegram_id == telegram_id))
    if user:
        user.username = username
        return user
    referrer = (
        await session.scalar(select(User).where(User.referral_code == referral))
        if referral
        else None
    )
    user = User(
        telegram_id=telegram_id,
        username=username,
        referral_code=secrets.token_urlsafe(8),
        referred_by_id=referrer.id if referrer else None,
    )
    session.add(user)
    await session.flush()
    return user


async def stock_count(session: AsyncSession, product_id: int) -> int:
    now = datetime.now(UTC)
    stmt = (
        select(func.count())
        .select_from(InventoryItem)
        .where(
            InventoryItem.product_id == product_id,
            InventoryItem.order_item_id.is_(None),
            or_(InventoryItem.reserved_until.is_(None), InventoryItem.reserved_until < now),
        )
    )
    return int(await session.scalar(stmt) or 0)


async def toggle_wishlist(session: AsyncSession, user_id: int, product_id: int) -> bool:
    row = await session.scalar(
        select(WishlistItem).where(
            WishlistItem.user_id == user_id, WishlistItem.product_id == product_id
        )
    )
    if row:
        await session.delete(row)
        return False
    session.add(WishlistItem(user_id=user_id, product_id=product_id))
    return True


async def add_cart(session: AsyncSession, user_id: int, product_id: int, delta: int = 1) -> None:
    product = await session.get(Product, product_id)
    if not product or not product.enabled:
        raise ValueError("Product is unavailable")
    row = await session.scalar(
        select(CartItem)
        .where(CartItem.user_id == user_id, CartItem.product_id == product_id)
        .with_for_update()
    )
    proposed = (row.quantity if row else 0) + delta
    if proposed <= 0:
        if row:
            await session.delete(row)
        return
    if proposed > await stock_count(session, product_id):
        raise ValueError("Requested quantity exceeds available stock")
    if row:
        row.quantity = proposed
    else:
        session.add(CartItem(user_id=user_id, product_id=product_id, quantity=1))


async def clear_cart(session: AsyncSession, user_id: int) -> None:
    await session.execute(delete(CartItem).where(CartItem.user_id == user_id))


async def create_order(
    session: AsyncSession, user: User, settings: Settings, coupon_code: str | None = None
) -> Order:
    active = await session.scalar(
        select(Order)
        .where(
            Order.user_id == user.id,
            Order.status == OrderStatus.PENDING,
            Order.reservation_expires_at > datetime.now(UTC),
        )
        .order_by(Order.id.desc())
        .with_for_update()
        .limit(1)
    )
    if active:
        return active
    carts = list(
        (
            await session.scalars(
                select(CartItem)
                .options(selectinload(CartItem.product))
                .where(CartItem.user_id == user.id)
                .with_for_update()
            )
        ).all()
    )
    if not carts:
        raise ValueError("Cart is empty")
    expiry_row = await session.get(Setting, "order_expiry_minutes")
    expiry_minutes = int(expiry_row.value) if expiry_row else settings.reservation_minutes
    expires = datetime.now(UTC) + timedelta(minutes=expiry_minutes)
    subtotal = sum((c.product.price * c.quantity for c in carts), Decimal("0"))
    coupon = None
    discount = Decimal("0")
    if coupon_code:
        coupon = await session.scalar(
            select(Coupon)
            .where(func.upper(Coupon.code) == coupon_code.upper(), Coupon.enabled.is_(True))
            .with_for_update()
        )
        if (
            not coupon
            or (coupon.expires_at and utc_datetime(coupon.expires_at) < datetime.now(UTC))
            or (coupon.max_uses is not None and coupon.uses >= coupon.max_uses)
        ):
            raise ValueError("Invalid or expired coupon")
        policy = await session.get(CouponPolicy, coupon.id)
        eligible = subtotal
        if policy:
            now = datetime.now(UTC)
            if policy.valid_from and utc_datetime(policy.valid_from) > now:
                raise ValueError("Coupon is not active yet")
            if subtotal < policy.minimum_order:
                raise ValueError(f"Coupon requires a minimum order of {policy.minimum_order}")
            prior_uses = (
                await session.scalar(
                    select(func.count(CouponRedemption.id)).where(
                        CouponRedemption.coupon_id == coupon.id, CouponRedemption.user_id == user.id
                    )
                )
                or 0
            )
            if prior_uses >= policy.per_user_limit:
                raise ValueError("Coupon usage limit reached for this account")
            if policy.product_id is not None:
                eligible = sum(
                    (
                        c.product.price * c.quantity
                        for c in carts
                        if c.product_id == policy.product_id
                    ),
                    Decimal("0"),
                )
            elif policy.category_id is not None:
                eligible = sum(
                    (
                        c.product.price * c.quantity
                        for c in carts
                        if c.product.category_id == policy.category_id
                    ),
                    Decimal("0"),
                )
            if eligible <= 0:
                raise ValueError("Coupon does not apply to this cart")
        discount = (eligible * Decimal(coupon.percent_off) / Decimal(100)).quantize(
            MONEY, rounding=ROUND_DOWN
        )
        if policy and policy.maximum_discount is not None:
            discount = min(discount, policy.maximum_discount)
        coupon.uses += 1
    order = Order(
        user_id=user.id,
        subtotal=subtotal,
        discount=discount,
        total=subtotal - discount,
        coupon_id=coupon.id if coupon else None,
        reservation_expires_at=expires,
    )
    session.add(order)
    await session.flush()
    session.add(
        OrderStatusHistory(
            order_id=order.id,
            status=OrderStatus.PENDING,
            note="Order created; inventory reserved",
            event_key=f"created:{order.id}",
        )
    )
    if coupon:
        session.add(
            CouponRedemption(
                coupon_id=coupon.id,
                user_id=user.id,
                order_id=order.id,
                discount_amount=discount,
                finalized=False,
            )
        )
    for cart in carts:
        stock = list(
            (
                await session.scalars(
                    select(InventoryItem)
                    .where(
                        InventoryItem.product_id == cart.product_id,
                        InventoryItem.order_item_id.is_(None),
                        or_(
                            InventoryItem.reserved_until.is_(None),
                            InventoryItem.reserved_until < datetime.now(UTC),
                        ),
                    )
                    .with_for_update(skip_locked=True)
                    .limit(cart.quantity)
                )
            ).all()
        )
        if len(stock) != cart.quantity:
            raise ValueError(f"Insufficient stock for {cart.product.name}")
        item = OrderItem(
            order_id=order.id,
            product_id=cart.product_id,
            product_name=cart.product.name,
            unit_price=cart.product.price,
            quantity=cart.quantity,
        )
        session.add(item)
        await session.flush()
        for inventory in stock:
            inventory.reserved_until = expires
            inventory.order_item_id = item.id
    await session.execute(delete(CartItem).where(CartItem.user_id == user.id))
    return order


async def create_payment(
    session: AsyncSession,
    order: Order,
    provider: str,
    destination: str,
    settings: Settings,
) -> Payment:
    if order.status != OrderStatus.PENDING:
        raise ValueError("Order is no longer payable")
    payment = await session.scalar(
        select(Payment).where(Payment.order_id == order.id, Payment.provider == provider)
    )
    if payment:
        return payment
    expected = payment_amount(order.total, provider, settings)
    payment = Payment(
        order_id=order.id,
        provider=provider,
        expected_amount=expected,
        destination=destination,
    )
    session.add(payment)
    await session.flush()
    now = datetime.now(UTC)
    details: dict[str, str] = {"provider": provider}
    if provider == "ltc":
        details.update(
            {
                "usd_rate": str(settings.ltc_usd_rate),
                "quote_timestamp": now.isoformat(),
                "quote_expires_at": (
                    now + timedelta(minutes=settings.quote_expiry_minutes)
                ).isoformat(),
            }
        )
    session.add(
        PaymentEvent(
            payment_id=payment.id,
            event_type="created",
            event_key=f"created:{payment.id}",
            amount=expected,
            confirmations=0,
            details=details,
        )
    )
    return payment


async def expire_orders(session: AsyncSession) -> int:
    now = datetime.now(UTC)
    orders = list(
        (
            await session.scalars(
                select(Order)
                .where(Order.status == OrderStatus.PENDING, Order.reservation_expires_at < now)
                .with_for_update(skip_locked=True)
            )
        ).all()
    )
    for order in orders:
        order.status = OrderStatus.CANCELLED
        session.add(
            OrderStatusHistory(
                order_id=order.id,
                status=OrderStatus.CANCELLED,
                note="Reservation expired",
                event_key=f"expired:{order.id}",
            )
        )
        payments = list(
            (
                await session.scalars(
                    select(Payment)
                    .where(Payment.order_id == order.id, Payment.status == "pending")
                    .with_for_update()
                )
            ).all()
        )
        for payment in payments:
            payment.status = "expired"
            session.add(
                PaymentEvent(
                    payment_id=payment.id,
                    event_type="expired",
                    event_key=f"expired:{payment.id}",
                    amount=payment.expected_amount,
                    confirmations=payment.confirmations,
                    details={"reason": "order_reservation_expired"},
                )
            )
        items = list(
            (await session.scalars(select(OrderItem).where(OrderItem.order_id == order.id))).all()
        )
        await session.execute(
            update(InventoryItem)
            .where(InventoryItem.order_item_id.in_([x.id for x in items]))
            .values(order_item_id=None, reserved_until=None)
        )
        redemption = await session.scalar(
            select(CouponRedemption).where(CouponRedemption.order_id == order.id).with_for_update()
        )
        if redemption and not redemption.finalized:
            coupon = await session.get(Coupon, redemption.coupon_id, with_for_update=True)
            if coupon and coupon.uses > 0:
                coupon.uses -= 1
            await session.delete(redemption)
    return len(orders)


async def cancel_pending_order(session: AsyncSession, order_id: int, user_id: int) -> bool:
    order = await session.scalar(
        select(Order)
        .where(
            Order.id == order_id,
            Order.user_id == user_id,
            Order.status == OrderStatus.PENDING,
        )
        .with_for_update()
    )
    if not order:
        return False
    order.reservation_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    await expire_orders(session)
    return True
