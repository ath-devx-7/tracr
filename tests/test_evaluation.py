"""Tests for the label and split helpers in engine/evaluation.py, on hand-made labels (no files read)."""
import pandas as pd

from engine import evaluation
from engine.schema import LABEL_COLUMNS, OPENING_LOT, TXN_COLUMNS
from engine.tracing import FLOW_COLUMNS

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


# ---------- trace_previous (the 'no FIFO' check) ----------

def test_previous_payment_match_uses_only_the_last_payment_in():
    txns = pd.DataFrame([("P1", at(10), "X", "A", 100.0, "UPI", ""), ("P2", at(11), "Y", "A", 50.0, "UPI", ""),
                         ("P3", at(12), "A", "B", 120.0, "UPI", ""), ("P4", at(13), "A", "B", 30.0, "UPI", "")],
                        columns=TXN_COLUMNS)
    flows = evaluation.trace_previous(txns)
    a = flows[flows["account_id"] == "A"]
    assert list(zip(a["in_txn_id"], a["out_txn_id"], a["amount"])) == [
        ("P2", "P3", 50.0), (OPENING_LOT, "P3", 70.0),  # only P2 is looked at, the rest is own funds
        ("P2", "P4", 30.0)]                             # P2 is compared again: nothing is used up
    assert list(flows.columns) == FLOW_COLUMNS


# ---------- rings, parts and metrics ----------

def test_main_part_is_the_most_common_part():
    parts = {"a": "test", "b": "test", "c": "train"}
    assert evaluation.main_part({"a", "b", "c", "unknown"}, parts) == "test"


def metric_inputs():
    """Two test rings (r1 caught in full, r2 half caught), one train ring, a look-alike and normal accounts."""
    case_labels = labels([("r1", "mule_ring", "R1a", "mule", "T1"), ("r1", "mule_ring", "R1b", "mule", "T1"),
                          ("r1", "mule_ring", "V1", "victim", "T1"),
                          ("r2", "money_loop", "R2a", "member", "T2"), ("r2", "money_loop", "R2b", "member", "T2"),
                          ("r3", "money_loop", "R3a", "member", "T3"),
                          ("lookalike_payroll_01", "lookalike_payroll", "L1", "innocent", "T3")])
    txns = make_txns([("T1", at(10)), ("T2", at(12)), ("T3", at(13))])
    parts = {"R1a": "test", "R1b": "test", "R2a": "test", "R2b": "test", "L1": "test", "N1": "test", "N2": "test",
             "R3a": "train", "N3": "train"}
    scores = pd.DataFrame([("R1a", at(days=1), "High"), ("R1b", at(days=1), "Medium"), ("R2a", at(days=1), "Medium"),
                           ("L1", at(days=1), "High"), ("N1", at(days=2), "High"), ("N3", at(days=1), "High")],
                          columns=["account_id", "midnight", "level"])
    cases = pd.DataFrame([("C1", 90.0), ("C2", 80.0), ("C3", 70.0), ("C4", 95.0)], columns=["case_id", "score"])
    members = pd.DataFrame([("C1", "R1a"), ("C1", "R1b"), ("C2", "N1"), ("C2", "N2"), ("C3", "R2a"),
                            ("C4", "N3"), ("C4", "R3a")], columns=["case_id", "account_id"])  # C4 is a train case
    return scores, cases, members, evaluation.planted_rings(case_labels, txns), case_labels, parts


def test_planted_rings_keep_fraud_side_accounts_and_skip_look_alikes():
    rings = metric_inputs()[3]
    assert list(rings.index) == ["r1", "r2", "r3"]
    assert rings.at["r1", "accounts"] == {"R1a", "R1b"}  # the victim is not fraud-side
    assert rings.at["r2", "scenario"] == "money_loop" and rings.at["r2", "start"] == at(12)


def test_system_metrics_on_the_test_part(monkeypatch):
    monkeypatch.setattr(evaluation, "TOP_K", [1, 2])
    row, found = evaluation.system_metrics(*metric_inputs(), "test")
    assert row["Precision top 1 (%)"] == 100 and row["Recall top 1 (%)"] == 50   # C1 (C4 is train, left out)
    assert row["Precision top 2 (%)"] == 50 and row["Recall top 2 (%)"] == 50    # C1, C2 (normal accounts only)
    assert row["Rings found"] == "2/2"           # C3 holds 1 of r2's 2 accounts: 50% is enough
    assert row["Look-alike accounts High"] == "1/1"
    assert row["Normal accounts High"] == "1/2"  # N1 (N3 is train)
    assert row["Median hours to flag"] == 14     # r1: 10:00 to the next midnight; r2 never High
    assert found.to_dict() == {"r1": True, "r2": True}
