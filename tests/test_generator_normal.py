"""Tests for the normal background generator (engine/generator/normal.py)."""
from datetime import datetime, timedelta

import numpy as np
import pytest

from engine.generator import normal
from engine.schema import ACCOUNT_TYPES, CASH_ACCOUNT, UPI_LIMIT

START = datetime(2026, 10, 1)
DAYS = 60


@pytest.fixture(scope="module")
def small():
    """A small normal dataset (200 accounts, 60 days) shared by the tests below."""
    return normal.build(np.random.default_rng(1), 200, START, DAYS)


def test_same_seed_gives_same_output():
    """The same seed must give exactly the same accounts and payments."""
    first = normal.build(np.random.default_rng(7), 100, START, 10)
    second = normal.build(np.random.default_rng(7), 100, START, 10)
    assert first == second


def test_timestamps_inside_window(small):
    """Every payment happens in [start, start + days)."""
    _, txns = small
    end = START + timedelta(days=DAYS)
    assert all(START <= t["timestamp"] < end for t in txns)


def test_amounts_positive_and_rounded(small):
    """Amounts are positive floats with at most 2 decimals."""
    _, txns = small
    assert all(isinstance(t["amount"], float) and t["amount"] > 0 for t in txns)
    assert all(round(t["amount"], 2) == t["amount"] for t in txns)


def test_no_upi_above_limit(small):
    """UPI is never used above Rs 1 lakh."""
    _, txns = small
    assert not [t for t in txns if t["channel"] == "UPI" and t["amount"] > UPI_LIMIT]


def test_cash_rows_use_cash_account_and_no_device(small):
    """ATM rows go to CASH, CASH rows come from CASH, and neither has a device."""
    _, txns = small
    atm = [t for t in txns if t["channel"] == "ATM"]
    cash = [t for t in txns if t["channel"] == "CASH"]
    assert atm and cash
    assert all(t["to_account"] == CASH_ACCOUNT and t["device_id"] == "" for t in atm)
    assert all(t["from_account"] == CASH_ACCOUNT and t["device_id"] == "" for t in cash)


def test_bank_payments_use_sender_device(small):
    """Account-to-account payments carry the sender's own device and never involve CASH."""
    accounts, txns = small
    device = {a["account_id"]: a["device_id"] for a in accounts}
    bank = [t for t in txns if t["channel"] not in ("ATM", "CASH")]
    assert all(t["device_id"] == device[t["from_account"]] for t in bank)
    assert all(CASH_ACCOUNT not in (t["from_account"], t["to_account"]) for t in bank)


def test_all_account_types_present(small):
    """Individuals, shops and companies all appear."""
    accounts, _ = small
    assert {a["type"] for a in accounts} == set(ACCOUNT_TYPES)


def test_ids_have_prefix_and_are_unique(small):
    """Accounts use NA, devices ND, payments NT, and each id is used once."""
    accounts, txns = small
    account_ids = [a["account_id"] for a in accounts]
    devices = [a["device_id"] for a in accounts]
    txn_ids = [t["txn_id"] for t in txns]
    assert all(i.startswith("NA") for i in account_ids) and len(set(account_ids)) == len(account_ids)
    assert all(d.startswith("ND") for d in devices) and len(set(devices)) == len(devices)
    assert all(i.startswith("NT") for i in txn_ids) and len(set(txn_ids)) == len(txn_ids)


def test_payments_only_between_known_open_accounts(small):
    """No self-payments, every account is listed, and nobody pays before their account opens."""
    accounts, txns = small
    opened = {a["account_id"]: a["opened_on"] for a in accounts}
    for t in txns:
        assert t["from_account"] != t["to_account"]
        for account in (t["from_account"], t["to_account"]):
            if account != CASH_ACCOUNT:
                assert t["timestamp"].date() >= opened[account]


def test_every_account_has_activity(small):
    """Each normal account sends or receives at least one payment."""
    accounts, txns = small
    active = {t["from_account"] for t in txns} | {t["to_account"] for t in txns}
    assert all(a["account_id"] in active for a in accounts)


def test_full_size_payment_count():
    """4,700 accounts over 60 days give roughly 135k payments."""
    _, txns = normal.build(np.random.default_rng(0), 4700, START, DAYS)
    assert 120_000 <= len(txns) <= 145_000
