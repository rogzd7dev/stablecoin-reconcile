"""A pairing that was already fully correct must not be reshuffled."""
import unittest

from tests.test_reconcile_matching import ev, order, pairs
from stablecoin_reconcile.reconcile import reconcile


class TestPairingStability(unittest.TestCase):
    def test_narrower_window_does_not_jump_the_queue(self):
        rep = reconcile([order("A", "10", end=2000), order("B", "10", end=1500)],
                        [ev("0xa", "10", ts=1100), ev("0xb", "10", ts=1200)])
        self.assertEqual(pairs(rep), {"A": ("matched", "0xa"), "B": ("matched", "0xb")})


if __name__ == "__main__":
    unittest.main()
