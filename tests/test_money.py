from decimal import Decimal

from app.services.store import MONEY


def test_money_precision() -> None:
    assert (Decimal("1") / Decimal("3")).quantize(MONEY) == Decimal("0.33333333")
