from decimal import Decimal

import pytest

from app.config import Settings
from app.services.store import payment_amount


def test_litecoin_quote_uses_locked_rate_and_decimal_precision() -> None:
    settings = Settings(ltc_usd_rate=Decimal("80"))
    assert payment_amount(Decimal("12"), "ltc", settings) == Decimal("0.15000000")


def test_litecoin_quote_rejects_invalid_rate() -> None:
    with pytest.raises(ValueError, match="LTC_USD_RATE"):
        payment_amount(Decimal("12"), "ltc", Settings(ltc_usd_rate=Decimal("0")))


def test_usdt_keeps_decimal_total() -> None:
    assert payment_amount(Decimal("12.345"), "usdt", Settings()) == Decimal("12.34500000")
