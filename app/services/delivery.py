import secrets
from datetime import UTC, datetime

import structlog
from aiogram import Bot
from cryptography.fernet import Fernet
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import Settings
from app.db.models import (
    DeliveryAttempt,
    InventoryItem,
    Order,
    OrderStatus,
    OrderStatusHistory,
    Product,
    User,
)
from app.services.referrals import award_referral


def cipher(settings: Settings) -> Fernet:
    if not settings.encryption_key:
        raise RuntimeError("ENCRYPTION_KEY is required for inventory delivery")
    return Fernet(settings.encryption_key.encode())


async def deliver_order(session: AsyncSession, bot: Bot, order_id: int, settings: Settings) -> bool:
    order = await session.scalar(
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.id == order_id)
        .with_for_update()
    )
    if not order or order.status == OrderStatus.DELIVERED:
        return False
    if order.status != OrderStatus.PAID:
        raise ValueError("Order is not paid")
    user = await session.get(User, order.user_id)
    if user is None:
        raise RuntimeError("Order user no longer exists")
    for item in order.items:
        inventory = list(
            (
                await session.scalars(
                    select(InventoryItem)
                    .where(InventoryItem.order_item_id == item.id)
                    .with_for_update()
                )
            ).all()
        )
        if len(inventory) != item.quantity:
            raise RuntimeError("Reserved inventory is incomplete")
        for entry in inventory:
            attempt = await session.scalar(
                select(DeliveryAttempt).where(
                    DeliveryAttempt.inventory_item_id == entry.id,
                    DeliveryAttempt.status.in_(("sending", "success")),
                )
            )
            if attempt:
                if attempt.status == "success":
                    continue
                raise RuntimeError(
                    "Delivery has an ambiguous in-flight attempt; admin review required"
                )
            attempt = DeliveryAttempt(
                order_id=order.id,
                order_item_id=item.id,
                inventory_item_id=entry.id,
                attempt_key=f"delivery:{order.id}:{entry.id}:{secrets.token_hex(6)}",
                status="sending",
            )
            session.add(attempt)
            await session.commit()
            try:
                if entry.file_id:
                    sent = await bot.send_document(
                        user.telegram_id,
                        entry.file_id,
                        caption=f"⚡ {item.product_name}",
                    )
                else:
                    secret = cipher(settings).decrypt(entry.payload_encrypted.encode()).decode()
                    sent = await bot.send_message(
                        user.telegram_id,
                        f"⚡ <b>{item.product_name}</b>\n<code>{secret}</code>",
                    )
            except Exception as exc:
                attempt.status = "failed"
                attempt.error_code = type(exc).__name__[:80]
                await session.commit()
                for admin_id in settings.admin_ids:
                    try:
                        await bot.send_message(
                            admin_id,
                            f"⚠️ Delivery failed for order #{order.id}, inventory "
                            f"#{entry.id}. Error: {type(exc).__name__}",
                        )
                    except Exception:
                        structlog.get_logger().warning(
                            "delivery_admin_alert_failed", admin_id=admin_id, order_id=order.id
                        )
                raise
            attempt.status = "success"
            attempt.telegram_message_id = sent.message_id
            await session.commit()
        if item.delivered_at is None:
            item.delivered_at = datetime.now(UTC)
            product = await session.get(Product, item.product_id)
            if product:
                product.sales_count += item.quantity
    order.status = OrderStatus.DELIVERED
    session.add(
        OrderStatusHistory(
            order_id=order.id,
            status=OrderStatus.DELIVERED,
            note="Digital inventory delivered",
            event_key=f"delivery:{order.id}",
        )
    )
    await award_referral(session, order, user, settings)
    await bot.send_message(user.telegram_id, f"✅ Order <b>#{order.id}</b> delivered. Thank you!")
    for admin_id in settings.admin_ids:
        try:
            await bot.send_message(
                admin_id,
                f"✅ Order #{order.id} paid and delivered · total ${order.total}",
            )
        except Exception:
            structlog.get_logger().warning(
                "order_admin_alert_failed", admin_id=admin_id, order_id=order.id
            )
    return True
