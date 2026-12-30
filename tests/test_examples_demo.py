"""End-to-end tests for the offline demo dataset in examples/.

Runs the full reconciliation flow (orders CSV -> events JSON -> report)
against the shipped demo files and asserts that every one of the four
buckets (matched / amount_mismatch / missing / extra) is populated
exactly as documented in examples/expected_report.json.

All addresses and transaction hashes in the demo files are fictional
repeated-character placeholders; no real wallet is involved.
"""
from __future__ import annotations

import json
import os
import unittest

from stablecoin_reconcile.models import TransferEvent
from stablecoin_reconcile.reconcile import load_orders_csv, reconcile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLES = os.path.join(ROOT, "examples")


def _run_demo():
    with open(os.path.join(EXAMPLES, "demo_orders.csv"), encoding="utf-8") as f:
        orders = load_orders_csv(f.read())
    with open(os.path.join(EXAMPLES, "demo_events.json"), encoding="utf-8") as f:
        events = [TransferEvent.from_dict(d) for d in json.load(f)]
    return reconcile(orders, events)


class TestExamplesDemo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = _run_demo()
        cls.by_order = {
            i.order.order_id: i for i in cls.report.items if i.order is not None
        }

    def test_bucket_counts(self):
        self.assertEqual(
            self.report.counts(),
            {"matched": 2, "amount_mismatch": 1, "missing": 1, "extra": 1},
        )

    def test_each_order_lands_in_expected_bucket(self):
        self.assertEqual(self.by_order["DEMO-001"].category, "matched")
        self.assertEqual(self.by_order["DEMO-002"].category, "amount_mismatch")
        self.assertEqual(self.by_order["DEMO-003"].category, "missing")
        self.assertEqual(self.by_order["DEMO-004"].category, "matched")

    def test_mismatch_trace_reports_exact_diff(self):
        item = self.by_order["DEMO-002"]
        self.assertEqual(format(item.event.amount, "f"), "55.5")
        self.assertIn("(diff -4.50)", item.trace)

    def test_extra_item_is_the_unmatched_event(self):
        extras = self.report.by_category("extra")
        self.assertEqual(len(extras), 1)
        self.assertIsNone(extras[0].order)
        self.assertEqual(
            extras[0].event.tx_hash,
            "0xdddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
        )
        self.assertEqual(format(extras[0].event.amount, "f"), "7.75")

    def test_report_matches_shipped_expected_file(self):
        with open(
            os.path.join(EXAMPLES, "expected_report.json"), encoding="utf-8"
        ) as f:
            expected = json.load(f)
        self.assertEqual(self.report.to_dict(), expected)


if __name__ == "__main__":
    unittest.main()
