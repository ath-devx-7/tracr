"""Tests for engine/detectors/flow.py on tiny hand-made payments, FIFO flows and features."""
import pandas as pd

from engine.detectors.flow import chain_hit, detect, find_chains
from engine.detectors.group import COMMUNITY_COLUMNS, find_communities
from engine.schema import ACCOUNT_COLUMNS, CASH_ACCOUNT, OPENING_LOT, SIGNAL_COLUMNS, TXN_COLUMNS
from engine.tracing import FLOW_COLUMNS, trace

DAY0 = pd.Timestamp("2026-10-15 00:00")  # data start in every test

# Hand-computed FIFO flows for the worked example: (account, in_txn_id, out_txn_id, amount)
WORKED_FLOWS = [
    ("V1", OPENING_LOT, "W1", 49_000), ("V2", OPENING_LOT, "W2", 45_000), ("V3", OPENING_LOT, "W3", 48_500),
    ("M1", "W1", "W4", 49_000), ("M1", "W2", "W4", 21_000), ("M1", "W2", "W5", 24_000), ("M1", "W3", "W5", 44_000),
    ("M2", "W4", "W6", 68_500), ("M3", "W5", "W7", 66_500),
    ("M4", "W6", "W8", 68_500), ("M4", "W7", "W8", 63_500),
]
WORKED_LEVELS = [{"V1", "V2", "V3"}, {"M1"}, {"M2", "M3"}, {"M4"}, {"X"}]


def at(hours=0, minutes=0, days=0):
    """A timestamp this far after the data start."""
    return DAY0 + pd.Timedelta(days=days, hours=hours, minutes=minutes)


def make_txns(rows):
    """Transactions DataFrame from (txn_id, timestamp, from, to, amount, channel) tuples."""
    return pd.DataFrame([(tid, ts, src, dst, float(amt), ch, "D1") for tid, ts, src, dst, amt, ch in rows],
                        columns=TXN_COLUMNS)


def make_flows(txns, rows):
    """Flows DataFrame from (account, in_txn_id, out_txn_id, amount); times come from the payments."""
    times = txns.set_index("txn_id")["timestamp"]
    return pd.DataFrame([(acc, tin, tout, float(amt), times.get(tin, pd.NaT), times[tout])
                         for acc, tin, tout, amt in rows], columns=FLOW_COLUMNS)


def feature_row(account_id, time, in_24h=0.0, in_7d=None, out_7d=0.0, passed_7d=None):
    """One features row with only the columns flow checks read (7-day inflow defaults to the 24h one).

    pass_on_share_24h is only a quick filter in flow checks, so 1.0 (never filters) is fine here.
    passed_7d is the traced share of the 7-day inflow that already left; by default out / in, at most 1.
    """
    in_7d = float(in_24h if in_7d is None else in_7d)
    if passed_7d is None:
        passed_7d = min(out_7d / in_7d, 1.0) if in_7d else 0.0
    return {"account_id": account_id, "time": time, "type": "individual", "in_amount_24h": float(in_24h),
            "in_amount_7d": in_7d, "out_amount_7d": float(out_7d), "pass_on_share_24h": 1.0,
            "pass_on_share_7d": float(passed_7d)}


def run(feature_rows, txns, flow_rows, communities=None):
    """Run detect on hand-made features, payments and flows (no communities unless given)."""
    ids = (set(txns["from_account"]) | set(txns["to_account"])) - {CASH_ACCOUNT}
    accounts = pd.DataFrame([(a, "individual", pd.Timestamp("2020-01-01")) for a in sorted(ids)],
                            columns=ACCOUNT_COLUMNS)
    if communities is None:
        communities = pd.DataFrame(columns=COMMUNITY_COLUMNS)
    return detect(pd.DataFrame(feature_rows), txns, make_flows(txns, flow_rows), accounts, communities)


def flagged(result, signal):
    """Set of accounts with the given signal."""
    return set(result.loc[result["signal"] == signal, "account_id"])


def line(amounts, gaps_hours):
    """Payments P1..Pn along A -> B -> C -> ...; amounts[k] leaves after gaps_hours[k-1] hours. Returns (txns, flows)."""
    names = "ABCDEFG"
    time, rows = at(hours=10), []
    for k, amount in enumerate(amounts):
        if k:
            time += pd.Timedelta(hours=gaps_hours[k - 1])
        rows.append((f"P{k + 1}", time, names[k], names[k + 1], amount, "UPI"))
    txns = make_txns(rows)
    # FIFO: each account passes on part of the single payment it got; the first one pays from its own funds
    flow_rows = [("A", OPENING_LOT, "P1", amounts[0])]
    flow_rows += [(names[k], f"P{k}", f"P{k + 1}", amounts[k]) for k in range(1, len(amounts))]
    return txns, make_flows(txns, flow_rows)


# ---------- find_chains ----------

def test_worked_example_gives_one_four_hop_chain(worked_example):
    _, txns = worked_example
    chains = find_chains(txns, make_flows(txns, WORKED_FLOWS))
    assert len(chains) == 1
    chain = chains[0]
    assert chain["levels"] == WORKED_LEVELS
    assert chain["hops"] == 4
    assert sorted(chain["txn_ids"]) == [f"W{k}" for k in range(1, 9)]
    assert chain["source_amount"] == 142_500
    assert round(chain["traced_share"], 3) == 0.926  # 1,32,000 of 1,42,500: "about 93%"
    assert chain["start"] == pd.Timestamp("2026-10-15 10:02")
    assert chain["end"] == pd.Timestamp("2026-10-15 10:30")
    assert chain["accounts"] == {"V1", "V2", "V3", "M1", "M2", "M3", "M4", "X"}


def test_worked_example_with_real_tracing(worked_example):
    _, txns = worked_example
    chains = find_chains(txns, trace(txns))
    assert len(chains) == 1
    assert chains[0]["levels"] == WORKED_LEVELS
    assert chains[0]["hops"] == 4
    assert round(chains[0]["traced_share"], 3) == 0.926


def test_chain_breaks_when_under_70_percent_continues():
    # C gets 1,00,000 but passes on only 60,000 (60%), so the chain stops after 2 hops
    assert find_chains(*line([100_000, 100_000, 60_000, 60_000], [1, 1, 1])) == []
    chains = find_chains(*line([100_000, 100_000, 80_000, 80_000], [1, 1, 1]))  # 80% continues
    assert len(chains) == 1
    assert chains[0]["hops"] == 4
    assert chains[0]["traced_share"] == 0.8


def test_chain_breaks_when_gap_over_24_hours():
    assert find_chains(*line([100_000, 95_000, 90_000], [25, 1])) == []
    chains = find_chains(*line([100_000, 95_000, 90_000], [2, 1]))
    assert len(chains) == 1
    assert chains[0]["levels"] == [{"A"}, {"B"}, {"C"}, {"D"}]


def test_chain_ignores_money_under_10000():
    assert find_chains(*line([9_000, 8_800, 8_500], [1, 1])) == []


# ---------- detect: worked example ----------

def worked_features():
    """Snapshots at 11:00 (end of the 10:00 hour) for every account in the worked example."""
    time = at(hours=11)
    rows = [feature_row(v, time, out_7d=amt) for v, amt in [("V1", 49_000), ("V2", 45_000), ("V3", 48_500)]]
    rows += [feature_row("M1", time, 142_500, out_7d=138_000), feature_row("M2", time, 70_000, out_7d=68_500),
             feature_row("M3", time, 68_000, out_7d=66_500), feature_row("M4", time, 135_000, out_7d=132_000),
             feature_row("X", time, 132_000)]
    return rows


def test_worked_example_signals(worked_example):
    _, txns = worked_example
    result = run(worked_features(), txns, WORKED_FLOWS)
    assert flagged(result, "layering_chain") == {"M1", "M2", "M3", "M4", "X"}
    assert flagged(result, "pass_through") == {"M1", "M2", "M3", "M4"}
    # M4: UPI in, IMPS out, but the Rs 1,32,000 payment to X is above the UPI limit, so the switch was forced
    assert flagged(result, "channel_switch") == set()
    assert flagged(result, "nothing_stays") == {"M1", "M2", "M3", "M4"}
    assert not set(result["account_id"]) & {"V1", "V2", "V3"}  # sources may be victims: never flagged


def test_output_format(worked_example):
    _, txns = worked_example
    result = run(worked_features(), txns, WORKED_FLOWS)
    assert list(result.columns) == SIGNAL_COLUMNS
    assert set(result["family"]) == {"flow"}
    assert result["strength"].between(50, 100).all()
    times = txns.set_index("txn_id")["timestamp"]
    for row in result.itertuples():
        assert all(times[t] < row.time for t in row.evidence.split(","))
        assert "fraud" not in row.reason.lower() and "guilty" not in row.reason.lower()


def test_empty_input_keeps_columns(worked_example):
    _, txns = worked_example
    result = run(worked_features(), txns.iloc[:0], [])
    assert list(result.columns) == SIGNAL_COLUMNS and result.empty


def test_no_future_data(worked_example):
    _, txns = worked_example
    before = run(worked_features(), txns, WORKED_FLOWS)
    # Later: X passes the money on (a 5th hop) and a new sender funds M1, which then sends it to an ATM
    later = make_txns([("W9", at(hours=12, minutes=10), "X", "Y", 120_000, "IMPS"),
                       ("W10", at(hours=12, minutes=20), "V4", "M1", 200_000, "IMPS"),
                       ("W11", at(hours=12, minutes=40), "M1", CASH_ACCOUNT, 20_000, "ATM")])
    more_txns = pd.concat([txns, later], ignore_index=True)
    more_flows = WORKED_FLOWS + [("X", "W8", "W9", 120_000), ("V4", OPENING_LOT, "W10", 200_000),
                                 ("M1", "W10", "W11", 20_000)]
    more_features = worked_features() + [feature_row("X", at(hours=13), 132_000, out_7d=120_000),
                                         feature_row("M1", at(hours=13), 342_500, out_7d=158_000)]
    after = run(more_features, more_txns, more_flows)
    after = after[after["time"] <= at(hours=11)].reset_index(drop=True)
    pd.testing.assert_frame_equal(before.reset_index(drop=True), after)


# ---------- pass_through ----------

def one_hop(amount_in, amount_out, out_time, out_channel="UPI", in_time=None):
    """S pays M amount_in (UPI) at 10:00 (or in_time); M sends amount_out on at out_time. Returns (txns, flow rows)."""
    receiver = CASH_ACCOUNT if out_channel == "ATM" else "R"
    txns = make_txns([("P1", in_time or at(hours=10), "S", "M", amount_in, "UPI"),
                      ("P2", out_time, "M", receiver, amount_out, out_channel)])
    return txns, [("S", OPENING_LOT, "P1", amount_in), ("M", "P1", "P2", amount_out)]


def test_pass_through_fires_when_money_leaves_within_60_minutes():
    txns, flow_rows = one_hop(20_000, 19_000, at(hours=10, minutes=30))
    result = run([feature_row("M", at(hours=11), 20_000, out_7d=19_000)], txns, flow_rows)
    hit = result[result["signal"] == "pass_through"]
    assert list(hit["account_id"]) == ["M"]
    assert hit.iloc[0]["evidence"] == "P1,P2"
    assert hit.iloc[0]["strength"] == 100.0  # 95% passed on is the extreme


def test_pass_through_not_when_money_waits_over_60_minutes():
    txns, flow_rows = one_hop(20_000, 19_000, at(hours=11, minutes=1))
    result = run([feature_row("M", at(hours=12), 20_000, out_7d=19_000)], txns, flow_rows)
    assert flagged(result, "pass_through") == set()


def test_pass_through_ignores_inflow_under_10000():
    txns, flow_rows = one_hop(9_000, 8_800, at(hours=10, minutes=30))
    result = run([feature_row("M", at(hours=11), 9_000, out_7d=8_800)], txns, flow_rows)
    assert result.empty  # no flow check looks at under Rs 10,000


# ---------- channel_switch ----------

def test_channel_switch_fires_for_cash_out():
    txns, flow_rows = one_hop(20_000, 15_000, at(hours=10, minutes=20), out_channel="ATM")
    result = run([feature_row("M", at(hours=11), 20_000, out_7d=15_000)], txns, flow_rows)
    assert flagged(result, "channel_switch") == {"M"}


def test_channel_switch_fires_for_upi_in_imps_out():
    txns, flow_rows = one_hop(20_000, 15_000, at(hours=10, minutes=20), out_channel="IMPS")
    result = run([feature_row("M", at(hours=11), 20_000, out_7d=15_000)], txns, flow_rows)
    assert flagged(result, "channel_switch") == {"M"}


def test_channel_switch_not_when_the_upi_limit_forced_it():
    # Family sends 60k + 55k by UPI; the 115k fee is above the UPI limit, so it has to go by IMPS
    txns = make_txns([("P1", at(hours=10), "S1", "M", 60_000, "UPI"), ("P2", at(hours=10, minutes=5), "S2", "M", 55_000, "UPI"),
                      ("P3", at(hours=10, minutes=20), "M", "R", 115_000, "IMPS")])
    flow_rows = [("S1", OPENING_LOT, "P1", 60_000), ("S2", OPENING_LOT, "P2", 55_000),
                 ("M", "P1", "P3", 60_000), ("M", "P2", "P3", 55_000)]
    result = run([feature_row("M", at(hours=11), 115_000, out_7d=115_000)], txns, flow_rows)
    assert flagged(result, "channel_switch") == set()


def test_channel_switch_not_when_big_bank_money_leaves_by_upi():
    # A 3-lakh client payment can only arrive by IMPS/NEFT; paying five 50k salaries by UPI is normal
    rows = [("P0", at(hours=10), "S", "M", 300_000, "IMPS")]
    rows += [(f"Q{k}", at(hours=10, minutes=10 + k), "M", f"E{k}", 50_000, "UPI") for k in range(5)]
    flow_rows = [("S", OPENING_LOT, "P0", 300_000)] + [("M", "P0", f"Q{k}", 50_000) for k in range(5)]
    result = run([feature_row("M", at(hours=11), 300_000, out_7d=250_000)], make_txns(rows), flow_rows)
    assert flagged(result, "channel_switch") == set()


def test_cash_out_counts_even_after_a_big_payment():
    txns, flow_rows = one_hop(300_000, 290_000, at(hours=10, minutes=20), out_channel="ATM")
    txns.loc[0, "channel"] = "IMPS"
    result = run([feature_row("M", at(hours=11), 300_000, out_7d=290_000)], txns, flow_rows)
    assert flagged(result, "channel_switch") == {"M"}


def test_imps_to_neft_is_not_a_switch():
    # Both are plain bank transfers that work for any amount
    txns, flow_rows = one_hop(20_000, 19_000, at(hours=10, minutes=20), out_channel="NEFT")
    txns.loc[0, "channel"] = "IMPS"
    result = run([feature_row("M", at(hours=11), 20_000, out_7d=19_000)], txns, flow_rows)
    assert flagged(result, "channel_switch") == set()


def test_channel_switch_not_on_same_channel():
    txns, flow_rows = one_hop(20_000, 19_000, at(hours=10, minutes=20))
    result = run([feature_row("M", at(hours=11), 20_000, out_7d=19_000)], txns, flow_rows)
    assert flagged(result, "channel_switch") == set()


def test_channel_switch_ignores_inflow_under_10000():
    txns, flow_rows = one_hop(9_000, 8_000, at(hours=10, minutes=20), out_channel="ATM")
    result = run([feature_row("M", at(hours=11), 9_000, out_7d=8_000)], txns, flow_rows)
    assert flagged(result, "channel_switch") == set()


# ---------- nothing_stays ----------

def test_nothing_stays_fires_for_slow_mule():
    # Held for 3 hours (beats the 60-minute rule) but 97.5% leaves and the balance stays tiny
    txns, flow_rows = one_hop(20_000, 19_500, at(hours=13))
    result = run([feature_row("M", at(hours=14), 20_000, out_7d=19_500)], txns, flow_rows)
    assert flagged(result, "nothing_stays") == {"M"}
    assert flagged(result, "pass_through") == set()


def test_nothing_stays_not_when_money_is_held_for_days():
    txns, flow_rows = one_hop(20_000, 19_500, at(days=6, hours=10))
    result = run([feature_row("M", at(days=6, hours=11), 20_000, out_7d=19_500)], txns, flow_rows)
    assert flagged(result, "nothing_stays") == set()


def test_nothing_stays_not_when_old_savings_pay_out():
    # A company sends out more than it got this week, but from older funds: this week's money is still there
    txns, flow_rows = one_hop(20_000, 19_500, at(hours=13))
    result = run([feature_row("M", at(hours=14), 20_000, out_7d=34_000, passed_7d=0.2)], txns, flow_rows)
    assert flagged(result, "nothing_stays") == set()


def test_nothing_stays_reason_uses_traced_share():
    txns, flow_rows = one_hop(20_000, 19_500, at(hours=13))
    result = run([feature_row("M", at(hours=14), 20_000, out_7d=19_500, passed_7d=0.975)], txns, flow_rows)
    reason = result.loc[result["signal"] == "nothing_stays", "reason"].iloc[0]
    assert "98% of Rs 20,000 received was traced leaving again" in reason


def test_nothing_stays_ignores_inflow_under_10000():
    txns, flow_rows = one_hop(9_000, 8_800, at(hours=13))
    result = run([feature_row("M", at(hours=14), 9_000, out_7d=8_800)], txns, flow_rows)
    assert flagged(result, "nothing_stays") == set()


# ---------- scatter_gather ----------

def scatter(n_middles=3, sent=30_000, gathered=28_000):
    """S pays n middles `sent` each from 10:00; middle k pays G `gathered` at 14:00 + k hours."""
    rows, flow_rows = [], []
    for k in range(1, n_middles + 1):
        rows.append((f"G{k}", at(hours=10, minutes=5 * k), "S", f"M{k}", sent, "UPI"))
        rows.append((f"H{k}", at(hours=13 + k), f"M{k}", "G", gathered, "UPI"))
        flow_rows += [("S", OPENING_LOT, f"G{k}", sent), (f"M{k}", f"G{k}", f"H{k}", gathered)]
    time = at(hours=14 + n_middles)  # after the last middle has paid G
    feats = [feature_row(acc, time) for acc in ["S", "G"] + [f"M{k}" for k in range(1, n_middles + 1)]]
    return feats, make_txns(rows), flow_rows


def test_scatter_gather_flags_middles_and_gatherer_not_source():
    result = run(*scatter())
    assert flagged(result, "scatter_gather") == {"M1", "M2", "M3", "G"}
    hit = result[(result["signal"] == "scatter_gather") & (result["account_id"] == "G")].iloc[0]
    assert hit["evidence"] == "G1,G2,G3,H1,H2,H3"


def test_scatter_gather_needs_three_middles():
    assert flagged(run(*scatter(n_middles=2)), "scatter_gather") == set()


def test_scatter_gather_needs_70_percent_gathered():
    assert flagged(run(*scatter(gathered=15_000)), "scatter_gather") == set()


def test_scatter_gather_ignores_under_10000():
    assert flagged(run(*scatter(sent=3_000, gathered=2_900)), "scatter_gather") == set()


# ---------- rows when a pattern completes, and the 7-day limit ----------

def layering_rows(result):
    """(account, time) pairs of layering_chain rows."""
    rows = result[result["signal"] == "layering_chain"]
    return set(zip(rows["account_id"], rows["time"]))


def test_chain_members_flagged_at_completion_hour_without_snapshots(worked_example):
    # Only X has a snapshot; every non-source member still gets a row at 11:00 (the chain ended at 10:30)
    _, txns = worked_example
    result = run([feature_row("X", at(hours=11), 132_000)], txns, WORKED_FLOWS)
    assert layering_rows(result) == {(acc, at(hours=11)) for acc in ["M1", "M2", "M3", "M4", "X"]}


def test_layering_only_for_chains_that_ended_in_last_7_days(worked_example):
    _, txns = worked_example
    feats = [feature_row("M1", at(days=7, hours=10)), feature_row("M1", at(days=7, hours=11))]
    rows = layering_rows(run(feats, txns, WORKED_FLOWS))
    assert ("M1", at(days=7, hours=10)) in rows  # chain ended 10:30, under 7 days before
    assert ("M1", at(days=7, hours=11)) not in rows  # over 7 days before


def test_scatter_gather_members_flagged_at_completion_hour_without_snapshots():
    _, txns, flow_rows = scatter()
    result = run([feature_row("S", at(hours=11))], txns, flow_rows)
    rows = result[result["signal"] == "scatter_gather"]
    # The last middle paid G at 16:00, so the pattern completed in the 16:00 hour
    assert set(zip(rows["account_id"], rows["time"])) == {(acc, at(hours=17)) for acc in ["M1", "M2", "M3", "G"]}


def test_no_duplicate_rows(worked_example):
    _, txns = worked_example
    result = run(worked_features(), txns, WORKED_FLOWS)
    assert not result.duplicated(["account_id", "time", "signal"]).any()
    assert not run(*scatter()).duplicated(["account_id", "time", "signal"]).any()


# ---------- money_loop ----------

def loop(names, amounts, gaps_hours):
    """Payments L1..Ln round names[0] -> names[1] -> ... -> names[0], from 10:00 on day 0.

    Each account passes on part of the one payment it got; the first pays from its own funds. Returns (txns, flow rows).
    """
    time, rows = at(hours=10), []
    for k, amount in enumerate(amounts):
        if k:
            time += pd.Timedelta(hours=gaps_hours[k - 1])
        rows.append((f"L{k + 1}", time, names[k], names[(k + 1) % len(names)], amount, "IMPS"))
    flow_rows = [(names[0], OPENING_LOT, "L1", amounts[0])]
    flow_rows += [(names[k], f"L{k}", f"L{k + 1}", amounts[k]) for k in range(1, len(amounts))]
    return make_txns(rows), flow_rows


def community(names, midnights=(at(days=1),)):
    """Communities table: one group holding these accounts at each given midnight."""
    return pd.DataFrame([(m, 0, acc) for m in midnights for acc in names], columns=COMMUNITY_COLUMNS)


def loop_rows(result):
    """(account, time) pairs of money_loop rows."""
    rows = result[result["signal"] == "money_loop"]
    return set(zip(rows["account_id"], rows["time"]))


SOMEONE = [feature_row("Z", at(hours=9))]  # flow checks need a features table; Z takes no part


def test_money_loop_flags_every_member_at_midnight():
    txns, flow_rows = loop("ABC", [100_000, 95_000, 90_250], [2, 2])
    result = run(SOMEONE, txns, flow_rows, community("ABC"))
    assert loop_rows(result) == {(acc, at(days=1)) for acc in "ABC"}
    hit = result[result["signal"] == "money_loop"].iloc[0]
    assert hit["family"] == "flow"
    assert hit["evidence"] == "L1,L2,L3"
    assert hit["strength"] == 94.7  # 90.25% came back: 50 + 50 x (0.9025 - 0.5) / (0.95 - 0.5)


def test_money_loop_needs_one_community():
    txns, flow_rows = loop("ABC", [100_000, 95_000, 90_250], [2, 2])
    assert loop_rows(run(SOMEONE, txns, flow_rows)) == set()
    assert loop_rows(run(SOMEONE, txns, flow_rows, community("AB"))) == set()


def test_money_loop_needs_50_percent_back():
    txns, flow_rows = loop("ABC", [100_000, 60_000, 40_000], [2, 2])  # 60% x 67% = 40% comes back
    assert loop_rows(run(SOMEONE, txns, flow_rows, community("ABC"))) == set()


def test_money_loop_within_72_hours():
    amounts = [100_000, 95_000, 90_000, 85_000, 80_000]
    txns, flow_rows = loop("ABCD", amounts[:4], [23, 23, 23])  # 69 hours
    assert {acc for acc, _ in loop_rows(run(SOMEONE, txns, flow_rows, community("ABCD", [at(days=4)])))} == set("ABCD")
    txns, flow_rows = loop("ABCDE", amounts, [20, 20, 20, 20])  # 80 hours
    assert loop_rows(run(SOMEONE, txns, flow_rows, community("ABCDE", [at(days=4)]))) == set()


def test_two_account_round_trip_is_not_a_loop():
    txns, flow_rows = loop("AB", [100_000, 95_000], [2])
    assert loop_rows(run(SOMEONE, txns, flow_rows, community("AB"))) == set()


def test_money_loop_shows_only_after_the_midnight_after_it_completes():
    txns, flow_rows = loop("ABC", [100_000, 95_000, 90_250], [10, 10])  # last payment at 06:00 on day 1
    result = run(SOMEONE, txns, flow_rows, community("ABC", [at(days=1), at(days=2)]))
    assert loop_rows(result) == {(acc, at(days=2)) for acc in "ABC"}


def test_money_loop_with_real_communities():
    txns, flow_rows = loop("ABC", [100_000, 95_000, 90_250], [2, 2])
    result = run(SOMEONE, txns, flow_rows, find_communities(txns))
    assert loop_rows(result) == {(acc, at(days=1)) for acc in "ABC"}


def test_worked_example_has_no_loop(worked_example):
    _, txns = worked_example
    assert loop_rows(run(worked_features(), txns, WORKED_FLOWS, find_communities(txns))) == set()


def test_chain_reason_over_100_percent_says_money_was_added():
    """When more traced money reaches the end than the sources sent, the reason says so instead of 'over 100%'."""
    t = pd.Timestamp("2026-10-15 10:00")
    chain = {"hops": 3, "start": t, "end": t, "source_amount": 50_000.0, "levels": [{"S"}, {"A"}, {"B"}, {"C"}],
             "txn_ids": ["P1"]}
    times = pd.Series({"P1": t})
    over = chain_hit({"account_id": "A", "time": t}, {**chain, "traced_share": 1.72}, times)["reason"]
    assert "Rs 86,000 reached the last account, more than the Rs 50,000 sent by 1 source account(s)" in over
    assert "172%" not in over
    under = chain_hit({"account_id": "A", "time": t}, {**chain, "traced_share": 0.93}, times)["reason"]
    assert "93% of Rs 50,000 from 1 source account(s) traced to the last account" in under
