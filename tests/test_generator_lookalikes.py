"""Tests for the 6 innocent look-alike scenarios in engine/generator/lookalikes.py."""
import datetime
from collections import Counter

import numpy as np

from engine.generator import lookalikes
from engine.schema import CASH_ACCOUNT, CHANNELS, LABEL_COLUMNS, UPI_LIMIT

START = datetime.datetime(2026, 10, 1)
DAYS = 60
END = START + datetime.timedelta(days=DAYS)
SCENARIOS = [
    "lookalike_payroll", "lookalike_popular_shop", "lookalike_chit_fund",
    "lookalike_family_loop", "lookalike_fundraiser", "lookalike_student_fees",
]


def fake_normal_accounts(n=300):
    """Make a small fake normal population: mostly individuals, some shops and companies."""
    types = ["company", "shop"] + ["individual"] * 8
    return [
        {"account_id": f"NA{k}", "type": types[k % 10], "opened_on": datetime.date(2020, 1, 1), "device_id": f"ND{k}"}
        for k in range(1, n + 1)
    ]


NORMAL = fake_normal_accounts()


def run(seed=7):
    """Build the look-alikes with a fixed seed."""
    return lookalikes.build(np.random.default_rng(seed), NORMAL, START, DAYS)


ACCOUNTS, TXNS, LABELS = run()
TXN_BY_ID = {t["txn_id"]: t for t in TXNS}


def case_rows(case_id):
    """Return (label rows, labelled txns) of one case."""
    rows = [r for r in LABELS if r["case_id"] == case_id]
    txns = list({r["txn_id"]: TXN_BY_ID[r["txn_id"]] for r in rows}.values())
    return rows, sorted(txns, key=lambda t: t["timestamp"])


def core_account(rows):
    """The core account of a case is the one with the most label rows (company, shop, organiser...)."""
    return Counter(r["account_id"] for r in rows).most_common(1)[0][0]


def cases_of(scenario):
    """All case_ids of one scenario."""
    return sorted({r["case_id"] for r in LABELS if r["scenario"] == scenario})


# ---------- general contract ----------

def test_same_seed_same_output():
    assert run(7) == run(7)
    assert run(7) != run(8)


def test_six_cases_per_scenario():
    assert sorted({r["scenario"] for r in LABELS}) == sorted(SCENARIOS)
    for scenario in SCENARIOS:
        assert cases_of(scenario) == [f"{scenario}_{k:02d}" for k in range(1, 7)]


def test_txn_fields_valid():
    for t in TXNS:
        assert START <= t["timestamp"] < END
        assert t["amount"] > 0 and t["amount"] == round(t["amount"], 2)
        assert t["channel"] in CHANNELS
        assert not (t["channel"] == "UPI" and t["amount"] > UPI_LIMIT)
        assert t["from_account"] != t["to_account"]


def test_ids_unique_and_prefixed():
    assert len({a["account_id"] for a in ACCOUNTS}) == len(ACCOUNTS)
    assert len({t["txn_id"] for t in TXNS}) == len(TXNS)
    assert all(a["account_id"].startswith("LA") and a["device_id"].startswith("LD") for a in ACCOUNTS)
    assert all(t["txn_id"].startswith("LT") for t in TXNS)


def test_cash_rows_and_devices():
    owners = {a["account_id"]: a for a in ACCOUNTS + NORMAL}
    for t in TXNS:
        if t["channel"] == "ATM":
            assert t["to_account"] == CASH_ACCOUNT and t["device_id"] == ""
        elif t["channel"] == "CASH":
            assert t["from_account"] == CASH_ACCOUNT and t["device_id"] == ""
        else:
            # Bank payment: both sides are real accounts, device is the sender's own
            assert t["from_account"] in owners and t["to_account"] in owners
            assert t["device_id"] == owners[t["from_account"]]["device_id"]


def test_no_activity_before_account_opens():
    opened = {a["account_id"]: a["opened_on"] for a in ACCOUNTS}
    for t in TXNS:
        for acc in (t["from_account"], t["to_account"]):
            if acc in opened:
                assert t["timestamp"].date() >= opened[acc]


def test_labels_match_txns():
    for r in LABELS:
        assert list(r) == LABEL_COLUMNS
        assert r["role"] == "innocent"
        t = TXN_BY_ID[r["txn_id"]]
        assert r["account_id"] in (t["from_account"], t["to_account"])


def test_core_accounts_also_have_everyday_activity():
    labelled = {r["txn_id"] for r in LABELS}
    for scenario in SCENARIOS:
        if scenario == "lookalike_family_loop":
            continue  # family members come from the normal population, which has its own activity
        for case_id in cases_of(scenario):
            core = core_account(case_rows(case_id)[0])
            extra = [t for t in TXNS if t["txn_id"] not in labelled and core in (t["from_account"], t["to_account"])]
            assert len(extra) >= lookalikes.EVERYDAY_PAYMENTS


# ---------- shape tests: each look-alike resembles its fraud pattern ----------

def test_payroll_pays_many_employees_same_day():
    for case_id in cases_of("lookalike_payroll"):
        rows, txns = case_rows(case_id)
        company = core_account(rows)
        per_day = Counter(t["timestamp"].date() for t in txns if t["from_account"] == company)
        # Two monthly pay days, each with many employees
        big_days = [d for d, n in per_day.items() if n >= lookalikes.PAYROLL_EMPLOYEES[0]]
        assert len(big_days) == DAYS // 30


def test_popular_shop_has_many_customers_and_cash():
    for case_id in cases_of("lookalike_popular_shop"):
        rows, txns = case_rows(case_id)
        shop = core_account(rows)
        senders = {t["from_account"] for t in txns if t["to_account"] == shop and t["channel"] != "CASH"}
        assert len(senders) >= 30
        assert any(t["channel"] == "CASH" and t["to_account"] == shop for t in txns)
        assert any(t["from_account"] == shop for t in txns)  # supplier payments


def test_chit_fund_gathers_then_pays_pot_to_a_member():
    for case_id in cases_of("lookalike_chit_fund"):
        rows, txns = case_rows(case_id)
        organiser = core_account(rows)
        inflow = [t for t in txns if t["to_account"] == organiser]
        payouts = [t for t in txns if t["from_account"] == organiser]
        members = {t["from_account"] for t in inflow}
        assert len(members) >= lookalikes.CHIT_MEMBERS[0]
        assert len({t["amount"] for t in inflow}) == 1  # everyone pays the same fixed amount
        assert len(payouts) == DAYS // 30
        for p in payouts:
            assert p["to_account"] in members
            assert p["amount"] >= 0.9 * len(members) * inflow[0]["amount"]


def test_family_money_goes_round_and_returns_slowly():
    for case_id in cases_of("lookalike_family_loop"):
        _, txns = case_rows(case_id)
        next_member = {t["from_account"]: t["to_account"] for t in txns}
        # Following the money from any member must come back to that member
        for member in next_member:
            seen, acc = set(), next_member[member]
            while acc != member and acc not in seen:
                seen.add(acc)
                acc = next_member[acc]
            assert acc == member
        # Slow: money starting at the first member returns after more than 72 hours
        first = txns[0]
        back = [t for t in txns if t["to_account"] == first["from_account"] and t["timestamp"] > first["timestamp"]]
        assert back and back[0]["timestamp"] - first["timestamp"] > datetime.timedelta(hours=72)


def test_fundraiser_burst_then_one_big_payout():
    for case_id in cases_of("lookalike_fundraiser"):
        rows, txns = case_rows(case_id)
        fund = core_account(rows)
        inflow = [t for t in txns if t["to_account"] == fund]
        outflow = [t for t in txns if t["from_account"] == fund]
        assert len({t["from_account"] for t in inflow}) >= lookalikes.FUND_DONORS[0]
        span = max(t["timestamp"] for t in inflow) - min(t["timestamp"] for t in inflow)
        assert span <= datetime.timedelta(days=lookalikes.FUND_BURST_DAYS)
        assert len(outflow) == 1
        assert outflow[0]["amount"] >= 0.8 * sum(t["amount"] for t in inflow)
        assert outflow[0]["timestamp"] > max(t["timestamp"] for t in inflow)


def test_student_new_account_passes_fee_through_quickly():
    opened = {a["account_id"]: a["opened_on"] for a in ACCOUNTS}
    for case_id in cases_of("lookalike_student_fees"):
        rows, txns = case_rows(case_id)
        student = core_account(rows)
        inflow = [t for t in txns if t["to_account"] == student]
        fee = [t for t in txns if t["from_account"] == student]
        assert len(inflow) >= 2 and len(fee) == 1
        assert fee[0]["amount"] >= 0.9 * sum(t["amount"] for t in inflow)
        assert fee[0]["timestamp"] - inflow[-1]["timestamp"] <= datetime.timedelta(hours=24)
        assert (fee[0]["timestamp"].date() - opened[student]).days < 30


def test_one_shared_hospital_and_college_with_everyday_activity():
    """All fundraisers pay the same hospital and all students the same college, and both have other activity."""
    for scenario in ("lookalike_fundraiser", "lookalike_student_fees"):
        payees = set()
        for case_id in cases_of(scenario):
            rows, txns = case_rows(case_id)
            core = core_account(rows)
            payees |= {t["to_account"] for t in txns if t["from_account"] == core}
        assert len(payees) == 1
        place = payees.pop()
        # Everyday payments go out from the hospital / college too
        assert any(t["from_account"] == place for t in TXNS)
