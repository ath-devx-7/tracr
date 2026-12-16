"""Stage 3: FIFO money tracing. Each account keeps a queue of incoming money; the oldest money leaves first."""
from collections import defaultdict, deque

import pandas as pd

from engine.schema import CASH_ACCOUNT, OPENING_LOT

# One row = `amount` that came into account_id via in_txn_id and left it via out_txn_id
FLOW_COLUMNS = ["account_id", "in_txn_id", "out_txn_id", "amount", "in_time", "out_time"]

# Leftover lots below half a paisa are float noise ("crumbs"), so they are dropped
CRUMB = 0.005


def spend(lots, amount):
    """Take `amount` from the front of a queue of [txn_id, amount, time] lots; return (txn_id, part, time) pieces.

    Any shortfall comes from the account's own opening balance (OPENING_LOT, no time).
    """
    pieces = []
    while amount >= CRUMB and lots:
        lot = lots[0]
        part = min(lot[1], amount)
        pieces.append((lot[0], part, lot[2]))
        amount -= part
        lot[1] -= part
        if lot[1] < CRUMB:  # lot used up (or only a crumb left)
            lots.popleft()
    if amount >= CRUMB:
        pieces.append((OPENING_LOT, amount, pd.NaT))
    return pieces


def trace(txns, in_time_order=True):
    """Return a flows DataFrame (FLOW_COLUMNS) tracing every payment's money back to the lots that funded it.

    in_time_order=False traces the rows in the order given (only the evaluation's 'no time order' check does this).
    """
    if in_time_order:
        txns = txns.sort_values("timestamp", kind="stable")  # stable: same-time payments keep row order
    queues = defaultdict(deque)  # account_id -> deque of [txn_id, amount left, time]
    rows = []
    for tid, ts, src, dst, amt in zip(txns["txn_id"], txns["timestamp"], txns["from_account"],
                                      txns["to_account"], txns["amount"]):
        if src != CASH_ACCOUNT:  # a cash deposit has no sender queue
            for in_tid, part, in_time in spend(queues[src], amt):
                rows.append((src, in_tid, tid, round(part, 2), in_time, ts))
        if dst != CASH_ACCOUNT:  # an ATM withdrawal leaves the system, so CASH gets no lot
            queues[dst].append([tid, amt, ts])
    return pd.DataFrame(rows, columns=FLOW_COLUMNS)
