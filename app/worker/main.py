import asyncio
from datetime import UTC, datetime, timedelta

import structlog
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from sqlalchemy import func, or_, select

from app.config import get_settings
from app.db.models import (
    Broadcast,
    BroadcastRecipient,
    InventoryItem,
    Order,
    Payment,
    Product,
    Setting,
    User,
)
from app.db.session import Database
from app.logging import configure_logging
from app.services.crypto import verify_litecoin, verify_usdt_bep20
from app.services.delivery import deliver_order
from app.services.payments import finalize_paid_order
from app.services.store import expire_orders


async def send_low_stock_alerts(db: Database, bot: Bot) -> None:
    settings = get_settings()
    now = datetime.now(UTC)
    async with db.sessions() as session:
        marker = await session.get(Setting, "last_low_stock_alert")
        if marker:
            last = datetime.fromisoformat(marker.value)
            if now - last < timedelta(minutes=settings.low_stock_alert_minutes):
                return
        available = (
            select(func.count(InventoryItem.id))
            .where(
                InventoryItem.product_id == Product.id,
                InventoryItem.order_item_id.is_(None),
                or_(
                    InventoryItem.reserved_until.is_(None),
                    InventoryItem.reserved_until < now,
                ),
            )
            .correlate(Product)
            .scalar_subquery()
        )
        rows = (
            await session.execute(
                select(Product.name, available.label("available"))
                .where(Product.enabled.is_(True), available <= Product.low_stock_threshold)
                .order_by(available)
            )
        ).all()
        if rows:
            body = "⚠️ <b>Low-stock alert</b>\n" + "\n".join(
                f"{name}: {count} available" for name, count in rows
            )
            for admin_id in settings.admin_ids:
                try:
                    await bot.send_message(admin_id, body)
                except Exception:
                    structlog.get_logger().exception("low_stock_alert_failed", admin_id=admin_id)
        if marker:
            marker.value = now.isoformat()
        else:
            session.add(Setting(key="last_low_stock_alert", value=now.isoformat()))
        await session.commit()


async def tick(db: Database, bot: Bot) -> None:
    settings = get_settings()
    log = structlog.get_logger()
    async with db.sessions() as session:
        await expire_orders(session)
        payments = list(
            (
                await session.scalars(
                    select(Payment)
                    .where(Payment.status == "pending", Payment.txid.is_not(None))
                    .with_for_update(skip_locked=True)
                    .limit(50)
                )
            ).all()
        )
        for payment in payments:
            if payment.provider == "usdt":
                result = await verify_usdt_bep20(
                    payment.txid or "", payment.expected_amount, settings
                )
            elif payment.provider == "ltc":
                result = await verify_litecoin(
                    payment.txid or "", payment.expected_amount, settings
                )
            else:
                continue
            payment.confirmations = result.confirmations
            payment.raw_data = result.raw
            if result.valid:
                order = await session.get(Order, payment.order_id, with_for_update=True)
                if order is None:
                    raise RuntimeError("Payment order missing")
                if order.status != "pending":
                    payment.status = "rejected"
                    payment.raw_data = {**payment.raw_data, "reason": "order_already_processed"}
                    continue
                if not await finalize_paid_order(session, order, payment, source="worker"):
                    payment.status = "rejected"
                    continue
                await deliver_order(session, bot, order.id, settings)
                log.info("payment_confirmed", payment_id=payment.id, txid=payment.txid)
        await session.commit()


async def process_broadcasts(db: Database, bot: Bot) -> None:
    async with db.sessions() as session:
        recipients = list(
            (
                await session.scalars(
                    select(BroadcastRecipient)
                    .where(BroadcastRecipient.status == "pending")
                    .with_for_update(skip_locked=True)
                    .limit(25)
                )
            ).all()
        )
        for recipient in recipients:
            broadcast = await session.get(Broadcast, recipient.broadcast_id)
            user = await session.get(User, recipient.user_id)
            if not broadcast or not user:
                recipient.status = "failed"
                recipient.error_code = "missing_record"
                continue
            try:
                if broadcast.content_type == "photo" and broadcast.file_id:
                    sent = await bot.send_photo(
                        user.telegram_id, broadcast.file_id, caption=broadcast.text or None
                    )
                elif broadcast.content_type == "document" and broadcast.file_id:
                    sent = await bot.send_document(
                        user.telegram_id, broadcast.file_id, caption=broadcast.text or None
                    )
                else:
                    sent = await bot.send_message(user.telegram_id, broadcast.text)
            except Exception as exc:
                recipient.status = "failed"
                recipient.error_code = type(exc).__name__[:80]
                broadcast.failed_count += 1
            else:
                recipient.status = "sent"
                recipient.telegram_message_id = sent.message_id
                broadcast.sent_count += 1
            await asyncio.sleep(0.04)
        broadcast_ids = {recipient.broadcast_id for recipient in recipients}
        for broadcast_id in broadcast_ids:
            pending = (
                await session.scalar(
                    select(func.count(BroadcastRecipient.id)).where(
                        BroadcastRecipient.broadcast_id == broadcast_id,
                        BroadcastRecipient.status == "pending",
                    )
                )
                or 0
            )
            if pending == 0:
                broadcast = await session.get(Broadcast, broadcast_id)
                if broadcast:
                    broadcast.status = "completed"
        await session.commit()


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    db = Database(settings)
    bot = Bot(settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    try:
        while True:
            try:
                await tick(db, bot)
            except Exception:
                structlog.get_logger().exception("worker_tick_failed")
            try:
                await send_low_stock_alerts(db, bot)
            except Exception:
                structlog.get_logger().exception("low_stock_alert_tick_failed")
            try:
                await process_broadcasts(db, bot)
            except Exception:
                structlog.get_logger().exception("broadcast_tick_failed")
            await asyncio.sleep(settings.payment_poll_seconds)
    finally:
        await bot.session.close()
        await db.engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
