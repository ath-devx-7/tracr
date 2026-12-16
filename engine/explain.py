"""Innocent-explanation checks and their plain-English text.

Each check runs at every midnight on the 7 days before it. If one fits, scoring caps the account at Medium, and the
case lists every check with its result, so a person can judge.
"""
import pandas as pd

from engine.detectors.group import account_payments, midnights

CHECK_WEEK = pd.Timedelta(days=7)
KNOWN_CONTACT_DAYS = 7  # a contact counts as known if the pair first paid each other 7+ days before
KNOWN_SHARE = 0.5       # known contacts: half or more of the week's money was with known contacts
HISTORY_DAYS = 30       # steady history looks at the 30 days before the week
STEADY_SHARE = 0.5      # steady history: active on half or more of those days

CHECK_COLUMNS = ["account_id", "midnight", "known_share", "active_share", "known_contacts", "steady_history"]


def payment_sides(txns):
    """Each account-to-account payment from both sides, with when that pair first paid each other."""
    pays = account_payments(txns)
    sides = pd.concat([pd.DataFrame({"account_id": pays[me], "other": pays[them], "time": pays["timestamp"],
                                     "amount": pays["amount"]})
                       for me, them in [("from_account", "to_account"), ("to_account", "from_account")]],
                      ignore_index=True)
    # The first-ever payment of a pair is never later than any of its payments, so this uses no future data
    sides["first_seen"] = sides.groupby(["account_id", "other"])["time"].transform("min")
    return sides


def checks_at(sides, midnight):
    """Both checks for every account with a payment in the 7 days before `midnight`."""
    week = sides[(sides["time"] >= midnight - CHECK_WEEK) & (sides["time"] < midnight)]
    known = week["time"] - week["first_seen"] >= pd.Timedelta(days=KNOWN_CONTACT_DAYS)
    known_share = (week["amount"] * known).groupby(week["account_id"]).sum() / week.groupby("account_id")["amount"].sum()
    history_start = midnight - CHECK_WEEK - pd.Timedelta(days=HISTORY_DAYS)
    before = sides[(sides["time"] >= history_start) & (sides["time"] < midnight - CHECK_WEEK)]
    active_days = before["time"].dt.normalize().groupby(before["account_id"]).nunique()
    return pd.DataFrame({"account_id": known_share.index, "midnight": midnight, "known_share": known_share.values,
                         "active_share": (active_days.reindex(known_share.index).fillna(0) / HISTORY_DAYS).values})


def innocent_checks(txns):
    """Innocent-explanation checks (CHECK_COLUMNS) per account at every midnight, from the 7 days before it."""
    sides = payment_sides(txns)
    rows = [checks_at(sides, midnight) for midnight in midnights(txns)]
    rows = [r for r in rows if not r.empty]
    if not rows:
        return pd.DataFrame(columns=CHECK_COLUMNS)
    result = pd.concat(rows, ignore_index=True)
    result["known_contacts"] = result["known_share"] >= KNOWN_SHARE
    result["steady_history"] = result["active_share"] >= STEADY_SHARE
    return result[CHECK_COLUMNS]


def verdict(fits):
    """Plain words for whether a check fits."""
    return "fits, so the account is capped at Medium" if fits else "does not fit"


def check_text(row):
    """Two plain-English lines, one per check, for one CHECK_COLUMNS row."""
    return [f"Known contacts: {row['known_share']:.0%} of the week's money was with contacts known "
            f"{KNOWN_CONTACT_DAYS}+ days (needs {KNOWN_SHARE:.0%}): {verdict(row['known_contacts'])}",
            f"Steady history: {row['active_share']:.0%} of the {HISTORY_DAYS} days before the week were active "
            f"(needs {STEADY_SHARE:.0%}): {verdict(row['steady_history'])}"]
