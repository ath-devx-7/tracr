"""Stage 7: risk propagation. Damped personalised PageRank spreads suspicion along the money trail.

Four safety rails: (1) seeds are High accounts, which always have evidence from 2+ families; (2) hubs are removed
first, so they pass nothing on; (3) the result is a separate "network exposure" score; (4) scoring never reads it,
so it can never make an account High on its own.
"""
import networkx as nx
import pandas as pd

from engine.detectors.group import account_payments, midnights, window, without_hubs

DAMPING = 0.5  # share of suspicion that moves on at each step, so it halves with every hop
SEED_MIN_FAMILIES = 2

EXPOSURE_COLUMNS = ["account_id", "midnight", "exposure"]


def money_graph(pays):
    """Undirected graph of accounts, each pair joined by the rupees moved between them (suspicion spreads both ways)."""
    graph = nx.Graph()
    for src, dst, amount in zip(pays["from_account"], pays["to_account"], pays["amount"]):
        weight = graph[src][dst]["weight"] if graph.has_edge(src, dst) else 0.0
        graph.add_edge(src, dst, weight=weight + amount)
    return graph


def exposure_at(pays, scores, midnight):
    """Exposure at one midnight for accounts linked to a seed, from the 7 days of payments before it."""
    seeds = scores[(scores["midnight"] == midnight) & (scores["families"] >= SEED_MIN_FAMILIES)
                   & (scores["level"] == "High")]
    graph = money_graph(without_hubs(window(pays, midnight)))
    weights = {acc: score for acc, score in zip(seeds["account_id"], seeds["score"]) if acc in graph and score > 0}
    if not weights:
        return pd.DataFrame(columns=EXPOSURE_COLUMNS)
    # Only the parts of the graph that a seed can reach
    reach = set().union(*(nx.node_connected_component(graph, seed) for seed in weights))
    rank = nx.pagerank(graph.subgraph(reach), alpha=DAMPING, personalization=weights, weight="weight")
    reached = pd.Series({acc: value for acc, value in rank.items() if acc not in weights}, dtype=float)
    if reached.empty:
        return pd.DataFrame(columns=EXPOSURE_COLUMNS)
    # 0-100 as a share of the strongest seed's own PageRank, so it really halves (about) with each hop
    exposure = (100 * reached / max(rank[seed] for seed in weights)).round(1)
    return pd.DataFrame({"account_id": exposure.index, "midnight": midnight, "exposure": exposure.values})


def propagate(txns, scores):
    """Network exposure (EXPOSURE_COLUMNS) at every midnight for accounts reached from seeds; seeds are left out.

    `scores` is scoring.score_accounts output: seeds are its High rows (2+ families), weighted by their score.
    """
    pays = account_payments(txns)
    rows = [exposure_at(pays, scores, midnight) for midnight in midnights(txns)]
    rows = [r for r in rows if not r.empty]
    if not rows:
        return pd.DataFrame(columns=EXPOSURE_COLUMNS)
    return pd.concat(rows, ignore_index=True)
