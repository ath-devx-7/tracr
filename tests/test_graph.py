"""Tests for engine/graph.py: one node per account, one arrow (edge) per payment."""
import pandas as pd

from engine.graph import build_graph
from engine.schema import CASH_ACCOUNT


def test_worked_example_counts(worked_example):
    """8 accounts become 8 nodes; 8 payments become 8 edges."""
    accounts, txns = worked_example
    graph = build_graph(txns, accounts)
    assert graph.number_of_nodes() == 8
    assert graph.number_of_edges() == 8


def test_edge_and_node_attributes(worked_example):
    """Each edge is keyed by txn_id and carries amount, timestamp, channel and device_id."""
    accounts, txns = worked_example
    graph = build_graph(txns, accounts)
    edge = graph.edges["M1", "M2", "W4"]
    assert edge == {"amount": 70_000.0, "timestamp": pd.Timestamp("2026-10-15 10:11"),
                    "channel": "UPI", "device_id": "WD_M1"}
    assert graph.edges["M4", "X", "W8"]["channel"] == "IMPS"
    assert graph.nodes["M1"] == {"type": "individual", "opened_on": pd.Timestamp("2024-01-01")}


def test_cash_rows_excluded_and_isolated_accounts_kept(worked_example):
    """Cash deposits and ATM withdrawals add no edges and no CASH node; accounts with no payments stay."""
    accounts, txns = worked_example
    accounts = pd.concat([accounts, pd.DataFrame([("Z", "shop", pd.Timestamp("2025-01-01"))],
                                                 columns=accounts.columns)], ignore_index=True)
    cash_rows = pd.DataFrame([
        ("C1", pd.Timestamp("2026-10-15 09:00"), CASH_ACCOUNT, "M1", 5_000.0, "CASH", None),  # cash deposit
        ("C2", pd.Timestamp("2026-10-15 11:00"), "X", CASH_ACCOUNT, 2_000.0, "ATM", None),    # ATM withdrawal
    ], columns=txns.columns)
    graph = build_graph(pd.concat([txns, cash_rows], ignore_index=True), accounts)
    assert CASH_ACCOUNT not in graph
    assert graph.number_of_edges() == 8
    assert "Z" in graph and graph.degree("Z") == 0
