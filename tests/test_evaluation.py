"""Tests for the label and split helpers in engine/evaluation.py, on hand-made labels (no files read)."""
import pandas as pd

from engine import evaluation
from engine.schema import LABEL_COLUMNS, TXN_COLUMNS

DAY0 = pd.Timestamp("2026-10-15 00:00")


def at(hours=0, days=0):
    """A timestamp this far after DAY0."""
    return DAY0 + pd.Timedelta(days=days, hours=hours)


def make_txns(rows):
    """Transactions from (txn_id, timestamp) pairs; other columns do not matter here."""
    return pd.DataFrame([(tid, ts, "X", "Y", 1.0, "UPI", "") for tid, ts in rows], columns=TXN_COLUMNS)


def labels(rows):
    """Label rows from (case_id, scenario, account_id, role, txn_id) tuples."""
    return pd.DataFrame(rows, columns=LABEL_COLUMNS)


def snaps(rows):
    """Features rows (only account_id and time matter) from (account_id, time) pairs."""
    return pd.DataFrame(rows, columns=["account_id", "time"])


# ---------- snapshot_labels ----------

def test_fraud_side_snapshots_in_the_case_span_are_1():
    txns = make_txns([("T1", at(10)), ("T2", at(12))])  # the case runs 10:00 to 12:00
    case = labels([("ring_01", "mule_ring", "V", "victim", "T1"), ("ring_01", "mule_ring", "M", "mule", "T1"),
                   ("ring_01", "mule_ring", "M", "mule", "T2")])
    feats = snaps([("M", at(9)), ("M", at(11)), ("M", at(12, days=1)), ("M", at(13, days=1)),
                   ("V", at(11)), ("N", at(11))])
    result = evaluation.snapshot_labels(feats, case, txns, "generated")
    # Before the case: 0; inside: 1; up to 24h after the last payment: 1; later: 0; victim and normal: 0
    assert list(result) == [0, 1, 1, 0, 0, 0]


def test_ibm_senders_and_receivers_are_both_fraud_side():
    txns = make_txns([("T1", at(10))])
    case = labels([("cycle_01", "cycle", "S", "sender", "T1"), ("cycle_01", "cycle", "R", "receiver", "T1")])
    result = evaluation.snapshot_labels(snaps([("S", at(11)), ("R", at(11))]), case, txns, "ibm")
    assert list(result) == [1, 1]


def test_labels_skip_payments_not_in_the_data():
    # IBM training uses only the first 2M payments, so some label rows point at payments that are not loaded
    txns = make_txns([("T1", at(10))])
    case = labels([("c1", "cycle", "S", "sender", "T1"), ("c2", "cycle", "Q", "sender", "T9")])
    assert list(evaluation.snapshot_labels(snaps([("S", at(11)), ("Q", at(11))]), case, txns, "ibm")) == [1, 0]


# ---------- split_parts ----------

def six_cases_per_type():
    """Label rows: 6 cases of each of 3 scenarios, 2 accounts per case."""
    rows = []
    for scenario in ["mule_ring", "money_loop", "scatter_gather"]:
        for k in range(6):
            case = f"{scenario}_{k}"
            rows += [(case, scenario, f"{case}_a", "member", "T1"), (case, scenario, f"{case}_b", "member", "T1")]
    return labels(rows)


def test_each_case_stays_in_one_part():
    case_labels = six_cases_per_type()
    parts = evaluation.split_parts(["N1", "N2"], case_labels)
    per_case = case_labels.assign(part=case_labels["account_id"].map(parts)).groupby("case_id")["part"].nunique()
    assert (per_case == 1).all()


def test_each_type_is_split_4_1_1():
    case_labels = six_cases_per_type()
    parts = evaluation.split_parts([], case_labels)
    loops = case_labels[case_labels["scenario"] == "money_loop"].drop_duplicates("case_id")
    assert loops["account_id"].map(parts).value_counts().to_dict() == {"train": 4, "validation": 1, "test": 1}


def test_held_out_type_is_only_in_test():
    case_labels = six_cases_per_type()
    parts = evaluation.split_parts([], case_labels)
    held = case_labels.loc[case_labels["scenario"] == evaluation.HELD_OUT_SCENARIO, "account_id"]
    assert set(held.map(parts)) == {"test"}


def test_normal_accounts_are_split_60_20_20():
    normal = [f"N{k}" for k in range(1000)]
    parts = evaluation.split_parts(normal, labels([]))
    shares = pd.Series([parts[a] for a in normal]).value_counts(normalize=True)
    assert abs(shares["train"] - 0.6) < 0.05 and abs(shares["validation"] - 0.2) < 0.05


def test_split_is_repeatable():
    normal = [f"N{k}" for k in range(50)]
    assert evaluation.split_parts(normal, six_cases_per_type()) == evaluation.split_parts(normal, six_cases_per_type())


def test_an_account_in_two_cases_follows_its_first_case():
    # SHARED is in c1 (with V1) and c2 (with L1); case IDs are taken in sorted order, so c1 comes first
    case_labels = labels([("c1", "mule_ring", "SHARED", "victim", "T1"), ("c1", "mule_ring", "V1", "victim", "T1"),
                          ("c2", "money_loop", "SHARED", "member", "T1"), ("c2", "money_loop", "L1", "member", "T1")]
                         + [(f"c{k}", "mule_ring", f"A{k}", "mule", "T1") for k in range(3, 9)])
    parts = evaluation.split_parts([], case_labels)
    assert parts["SHARED"] == parts["V1"]
