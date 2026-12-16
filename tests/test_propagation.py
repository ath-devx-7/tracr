"""Tests for engine/propagation.py: damped personalised PageRank with its four safety rails."""
import pandas as pd

from engine.propagation import EXPOSURE_COLUMNS, propagate
from engine.schema import TXN_COLUMNS
from engine.scoring import SCORE_COLUMNS

DAY0 = pd.Timestamp("2026-10-15 00:00")
M1 = DAY0 + pd.Timedelta(days=1)


def at(hours=0, days=0):
    """A timestamp this far after DAY0."""
    return DAY0 + pd.Timedelta(days=days, hours=hours)


def make_txns(rows):
    """Transactions from (timestamp, from, to, amount) tuples."""
    return pd.DataFrame([(f"T{k}", ts, src, dst, float(amt), "UPI", "") for k, (ts, src, dst, amt) in enumerate(rows)],
                        columns=TXN_COLUMNS)


def scores(rows, level="High"):
    """Score rows from (account, midnight, score, families) tuples, all at one level."""
    return pd.DataFrame([(acc, m, 0.0, 0.0, 0.0, 0.0, 0.0, float(s), fams, False, level) for acc, m, s, fams in rows],
                        columns=SCORE_COLUMNS)


def exposure_of(result, midnight=M1):
    """Map account -> exposure at `midnight`."""
    rows = result[result["midnight"] == midnight]
    return dict(zip(rows["account_id"], rows["exposure"]))


CHAIN = [(at(10), "S", "A", 50_000), (at(11), "A", "B", 50_000), (at(12), "B", "C", 50_000)]


def test_exposure_gets_weaker_at_each_step():
    result = propagate(make_txns(CHAIN), scores([("S", M1, 80, 2)]))
    assert list(result.columns) == EXPOSURE_COLUMNS
    exposure = exposure_of(result)
    assert 0 < exposure["C"] < exposure["B"] < exposure["A"] < 100  # a share of the seed's own PageRank


def test_seeds_need_two_families():
    assert propagate(make_txns(CHAIN), scores([("S", M1, 80, 1)])).empty


def test_seeds_must_be_high():
    assert propagate(make_txns(CHAIN), scores([("S", M1, 65, 2)], level="Medium")).empty


def test_seeds_themselves_get_no_exposure_row():
    assert "S" not in exposure_of(propagate(make_txns(CHAIN), scores([("S", M1, 80, 2)])))


def test_hubs_pass_nothing_on():
    # S pays shop H, which 25 other people also pay: H is a hub, so H's customers are not exposed through it
    rows = [(at(10), "S", "H", 1_000), (at(10), "S", "A", 50_000)] + [(at(9), f"C{k}", "H", 500) for k in range(25)]
    exposure = exposure_of(propagate(make_txns(rows), scores([("S", M1, 80, 2)])))
    assert set(exposure) == {"A"}


def test_accounts_not_linked_to_a_seed_get_nothing():
    rows = CHAIN + [(at(10), "X", "Y", 50_000)]
    assert {"X", "Y"}.isdisjoint(exposure_of(propagate(make_txns(rows), scores([("S", M1, 80, 2)]))))


def test_only_the_7_days_before_midnight_and_no_future_data():
    later = CHAIN + [(at(10, days=1), "C", "D", 50_000), (at(10, days=8), "P", "Q", 1)]
    result = propagate(make_txns(later), scores([("S", M1, 80, 2), ("S", at(days=9), 80, 2)]))
    assert "D" not in exposure_of(result, M1)             # C paid D after the day-1 midnight
    assert exposure_of(result, at(days=9)) == {}          # the chain on day 0 is over 7 days before day 9
    before = propagate(make_txns(CHAIN), scores([("S", M1, 80, 2)]))
    pd.testing.assert_frame_equal(before, result[result["midnight"] == M1].reset_index(drop=True))


def test_no_seeds_gives_an_empty_table():
    result = propagate(make_txns(CHAIN), scores([]))
    assert result.empty and list(result.columns) == EXPOSURE_COLUMNS
