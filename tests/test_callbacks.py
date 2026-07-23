from app.bot.callbacks import PageCallback, PaymentCallback, QuantityCallback


def test_callback_round_trip_and_telegram_limit() -> None:
    value = PaymentCallback(order_id=123, provider="usdt").pack()
    assert PaymentCallback.unpack(value).order_id == 123
    assert len(value.encode()) <= 64


def test_quantity_callback_supports_negative_delta() -> None:
    value = QuantityCallback(product_id=9, delta=-1).pack()
    parsed = QuantityCallback.unpack(value)
    assert (parsed.product_id, parsed.delta) == (9, -1)


def test_page_callback_stays_within_limit() -> None:
    value = PageCallback(section="products", page=999, parent_id=123456).pack()
    assert len(value.encode()) <= 64
