"""Group checks: communities (Louvain after removing hubs), shared devices and shared contacts.

Every check runs at each midnight on the 7 days of payments before it and gives one row per account, timed at
that midnight. Being in a group never flags anyone on its own: scoring needs another family to agree.
"""
from collections import defaultdict
from itertools import combinations

import networkx as nx
import pandas as pd

from engine.detectors import strength
from engine.schema import CASH_ACCOUNT, SIGNAL_COLUMNS

FAMILY = "group"
GROUP_WINDOW = pd.Timedelta(days=7)  # every group check looks at the 7 days before each midnight
DAY = pd.Timedelta(days=1)
HUB_MIN_CONTACTS = 20  # 20+ distinct contacts in the window = hub (fraud accounts have at most 10)

# Communities
MIN_MEMBERS = 3
LOUVAIN_SEED = 42  # fixed, so the same data always gives the same groups
FLAGGED_WEIGHT = 0.5   # share of members with a volume or flow signal
INSIDE_WEIGHT = 0.3    # share of the members' money that stays between members
NEW_WEIGHT = 0.2       # share of members whose account is under 30 days old
NEW_ACCOUNT_DAYS = 30
SUSPICIOUS_SCORE = 50

# Shared contacts and devices
CONTACT_MIN_SHARED = 3
CONTACT_MIN_OVERLAP = 0.5   # shared contacts / all contacts of the two accounts
CONTACT_EXTREME_OVERLAP = 1.0
DEVICE_MIN_ACCOUNTS = 2
DEVICE_EXTREME_ACCOUNTS = 4

# find_communities output: one row per member of each community found at each midnight
COMMUNITY_COLUMNS = ["midnight", "community", "account_id"]


def account_payments(txns):
    """Payments between two accounts: cash rows are dropped, as in the graph."""
    return txns[(txns["from_account"] != CASH_ACCOUNT) & (txns["to_account"] != CASH_ACCOUNT)]


def midnights(txns):
    """Every midnight from the end of the first payment day to the end of the last one."""
    if txns.empty:
        return []
    first, last = txns["timestamp"].min().normalize(), txns["timestamp"].max().normalize()
    return list(pd.date_range(first + DAY, last + DAY, freq="D"))


def window(pays, midnight):
    """Payments in the 7 days before `midnight`."""
    return pays[(pays["timestamp"] >= midnight - GROUP_WINDOW) & (pays["timestamp"] < midnight)]


def contacts(pays):
    """Map account -> set of accounts it paid or was paid by."""
    links = defaultdict(set)
    for src, dst in zip(pays["from_account"], pays["to_account"]):
        links[src].add(dst)
        links[dst].add(src)
    return links


def without_hubs(pays):
    """Drop payments that touch a hub (an account with 20+ distinct contacts in these payments)."""
    hubs = {acc for acc, others in contacts(pays).items() if len(others) >= HUB_MIN_CONTACTS}
    return pays[~pays["from_account"].isin(hubs) & ~pays["to_account"].isin(hubs)]


def evidence(pays):
    """Payment IDs in time order, as one comma-separated string."""
    return ",".join(pays.sort_values(["timestamp", "txn_id"])["txn_id"])


def hit(account_id, midnight, signal, score, proof, reason):
    """One output row for a group signal."""
    return {"account_id": account_id, "time": midnight, "family": FAMILY, "signal": signal,
            "strength": score, "evidence": proof, "reason": reason}


# ---------- communities ----------

def louvain_groups(pays):
    """Louvain communities with 3+ members; arrows are ignored and each pair is joined by its total rupees."""
    graph = nx.Graph()
    for src, dst, amount in zip(pays["from_account"], pays["to_account"], pays["amount"]):
        weight = graph[src][dst]["weight"] if graph.has_edge(src, dst) else 0.0
        graph.add_edge(src, dst, weight=weight + amount)
    groups = nx.community.louvain_communities(graph, weight="weight", seed=LOUVAIN_SEED)
    return [group for group in groups if len(group) >= MIN_MEMBERS]


def find_communities(txns):
    """Communities at every midnight (COMMUNITY_COLUMNS), found in the 7 days before it after removing hubs."""
    pays = account_payments(txns)
    rows = []
    for midnight in midnights(txns):
        recent = without_hubs(window(pays, midnight))
        if recent.empty:
            continue
        for k, members in enumerate(louvain_groups(recent)):
            rows += [(midnight, k, acc) for acc in sorted(members)]
    return pd.DataFrame(rows, columns=COMMUNITY_COLUMNS)


def community_hits(communities, pays, accounts, signals):
    """Members of every community scoring 50+, from flagged members, money kept inside and new accounts."""
    opened = accounts.set_index("account_id")["opened_on"]
    hits = []
    for midnight, found in communities.groupby("midnight"):
        recent = window(pays, midnight)
        # Members with a volume or flow signal known by this midnight, from the same 7 days
        known = signals[(signals["time"] > midnight - GROUP_WINDOW) & (signals["time"] <= midnight)]
        flagged_accounts = set(known["account_id"])
        for _, group in found.groupby("community"):
            members = set(group["account_id"])
            sent, received = recent["from_account"].isin(members), recent["to_account"].isin(members)
            inside = recent[sent & received]
            flagged = len(members & flagged_accounts) / len(members)
            inside_share = inside["amount"].sum() / recent.loc[sent | received, "amount"].sum()
            new = sum(midnight - opened[acc] < pd.Timedelta(days=NEW_ACCOUNT_DAYS) for acc in members) / len(members)
            score = round(100 * (FLAGGED_WEIGHT * flagged + INSIDE_WEIGHT * inside_share + NEW_WEIGHT * new), 1)
            if score < SUSPICIOUS_SCORE:
                continue
            reason = (f"In a group of {len(members)} accounts found from the 7 days before {midnight:%d %b}: "
                      f"{flagged:.0%} already flagged, {inside_share:.0%} of their money stays inside, "
                      f"{new:.0%} of accounts under {NEW_ACCOUNT_DAYS} days old")
            hits += [hit(acc, midnight, "community", score, evidence(inside), reason) for acc in sorted(members)]
    return hits


# ---------- shared devices and contacts ----------

def device_hits(txns, midnight):
    """Accounts that sent payments from the same device as another account in the 7 days before `midnight`."""
    sends = txns[(txns["from_account"] != CASH_ACCOUNT) & (txns["device_id"].fillna("") != "")]
    hits = []
    for device, rows in window(sends, midnight).groupby("device_id"):
        users = sorted(set(rows["from_account"]))
        if len(users) < DEVICE_MIN_ACCOUNTS:
            continue
        score = strength(len(users), DEVICE_MIN_ACCOUNTS, DEVICE_EXTREME_ACCOUNTS)
        reason = f"Device {device} was used by {len(users)} accounts in the 7 days before {midnight:%d %b}"
        hits += [hit(acc, midnight, "shared_device", score, evidence(rows), reason) for acc in users]
    return hits


def contact_hits(pays, midnight):
    """Pairs of accounts with 3+ shared contacts and 50%+ overlap in the 7 days before `midnight` (hubs ignored)."""
    recent = without_hubs(window(pays, midnight))
    links = contacts(recent)
    # Count shared contacts per pair, through each contact's list of accounts
    holders = defaultdict(set)
    for acc, others in links.items():
        for other in others:
            holders[other].add(acc)
    shared = defaultdict(set)
    for contact, accs in holders.items():
        for pair in combinations(sorted(accs), 2):
            shared[pair].add(contact)
    hits = []
    for (a, b), common in shared.items():
        overlap = len(common) / len(links[a] | links[b])
        if len(common) < CONTACT_MIN_SHARED or overlap < CONTACT_MIN_OVERLAP:
            continue
        score = strength(overlap, CONTACT_MIN_OVERLAP, CONTACT_EXTREME_OVERLAP)
        # Proof: the two accounts' payments with their shared contacts
        pair_pays = recent[(recent["from_account"].isin([a, b]) & recent["to_account"].isin(common))
                           | (recent["to_account"].isin([a, b]) & recent["from_account"].isin(common))]
        for acc, partner in [(a, b), (b, a)]:
            reason = (f"Shares {len(common)} contacts ({overlap:.0%} overlap) with {partner} "
                      f"in the 7 days before {midnight:%d %b}")
            hits.append(hit(acc, midnight, "shared_contacts", score, evidence(pair_pays), reason))
    return hits


def detect(txns, accounts, signals, communities):
    """All group signals: one row per account at each midnight, from the 7 days of payments before it.

    `signals` holds the volume and flow signals (to count flagged members); `communities` is find_communities output.
    """
    pays = account_payments(txns)
    hits = community_hits(communities, pays, accounts, signals)
    for midnight in midnights(txns):
        hits += device_hits(txns, midnight) + contact_hits(pays, midnight)
    result = pd.DataFrame(hits, columns=SIGNAL_COLUMNS)
    # One row per (account, midnight, signal): keep the strongest (an account can share with several others)
    result = result.sort_values(["strength", "evidence"], ascending=[False, True], kind="stable")
    result = result.drop_duplicates(["account_id", "time", "signal"])
    return result.sort_values(["time", "account_id", "signal"], ignore_index=True)
