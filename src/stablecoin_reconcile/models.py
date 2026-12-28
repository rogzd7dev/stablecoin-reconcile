"""Core data model: one normalized transfer event for every chain.

Amounts are always ``Decimal`` derived from the integer raw amount via
``scaleb`` so no precision is ever lost (floats are rejected).
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from decimal import Decimal


def amount_from_raw(raw, decimals: int) -> Decimal:
    """Convert an integer raw (smallest-unit) amount to a Decimal token amount.

    Exact: uses exponent shifting, never float division.
    """
    if isinstance(raw, float):
        raise TypeError("raw amount must be int/str, never float")
    raw_int = int(raw)
    if not isinstance(decimals, int) or decimals < 0:
        raise ValueError("decimals must be a non-negative int")
    return Decimal(raw_int).scaleb(-decimals)


@dataclass(frozen=True)
class TransferEvent:
    chain: str
    tx_hash: str
    from_addr: str
    to_addr: str
    token: str
    amount: Decimal
    raw_amount: str
    decimals: int
    timestamp: int
    confirmations: int
    log_index: int = 0
    token_contract: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        d["amount"] = format(self.amount, "f")
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "TransferEvent":
        return cls(
            chain=d["chain"],
            tx_hash=d["tx_hash"],
            from_addr=d.get("from_addr", ""),
            to_addr=d.get("to_addr", ""),
            token=d["token"],
            amount=Decimal(d["amount"]),
            raw_amount=str(d.get("raw_amount", "")),
            decimals=int(d.get("decimals", 6)),
            timestamp=int(d.get("timestamp", 0)),
            confirmations=int(d.get("confirmations", 0)),
            log_index=int(d.get("log_index", 0)),
            token_contract=d.get("token_contract", ""),
        )

    @property
    def key(self) -> str:
        return f"{self.chain}:{self.tx_hash}:{self.log_index}"
