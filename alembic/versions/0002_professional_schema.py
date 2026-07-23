"""Add ledgers, reviews, ticket threads, attempts, and broadcasts."""

from collections.abc import Sequence

from sqlalchemy import inspect

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

NEW_TABLES = (
    "balance_ledger",
    "order_status_history",
    "reviews",
    "ticket_messages",
    "coupon_policies",
    "coupon_redemptions",
    "payment_events",
    "delivery_attempts",
    "inventory_fingerprints",
    "broadcasts",
    "broadcast_recipients",
)


def upgrade() -> None:
    from app.db import models  # noqa: F401
    from app.db.base import Base

    bind = op.get_bind()
    unique_constraints = inspect(bind).get_unique_constraints("inventory_items")
    for constraint in unique_constraints:
        if constraint.get("column_names") == ["order_item_id"] and constraint.get("name"):
            if bind.dialect.name == "sqlite":
                with op.batch_alter_table("inventory_items") as batch:
                    batch.drop_constraint(str(constraint["name"]), type_="unique")
            else:
                op.drop_constraint(str(constraint["name"]), "inventory_items", type_="unique")
    for table_name in NEW_TABLES:
        Base.metadata.tables[table_name].create(bind=bind, checkfirst=True)


def downgrade() -> None:
    from app.db import models  # noqa: F401
    from app.db.base import Base

    bind = op.get_bind()
    for table_name in reversed(NEW_TABLES):
        Base.metadata.tables[table_name].drop(bind=bind, checkfirst=True)
