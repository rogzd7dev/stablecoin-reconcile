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


def _addr_eq(a: str, b: str) -> bool:
    return a.strip().lower() == b.strip().lower()


def _try_match(u0, adj, blocked, match_e, match_o):
    """Breadth-first augmenting-path search (no recursion).

    Candidates are explored level by level: first the starting order's
    own candidates in adjacency order (a free candidate is taken at
    once, so existing pairings are never shuffled needlessly), then
    orders reachable through one taken event, and so on. Only when a
    free event is found does the search reassign, along the shortest
    alternating path. ``blocked`` holds event indices consumed by
    earlier layers; ``match_e``/``match_o`` are this layer's
    event->order and order->event maps.
    """
    from collections import deque

    parent_e: dict[int, int] = {}
    parent_o: dict[int, int] = {}
    visited_e: set[int] = set()
    visited_o: set[int] = {u0}
    queue: deque[int] = deque([u0])
    found = None
    while queue and found is None:
        u = queue.popleft()
        for v in adj[u]:
            if v in blocked or v in visited_e:
                continue
            visited_e.add(v)
            parent_e[v] = u
            if v not in match_e:
                found = v
                break
            w = match_e[v]
            if w not in visited_o:
                visited_o.add(w)
                parent_o[w] = v
                queue.append(w)
    if found is None:
        return False
    v = found
    while True:
        u = parent_e[v]
        match_e[v] = u
        match_o[u] = v
        if u == u0:
            return True
        v = parent_o[u]


def reconcile(orders: list[Order], events: list[TransferEvent]) -> ReconReport:
    report = ReconReport()
    ordered_events = sorted(events, key=lambda e: (e.timestamp, e.log_index, e.key))
    sorted_orders = sorted(orders, key=lambda o: (o.window_start, o.order_id))
    # Orders are processed in report order (window_start, order_id);
    # reassigning an already-correct pairing is left to the
    # breadth-first augmenting search, never to processing order.

    base_adj: list[list[int]] = []
    for order in sorted_orders:
        base_adj.append([
            ei for ei, e in enumerate(ordered_events)
            if e.chain == order.chain
            and e.token == order.token
            and _addr_eq(e.to_addr, order.to_addr)
            and order.window_start <= e.timestamp <= order.window_end
        ])

    def payer_ok(order: Order, e: TransferEvent) -> bool:
        return not order.from_addr or _addr_eq(e.from_addr, order.from_addr)

    layer_defs = [
        ("matched", lambda o, e: e.amount == o.amount and payer_ok(o, e)),
        ("amount_mismatch", lambda o, e: bool(o.from_addr)
         and _addr_eq(e.from_addr, o.from_addr) and e.amount != o.amount),
        ("amount_mismatch", lambda o, e: True),
    ]

    assigned: dict[int, tuple[int, str]] = {}
    consumed: set[int] = set()
    for category, edge_ok in layer_defs:
        adj = [[ei for ei in base_adj[oi] if edge_ok(sorted_orders[oi], ordered_events[ei])]
               for oi in range(len(sorted_orders))]
        match_o: dict[int, int] = {}
        match_e: dict[int, int] = {}
        for oi in range(len(sorted_orders)):
            if oi in assigned:
                continue
            _try_match(oi, adj, consumed, match_e, match_o)
        for oi, ei in match_o.items():
            assigned[oi] = (ei, category)
            consumed.add(ei)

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
