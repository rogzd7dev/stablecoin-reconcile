"""Circle Arc adapter: dual-precision USDC bookkeeping.

Arc exposes USDC through two views of the same underlying asset:

* native view  -- 18 decimals (gas / eth_getBalance / msg.value)
* ERC-20 view  --  6 decimals at 0x3600000000000000000000000000000000000000

Per the M5/866 specification this module keeps the two views in *separate
sub-ledgers* (native ledger and ERC-20 ledger are never merged at the raw
level), plus a separate EURC ledger. All arithmetic is integer raw amounts
internally and ``Decimal`` for canonical values -- floats are rejected, so
mixing an 18-decimal native amount with a 6-decimal ERC-20 amount can never
lose precision (e.g. 1 native wei-unit = 0.000000000000000001 USDC survives
a sum with ERC-20 dust exactly).

EURC (Arc mainnet): 0xbEf5f6d51CB62b58e6A8f77868681825C6fe21c1, 6 decimals.
EURC (Arc testnet): 0x89B50855Aa3bE2F677cD6303Cec089B5F319D72a, 6 decimals.
Sources: docs.arc.io contract-addresses page; Circle use-arc skill mirrors
(verified 2026-12-26, see README).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from .models import amount_from_raw

ARC_CHAIN_ID = 5042
ARC_TESTNET_CHAIN_ID = 5042002
USDC_ERC20_ADDRESS = "0x3600000000000000000000000000000000000000"
USDC_NATIVE_DECIMALS = 18
USDC_ERC20_DECIMALS = 6
EURC_ADDRESS = "0xbEf5f6d51CB62b58e6A8f77868681825C6fe21c1"
EURC_TESTNET_ADDRESS = "0x89B50855Aa3bE2F677cD6303Cec089B5F319D72a"
EURC_DECIMALS = 6
# 1 ERC-20 micro-USDC (10^-6) == 10^12 native units (10^-18 scale).
NATIVE_PER_ERC20_UNIT = 10 ** (USDC_NATIVE_DECIMALS - USDC_ERC20_DECIMALS)

LEDGER_NATIVE = "usdc_native"
LEDGER_ERC20 = "usdc_erc20"
LEDGER_EURC = "eurc"

_LEDGER_DECIMALS = {
    LEDGER_NATIVE: USDC_NATIVE_DECIMALS,
    LEDGER_ERC20: USDC_ERC20_DECIMALS,
    LEDGER_EURC: EURC_DECIMALS,
}


def _check_raw(raw) -> int:
    if isinstance(raw, float):
        raise TypeError("raw amounts must be int, never float")
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise TypeError("raw amounts must be int")
    return raw


@dataclass
class ArcEntry:
    ledger: str
    account: str
    raw_delta: int
    tx_hash: str = ""
    counterparty: str = ""
    timestamp: int = 0
    note: str = ""


@dataclass
class ArcLedger:
    """Separate sub-ledgers for native USDC, ERC-20 USDC and EURC on Arc."""

    entries: list[ArcEntry] = field(default_factory=list)

    # -- recording ------------------------------------------------------
    def _add(self, ledger: str, account: str, raw_delta: int, **kw) -> ArcEntry:
        _check_raw(raw_delta)
        e = ArcEntry(ledger=ledger, account=account.lower(), raw_delta=raw_delta, **kw)
        self.entries.append(e)
        return e

    def add_native(self, account: str, raw_delta: int, **kw) -> ArcEntry:
        """Record a native-view (18-decimal) USDC movement."""
        return self._add(LEDGER_NATIVE, account, raw_delta, **kw)

    def add_erc20(self, account: str, raw_delta: int, **kw) -> ArcEntry:
        """Record an ERC-20-view (6-decimal) USDC movement."""
        return self._add(LEDGER_ERC20, account, raw_delta, **kw)

    def add_eurc(self, account: str, raw_delta: int, **kw) -> ArcEntry:
        """Record an EURC (6-decimal) movement."""
        return self._add(LEDGER_EURC, account, raw_delta, **kw)

    # -- balances -------------------------------------------------------
    def raw_balance(self, ledger: str, account: str) -> int:
        if ledger not in _LEDGER_DECIMALS:
            raise ValueError(f"unknown ledger {ledger!r}")
        acct = account.lower()
        return sum(e.raw_delta for e in self.entries
                   if e.ledger == ledger and e.account == acct)

    def balance(self, ledger: str, account: str) -> Decimal:
        """Canonical Decimal balance of one sub-ledger."""
        return amount_from_raw(self.raw_balance(ledger, account),
                               _LEDGER_DECIMALS[ledger])

    def native_balance(self, account: str) -> Decimal:
        return self.balance(LEDGER_NATIVE, account)

    def erc20_balance(self, account: str) -> Decimal:
        return self.balance(LEDGER_ERC20, account)

    def eurc_balance(self, account: str) -> Decimal:
        return self.balance(LEDGER_EURC, account)

    def combined_usdc(self, account: str) -> Decimal:
        """Exact sum of the two USDC views in canonical (token) units.

        Computed from the two integer raw balances, so sub-micro native
        amounts (below the ERC-20 view's 10^-6 resolution) are preserved.
        """
        return self.native_balance(account) + self.erc20_balance(account)

    # -- conversions ----------------------------------------------------
    @staticmethod
    def native_raw_to_erc20_raw(native_raw: int) -> tuple[int, int]:
        """Split a native raw amount into (erc20 raw, native remainder raw).

        The remainder is the sub-micro part the ERC-20 view cannot express;
        it is returned, never silently dropped.
        """
        _check_raw(native_raw)
        sign = -1 if native_raw < 0 else 1
        q, r = divmod(abs(native_raw), NATIVE_PER_ERC20_UNIT)
        return sign * q, sign * r

    @staticmethod
    def erc20_raw_to_native_raw(erc20_raw: int) -> int:
        _check_raw(erc20_raw)
        return erc20_raw * NATIVE_PER_ERC20_UNIT
