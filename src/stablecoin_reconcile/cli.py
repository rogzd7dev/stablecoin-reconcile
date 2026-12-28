"""Command line interface.

Subcommands:
  reconcile  --orders orders.csv --events events.json [--out report.json]
  invoice    --report report.json --order-id ID [--out invoice.html]
             or --event events.json --tx-hash HASH [--out invoice.html]
  fetch      --config chains.json --chain ethereum --address ADDR
             --from-block N --to-block M [--out events.json]   (read-only)

events.json is a JSON list of normalized TransferEvent dicts (see models).
No subcommand signs or sends anything; fetch only reads public endpoints.
"""
from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal

from .invoice import render_invoice
from .models import TransferEvent
from .reconcile import load_orders_csv, reconcile


def _load_events(path: str) -> list[TransferEvent]:
    with open(path, "r", encoding="utf-8") as f:
        return [TransferEvent.from_dict(d) for d in json.load(f)]


def _write(path: str | None, text: str) -> None:
    if path:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        sys.stdout.write(text)


def cmd_reconcile(args) -> int:
    with open(args.orders, "r", encoding="utf-8") as f:
        orders = load_orders_csv(f.read())
    events = _load_events(args.events)
    report = reconcile(orders, events)
    _write(args.out, json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n")
    return 0


def cmd_invoice(args) -> int:
    if args.report:
        with open(args.report, "r", encoding="utf-8") as f:
            rep = json.load(f)
        item = next((i for i in rep["items"] if i.get("order_id") == args.order_id), None)
        if item is None:
            raise SystemExit(f"order {args.order_id} not found in report")
        ev = None
        if args.events:
            ev = next((e for e in _load_events(args.events)
                       if e.tx_hash == item.get("tx_hash")), None)
        html_text = render_invoice(
            invoice_no=f"INV-{args.order_id}",
            chain=item["chain"], token=item["token"],
            amount=Decimal(item["amount"]),
            tx_hash=item.get("tx_hash") or "",
            from_addr=ev.from_addr if ev else "",
            to_addr=ev.to_addr if ev else "",
            timestamp=ev.timestamp if ev else 0,
            status=item["category"], order_id=args.order_id)
    else:
        events = _load_events(args.event)
        ev = next((e for e in events if e.tx_hash == args.tx_hash), None)
        if ev is None:
            raise SystemExit(f"tx {args.tx_hash} not found in events file")
        html_text = render_invoice(
            invoice_no=f"INV-{ev.tx_hash[:10]}",
            chain=ev.chain, token=ev.token, amount=ev.amount,
            tx_hash=ev.tx_hash, from_addr=ev.from_addr, to_addr=ev.to_addr,
            timestamp=ev.timestamp, status="recorded")
    _write(args.out, html_text)
    return 0


def cmd_fetch(args) -> int:
    from .transport import HttpTransport
    with open(args.config, "r", encoding="utf-8") as f:
        cfg = json.load(f)["chains"][args.chain]
    transport = HttpTransport()
    kind = cfg["kind"]
    if kind == "evm":
        from .evm import EvmClient
        client = EvmClient(args.chain, cfg, transport)
        events = client.fetch_transfers(args.address, args.from_block, args.to_block)
    elif kind == "tron":
        from .tron import TronClient
        events = TronClient(cfg, transport).fetch_transfers(args.address)
    elif kind == "solana":
        from .solana import SolanaClient
        events = SolanaClient(cfg, transport).fetch_transfers(args.address)
    else:
        raise SystemExit(f"unsupported chain kind {kind}")
    _write(args.out, json.dumps([e.to_dict() for e in events], indent=2) + "\n")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="stablecoin-reconcile")
    sub = p.add_subparsers(dest="cmd", required=True)

    pr = sub.add_parser("reconcile")
    pr.add_argument("--orders", required=True)
    pr.add_argument("--events", required=True)
    pr.add_argument("--out")
    pr.set_defaults(fn=cmd_reconcile)

    pi = sub.add_parser("invoice")
    pi.add_argument("--report")
    pi.add_argument("--order-id")
    pi.add_argument("--events", help="events.json for from/to/timestamp lookup")
    pi.add_argument("--event", help="events.json (standalone mode)")
    pi.add_argument("--tx-hash")
    pi.add_argument("--out")
    pi.set_defaults(fn=cmd_invoice)

    pf = sub.add_parser("fetch")
    pf.add_argument("--config", required=True)
    pf.add_argument("--chain", required=True)
    pf.add_argument("--address", required=True)
    pf.add_argument("--from-block", type=int, default=0)
    pf.add_argument("--to-block", type=int, default=0)
    pf.add_argument("--out")
    pf.set_defaults(fn=cmd_fetch)

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
