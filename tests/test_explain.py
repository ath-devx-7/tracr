"""Tests for engine/explain.py: innocent-explanation checks and their plain-English text."""
import pandas as pd

from engine.explain import CHECK_COLUMNS, check_text, innocent_checks
from engine.schema import TXN_COLUMNS

DAY0 = pd.Timestamp("2026-10-15 00:00")


def at(hours=0, days=0):
    """A timestamp this far after DAY0."""
    return DAY0 + pd.Timedelta(days=days, hours=hours)


def make_txns(rows):
    """Transactions from (timestamp, from, to, amount) tuples."""
    return pd.DataFrame([(f"T{k}", ts, src, dst, float(amt), "UPI", "") for k, (ts, src, dst, amt) in enumerate(rows)],
                        columns=TXN_COLUMNS)


def one(result, account, midnight):
    """The single checks row of `account` at `midnight`."""
    hit = result[(result["account_id"] == account) & (result["midnight"] == midnight)]
    assert len(hit) == 1
    return hit.iloc[0]


def test_known_contacts_share_by_money():
    # A first met K on day 0; on day 10 A gets 3,000 from K (known 10 days) and 1,000 from new contact N
    txns = make_txns([(at(10), "K", "A", 100), (at(10, days=10), "K", "A", 3_000), (at(11, days=10), "N", "A", 1_000)])
    row = one(innocent_checks(txns), "A", at(days=11))
    assert row["known_share"] == 0.75
    assert row["known_contacts"]


def test_new_contacts_do_not_count_as_known():
    txns = make_txns([(at(10), "K", "A", 100), (at(10, days=3), "K", "A", 3_000), (at(11, days=3), "N", "A", 9_000)])
    row = one(innocent_checks(txns), "A", at(days=4))
    assert row["known_share"] == 0.0  # K was first seen only 3 days earlier
    assert not row["known_contacts"]


def test_steady_history_counts_active_days_in_the_30_days_before_the_week():
    # A pays on days 0..19 (20 active days), then gets money on day 37
    rows = [(at(10, days=d), "A", "B", 10) for d in range(20)] + [(at(10, days=37), "C", "A", 5_000)]
    row = one(innocent_checks(make_txns(rows)), "A", at(days=38))
    # The week is days 31-37; the 30 days before it are days 1-30, with 19 active days (1..19)
    assert round(row["active_share"], 3) == round(19 / 30, 3)
    assert row["steady_history"]


def test_cash_rows_are_ignored():
    txns = make_txns([(at(10), "CASH", "A", 5_000), (at(11), "A", "CASH", 4_000)])
    assert "CASH" not in set(innocent_checks(txns)["account_id"])
    assert innocent_checks(txns).empty


def test_columns_and_no_future_data():
    txns = make_txns([(at(10), "K", "A", 100), (at(10, days=10), "K", "A", 3_000)])
    later = make_txns([(at(10), "K", "A", 100), (at(10, days=10), "K", "A", 3_000), (at(12, days=11), "N", "A", 50)])
    before, after = innocent_checks(txns), innocent_checks(later)
    assert list(before.columns) == CHECK_COLUMNS
    pd.testing.assert_frame_equal(before[before["midnight"] <= at(days=11)].reset_index(drop=True),
                                  after[after["midnight"] <= at(days=11)].reset_index(drop=True))


def test_check_text():
    row = pd.Series({"known_share": 0.62, "active_share": 0.1, "known_contacts": True, "steady_history": False})
    lines = check_text(row)
    assert len(lines) == 2
    assert lines[0].startswith("Known contacts: 62%") and "fits" in lines[0]
    assert lines[1].startswith("Steady history: 10%") and "does not fit" in lines[1]
