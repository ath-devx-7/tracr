"""Tests for engine/tracing.py: FIFO money tracing (oldest money leaves first)."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from engine.ingest import load_dataset
from engine.schema import CASH_ACCOUNT, OPENING_LOT, TXN_COLUMNS
from engine.tracing import FLOW_COLUMNS, trace

GENERATED_DIR = Path(__file__).resolve().parent.parent / "data" / "generated"

# Hand-computed flows for the worked example: (account, in_txn_id, out_txn_id, amount)
WORKED_FLOWS = [
    ("V1", OPENING_LOT, "W1", 49_000),
    ("V2", OPENING_LOT, "W2", 45_000),
    ("V3", OPENING_LOT, "W3", 48_500),
    ("M1", "W1", "W4", 49_000),
    ("M1", "W2", "W4", 21_000),
    ("M1", "W2", "W5", 24_000),
    ("M1", "W3", "W5", 44_000),
    ("M2", "W4", "W6", 68_500),
    ("M3", "W5", "W7", 66_500),
    ("M4", "W6", "W8", 68_500),
    ("M4", "W7", "W8", 63_500),
]


def make_txns(rows):
    """Build a transactions DataFrame from (txn_id, "HH:MM", from, to, amount, channel) tuples on one day."""
    return pd.DataFrame([(tid, pd.Timestamp(f"2026-10-15 {clock}"), src, dst, float(amt), ch, None)
                         for tid, clock, src, dst, amt, ch in rows], columns=TXN_COLUMNS)


def as_tuples(flows):
    """Return flows as a list of (account, in_txn_id, out_txn_id, amount) tuples, in output order."""
    return list(zip(flows["account_id"], flows["in_txn_id"], flows["out_txn_id"], flows["amount"]))


def assert_sums_match(txns, flows):
    """Every payment not sent by CASH is fully explained: its flows add up to its amount."""
    sums = flows.groupby("out_txn_id")["amount"].sum()
    paid = txns[txns["from_account"] != CASH_ACCOUNT].set_index("txn_id")["amount"]
    assert set(sums.index) == set(paid.index)
    assert np.allclose(sums[paid.index], paid, atol=0.01)


def test_columns(worked_example):
    """Output has exactly the agreed columns."""
    assert list(trace(worked_example[1]).columns) == FLOW_COLUMNS


def test_worked_example_flows(worked_example):
    """Victims pay from their own funds; M1..M4 pass on the oldest money first."""
    flows = trace(worked_example[1])
    assert as_tuples(flows) == WORKED_FLOWS


def test_times(worked_example):
    """Opening-balance rows have no in_time; other rows carry the in and out payment times."""
    flows = trace(worked_example[1])
    assert flows.loc[flows["in_txn_id"] == OPENING_LOT, "in_time"].isna().all()
    row = flows[(flows["in_txn_id"] == "W2") & (flows["out_txn_id"] == "W5")].iloc[0]
    assert row["in_time"] == pd.Timestamp("2026-10-15 10:04")
    assert row["out_time"] == pd.Timestamp("2026-10-15 10:12")


def test_sums_match_on_worked_example(worked_example):
    """Flows per payment add up to that payment's amount."""
    txns = worked_example[1]
    assert_sums_match(txns, trace(txns))


def test_cash_deposit_and_atm_withdrawal():
    """A cash deposit creates a lot; an ATM withdrawal spends it; CASH itself never has flows."""
    txns = make_txns([
        ("C1", "09:00", CASH_ACCOUNT, "A", 1_000, "CASH"),  # deposit: A gets a 1,000 lot
        ("C2", "09:10", "A", CASH_ACCOUNT, 600, "ATM"),     # withdrawal: spends 600 of C1
        ("P1", "09:20", "A", "B", 700, "UPI"),              # 400 left of C1, then 300 own funds
    ])
    assert as_tuples(trace(txns)) == [
        ("A", "C1", "C2", 600),
        ("A", "C1", "P1", 400),
        ("A", OPENING_LOT, "P1", 300),
    ]


def test_crumbs_dropped_and_amounts_rounded():
    """A leftover under 0.005 is dropped, and flow amounts are rounded to 2 decimals."""
    txns = make_txns([
        ("C1", "09:00", CASH_ACCOUNT, "A", 100.004, "CASH"),
        ("P1", "09:10", "A", "B", 100, "UPI"),   # leaves a 0.004 crumb, which is dropped
        ("P2", "09:20", "A", "B", 50.123, "UPI"),  # so this comes only from own funds
    ])
    assert as_tuples(trace(txns)) == [("A", "C1", "P1", 100.0), ("A", OPENING_LOT, "P2", 50.12)]


def test_unsorted_input_is_processed_in_time_order(worked_example):
    """Rows given in reverse order still give the same flows (sorted by timestamp first)."""
    txns = worked_example[1]
    assert as_tuples(trace(txns.iloc[::-1])) == WORKED_FLOWS


def test_same_timestamp_keeps_row_order():
    """Two payments at the same time are processed in their original row order."""
    txns = make_txns([
        ("C1", "09:00", CASH_ACCOUNT, "A", 100, "CASH"),
        ("P1", "09:10", "A", "B", 60, "UPI"),
        ("P2", "09:10", "A", "C", 60, "UPI"),  # same time: P1 goes first and gets C1 money first
    ])
    assert as_tuples(trace(txns)) == [("A", "C1", "P1", 60), ("A", "C1", "P2", 40), ("A", OPENING_LOT, "P2", 20)]


def test_no_future_data(worked_example):
    """Adding later payments does not change any flow whose out_time is before them."""
    txns = worked_example[1]
    early = trace(txns.iloc[:5])  # W1..W5 only
    full = trace(txns)
    cutoff = txns["timestamp"].iloc[5]  # time of W6
    pd.testing.assert_frame_equal(full[full["out_time"] < cutoff], early)


def test_deterministic(worked_example):
    """Same input gives the same output."""
    txns = worked_example[1]
    pd.testing.assert_frame_equal(trace(txns), trace(txns))


def test_sums_match_on_generated_data():
    """On the full generated dataset, every payment's flows add up to its amount."""
    if not (GENERATED_DIR / "transactions.csv").exists():
        pytest.skip("generated data not present")
    _, txns = load_dataset(GENERATED_DIR)
    assert_sums_match(txns, trace(txns))


def test_without_time_order_payments_are_traced_in_the_order_given():
    """For the evaluation's 'no time order' check: A can spend P1's money before P1 arrives."""
    txns = make_txns([("P2", "10:05", "A", "B", 100, "UPI"), ("P1", "10:00", "X", "A", 100, "UPI")])
    assert as_tuples(trace(txns, in_time_order=False)) == [("A", OPENING_LOT, "P2", 100), ("X", OPENING_LOT, "P1", 100)]
    assert ("A", "P1", "P2", 100) in as_tuples(trace(txns))  # in time order, P2 uses P1's money
