from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards import nav
from app.config import Settings
from app.db.models import (
    AuditLog,
    BalanceLedger,
    Broadcast,
    BroadcastRecipient,
    Category,
    Coupon,
    CouponPolicy,
    InventoryItem,
    Order,
    OrderStatusHistory,
    Payment,
    Product,
    Review,
    Setting,
    SupportTicket,
    User,
)
from app.services.delivery import deliver_order
from app.services.inventory import import_text_inventory
from app.services.payments import finalize_paid_order
from app.services.referrals import reverse_referral
from app.services.support import add_ticket_message

router = Router(name="admin")


class AdminInput(StatesGroup):
    category_name = State()
    category_description = State()
    product_category = State()
    product_name = State()
    product_description = State()
    product_price = State()


def authorized(user_id: int, settings: Settings) -> bool:
    return user_id in settings.admin_ids


@router.message(Command("admin"))
async def admin_command(message: Message, settings: Settings) -> None:
    if await deny(message, settings):
        return
    await message.answer("⚙️ Admin access confirmed. Use the Admin button on Home or /adminhelp.")


async def deny(event: Message | CallbackQuery, settings: Settings) -> bool:
    if authorized(event.from_user.id, settings):
        return False
    if isinstance(event, CallbackQuery):
        await event.answer("Unauthorized", show_alert=True)
    else:
        await event.answer("Unauthorized")
    return True


@router.callback_query(F.data == "admin")
async def dashboard(callback: CallbackQuery, session: AsyncSession, settings: Settings) -> None:
    if await deny(callback, settings):
        return
    now = datetime.now(UTC)
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week = now - timedelta(days=7)
    month = now - timedelta(days=30)
    users = await session.scalar(select(func.count(User.id))) or 0
    new_day = await session.scalar(select(func.count(User.id)).where(User.created_at >= day)) or 0
    new_week = await session.scalar(select(func.count(User.id)).where(User.created_at >= week)) or 0
    new_month = (
        await session.scalar(select(func.count(User.id)).where(User.created_at >= month)) or 0
    )
    orders = await session.scalar(select(func.count(Order.id))) or 0
    completed = (
        await session.scalar(select(func.count(Order.id)).where(Order.status == "delivered")) or 0
    )
    pending_orders = (
        await session.scalar(select(func.count(Order.id)).where(Order.status == "pending")) or 0
    )
    revenue = await session.scalar(
        select(func.coalesce(func.sum(Order.total), 0)).where(Order.status == "delivered")
    ) or Decimal("0")
    revenue_day = await session.scalar(
        select(func.coalesce(func.sum(Order.total), 0)).where(
            Order.status == "delivered", Order.created_at >= day
        )
    ) or Decimal("0")
    revenue_week = await session.scalar(
        select(func.coalesce(func.sum(Order.total), 0)).where(
            Order.status == "delivered", Order.created_at >= week
        )
    ) or Decimal("0")
    revenue_month = await session.scalar(
        select(func.coalesce(func.sum(Order.total), 0)).where(
            Order.status == "delivered", Order.created_at >= month
        )
    ) or Decimal("0")
    pending = (
        await session.scalar(select(func.count(Payment.id)).where(Payment.status == "pending")) or 0
    )
    stock_units = (
        await session.scalar(
            select(func.count(InventoryItem.id)).where(InventoryItem.order_item_id.is_(None))
        )
        or 0
    )
    available = (
        select(func.count(InventoryItem.id))
        .where(
            InventoryItem.product_id == Product.id,
            InventoryItem.order_item_id.is_(None),
            or_(InventoryItem.reserved_until.is_(None), InventoryItem.reserved_until < func.now()),
        )
        .correlate(Product)
        .scalar_subquery()
    )
    low = (
        await session.scalar(
            select(func.count(Product.id)).where(
                Product.enabled.is_(True), available <= Product.low_stock_threshold
            )
        )
        or 0
    )
    out = (
        await session.scalar(
            select(func.count(Product.id)).where(Product.enabled.is_(True), available == 0)
        )
        or 0
    )
    open_tickets = (
        await session.scalar(
            select(func.count(SupportTicket.id)).where(
                SupportTicket.status.in_(["open", "answered"])
            )
        )
        or 0
    )
    b = InlineKeyboardBuilder()
    for label, data in [
        ("Products", "adm_products"),
        ("＋ Product", "adm_product_new"),
        ("Categories", "adm_categories"),
        ("＋ Category", "adm_category_new"),
        ("Orders / Payments", "adm_orders"),
        ("Users / Balances", "adm_users"),
        ("Coupons", "adm_coupons"),
        ("Reviews", "adm_reviews"),
        ("Tickets", "adm_tickets"),
        ("Settings", "adm_settings"),
    ]:
        b.button(text=label, callback_data=data)
    b.button(text="↻ Refresh", callback_data="admin")
    b.adjust(2)
    b.row(*nav())
    await callback.message.edit_text(
        f"⚙️ <b>ADMIN DASHBOARD</b>\n\nUsers: {users} · new 1d/7d/30d: "
        f"{new_day}/{new_week}/{new_month}\nOrders: {orders} · pending: {pending_orders} · "
        f"delivered: {completed}\nRevenue 1d/7d/30d/all: ${revenue_day} / ${revenue_week} / "
        f"${revenue_month} / ${revenue}\nStock units: {stock_units} · low: {low} · out: {out}\n"
        f"Pending payments: {pending} · open tickets: {open_tickets}",
        reply_markup=b.as_markup(),
    )
    await callback.answer()


@router.message(Command("adminhelp"))
async def admin_help(message: Message, settings: Settings) -> None:
    if await deny(message, settings):
        return
    await message.answer(
        "<b>Admin commands</b>\n/category_add name | description\n"
        "/category_edit id | field | value\n/product_add category_id | name | price | description\n"
        "/product_edit id | field | value\n/inventory_add product_id | secret (one per line)\n"
        "/product_image product_id (reply to photo)\n/toggle_product id\n/toggle_category id\n"
        "/coupon_add CODE | percent | max_uses\n/approve payment_id\n/reject payment_id\n"
        "/balance telegram_id | amount | reason\n/block_user telegram_id\n"
        "/reply ticket_id | message\n"
        "/setting key | value\n/broadcast message\n\n"
        "Broadcast requires /broadcast_confirm ID. Analytics: /analytics"
    )


@router.message(Command("cancel"))
async def admin_cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Admin flow cancelled.")


@router.callback_query(F.data == "adm_category_new")
async def category_new(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AdminInput.category_name)
    await callback.message.answer("Category name? Send /cancel to stop.")
    await callback.answer()


@router.message(AdminInput.category_name)
async def category_new_name(message: Message, state: FSMContext) -> None:
    await state.update_data(category_name=(message.text or "")[:100])
    await state.set_state(AdminInput.category_description)
    await message.answer("Category description?")


@router.message(AdminInput.category_description)
async def category_new_description(
    message: Message, session: AsyncSession, state: FSMContext
) -> None:
    data = await state.get_data()
    category = Category(name=data["category_name"], description=(message.text or "")[:2000])
    session.add(category)
    await session.flush()
    await state.clear()
    await message.answer(f"Category #{category.id} created ✓")


@router.callback_query(F.data == "adm_product_new")
async def product_new(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AdminInput.product_category)
    await callback.message.answer("Category ID for the new product? Send /cancel to stop.")
    await callback.answer()


@router.message(AdminInput.product_category)
async def product_new_category(message: Message, session: AsyncSession, state: FSMContext) -> None:
    try:
        category_id = int(message.text or "")
    except ValueError:
        await message.answer("Send a numeric category ID.")
        return
    if not await session.get(Category, category_id):
        await message.answer("Category not found.")
        return
    await state.update_data(product_category=category_id)
    await state.set_state(AdminInput.product_name)
    await message.answer("Product name?")


@router.message(AdminInput.product_name)
async def product_new_name(message: Message, state: FSMContext) -> None:
    await state.update_data(product_name=(message.text or "")[:150])
    await state.set_state(AdminInput.product_description)
    await message.answer("Product description?")


@router.message(AdminInput.product_description)
async def product_new_description(message: Message, state: FSMContext) -> None:
    await state.update_data(product_description=(message.text or "")[:4000])
    await state.set_state(AdminInput.product_price)
    await message.answer("Decimal price, for example 5.00?")


@router.message(AdminInput.product_price)
async def product_new_price(message: Message, session: AsyncSession, state: FSMContext) -> None:
    try:
        price = Decimal(message.text or "")
    except (InvalidOperation, ValueError):
        await message.answer("Invalid decimal price.")
        return
    if price < 0:
        await message.answer("Price cannot be negative.")
        return
    data = await state.get_data()
    product = Product(
        category_id=data["product_category"],
        name=data["product_name"],
        description=data["product_description"],
        price=price,
    )
    session.add(product)
    await session.flush()
    await state.clear()
    await message.answer(
        f"Product #{product.id} created ✓. Reply to a photo with "
        f"/product_image {product.id}, then add inventory."
    )


def parts(message: Message, count: int) -> list[str]:
    value = (message.text or "").split(maxsplit=1)
    if len(value) < 2:
        raise ValueError("Missing arguments")
    result = [x.strip() for x in value[1].split("|", maxsplit=count - 1)]
    if len(result) != count:
        raise ValueError(f"Expected {count} arguments separated by |")
    return result


@router.message(Command("category_add"))
async def category_add(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    try:
        name, description = parts(message, 2)
        session.add(Category(name=name, description=description))
        await message.answer("Category created ✓")
    except ValueError as exc:
        await message.answer(str(exc))


@router.message(Command("product_add"))
async def product_add(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    try:
        category, name, price, description = parts(message, 4)
        session.add(
            Product(
                category_id=int(category), name=name, price=Decimal(price), description=description
            )
        )
        await message.answer("Product created ✓")
    except (ValueError, ArithmeticError) as exc:
        await message.answer(str(exc))


@router.message(Command("inventory_add"))
async def inventory_add(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    try:
        product, payload = parts(message, 2)
        values = payload.splitlines()
        summary = await import_text_inventory(session, int(product), values, settings)
        await message.answer(
            f"Import complete · accepted {summary.accepted} · duplicate "
            f"{summary.duplicate} · invalid {summary.invalid}"
        )
    except (ValueError, ArithmeticError, LookupError) as exc:
        await message.answer(str(exc))


@router.message(Command("product_image"))
async def product_image(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    try:
        pid = int((message.text or "").split()[1])
        photo_message = message.reply_to_message
        product = await session.get(Product, pid)
        if not photo_message or not photo_message.photo or not product:
            raise ValueError("Reply to a photo with /product_image ID")
        product.image_file_id = photo_message.photo[-1].file_id
        await message.answer("Image saved ✓")
    except (ValueError, IndexError) as exc:
        await message.answer(str(exc))


@router.message(Command("inventory_document"))
async def inventory_document(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    try:
        product_id = int((message.text or "").split()[1])
        source = message.reply_to_message
        if not source or not source.document:
            raise ValueError("Reply to a document with /inventory_document PRODUCT_ID")
        if source.document.file_size and source.document.file_size > 20_000_000:
            raise ValueError("Digital inventory files must be 20 MB or smaller")
        if await session.get(Product, product_id) is None:
            raise ValueError("Product not found")
        duplicate = await session.scalar(
            select(InventoryItem.id).where(
                InventoryItem.product_id == product_id,
                InventoryItem.file_id == source.document.file_id,
            )
        )
        if duplicate is not None:
            raise ValueError("This Telegram file is already in this product's inventory")
        session.add(
            InventoryItem(
                product_id=product_id, payload_encrypted="", file_id=source.document.file_id
            )
        )
        await message.answer("Digital file added to inventory ✓")
    except (ValueError, IndexError) as exc:
        await message.answer(str(exc))


@router.message(Command("inventory_file"))
async def inventory_file(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    try:
        product_id = int((message.text or "").split()[1])
        source = message.reply_to_message
        if not source or not source.document:
            raise ValueError("Reply to a UTF-8 text file with /inventory_file PRODUCT_ID")
        buffer = await message.bot.download(source.document)
        if buffer is None:
            raise ValueError("Telegram file download failed")
        raw = buffer.read()
        if len(raw) > 2_000_000:
            raise ValueError("Inventory text file exceeds 2 MB")
        values = raw.decode("utf-8").splitlines()
        summary = await import_text_inventory(session, product_id, values, settings)
        await message.answer(
            f"Import complete · accepted {summary.accepted} · duplicate "
            f"{summary.duplicate} · invalid {summary.invalid}"
        )
    except (ValueError, IndexError, UnicodeDecodeError, LookupError) as exc:
        await message.answer(str(exc))


@router.message(Command("toggle_product"))
async def toggle_product(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    product = await session.get(Product, int((message.text or "").split()[1]))
    product.enabled = not product.enabled
    await message.answer(f"Product enabled: {product.enabled}")


@router.message(Command("toggle_category"))
async def toggle_category(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    category = await session.get(Category, int((message.text or "").split()[1]))
    category.enabled = not category.enabled
    await message.answer(f"Category enabled: {category.enabled}")


@router.message(Command("coupon_add"))
async def coupon_add(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    code, percent_text, maximum_text = parts(message, 3)
    percent = int(percent_text)
    maximum = int(maximum_text)
    if not 1 <= percent <= 100 or maximum <= 0:
        await message.answer("Percent must be 1-100 and max uses positive")
        return
    session.add(Coupon(code=code.upper(), percent_off=percent, max_uses=maximum))
    await message.answer("Coupon created ✓")


@router.message(Command("toggle_coupon"))
async def toggle_coupon(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    code = (message.text or "").split()[1].upper()
    coupon = await session.scalar(select(Coupon).where(Coupon.code == code).with_for_update())
    if not coupon:
        await message.answer("Coupon not found")
        return
    coupon.enabled = not coupon.enabled
    await message.answer(f"Coupon enabled: {coupon.enabled}")


@router.message(Command("coupon_edit"))
async def coupon_edit(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    code, percent_text, max_uses_text = parts(message, 3)
    coupon = await session.scalar(
        select(Coupon).where(Coupon.code == code.upper()).with_for_update()
    )
    if not coupon:
        await message.answer("Coupon not found")
        return
    percent = int(percent_text)
    maximum = int(max_uses_text)
    if not 1 <= percent <= 100 or maximum <= 0:
        await message.answer("Percent must be 1-100 and max uses positive")
        return
    coupon.percent_off = percent
    coupon.max_uses = maximum
    await message.answer("Coupon updated ✓")


@router.message(Command("coupon_policy"))
async def coupon_policy(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    code, per_user_text, minimum_text, maximum_text = parts(message, 4)
    coupon = await session.scalar(select(Coupon).where(Coupon.code == code.upper()))
    if not coupon:
        await message.answer("Coupon not found")
        return
    per_user = int(per_user_text)
    minimum = Decimal(minimum_text)
    maximum = None if maximum_text == "-" else Decimal(maximum_text)
    if per_user <= 0 or minimum < 0 or (maximum is not None and maximum <= 0):
        await message.answer("Invalid coupon policy ranges")
        return
    row = await session.get(CouponPolicy, coupon.id)
    if row:
        row.per_user_limit = per_user
        row.minimum_order = minimum
        row.maximum_discount = maximum
    else:
        session.add(
            CouponPolicy(
                coupon_id=coupon.id,
                per_user_limit=per_user,
                minimum_order=minimum,
                maximum_discount=maximum,
            )
        )
    await message.answer("Coupon policy saved ✓")


@router.message(Command("approve"))
async def approve(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    payment = await session.get(Payment, int((message.text or "").split()[1]), with_for_update=True)
    if not payment or payment.status == "confirmed":
        await message.answer("Already processed or missing")
        return
    order = await session.get(Order, payment.order_id, with_for_update=True)
    if not order or order.status != "pending":
        payment.status = "rejected"
        await message.answer("Order was already processed; payment rejected")
        return
    if payment.provider != "binance":
        await message.answer("Only explicitly manual Binance payments may be approved")
        return
    if not await finalize_paid_order(
        session, order, payment, source=f"admin:{message.from_user.id}"
    ):
        await message.answer("Order was already processed")
        return
    session.add(
        AuditLog(
            actor_telegram_id=message.from_user.id,
            action="manual_payment_approval",
            entity="payment",
            entity_id=str(payment.id),
            data={"provider": payment.provider, "order_id": order.id},
            created_at=datetime.now(UTC),
        )
    )
    await deliver_order(session, message.bot, order.id, settings)
    await message.answer("Payment approved and order delivered ✓")


@router.message(Command("balance"))
async def balance(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    telegram_id, amount_text, reason = parts(message, 3)
    user = await session.scalar(
        select(User).where(User.telegram_id == int(telegram_id)).with_for_update()
    )
    if not user:
        await message.answer("User not found")
        return
    amount = Decimal(amount_text)
    user.balance += amount
    key = f"admin-adjustment:{message.from_user.id}:{message.message_id}"
    session.add(
        BalanceLedger(
            user_id=user.id,
            amount=amount,
            balance_after=user.balance,
            kind="admin_adjustment",
            reason=reason[:255],
            actor_telegram_id=message.from_user.id,
            idempotency_key=key,
        )
    )
    session.add(
        AuditLog(
            actor_telegram_id=message.from_user.id,
            action="balance_adjustment",
            entity="user",
            entity_id=str(user.id),
            data={"amount": str(amount), "reason": reason},
            created_at=datetime.now(UTC),
        )
    )
    await message.answer(f"New balance: ${user.balance}")


@router.message(Command("reply"))
async def reply_ticket(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    ticket_id, answer = parts(message, 2)
    ticket = await session.get(SupportTicket, int(ticket_id))
    if not ticket:
        await message.answer("Ticket not found")
        return
    ticket.admin_reply = answer
    await add_ticket_message(session, ticket.id, answer, admin_id=message.from_user.id)
    user = await session.get(User, ticket.user_id)
    await message.bot.send_message(user.telegram_id, f"🎫 Ticket #{ticket.id} reply:\n{answer}")
    await message.answer("Reply sent ✓")


@router.message(Command("setting"))
async def setting(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    key, value = parts(message, 2)
    allowed_text = {
        "store_name",
        "tagline",
        "welcome_text",
        "welcome_banner_file_id",
        "store_banner_file_id",
        "payment_banner_file_id",
        "order_completed_banner_file_id",
        "admin_dashboard_banner_file_id",
        "product_placeholder_file_id",
        "support_url",
        "terms_text",
        "refund_policy_text",
        "privacy_notice",
        "announcement_text",
    }
    allowed_bool = {"maintenance_mode", "low_stock_notifications"}
    allowed_int = {"referral_rate", "order_expiry_minutes", "default_low_stock_threshold"}
    if key in allowed_bool and value.lower() not in {"true", "false"}:
        await message.answer("Boolean setting must be true or false")
        return
    if key in allowed_int:
        try:
            number = int(value)
        except ValueError:
            await message.answer("This setting requires an integer")
            return
        if number < 0 or (key == "referral_rate" and number > 100):
            await message.answer("Setting value is outside the allowed range")
            return
    elif key not in allowed_text and key not in allowed_bool:
        await message.answer("Unknown or protected setting key")
        return
    if len(value) > 4000:
        await message.answer("Setting value is too long")
        return
    row = await session.get(Setting, key)
    if row:
        row.value = value
    else:
        session.add(Setting(key=key, value=value))
    session.add(
        AuditLog(
            actor_telegram_id=message.from_user.id,
            action="setting_update",
            entity="setting",
            entity_id=key,
            data={"value": ("[telegram-file-id]" if key.endswith("_file_id") else value)},
            created_at=datetime.now(UTC),
        )
    )
    await message.answer("Setting saved ✓")


@router.message(Command("broadcast"))
async def broadcast_preview(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    source = message.reply_to_message
    text = (
        (message.text or "").split(maxsplit=1)[1]
        if len((message.text or "").split(maxsplit=1)) > 1
        else ""
    )
    content_type = "text"
    file_id = None
    if source and source.photo:
        content_type = "photo"
        file_id = source.photo[-1].file_id
        text = source.caption or text
    elif source and source.document:
        content_type = "document"
        file_id = source.document.file_id
        text = source.caption or text
    if not text and not file_id:
        await message.answer("Provide text or reply to a photo/document")
        return
    row = Broadcast(
        actor_telegram_id=message.from_user.id,
        content_type=content_type,
        text=text,
        file_id=file_id,
        status="draft",
    )
    session.add(row)
    await session.flush()
    if content_type == "photo":
        await message.answer_photo(file_id, caption=f"<b>Broadcast #{row.id} preview</b>\n\n{text}")
    elif content_type == "document":
        await message.answer_document(file_id, caption=f"Broadcast #{row.id} preview\n{text}")
    else:
        await message.answer(f"<b>Broadcast #{row.id} preview</b>\n\n{text}")
    await message.answer(f"Send <code>/broadcast_confirm {row.id}</code> to queue delivery.")


@router.message(Command("broadcast_confirm"))
async def broadcast_confirm(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    try:
        broadcast_id = int((message.text or "").split()[1])
    except (IndexError, ValueError):
        await message.answer("Usage: /broadcast_confirm ID")
        return
    row = await session.scalar(
        select(Broadcast)
        .where(
            Broadcast.id == broadcast_id,
            Broadcast.actor_telegram_id == message.from_user.id,
            Broadcast.status == "draft",
        )
        .with_for_update()
    )
    if not row:
        await message.answer("Draft broadcast not found")
        return
    user_ids = list(
        (await session.scalars(select(User.id).where(User.is_blocked.is_(False)))).all()
    )
    session.add_all(
        [BroadcastRecipient(broadcast_id=row.id, user_id=user_id) for user_id in user_ids]
    )
    row.status = "queued"
    await message.answer(f"Broadcast #{row.id} queued for {len(user_ids)} recipients")


@router.message(Command("analytics"))
async def analytics(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    products = (
        await session.execute(
            select(Product.name, Product.sales_count).order_by(Product.sales_count.desc()).limit(10)
        )
    ).all()
    await message.answer(
        "📈 <b>Sales analytics</b>\n" + "\n".join(f"{name}: {count}" for name, count in products)
    )


@router.message(Command("order_find"))
async def order_find(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    query = (message.text or "").split(maxsplit=1)[1].strip()
    conditions = [Payment.txid.ilike(f"%{query}%"), User.username.ilike(f"%{query}%")]
    if query.isdigit():
        conditions.extend([Order.id == int(query), User.telegram_id == int(query)])
    rows = (
        await session.execute(
            select(
                Order.id,
                Order.status,
                Order.total,
                User.telegram_id,
                Payment.provider,
                Payment.txid,
            )
            .join(User, User.id == Order.user_id)
            .outerjoin(Payment, Payment.order_id == Order.id)
            .where(or_(*conditions))
            .order_by(Order.id.desc())
            .limit(20)
        )
    ).all()
    body = "\n".join(
        f"#{row.id} · {row.status} · ${row.total} · {row.telegram_id} · "
        f"{row.provider or '-'} · {(row.txid or '-')[:16]}"
        for row in rows
    )
    await message.answer("🔎 <b>Order search</b>\n" + (body or "No matches"))


@router.message(Command("user_find"))
async def user_find(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    query = (message.text or "").split(maxsplit=1)[1].strip()
    conditions = [User.username.ilike(f"%{query}%")]
    if query.isdigit():
        conditions.extend([User.id == int(query), User.telegram_id == int(query)])
    rows = list(
        (
            await session.scalars(
                select(User).where(or_(*conditions)).order_by(User.id.desc()).limit(20)
            )
        ).all()
    )
    body = "\n".join(
        f"#{row.id} · {row.telegram_id} · @{row.username or '-'} · ${row.balance} · "
        f"{'blocked' if row.is_blocked else 'active'}"
        for row in rows
    )
    await message.answer("🔎 <b>User search</b>\n" + (body or "No matches"))


@router.message(Command("product_edit"))
async def product_edit(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    product_id, field, value = parts(message, 3)
    product = await session.get(Product, int(product_id), with_for_update=True)
    if not product:
        await message.answer("Product not found")
        return
    if field not in {
        "name",
        "description",
        "price",
        "category_id",
        "low_stock_threshold",
        "instant_delivery",
    }:
        await message.answer("Field is not editable")
        return
    parsed: object = value
    if field == "price":
        parsed = Decimal(value)
    elif field in {"category_id", "low_stock_threshold"}:
        parsed = int(value)
    elif field == "instant_delivery":
        parsed = value.lower() in {"1", "true", "yes", "on"}
    setattr(product, field, parsed)
    await message.answer("Product updated ✓")


@router.message(Command("category_edit"))
async def category_edit(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    category_id, field, value = parts(message, 3)
    category = await session.get(Category, int(category_id), with_for_update=True)
    if not category:
        await message.answer("Category not found")
        return
    if field not in {"name", "description", "sort_order"}:
        await message.answer("Field is not editable")
        return
    setattr(category, field, int(value) if field == "sort_order" else value)
    await message.answer("Category updated ✓")


@router.message(Command("reject"))
async def reject_payment(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    payment = await session.get(Payment, int((message.text or "").split()[1]), with_for_update=True)
    if not payment or payment.status != "pending":
        await message.answer("Pending payment not found")
        return
    payment.status = "rejected"
    session.add(
        AuditLog(
            actor_telegram_id=message.from_user.id,
            action="payment_rejection",
            entity="payment",
            entity_id=str(payment.id),
            data={},
            created_at=datetime.now(UTC),
        )
    )
    await message.answer("Payment rejected ✓")


@router.message(Command("retry_delivery"))
async def retry_delivery(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    order = await session.get(Order, int((message.text or "").split()[1]), with_for_update=True)
    if not order or order.status != "paid":
        await message.answer("Only paid, not-yet-delivered orders can be retried")
        return
    try:
        delivered = await deliver_order(session, message.bot, order.id, settings)
    except RuntimeError as exc:
        await message.answer(f"Retry stopped safely: {exc}")
        return
    await message.answer("Delivery completed ✓" if delivered else "Order was already delivered")


@router.message(Command("mark_refunded"))
async def mark_refunded(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    order_id, reason = parts(message, 2)
    order = await session.get(Order, int(order_id), with_for_update=True)
    if not order or order.status not in {"paid", "delivered"}:
        await message.answer("Paid or delivered order not found")
        return
    order.status = "refunded"
    await reverse_referral(session, order)
    session.add(
        OrderStatusHistory(
            order_id=order.id, status="refunded", note=reason[:255], event_key=f"refund:{order.id}"
        )
    )
    session.add(
        AuditLog(
            actor_telegram_id=message.from_user.id,
            action="record_refund",
            entity="order",
            entity_id=str(order.id),
            data={"reason": reason, "on_chain_refund": False},
            created_at=datetime.now(UTC),
        )
    )
    await message.answer("Refund status recorded. No on-chain transfer was performed.")


@router.message(Command("block_user"))
async def block_user(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    telegram_id = int((message.text or "").split()[1])
    user = await session.scalar(
        select(User).where(User.telegram_id == telegram_id).with_for_update()
    )
    if not user:
        await message.answer("User not found")
        return
    user.is_blocked = not user.is_blocked
    session.add(
        AuditLog(
            actor_telegram_id=message.from_user.id,
            action="user_block_toggle",
            entity="user",
            entity_id=str(user.id),
            data={"blocked": user.is_blocked},
            created_at=datetime.now(UTC),
        )
    )
    await message.answer(f"User blocked: {user.is_blocked}")


@router.message(Command("review_hide"))
async def review_hide(message: Message, session: AsyncSession, settings: Settings) -> None:
    if await deny(message, settings):
        return
    review = await session.get(Review, int((message.text or "").split()[1]), with_for_update=True)
    if not review:
        await message.answer("Review not found")
        return
    review.visible = not review.visible
    session.add(
        AuditLog(
            actor_telegram_id=message.from_user.id,
            action="review_visibility",
            entity="review",
            entity_id=str(review.id),
            data={"visible": review.visible},
            created_at=datetime.now(UTC),
        )
    )
    await message.answer(f"Review visible: {review.visible}")


@router.callback_query(F.data.startswith("adm_"))
async def admin_section(callback: CallbackQuery, session: AsyncSession, settings: Settings) -> None:
    if await deny(callback, settings):
        return
    section = callback.data.removeprefix("adm_")
    if section == "products":
        rows = (
            await session.execute(
                select(Product.id, Product.name, Product.price, Product.enabled)
                .order_by(Product.id.desc())
                .limit(20)
            )
        ).all()
        body = "\n".join(f"#{i} {n} · ${p} · {'on' if e else 'off'}" for i, n, p, e in rows)
    elif section == "categories":
        rows = (
            await session.execute(
                select(Category.id, Category.name, Category.enabled).order_by(
                    Category.sort_order, Category.id
                )
            )
        ).all()
        body = "\n".join(f"#{i} {n} · {'on' if e else 'off'}" for i, n, e in rows)
    elif section == "orders":
        rows = (
            await session.execute(
                select(Order.id, Order.status, Order.total).order_by(Order.id.desc()).limit(20)
            )
        ).all()
        body = "\n".join(f"#{i} {s} · ${total}" for i, s, total in rows)
    elif section == "users":
        rows = (
            await session.execute(
                select(User.telegram_id, User.username, User.balance, User.is_blocked)
                .order_by(User.id.desc())
                .limit(20)
            )
        ).all()
        body = "\n".join(
            f"{i} @{n or '-'} · ${bal} · {'blocked' if blocked else 'active'}"
            for i, n, bal, blocked in rows
        )
    elif section == "coupons":
        rows = (
            await session.execute(
                select(Coupon.code, Coupon.percent_off, Coupon.uses, Coupon.enabled)
                .order_by(Coupon.id.desc())
                .limit(20)
            )
        ).all()
        body = "\n".join(
            f"{c}: {p}% · {uses} uses · {'on' if e else 'off'}" for c, p, uses, e in rows
        )
    elif section == "reviews":
        rows = (
            await session.execute(
                select(Review.id, Review.rating, Review.text, Review.visible)
                .order_by(Review.id.desc())
                .limit(20)
            )
        ).all()
        body = "\n".join(
            f"#{i} {'⭐' * rating} · {text[:40]} · {'shown' if visible else 'hidden'}"
            for i, rating, text, visible in rows
        )
    elif section == "tickets":
        rows = (
            await session.execute(
                select(SupportTicket.id, SupportTicket.subject, SupportTicket.status)
                .order_by(SupportTicket.id.desc())
                .limit(20)
            )
        ).all()
        body = "\n".join(f"#{i} {subject} · {status}" for i, subject, status in rows)
    else:
        rows = (
            await session.execute(
                select(Setting.key, Setting.value).order_by(Setting.key).limit(30)
            )
        ).all()
        body = "\n".join(f"{key} = {value}" for key, value in rows)
    await callback.message.edit_text(
        f"⚙️ <b>{section.title()}</b>\n\n{body or 'Nothing here yet.'}\n\n"
        "Use /adminhelp for edit commands.",
        reply_markup=InlineKeyboardBuilder().row(*nav("admin")).as_markup(),
    )
    await callback.answer()
