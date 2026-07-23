from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.i18n import t


def home_keyboard(admin: bool = False, language: str = "en") -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for icon, key, data in [
        ("🛍", "categories", "categories"),
        ("🔥", "best", "best"),
        ("✨", "new", "new"),
        ("📈", "trending", "trending"),
        ("🔎", "search", "search"),
        ("💚", "wishlist", "wishlist"),
        ("🛒", "cart", "cart"),
        ("📦", "orders", "orders"),
        ("👤", "profile", "profile"),
        ("🎁", "rewards", "rewards"),
        ("🎫", "support", "support"),
        ("📜", "policies", "policies"),
    ]:
        text = f"{icon} {t(language, key)}"
        b.button(text=text, callback_data=data)
    if admin:
        b.button(text="⚙️ Admin", callback_data="admin")
    b.adjust(2)
    return b.as_markup()


def nav(back: str = "home", language: str = "en") -> list[InlineKeyboardButton]:
    return [
        InlineKeyboardButton(text=f"‹ {t(language, 'back')}", callback_data=back),
        InlineKeyboardButton(text=f"⌂ {t(language, 'home')}", callback_data="home"),
    ]


def language_keyboard() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for label, code in [("English", "en"), ("हिन्दी", "hi"), ("Indonesia", "id"), ("中文", "zh")]:
        b.button(text=label, callback_data=f"lang:{code}")
    b.adjust(2)
    b.row(InlineKeyboardButton(text="⌂ Home", callback_data="home"))
    return b.as_markup()
