from decimal import Decimal

from app.services.crypto import TRANSFER_TOPIC, parse_usdt_transfers

DESTINATION = "0x1111111111111111111111111111111111111111"
CONTRACT = "0x55d398326f99059fF775485246999027B3197955"


def receipt(
    *, contract: str = CONTRACT, destination: str = DESTINATION, amount: int = 5 * 10**18
) -> dict[str, object]:
    return {
        "logs": [
            {
                "address": contract,
                "topics": [
                    TRANSFER_TOPIC,
                    "0x" + "0" * 64,
                    "0x" + destination.removeprefix("0x").rjust(64, "0"),
                ],
                "data": hex(amount),
            }
        ]
    }


def test_parses_exact_contract_and_destination() -> None:
    assert parse_usdt_transfers(receipt(), CONTRACT, DESTINATION, 18) == Decimal("5")


def test_rejects_wrong_contract() -> None:
    assert parse_usdt_transfers(receipt(contract="0x" + "2" * 40), CONTRACT, DESTINATION, 18) == 0


def test_rejects_wrong_destination() -> None:
    assert (
        parse_usdt_transfers(receipt(destination="0x" + "3" * 40), CONTRACT, DESTINATION, 18) == 0
    )
