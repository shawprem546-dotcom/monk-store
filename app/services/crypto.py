import asyncio
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import aiohttp

from app.config import Settings


@dataclass(frozen=True)
class ChainResult:
    valid: bool
    amount: Decimal
    confirmations: int
    raw: dict[str, Any]


TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"


def parse_usdt_transfers(
    receipt: dict[str, Any], contract: str, destination: str, decimals: int
) -> Decimal:
    amount = Decimal("0")
    target_topic = "0x" + destination.lower().removeprefix("0x").rjust(64, "0")
    for log in receipt.get("logs", []):
        topics = [str(value).lower() for value in log.get("topics", [])]
        if (
            str(log.get("address", "")).lower() == contract.lower()
            and len(topics) >= 3
            and topics[0] == TRANSFER_TOPIC
            and topics[2] == target_topic
        ):
            amount += Decimal(int(str(log.get("data", "0x0")), 16)) / Decimal(10**decimals)
    return amount


async def verify_usdt_bep20(txid: str, expected: Decimal, settings: Settings) -> ChainResult:
    if not settings.bsc_rpc_url or not re.fullmatch(r"0x[0-9a-fA-F]{64}", txid):
        return ChainResult(False, Decimal("0"), 0, {"reason": "invalid configuration or txid"})
    async with aiohttp.ClientSession() as client:

        async def rpc(method: str, params: list[Any]) -> Any:
            for attempt in range(3):
                try:
                    async with client.post(
                        settings.bsc_rpc_url,
                        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                        timeout=aiohttp.ClientTimeout(total=20),
                    ) as response:
                        response.raise_for_status()
                        payload = await response.json()
                        if payload.get("error"):
                            raise RuntimeError("BSC RPC returned an error")
                        return payload.get("result")
                except (aiohttp.ClientError, TimeoutError):
                    if attempt == 2:
                        raise
                    await asyncio.sleep(0.5 * (2**attempt))
            raise RuntimeError("BSC RPC retry loop exhausted")

        receipt = await rpc("eth_getTransactionReceipt", [txid])
        current_hex = await rpc("eth_blockNumber", [])
        chain_hex = await rpc("eth_chainId", [])
    if not receipt or receipt.get("status") != "0x1":
        return ChainResult(False, Decimal("0"), 0, {"receipt": receipt})
    amount = parse_usdt_transfers(
        receipt,
        settings.usdt_bep20_contract,
        settings.usdt_bep20_address,
        settings.usdt_decimals,
    )
    confirmations = int(current_hex, 16) - int(receipt["blockNumber"], 16) + 1
    node_chain_id = int(chain_hex, 16)
    valid = (
        amount >= expected
        and confirmations >= settings.bsc_confirmations
        and settings.bsc_chain_id == 56
        and node_chain_id == settings.bsc_chain_id
    )
    return ChainResult(
        valid,
        amount,
        confirmations,
        {"receipt": receipt, "node_chain_id": node_chain_id},
    )


async def verify_litecoin(txid: str, expected: Decimal, settings: Settings) -> ChainResult:
    async with (
        aiohttp.ClientSession() as client,
        client.get(
            f"{settings.ltc_api_url}/txs/{txid}",
            params={"token": settings.ltc_api_token} if settings.ltc_api_token else None,
            timeout=aiohttp.ClientTimeout(total=20),
        ) as response,
    ):
        if response.status != 200:
            return ChainResult(False, Decimal("0"), 0, {"status": response.status})
        data = await response.json()
    satoshis = sum(
        out.get("value", 0)
        for out in data.get("outputs", [])
        if settings.ltc_address in out.get("addresses", [])
    )
    amount = Decimal(satoshis) / Decimal(100_000_000)
    confirmations = int(data.get("confirmations", 0))
    return ChainResult(
        amount >= expected and confirmations >= settings.ltc_confirmations,
        amount,
        confirmations,
        data,
    )
