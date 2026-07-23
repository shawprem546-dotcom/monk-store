from decimal import Decimal

from app.services.crypto import ChainResult


def test_chain_result_preserves_decimal() -> None:
    result = ChainResult(True, Decimal("1.00000001"), 12, {})
    assert result.amount == Decimal("1.00000001")
