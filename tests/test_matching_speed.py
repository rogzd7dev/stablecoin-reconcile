"""The bit-set matcher must be fast and give the exact result of the plain one."""
import random
import time
import unittest
from collections import deque
from decimal import Decimal

from stablecoin_reconcile.models import TransferEvent
from stablecoin_reconcile.reconcile import Order, reconcile


def _try_match(u0, adj, blocked, match_e, match_o):
    """Plain version, kept as the reference. Breadth-first augmenting-path search (no recursion).

    Candidates are explored level by level: first the starting order's
    own candidates in adjacency order (a free candidate is taken at
    once, so existing pairings are never shuffled needlessly), then
    orders reachable through one taken event, and so on. Only when a
    free event is found does the search reassign, along the shortest
    alternating path. ``blocked`` holds event indices consumed by
    earlier layers; ``match_e``/``match_o`` are this layer's
    event->order and order->event maps.
    """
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


def plain_pairs(orders, events):
    """{order_id: (category, log_index)} from the plain three-layer matcher."""
    evs = sorted(events, key=lambda e: (e.timestamp, e.log_index, e.key))
    ords = sorted(orders, key=lambda o: (o.window_start, o.order_id))

    def same(a, b):
        return a.strip().lower() == b.strip().lower()
    base = [[i for i, e in enumerate(evs) if (e.chain, e.token) == (o.chain, o.token)
             and same(e.to_addr, o.to_addr) and o.window_start <= e.timestamp <= o.window_end]
            for o in ords]
    layers = [
        ("matched", lambda o, e: e.amount == o.amount
         and (not o.from_addr or same(e.from_addr, o.from_addr))),
        ("amount_mismatch", lambda o, e: bool(o.from_addr)
         and same(e.from_addr, o.from_addr) and e.amount != o.amount),
        ("amount_mismatch", lambda o, e: True)]
    out, consumed = {}, set()
    for category, ok in layers:
        adj = [[i for i in base[n] if ok(o, evs[i])] for n, o in enumerate(ords)]
        match_o, match_e = {}, {}
        for n, o in enumerate(ords):
            if o.order_id not in out:
                _try_match(n, adj, consumed, match_e, match_o)
        for n, i in match_o.items():
            out[ords[n].order_id] = (category, evs[i].log_index)
            consumed.add(i)
    return out


def event(i, amount, ts, payer="0xp", to="0xT", chain="base"):
    return TransferEvent(chain, "0x%d" % i, payer, to, "USDC", Decimal(amount), "", 6, ts, 1, i)


def order(i, amount, start, end, payer="", to="0xt", chain="base"):
    return Order("O%06d" % i, chain, "USDC", Decimal(amount), to, payer, start, end)


class TestSameResult(unittest.TestCase):
    def test_random_cases_equal_the_plain_matcher(self):
        r = random.Random(20270101)
        for case in range(3000):
            size = 30 if case % 50 == 0 else 8
            amounts, span = r.choice([1, 2, 4]), r.choice([3, 10, 30])

            def payer():
                return r.choice(["0xAa", "0xaa", "0xbb", " 0xcc"])
            orders = [order(i, r.randint(1, amounts), *sorted((r.randint(0, span),
                      r.randint(0, span))), payer=payer() if r.random() < .5 else "",
                      chain=r.choice(["base", "base", "arc"])) for i in range(r.randint(0, size))]
            events = [event(i, r.randint(1, amounts), r.randint(0, span), payer(),
                            chain=r.choice(["base", "base", "arc"]))
                      for i in range(r.randint(0, size))]
            got = {i.order.order_id: (i.category, i.event.log_index)
                   for i in reconcile(orders, events).items if i.order and i.event}
            self.assertEqual(got, plain_pairs(orders, events), f"case {case}")


    def test_candidates_are_explored_level_by_level(self):
        orders = [order(i, 10, a, b) for i, (a, b) in
                  enumerate([(0, 7), (0, 5), (5, 7), (3, 5), (5, 6)])]
        events = [event(i, 10, ts) for i, ts in enumerate([6, 5, 5, 7, 2])]
        got = {i.order.order_id: (i.category, i.event.log_index)
               for i in reconcile(orders, events).items if i.order and i.event}
        self.assertEqual(got, plain_pairs(orders, events))


class TestSpeed(unittest.TestCase):
    """Each took 1 to 8 seconds or far more before; the limit leaves room
    for a slow single-core server."""
    LIMIT = 5

    def timed(self, orders, events):
        began = time.perf_counter()
        counts = reconcile(orders, events).counts()
        self.assertLess(time.perf_counter() - began, self.LIMIT)
        return counts

    def test_long_reassignment_chain(self):
        n = 1500
        c = self.timed([order(i, 10, 1000, 1000 + n - i) for i in range(n)],
                       [event(i, 10, 1001 + i) for i in range(n)])
        self.assertEqual(c["matched"], n)

    def test_more_equal_orders_than_payments(self):
        c = self.timed([order(i, 10, 0, 9999) for i in range(3000)],
                       [event(i, 10, i) for i in range(1500)])
        self.assertEqual((c["matched"], c["missing"]), (1500, 1500))

    def test_every_amount_wrong(self):
        c = self.timed([order(i, i + 1, 0, 9999, "0xp") for i in range(3000)],
                       [event(i, i + 5000, i) for i in range(3000)])
        self.assertEqual(c["amount_mismatch"], 3000)


if __name__ == "__main__":
    unittest.main()
