"""Stage 2: per-account measurements at hourly snapshots, using only events before each snapshot time."""
import pandas as pd

from engine.schema import CASH_ACCOUNT, OPENING_LOT

# Look-back windows: a row at time T measures events in [T - window, T)
WINDOWS = {"1h": pd.Timedelta(hours=1), "24h": pd.Timedelta(hours=24), "7d": pd.Timedelta(days=7)}
# Measures compared with peers of the same account type (rank among all rows of that type)
PEER_MEASURES = ["n_senders", "n_receivers", "in_amount", "out_amount"]
# Amounts are rounded to paise, which removes tiny float noise left by subtracting running totals
AMOUNT_DECIMALS = 2
# Running totals are kept in whole paise: whole numbers stay exact when huge totals (IBM) are subtracted
PAISE = 100


def payment_sides(txns):
    """Turn each payment into a sender-side and a receiver-side event; the CASH side gets no event."""
    sides = []
    for account, counterparty, is_in in [("from_account", "to_account", 0), ("to_account", "from_account", 1)]:
        sides.append(pd.DataFrame({"account_id": txns[account], "counterparty": txns[counterparty],
                                   "time": txns["timestamp"], "amount": (txns["amount"] * PAISE).round(),
                                   "n_in": is_in}))
    events = pd.concat(sides, ignore_index=True)
    events = events[events["account_id"] != CASH_ACCOUNT].copy()
    events["n_out"] = 1 - events["n_in"]
    events["in_amount"] = events["amount"] * events["n_in"]
    events["out_amount"] = events["amount"] * events["n_out"]
    events["is_contact"] = (events["counterparty"] != CASH_ACCOUNT).astype(int)
    # New contact: the pair's first-ever payment, in either direction
    first_seen = events.groupby(["account_id", "counterparty"])["time"].transform("min")
    events["is_new"] = ((events["time"] == first_seen) & (events["is_contact"] == 1)).astype(int)
    return events


def snapshot_times(events):
    """One (account_id, time) per account per clock hour with a payment; time = the end of that hour."""
    snaps = pd.DataFrame({"account_id": events["account_id"],
                          "time": events["time"].dt.floor("h") + pd.Timedelta(hours=1)})
    return snaps.drop_duplicates().sort_values("time", ignore_index=True)


def sum_before(snaps, events, time_col, cols):
    """For each snapshot, sum `cols` over the same account's events whose `time_col` is strictly before it."""
    events = events.sort_values(time_col)
    running = events.groupby("account_id")[cols].cumsum()  # running totals per account, in time order
    running["account_id"] = events["account_id"].astype(str)  # same key type as snaps, even for an empty table
    running["event_time"] = events[time_col].astype(snaps["time"].dtype)  # same datetime unit as snaps
    # For each snapshot, take the last running total with event_time < snapshot time
    merged = pd.merge_asof(snaps, running, left_on="time", right_on="event_time", by="account_id",
                           allow_exact_matches=False)
    return merged[cols].fillna(0)


def active_sum(snaps, spans, cols):
    """For each snapshot at T, sum `cols` over the account's spans with start < T <= end.

    Like counting people in a room: everyone who entered before T minus everyone who left before T.
    """
    spans = spans[spans["end"] > spans["start"]]  # an empty span is never active
    return sum_before(snaps, spans, "start", cols) - sum_before(snaps, spans, "end", cols)


def counterparty_spans(events, length):
    """Spans in which each (account, counterparty, direction) pair has a payment within the last `length`.

    A payment at t keeps the pair active until t + length, or until the pair's next payment, which then
    starts its own span. So each pair is counted at most once at any time.
    """
    pairs = events[events["is_contact"] == 1].sort_values("time")
    next_time = pairs.groupby(["account_id", "counterparty", "n_in"])["time"].shift(-1)
    full = pairs["time"] + length
    end = next_time.where(next_time < full, full)  # NaT (no next payment) compares False, so it keeps `full`
    return pairs.assign(start=pairs["time"], end=end)


def window_measures(snaps, events, lots, w, length):
    """All measures for one look-back window `w` (of duration `length`), one row per snapshot."""
    # Payments made in [T - length, T)
    volume = active_sum(snaps, events.assign(start=events["time"], end=events["time"] + length),
                        ["n_in", "n_out", "in_amount", "out_amount", "is_contact", "is_new"])
    # Distinct senders (n_in = 1) and receivers (n_out = 1) in the window
    distinct = active_sum(snaps, counterparty_spans(events, length), ["n_in", "n_out"])
    # Traced money that came in during the window and already left: out_time < T and in_time >= T - length
    passed = active_sum(snaps, lots.assign(start=lots["out_time"], end=lots["in_time"] + length), ["amount"])
    # Traced money that left during the window, with its holding time
    minutes = (lots["out_time"] - lots["in_time"]).dt.total_seconds() / 60
    left = active_sum(snaps, lots.assign(start=lots["out_time"], end=lots["out_time"] + length,
                                         amount_minutes=lots["amount"] * minutes),
                      ["amount", "amount_minutes"])
    return pd.DataFrame({
        f"n_in_{w}": volume["n_in"].astype(int),
        f"n_out_{w}": volume["n_out"].astype(int),
        f"in_amount_{w}": (volume["in_amount"] / PAISE).round(AMOUNT_DECIMALS),
        f"out_amount_{w}": (volume["out_amount"] / PAISE).round(AMOUNT_DECIMALS),
        f"n_senders_{w}": distinct["n_in"].astype(int),
        f"n_receivers_{w}": distinct["n_out"].astype(int),
        # A share is undefined (NaN) when there is nothing to divide by; paise totals are exact, so 0 means none
        f"new_contact_share_{w}": (volume["is_new"] / volume["is_contact"]).where(volume["is_contact"] > 0),
        f"pass_on_share_{w}": (passed["amount"] / volume["in_amount"]).where(volume["in_amount"] > 0),
        f"hold_minutes_{w}": (left["amount_minutes"] / left["amount"]).where(left["amount"] > 0),
    })


def add_peer_ranks(features):
    """Add `{measure}_{w}_peer_rank`: percentile (0-1) of the value among all rows of the same account type."""
    for w in WINDOWS:
        for measure_name in PEER_MEASURES:
            col = f"{measure_name}_{w}"
            features[f"{col}_peer_rank"] = features.groupby("type")[col].rank(pct=True, method="min")


def measure(txns, accounts, flows):
    """Hourly measurements per account: one row per account per active hour, using only events before it.

    `flows` is the FIFO tracing output (account_id, in_txn_id, out_txn_id, amount, in_time, out_time).
    """
    events = payment_sides(txns)
    snaps = snapshot_times(events)
    info = accounts.set_index("account_id")
    opened_on = snaps["account_id"].map(info["opened_on"])
    header = snaps.assign(type=snaps["account_id"].map(info["type"]),
                          account_age_days=(snaps["time"] - opened_on) / pd.Timedelta(days=1))
    lots = flows[flows["in_txn_id"] != OPENING_LOT]  # money that arrived by payment, not the account's own funds
    lots = lots.assign(amount=(lots["amount"] * PAISE).round())
    blocks = [window_measures(snaps, events, lots, w, length) for w, length in WINDOWS.items()]
    features = pd.concat([header, *blocks], axis=1)
    add_peer_ranks(features)
    return features.sort_values(["time", "account_id"], ignore_index=True)
