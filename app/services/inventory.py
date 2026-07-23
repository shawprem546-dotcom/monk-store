import hashlib
import hmac
from dataclasses import dataclass

from cryptography.fernet import Fernet
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.models import InventoryFingerprint, InventoryItem, Product


@dataclass(frozen=True)
class ImportSummary:
    accepted: int
    duplicate: int
    invalid: int


def fingerprint(value: str, settings: Settings) -> str:
    return hmac.new(settings.encryption_key.encode(), value.encode(), hashlib.sha256).hexdigest()


async def import_text_inventory(
    session: AsyncSession,
    product_id: int,
    values: list[str],
    settings: Settings,
    *,
    maximum: int = 1000,
) -> ImportSummary:
    product = await session.get(Product, product_id)
    if not product:
        raise LookupError("Product not found")
    crypt = Fernet(settings.encryption_key.encode())
    accepted = duplicate = invalid = 0
    seen: set[str] = set()
    for raw in values[:maximum]:
        value = raw.strip()
        if not value or len(value) > 4000:
            invalid += 1
            continue
        digest = fingerprint(value, settings)
        if digest in seen or await session.scalar(
            select(InventoryFingerprint.id).where(
                InventoryFingerprint.product_id == product_id,
                InventoryFingerprint.digest == digest,
            )
        ):
            duplicate += 1
            continue
        seen.add(digest)
        item = InventoryItem(
            product_id=product_id,
            payload_encrypted=crypt.encrypt(value.encode()).decode(),
        )
        session.add(item)
        await session.flush()
        session.add(
            InventoryFingerprint(inventory_item_id=item.id, product_id=product_id, digest=digest)
        )
        accepted += 1
    invalid += max(0, len(values) - maximum)
    return ImportSummary(accepted, duplicate, invalid)
