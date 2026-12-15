"""Tests for engine/detectors/group.py on tiny hand-made payments."""
import pandas as pd

from engine.detectors.group import COMMUNITY_COLUMNS, detect, find_communities
from engine.schema import ACCOUNT_COLUMNS, SIGNAL_COLUMNS, TXN_COLUMNS

DAY0 = pd.Timestamp("2026-10-15 00:00")  # data start in every test
OLD = pd.Timestamp("2020-01-01")         # opened long ago
NO_SIGNALS = pd.DataFrame(columns=SIGNAL_COLUMNS)


def at(hours=0, days=0):
    """A timestamp this far after the data start."""
    return DAY0 + pd.Timedelta(days=days, hours=hours)


def make_txns(rows):
    """Transactions from (timestamp, from, to, amount) or (timestamp, from, to, amount, device) tuples."""
    out = []
    for k, row in enumerate(rows, start=1):
        ts, src, dst, amount = row[:4]
        device = row[4] if len(row) == 5 else f"D_{src}"  # by default each account uses its own phone
        out.append((f"T{k}", ts, src, dst, float(amount), "UPI", device))
    return pd.DataFrame(out, columns=TXN_COLUMNS)


def make_accounts(txns, opened=None):
    """Individual accounts for everyone in txns; `opened` maps account -> opened_on (default: long ago)."""
    ids = sorted(set(txns["from_account"]) | set(txns["to_account"]))
    opened = opened or {}
    return pd.DataFrame([(a, "individual", opened.get(a, OLD)) for a in ids], columns=ACCOUNT_COLUMNS)


def triangle(names, day=0, amount=20_000):
    """Payments round a triangle of 3 accounts, twice, on `day` (a tight group)."""
    a, b, c = names
    return [(at(10 + k, day), src, dst, amount) for k, (src, dst) in enumerate([(a, b), (b, c), (c, a)] * 2)]


def groups_at(communities, midnight):
    """Set of frozensets: the communities found at this midnight."""
    rows = communities[communities["midnight"] == midnight]
    return {frozenset(g["account_id"]) for _, g in rows.groupby("community")}


def run(txns, accounts=None, signals=NO_SIGNALS):
    """Run find_communities and group detect on hand-made payments."""
    accounts = make_accounts(txns) if accounts is None else accounts
    return detect(txns, accounts, signals, find_communities(txns))


def rows_of(result, signal):
    """Set of (account, time) pairs for one signal."""
    rows = result[result["signal"] == signal]
    return set(zip(rows["account_id"], rows["time"]))


# ---------- find_communities ----------

def test_two_tight_groups_are_two_communities():
    txns = make_txns(triangle("ABC") + triangle("DEF") + [(at(15), "C", "D", 500)])  # one small link between them
    comms = find_communities(txns)
    assert list(comms.columns) == COMMUNITY_COLUMNS
    assert groups_at(comms, at(days=1)) == {frozenset("ABC"), frozenset("DEF")}


def test_pairs_are_not_communities():
    txns = make_txns([(at(10), "A", "B", 20_000), (at(11), "B", "A", 20_000)])
    assert find_communities(txns).empty


def test_hubs_are_removed_before_finding_communities():
    # 25 customers pay shop H; two triangles each include customers, so H would glue them together
    customers = [f"C{k}" for k in range(25)]
    rows = [(at(9), c, "H", 1_000) for c in customers] + triangle(["C0", "C1", "C2"]) + triangle(["C3", "C4", "C5"])
    groups = groups_at(find_communities(make_txns(rows)), at(days=1))
    assert all("H" not in g for g in groups)
    assert groups == {frozenset({"C0", "C1", "C2"}), frozenset({"C3", "C4", "C5"})}


def test_only_the_7_days_before_midnight_are_used():
    later = [(at(10, days=8), "P", "Q", 100)]  # a later payment, so midnights run up to day 9
    comms = find_communities(make_txns(triangle("ABC", day=0) + later))
    assert groups_at(comms, at(days=7)) == {frozenset("ABC")}  # payments on day 0 are under 7 days before
    assert groups_at(comms, at(days=8)) == set()                # now over 7 days before


def test_communities_use_no_future_data():
    txns = make_txns(triangle("ABC", day=0))
    later = make_txns(triangle("ABC", day=0) + triangle(["A", "B", "D"], day=1))
    before = find_communities(txns)
    after = find_communities(later)
    after = after[after["midnight"] <= at(days=1)].reset_index(drop=True)
    pd.testing.assert_frame_equal(before[before["midnight"] <= at(days=1)].reset_index(drop=True), after)


# ---------- community signal ----------

def test_suspicious_community_flags_every_member_at_midnight():
    txns = make_txns(triangle("ABC"))
    accounts = make_accounts(txns, {acc: at(days=-10) for acc in "ABC"})  # all under 30 days old
    signals = pd.DataFrame([("A", at(15), "flow", "pass_through", 80.0, "T1", "")], columns=SIGNAL_COLUMNS)
    result = run(txns, accounts, signals)
    hits = result[result["signal"] == "community"]
    assert rows_of(result, "community") == {(acc, at(days=1)) for acc in "ABC"}
    # 50% x 1/3 flagged + 30% x all money inside + 20% x all new = 66.7
    assert set(hits["strength"]) == {66.7}
    assert set(hits["family"]) == {"group"}
    assert hits.iloc[0]["evidence"] == "T1,T2,T3,T4,T5,T6"


def test_community_below_50_gives_no_signal():
    # Old accounts and nobody flagged: only the 30% for money inside, so 30
    assert rows_of(run(make_txns(triangle("ABC"))), "community") == set()


def test_flagged_counts_only_signals_up_to_midnight_and_within_7_days():
    txns = make_txns(triangle("ABC"))
    accounts = make_accounts(txns, {acc: at(days=-10) for acc in "ABC"})
    late = pd.DataFrame([("A", at(1, days=1), "flow", "pass_through", 80.0, "T1", "")], columns=SIGNAL_COLUMNS)
    hits = run(txns, accounts, late)
    # The signal comes after the day-1 midnight, so there only inside + new count: 30 + 20 = 50
    assert set(hits.loc[hits["time"] == at(days=1), "strength"]) == {50.0}


# ---------- shared device ----------

def test_shared_device_flags_both_accounts():
    txns = make_txns([(at(10), "A", "X", 5_000, "PHONE1"), (at(11), "B", "Y", 5_000, "PHONE1")])
    result = run(txns)
    assert rows_of(result, "shared_device") == {("A", at(days=1)), ("B", at(days=1))}
    assert set(result.loc[result["signal"] == "shared_device", "strength"]) == {50.0}


def test_device_shared_by_4_accounts_is_full_strength():
    txns = make_txns([(at(10 + k), acc, "X", 5_000, "PHONE1") for k, acc in enumerate("ABCD")])
    result = run(txns)
    assert set(result.loc[result["signal"] == "shared_device", "strength"]) == {100.0}


def test_own_device_and_old_sharing_do_not_count():
    txns = make_txns([(at(10), "A", "X", 5_000), (at(11), "B", "X", 5_000),  # own phones
                      (at(10, days=2), "C", "X", 5_000, "PHONE9"), (at(11, days=2), "D", "X", 5_000, "PHONE9"),
                      (at(10, days=10), "E", "X", 5_000)])  # a later payment, so midnights run up to day 11
    rows = rows_of(run(txns), "shared_device")
    assert {acc for acc, _ in rows} == {"C", "D"}
    assert ("C", at(days=9)) in rows       # sharing on day 2 is under 7 days before
    assert ("C", at(days=10)) not in rows  # over 7 days before


def test_cash_rows_without_device_are_ignored():
    txns = make_txns([(at(10), "A", "CASH", 5_000, ""), (at(11), "B", "CASH", 5_000, "")])
    assert rows_of(run(txns), "shared_device") == set()


# ---------- shared contacts ----------

def test_shared_contacts_with_full_overlap():
    txns = make_txns([(at(10), acc, c, 5_000) for acc in "AB" for c in "XYZ"])
    result = run(txns)
    hits = result[result["signal"] == "shared_contacts"]
    assert {acc for acc, _ in rows_of(result, "shared_contacts")} == {"A", "B"}
    assert set(hits["strength"]) == {100.0}


def test_shared_contacts_need_3_shared():
    txns = make_txns([(at(10), acc, c, 5_000) for acc in "AB" for c in "XY"])
    assert rows_of(run(txns), "shared_contacts") == set()


def test_shared_contacts_need_50_percent_overlap():
    # 3 shared (X, Y, Z) but A also has 4 others: 3 of 7 contacts in common is under 50%
    rows = [(at(10), acc, c, 5_000) for acc in "AB" for c in "XYZ"] + [(at(11), "A", c, 5_000) for c in "PQRS"]
    assert rows_of(run(make_txns(rows)), "shared_contacts") == set()


def test_shared_contacts_ignore_hubs():
    # A and B share X, Y and hub H (25 other people pay H), so only 2 non-hub contacts are shared
    rows = [(at(9), f"C{k}", "H", 1_000) for k in range(25)]
    rows += [(at(10), acc, c, 5_000) for acc in "AB" for c in "XYH"]
    assert rows_of(run(make_txns(rows)), "shared_contacts") == set()


# ---------- output ----------

def test_output_format_and_midnight_rows():
    txns = make_txns([(at(10), "A", "X", 5_000, "PHONE1"), (at(11), "B", "Y", 5_000, "PHONE1")])
    result = run(txns)
    assert list(result.columns) == SIGNAL_COLUMNS
    assert (result["time"] == result["time"].dt.normalize()).all()  # every row is at a midnight
    assert not result.duplicated(["account_id", "time", "signal"]).any()


def test_empty_input_keeps_columns():
    txns = make_txns([(at(10), "A", "X", 5_000)])
    result = detect(txns.iloc[:0], make_accounts(txns), NO_SIGNALS, pd.DataFrame(columns=COMMUNITY_COLUMNS))
    assert list(result.columns) == SIGNAL_COLUMNS and result.empty


def test_no_future_data():
    rows = triangle("ABC") + [(at(10), "A", "X", 5_000, "PHONE1"), (at(11), "B", "Y", 5_000, "PHONE1")]
    # Later: D joins the group and uses the same phone
    later = rows + triangle("ABD", day=1) + [(at(12, days=1), "D", "Z", 5_000, "PHONE1")]
    accounts = make_accounts(make_txns(later), {acc: at(days=-10) for acc in "ABCD"})
    before = run(make_txns(rows), accounts)
    after = run(make_txns(later), accounts)
    after = after[after["time"] <= at(days=1)].reset_index(drop=True)
    pd.testing.assert_frame_equal(before[before["time"] <= at(days=1)].reset_index(drop=True), after)
