"""Tests for engine/detectors/volume.py on tiny hand-made features and payments."""
import pandas as pd

from engine.detectors.volume import detect
from engine.schema import ACCOUNT_COLUMNS, CASH_ACCOUNT, SIGNAL_COLUMNS, TXN_COLUMNS

DAY0 = pd.Timestamp("2026-10-01 00:00")  # data start in every test
WINDOWS = ["1h", "24h", "7d"]
MEASURES = ["n_in", "n_out", "in_amount", "out_amount", "n_senders", "n_receivers",
            "new_contact_share", "pass_on_share", "hold_minutes"]
RANKED = ["n_senders", "n_receivers", "in_amount", "out_amount"]


def at(days=0, hours=0, minutes=0):
    """A timestamp this far after the data start."""
    return DAY0 + pd.Timedelta(days=days, hours=hours, minutes=minutes)


def feature_row(account_id, time, type="individual", account_age_days=1000, **values):
    """One features row with every measure 0 except the given values."""
    row = {"account_id": account_id, "time": time, "type": type, "account_age_days": account_age_days}
    for w in WINDOWS:
        row.update({f"{m}_{w}": 0.0 for m in MEASURES})
        row.update({f"{m}_{w}_peer_rank": 0.0 for m in RANKED})
    row.update(values)
    return row


def make_features(rows):
    """Features DataFrame from feature_row dicts."""
    return pd.DataFrame(rows)


def make_txns(rows):
    """Transactions DataFrame from (txn_id, timestamp, from, to, amount, channel) tuples."""
    return pd.DataFrame([(*r, "D1") for r in rows], columns=TXN_COLUMNS)


def make_accounts(ids, opened_on=pd.Timestamp("2020-01-01"), type="individual"):
    """Accounts DataFrame, all with the same type and opening date."""
    return pd.DataFrame([(a, type, opened_on) for a in ids], columns=ACCOUNT_COLUMNS)


def run(features, txns, accounts=None):
    """Run detect on feature_row dicts, building accounts from every ID if none are given."""
    features = make_features(features)
    if accounts is None:
        ids = set(txns["from_account"]) | set(txns["to_account"]) | set(features["account_id"])
        accounts = make_accounts(sorted(ids - {CASH_ACCOUNT}))
    return detect(features, txns, accounts)


def signals_of(result, name):
    """Rows of one signal type."""
    return result[result["signal"] == name]


# ---------- fan-in / fan-out ----------

def fan_in_case(n_senders=4, rank=0.995):
    """M gets money from n_senders accounts in one hour; one older and one later payment too."""
    time = at(days=5, hours=11)
    rows = [("OLD", at(days=1), "S0", "M", 100.0, "UPI")]  # outside the 1h window
    rows += [(f"F{k}", at(days=5, hours=10, minutes=k), f"S{k}", "M", 100.0, "UPI") for k in range(1, n_senders + 1)]
    rows += [("LATE", at(days=5, hours=12), "S9", "M", 100.0, "UPI")]  # after time: never evidence
    feats = [feature_row("M", time, n_senders_1h=n_senders, n_senders_1h_peer_rank=rank)]
    return feats, make_txns(rows)


def test_fan_in_fires_with_window_evidence():
    feats, txns = fan_in_case()
    hits = signals_of(run(feats, txns), "fan_in")
    assert len(hits) == 1
    assert hits.iloc[0]["evidence"] == "F1,F2,F3,F4"
    assert "4 different senders in 1h" in hits.iloc[0]["reason"]


def test_fan_in_needs_three_senders_even_if_top_one_percent():
    feats, txns = fan_in_case(n_senders=2, rank=1.0)
    assert signals_of(run(feats, txns), "fan_in").empty


def test_fan_in_needs_top_one_percent():
    feats, txns = fan_in_case(n_senders=10, rank=0.98)
    assert signals_of(run(feats, txns), "fan_in").empty


def test_fan_out_fires_and_needs_three():
    time = at(days=2, hours=1)
    txns = make_txns([(f"O{k}", at(days=1, hours=k), "M", f"R{k}", 100.0, "UPI") for k in range(1, 4)])
    fires = [feature_row("M", time, n_receivers_24h=3, n_receivers_24h_peer_rank=0.999)]
    hits = signals_of(run(fires, txns), "fan_out")
    assert len(hits) == 1 and hits.iloc[0]["evidence"] == "O1,O2,O3"
    assert hits.iloc[0]["strength"] == 100.0
    too_few = [feature_row("M", time, n_receivers_24h=2, n_receivers_24h_peer_rank=0.999)]
    assert signals_of(run(too_few, txns), "fan_out").empty


# ---------- burst ----------

def burst_case(history_hours=2, per_hour=1, recent=5):
    """M has per_hour payments in each of history_hours earlier hours, then `recent` payments in the last hour."""
    rows = []
    for h in range(history_hours):
        rows += [(f"H{h}_{k}", at(days=1, hours=h, minutes=k), "P", "M", 50.0, "UPI") for k in range(per_hour)]
    rows += [(f"B{k}", at(days=3, hours=9, minutes=k), "M", f"R{k}", 50.0, "UPI") for k in range(recent)]
    feats = [feature_row("M", at(days=3, hours=10), n_out_1h=recent)]
    return feats, make_txns(rows)


def test_burst_fires_at_five_times_usual():
    feats, txns = burst_case()
    hits = signals_of(run(feats, txns), "burst")
    assert len(hits) == 1
    assert hits.iloc[0]["evidence"] == "B0,B1,B2,B3,B4"
    assert hits.iloc[0]["strength"] == 50.0


def test_burst_needs_five_times_usual():
    feats, txns = burst_case(per_hour=2)  # usual 2 per hour, 5 is only 2.5x
    assert signals_of(run(feats, txns), "burst").empty


def test_burst_needs_five_payments():
    feats, txns = burst_case(recent=4)
    assert signals_of(run(feats, txns), "burst").empty


def test_burst_skipped_without_history():
    feats, txns = burst_case(history_hours=0)
    assert signals_of(run(feats, txns), "burst").empty


# ---------- structuring ----------

def test_structuring_bank_boundaries():
    rows = [
        ("N1", at(days=1), "M", "X", 89_999.0, "UPI"),    # below the band
        ("N2", at(days=2), "M", "X", 90_000.0, "UPI"),    # counts
        ("N3", at(days=3), "M", "X", 99_999.0, "IMPS"),   # counts
        ("N4", at(days=4), "M", "X", 100_000.0, "IMPS"),  # at the limit: does not count
        ("N5", at(days=5), "M", "X", 95_000.0, "NEFT"),   # counts
    ]
    time = at(days=6)
    hits = signals_of(run([feature_row("M", time), feature_row("X", time)], make_txns(rows)), "structuring")
    assert list(hits["account_id"]) == ["M"]  # only the sender, not the receiver X
    assert hits.iloc[0]["evidence"] == "N2,N3,N5"


def test_structuring_needs_three_in_seven_days():
    rows = [
        ("N1", at(days=1), "M", "X", 92_000.0, "UPI"),  # 8 days before time: too old
        ("N2", at(days=5), "M", "X", 93_000.0, "UPI"),
        ("N3", at(days=6), "M", "X", 94_000.0, "UPI"),
        ("N4", at(days=7), "M", "X", 89_999.0, "UPI"),
        ("N5", at(days=8), "M", "X", 100_000.0, "IMPS"),
    ]
    assert signals_of(run([feature_row("M", at(days=9))], make_txns(rows)), "structuring").empty


def test_structuring_cash_limits():
    rows = [
        ("C1", at(days=1), CASH_ACCOUNT, "M", 45_000.0, "CASH"),  # deposit, counts
        ("C2", at(days=2), "M", CASH_ACCOUNT, 49_999.0, "ATM"),   # withdrawal, counts
        ("C3", at(days=3), CASH_ACCOUNT, "M", 44_999.0, "CASH"),  # below the band
        ("C4", at(days=4), CASH_ACCOUNT, "M", 50_000.0, "CASH"),  # at the limit
    ]
    time = at(days=5)
    assert signals_of(run([feature_row("M", time)], make_txns(rows)), "structuring").empty
    rows.append(("C5", at(days=4, hours=1), CASH_ACCOUNT, "M", 47_000.0, "CASH"))
    hits = signals_of(run([feature_row("M", time)], make_txns(rows)), "structuring")
    assert len(hits) == 1 and hits.iloc[0]["evidence"] == "C1,C2,C5"


# ---------- dormant wake-up ----------

def dormant_case(early_payment=False, wake_day=40, opened_on=pd.Timestamp("2025-01-01"), rank=0.995):
    """D is silent from the data start (set by another account's payment) until wake_day, then gets money."""
    rows = [("START", at(days=0), "P", "Q", 10.0, "UPI")]
    if early_payment:
        rows.append(("EARLY", at(days=2), "P", "D", 10.0, "UPI"))
    rows += [(f"W{k}", at(days=wake_day, minutes=k), f"S{k}", "D", 80_000.0, "UPI") for k in range(3)]
    feats = [feature_row("D", at(days=wake_day, hours=1), in_amount_7d=240_000.0, in_amount_7d_peer_rank=rank)]
    txns = make_txns(rows)
    accounts = make_accounts(["P", "Q", "D", "S0", "S1", "S2"])
    accounts.loc[accounts["account_id"] == "D", "opened_on"] = opened_on
    return feats, txns, accounts


def test_dormant_wakeup_fires():
    hits = signals_of(run(*dormant_case()), "dormant_wakeup")
    assert len(hits) == 1 and hits.iloc[0]["evidence"] == "W0,W1,W2"


def test_dormant_needs_silence_from_data_start():
    assert signals_of(run(*dormant_case(early_payment=True)), "dormant_wakeup").empty


def test_dormant_needs_long_silence_old_account_and_top_inflow():
    assert signals_of(run(*dormant_case(wake_day=10)), "dormant_wakeup").empty
    assert signals_of(run(*dormant_case(opened_on=pd.Timestamp("2026-08-01"))), "dormant_wakeup").empty
    assert signals_of(run(*dormant_case(rank=0.98)), "dormant_wakeup").empty


# ---------- new account, big money ----------

def test_new_account_big_money():
    txns = make_txns([("I1", at(days=3), "S", "N", 200_000.0, "IMPS")])
    young = [feature_row("N", at(days=3, hours=1), account_age_days=10, in_amount_7d_peer_rank=0.995)]
    hits = signals_of(run(young, txns), "new_account_big_money")
    assert len(hits) == 1 and hits.iloc[0]["evidence"] == "I1"
    old = [feature_row("N", at(days=3, hours=1), account_age_days=30, in_amount_7d_peer_rank=0.995)]
    assert signals_of(run(old, txns), "new_account_big_money").empty
    small = [feature_row("N", at(days=3, hours=1), account_age_days=10, in_amount_7d_peer_rank=0.98)]
    assert signals_of(run(small, txns), "new_account_big_money").empty


# ---------- whole output ----------

def all_signals_case():
    """Features, txns and accounts where every volume signal fires at least once."""
    fan_feats, fan_txns = fan_in_case()
    burst_feats, burst_txns = burst_case()
    burst_feats[0]["account_id"] = "BM"  # rename so it does not mix with the fan-in account
    burst_txns = burst_txns.replace({"M": "BM"})
    dorm_feats, dorm_txns, _ = dormant_case()
    struct_txns = make_txns([(f"N{k}", at(days=k), "SM", "X", 95_000.0, "UPI") for k in range(1, 4)])
    new_txns = make_txns([("I1", at(days=3), "S", "N", 200_000.0, "IMPS")])
    fan_feats[0].update(n_receivers_7d=3, n_receivers_7d_peer_rank=0.995)  # M also fans out
    feats = fan_feats + burst_feats + dorm_feats + [
        feature_row("SM", at(days=4)),
        feature_row("N", at(days=3, hours=1), account_age_days=10, in_amount_7d_peer_rank=0.995),
    ]
    txns = pd.concat([fan_txns, burst_txns, dorm_txns, struct_txns, new_txns], ignore_index=True)
    # M also pays 3 receivers, so fan-out has evidence
    txns = pd.concat([txns, make_txns([(f"MO{k}", at(days=4, hours=k), "M", f"R{k}", 10.0, "UPI")
                                       for k in range(3)])], ignore_index=True)
    ids = sorted((set(txns["from_account"]) | set(txns["to_account"])) - {CASH_ACCOUNT})
    accounts = make_accounts(ids)
    accounts.loc[accounts["account_id"] == "D", "opened_on"] = pd.Timestamp("2025-01-01")
    return make_features(feats), txns, accounts


def test_every_signal_fires_with_valid_columns_strength_and_evidence():
    feats, txns, accounts = all_signals_case()
    result = detect(feats, txns, accounts)
    assert list(result.columns) == SIGNAL_COLUMNS
    assert set(result["signal"]) == {"fan_in", "fan_out", "burst", "structuring", "dormant_wakeup",
                                     "new_account_big_money"}
    assert (result["family"] == "volume").all()
    assert result["strength"].between(50, 100).all()
    stamp = txns.set_index("txn_id")["timestamp"]
    for _, hit in result.iterrows():
        ids = hit["evidence"].split(",")
        assert ids and (stamp[ids] < hit["time"]).all()
        assert hit["reason"] and "fraud" not in hit["reason"].lower()


def test_no_future_data():
    feats, txns, accounts = all_signals_case()
    cutoff = feats["time"].max()
    future = make_txns([(f"FUT{k}", cutoff + pd.Timedelta(minutes=k), "M", "BM", 95_000.0, "UPI")
                        for k in range(10)])
    before = detect(feats, txns, accounts)
    after = detect(feats, pd.concat([txns, future], ignore_index=True), accounts)
    pd.testing.assert_frame_equal(before, after)


def test_empty_input_gives_empty_signals():
    feats, txns, accounts = all_signals_case()
    result = detect(feats.iloc[0:0], txns, accounts)
    assert result.empty and list(result.columns) == SIGNAL_COLUMNS
