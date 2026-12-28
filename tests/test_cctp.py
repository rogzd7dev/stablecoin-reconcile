import unittest
from decimal import Decimal

from stablecoin_reconcile.cctp import CctpBurn, CctpMint, pair_cctp

HASH = "0x" + "ab" * 32


def burn(**kw):
    base = dict(chain="ethereum", tx_hash="0xburn1", nonce=42,
                amount=Decimal("100"), sender="0xsender",
                recipient="0xrecipient", source_domain=0, dest_domain=26,
                message_hash=HASH, timestamp=1000)
    base.update(kw)
    return CctpBurn(**base)


def mint(**kw):
    base = dict(chain="arc", tx_hash="0xmint1", nonce=42,
                amount=Decimal("100"), recipient="0xrecipient",
                source_domain=0, dest_domain=26,
                message_hash=HASH, timestamp=2000)
    base.update(kw)
    return CctpMint(**base)


class TestCctp(unittest.TestCase):
    def test_pair_by_message_hash(self):
        recs = pair_cctp([burn()], [mint()])
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0].status, "paired")
        self.assertIn("hash", recs[0].trace)

    def test_pair_by_fallback_key(self):
        recs = pair_cctp([burn(message_hash="")], [mint(message_hash="")])
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0].status, "paired")
        self.assertTrue(recs[0].pair_key.startswith("fb:"))

    def test_unpaired_burn_traced(self):
        recs = pair_cctp([burn()], [])
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0].status, "unpaired_burn")
        self.assertIn("no matching mint", recs[0].trace)

    def test_unpaired_mint_traced(self):
        recs = pair_cctp([], [mint()])
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0].status, "unpaired_mint")
        self.assertIn("no matching burn", recs[0].trace)

    def test_amount_mismatch_not_paired_by_fallback(self):
        recs = pair_cctp([burn(message_hash="")],
                         [mint(message_hash="", amount=Decimal("99"))])
        statuses = sorted(r.status for r in recs)
        self.assertEqual(statuses, ["unpaired_burn", "unpaired_mint"])

    def test_mint_consumed_once(self):
        recs = pair_cctp([burn(), burn(tx_hash="0xburn2")], [mint()])
        statuses = sorted(r.status for r in recs)
        self.assertEqual(statuses, ["paired", "unpaired_burn"])


if __name__ == "__main__":
    unittest.main()
