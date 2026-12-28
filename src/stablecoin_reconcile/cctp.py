"""CCTP cross-chain attribution.

Pairs a source-chain burn (DepositForBurn) with the destination-chain mint
(MintAndWithdraw / receiveMessage) of the same CCTP message. Primary key is
the message hash; fallback key is (source domain, destination domain, nonce,
amount, recipient). Anything that cannot be paired is returned as an
unpaired record with a trace note -- never dropped silently.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal


@dataclass
class CctpBurn:
    chain: str
    tx_hash: str
    nonce: int
    amount: Decimal
    sender: str
    recipient: str
    source_domain: int
    dest_domain: int
    message_hash: str = ""
    timestamp: int = 0
    token: str = "USDC"


@dataclass
class CctpMint:
    chain: str
    tx_hash: str
    nonce: int
    amount: Decimal
    recipient: str
    source_domain: int
    dest_domain: int
    message_hash: str = ""
    timestamp: int = 0
    token: str = "USDC"


@dataclass
class AttributionRecord:
    status: str  # "paired" | "unpaired_burn" | "unpaired_mint"
    amount: Decimal
    token: str
    burn: CctpBurn | None = None
    mint: CctpMint | None = None
    pair_key: str = ""
    trace: str = ""


def _fallback_key(source_domain, dest_domain, nonce, amount, recipient) -> str:
    return (f"fb:{source_domain}>{dest_domain}:nonce={nonce}:"
            f"amt={format(amount, 'f')}:rcpt={recipient.lower()}")


def pair_cctp(burns: list[CctpBurn], mints: list[CctpMint]) -> list[AttributionRecord]:
    """Pair burns with mints; return paired + unpaired records, all traced."""
    records: list[AttributionRecord] = []
    mint_by_hash: dict[str, CctpMint] = {}
    mint_by_fallback: dict[str, CctpMint] = {}
    for m in mints:
        if m.message_hash:
            mint_by_hash[m.message_hash.lower()] = m
        mint_by_fallback[_fallback_key(m.source_domain, m.dest_domain, m.nonce,
                                       m.amount, m.recipient)] = m
    used_mints: set[int] = set()

    for b in burns:
        match = None
        key = ""
        if b.message_hash and b.message_hash.lower() in mint_by_hash:
            cand = mint_by_hash[b.message_hash.lower()]
            if id(cand) not in used_mints:
                match, key = cand, f"hash:{b.message_hash.lower()}"
        if match is None:
            fk = _fallback_key(b.source_domain, b.dest_domain, b.nonce,
                               b.amount, b.recipient)
            cand = mint_by_fallback.get(fk)
            if cand is not None and id(cand) not in used_mints:
                match, key = cand, fk
        if match is not None:
            used_mints.add(id(match))
            records.append(AttributionRecord(
                status="paired", amount=b.amount, token=b.token,
                burn=b, mint=match, pair_key=key,
                trace=f"burn {b.chain}:{b.tx_hash} paired with mint "
                      f"{match.chain}:{match.tx_hash} via {key.split(':')[0]} key"))
        else:
            records.append(AttributionRecord(
                status="unpaired_burn", amount=b.amount, token=b.token, burn=b,
                trace=f"burn {b.chain}:{b.tx_hash} nonce={b.nonce} has no "
                      f"matching mint; left unpaired"))
    for m in mints:
        if id(m) not in used_mints:
            records.append(AttributionRecord(
                status="unpaired_mint", amount=m.amount, token=m.token, mint=m,
                trace=f"mint {m.chain}:{m.tx_hash} nonce={m.nonce} has no "
                      f"matching burn; left unpaired"))
    return records
