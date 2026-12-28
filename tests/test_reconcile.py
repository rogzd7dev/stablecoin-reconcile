import unittest
from decimal import Decimal

from stablecoin_reconcile.models import TransferEvent
from stablecoin_reconcile.reconcile import Order, load_orders_csv, reconcile

SHOP = "0x9999999999999999999999999999999999999999"
PAYER = "0x1111111111111111111111111111111111111111"


def ev(tx, amount, ts=1500, frm=PAYER, to=SHOP, chain="ethereum", token="USDC", idx=0):
    return TransferEvent(chain=chain, tx_hash=tx, from_addr=frm, to_addr=to,
                         token=token, amount=Decimal(amount),
                         raw_amount=str(int(Decimal(amount) * 10 ** 6)),
                         decimals=6, timestamp=ts, confirmations=5, log_index=idx)


def order(oid="ORD-1", amount="100", **kw):
    base = dict(order_id=oid, chain="ethereum", token="USDC",
                amount=Decimal(amount), to_addr=SHOP, from_addr=PAYER,
                window_start=1000, window_end=2000)
    base.update(kw)
    return Order(**base)


class TestReconcile(unittest.TestCase):
    def test_matched(self):
        rep = reconcile([order()], [ev("0xa", "100")])
        self.assertEqual(rep.counts(),
                         {"matched": 1, "amount_mismatch": 0, "missing": 0, "extra": 0})
        self.assertIn("matched tx 0xa", rep.items[0].trace)

    def test_amount_mismatch(self):
        rep = reconcile([order()], [ev("0xa", "99.5")])
        item = rep.by_category("amount_mismatch")[0]
        self.assertEqual(item.event.tx_hash, "0xa")
        self.assertIn("diff -0.5", item.trace)

    def test_missing(self):
        rep = reconcile([order()], [])
        self.assertEqual(rep.counts()["missing"], 1)
        self.assertIsNone(rep.items[0].event)

    def test_extra_event(self):
        rep = reconcile([order()], [ev("0xa", "100"), ev("0xb", "7", idx=1)])
        self.assertEqual(rep.counts()["matched"], 1)
        extras = rep.by_category("extra")
        self.assertEqual(len(extras), 1)
        self.assertEqual(extras[0].event.tx_hash, "0xb")

    def test_out_of_window_event_not_matched(self):
        rep = reconcile([order()], [ev("0xa", "100", ts=5000)])
        self.assertEqual(rep.counts()["missing"], 1)
        self.assertEqual(rep.counts()["extra"], 1)

    def test_event_consumed_once(self):
        rep = reconcile([order("ORD-1"), order("ORD-2")], [ev("0xa", "100")])
        self.assertEqual(rep.counts()["matched"], 1)
        self.assertEqual(rep.counts()["missing"], 1)

    def test_wrong_chain_not_matched(self):
        rep = reconcile([order()], [ev("0xa", "100", chain="base")])
        self.assertEqual(rep.counts()["missing"], 1)

    def test_load_orders_csv(self):
        text = ("order_id,chain,token,amount,to_addr,from_addr,window_start,window_end,memo\n"
                f"ORD-9,base,USDT,12.5,{SHOP},{PAYER},100,200,test memo\n")
        orders = load_orders_csv(text)
        self.assertEqual(len(orders), 1)
        self.assertEqual(orders[0].amount, Decimal("12.5"))
        self.assertEqual(orders[0].memo, "test memo")


if __name__ == "__main__":
    unittest.main()
