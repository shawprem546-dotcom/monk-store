"""Initial MONK STORE schema."""

from collections.abc import Sequence

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    # Freeze the original release to its v1 table set. Later tables are created by
    # later revisions so existing v1 databases have a valid upgrade path.
    from sqlalchemy import MetaData

    from app.db import models  # noqa: F401
    from app.db.base import Base

    bind = op.get_bind()
    metadata = MetaData(naming_convention=Base.metadata.naming_convention)
    names = (
        "users",
        "categories",
        "products",
        "orders",
        "order_items",
        "inventory_items",
        "cart_items",
        "wishlist_items",
        "coupons",
        "payments",
        "support_tickets",
        "settings",
        "audit_logs",
    )
    for name in names:
        Base.metadata.tables[name].to_metadata(metadata)
    metadata.create_all(bind=bind, checkfirst=True)


def downgrade() -> None:
    from app.db import models  # noqa: F401
    from app.db.base import Base

    bind = op.get_bind()
    names = (
        "audit_logs",
        "settings",
        "support_tickets",
        "payments",
        "inventory_items",
        "order_items",
        "orders",
        "coupons",
        "wishlist_items",
        "cart_items",
        "products",
        "categories",
        "users",
    )
    for name in names:
        Base.metadata.tables[name].drop(bind=bind, checkfirst=True)
