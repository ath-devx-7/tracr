"""Volume checks: fan-in, fan-out, bursts, structuring, dormant wake-up and new account with big money."""
import pandas as pd

from engine.detectors import strength
from engine.schema import CASH_ACCOUNT, SIGNAL_COLUMNS, UPI_LIMIT

FAMILY = "volume"
WINDOWS = {"1h": pd.Timedelta(hours=1), "24h": pd.Timedelta(hours=24), "7d": pd.Timedelta(days=7)}

PEER_TOP_RANK = 0.99       # top 1% for the account's type
PEER_EXTREME_RANK = 0.999  # top 0.1% gives full strength
FAN_MIN_COUNT = 3          # fan-in/out needs at least 3 senders or receivers

BURST_MIN_PAYMENTS = 5        # payments in the last hour
BURST_MIN_RATIO = 5.0         # times the account's usual payments per active hour
BURST_EXTREME_RATIO = 20.0    # 20x its usual rate gives full strength

CASH_LIMIT = 50_000           # cash deposits/withdrawals of Rs 50,000+ need PAN, so people stay under it
NEAR_LIMIT_SHARE = 0.9        # "just under" = 90% to 100% of a limit
STRUCTURING_MIN_COUNT = 3     # near-limit payments in the last 7 days
STRUCTURING_EXTREME_COUNT = 10

DORMANT_MIN_SILENT_DAYS = 30  # silent at least this long from the data start before waking up
DORMANT_MIN_AGE_DAYS = 90     # account opened at least this long before the data start
NEW_ACCOUNT_MAX_DAYS = 30     # "new" = younger than this


def events_by_account(txns):
    """Map account -> its payments (both directions) sorted by time, with a 'direction' column (in/out)."""
    out_side = txns.assign(account_id=txns["from_account"], direction="out")
    in_side = txns.assign(account_id=txns["to_account"], direction="in")
    events = pd.concat([out_side, in_side]).sort_values(["timestamp", "txn_id"])
    events = events[events["account_id"] != CASH_ACCOUNT]  # the CASH side is not a real account
    return dict(tuple(events.groupby("account_id")))


def in_window(events, account, start, end, direction=None):
    """The account's payments with start <= timestamp < end, optionally only 'in' or 'out'."""
    ev = events[account]
    mask = (ev["timestamp"] >= start) & (ev["timestamp"] < end)
    if direction:
        mask &= ev["direction"] == direction
    return ev[mask]


def hit(row, signal, score, evidence, reason):
    """One output row for a signal that fired at a features row."""
    return {"account_id": row["account_id"], "time": row["time"], "family": FAMILY, "signal": signal,
            "strength": score, "evidence": ",".join(evidence["txn_id"]), "reason": reason}


def fan(features, events, signal, count_col, word, direction):
    """Fan-in or fan-out: many senders/receivers, top 1% for the type, in the strongest window."""
    hits = []
    # Keep only rows where at least one window qualifies, so the loop stays short on big data
    qualifies = False
    for w in WINDOWS:
        qualifies = qualifies | ((features[f"{count_col}_{w}"] >= FAN_MIN_COUNT)
                                 & (features[f"{count_col}_{w}_peer_rank"] >= PEER_TOP_RANK))
    for row in features[qualifies].to_dict("records"):
        best = None  # (strength, window) of the strongest window that qualifies
        for w in WINDOWS:
            count, rank = row[f"{count_col}_{w}"], row[f"{count_col}_{w}_peer_rank"]
            if count >= FAN_MIN_COUNT and rank >= PEER_TOP_RANK:
                score = strength(rank, PEER_TOP_RANK, PEER_EXTREME_RANK)
                if best is None or score > best[0]:
                    best = (score, w)
        if best:
            score, w = best
            evidence = in_window(events, row["account_id"], row["time"] - WINDOWS[w], row["time"], direction)
            reason = (f"{int(row[f'{count_col}_{w}'])} different {word} in {w}, "
                      f"top 1% among {row['type']} accounts")
            hits.append(hit(row, signal, score, evidence, reason))
    return hits


def fan_in(features, events):
    """Many different senders in a window."""
    return fan(features, events, "fan_in", "n_senders", "senders", "in")


def fan_out(features, events):
    """Many different receivers in a window."""
    return fan(features, events, "fan_out", "n_receivers", "receivers", "out")


def burst(features, events):
    """5+ payments in the last hour and 5x+ the account's usual payments per active hour before that."""
    hits = []
    busy = features[features["n_in_1h"] + features["n_out_1h"] >= BURST_MIN_PAYMENTS]
    for row in busy.to_dict("records"):
        hour_start = row["time"] - WINDOWS["1h"]
        earlier = in_window(events, row["account_id"], pd.Timestamp.min, hour_start)
        if earlier.empty:
            continue  # no history to compare with: the new-account check covers this
        usual = len(earlier) / earlier["timestamp"].dt.floor("h").nunique()  # payments per active hour
        count = row["n_in_1h"] + row["n_out_1h"]
        ratio = count / usual
        if ratio >= BURST_MIN_RATIO:
            recent = in_window(events, row["account_id"], hour_start, row["time"])
            reason = (f"{int(count)} payments in the last hour, {ratio:.1f}x its usual "
                      f"{usual:.1f} per active hour")
            hits.append(hit(row, "burst", strength(ratio, BURST_MIN_RATIO, BURST_EXTREME_RATIO), recent, reason))
    return hits


def near_limit_by_account(txns):
    """Map account -> its payments just under a limit (bank: sender; cash: the non-CASH side)."""
    is_cash = txns["channel"].isin(["CASH", "ATM"])
    limit = is_cash.map({True: CASH_LIMIT, False: UPI_LIMIT})
    near = txns[(txns["amount"] >= NEAR_LIMIT_SHARE * limit) & (txns["amount"] < limit)]
    # A cash deposit comes from CASH, so its account is the receiver; otherwise it is the sender
    account = near["from_account"].where(near["from_account"] != CASH_ACCOUNT, near["to_account"])
    near = near.assign(account_id=account).sort_values(["timestamp", "txn_id"])
    # Accounts with fewer than 3 near-limit payments in total can never fire, so skip them
    return {acc: group for acc, group in near.groupby("account_id") if len(group) >= STRUCTURING_MIN_COUNT}


def structuring(features, txns):
    """3+ payments just under Rs 1 lakh (bank) or Rs 50,000 (cash) in the 7 days before the time."""
    near = near_limit_by_account(txns)
    hits = []
    for row in features[features["account_id"].isin(near.keys())].to_dict("records"):
        recent = in_window(near, row["account_id"], row["time"] - WINDOWS["7d"], row["time"])
        if len(recent) >= STRUCTURING_MIN_COUNT:
            score = strength(len(recent), STRUCTURING_MIN_COUNT, STRUCTURING_EXTREME_COUNT)
            reason = (f"{len(recent)} payments in 7 days just under the Rs {UPI_LIMIT:,} bank "
                      f"or Rs {CASH_LIMIT:,} cash limit")
            hits.append(hit(row, "structuring", score, recent, reason))
    return hits


def dormant_wakeup(features, events, accounts, data_start):
    """Old account, silent from the data start for 30+ days, then top 1% inflow within 7 days of waking."""
    opened = accounts.set_index("account_id")["opened_on"]
    hits = []
    for row in features[features["in_amount_7d_peer_rank"] >= PEER_TOP_RANK].to_dict("records"):
        account = row["account_id"]
        woke = events[account]["timestamp"].iloc[0]  # its first payment in the data
        silent_days = (woke - data_start) / pd.Timedelta(days=1)
        old_enough = opened[account] <= data_start - pd.Timedelta(days=DORMANT_MIN_AGE_DAYS)
        just_woke = woke < row["time"] <= woke + WINDOWS["7d"]
        if silent_days >= DORMANT_MIN_SILENT_DAYS and old_enough and just_woke:
            inflow = in_window(events, account, row["time"] - WINDOWS["7d"], row["time"], "in")
            score = strength(row["in_amount_7d_peer_rank"], PEER_TOP_RANK, PEER_EXTREME_RANK)
            reason = (f"No payments for the first {int(silent_days)} days of the data, then "
                      f"Rs {inflow['amount'].sum():,.0f} received in 7 days, top 1% among {row['type']} accounts")
            hits.append(hit(row, "dormant_wakeup", score, inflow, reason))
    return hits


def new_account_big_money(features, events):
    """Account under 30 days old with 7-day inflow in the top 1% for its type."""
    young = features["account_age_days"] < NEW_ACCOUNT_MAX_DAYS
    hits = []
    for row in features[young & (features["in_amount_7d_peer_rank"] >= PEER_TOP_RANK)].to_dict("records"):
        inflow = in_window(events, row["account_id"], row["time"] - WINDOWS["7d"], row["time"], "in")
        score = strength(row["in_amount_7d_peer_rank"], PEER_TOP_RANK, PEER_EXTREME_RANK)
        reason = (f"Account {int(row['account_age_days'])} days old received Rs {inflow['amount'].sum():,.0f} "
                  f"in 7 days, top 1% among {row['type']} accounts")
        hits.append(hit(row, "new_account_big_money", score, inflow, reason))
    return hits


def detect(features, txns, accounts):
    """Run every volume check on the features rows; return one SIGNAL_COLUMNS row per signal that fires."""
    events = events_by_account(txns)
    data_start = txns["timestamp"].min()
    hits = (fan_in(features, events) + fan_out(features, events) + burst(features, events)
            + structuring(features, txns) + dormant_wakeup(features, events, accounts, data_start)
            + new_account_big_money(features, events))
    return pd.DataFrame(hits, columns=SIGNAL_COLUMNS)
