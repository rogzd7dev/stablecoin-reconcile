"""Tron data layer (read-only, TronGrid public API, no API key).

Parses TRC-20 account transaction records into normalized TransferEvents.
"""
from __future__ import annotations

from .models import TransferEvent, amount_from_raw


def parse_trc20_tx(tx: dict, chain: str = "tron") -> TransferEvent | None:
    """Parse one TronGrid TRC-20 transaction record. None if not a Transfer."""
    if tx.get("type") != "Transfer":
        return None
    info = tx.get("token_info") or {}
    symbol = info.get("symbol")
    if not symbol:
        return None
    decimals = int(info.get("decimals", 6))
    try:
        raw = int(tx["value"])
    except (KeyError, ValueError, TypeError):
        return None
    return TransferEvent(
        chain=chain,
        tx_hash=tx.get("transaction_id", ""),
        from_addr=tx.get("from", ""),
        to_addr=tx.get("to", ""),
        token=symbol,
        amount=amount_from_raw(raw, decimals),
        raw_amount=str(raw),
        decimals=decimals,
        timestamp=int(tx.get("block_timestamp", 0)) // 1000,
        confirmations=0,
        log_index=0,
        token_contract=info.get("address", ""),
    )


class TronClient:
    def __init__(self, chain_cfg: dict, transport):
        self.cfg = chain_cfg
        self.transport = transport
        self.api = chain_cfg["api"].rstrip("/")

    def fetch_transfers(self, address: str, limit: int = 200) -> list[TransferEvent]:
        url = (f"{self.api}/v1/accounts/{address}/transactions/trc20"
               f"?limit={limit}&only_confirmed=true")
        resp = self.transport.request_json("GET", url)
        known = {v["address"] for v in self.cfg["tokens"].values()}
        events = []
        for tx in (resp or {}).get("data", []):
            info = tx.get("token_info") or {}
            if known and info.get("address") not in known:
                continue
            ev = parse_trc20_tx(tx)
            if ev is not None:
                events.append(ev)
        events.sort(key=lambda e: e.timestamp)
        return events
