"""Regression tests for order/event matching priority.

Run from the repository root:
    PYTHONPATH=src python -m unittest tests.test_reconcile_matching -v
"""
import itertools
import random
import time
import unittest
from decimal import Decimal

from stablecoin_reconcile.models import TransferEvent
from stablecoin_reconcile.reconcile import Order, reconcile

SHOP = "0x9999999999999999999999999999999999999999"
PAYER_X = "0x1111111111111111111111111111111111111111"
PAYER_Y = "0x2222222222222222222222222222222222222222"


def ev(tx, amount, ts=1500, frm=PAYER_X, idx=0):
    return TransferEvent(chain="ethereum", tx_hash=tx, from_addr=frm, to_addr=SHOP,
                         token="USDC", amount=Decimal(amount),
                         raw_amount=str(int(Decimal(amount) * 10 ** 6)),
                         decimals=6, timestamp=ts, confirmations=5, log_index=idx)


def order(oid, amount, frm="", start=1000, end=2000):
    return Order(order_id=oid, chain="ethereum", token="USDC",
                 amount=Decimal(amount), to_addr=SHOP, from_addr=frm,
                 window_start=start, window_end=end)


def pairs(report):
    return {i.order.order_id: (i.category, i.event.tx_hash if i.event else None)
            for i in report.items if i.order}


def extras(report):
    return sorted(i.event.tx_hash for i in report.by_category("extra"))


def eligible(o, e):
    return (o.amount == e.amount and o.window_start <= e.timestamp <= o.window_end
            and (not o.from_addr or o.from_addr == e.from_addr))


def best_exact(orders, events):
    """Largest possible number of exact matches, by exhaustive search."""
    def go(i, free):
        if i == len(orders):
            return 0
        best = go(i + 1, free)
        for j in free:
            if eligible(orders[i], events[j]):
                best = max(best, 1 + go(i + 1, free - {j}))
        return best
    return go(0, frozenset(range(len(events))))


class TestMatchingPriority(unittest.TestCase):
    def test_01_mismatch_must_not_steal_exact_event(self):
        rep = reconcile([order("A", "7"), order("B", "10")], [ev("0xa", "10")])
        self.assertEqual(pairs(rep), {"A": ("missing", None), "B": ("matched", "0xa")})
        self.assertEqual(extras(rep), [])

    def test_02_no_chain_reaction(self):
        rep = reconcile([order("A", "7"), order("B", "10"), order("C", "20")],
                        [ev("0xa", "10", ts=1100), ev("0xb", "20", ts=1200)])
        self.assertEqual(pairs(rep), {"A": ("missing", None), "B": ("matched", "0xa"),
                                      "C": ("matched", "0xb")})

    def test_03_open_payer_order_leaves_payer_specific_event(self):
        rep = reconcile([order("A", "10"), order("B", "10", frm=PAYER_X)],
                        [ev("0xa", "10", ts=1100, frm=PAYER_X),
                         ev("0xb", "10", ts=1200, frm=PAYER_Y)])
        self.assertEqual(pairs(rep), {"A": ("matched", "0xb"), "B": ("matched", "0xa")})

    def test_04_wide_window_order_leaves_narrow_window_event(self):
        rep = reconcile([order("A", "10", end=2000), order("B", "10", end=1500)],
                        [ev("0xa", "10", ts=1400), ev("0xb", "10", ts=1800)])
        self.assertEqual(pairs(rep), {"A": ("matched", "0xb"), "B": ("matched", "0xa")})

    def test_05_wrong_amount_goes_to_expected_payer_first(self):
        rep = reconcile([order("A", "7"), order("B", "10", frm=PAYER_X)],
                        [ev("0xa", "9", frm=PAYER_X)])
        self.assertEqual(pairs(rep), {"A": ("missing", None),
                                      "B": ("amount_mismatch", "0xa")})

    def test_06_reassignment_chain_of_three(self):
        rep = reconcile([order("A", "10", end=2000), order("B", "10", end=1700),
                         order("C", "10", end=1400)],
                        [ev("0xa", "10", ts=1300), ev("0xb", "10", ts=1600),
                         ev("0xc", "10", ts=1900)])
        self.assertEqual(pairs(rep), {"A": ("matched", "0xc"), "B": ("matched", "0xb"),
                                      "C": ("matched", "0xa")})


class TestUnchangedBehaviour(unittest.TestCase):
    def test_07_equal_orders_keep_earliest_first_pairing(self):
        rep = reconcile([order("A", "10"), order("B", "10")],
                        [ev("0xa", "10", ts=1100), ev("0xb", "10", ts=1200)])
        self.assertEqual(pairs(rep), {"A": ("matched", "0xa"), "B": ("matched", "0xb")})

    def test_08_lone_wrong_amount_is_still_mismatch(self):
        rep = reconcile([order("A", "7")], [ev("0xa", "10")])
        self.assertEqual(pairs(rep), {"A": ("amount_mismatch", "0xa")})
        self.assertIn("diff 3", rep.items[0].trace)

    def test_09_wrong_amount_from_other_payer_is_still_mismatch(self):
        rep = reconcile([order("A", "10", frm=PAYER_X)], [ev("0xa", "9", frm=PAYER_Y)])
        self.assertEqual(pairs(rep), {"A": ("amount_mismatch", "0xa")})

    def test_10_report_keeps_order_sequence_then_extras(self):
        rep = reconcile([order("C", "7"), order("B", "10"), order("A", "5")],
                        [ev("0xa", "10", ts=1100), ev("0xb", "5", ts=1200),
                         ev("0xc", "7", ts=1300), ev("0xd", "99", ts=1400)])
        self.assertEqual([i.order.order_id if i.order else None for i in rep.items],
                         ["A", "B", "C", None])
        self.assertEqual(extras(rep), ["0xd"])


class TestInvariants(unittest.TestCase):
    def test_11_random_cases_reach_best_possible_match_count(self):
        rng = random.Random(20270101)
        for n in range(400):
            orders = []
            for i in range(rng.randint(1, 5)):
                start = rng.choice([1000, 1200, 1400])
                orders.append(order("O%d" % i, rng.choice(["7", "10"]),
                                    frm=rng.choice(["", PAYER_X, PAYER_Y]),
                                    start=start, end=start + rng.choice([200, 500])))
            events = [ev("0x%d" % i, rng.choice(["7", "10"]),
                         ts=rng.choice([1100, 1250, 1450, 1700]),
                         frm=rng.choice([PAYER_X, PAYER_Y]))
                      for i in range(rng.randint(0, 5))]
            rep = reconcile(orders, events)
            with self.subTest(case=n):
                self.assertEqual(rep.counts()["matched"], best_exact(orders, events))
                by_id = {o.order_id: o for o in orders}
                self.assertEqual(sorted(pairs(rep)), sorted(by_id))
                used = [i.event.key for i in rep.items if i.event]
                self.assertEqual(sorted(used), sorted(e.key for e in events))
                for i in rep.by_category("matched"):
                    self.assertTrue(eligible(i.order, i.event))

    def test_12_input_order_does_not_change_report(self):
        orders = [order("A", "10"), order("B", "10", frm=PAYER_X), order("C", "7")]
        events = [ev("0xa", "10", frm=PAYER_X), ev("0xb", "10", frm=PAYER_Y),
                  ev("0xc", "8", frm=PAYER_Y)]
        expected = reconcile(orders, events).to_dict()
        for os_ in itertools.permutations(orders):
            for es in itertools.permutations(events):
                self.assertEqual(reconcile(list(os_), list(es)).to_dict(), expected)

    def test_13_long_reassignment_chain_does_not_crash(self):
        n = 1500
        orders = [order("O%05d" % i, "10", start=1000, end=1000 + n - i)
                  for i in range(n)]
        events = [ev("0x%05d" % i, "10", ts=1001 + i) for i in range(n)]
        began = time.perf_counter()
        rep = reconcile(orders, events)
        self.assertEqual(rep.counts()["matched"], n)
        self.assertLess(time.perf_counter() - began, 30)


if __name__ == "__main__":
    unittest.main()
