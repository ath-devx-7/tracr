"""Stage 8: cases. High and Medium accounts whose signals share evidence payments are grouped into one case.

A case needs at least one High account. It lists its accounts, payments, time window, patterns, the reasons
(tied to payment IDs through each signal's evidence) and the innocent explanations checked.
"""
import networkx as nx
import pandas as pd

from engine.detectors import strength
from engine.explain import check_text
from engine.scoring import SCORE_WINDOW

FLAGGED = ["High", "Medium"]
# Only signals that describe a shared pattern link accounts; the others' evidence is just the account's own payments
LINK_SIGNALS = {"layering_chain", "money_loop", "scatter_gather", "shared_device", "shared_contacts", "community"}
TOP_ACCOUNTS = 3
ACCOUNT_WEIGHT = 0.5   # average of the case's top 3 account scores
VARIETY_WEIGHT = 0.25  # kinds of signal: 0 under 2, 50 at 2, 100 at 5+
MONEY_WEIGHT = 0.25    # percentile of the case's evidence money among all cases
VARIETY_MIN = 2
VARIETY_EXTREME = 5

CASE_COLUMNS = ["case_id", "score", "n_accounts", "start", "end", "patterns", "money", "payments"]
MEMBER_COLUMNS = ["case_id", "account_id", "score", "level", "reasons", "innocent_checks"]


def flagged_evidence(scores, signals):
    """Signals of High/Medium accounts in the 7 days up to each midnight they were flagged (each signal once)."""
    flagged = scores.loc[scores["level"].isin(FLAGGED), ["account_id", "midnight"]]
    rows = flagged.merge(signals, on="account_id")
    rows = rows[(rows["time"] > rows["midnight"] - SCORE_WINDOW) & (rows["time"] <= rows["midnight"])]
    return rows.drop(columns="midnight").drop_duplicates()


def payment_ids(evidence):
    """Set of payment IDs in a column of comma-separated evidence strings."""
    return {txn for proof in evidence for txn in proof.split(",") if txn}


def linked_groups(evidence):
    """Sets of accounts joined, directly or through others, by payments in the evidence of shared-pattern signals."""
    graph = nx.Graph()  # accounts and payments are both nodes, so two accounts join through a shared payment
    graph.add_nodes_from(("account", account) for account in evidence["account_id"])
    links = evidence[evidence["signal"].isin(LINK_SIGNALS)]
    for account, proof in zip(links["account_id"], links["evidence"]):
        graph.add_edges_from((("account", account), ("payment", txn)) for txn in payment_ids([proof]))
    return [{name for kind, name in group if kind == "account"} for group in nx.connected_components(graph)]


def member_row(account, best, evidence, checks):
    """One MEMBER_COLUMNS row (without case_id): best score and level, reasons, and innocent checks."""
    own = evidence[evidence["account_id"] == account].sort_values("strength", ascending=False, kind="stable")
    own = own.drop_duplicates("signal")  # the strongest row of each signal
    reasons = " | ".join(f"{signal}: {reason}" for signal, reason in zip(own["signal"], own["reason"]))
    found = checks[(checks["account_id"] == account) & (checks["midnight"] == best.at[account, "midnight"])]
    innocent = " | ".join(check_text(found.iloc[0])) if len(found) else ""
    return {"account_id": account, "score": best.at[account, "score"], "level": best.at[account, "level"],
            "reasons": reasons, "innocent_checks": innocent}


def build_cases(scores, signals, checks, txns):
    """Return (cases, members): cases sorted by case score (C001 first) and their accounts, best score first."""
    evidence = flagged_evidence(scores, signals)
    flagged = scores[scores["level"].isin(FLAGGED)]
    # Each account's best midnight: High beats Medium, then the higher score
    best = flagged.assign(is_high=flagged["level"] == "High").sort_values(["is_high", "score"], ascending=False,
                                                                           kind="stable")
    best = best.drop_duplicates("account_id").set_index("account_id")
    info = txns.set_index("txn_id")
    cases, members = [], []
    for group in linked_groups(evidence):
        if not (best.loc[list(group), "level"] == "High").any():
            continue
        rows = evidence[evidence["account_id"].isin(group)]
        payments = sorted(payment_ids(rows["evidence"]), key=lambda txn: (info.at[txn, "timestamp"], txn))
        patterns = sorted(set(rows["signal"]))
        variety = strength(len(patterns), VARIETY_MIN, VARIETY_EXTREME) if len(patterns) >= VARIETY_MIN else 0.0
        cases.append({"top": best.loc[list(group), "score"].nlargest(TOP_ACCOUNTS).mean(), "variety": variety,
                      "n_accounts": len(group), "start": info.at[payments[0], "timestamp"],
                      "end": info.at[payments[-1], "timestamp"], "patterns": ",".join(patterns),
                      "money": info.loc[payments, "amount"].sum(), "payments": ",".join(payments)})
        members.append([member_row(account, best, evidence, checks) for account in group])
    if not cases:
        return pd.DataFrame(columns=CASE_COLUMNS), pd.DataFrame(columns=MEMBER_COLUMNS)
    table = pd.DataFrame(cases)
    money_rank = table["money"].rank(pct=True, method="min") * 100
    table["score"] = (ACCOUNT_WEIGHT * table["top"] + VARIETY_WEIGHT * table["variety"]
                      + MONEY_WEIGHT * money_rank).round(1)
    order = table["score"].sort_values(ascending=False, kind="stable").index
    table["case_id"] = ""
    member_rows = []
    for k, position in enumerate(order, start=1):
        case_id = f"C{k:03d}"
        table.at[position, "case_id"] = case_id
        member_rows += [{"case_id": case_id, **row} for row in members[position]]
    member_table = pd.DataFrame(member_rows, columns=MEMBER_COLUMNS)
    member_table = member_table.sort_values(["case_id", "score"], ascending=[True, False], ignore_index=True)
    return table.loc[order, CASE_COLUMNS].reset_index(drop=True), member_table
