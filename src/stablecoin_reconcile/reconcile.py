"""Reconciliation engine.

Matches on-chain TransferEvents against a local orders / receivables list
(CSV import) by chain + token + receiving address + time window + amount.
Every order and every leftover event ends up in exactly one of four
buckets, each with a human-readable trace line:

* matched          -- amount and payer match an on-chain event
* amount_mismatch  -- an in-window event from the expected payer (or any
                      in-window event to the receiving address) exists but
                      its amount differs
* missing          -- no candidate event at all
* extra            -- on-chain events never consumed by any order
"""
from __future__ import annotations

import csv
import io
from bisect import bisect_left, bisect_right
from collections import deque
from dataclasses import dataclass, field
from decimal import Decimal

from .models import TransferEvent


@dataclass
class Order:
    order_id: str
    chain: str
    token: str
    amount: Decimal
    to_addr: str
    from_addr: str = ""
    window_start: int = 0
    window_end: int = 0
    memo: str = ""


@dataclass
class ReconItem:
    category: str  # matched | amount_mismatch | missing | extra
    order: Order | None
    event: TransferEvent | None
    trace: str


@dataclass
class ReconReport:
    items: list[ReconItem] = field(default_factory=list)

    def by_category(self, category: str) -> list[ReconItem]:
        return [i for i in self.items if i.category == category]

    def counts(self) -> dict:
        out = {"matched": 0, "amount_mismatch": 0, "missing": 0, "extra": 0}
        for i in self.items:
            out[i.category] += 1
        return out

    def to_dict(self) -> dict:
        return {
            "counts": self.counts(),
            "items": [
                {
                    "category": i.category,
                    "order_id": i.order.order_id if i.order else None,
                    "tx_hash": i.event.tx_hash if i.event else None,
                    "chain": (i.event.chain if i.event else i.order.chain),
                    "token": (i.event.token if i.event else i.order.token),
                    "amount": (format(i.event.amount, "f") if i.event
                               else format(i.order.amount, "f")),
                    "trace": i.trace,
                }
                for i in self.items
            ],
        }


def load_orders_csv(text: str) -> list[Order]:
    """Parse orders CSV.

    Columns: order_id,chain,token,amount,to_addr,from_addr,
             window_start,window_end,memo  (from_addr/memo optional)
    """
    orders: list[Order] = []
    reader = csv.DictReader(io.StringIO(text))
    for row in reader:
        orders.append(Order(
            order_id=(row.get("order_id") or "").strip(),
            chain=(row.get("chain") or "").strip(),
            token=(row.get("token") or "").strip(),
            amount=Decimal((row.get("amount") or "0").strip()),
            to_addr=(row.get("to_addr") or "").strip(),
            from_addr=(row.get("from_addr") or "").strip(),
            window_start=int((row.get("window_start") or "0").strip() or 0),
            window_end=int((row.get("window_end") or "0").strip() or 0),
            memo=(row.get("memo") or "").strip(),
        ))
    return orders


def _norm(addr: str) -> str:
    return addr.strip().lower()


def _payer_filter(orders, events):
    """Events sent by the order's expected payer; all if none is named."""
    masks: dict[str, int] = {}

    def allowed(oi, local):
        if not orders[oi].from_addr:
            return None
        if not masks:
            groups: dict[str, list[int]] = {}
            for n, ei in enumerate(local):
                groups.setdefault(_norm(events[ei].from_addr), []).append(n)
            masks.update((p, _mask(g)) for p, g in groups.items())
        return masks.get(_norm(orders[oi].from_addr), 0)
    return allowed


def _other_amount_filter(orders, events):
    """Events whose amount differs from the order's."""
    same: dict[Decimal, list[int]] = {}

    def allowed(oi, local):
        if not same:
            for n, ei in enumerate(local):
                same.setdefault(events[ei].amount, []).append(n)
        return ~_mask(same.get(orders[oi].amount))
    return allowed


def _mask(indices) -> int:
    """Bit set holding the given (sorted) indices."""
    if not indices:
        return 0
    buf = bytearray(indices[-1] // 8 + 1)
    for i in indices:
        buf[i >> 3] |= 1 << (i & 7)
    return int.from_bytes(buf, "little")


def _match_layer(order_ids, free, edges):
    """Maximum matching for one layer of one group of orders and events.

    Events are bit positions; ``free`` holds the events not
    taken by an earlier layer and ``edges(oi)`` the events order ``oi`` may
    take. Orders are served in the given sequence, each by a breadth-first
    augmenting-path search that looks at candidates in event order. A free
    candidate is taken at once, and existing pairings change only along the
    shortest alternating path. Returns {order: event}.
    """
    match_e: dict[int, int] = {}
    match_o: dict[int, int] = {}
    alive = free        # events that can still be part of an augmenting path
    for u0 in order_ids:
        unseen = alive
        parent: dict[int, int] = {}
        # Each entry is one order and its newly seen events, read lazily.
        queue: deque = deque()
        u, found = u0, None
        while True:
            new = edges(u) & unseen
            hit = new & free
            if hit:
                found = (hit & -hit).bit_length() - 1
                parent[found] = u
                break
            if new:
                unseen ^= new
                queue.append((u, bin(new)[:1:-1], 0))
            if not queue:
                break
            src, bits, pos = queue.popleft()
            v = bits.index("1", pos)
            if bits.find("1", v + 1) >= 0:
                queue.appendleft((src, bits, v + 1))
            parent[v] = src
            u = match_e[v]
        if found is None:
            # Nothing reached from here can ever lead to a free event, so
            # later searches may skip all of it without changing the result.
            alive = unseen
            continue
        free ^= 1 << found
        v = found
        while True:
            u = parent[v]
            previous = match_o.get(u)
            match_e[v] = u
            match_o[u] = v
            if u == u0:
                break
            v = previous
    return match_o


def reconcile(orders: list[Order], events: list[TransferEvent]) -> ReconReport:
    report = ReconReport()
    ordered_events = sorted(events, key=lambda e: (e.timestamp, e.log_index, e.key))
    sorted_orders = sorted(orders, key=lambda o: (o.window_start, o.order_id))
    # Orders are processed in report order (window_start, order_id);
    # reassigning an already-correct pairing is left to the
    # breadth-first augmenting search, never to processing order.

    # An order can only meet events of its own chain, token and receiving
    # address, so each such group is matched on its own. Inside a group the
    # events are in time order and a payment window is a contiguous range.
    event_groups: dict[tuple, list[int]] = {}
    for ei, e in enumerate(ordered_events):
        event_groups.setdefault((e.chain, e.token, _norm(e.to_addr)), []).append(ei)
    order_groups: dict[tuple, list[int]] = {}
    for oi, o in enumerate(sorted_orders):
        key = (o.chain, o.token, _norm(o.to_addr))
        if key in event_groups:
            order_groups.setdefault(key, []).append(oi)

    assigned: dict[int, tuple[int, str]] = {}
    consumed: set[int] = set()

    def run_layer(category, ois, eis, allowed) -> None:
        """Match orders ``ois`` to events ``eis``. ``allowed(oi)`` narrows the
        payment window to the events this layer accepts (None: all of them)."""
        ois = [oi for oi in ois if oi not in assigned]
        eis = [ei for ei in eis if ei not in consumed]
        if not ois or not eis:
            return
        times = [ordered_events[ei].timestamp for ei in eis]

        def edges(oi: int) -> int:
            o = sorted_orders[oi]
            lo = bisect_left(times, o.window_start)
            hi = bisect_right(times, o.window_end)
            if hi <= lo:
                return 0
            window = ((1 << (hi - lo)) - 1) << lo
            extra = allowed(oi, eis)
            return window if extra is None else window & extra

        got = _match_layer(ois, (1 << len(eis)) - 1, edges)
        for oi, v in got.items():
            assigned[oi] = (eis[v], category)
            consumed.add(eis[v])

    for key, ois in order_groups.items():
        eis = event_groups[key]

        # 1. Exact amount, and the expected payer where one is given.
        by_amount: dict[Decimal, list[int]] = {}
        for ei in eis:
            by_amount.setdefault(ordered_events[ei].amount, []).append(ei)
        wanted: dict[Decimal, list[int]] = {}
        for oi in ois:
            if sorted_orders[oi].amount in by_amount:
                wanted.setdefault(sorted_orders[oi].amount, []).append(oi)
        for amount, group in wanted.items():
            run_layer("matched", group, by_amount[amount],
                      _payer_filter(sorted_orders, ordered_events))

        # 2. Expected payer, different amount.
        by_payer: dict[str, list[int]] = {}
        for ei in eis:
            by_payer.setdefault(_norm(ordered_events[ei].from_addr), []).append(ei)
        wanted_payer: dict[str, list[int]] = {}
        for oi in ois:
            if sorted_orders[oi].from_addr:
                payer = _norm(sorted_orders[oi].from_addr)
                if payer in by_payer:
                    wanted_payer.setdefault(payer, []).append(oi)
        for payer, group in wanted_payer.items():
            run_layer("amount_mismatch", group, by_payer[payer],
                      _other_amount_filter(sorted_orders, ordered_events))

        # 3. Anything else that arrived in the window.
        run_layer("amount_mismatch", ois, eis, lambda oi, local: None)

    for oi, order in enumerate(sorted_orders):
        if oi in assigned:
            ei, category = assigned[oi]
            ev = ordered_events[ei]
            if category == "matched":
                trace = (f"order {order.order_id}: matched tx {ev.tx_hash} amount "
                         f"{format(ev.amount, 'f')} {ev.token} on {ev.chain}")
            else:
                trace = (f"order {order.order_id}: expected {format(order.amount, 'f')} "
                         f"{order.token}, found tx {ev.tx_hash} amount "
                         f"{format(ev.amount, 'f')} (diff "
                         f"{format(ev.amount - order.amount, 'f')})")
            report.items.append(ReconItem(category, order, ev, trace))
            continue
        report.items.append(ReconItem(
            "missing", order, None,
            f"order {order.order_id}: no {order.token} event to "
            f"{order.to_addr} on {order.chain} in window "
            f"[{order.window_start}, {order.window_end}]"))

    for ei, ev in enumerate(ordered_events):
        if ei not in consumed:
            report.items.append(ReconItem(
                "extra", None, ev,
                f"event {ev.chain}:{ev.tx_hash} amount "
                f"{format(ev.amount, 'f')} {ev.token} to {ev.to_addr} "
                f"not consumed by any order"))
    return report
