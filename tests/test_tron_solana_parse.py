import unittest
from decimal import Decimal

from stablecoin_reconcile.tron import parse_trc20_tx
from stablecoin_reconcile.solana import parse_solana_tx

USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
OWNER = "OwnerWallet1111111111111111111111111111111"


class TestTronParse(unittest.TestCase):
    def test_parse_usdt_tron(self):
        tx = {"type": "Transfer", "transaction_id": "abc123",
              "token_info": {"symbol": "USDT", "address": "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t",
                             "decimals": 6},
              "from": "TSender", "to": "TReceiver", "value": "42000000",
              "block_timestamp": 1700000000000}
        ev = parse_trc20_tx(tx)
        self.assertEqual(ev.amount, Decimal("42"))
        self.assertEqual(ev.token, "USDT")
        self.assertEqual(ev.timestamp, 1700000000)
        self.assertEqual(ev.chain, "tron")

    def test_parse_usdc_tron(self):
        tx = {"type": "Transfer", "transaction_id": "def456",
              "token_info": {"symbol": "USDC", "address": "TEkxiTehnzSmSe2XqrBj4w32RUN966rdz8",
                             "decimals": 6},
              "from": "TA", "to": "TB", "value": "1", "block_timestamp": 1000}
        ev = parse_trc20_tx(tx)
        self.assertEqual(ev.amount, Decimal("0.000001"))

    def test_non_transfer_returns_none(self):
        tx = {"type": "Approval", "token_info": {"symbol": "USDT", "decimals": 6},
              "from": "TA", "to": "TB", "value": "5", "block_timestamp": 0}
        self.assertIsNone(parse_trc20_tx(tx))

    def test_bad_value_returns_none(self):
        tx = {"type": "Transfer", "token_info": {"symbol": "USDT", "decimals": 6},
              "from": "TA", "to": "TB", "value": "not-a-number", "block_timestamp": 0}
        self.assertIsNone(parse_trc20_tx(tx))


def _bal(idx, amount, mint=USDC_MINT, owner=OWNER):
    return {"accountIndex": idx, "mint": mint, "owner": owner,
            "uiTokenAmount": {"amount": str(amount), "decimals": 6}}


class TestSolanaParse(unittest.TestCase):
    def test_incoming_transfer(self):
        tx = {"blockTime": 1700000000, "slot": 250,
              "meta": {"err": None, "preTokenBalances": [_bal(1, 1000000)],
                       "postTokenBalances": [_bal(1, 3500000)]}}
        events = parse_solana_tx(tx, "sig1", OWNER, {USDC_MINT: "USDC"}, head_slot=260)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].amount, Decimal("2.5"))
        self.assertEqual(events[0].to_addr, OWNER)
        self.assertEqual(events[0].confirmations, 10)

    def test_outgoing_transfer(self):
        tx = {"blockTime": 1700000000, "slot": 250,
              "meta": {"err": None, "preTokenBalances": [_bal(1, 5000000)],
                       "postTokenBalances": [_bal(1, 1000000)]}}
        events = parse_solana_tx(tx, "sig2", OWNER, {USDC_MINT: "USDC"})
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].amount, Decimal("4"))
        self.assertEqual(events[0].from_addr, OWNER)

    def test_unrelated_mint_ignored(self):
        tx = {"blockTime": 1, "slot": 1,
              "meta": {"err": None,
                       "preTokenBalances": [_bal(1, 0, mint="OtherMint")],
                       "postTokenBalances": [_bal(1, 999, mint="OtherMint")]}}
        self.assertEqual(parse_solana_tx(tx, "sig3", OWNER, {USDC_MINT: "USDC"}), [])

    def test_failed_tx_ignored(self):
        tx = {"blockTime": 1, "slot": 1,
              "meta": {"err": {"InstructionError": [0, "x"]},
                       "preTokenBalances": [_bal(1, 0)],
                       "postTokenBalances": [_bal(1, 999)]}}
        self.assertEqual(parse_solana_tx(tx, "sig4", OWNER, {USDC_MINT: "USDC"}), [])

    def test_no_change_no_event(self):
        tx = {"blockTime": 1, "slot": 1,
              "meta": {"err": None, "preTokenBalances": [_bal(1, 500)],
                       "postTokenBalances": [_bal(1, 500)]}}
        self.assertEqual(parse_solana_tx(tx, "sig5", OWNER, {USDC_MINT: "USDC"}), [])


if __name__ == "__main__":
    unittest.main()
