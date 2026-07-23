from aiogram.filters.callback_data import CallbackData


class CategoryCallback(CallbackData, prefix="cat"):
    category_id: int


class ProductCallback(CallbackData, prefix="product"):
    product_id: int


class QuantityCallback(CallbackData, prefix="qty"):
    product_id: int
    delta: int


class PaymentCallback(CallbackData, prefix="pay"):
    order_id: int
    provider: str


class OrderCallback(CallbackData, prefix="order"):
    order_id: int


class ReviewCallback(CallbackData, prefix="review"):
    product_id: int


class RatingCallback(CallbackData, prefix="rate"):
    product_id: int
    rating: int


class PageCallback(CallbackData, prefix="page"):
    section: str
    page: int
    parent_id: int = 0
