from typing import cast

from sqlalchemy import Numeric, Table, UniqueConstraint

from app.db.models import Payment, Product


def test_product_price_is_fixed_precision_numeric() -> None:
    assert isinstance(Product.__table__.c.price.type, Numeric)


def test_payment_has_idempotency_constraints() -> None:
    table = cast(Table, Payment.__table__)
    unique_sets = {
        tuple(column.name for column in constraint.columns)
        for constraint in table.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert ("provider", "txid") in unique_sets
    assert ("order_id", "provider") in unique_sets
