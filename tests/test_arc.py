import unittest
from decimal import Decimal

from stablecoin_reconcile.arc import (
    ArcLedger, EURC_ADDRESS, NATIVE_PER_ERC20_UNIT, USDC_ERC20_ADDRESS)
from stablecoin_reconcile.models import amount_from_raw

ACCT = "0xAbC0000000000000000000000000000000000001"


class TestArcLedger(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(USDC_ERC20_ADDRESS,
                         "0x3600000000000000000000000000000000000000")
        self.assertEqual(EURC_ADDRESS,
                         "0xbEf5f6d51CB62b58e6A8f77868681825C6fe21c1")
        self.assertEqual(NATIVE_PER_ERC20_UNIT, 10 ** 12)

    def test_native_balance_18_decimals(self):
        led = ArcLedger()
        led.add_native(ACCT, 1500000000000000000)  # 1.5 USDC in native units
        self.assertEqual(led.native_balance(ACCT), Decimal("1.5"))

    def test_erc20_balance_6_decimals(self):
        led = ArcLedger()
        led.add_erc20(ACCT, 1500000)
        self.assertEqual(led.erc20_balance(ACCT), Decimal("1.5"))

    def test_ledgers_kept_separate(self):
        led = ArcLedger()
        led.add_native(ACCT, 10 ** 18)
        led.add_erc20(ACCT, 2 * 10 ** 6)
        self.assertEqual(led.native_balance(ACCT), Decimal("1"))
        self.assertEqual(led.erc20_balance(ACCT), Decimal("2"))
        self.assertEqual(led.combined_usdc(ACCT), Decimal("3"))

    def test_mixed_precision_no_loss(self):
        # 1 native unit (1e-18) + 1 erc20 unit (1e-6) must sum exactly.
        led = ArcLedger()
        led.add_native(ACCT, 1)
        led.add_erc20(ACCT, 1)
        self.assertEqual(led.combined_usdc(ACCT),
                         Decimal("0.000001000000000001"))

    def test_sub_micro_native_amount_preserved(self):
        led = ArcLedger()
        led.add_native(ACCT, 999999999999)  # 0.000000999999999999 USDC
        self.assertEqual(led.native_balance(ACCT), Decimal("0.000000999999999999"))
        erc, rem = ArcLedger.native_raw_to_erc20_raw(999999999999)
        self.assertEqual(erc, 0)
        self.assertEqual(rem, 999999999999)  # remainder returned, not dropped

    def test_native_to_erc20_split(self):
        erc, rem = ArcLedger.native_raw_to_erc20_raw(1500000000000000001)
        self.assertEqual(erc, 1500000)
        self.assertEqual(rem, 1)

    def test_erc20_to_native_exact(self):
        self.assertEqual(ArcLedger.erc20_raw_to_native_raw(1500000),
                         1500000000000000000)

    def test_float_rejected(self):
        led = ArcLedger()
        with self.assertRaises(TypeError):
            led.add_native(ACCT, 1.5)
        with self.assertRaises(TypeError):
            amount_from_raw(1.5, 6)

    def test_eurc_ledger_separate_from_usdc(self):
        led = ArcLedger()
        led.add_eurc(ACCT, 2500000)
        led.add_erc20(ACCT, 1000000)
        self.assertEqual(led.eurc_balance(ACCT), Decimal("2.5"))
        self.assertEqual(led.combined_usdc(ACCT), Decimal("1"))

    def test_negative_deltas(self):
        led = ArcLedger()
        led.add_erc20(ACCT, 5000000)
        led.add_erc20(ACCT, -2000000)
        self.assertEqual(led.erc20_balance(ACCT), Decimal("3"))

    def test_account_case_insensitive(self):
        led = ArcLedger()
        led.add_native(ACCT.upper().replace("0X", "0x"), 10 ** 18)
        self.assertEqual(led.native_balance(ACCT.lower()), Decimal("1"))


if __name__ == "__main__":
    unittest.main()
