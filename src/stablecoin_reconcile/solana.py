"""Solana data layer (read-only, public RPC, no API key).

Derives SPL token transfers for a watched owner from the pre/post token
balance diff of a parsed transaction. Note: balance-diff parsing identifies
the watched owner's side exactly; the counterparty address is not present
in balance entries, so the far side is left empty and flagged in the trace
by an empty address (documented in README).
"""
from __future__ import annotations

from .models import TransferEvent, amount_from_raw


def _balances_by_account(balances: list[dict]) -> dict:
    out = {}
    for b in balances or []:
        amt = (b.get("uiTokenAmount") or {}).get("amount", "0")
        out[b.get("accountIndex")] = (b.get("mint", ""), b.get("owner", ""), int(amt),
                                      int((b.get("uiTokenAmount") or {}).get("decimals", 6)))
    return out


def parse_solana_tx(tx: dict, signature: str, watched_owner: str,
                    mint_to_symbol: dict, head_slot: int = 0) -> list[TransferEvent]:
    """Return one event per (mint) whose watched-owner balance changed."""
    meta = (tx or {}).get("meta") or {}
    if meta.get("err") is not None:
        return []
    pre = _balances_by_account(meta.get("preTokenBalances"))
    post = _balances_by_account(meta.get("postTokenBalances"))
    block_time = int((tx or {}).get("blockTime") or 0)
    slot = int((tx or {}).get("slot") or 0)
    events: list[TransferEvent] = []
    for idx in sorted(set(pre) | set(post)):
        p = pre.get(idx)
        q = post.get(idx)
        ref = q or p
        if ref is None:
            continue
        mint, owner, _, decimals = ref
        if owner != watched_owner or mint not in mint_to_symbol:
            continue
        delta = (q[2] if q else 0) - (p[2] if p else 0)
        if delta == 0:
            continue
        raw = abs(delta)
        ev = TransferEvent(
            chain="solana",
            tx_hash=signature,
            from_addr=watched_owner if delta < 0 else "",
            to_addr=watched_owner if delta > 0 else "",
            token=mint_to_symbol[mint],
            amount=amount_from_raw(raw, decimals),
            raw_amount=str(raw),
            decimals=decimals,
            timestamp=block_time,
            confirmations=max(0, head_slot - slot) if head_slot else 0,
            log_index=idx if isinstance(idx, int) else 0,
            token_contract=mint,
        )
        events.append(ev)
    return events


class SolanaClient:
    def __init__(self, chain_cfg: dict, transport):
        self.cfg = chain_cfg
        self.transport = transport
        self.rpc = chain_cfg["rpc"]

    def _rpc(self, method: str, params: list):
        resp = self.transport.request_json(
            "POST", self.rpc,
            {"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        if isinstance(resp, dict) and "error" in resp:
            raise RuntimeError(f"solana RPC {method} error: {resp['error']}")
        return resp.get("result")

    def fetch_transfers(self, address: str, limit: int = 100) -> list[TransferEvent]:
        mint_to_symbol = {v["address"]: k for k, v in self.cfg["tokens"].items()}
        sigs = self._rpc("getSignaturesForAddress", [address, {"limit": limit}]) or []
        head_slot = self._rpc("getSlot", []) or 0
        events: list[TransferEvent] = []
        for s in sigs:
            if s.get("err") is not None:
                continue
            sig = s["signature"]
            tx = self._rpc("getTransaction",
                           [sig, {"encoding": "jsonParsed",
                                  "maxSupportedTransactionVersion": 0}])
            if tx:
                events.extend(parse_solana_tx(tx, sig, address, mint_to_symbol, head_slot))
        events.sort(key=lambda e: e.timestamp)
        return events
