from decimal import Decimal

import pytest
from cryptography.fernet import Fernet
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.models import Category, Product
from app.services.inventory import import_text_inventory


@pytest.mark.asyncio
async def test_inventory_import_deduplicates_without_plaintext_storage(
    session: AsyncSession,
) -> None:
    category = Category(name="C")
    session.add(category)
    await session.flush()
    product = Product(category_id=category.id, name="P", description="D", price=Decimal("1"))
    session.add(product)
    await session.flush()
    settings = Settings(encryption_key=Fernet.generate_key().decode())
    first = await import_text_inventory(session, product.id, ["secret", "secret", ""], settings)
    await session.flush()
    second = await import_text_inventory(session, product.id, ["secret", "new"], settings)
    assert (first.accepted, first.duplicate, first.invalid) == (1, 1, 1)
    assert (second.accepted, second.duplicate, second.invalid) == (1, 1, 0)
