#!/usr/bin/env python3
"""M5 stablecoin-reconcile -- read-only endpoint FORMAT smoke check.

Purpose: verify that every public read-only endpoint this project is
configured to use (config/chains.json) still answers with a parseable
response whose key fields exist with the expected types. This checks
response FORMAT only -- never business values.

Hard boundaries:
  * read-only: only eth_blockNumber / eth_chainId / eth_call (balanceOf
    of the zero address) / getSlot / one TronGrid GET are issued.
  * zero private keys, zero API keys: no Authorization / API-Key header
    is ever sent; no signing or transaction path exists in this file.
  * no retries, no source switching: a 429 / 403 / timeout / 5xx is
    recorded verbatim in the report and counted as FAIL.

Usage:
    python3 smoke/smoke_check.py [--out smoke/SMOKE_REPORT.md]

Exit code: 0 when every probe passes its format checks, 1 otherwise.
The markdown report is written either way.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(HERE)
TIMEOUT = 20.0
UA = "stablecoin-reconcile-smoke/1.0"

ZERO_ADDR = "0x" + "0" * 40
# balanceOf(address) selector + zero address argument (read-only eth_call).
BALANCE_OF_ZERO = "0x70a08231" + "0" * 24 + ZERO_ADDR[2:]


def probe(method: str, url: str, payload=None) -> dict:
    """One single attempt. Returns status/bytes/body or the error verbatim."""
    data = None
    headers = {"User-Agent": UA, "Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    t0 = time.time()
    out = {"http_status": None, "bytes": 0, "ms": 0, "body": None, "error": ""}
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            raw = resp.read()
            out["http_status"] = resp.status
            out["bytes"] = len(raw)
            out["body"] = raw.decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        raw = e.read()
        out["http_status"] = e.code
        out["bytes"] = len(raw)
        out["body"] = raw.decode("utf-8", errors="replace") if raw else ""
        out["error"] = f"HTTPError {e.code} {e.reason}"
    except Exception as e:  # timeout, DNS, TLS, connection reset...
        out["error"] = f"{type(e).__name__}: {e}"
    out["ms"] = int((time.time() - t0) * 1000)
    return out


def rpc_payload(method: str, params: list) -> dict:
    return {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}


def is_hex_str(v) -> bool:
    return isinstance(v, str) and v.startswith("0x") and len(v) > 2


def check_jsonrpc(result: dict, expect=None):
    """Standard JSON-RPC envelope checks. Returns (checks, parsed)."""
    checks = []
    parsed = None
    body = result["body"]
    if body:
        try:
            parsed = json.loads(body)
            checks.append(("body is valid JSON", True))
        except Exception as e:
            checks.append((f"body is valid JSON ({e})", False))
    else:
        checks.append(("body is valid JSON (empty body)", False))
    if isinstance(parsed, dict):
        checks.append(("top level is an object", True))
        checks.append(("no JSON-RPC error field", "error" not in parsed))
        checks.append(("result field present", "result" in parsed))
        if expect is not None and "result" in parsed:
            checks.append((f"result == {expect!r}", parsed["result"] == expect))
    elif parsed is not None:
        checks.append(("top level is an object", False))
    checks.append(("HTTP status is 200", result["http_status"] == 200))
    return checks, parsed


def check_hex_result(result: dict):
    checks, parsed = check_jsonrpc(result)
    if isinstance(parsed, dict) and "result" in parsed:
        checks.append(("result is a 0x-hex string", is_hex_str(parsed["result"])))
    return checks


def check_int_result(result: dict):
    checks, parsed = check_jsonrpc(result)
    if isinstance(parsed, dict) and "result" in parsed:
        checks.append(("result is an integer",
                       isinstance(parsed["result"], int)
                       and not isinstance(parsed["result"], bool)))
    return checks


def check_trongrid(result: dict):
    checks = []
    parsed = None
    body = result["body"]
    if body:
        try:
            parsed = json.loads(body)
            checks.append(("body is valid JSON", True))
        except Exception as e:
            checks.append((f"body is valid JSON ({e})", False))
    else:
        checks.append(("body is valid JSON (empty body)", False))
    if isinstance(parsed, dict):
        checks.append(("top level is an object", True))
        checks.append(("data field is a list", isinstance(parsed.get("data"), list)))
        checks.append(("success field is true", parsed.get("success") is True))
        data = parsed.get("data") or []
        if data:
            first = data[0]
            checks.append(("first record has transaction_id (str)",
                           isinstance(first.get("transaction_id"), str)))
            checks.append(("first record has token_info.symbol (str)",
                           isinstance((first.get("token_info") or {}).get("symbol"), str)))
            checks.append(("first record has value (str)",
                           isinstance(first.get("value"), str)))
    checks.append(("HTTP status is 200", result["http_status"] == 200))
    return checks


def build_probes(chains: dict) -> list:
    """(name, method, url, payload, checker) for every configured endpoint."""
    probes = []

    def evm_rpc(chain):
        return chains[chain]["rpc"]

    probes.append(("ethereum eth_blockNumber", "POST", evm_rpc("ethereum"),
                   rpc_payload("eth_blockNumber", []), check_hex_result))
    probes.append(("arbitrum eth_blockNumber", "POST", evm_rpc("arbitrum"),
                   rpc_payload("eth_blockNumber", []), check_hex_result))
    probes.append(("base eth_blockNumber", "POST", evm_rpc("base"),
                   rpc_payload("eth_blockNumber", []), check_hex_result))

    arc = chains["arc"]
    probes.append(("arc eth_chainId (expect 5042)", "POST", arc["rpc"],
                   rpc_payload("eth_chainId", []),
                   lambda r: check_jsonrpc(r, expect=hex(arc["chain_id"]))[0]))
    probes.append(("arc eth_blockNumber", "POST", arc["rpc"],
                   rpc_payload("eth_blockNumber", []), check_hex_result))
    usdc = arc["tokens"]["USDC"]["address"]
    probes.append(("arc eth_call balanceOf(0x0) on USDC ERC-20", "POST", arc["rpc"],
                   rpc_payload("eth_call",
                               [{"to": usdc, "data": BALANCE_OF_ZERO}, "latest"]),
                   check_hex_result))

    probes.append(("solana getSlot", "POST", chains["solana"]["rpc"],
                   rpc_payload("getSlot", []), check_int_result))

    tron_api = chains["tron"]["api"].rstrip("/")
    usdt = chains["tron"]["tokens"]["USDT"]["address"]
    probes.append(("trongrid GET trc20 txs (USDT contract account)", "GET",
                   f"{tron_api}/v1/accounts/{usdt}/transactions/trc20"
                   f"?limit=1&only_confirmed=true",
                   None, check_trongrid))
    return probes


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="M5 read-only endpoint format smoke check")
    ap.add_argument("--config", default=os.path.join(PROJECT_ROOT, "config", "chains.json"))
    ap.add_argument("--out", default=os.path.join(HERE, "SMOKE_REPORT.md"))
    args = ap.parse_args(argv)

    with open(args.config, "r", encoding="utf-8") as f:
        chains = json.load(f)["chains"]

    rows = []
    all_pass = True
    for name, method, url, payload, checker in build_probes(chains):
        res = probe(method, url, payload)
        checks = checker(res)
        ok = all(passed for _, passed in checks) and not res["error"]
        all_pass = all_pass and ok
        rows.append((name, method, url, res, checks, ok))
        status = res["http_status"] if res["http_status"] is not None else "-"
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: HTTP {status}, "
              f"{res['bytes']} bytes, {res['ms']} ms"
              + (f", error: {res['error']}" if res["error"] else ""))

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines = [
        "# M5 stablecoin-reconcile -- endpoint format smoke report",
        "",
        f"- run at (UTC): {now}",
        f"- config: {args.config}",
        "- scope: response FORMAT only (parseable + key fields present/typed);",
        "  business values are never asserted.",
        "- policy: single attempt per endpoint, no retries, no source switching;",
        "  429/403/timeout/5xx recorded verbatim.",
        f"- overall: {'PASS' if all_pass else 'FAIL'} "
        f"({sum(1 for r in rows if r[5])}/{len(rows)} probes passed)",
        "",
        "| # | endpoint | method | url | HTTP | bytes | ms | result |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for i, (name, method, url, res, checks, ok) in enumerate(rows, 1):
        status = res["http_status"] if res["http_status"] is not None else "ERR"
        lines.append(f"| {i} | {name} | {method} | {url} | {status} | "
                     f"{res['bytes']} | {res['ms']} | {'PASS' if ok else 'FAIL'} |")
    lines.append("")
    lines.append("## per-endpoint field checks")
    for i, (name, method, url, res, checks, ok) in enumerate(rows, 1):
        lines.append("")
        lines.append(f"### {i}. {name}")
        if res["error"]:
            lines.append(f"- transport error: `{res['error']}`")
        for label, passed in checks:
            lines.append(f"- [{'x' if passed else ' '}] {label}")
        if res["body"] is not None:
            snippet = res["body"][:200].replace("\n", " ")
            lines.append(f"- body snippet (first 200 chars): `{snippet}`")
    lines.append("")
    with open(args.out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"report written: {args.out}")
    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
