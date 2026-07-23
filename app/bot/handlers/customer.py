import re
from decimal import Decimal
from html import escape

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.bot.callbacks import (
    CategoryCallback,
    OrderCallback,
    PageCallback,
    PaymentCallback,
    ProductCallback,
    QuantityCallback,
    RatingCallback,
    ReviewCallback,
)
from app.bot.keyboards import home_keyboard, language_keyboard, nav
from app.config import Settings
from app.db.models import (
    BalanceLedger,
    CartItem,
    Category,
    Order,
    OrderStatusHistory,
    Payment,
    Product,
    Review,
    Setting,
    SupportTicket,
    TicketMessage,
    User,
    WishlistItem,
)
from app.i18n import t
from app.services.crypto import verify_litecoin, verify_usdt_bep20
from app.services.delivery import deliver_order
from app.services.payments import finalize_paid_order
from app.services.reviews import upsert_verified_review
from app.services.store import (
    add_cart,
    cancel_pending_order,
    clear_cart,
    create_order,
    create_payment,
    get_or_create_user,
    stock_count,
    toggle_wishlist,
)
from app.services.support import add_ticket_message

router = Router(name="customer")


def payment_options(settings: Settings) -> list[tuple[str, str]]:
    options: list[tuple[str, str]] = []
    if settings.usdt_enabled:
        options.append(("₮ USDT BEP20", "usdt"))
    if settings.ltc_enabled:
        options.append(("Ł Litecoin", "ltc"))
    if settings.binance_enabled:
        options.append(("◈ Binance ID · manual approval", "binance"))
    options.append(("🎁 Reward balance", "balance"))
    return options


class Input(StatesGroup):
    search = State()
    coupon = State()
    txid = State()
    ticket_subject = State()
    ticket_message = State()
    review_text = State()


async def current_user(session: AsyncSession, telegram_id: int) -> User:
    user = await session.scalar(select(User).where(User.telegram_id == telegram_id))
    if not user:
        raise RuntimeError("Use /start first")
    return user


async def home_caption(session: AsyncSession, user: User, settings: Settings) -> str:
    order_count = (
        await session.scalar(select(func.count(Order.id)).where(Order.user_id == user.id)) or 0
    )
    store_row = await session.get(Setting, "store_name")
    tagline_row = await session.get(Setting, "tagline")
    announcement_row = await session.get(Setting, "announcement_text")
    store_name = store_row.value if store_row else settings.store_name
    tagline = tagline_row.value if tagline_row else settings.store_tagline
    announcement = (
        f"\n\n📣 {escape(announcement_row.value)}"
        if announcement_row and announcement_row.value
        else ""
    )
    name = escape(user.username or str(user.telegram_id))
    return (
        f"🟢 <b>{escape(store_name)}</b>\n<i>{escape(tagline)}</i>\n\n"
        f"Welcome, <b>{name}</b>\n🎁 Balance: <b>${user.balance}</b> · "
        f"📦 Orders: <b>{order_count}</b>\n\n⚡ Instant delivery · "
        f"🔒 Secure checkout{announcement}"
    )


async def maintenance(session: AsyncSession) -> bool:
    row = await session.get(Setting, "maintenance_mode")
    return bool(row and row.value.lower() == "true")


@router.message(Command("start"))
async def start(
    message: Message, command: CommandObject, session: AsyncSession, settings: Settings
) -> None:
    referral = (
        command.args.removeprefix("ref_")
        if command.args and command.args.startswith("ref_")
        else None
    )
    existing = await session.scalar(select(User.id).where(User.telegram_id == message.from_user.id))
    user = await get_or_create_user(
        session, message.from_user.id, message.from_user.username, referral
    )
    if await maintenance(session) and message.from_user.id not in settings.admin_ids:
        await message.answer(t(user.language, "maintenance"))
        return
    if existing is None:
        await message.answer(
            "Choose language / भाषा / Bahasa / 语言", reply_markup=language_keyboard()
        )
        return
    welcome = await session.get(Setting, "welcome_text")
    banner = await session.get(Setting, "welcome_banner_file_id")
    text = welcome.value if welcome else await home_caption(session, user, settings)
    keyboard = home_keyboard(message.from_user.id in settings.admin_ids, user.language)
    if banner and banner.value:
        await message.answer_photo(banner.value, caption=text, reply_markup=keyboard)
    else:
        await message.answer(text, reply_markup=keyboard)


@router.message(Command("language"))
async def choose_language(message: Message) -> None:
    await message.answer("Choose language / भाषा / Bahasa / 语言", reply_markup=language_keyboard())


@router.message(Command("cancel"))
async def cancel_flow(message: Message, session: AsyncSession, state: FSMContext) -> None:
    user = await current_user(session, message.from_user.id)
    await state.clear()
    await message.answer("Cancelled.", reply_markup=home_keyboard(language=user.language))


@router.message(Command("help"))
async def help_command(message: Message, session: AsyncSession) -> None:
    user = await current_user(session, message.from_user.id)
    await message.answer(
        "<b>MONK STORE commands</b>\n/start · /orders · /support · "
        "/language · /terms · /refund · /cancel",
        reply_markup=home_keyboard(language=user.language),
    )


@router.message(Command("orders"))
async def orders_command(message: Message, session: AsyncSession) -> None:
    user = await current_user(session, message.from_user.id)
    rows = list(
        (
            await session.scalars(
                select(Order).where(Order.user_id == user.id).order_by(Order.id.desc()).limit(10)
            )
        ).all()
    )
    text = "📦 <b>Orders</b>\n" + (
        "\n".join(f"#{row.id} · {row.status} · ${row.total}" for row in rows)
        if rows
        else t(user.language, "empty")
    )
    await message.answer(text, reply_markup=home_keyboard(language=user.language))


@router.message(Command("support"))
async def support_command(message: Message, session: AsyncSession) -> None:
    user = await current_user(session, message.from_user.id)
    await message.answer(
        "Open Support from the menu to create or review tickets.",
        reply_markup=home_keyboard(language=user.language),
    )


@router.callback_query(F.data.startswith("lang:"))
async def set_language(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await current_user(session, callback.from_user.id)
    user.language = callback.data.split(":", 1)[1]
    await callback.message.edit_text(
        f"✅ {t(user.language, 'welcome')}\n\n{t(user.language, 'browse')}",
        reply_markup=home_keyboard(language=user.language),
    )
    await callback.answer()


@router.callback_query(F.data.in_({"home", "categories", "best", "new", "trending"}))
async def browse(callback: CallbackQuery, session: AsyncSession, settings: Settings) -> None:
    user = await current_user(session, callback.from_user.id)
    if callback.data == "home":
        if callback.message.photo:
            await callback.message.delete()
            await callback.message.answer(
                await home_caption(session, user, settings),
                reply_markup=home_keyboard(
                    callback.from_user.id in settings.admin_ids, user.language
                ),
            )
        else:
            await callback.message.edit_text(
                await home_caption(session, user, settings),
                reply_markup=home_keyboard(
                    callback.from_user.id in settings.admin_ids, user.language
                ),
            )
        await callback.answer()
        return
    b = InlineKeyboardBuilder()
    if callback.data == "categories":
        rows = list(
            (
                await session.scalars(
                    select(Category)
                    .where(Category.enabled.is_(True))
                    .order_by(Category.sort_order, Category.name)
                    .limit(8)
                )
            ).all()
        )
        for row in rows:
            b.button(
                text=f"▰ {row.name}", callback_data=CategoryCallback(category_id=row.id).pack()
            )
        if len(rows) == 8:
            b.button(text="Next ›", callback_data=PageCallback(section="categories", page=1).pack())
        title = f"🛍 <b>{t(user.language, 'categories')}</b>"
    else:
        ordering = (
            Product.sales_count.desc()
            if callback.data in {"best", "trending"}
            else Product.created_at.desc()
        )
        rows = list(
            (
                await session.scalars(
                    select(Product).where(Product.enabled.is_(True)).order_by(ordering).limit(10)
                )
            ).all()
        )
        for row in rows:
            b.button(
                text=f"🔥 {row.name} · ${row.price}",
                callback_data=ProductCallback(product_id=row.id).pack(),
            )
        title = f"🔥 <b>{t(user.language, callback.data)}</b>"
    b.adjust(1)
    b.row(*nav(language=user.language))
    if callback.message.photo:
        await callback.message.delete()
        await callback.message.answer(
            title if rows else f"{title}\n\nNothing here yet.", reply_markup=b.as_markup()
        )
    else:
        await callback.message.edit_text(
            title if rows else f"{title}\n\nNothing here yet.", reply_markup=b.as_markup()
        )
    await callback.answer()


@router.callback_query(F.data.startswith("cat:"))
async def category_products(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await current_user(session, callback.from_user.id)
    category_id = int(callback.data.split(":")[1])
    products = list(
        (
            await session.scalars(
                select(Product)
                .where(Product.category_id == category_id, Product.enabled.is_(True))
                .order_by(Product.id)
                .limit(6)
            )
        ).all()
    )
    b = InlineKeyboardBuilder()
    for p in products:
        b.button(
            text=f"{p.name} · ${p.price}", callback_data=ProductCallback(product_id=p.id).pack()
        )
    if len(products) == 6:
        b.button(
            text="Next ›",
            callback_data=PageCallback(section="products", page=1, parent_id=category_id).pack(),
        )
    b.adjust(1)
    b.row(*nav("categories", user.language))
    if callback.message.photo:
        await callback.message.delete()
        await callback.message.answer(
            f"🟢 <b>{t(user.language, 'products')}</b>", reply_markup=b.as_markup()
        )
    else:
        await callback.message.edit_text(
            f"🟢 <b>{t(user.language, 'products')}</b>", reply_markup=b.as_markup()
        )
    await callback.answer()


@router.callback_query(F.data.startswith("product:"))
async def product_detail(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await current_user(session, callback.from_user.id)
    product = await session.get(Product, int(callback.data.split(":")[1]))
    if not product or not product.enabled:
        await callback.answer("Product unavailable", show_alert=True)
        return
    stock = await stock_count(session, product.id)
    rating = (
        await session.execute(
            select(func.coalesce(func.avg(Review.rating), 0), func.count(Review.id)).where(
                Review.product_id == product.id, Review.visible.is_(True)
            )
        )
    ).one()
    stock_text = f"✅ In stock: {stock}" if stock else "⛔ Out of stock"
    delivery_text = "⚡ Instant delivery" if product.instant_delivery else ""
    average = Decimal(str(rating[0])).quantize(Decimal("0.1"))
    caption = (
        f"🟢 <b>{product.name}</b>\n\n{product.description}\n\n"
        f"💵 <b>${product.price}</b>\n{stock_text}\n{delivery_text}\n"
        f"⭐ {average} ({rating[1]}) · {product.sales_count} sold"
    )
    b = InlineKeyboardBuilder()
    b.button(text=f"🛒 {t(user.language, 'cart')}", callback_data=f"add:{product.id}")
    b.button(text="⚡ Buy now", callback_data=f"buy:{product.id}")
    b.button(text=f"♡ {t(user.language, 'wishlist')}", callback_data=f"wish:{product.id}")
    b.button(text="⭐ Review", callback_data=ReviewCallback(product_id=product.id).pack())
    b.button(text="↗ Related products", callback_data=f"related:{product.id}")
    b.adjust(1)
    b.row(*nav(CategoryCallback(category_id=product.category_id).pack(), user.language))
    if product.image_file_id:
        await callback.message.answer_photo(
            product.image_file_id, caption=caption, reply_markup=b.as_markup()
        )
    else:
        await callback.message.edit_text(caption, reply_markup=b.as_markup())
    await callback.answer()


@router.callback_query(F.data.startswith("related:"))
async def related_products(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await current_user(session, callback.from_user.id)
    product = await session.get(Product, int(callback.data.split(":")[1]))
    if not product:
        await callback.answer("Product not found", show_alert=True)
        return
    rows = list(
        (
            await session.scalars(
                select(Product)
                .where(
                    Product.category_id == product.category_id,
                    Product.id != product.id,
                    Product.enabled.is_(True),
                )
                .order_by(Product.sales_count.desc())
                .limit(6)
            )
        ).all()
    )
    b = InlineKeyboardBuilder()
    for row in rows:
        b.button(
            text=f"{row.name} · ${row.price}",
            callback_data=ProductCallback(product_id=row.id).pack(),
        )
    b.adjust(1)
    b.row(*nav(ProductCallback(product_id=product.id).pack(), user.language))
    await callback.message.edit_text(
        "↗ <b>Related products</b>"
        if rows
        else f"↗ <b>Related products</b>\n\n{t(user.language, 'empty')}",
        reply_markup=b.as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("add:"))
async def add_to_cart(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await current_user(session, callback.from_user.id)
    try:
        await add_cart(session, user.id, int(callback.data.split(":")[1]))
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    await callback.answer("Added to cart ✓")


@router.callback_query(F.data.startswith("buy:"))
async def buy_now(callback: CallbackQuery, session: AsyncSession, settings: Settings) -> None:
    user = await current_user(session, callback.from_user.id)
    existing = (
        await session.scalar(select(func.count(CartItem.id)).where(CartItem.user_id == user.id))
        or 0
    )
    if existing:
        await callback.answer(
            "Your cart is not empty. Use cart checkout to avoid mixing orders.", show_alert=True
        )
        return
    try:
        await add_cart(session, user.id, int(callback.data.split(":")[1]))
        order = await create_order(session, user, settings)
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    b = InlineKeyboardBuilder()
    for label, provider in payment_options(settings):
        b.button(
            text=label, callback_data=PaymentCallback(order_id=order.id, provider=provider).pack()
        )
    b.button(text="Cancel order", callback_data=f"order_cancel:{order.id}")
    b.adjust(1)
    b.row(*nav())
    await callback.message.answer(
        f"⚡ <b>Buy now · Order #{order.id}</b>\nTotal: ${order.total}\nChoose payment:",
        reply_markup=b.as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("wish:"))
async def wishlist_toggle(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await current_user(session, callback.from_user.id)
    added = await toggle_wishlist(session, user.id, int(callback.data.split(":")[1]))
    await callback.answer("Saved ✓" if added else "Removed")


@router.callback_query(F.data.startswith("review:"))
async def review_rating(callback: CallbackQuery) -> None:
    product_id = int(callback.data.split(":")[1])
    b = InlineKeyboardBuilder()
    for rating in range(1, 6):
        b.button(
            text="⭐" * rating,
            callback_data=RatingCallback(product_id=product_id, rating=rating).pack(),
        )
    b.adjust(1)
    b.row(*nav(f"product:{product_id}"))
    await callback.message.edit_reply_markup(reply_markup=b.as_markup())
    await callback.answer("Choose a rating")


@router.callback_query(F.data.startswith("rate:"))
async def review_text_prompt(callback: CallbackQuery, state: FSMContext) -> None:
    _, product_id, rating = callback.data.split(":")
    await state.update_data(review_product_id=int(product_id), review_rating=int(rating))
    await state.set_state(Input.review_text)
    await callback.message.answer(
        "Send an optional review comment, or '-' for rating only:",
        reply_markup=InlineKeyboardBuilder().row(*nav(f"product:{product_id}")).as_markup(),
    )
    await callback.answer()


@router.message(Input.review_text)
async def save_review(message: Message, session: AsyncSession, state: FSMContext) -> None:
    user = await current_user(session, message.from_user.id)
    data = await state.get_data()
    try:
        await upsert_verified_review(
            session,
            user,
            int(data["review_product_id"]),
            int(data["review_rating"]),
            "" if message.text == "-" else message.text,
        )
    except (ValueError, PermissionError) as exc:
        await message.answer(str(exc))
        return
    await state.clear()
    await message.answer("✅ Review saved.", reply_markup=home_keyboard(language=user.language))


@router.callback_query(F.data.in_({"cart", "wishlist"}))
async def lists(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await current_user(session, callback.from_user.id)
    b = InlineKeyboardBuilder()
    if callback.data == "cart":
        rows = list(
            (
                await session.scalars(
                    select(CartItem)
                    .options(selectinload(CartItem.product))
                    .where(CartItem.user_id == user.id)
                )
            ).all()
        )
        total = sum((x.product.price * x.quantity for x in rows), Decimal("0"))
        text = (
            "🛒 <b>Your cart</b>\n\n"
            + "\n".join(
                f"{x.quantity}× {x.product.name} — ${x.product.price * x.quantity}" for x in rows
            )
            + f"\n\n<b>Total: ${total}</b>"
        )
        for x in rows:
            b.button(
                text=f"− {x.product.name}",
                callback_data=QuantityCallback(product_id=x.product_id, delta=-1).pack(),
            )
            b.button(
                text="+", callback_data=QuantityCallback(product_id=x.product_id, delta=1).pack()
            )
            b.button(text="Remove", callback_data=f"remove:{x.product_id}")
        if rows:
            b.button(text="Clear cart", callback_data="cart_clear")
            b.button(text="🏷 Apply coupon", callback_data="coupon")
            b.button(text="Secure checkout →", callback_data="checkout")
    else:
        rows = list(
            (
                await session.scalars(
                    select(WishlistItem)
                    .join(Product, Product.id == WishlistItem.product_id)
                    .options(selectinload(WishlistItem.product))
                    .where(WishlistItem.user_id == user.id, Product.enabled.is_(True))
                )
            ).all()
        )
        text = "💚 <b>Wishlist</b>"
        for x in rows:
            b.button(
                text=f"{x.product.name} · ${x.product.price}",
                callback_data=ProductCallback(product_id=x.product_id).pack(),
            )
            b.button(text="Add to cart", callback_data=f"wish_cart:{x.product_id}")
            b.button(text="Remove", callback_data=f"wish_remove:{x.product_id}")
    b.adjust(2)
    b.row(*nav(language=user.language))
    await callback.message.edit_text(
        text if rows else text + f"\n\n{t(user.language, 'empty')}", reply_markup=b.as_markup()
    )
    await callback.answer()


@router.callback_query(F.data.startswith("wish_remove:"))
async def wishlist_remove(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await current_user(session, callback.from_user.id)
    row = await session.scalar(
        select(WishlistItem)
        .where(
            WishlistItem.user_id == user.id,
            WishlistItem.product_id == int(callback.data.split(":")[1]),
        )
        .with_for_update()
    )
    if row:
        await session.delete(row)
    await session.flush()
    await lists(callback.model_copy(update={"data": "wishlist"}), session)


@router.callback_query(F.data.startswith("wish_cart:"))
async def wishlist_cart(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await current_user(session, callback.from_user.id)
    try:
        await add_cart(session, user.id, int(callback.data.split(":")[1]))
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    await callback.answer("Added to cart ✓")


@router.callback_query(F.data.startswith("qty:"))
async def quantity(callback: CallbackQuery, session: AsyncSession) -> None:
    _, pid, delta = callback.data.split(":")
    user = await current_user(session, callback.from_user.id)
    try:
        await add_cart(session, user.id, int(pid), int(delta))
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    await lists(callback.model_copy(update={"data": "cart"}), session)


@router.callback_query(F.data.startswith("remove:"))
async def remove_cart_item(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await current_user(session, callback.from_user.id)
    row = await session.scalar(
        select(CartItem)
        .where(CartItem.user_id == user.id, CartItem.product_id == int(callback.data.split(":")[1]))
        .with_for_update()
    )
    if row:
        await session.delete(row)
    await session.flush()
    await lists(callback.model_copy(update={"data": "cart"}), session)


@router.callback_query(F.data == "cart_clear")
async def clear_cart_callback(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await current_user(session, callback.from_user.id)
    await clear_cart(session, user.id)
    await callback.message.edit_text(
        "🛒 Cart cleared.", reply_markup=home_keyboard(language=user.language)
    )
    await callback.answer()


@router.message(Command("checkout"))
async def checkout_with_coupon(
    message: Message, command: CommandObject, session: AsyncSession, settings: Settings
) -> None:
    user = await current_user(session, message.from_user.id)
    try:
        order = await create_order(session, user, settings, command.args)
    except ValueError as exc:
        await message.answer(str(exc))
        return
    b = InlineKeyboardBuilder()
    for label, provider in payment_options(settings):
        b.button(
            text=label, callback_data=PaymentCallback(order_id=order.id, provider=provider).pack()
        )
    b.button(text="Cancel order", callback_data=f"order_cancel:{order.id}")
    b.adjust(1)
    b.row(*nav(language=user.language))
    await message.answer(
        f"Coupon applied ✓\n<b>Total: ${order.total}</b>", reply_markup=b.as_markup()
    )


@router.callback_query(F.data == "checkout")
async def checkout(callback: CallbackQuery, session: AsyncSession, settings: Settings) -> None:
    user = await current_user(session, callback.from_user.id)
    try:
        order = await create_order(session, user, settings)
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    b = InlineKeyboardBuilder()
    for label, provider in payment_options(settings):
        b.button(
            text=label, callback_data=PaymentCallback(order_id=order.id, provider=provider).pack()
        )
    b.button(text="Cancel order", callback_data=f"order_cancel:{order.id}")
    b.adjust(1)
    b.row(*nav("cart", user.language))
    await callback.message.edit_text(
        f"🔐 <b>Checkout #{order.id}</b>\nSubtotal: ${order.subtotal}\n"
        f"Discount: ${order.discount}\n<b>Total: ${order.total}</b>\n\n"
        "Select payment method:",
        reply_markup=b.as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("pay:"))
async def payment(
    callback: CallbackQuery, session: AsyncSession, settings: Settings, state: FSMContext
) -> None:
    _, oid, provider = callback.data.split(":")
    user = await current_user(session, callback.from_user.id)
    order = await session.scalar(
        select(Order).where(Order.id == int(oid), Order.user_id == user.id)
    )
    destinations = {
        "usdt": settings.usdt_bep20_address,
        "ltc": settings.ltc_address,
        "binance": settings.binance_id,
    }
    destination = destinations.get(provider, "")
    enabled = {
        "usdt": settings.usdt_enabled,
        "ltc": settings.ltc_enabled,
        "binance": settings.binance_enabled,
        "balance": True,
    }
    if provider not in enabled or not enabled[provider]:
        await callback.answer("Payment method is disabled", show_alert=True)
        return
    if not order:
        await callback.answer("Order not found", show_alert=True)
        return
    if provider == "balance":
        locked_user = await session.get(User, user.id, with_for_update=True)
        locked_order = await session.get(Order, order.id, with_for_update=True)
        if not locked_user or not locked_order or locked_order.status != "pending":
            await callback.answer("Order is no longer payable", show_alert=True)
            return
        if locked_user.balance < locked_order.total:
            await callback.answer("Insufficient reward balance", show_alert=True)
            return
        locked_user.balance -= locked_order.total
        session.add(
            BalanceLedger(
                user_id=locked_user.id,
                amount=-locked_order.total,
                balance_after=locked_user.balance,
                kind="order_payment",
                reason=f"Reward balance payment for order #{locked_order.id}",
                order_id=locked_order.id,
                idempotency_key=f"balance-payment:order:{locked_order.id}",
            )
        )
        if not await finalize_paid_order(session, locked_order, None, source="reward_balance"):
            await callback.answer("Order is no longer payable", show_alert=True)
            return
        await deliver_order(session, callback.bot, locked_order.id, settings)
        await callback.answer("Paid with rewards and delivered ✓", show_alert=True)
        return
    if not destination:
        await callback.answer("Payment method is not configured", show_alert=True)
        return
    payment_row = await create_payment(session, order, provider, destination, settings)
    await state.set_state(Input.txid)
    await state.update_data(order_id=order.id, provider=provider)
    note = (
        "Send the transaction ID after payment."
        if provider != "binance"
        else "Send your Binance payment reference; an admin will approve it."
    )
    confirmations = (
        settings.bsc_confirmations
        if provider == "usdt"
        else settings.ltc_confirmations
        if provider == "ltc"
        else "manual"
    )
    network = (
        "BSC / BEP20 only"
        if provider == "usdt"
        else "Litecoin network only"
        if provider == "ltc"
        else "Manual Binance reference"
    )
    payment_keyboard = InlineKeyboardBuilder()
    payment_keyboard.button(text="↻ Check payment", callback_data=f"check:{order.id}")
    payment_keyboard.button(text="Cancel order", callback_data=f"order_cancel:{order.id}")
    payment_keyboard.adjust(1)
    payment_keyboard.row(*nav(language=user.language))
    await callback.message.edit_text(
        f"🟢 <b>Payment</b>\nSend exactly <b>{payment_row.expected_amount}</b> via "
        f"{provider.upper()} to:\n<code>{destination}</code>\n\n⚠️ {network}\n"
        f"Confirmations required: {confirmations}\nExpires: "
        f"{order.reservation_expires_at:%Y-%m-%d %H:%M UTC}\n\n{note}",
        reply_markup=payment_keyboard.as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data == "coupon")
async def coupon_prompt(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    user = await current_user(session, callback.from_user.id)
    await state.set_state(Input.coupon)
    await callback.message.edit_text(
        "🏷 Send your coupon code:",
        reply_markup=InlineKeyboardBuilder().row(*nav("cart", user.language)).as_markup(),
    )
    await callback.answer()


@router.message(Input.coupon)
async def apply_coupon(
    message: Message, session: AsyncSession, settings: Settings, state: FSMContext
) -> None:
    user = await current_user(session, message.from_user.id)
    try:
        order = await create_order(session, user, settings, message.text.strip())
    except ValueError as exc:
        await message.answer(str(exc))
        return
    await state.clear()
    b = InlineKeyboardBuilder()
    for label, provider in payment_options(settings):
        b.button(
            text=label, callback_data=PaymentCallback(order_id=order.id, provider=provider).pack()
        )
    b.button(text="Cancel order", callback_data=f"order_cancel:{order.id}")
    b.adjust(1)
    b.row(*nav(language=user.language))
    await message.answer(
        f"🏷 Coupon applied\nDiscount: ${order.discount}\n<b>Total: ${order.total}</b>",
        reply_markup=b.as_markup(),
    )


@router.callback_query(F.data.startswith("order_cancel:"))
async def cancel_order_callback(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await current_user(session, callback.from_user.id)
    cancelled = await cancel_pending_order(session, int(callback.data.split(":")[1]), user.id)
    await callback.message.edit_text(
        "Order cancelled and reserved stock released."
        if cancelled
        else "Order can no longer be cancelled.",
        reply_markup=home_keyboard(language=user.language),
    )
    await callback.answer()


@router.message(Input.txid)
async def transaction_id(message: Message, session: AsyncSession, state: FSMContext) -> None:
    user = await current_user(session, message.from_user.id)
    data = await state.get_data()
    txid = message.text.strip()
    duplicate = await session.scalar(
        select(Payment.id).where(Payment.provider == data["provider"], Payment.txid == txid)
    )
    payment = await session.scalar(
        select(Payment)
        .where(Payment.order_id == data["order_id"], Payment.provider == data["provider"])
        .with_for_update()
    )
    valid_hash = (
        re.fullmatch(r"0x[0-9a-fA-F]{64}", txid)
        if data["provider"] == "usdt"
        else re.fullmatch(r"[0-9a-fA-F]{64}", txid)
        if data["provider"] == "ltc"
        else True
    )
    if not valid_hash:
        await message.answer("Invalid transaction ID format. Please check and resend.")
        return
    if not 3 <= len(txid) <= 255:
        await message.answer("Invalid payment reference length.")
        return
    if duplicate and (not payment or duplicate != payment.id):
        await message.answer("This transaction is already assigned to another order.")
        return
    if not payment:
        await state.clear()
        await message.answer("Payment session expired. Return to your order.")
        return
    payment.txid = txid
    await state.clear()
    await message.answer(
        "⏳ Payment submitted. Use Orders → Check payment for confirmation.",
        reply_markup=home_keyboard(language=user.language),
    )


@router.callback_query(F.data == "orders")
async def orders(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await current_user(session, callback.from_user.id)
    rows = list(
        (
            await session.scalars(
                select(Order).where(Order.user_id == user.id).order_by(Order.id.desc()).limit(10)
            )
        ).all()
    )
    b = InlineKeyboardBuilder()
    for row in rows:
        b.button(
            text=f"#{row.id} · {row.status} · ${row.total}",
            callback_data=OrderCallback(order_id=row.id).pack(),
        )
    if len(rows) == 10:
        b.button(text="Next ›", callback_data=PageCallback(section="orders", page=1).pack())
    b.adjust(1)
    b.row(*nav(language=user.language))
    title = f"📦 <b>{t(user.language, 'orders')}</b>"
    await callback.message.edit_text(
        title if rows else f"{title}\n\n{t(user.language, 'empty')}", reply_markup=b.as_markup()
    )
    await callback.answer()


@router.callback_query(F.data.startswith("page:"))
async def paginate(callback: CallbackQuery, session: AsyncSession) -> None:
    data = PageCallback.unpack(callback.data)
    user = await current_user(session, callback.from_user.id)
    b = InlineKeyboardBuilder()
    parent = data.parent_id
    if data.section == "categories":
        rows = list(
            (
                await session.scalars(
                    select(Category)
                    .where(Category.enabled.is_(True))
                    .order_by(Category.sort_order, Category.name)
                    .offset(data.page * 8)
                    .limit(8)
                )
            ).all()
        )
        [
            b.button(
                text=f"▰ {row.name}", callback_data=CategoryCallback(category_id=row.id).pack()
            )
            for row in rows
        ]
        title = t(user.language, "categories")
        size = 8
    elif data.section == "products":
        rows = list(
            (
                await session.scalars(
                    select(Product)
                    .where(Product.category_id == parent, Product.enabled.is_(True))
                    .order_by(Product.id)
                    .offset(data.page * 6)
                    .limit(6)
                )
            ).all()
        )
        [
            b.button(
                text=f"{row.name} · ${row.price}",
                callback_data=ProductCallback(product_id=row.id).pack(),
            )
            for row in rows
        ]
        title = t(user.language, "products")
        size = 6
    elif data.section == "orders":
        rows = list(
            (
                await session.scalars(
                    select(Order)
                    .where(Order.user_id == user.id)
                    .order_by(Order.id.desc())
                    .offset(data.page * 10)
                    .limit(10)
                )
            ).all()
        )
        [
            b.button(
                text=f"#{row.id} · {row.status} · ${row.total}",
                callback_data=OrderCallback(order_id=row.id).pack(),
            )
            for row in rows
        ]
        title = t(user.language, "orders")
        size = 10
    else:
        await callback.answer("Invalid page", show_alert=True)
        return
    if data.page > 0:
        b.button(
            text="‹ Previous",
            callback_data=PageCallback(
                section=data.section, page=data.page - 1, parent_id=parent
            ).pack(),
        )
    if len(rows) == size:
        b.button(
            text="Next ›",
            callback_data=PageCallback(
                section=data.section, page=data.page + 1, parent_id=parent
            ).pack(),
        )
    b.adjust(1)
    b.row(*nav(language=user.language))
    await callback.message.edit_text(
        f"<b>{title}</b> · page {data.page + 1}", reply_markup=b.as_markup()
    )
    await callback.answer()


@router.callback_query(F.data.startswith("order:"))
async def order_detail(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await current_user(session, callback.from_user.id)
    order = await session.scalar(
        select(Order).where(Order.id == int(callback.data.split(":")[1]), Order.user_id == user.id)
    )
    if not order:
        await callback.answer("Order not found", show_alert=True)
        return
    payment = await session.scalar(
        select(Payment).where(Payment.order_id == order.id).order_by(Payment.id.desc()).limit(1)
    )
    history = list(
        (
            await session.scalars(
                select(OrderStatusHistory)
                .where(OrderStatusHistory.order_id == order.id)
                .order_by(OrderStatusHistory.id)
            )
        ).all()
    )
    timeline = " → ".join(["created", *[row.status for row in history]]) or "created"
    products = "\n".join(
        f"{item.quantity}× {escape(item.product_name)} · ${item.unit_price * item.quantity}"
        for item in order.items
    )
    b = InlineKeyboardBuilder()
    b.button(text="↻ Check payment", callback_data=f"check:{order.id}")
    b.row(*nav("orders", user.language))
    await callback.message.edit_text(
        f"📦 <b>Order #{order.id}</b>\nStatus: <b>{order.status}</b>\n"
        f"Payment: {payment.provider if payment else 'not selected'}\n\n{products}\n\n"
        f"Total: ${order.total}\nCreated: {order.created_at:%Y-%m-%d %H:%M UTC}\n"
        f"Timeline: {timeline}",
        reply_markup=b.as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("check:"))
async def check_payment(callback: CallbackQuery, session: AsyncSession, settings: Settings) -> None:
    user = await current_user(session, callback.from_user.id)
    order_id = int(callback.data.split(":")[1])
    order = await session.scalar(
        select(Order).where(Order.id == order_id, Order.user_id == user.id).with_for_update()
    )
    payment = await session.scalar(
        select(Payment).where(Payment.order_id == order_id).with_for_update()
    )
    if not order or not payment or not payment.txid:
        await callback.answer("No transaction submitted", show_alert=True)
        return
    if payment.status == "confirmed":
        await callback.answer("Payment already confirmed ✓", show_alert=True)
        return
    if payment.provider == "usdt":
        result = await verify_usdt_bep20(payment.txid, payment.expected_amount, settings)
    elif payment.provider == "ltc":
        result = await verify_litecoin(payment.txid, payment.expected_amount, settings)
    else:
        await callback.answer("Awaiting manual admin approval", show_alert=True)
        return
    payment.confirmations = result.confirmations
    payment.raw_data = result.raw
    if result.valid:
        if order.status != "pending":
            payment.status = "rejected"
            await callback.answer(
                "Order was already processed with another payment", show_alert=True
            )
            return
        if not await finalize_paid_order(session, order, payment, source="user_check"):
            await callback.answer("Order was already processed", show_alert=True)
            return
        await deliver_order(session, callback.bot, order.id, settings)
        await callback.answer("Confirmed and delivered ✓", show_alert=True)
    else:
        required = (
            settings.bsc_confirmations if payment.provider == "usdt" else settings.ltc_confirmations
        )
        if result.amount > 0 and result.amount < payment.expected_amount:
            status = f"Underpaid: received {result.amount}, expected {payment.expected_amount}"
        elif result.amount >= payment.expected_amount and result.confirmations < required:
            status = f"Pending confirmations: {result.confirmations}/{required}"
        else:
            status = "Payment not found at the configured destination, or transaction is invalid"
        await callback.answer(status, show_alert=True)


@router.callback_query(F.data == "profile")
async def profile(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await current_user(session, callback.from_user.id)
    me = await callback.bot.get_me()
    total_orders = (
        await session.scalar(select(func.count(Order.id)).where(Order.user_id == user.id)) or 0
    )
    completed = (
        await session.scalar(
            select(func.count(Order.id)).where(
                Order.user_id == user.id, Order.status == "delivered"
            )
        )
        or 0
    )
    spent = await session.scalar(
        select(func.coalesce(func.sum(Order.total), 0)).where(
            Order.user_id == user.id, Order.status == "delivered"
        )
    ) or Decimal("0")
    referrals = (
        await session.scalar(select(func.count(User.id)).where(User.referred_by_id == user.id)) or 0
    )
    b = InlineKeyboardBuilder()
    b.button(text=f"🌐 {t(user.language, 'language')}", callback_data="choose_lang")
    b.row(*nav(language=user.language))
    await callback.message.edit_text(
        f"👤 <b>{t(user.language, 'profile')}</b>\n@{escape(user.username or '-')} · "
        f"joined {user.created_at:%Y-%m-%d}\nOrders: {total_orders} · completed: {completed}\n"
        f"Total spend: ${spent}\nReward balance: ${user.balance}\n"
        f"Successful referrals: {referrals}\nReferral link:\n"
        f"<code>https://t.me/{me.username}?start=ref_{user.referral_code}</code>",
        reply_markup=b.as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data == "choose_lang")
async def choose_lang_callback(callback: CallbackQuery) -> None:
    await callback.message.edit_text(
        "Choose language / भाषा / Bahasa / 语言", reply_markup=language_keyboard()
    )
    await callback.answer()


@router.callback_query(F.data == "search")
async def search_prompt(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    user = await current_user(session, callback.from_user.id)
    await state.set_state(Input.search)
    await callback.message.edit_text(
        "🔎 Send a product name or keyword:",
        reply_markup=InlineKeyboardBuilder().row(*nav(language=user.language)).as_markup(),
    )
    await callback.answer()


@router.message(Input.search)
async def search_results(message: Message, session: AsyncSession, state: FSMContext) -> None:
    user = await current_user(session, message.from_user.id)
    rows = list(
        (
            await session.scalars(
                select(Product)
                .where(
                    Product.enabled.is_(True),
                    or_(
                        Product.name.ilike(f"%{message.text}%"),
                        Product.description.ilike(f"%{message.text}%"),
                    ),
                )
                .limit(20)
            )
        ).all()
    )
    b = InlineKeyboardBuilder()
    [b.button(text=f"{p.name} · ${p.price}", callback_data=f"product:{p.id}") for p in rows]
    b.adjust(1)
    b.row(*nav(language=user.language))
    await state.clear()
    await message.answer(
        f"🔎 <b>{t(user.language, 'search')}</b>" if rows else t(user.language, "empty"),
        reply_markup=b.as_markup(),
    )


@router.callback_query(F.data == "support")
async def support(
    callback: CallbackQuery, session: AsyncSession, settings: Settings, state: FSMContext
) -> None:
    user = await current_user(session, callback.from_user.id)
    configured = await session.get(Setting, "support_url")
    support_url = configured.value if configured else settings.support_url
    b = InlineKeyboardBuilder()
    b.button(text="＋ New ticket", callback_data="ticket_new")
    b.button(text="🎫 My tickets", callback_data="ticket_list")
    b.button(text="💬 Direct support", url=support_url)
    b.adjust(1)
    b.row(*nav(language=user.language))
    await callback.message.edit_text(
        "🎫 <b>Support center</b>\nCreate a ticket or review an existing conversation.",
        reply_markup=b.as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data == "ticket_new")
async def new_ticket(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    user = await current_user(session, callback.from_user.id)
    await state.set_state(Input.ticket_subject)
    await callback.message.edit_text(
        "Send the ticket subject:",
        reply_markup=InlineKeyboardBuilder().row(*nav("support", user.language)).as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data == "ticket_list")
async def ticket_list(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await current_user(session, callback.from_user.id)
    rows = list(
        (
            await session.scalars(
                select(SupportTicket)
                .where(SupportTicket.user_id == user.id)
                .order_by(SupportTicket.id.desc())
                .limit(20)
            )
        ).all()
    )
    b = InlineKeyboardBuilder()
    for row in rows:
        b.button(
            text=f"#{row.id} · {row.subject[:28]} · {row.status}", callback_data=f"ticket:{row.id}"
        )
    b.adjust(1)
    b.row(*nav("support", user.language))
    await callback.message.edit_text(
        "🎫 <b>My tickets</b>" if rows else f"🎫 <b>My tickets</b>\n\n{t(user.language, 'empty')}",
        reply_markup=b.as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("ticket:"))
async def ticket_detail(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await current_user(session, callback.from_user.id)
    ticket_id = int(callback.data.split(":")[1])
    ticket = await session.scalar(
        select(SupportTicket).where(SupportTicket.id == ticket_id, SupportTicket.user_id == user.id)
    )
    if not ticket:
        await callback.answer("Ticket not found", show_alert=True)
        return
    messages = list(
        (
            await session.scalars(
                select(TicketMessage)
                .where(TicketMessage.ticket_id == ticket.id)
                .order_by(TicketMessage.id)
                .limit(20)
            )
        ).all()
    )
    lines = [
        f"<b>{'Admin' if row.sender_admin_id else 'You'}:</b> {escape(row.message)}"
        for row in messages
    ]
    await callback.message.edit_text(
        f"🎫 <b>Ticket #{ticket.id}</b> · {ticket.status}\n<b>{escape(ticket.subject)}</b>\n\n"
        + "\n\n".join(lines),
        reply_markup=InlineKeyboardBuilder().row(*nav("ticket_list", user.language)).as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data == "rewards")
async def rewards(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await current_user(session, callback.from_user.id)
    me = await callback.bot.get_me()
    rows = list(
        (
            await session.scalars(
                select(BalanceLedger)
                .where(BalanceLedger.user_id == user.id)
                .order_by(BalanceLedger.id.desc())
                .limit(10)
            )
        ).all()
    )
    history = "\n".join(f"{row.amount:+} · {escape(row.reason)}" for row in rows) or t(
        user.language, "empty"
    )
    await callback.message.edit_text(
        f"🎁 <b>{t(user.language, 'rewards')}</b>\nBalance: <b>${user.balance}</b>\n"
        f"Referral link: <code>https://t.me/{me.username}?start=ref_{user.referral_code}</code>\n\n"
        f"{history}",
        reply_markup=InlineKeyboardBuilder().row(*nav(language=user.language)).as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data == "policies")
async def policies(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await current_user(session, callback.from_user.id)
    terms_row = await session.get(Setting, "terms_text")
    refund_row = await session.get(Setting, "refund_policy_text")
    privacy_row = await session.get(Setting, "privacy_notice")
    terms_text = (
        terms_row.value if terms_row else "Digital products are supplied for lawful personal use."
    )
    refund_text = (
        refund_row.value
        if refund_row
        else "Contact support before delivery. Defective goods will be reviewed."
    )
    privacy_text = (
        privacy_row.value if privacy_row else "Only operational Telegram and order data is stored."
    )
    text = (
        f"📜 <b>{t(user.language, 'policies')}</b>\n\n<b>Terms</b>\n{terms_text}\n\n"
        f"<b>Refund policy</b>\n{refund_text}\n\n<b>Privacy</b>\n{privacy_text}"
    )
    await callback.message.edit_text(
        text[:4000],
        reply_markup=InlineKeyboardBuilder().row(*nav(language=user.language)).as_markup(),
    )
    await callback.answer()


@router.message(Input.ticket_subject)
async def ticket_subject(message: Message, state: FSMContext) -> None:
    await state.update_data(subject=message.text[:150])
    await state.set_state(Input.ticket_message)
    await message.answer(
        "Describe the issue:", reply_markup=InlineKeyboardBuilder().row(*nav()).as_markup()
    )


@router.message(Input.ticket_message)
async def ticket_message(message: Message, session: AsyncSession, state: FSMContext) -> None:
    user = await current_user(session, message.from_user.id)
    data = await state.get_data()
    attachment_file_id = None
    attachment_type = None
    if message.photo:
        attachment_file_id = message.photo[-1].file_id
        attachment_type = "photo"
    elif message.document:
        attachment_file_id = message.document.file_id
        attachment_type = "document"
    body = message.text or message.caption or "[attachment]"
    ticket = SupportTicket(user_id=user.id, subject=data["subject"], message=body, status="open")
    session.add(ticket)
    await session.flush()
    await add_ticket_message(
        session,
        ticket.id,
        body,
        user=user,
        attachment_file_id=attachment_file_id,
        attachment_type=attachment_type,
    )
    await state.clear()
    await message.answer(
        f"✅ Ticket #{ticket.id} opened.", reply_markup=home_keyboard(language=user.language)
    )


@router.message(Command("terms"))
async def terms(message: Message, session: AsyncSession) -> None:
    user = await current_user(session, message.from_user.id)
    row = await session.get(Setting, "terms")
    await message.answer(
        row.value
        if row
        else "Terms: Digital items are for the buyer's lawful personal use. "
        "Orders are final after delivery.",
        reply_markup=home_keyboard(language=user.language),
    )


@router.message(Command("refund"))
async def refund(message: Message, session: AsyncSession) -> None:
    user = await current_user(session, message.from_user.id)
    row = await session.get(Setting, "refund_policy")
    await message.answer(
        row.value
        if row
        else "Refund policy: Contact support before delivery. Delivered digital "
        "credentials cannot normally be refunded unless defective.",
        reply_markup=home_keyboard(language=user.language),
    )
