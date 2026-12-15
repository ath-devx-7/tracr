"""Stage 2: the payments graph. Accounts are nodes; each payment is one timed arrow (edge)."""
import networkx as nx

from engine.schema import CASH_ACCOUNT


def build_graph(txns, accounts):
    """Return a MultiDiGraph: one node per account, one edge per payment (key = txn_id); cash rows are skipped."""
    graph = nx.MultiDiGraph()
    graph.add_nodes_from((acc, {"type": kind, "opened_on": opened})
                         for acc, kind, opened in zip(accounts["account_id"], accounts["type"], accounts["opened_on"]))
    # CASH would become one giant fake hub, so ATM withdrawals and cash deposits are not edges
    pays = txns[(txns["from_account"] != CASH_ACCOUNT) & (txns["to_account"] != CASH_ACCOUNT)]
    graph.add_edges_from(
        (src, dst, tid, {"amount": amt, "timestamp": ts, "channel": ch, "device_id": dev})
        for tid, ts, src, dst, amt, ch, dev in zip(pays["txn_id"], pays["timestamp"], pays["from_account"],
                                                   pays["to_account"], pays["amount"], pays["channel"],
                                                   pays["device_id"]))
    return graph
