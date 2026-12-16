"""Tests for engine/scoring.py on hand-made signals, AI scores and innocent checks."""
import pandas as pd

from engine.explain import CHECK_COLUMNS
from engine.schema import SIGNAL_COLUMNS, TXN_COLUMNS
from engine.scoring import SCORE_COLUMNS, score_accounts

DAY0 = pd.Timestamp("2026-10-15 00:00")
NO_AI = pd.DataFrame(columns=["account_id", "time", "xgb", "iforest"])
NO_CHECKS = pd.DataFrame(columns=CHECK_COLUMNS)


def at(hours=0, days=0):
    """A timestamp this far after DAY0."""
    return DAY0 + pd.Timedelta(days=days, hours=hours)


def payments(last_day=1):
    """Two payments, so midnights run from day 1 to the day after `last_day`."""
    rows = [("T1", at(10), "X", "Y", 1.0, "UPI", ""), ("T2", at(10, days=last_day), "X", "Y", 1.0, "UPI", "")]
    return pd.DataFrame(rows, columns=TXN_COLUMNS)


def signals(rows):
    """Signals from (account, time, family, strength) tuples."""
    return pd.DataFrame([(acc, t, fam, f"{fam}_check", float(s), "T1", "why") for acc, t, fam, s in rows],
                        columns=SIGNAL_COLUMNS)


def checks(rows):
    """Innocent checks from (account, midnight, known_contacts, steady_history) tuples."""
    return pd.DataFrame([(acc, m, 0.0, 0.0, known, steady) for acc, m, known, steady in rows], columns=CHECK_COLUMNS)


def one(scores, account, midnight):
    """The single score row of `account` at `midnight`."""
    hit = scores[(scores["account_id"] == account) & (scores["midnight"] == midnight)]
    assert len(hit) == 1
    return hit.iloc[0]


def test_two_strongest_families_make_the_score():
    sig = signals([("A", at(10), "flow", 90), ("A", at(11), "flow", 60), ("A", at(12), "group", 70),
                   ("A", at(13), "volume", 50)])
    row = one(score_accounts(payments(), sig, NO_AI, NO_CHECKS), "A", at(days=1))
    assert (row["volume"], row["flow"], row["group"]) == (50, 90, 70)
    assert row["score"] == 56.0  # 70% x average of 90 and 70
    assert row["families"] == 3
    assert row["level"] == "Medium"


def test_ai_part_counts_only_in_the_top_1_percent():
    # Day 20, so the 14-day warm-up is over
    sig = signals([("A", at(10, days=20), "flow", 100), ("A", at(11, days=20), "group", 100)])
    ai = pd.DataFrame([("A", at(10, days=20), 99.9, 99.0), ("A", at(9, days=20), 50.0, 98.0)], columns=NO_AI.columns)
    row = one(score_accounts(payments(last_day=20), sig, ai, NO_CHECKS), "A", at(days=21))
    # XGBoost top 0.1% -> 100, Isolation Forest top 1% -> 50: AI part 75, so 70 + 0.3 x 75
    assert row["score"] == 92.5
    assert row["level"] == "High"
    ai_low = pd.DataFrame([("A", at(10, days=20), 98.9, 98.9)], columns=NO_AI.columns)
    assert one(score_accounts(payments(last_day=20), sig, ai_low, NO_CHECKS), "A", at(days=21))["score"] == 70.0


def test_no_high_during_the_14_day_warm_up_without_group_evidence():
    sig = signals([("A", at(10), "flow", 100), ("A", at(11), "volume", 100),
                   ("A", at(10, days=13), "flow", 100), ("A", at(11, days=13), "volume", 100)])
    scores = score_accounts(payments(last_day=14), sig, NO_AI, NO_CHECKS)
    assert one(scores, "A", at(days=1))["level"] == "Medium"   # score 70 with 2 families, but day 1
    assert one(scores, "A", at(days=14))["level"] == "High"    # 14 days after the data starts


def test_group_evidence_allows_high_during_the_warm_up():
    sig = signals([("A", at(10), "flow", 100), ("A", at(11), "group", 100)])
    assert one(score_accounts(payments(), sig, NO_AI, NO_CHECKS), "A", at(days=1))["level"] == "High"


def test_high_needs_two_families():
    sig = signals([("A", at(10), "flow", 100)])
    ai = pd.DataFrame([("A", at(10), 100.0, 100.0)], columns=NO_AI.columns)
    row = one(score_accounts(payments(), sig, ai, NO_CHECKS), "A", at(days=1))
    assert row["score"] == 65.0 and row["level"] == "Medium"  # one family alone tops out at 35 + 30


def test_innocent_check_caps_at_medium():
    sig = signals([("A", at(10), "flow", 100), ("A", at(11), "group", 100)])
    scores = score_accounts(payments(), sig, NO_AI, checks([("A", at(days=1), True, False)]))
    row = one(scores, "A", at(days=1))
    assert row["score"] == 70.0 and row["innocent"] and row["level"] == "Medium"


def test_low_under_40():
    row = one(score_accounts(payments(), signals([("A", at(10), "volume", 100)]), NO_AI, NO_CHECKS), "A", at(days=1))
    assert row["score"] == 35.0 and row["level"] == "Low"


def test_only_the_7_days_up_to_midnight_count():
    sig = signals([("A", at(10), "flow", 90),                 # day 0: inside until the day-7 midnight
                   ("A", at(0, days=2), "group", 80),         # exactly at the day-2 midnight: counts there
                   ("A", at(1, days=2), "volume", 99)])       # after the day-2 midnight: future for it
    scores = score_accounts(payments(last_day=8), sig, NO_AI, NO_CHECKS)
    row = one(scores, "A", at(days=2))
    assert (row["volume"], row["flow"], row["group"]) == (0, 90, 80)
    assert one(scores, "A", at(days=8))["flow"] == 0  # day-0 signal is over 7 days before


def test_rows_only_for_accounts_with_a_signal_and_columns():
    sig = signals([("A", at(10), "flow", 90)])
    ai = pd.DataFrame([("B", at(10), 100.0, 100.0)], columns=NO_AI.columns)  # B has AI but no signal
    scores = score_accounts(payments(), sig, ai, NO_CHECKS)
    assert list(scores.columns) == SCORE_COLUMNS
    assert set(scores["account_id"]) == {"A"}


def test_no_signals_gives_an_empty_table():
    scores = score_accounts(payments(), signals([]), NO_AI, NO_CHECKS)
    assert scores.empty and list(scores.columns) == SCORE_COLUMNS


def test_weights_ai_columns_and_high_cut_off_can_be_changed():
    # Families 100 and 60 (average 80); XGBoost top 0.1% -> AI part 100, Isolation Forest top 1% -> 50
    sig = signals([("A", at(10, days=20), "flow", 100), ("A", at(11, days=20), "group", 60)])
    ai = pd.DataFrame([("A", at(10, days=20), 99.9, 99.0)], columns=NO_AI.columns)
    txns = payments(last_day=20)
    rules_only = score_accounts(txns, sig, ai, NO_CHECKS, family_weight=1.0, ai_weight=0.0)
    assert one(rules_only, "A", at(days=21))["score"] == 80.0
    forest_only = score_accounts(txns, sig, ai, NO_CHECKS, ai_columns=["iforest"])
    assert one(forest_only, "A", at(days=21))["score"] == 71.0  # 0.7 x 80 + 0.3 x 50
    strict = score_accounts(txns, sig, ai, NO_CHECKS, high_score=90)
    row = one(strict, "A", at(days=21))
    assert row["score"] == 78.5 and row["level"] == "Medium"  # High at the usual 70, not at 90
