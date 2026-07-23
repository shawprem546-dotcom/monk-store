from sqlalchemy import create_mock_engine
from sqlalchemy.dialects import postgresql

from app.db import models  # noqa: F401
from app.db.base import Base


def test_full_schema_compiles_for_postgresql() -> None:
    statements: list[str] = []
    engine = create_mock_engine(
        "postgresql://",
        lambda sql, *args, **kwargs: statements.append(
            str(sql.compile(dialect=postgresql.dialect()))  # type: ignore[no-untyped-call]
        ),
    )
    Base.metadata.create_all(engine)
    ddl = "\n".join(statements)
    for table in (
        "users",
        "categories",
        "products",
        "inventory_items",
        "orders",
        "order_items",
        "payments",
        "support_tickets",
        "balance_ledger",
        "reviews",
        "ticket_messages",
        "coupon_redemptions",
        "payment_events",
        "delivery_attempts",
        "broadcasts",
    ):
        assert f"CREATE TABLE {table}" in ddl
