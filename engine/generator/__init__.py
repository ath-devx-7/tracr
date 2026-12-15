"""Synthetic bank generator: normal activity, innocent look-alikes and planted fraud."""
import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from engine.evaluation import save_labels
from engine.generator import fraud, lookalikes, normal
from engine.schema import ACCOUNT_COLUMNS, CASH_ACCOUNT, DATE_FORMAT, LABEL_COLUMNS, TIMESTAMP_FORMAT, TXN_COLUMNS

START = datetime.datetime(2026, 10, 1)
DAYS = 60
N_ACCOUNTS = 5_000
PER_TYPE = 6  # cases of each fraud type and each look-alike type
RESERVED_ACCOUNTS = 300  # room left for look-alike and fraud accounts, so the total stays under N_ACCOUNTS
OUTPUT_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "generated"


def generate(seed=42, n_accounts=N_ACCOUNTS):
    """Build the whole dataset and return (accounts, txns, labels) DataFrames with final IDs."""
    rng = np.random.default_rng(seed)
    accounts, txns = normal.build(rng, n_accounts - RESERVED_ACCOUNTS, START, DAYS)
    normal_accounts = list(accounts)
    labels = []
    # Look-alikes and fraud reuse normal people (customers, victims), so they get the normal list
    for part in (lookalikes, fraud):
        new_accounts, new_txns, new_labels = part.build(rng, normal_accounts, START, DAYS, PER_TYPE)
        accounts += new_accounts
        txns += new_txns
        labels += new_labels
    return rename_ids(rng, accounts, txns, labels)


def rename_ids(rng, accounts, txns, labels):
    """Swap temporary IDs for final ones: shuffled A/D IDs (so order leaks nothing) and T IDs in time order."""
    accounts = pd.DataFrame(accounts)
    txns = pd.DataFrame(txns).sort_values(["timestamp", "txn_id"], kind="stable").reset_index(drop=True)
    labels = pd.DataFrame(labels, columns=LABEL_COLUMNS)

    account_map = make_map(rng.permutation(accounts["account_id"].to_numpy()), "A{:05d}")
    account_map[CASH_ACCOUNT] = CASH_ACCOUNT
    all_devices = pd.concat([accounts["device_id"], txns["device_id"]])
    device_map = make_map(rng.permutation(sorted(set(all_devices) - {""})), "D{:05d}")
    device_map[""] = ""  # ATM and cash rows have no device
    txn_map = make_map(txns["txn_id"], "T{:07d}")

    accounts["account_id"] = accounts["account_id"].map(account_map)
    for column in ("from_account", "to_account"):
        txns[column] = txns[column].map(account_map)
    txns["device_id"] = txns["device_id"].map(device_map)
    txns["txn_id"] = txns["txn_id"].map(txn_map)
    labels["account_id"] = labels["account_id"].map(account_map)
    labels["txn_id"] = labels["txn_id"].map(txn_map)
    return accounts[ACCOUNT_COLUMNS], txns[TXN_COLUMNS], labels


def make_map(old_ids, pattern):
    """Map each old ID to a new numbered ID (1, 2, 3...) in the given order."""
    return {old: pattern.format(i + 1) for i, old in enumerate(old_ids)}


def write_files(seed=42):
    """Generate the dataset, save accounts and payments to data/generated/, and hand labels to evaluation."""
    accounts, txns, labels = generate(seed)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    accounts.to_csv(OUTPUT_DIR / "accounts.csv", index=False, date_format=DATE_FORMAT)
    txns.to_csv(OUTPUT_DIR / "transactions.csv", index=False, date_format=TIMESTAMP_FORMAT)
    save_labels(labels, "generated")
