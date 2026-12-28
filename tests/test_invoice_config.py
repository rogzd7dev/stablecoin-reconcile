import json
import os
import unittest
from decimal import Decimal

from stablecoin_reconcile.invoice import render_invoice

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def make_invoice(**over):
    kw = dict(invoice_no="INV-ORD-1", chain="ethereum", token="USDC",
              amount=Decimal("100"), tx_hash="0xdeadbeef", from_addr="0xfrom",
              to_addr="0xto", timestamp=1700000000, status="matched",
              order_id="ORD-1")
    kw.update(over)
    return render_invoice(**kw)


class TestInvoice(unittest.TestCase):
    def test_contains_all_fields(self):
        html_text = make_invoice()
        for needle in ["INV-ORD-1", "ethereum", "USDC", "100 USDC",
                       "0xdeadbeef", "0xfrom", "0xto", "matched",
                       "2023-11-14 22:13:20 UTC"]:
            self.assertIn(needle, html_text)

    def test_self_contained_no_external_refs(self):
        html_text = make_invoice()
        self.assertNotIn("http://", html_text)
        self.assertNotIn("https://", html_text)
        self.assertNotIn("<link", html_text)
        self.assertNotIn("<script", html_text)

    def test_html_escaping(self):
        html_text = make_invoice(memo="<script>alert(1)</script>",
                                 seller='A & "B" <Co>')
        self.assertNotIn("<script>alert(1)</script>", html_text)
        self.assertIn("&lt;script&gt;", html_text)
        self.assertIn("A &amp; &quot;B&quot; &lt;Co&gt;", html_text)

    def test_amount_precision_in_invoice(self):
        html_text = make_invoice(amount=Decimal("0.000001000000000001"))
        self.assertIn("0.000001000000000001 USDC", html_text)


class TestConfig(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "config", "chains.json"),
                  encoding="utf-8") as f:
            self.cfg = json.load(f)["chains"]

    def test_all_chains_present(self):
        for name in ["ethereum", "arbitrum", "base", "tron", "solana", "arc"]:
            self.assertIn(name, self.cfg)

    def test_arc_dual_precision_config(self):
        arc = self.cfg["arc"]
        self.assertEqual(arc["chain_id"], 5042)
        self.assertEqual(arc["tokens"]["USDC"]["decimals"], 6)
        self.assertEqual(arc["tokens"]["USDC_NATIVE"]["decimals"], 18)
        self.assertEqual(arc["tokens"]["EURC"]["address"],
                         "0xbEf5f6d51CB62b58e6A8f77868681825C6fe21c1")

    def test_five_chain_usdc_usdt_decimals(self):
        for name in ["ethereum", "arbitrum", "base", "tron", "solana"]:
            for sym in ["USDC", "USDT"]:
                self.assertEqual(self.cfg[name]["tokens"][sym]["decimals"], 6,
                                 f"{name} {sym}")


if __name__ == "__main__":
    unittest.main()
