"""Shared pytest fixtures."""
from datetime import datetime

import pandas as pd
import pytest

from engine.schema import ACCOUNT_COLUMNS, TXN_COLUMNS, UPI_LIMIT

# The worked example from the plan: (time on 15 Oct 2026, sender, receiver, amount)
WORKED_PAYMENTS = [
    ("10:02", "V1", "M1", 49_000),
    ("10:04", "V2", "M1", 45_000),
    ("10:07", "V3", "M1", 48_500),
    ("10:11", "M1", "M2", 70_000),
    ("10:12", "M1", "M3", 68_000),
    ("10:19", "M2", "M4", 68_500),
    ("10:21", "M3", "M4", 66_500),
    ("10:30", "M4", "X", 132_000),
]


@pytest.fixture
def worked_example():
    """The worked example as (accounts_df, txns_df) in the input schema: one 4-hop layering chain."""
    return build_worked_example()


def build_worked_example():
    """Build the worked example's (accounts_df, txns_df)."""
    accounts = pd.DataFrame(
        [(acc, "individual", pd.Timestamp("2024-01-01")) for acc in ["V1", "V2", "V3", "M1", "M2", "M3", "M4", "X"]],
        columns=ACCOUNT_COLUMNS,
    )
    rows = []
    for k, (clock, sender, receiver, amount) in enumerate(WORKED_PAYMENTS, start=1):
        ts = datetime.strptime(f"2026-10-15 {clock}", "%Y-%m-%d %H:%M")
        channel = "UPI" if amount <= UPI_LIMIT else "IMPS"
        rows.append((f"W{k}", ts, sender, receiver, float(amount), channel, f"WD_{sender}"))
    return accounts, pd.DataFrame(rows, columns=TXN_COLUMNS)
