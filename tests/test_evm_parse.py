import unittest
from decimal import Decimal

from stablecoin_reconcile.evm import EvmClient, parse_transfer_log, TRANSFER_TOPIC
from stablecoin_reconcile.transport import MockTransport

ALICE = "0x1111111111111111111111111111111111111111"
BOB = "0x2222222222222222222222222222222222222222"
USDC_ETH = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"


def make_log(frm=ALICE, to=BOB, raw=1500000, block=100, idx=3, contract=USDC_ETH):
    return {
        "address": contract,
        "topics": [TRANSFER_TOPIC,
                   "0x" + "0" * 24 + frm[2:],
                   "0x" + "0" * 24 + to[2:]],
        "data": hex(raw),
        "blockNumber": hex(block),
        "logIndex": hex(idx),
        "transactionHash": "0xdeadbeef",
    }


class TestEvmParse(unittest.TestCase):
    def test_parse_usdc_ethereum(self):
        ev = parse_transfer_log(make_log(), "ethereum", "USDC", 6, 1700000000, 110)
        self.assertIsNotNone(ev)
        self.assertEqual(ev.amount, Decimal("1.5"))
        self.assertEqual(ev.from_addr, ALICE)
        self.assertEqual(ev.to_addr, BOB)
        self.assertEqual(ev.confirmations, 10)
        self.assertEqual(ev.log_index, 3)

    def test_parse_usdt_arbitrum_raw_units(self):
        ev = parse_transfer_log(make_log(raw=250000000), "arbitrum", "USDT", 6, 1, 100)
        self.assertEqual(ev.amount, Decimal("250"))

    def test_parse_base_zero_amount(self):
        ev = parse_transfer_log(make_log(raw=0), "base", "USDC", 6, 1, 100)
        self.assertEqual(ev.amount, Decimal("0"))

    def test_non_transfer_topic_returns_none(self):
        log = make_log()
        log["topics"][0] = "0x" + "00" * 32
        self.assertIsNone(parse_transfer_log(log, "ethereum", "USDC", 6, 1, 2))

    def test_malformed_log_returns_none(self):
        log = make_log()
        log["data"] = "0xzz"
        self.assertIsNone(parse_transfer_log(log, "ethereum", "USDC", 6, 1, 2))

    def test_short_topics_returns_none(self):
        log = make_log()
        log["topics"] = [TRANSFER_TOPIC]
        self.assertIsNone(parse_transfer_log(log, "ethereum", "USDC", 6, 1, 2))

    def test_client_fetch_filters_by_address(self):
        cfg = {"rpc": "https://example.invalid/rpc",
               "tokens": {"USDC": {"address": USDC_ETH, "decimals": 6}}}

        def rpc(method, url, payload):
            m = payload["method"]
            if m == "eth_blockNumber":
                return {"result": hex(200)}
            if m == "eth_getBlockByNumber":
                return {"result": {"timestamp": hex(1700000000)}}
            if m == "eth_getLogs":
                return {"result": [make_log(), make_log(frm=BOB, to=BOB)]}
            raise AssertionError(m)

        transport = MockTransport({("POST", "example.invalid"): rpc})
        client = EvmClient("ethereum", cfg, transport)
        events = client.fetch_transfers(ALICE, 90, 100, tokens=["USDC"])
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].from_addr, ALICE)
        self.assertEqual(events[0].confirmations, 100)


if __name__ == "__main__":
    unittest.main()
