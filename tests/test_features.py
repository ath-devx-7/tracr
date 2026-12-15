"""Tests for engine/features.py: hourly per-account measurements and peer ranks."""
import math

import pandas as pd

from engine.features import measure
from engine.schema import ACCOUNT_COLUMNS, CASH_ACCOUNT, OPENING_LOT, TXN_COLUMNS

FLOW_COLUMNS = ["account_id", "in_txn_id", "out_txn_id", "amount", "in_time", "out_time"]
DAY = "2026-03-10"


def make_accounts(types):
    """Build accounts from {account_id: type}, all opened on 1 Jan 2026."""
    rows = [(acc, kind, pd.Timestamp("2026-01-01")) for acc, kind in types.items()]
    return pd.DataFrame(rows, columns=ACCOUNT_COLUMNS)


def make_txns(rows):
    """Build parsed transactions from (txn_id, 'YYYY-MM-DD HH:MM[:SS]', from, to, amount) tuples."""
    txns = pd.DataFrame(rows, columns=["txn_id", "timestamp", "from_account", "to_account", "amount"])
    txns["timestamp"] = pd.to_datetime(txns["timestamp"])
    txns["amount"] = txns["amount"].astype(float)
    txns["channel"] = "UPI"
    txns["device_id"] = None
    return txns[TXN_COLUMNS]


def make_flows(rows):
    """Build a FIFO flows table from (account, in_txn, out_txn, amount, in_time or None, out_time) tuples."""
    flows = pd.DataFrame(rows, columns=FLOW_COLUMNS)
    flows["amount"] = flows["amount"].astype(float)
    flows["in_time"] = pd.to_datetime(flows["in_time"])
    flows["out_time"] = pd.to_datetime(flows["out_time"])
    return flows


NO_FLOWS = make_flows([])
ACCOUNTS = make_accounts({"A": "individual", "B": "individual", "C": "individual", "D": "individual"})


def row(features, account, clock):
    """Return the single feature row of `account` at time DAY clock."""
    hit = features[(features["account_id"] == account) & (features["time"] == pd.Timestamp(f"{DAY} {clock}"))]
    assert len(hit) == 1, f"expected one row for {account} at {clock}, got {len(hit)}"
    return hit.iloc[0]


def test_columns_in_order():
    """Columns follow the agreed order: ids, then 9 measures per window, then peer ranks."""
    txns = make_txns([("T1", f"{DAY} 10:15", "A", "B", 100)])
    features = measure(txns, ACCOUNTS, NO_FLOWS)

    expected = ["account_id", "time", "type", "account_age_days"]
    for w in ["1h", "24h", "7d"]:
        expected += [f"{name}_{w}" for name in ["n_in", "n_out", "in_amount", "out_amount", "n_senders",
                                                "n_receivers", "new_contact_share", "pass_on_share",
                                                "hold_minutes"]]
    for w in ["1h", "24h", "7d"]:
        expected += [f"{name}_{w}_peer_rank" for name in ["n_senders", "n_receivers", "in_amount", "out_amount"]]
    assert list(features.columns) == expected


def test_rows_only_for_active_hours_at_end_of_hour():
    """One row per account per active clock hour, stamped at the hour's end and sorted by (time, account)."""
    txns = make_txns([
        ("T1", f"{DAY} 10:15", "A", "B", 100),
        ("T2", f"{DAY} 12:59", "A", "B", 100),
        ("T3", f"{DAY} 14:00", "A", "B", 100),  # exactly on the hour: belongs to 14:00-15:00
    ])
    features = measure(txns, ACCOUNTS, NO_FLOWS)

    clocks = [t.strftime("%H:%M") for t in features["time"]]
    assert list(zip(clocks, features["account_id"])) == [
        ("11:00", "A"), ("11:00", "B"), ("13:00", "A"), ("13:00", "B"), ("15:00", "A"), ("15:00", "B"),
    ]


def test_event_at_exactly_t_is_excluded_and_window_start_included():
    """A row at T counts events in [T - w, T): an event at T waits for the next row; one at T - w counts."""
    txns = make_txns([
        ("T1", f"{DAY} 10:00", "A", "B", 100),
        ("T2", f"{DAY} 11:00", "A", "B", 50),
    ])
    features = measure(txns, ACCOUNTS, NO_FLOWS)

    first = row(features, "A", "11:00")  # T1 at 10:00 = T - 1h is in; T2 at 11:00 = T is out
    assert (first["n_out_1h"], first["out_amount_1h"]) == (1, 100)
    second = row(features, "A", "12:00")  # T1 is now before T - 1h
    assert (second["n_out_1h"], second["out_amount_1h"]) == (1, 50)
    assert (second["n_out_24h"], second["out_amount_24h"]) == (2, 150)


def test_counts_amounts_and_distinct_counterparties():
    """Counts and amounts include CASH payments; distinct senders/receivers do not; CASH gets no row."""
    txns = make_txns([
        ("T0", "2026-03-08 09:00", "D", "A", 1000),  # 2 days earlier: in 7d, not in 24h
        ("T1", f"{DAY} 10:05", "B", "A", 100),
        ("T2", f"{DAY} 10:10", "B", "A", 50),
        ("T3", f"{DAY} 10:20", "C", "A", 30),
        ("T4", f"{DAY} 10:25", CASH_ACCOUNT, "A", 20),  # cash deposit
        ("T5", f"{DAY} 10:30", "A", "B", 40),
        ("T6", f"{DAY} 10:40", "A", CASH_ACCOUNT, 10),  # ATM withdrawal
    ])
    features = measure(txns, ACCOUNTS, NO_FLOWS)

    a = row(features, "A", "11:00")
    assert (a["n_in_1h"], a["in_amount_1h"], a["n_senders_1h"]) == (4, 200, 2)
    assert (a["n_out_1h"], a["out_amount_1h"], a["n_receivers_1h"]) == (2, 50, 1)
    assert (a["n_in_24h"], a["n_senders_24h"]) == (4, 2)
    assert (a["n_in_7d"], a["in_amount_7d"], a["n_senders_7d"]) == (5, 1200, 3)
    assert CASH_ACCOUNT not in set(features["account_id"])


def test_new_contact_share():
    """Share of non-CASH payments whose counterparty never dealt with the account before (either direction)."""
    txns = make_txns([
        ("T0", "2026-03-09 12:00", "B", "A", 100),  # A first meets B (inside the 24h window)
        ("T1", f"{DAY} 10:05", "A", "B", 10),       # old contact (B paid A before)
        ("T2", f"{DAY} 10:10", "A", "C", 10),       # new contact
        ("T3", f"{DAY} 10:20", "C", "A", 10),       # old now (A paid C at 10:10)
        ("T4", f"{DAY} 10:30", CASH_ACCOUNT, "A", 10),  # CASH: not counted at all
        ("T5", f"{DAY} 10:40", CASH_ACCOUNT, "D", 10),  # D only has CASH
    ])
    features = measure(txns, ACCOUNTS, NO_FLOWS)

    assert math.isclose(row(features, "A", "11:00")["new_contact_share_1h"], 1 / 3)
    assert math.isclose(row(features, "A", "11:00")["new_contact_share_24h"], 2 / 4)  # T0 was new too
    assert math.isnan(row(features, "D", "11:00")["new_contact_share_1h"])


def test_pass_on_share_and_hold_minutes_from_flows():
    """Pass-on uses money that came in during the window and left before T; hold skips OPENING lots."""
    txns = make_txns([
        ("T1", f"{DAY} 10:00", "B", "A", 1000),
        ("T2", f"{DAY} 10:30", "A", "C", 600),
        ("T4", f"{DAY} 10:45", "A", "C", 500),  # paid from A's own opening funds
        ("T3", f"{DAY} 12:30", "A", "C", 400),
    ])
    flows = make_flows([
        ("A", "T1", "T2", 600, f"{DAY} 10:00", f"{DAY} 10:30"),
        ("A", OPENING_LOT, "T4", 500, None, f"{DAY} 10:45"),
        ("A", "T1", "T3", 400, f"{DAY} 10:00", f"{DAY} 12:30"),
    ])
    features = measure(txns, ACCOUNTS, flows)

    first = row(features, "A", "11:00")
    assert math.isclose(first["pass_on_share_1h"], 0.6)  # 600 of the 1000 left by 11:00
    assert math.isclose(first["hold_minutes_1h"], 30)    # only T1 -> T2; the OPENING lot is skipped

    later = row(features, "A", "13:00")
    assert math.isnan(later["pass_on_share_1h"])  # nothing came in between 12:00 and 13:00
    assert math.isclose(later["hold_minutes_1h"], 150)
    assert math.isclose(later["pass_on_share_24h"], 1.0)
    assert math.isclose(later["hold_minutes_24h"], (600 * 30 + 400 * 150) / 1000)

    assert math.isnan(row(features, "C", "11:00")["hold_minutes_1h"])  # C never sent money on


def test_small_amounts_stay_exact_after_a_huge_one():
    """IBM has payments up to 626 billion: a later Rs 0.10 must not be lost when running totals subtract."""
    txns = make_txns([
        ("T1", f"{DAY} 08:00", "C", "A", 626_035_501_453.45),
        ("T2", f"{DAY} 08:30", "A", "B", 626_035_501_453.45),
        ("T3", f"{DAY} 10:10", "C", "A", 0.10),
        ("T4", f"{DAY} 10:20", "A", "B", 0.10),
    ])
    flows = make_flows([
        ("A", "T1", "T2", 626_035_501_453.45, f"{DAY} 08:00", f"{DAY} 08:30"),
        ("A", "T3", "T4", 0.10, f"{DAY} 10:10", f"{DAY} 10:20"),
    ])
    later = row(measure(txns, ACCOUNTS, flows), "A", "11:00")
    assert later["in_amount_1h"] == 0.10
    assert later["pass_on_share_1h"] == 1.0
    assert later["hold_minutes_1h"] == 10.0


def test_account_age_days():
    """Account age is T minus opened_on, in (fractional) days."""
    txns = make_txns([("T1", "2026-01-10 11:30", "A", "B", 100)])
    features = measure(txns, ACCOUNTS, NO_FLOWS)

    assert features.loc[features["account_id"] == "A", "account_age_days"].item() == 9.5


def test_peer_rank_compares_within_type_only():
    """in_amount peer ranks are percentiles among rows of the same account type, not all rows."""
    accounts = make_accounts({"P1": "individual", "P2": "individual", "S1": "shop", "S2": "shop"})
    txns = make_txns([
        ("T1", f"{DAY} 10:05", "P1", "S1", 500),
        ("T2", f"{DAY} 10:10", "P2", "S2", 100),
    ])
    features = measure(txns, accounts, NO_FLOWS).set_index("account_id")

    ranks = features["in_amount_1h_peer_rank"]
    assert ranks["S1"] == 1.0
    assert ranks["S2"] == 0.5    # across all 4 rows it would be 0.75
    # P1 and P2 tie at 0 received; ties take the lowest rank, so a common value never looks "top"
    assert ranks["P1"] == 0.5
    assert ranks["P2"] == 0.5


def test_no_future_data():
    """Adding payments at or after T leaves every row with time <= T unchanged.

    Peer-rank columns are left out on purpose: they rank against the whole dataset by design.
    """
    base_txns = make_txns([
        ("T1", f"{DAY} 10:00", "B", "A", 1000),
        ("T2", f"{DAY} 10:30", "A", "C", 600),
        ("T3", f"{DAY} 12:30", "A", "C", 400),
    ])
    base_flows = make_flows([
        ("A", "T1", "T2", 600, f"{DAY} 10:00", f"{DAY} 10:30"),
        ("A", "T1", "T3", 400, f"{DAY} 10:00", f"{DAY} 12:30"),
    ])
    later_txns = make_txns([
        ("T5", f"{DAY} 13:00", "B", "A", 300),  # exactly at the cut-off
        ("T6", f"{DAY} 13:40", "A", "D", 300),
        ("T7", f"{DAY} 14:10", "D", "C", 50),
    ])
    later_flows = make_flows([("A", "T5", "T6", 300, f"{DAY} 13:00", f"{DAY} 13:40")])
    cutoff = pd.Timestamp(f"{DAY} 13:00")

    before = measure(base_txns, ACCOUNTS, base_flows)
    after = measure(pd.concat([base_txns, later_txns]), ACCOUNTS, pd.concat([base_flows, later_flows]))

    keep = [col for col in before.columns if not col.endswith("_peer_rank")]
    after_past = after[after["time"] <= cutoff].reset_index(drop=True)
    pd.testing.assert_frame_equal(before[keep], after_past[keep])


def test_worked_example(worked_example):
    """In the worked example, M1's 11:00 row sees all 3 victims and Rs 1,42,500 received."""
    accounts, txns = worked_example
    features = measure(txns, accounts, NO_FLOWS)

    m1 = features[(features["account_id"] == "M1") & (features["time"] == pd.Timestamp("2026-10-15 11:00"))]
    assert m1["n_senders_1h"].item() == 3
    assert m1["in_amount_1h"].item() == 142_500
