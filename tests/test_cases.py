"""Tests for engine/cases.py: grouping flagged accounts into cases by shared evidence, and the case score."""
import pandas as pd

from engine.cases import CASE_COLUMNS, MEMBER_COLUMNS, build_cases
from engine.explain import CHECK_COLUMNS
from engine.schema import SIGNAL_COLUMNS, TXN_COLUMNS
from engine.scoring import SCORE_COLUMNS

DAY0 = pd.Timestamp("2026-10-15 00:00")
M1 = DAY0 + pd.Timedelta(days=1)  # the day-1 midnight
NO_CHECKS = pd.DataFrame(columns=CHECK_COLUMNS)


def at(hours):
    """A time on day 0."""
    return DAY0 + pd.Timedelta(hours=hours)


TXNS = pd.DataFrame([(f"T{k}", at(9 + k), "X", "Y", 1_000.0 * k, "UPI", "") for k in range(1, 8)], columns=TXN_COLUMNS)


def score(account, value, level, midnight=M1):
    """One scores row (family columns do not matter here)."""
    return (account, midnight, 0.0, 0.0, 0.0, 0.0, 0.0, float(value), 2, False, level)


def signal(account, name, evidence, reason="why", hours=12):
    """One signals row on day 0."""
    return (account, at(hours), "flow", name, 80.0, evidence, reason)


def run(score_rows, signal_rows, checks=NO_CHECKS):
    """build_cases on hand-made scores and signals."""
    scores = pd.DataFrame(score_rows, columns=SCORE_COLUMNS)
    return build_cases(scores, pd.DataFrame(signal_rows, columns=SIGNAL_COLUMNS), checks, TXNS)


def test_accounts_sharing_evidence_form_one_case():
    cases, members = run([score("A", 80, "High"), score("B", 60, "Medium"), score("C", 90, "High")],
                         [signal("A", "layering_chain", "T1,T2"), signal("B", "layering_chain", "T2,T3"),
                          signal("C", "shared_device", "T6")])
    assert list(cases.columns) == CASE_COLUMNS and list(members.columns) == MEMBER_COLUMNS
    groups = {frozenset(g["account_id"]) for _, g in members.groupby("case_id")}
    assert groups == {frozenset("AB"), frozenset("C")}


def test_only_pattern_signals_link_accounts():
    # Both have T1 as fan-in evidence (each account's own payments), which is not a shared pattern
    _, members = run([score("A", 80, "High"), score("B", 80, "High")],
                     [signal("A", "fan_in", "T1"), signal("B", "fan_out", "T1")])
    assert members.groupby("case_id")["account_id"].nunique().max() == 1
    assert len(members) == 2


def test_a_case_needs_a_high_account():
    cases, _ = run([score("A", 60, "Medium"), score("B", 50, "Medium")],
                   [signal("A", "fan_in", "T1"), signal("B", "fan_in", "T1")])
    assert cases.empty


def test_low_accounts_never_join():
    _, members = run([score("A", 80, "High"), score("B", 30, "Low")],
                     [signal("A", "fan_in", "T1"), signal("B", "fan_in", "T1")])
    assert set(members["account_id"]) == {"A"}


def test_case_fields_and_score():
    cases, members = run([score("A", 80, "High"), score("B", 60, "Medium")],
                         [signal("A", "layering_chain", "T2,T1", "chain reason"), signal("B", "money_loop", "T2,T3"),
                          signal("B", "pass_through", "T3")])
    case = cases.iloc[0]
    assert case["case_id"] == "C001"
    assert case["payments"] == "T1,T2,T3"                     # in time order
    assert (case["start"], case["end"]) == (at(10), at(12))
    assert case["patterns"] == "layering_chain,money_loop,pass_through"
    assert case["money"] == 6_000.0                           # 1,000 + 2,000 + 3,000
    assert case["n_accounts"] == 2
    # 50% x avg(80, 60) + 25% x variety (3 kinds: 50 + 50 x 1/3 = 66.7) + 25% x money percentile (only case: 100)
    assert case["score"] == round(0.5 * 70 + 0.25 * 66.7 + 0.25 * 100, 1)
    a = members[members["account_id"] == "A"].iloc[0]
    assert a["level"] == "High" and a["score"] == 80 and "layering_chain: chain reason" in a["reasons"]


def test_best_score_and_level_over_midnights():
    m2 = M1 + pd.Timedelta(days=1)
    _, members = run([score("A", 55, "Medium"), score("A", 85, "High", m2)], [signal("A", "fan_in", "T1")])
    a = members.iloc[0]
    assert a["score"] == 85 and a["level"] == "High"


def test_evidence_counts_only_in_the_7_days_up_to_a_flagged_midnight():
    # B's signal is 9 days before its flagged midnight, so it cannot link B to A
    late = M1 + pd.Timedelta(days=9)
    _, members = run([score("A", 80, "High"), score("B", 80, "High", late)],
                     [signal("A", "layering_chain", "T1"), signal("B", "layering_chain", "T1")])
    assert members.groupby("case_id")["account_id"].nunique().max() == 1


def test_cases_sorted_by_score_and_innocent_checks_listed():
    checks = pd.DataFrame([("A", M1, 0.62, 0.1, True, False)], columns=CHECK_COLUMNS)
    cases, members = run([score("A", 60, "High"), score("C", 95, "High")],
                         [signal("A", "fan_in", "T1"), signal("C", "fan_out", "T7")], checks)
    assert list(cases["case_id"]) == ["C001", "C002"]
    assert members.loc[members["case_id"] == "C001", "account_id"].tolist() == ["C"]  # higher score first
    assert "Known contacts: 62%" in members.loc[members["account_id"] == "A", "innocent_checks"].iloc[0]


def test_no_flagged_accounts_gives_empty_tables():
    cases, members = run([], [])
    assert cases.empty and members.empty
    assert list(cases.columns) == CASE_COLUMNS and list(members.columns) == MEMBER_COLUMNS
