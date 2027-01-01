"""EVM data layer (Ethereum, Arbitrum, Base, and other EVM chains).

Read-only: eth_blockNumber, eth_getLogs, eth_getBlockByNumber only.
Parses ERC-20 Transfer logs into normalized TransferEvent records.
"""
from __future__ import annotations

from .models import TransferEvent, amount_from_raw

TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"


def _topic_addr(topic: str) -> str:
    return "0x" + topic[-40:].lower()


def parse_transfer_log(log: dict, chain: str, token: str, decimals: int,
                       block_timestamp: int, head_block: int) -> TransferEvent | None:
    """Parse one eth_getLogs entry. Returns None for non-Transfer/malformed logs."""
    topics = log.get("topics") or []
    if len(topics) < 3 or topics[0].lower() != TRANSFER_TOPIC:
        return None
    try:
        block_number = int(log["blockNumber"], 16)
        raw = int(log["data"], 16)
        log_index = int(log.get("logIndex", "0x0"), 16)
    except (KeyError, ValueError):
        return None
    return TransferEvent(
        chain=chain,
        tx_hash=log.get("transactionHash", ""),
        from_addr=_topic_addr(topics[1]),
        to_addr=_topic_addr(topics[2]),
        token=token,
        amount=amount_from_raw(raw, decimals),
        raw_amount=str(raw),
        decimals=decimals,
        timestamp=int(block_timestamp),
        confirmations=max(0, head_block - block_number),
        log_index=log_index,
        token_contract=(log.get("address") or "").lower(),
    )


class EvmClient:
    """Fetches Transfer events for configured tokens via an injected transport."""

    def __init__(self, chain_name: str, chain_cfg: dict, transport):
        self.chain = chain_name
        self.cfg = chain_cfg
        self.transport = transport
        self.rpc = chain_cfg["rpc"]

    def _rpc(self, method: str, params: list):
        resp = self.transport.request_json(
            "POST", self.rpc,
            {"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        if isinstance(resp, dict) and "error" in resp:
            raise RuntimeError(f"{self.chain} RPC {method} error: {resp['error']}")
        return resp["result"]

    def head_block(self) -> int:
        return int(self._rpc("eth_blockNumber", []), 16)

    def block_timestamp(self, block_number: int) -> int:
        blk = self._rpc("eth_getBlockByNumber", [hex(block_number), False])
        return int(blk["timestamp"], 16)

    def _log_tokens(self, tokens: list[str] | None) -> list[str]:
        """Configured tokens that eth_getLogs can query by contract address.

        By default, entries without a contract address (Arc's native USDC
        view) and testnet-only entries are skipped. Asking for a token that
        has no contract address is an error, never a silent gap.
        """
        cfg = self.cfg["tokens"]

        def has_contract(symbol: str) -> bool:
            return str(cfg[symbol]["address"]).lower().startswith("0x")

        if tokens:
            wanted = [t for t in tokens if t in cfg]
            bad = [t for t in wanted if not has_contract(t)]
            if bad:
                raise ValueError(f"{self.chain}: no contract address to query "
                                 f"for {', '.join(bad)}")
            return wanted
        return [t for t in cfg
                if has_contract(t) and not t.endswith("_TESTNET")]

    def fetch_transfers(self, address: str, from_block: int, to_block: int,
                        tokens: list[str] | None = None) -> list[TransferEvent]:
        """All Transfer events of the configured tokens involving ``address``."""
        head = self.head_block()
        wanted = self._log_tokens(tokens)
        addr = address.lower()
        ts_cache: dict[int, int] = {}
        events: list[TransferEvent] = []
        for symbol in wanted:
            tcfg = self.cfg["tokens"][symbol]
            logs = self._rpc("eth_getLogs", [{
                "address": tcfg["address"],
                "topics": [TRANSFER_TOPIC],
                "fromBlock": hex(from_block),
                "toBlock": hex(to_block),
            }])
            for log in logs or []:
                topics = log.get("topics") or []
                if len(topics) < 3:
                    continue
                if _topic_addr(topics[1]) != addr and _topic_addr(topics[2]) != addr:
                    continue
                bn = int(log["blockNumber"], 16)
                if bn not in ts_cache:
                    ts_cache[bn] = self.block_timestamp(bn)
                ev = parse_transfer_log(log, self.chain, symbol,
                                        int(tcfg["decimals"]), ts_cache[bn], head)
                if ev is not None:
                    events.append(ev)
        events.sort(key=lambda e: (e.timestamp, e.log_index))
        return events
