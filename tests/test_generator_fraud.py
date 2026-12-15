"""Tests for engine.generator.fraud (planted fraud cases) and the worked-example fixture."""
from collections import defaultdict
from datetime import date, datetime, timedelta

import numpy as np
import pytest

from engine.generator import fraud
from engine.schema import CASH_ACCOUNT, CHANNELS, UPI_LIMIT

START = datetime(2026, 10, 1)
DAYS = 60
SCENARIOS = ["mule_ring", "layering_chain", "money_loop", "scatter_gather", "dormant_wakeup", "slow_mule"]


def fake_normal_accounts(n=300):
    """A small stand-in for the normal population: mostly individuals, some shops and companies."""
    types = ["shop"] * 30 + ["company"] * 15 + ["individual"] * (n - 45)
    return [
        {"account_id": f"NA{k}", "type": kind, "opened_on": date(2020, 1, 1), "device_id": f"ND{k}"}
        for k, kind in enumerate(types, start=1)
    ]


@pytest.fixture(scope="module")
def planted():
    """Run the fraud builder once with a fixed seed."""
    return fraud.build(np.random.default_rng(7), fake_normal_accounts(), START, DAYS)


@pytest.fixture(scope="module")
def cases(planted):
    """Group the planted output by case: {case_id: (txns, {account_id: role})}."""
    _, txns, labels = planted
    by_id = {t["txn_id"]: t for t in txns}
    case_txns, case_roles = defaultdict(dict), defaultdict(dict)
    for row in labels:
        case_txns[row["case_id"]][row["txn_id"]] = by_id[row["txn_id"]]
        case_roles[row["case_id"]][row["account_id"]] = row["role"]
    return {c: (sorted(case_txns[c].values(), key=lambda t: t["timestamp"]), case_roles[c]) for c in case_txns}


def scenario_cases(cases, scenario):
    """All (txns, roles) pairs for one scenario."""
    return [value for case_id, value in cases.items() if case_id.startswith(scenario)]


def with_role(roles, role):
    """Account IDs that have the given role in a case."""
    return [acc for acc, r in roles.items() if r == role]


def flows(acc, txns):
    """Return (inflow txns, outflow txns) of one account."""
    return [t for t in txns if t["to_account"] == acc], [t for t in txns if t["from_account"] == acc]


def total(txns):
    """Sum of payment amounts."""
    return sum(t["amount"] for t in txns)


def share_passed_within(acc, txns, minutes):
    """FIFO: share of the account's inflow that leaves within `minutes` of arriving."""
    events = sorted((t["timestamp"], t["to_account"] == acc, t["amount"]) for t in txns if acc in (t["from_account"], t["to_account"]))
    queue, fast, total_in = [], 0.0, 0.0
    for ts, incoming, amount in events:
        if incoming:
            queue.append([ts, amount])
            total_in += amount
            continue
        # Outgoing money uses the oldest unspent inflow first
        while amount > 1e-9 and queue:
            take = min(amount, queue[0][1])
            if ts - queue[0][0] <= timedelta(minutes=minutes):
                fast += take
            queue[0][1] -= take
            amount -= take
            if queue[0][1] <= 1e-9:
                queue.pop(0)
    return fast / total_in


def average_balance(acc, txns, days=7):
    """Time-weighted average balance over `days` from the account's first payment, starting at 0."""
    events = sorted((t["timestamp"], t["amount"] if t["to_account"] == acc else -t["amount"]) for t in txns if acc in (t["from_account"], t["to_account"]))
    begin = events[0][0]
    end = begin + timedelta(days=days)
    balance, area, last = 0.0, 0.0, begin
    for ts, change in events:
        area += balance * (ts - last).total_seconds()
        balance += change
        last = ts
    area += balance * (end - last).total_seconds()
    return area / (end - begin).total_seconds()


# ---------- general rules ----------

def test_same_seed_same_output():
    """The same seed gives identical accounts, payments and labels."""
    first = fraud.build(np.random.default_rng(3), fake_normal_accounts(), START, DAYS)
    again = fraud.build(np.random.default_rng(3), fake_normal_accounts(), START, DAYS)
    assert first == again


def test_six_cases_per_scenario(planted):
    """Every scenario has exactly 6 cases, numbered _01 to _06."""
    _, _, labels = planted
    assert {row["scenario"] for row in labels} == set(SCENARIOS)
    for scenario in SCENARIOS:
        ids = {row["case_id"] for row in labels if row["scenario"] == scenario}
        assert ids == {f"{scenario}_{k:02d}" for k in range(1, 7)}


def test_accounts_follow_contract(planted):
    """New accounts have unique FA IDs, a valid type, a date and their own FD device."""
    accounts, _, _ = planted
    ids = [a["account_id"] for a in accounts]
    devices = [a["device_id"] for a in accounts]
    assert len(set(ids)) == len(ids) and all(i.startswith("FA") for i in ids)
    assert len(set(devices)) == len(devices) and all(d.startswith("FD") for d in devices)
    assert all(a["type"] in ("individual", "shop", "company") and isinstance(a["opened_on"], date) for a in accounts)


def test_txns_follow_contract(planted):
    """Times in window, positive rounded amounts, valid channels, no UPI above limit, correct cash rows."""
    accounts, txns, _ = planted
    known = {a["account_id"] for a in accounts} | {a["account_id"] for a in fake_normal_accounts()}
    opened = {a["account_id"]: a["opened_on"] for a in accounts + fake_normal_accounts()}
    assert len({t["txn_id"] for t in txns}) == len(txns)
    for t in txns:
        assert t["txn_id"].startswith("FT")
        assert START <= t["timestamp"] < START + timedelta(days=DAYS)
        assert t["amount"] > 0 and t["amount"] == round(t["amount"], 2)
        assert t["channel"] in CHANNELS
        assert not (t["channel"] == "UPI" and t["amount"] > UPI_LIMIT)
        assert t["from_account"] != t["to_account"]
        if t["channel"] == "ATM":
            assert t["to_account"] == CASH_ACCOUNT and t["device_id"] == ""
        elif t["channel"] == "CASH":
            assert t["from_account"] == CASH_ACCOUNT and t["device_id"] == ""
        else:
            assert CASH_ACCOUNT not in (t["from_account"], t["to_account"]) and t["device_id"]
        for acc in (t["from_account"], t["to_account"]):
            if acc != CASH_ACCOUNT:
                assert acc in known
                assert opened[acc] <= t["timestamp"].date()  # no payment before the account opened


def test_labels_point_at_real_payments(planted):
    """Every label's txn exists, and its account is that txn's sender or receiver; both sides are labelled."""
    _, txns, labels = planted
    by_id = {t["txn_id"]: t for t in txns}
    labelled = defaultdict(set)
    for row in labels:
        t = by_id[row["txn_id"]]
        assert row["account_id"] in (t["from_account"], t["to_account"])
        assert row["case_id"].startswith(row["scenario"]) and row["role"]
        labelled[row["txn_id"]].add(row["account_id"])
    for txn_id, sides in labelled.items():
        t = by_id[txn_id]
        assert sides == {t["from_account"], t["to_account"]} - {CASH_ACCOUNT}


# ---------- everyday activity of new fraud accounts ----------

def test_new_accounts_have_everyday_activity(cases, planted):
    """Non-dormant new accounts spend a little before their case (when there are 2+ days of room) and only
    act again 7+ days after it; everyday payments are small and unlabelled."""
    accounts, txns, labels = planted
    opened = {a["account_id"]: a["opened_on"] for a in accounts}
    labelled = {row["txn_id"] for row in labels}
    for case_txns, roles in cases.values():
        begin, end = case_txns[0]["timestamp"], case_txns[-1]["timestamp"]
        for acc, role in roles.items():
            if acc not in opened or role == "dormant":
                continue
            everyday = [t for t in txns if t["txn_id"] not in labelled and acc in (t["from_account"], t["to_account"])]
            assert all(t["amount"] <= 3_000 for t in everyday)
            before = [t for t in everyday if t["timestamp"] < begin]
            # Before the case only outgoing money, so no small lots sit ahead of the case money in the FIFO queue
            assert all(t["from_account"] == acc and t["timestamp"].date() < begin.date() for t in before)
            assert all(t["timestamp"] >= end + timedelta(days=7) for t in everyday if t not in before)
            room = (begin.date() - max(START.date(), opened[acc])).days
            if room >= 2:
                assert before


def test_dormant_accounts_stay_silent(cases, planted):
    """Dormant accounts get no everyday payments: nothing at all before their case."""
    _, txns, _ = planted
    for case_txns, roles in scenario_cases(cases, "dormant_wakeup"):
        acc = with_role(roles, "dormant")[0]
        assert all(t["timestamp"] >= case_txns[0]["timestamp"] for t in txns if acc in (t["from_account"], t["to_account"]))


# ---------- one threshold test per fraud type ----------

def test_mule_ring_rules(cases, planted):
    """3+ victims pay a collector by UPI; ring money passes on (80% within 60 min) on another channel;
    ring members share 1 or 2 devices; the collector is a new account."""
    accounts, _, _ = planted
    own_device = {a["account_id"]: a["device_id"] for a in accounts}
    opened = {a["account_id"]: a["opened_on"] for a in accounts}
    for txns, roles in scenario_cases(cases, "mule_ring"):
        collector = with_role(roles, "collector")[0]
        victim_txns = [t for t in txns if roles.get(t["from_account"]) == "victim"]
        assert len(victim_txns) >= 3 and all(t["to_account"] == collector and t["channel"] == "UPI" for t in victim_txns)
        members = [collector] + with_role(roles, "mule")
        shared = set()
        for acc in members:
            inflow, outflow = flows(acc, txns)
            assert share_passed_within(acc, txns, 60) >= 0.8
            in_channels = {t["channel"] for t in inflow}
            assert all(t["channel"] not in in_channels for t in outflow)  # channel switch
            shared |= {t["device_id"] for t in outflow if t["channel"] != "ATM"}
        assert 1 <= len(shared) <= 2
        assert not shared & {own_device[acc] for acc in members}
        assert (victim_txns[0]["timestamp"].date() - opened[collector]).days < 30


def test_layering_chain_rules(cases):
    """3 to 5 hops with a split and a merge; each middle account passes on 70%+ of its inflow, after it arrives."""
    for txns, roles in scenario_cases(cases, "layering_chain"):
        # Hop count = longest path from the source to the sink
        depth = {with_role(roles, "source")[0]: 0}
        for t in txns:  # txns are in time order, so senders are reached before they send
            depth[t["to_account"]] = max(depth.get(t["to_account"], 0), depth[t["from_account"]] + 1)
        assert 3 <= depth[with_role(roles, "sink")[0]] <= 5
        senders_of, receivers_of = defaultdict(set), defaultdict(set)
        for t in txns:
            senders_of[t["to_account"]].add(t["from_account"])
            receivers_of[t["from_account"]].add(t["to_account"])
        assert any(len(r) >= 2 for r in receivers_of.values())  # a split
        assert any(len(s) >= 2 for s in senders_of.values())  # a merge
        for acc in with_role(roles, "layer"):
            inflow, outflow = flows(acc, txns)
            assert total(outflow) >= 0.7 * total(inflow)
            assert min(t["timestamp"] for t in outflow) > max(t["timestamp"] for t in inflow)
        assert txns[-1]["timestamp"] - txns[0]["timestamp"] <= timedelta(hours=6)


def test_money_loop_rules(cases):
    """3 to 6 accounts pay in a time-ordered circle; 50%+ comes back to the start within 72 hours."""
    for txns, roles in scenario_cases(cases, "money_loop"):
        assert 3 <= len(roles) <= 6 and len(txns) == len(roles)
        for before, after in zip(txns, txns[1:]):
            assert before["to_account"] == after["from_account"] and before["timestamp"] < after["timestamp"]
        assert txns[-1]["to_account"] == txns[0]["from_account"]
        assert txns[-1]["amount"] >= 0.5 * txns[0]["amount"]
        assert txns[-1]["timestamp"] - txns[0]["timestamp"] <= timedelta(hours=72)


def test_scatter_gather_rules(cases):
    """S pays 3+ middles, each pays the same T within 48 hours of S's payment; T gets 70%+ of what S sent."""
    for txns, roles in scenario_cases(cases, "scatter_gather"):
        source, sink = with_role(roles, "source")[0], with_role(roles, "sink")[0]
        middles = with_role(roles, "middle")
        assert len(middles) >= 3
        for m in middles:
            inflow, outflow = flows(m, txns)
            assert [t["from_account"] for t in inflow] == [source] and [t["to_account"] for t in outflow] == [sink]
            assert timedelta(0) < outflow[0]["timestamp"] - inflow[0]["timestamp"] <= timedelta(hours=48)
        assert total(flows(sink, txns)[0]) >= 0.7 * total(flows(source, txns)[1])


def test_dormant_wakeup_rules(cases, planted):
    """An old account is silent for the first 45 days, then gets big inflow within 7 days and moves it on."""
    accounts, txns, _ = planted
    opened = {a["account_id"]: a["opened_on"] for a in accounts}
    for case_txns, roles in scenario_cases(cases, "dormant_wakeup"):
        acc = with_role(roles, "dormant")[0]
        all_txns = [t for t in txns if acc in (t["from_account"], t["to_account"])]
        times = [t["timestamp"] for t in all_txns]
        assert min(times) >= START + timedelta(days=45)
        assert max(times) - min(times) <= timedelta(days=7)
        assert (START.date() - opened[acc]).days >= 365
        inflow, outflow = flows(acc, all_txns)
        assert total(inflow) >= 100_000
        assert total(outflow) >= 0.8 * total(inflow)


def test_slow_mule_rules(cases):
    """Money is held over an hour, yet over 7 days 90%+ leaves and the average balance stays under 10% of inflow."""
    for txns, roles in scenario_cases(cases, "slow_mule"):
        acc = with_role(roles, "slow_mule")[0]
        inflow, outflow = flows(acc, txns)
        assert share_passed_within(acc, txns, 60) == 0
        assert max(t["timestamp"] for t in txns) - min(t["timestamp"] for t in txns) <= timedelta(days=7)
        assert total(outflow) >= 0.9 * total(inflow)
        assert average_balance(acc, txns) < 0.1 * total(inflow)


# ---------- worked example fixture ----------

def test_worked_example_fixture(worked_example):
    """The worked example has 8 payments between 10:02 and 10:30, and victims send Rs 1,42,500."""
    accounts, txns = worked_example
    assert len(accounts) == 8 and len(txns) == 8
    assert txns["timestamp"].min() == datetime(2026, 10, 15, 10, 2)
    assert txns["timestamp"].max() == datetime(2026, 10, 15, 10, 30)
    assert txns.loc[txns["from_account"].str.startswith("V"), "amount"].sum() == 142_500
