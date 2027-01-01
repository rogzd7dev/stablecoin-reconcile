# Stablecoin Reconcile — Multichain USDC/EURC Reconciliation & Invoice CLI

**Live page:** [https://rogzd7dev.github.io/stablecoin-reconcile/](https://rogzd7dev.github.io/stablecoin-reconcile/) (pricing and Base Network USDC payment details)

A pure-Python (standard library only) toolkit that reconciles stablecoin
orders against on-chain transfers across five chains, using read-only public
endpoints and exact integer arithmetic (raw `uint256` amounts, `Decimal`
normalization — floats are rejected at the accounting boundary).

Zero API keys, zero private keys: the data layer only reads public RPC and
explorer endpoints, and every source can be replaced by an injected
transport for offline testing.

## Contents

| Path | Purpose |
| --- | --- |
| `src/stablecoin_reconcile/` | Core package: per-chain read-only fetchers, normalization, reconciliation engine, invoice renderer |
| `config/chains.json` | Chain configuration (RPC/explorer endpoints, token contracts, confirmations) |
| `examples/orders_sample.csv` | Sample orders file |
| `smoke/smoke_check.py` | Read-only endpoint format smoke check (no keys, records failures verbatim) |
| `tests/` | Unit tests (mock transports only) |
| `site/` | Product landing page (static HTML) |

## Quick start

```bash
export PYTHONPATH=src

# read-only fetch from public endpoints into a normalized events JSON
python3 -m stablecoin_reconcile.cli fetch --config config/chains.json \
  --chain ethereum --address 0xYOURADDRESS --from-block 1 --to-block 2 \
  --out events.json

# reconcile orders against the normalized events
python3 -m stablecoin_reconcile.cli reconcile \
  --orders examples/orders_sample.csv --events events.json --out report.json

# render an invoice for one order from a reconcile report
python3 -m stablecoin_reconcile.cli invoice \
  --report report.json --order-id ORD-1001 --events events.json \
  --out invoice.html
```

Requires Python 3.12+. No installation step and no dependencies.

## How it works

- **Read-only data layer** — EVM chains (Ethereum, Arbitrum, Base) via public
  JSON-RPC and explorer APIs, plus Tron and Solana parsers, all normalized
  into one event model. Known limitation, recorded in the code: the Solana
  balance-diff parser cannot recover counterparty addresses, and Tron
  confirmations are recorded as 0.
- **Arc dual-precision sub-ledgers** — on Arc (chainId 5042, CCTP domain 26),
  the native USDC view uses 18 decimals while the USDC ERC-20 interface
  (`0x3600000000000000000000000000000000000000`) uses 6. The two are booked
  into independent sub-ledgers and never mixed, so gas and business flows
  cannot corrupt each other by 10^12.
- **Reconciliation** — every order and every event lands in exactly one of
  four buckets: `matched`, `amount_mismatch`, `missing`, `extra`, each with a
  trace line explaining why. Amount matching is exact (`Decimal`); CCTP
  burn/mint pairs are matched and traced across chains.
- **Invoices** — the `invoice` subcommand renders a deterministic,
  self-contained HTML invoice for a single order from a reconcile report.
- **Smoke check** — `smoke/smoke_check.py` verifies the response *format* of
  the configured public read-only endpoints (parseable payload, expected
  fields and types). It sends no keys and no authorization headers, and it
  records rate limits, HTTP errors and timeouts verbatim instead of
  retrying around them.

## Tests

```bash
export PYTHONPATH=src
python3 -m unittest discover -s tests
```

68 tests, all offline against mock transports.

## License

MIT License

## Quick Demo (30 seconds, fully offline)

The `examples/` folder ships a self-contained demo dataset with fictional
placeholder addresses and transaction hashes (no real wallets, no network):

- `demo_orders.csv` — four demo orders (two chains, two tokens)
- `demo_events.json` — four normalized transfer events
- `expected_report.json` — the exact report the command below produces

Run the reconciliation end to end:

```bash
export PYTHONPATH=src
python3 -m stablecoin_reconcile.cli reconcile \
  --orders examples/demo_orders.csv --events examples/demo_events.json
```

The report sorts every order into the four buckets: DEMO-001 and DEMO-004
are `matched`, DEMO-002 is `amount_mismatch` (paid 55.5 against 60.00
expected), DEMO-003 is `missing` (no event ever arrived), and one event
(7.75 USDC) is left over as `extra`. Compare the output with
`examples/expected_report.json`, or run the demo end-to-end test:

```bash
python3 -m unittest discover -s tests -p "test_examples_demo.py"
```

## Links & Contact

- **Hosted Cloud Actors (Apify Store)**: https://apify.com/bespoken/stablecoin-supply-tracker
- **Updates & Direct Contact (X)**: https://x.com/amberintel
- **GitHub Profile**: https://github.com/rogzd7dev
