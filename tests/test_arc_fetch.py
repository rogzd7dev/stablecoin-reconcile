"""Arc fetch must query only real mainnet token contracts (offline)."""
import json
import os
import unittest

from stablecoin_reconcile.evm import EvmClient

CONFIG = os.path.join(os.path.dirname(__file__), "..", "config", "chains.json")


class RecordingTransport:
    def __init__(self):
        self.addresses = []

    def request_json(self, method, url, body=None):
        if body["method"] == "eth_blockNumber":
            return {"result": "0x10"}
        if body["method"] == "eth_getLogs":
            self.addresses.append(body["params"][0]["address"])
            return {"result": []}
        raise AssertionError(body["method"])


class ArcFetchTests(unittest.TestCase):
    def setUp(self):
        with open(CONFIG, encoding="utf-8") as f:
            self.cfg = json.load(f)["chains"]["arc"]
        self.transport = RecordingTransport()
        self.client = EvmClient("arc", self.cfg, self.transport)

    def test_default_fetch_queries_only_mainnet_contracts(self):
        self.assertEqual(self.client.fetch_transfers("0x" + "1" * 40, 1, 2), [])
        self.assertEqual(sorted(self.transport.addresses), sorted([
            self.cfg["tokens"]["USDC"]["address"],
            self.cfg["tokens"]["EURC"]["address"]]))

    def test_explicit_native_request_is_an_error(self):
        with self.assertRaises(ValueError):
            self.client.fetch_transfers("0x" + "1" * 40, 1, 2, ["USDC_NATIVE"])
        self.assertEqual(self.transport.addresses, [])


if __name__ == "__main__":
    unittest.main()
