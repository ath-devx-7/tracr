"""Stage 1: load and validate input CSVs, and convert IBM AML HI-Small files into our schema."""
import io
from pathlib import Path

import numpy as np
import pandas as pd

from engine.evaluation import save_labels
from engine.schema import (ACCOUNT_COLUMNS, CASH_ACCOUNT, CHANNELS, DATE_FORMAT, LABEL_COLUMNS,
                           TIMESTAMP_FORMAT, TXN_COLUMNS)

RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"
IBM_OUT_DIR = RAW_DIR / "ibm"
IBM_TRANS_FILE = "HI-Small_Trans.csv"
IBM_ACCOUNTS_FILE = "HI-Small_accounts.csv"
IBM_PATTERNS_FILE = "HI-Small_Patterns.txt"

# Our names for the IBM Trans columns (the file has two columns both called "Account")
IBM_TXN_COLUMNS = ["timestamp", "from_bank", "from_acct", "to_bank", "to_acct", "amount_received",
                   "receiving_currency", "amount_paid", "payment_currency", "payment_format", "is_laundering"]
IBM_TIMESTAMP_FORMAT = "%Y/%m/%d %H:%M"

# IBM "Payment Format" -> our channel
IBM_CHANNELS = {"Cash": "CASH", "ACH": "NEFT", "Cheque": "NEFT", "Wire": "IMPS",
                "Credit Card": "UPI", "Reinvestment": "NEFT", "Bitcoin": "NEFT"}

# IBM "Entity Name" prefixes -> our account type (anything else is an individual)
COMPANY_PREFIXES = ("Corporation", "Partnership")
SHOP_PREFIXES = ("Sole Proprietorship",)


def validate(txns, accounts):
    """Split transactions into (good, rejected); rejected keeps the original columns plus a 'reason'."""
    required = [col for col in TXN_COLUMNS if col != "device_id"]  # device_id may be empty
    timestamps = pd.to_datetime(txns["timestamp"], format=TIMESTAMP_FORMAT, errors="coerce")
    amounts = pd.to_numeric(txns["amount"], errors="coerce")
    known = set(accounts["account_id"]) | {CASH_ACCOUNT}
    # Checks in order; a row gets the reason of the first check it fails
    checks = [
        (txns[required].isna().any(axis=1), "missing value"),
        (timestamps.isna(), "bad timestamp"),
        (~(amounts > 0), "amount not positive"),  # non-numeric amounts are NaN, which fails too
        (~txns["channel"].isin(CHANNELS), "unknown channel"),
        (txns["from_account"] == txns["to_account"], "same sender and receiver"),
        (~txns["from_account"].isin(known) | ~txns["to_account"].isin(known), "unknown account"),
        (txns["txn_id"].duplicated(), "duplicate txn_id"),  # the first copy is kept
    ]
    reason = np.select([mask for mask, _ in checks], [text for _, text in checks], default="")
    bad = reason != ""
    return txns[~bad], txns[bad].assign(reason=reason[bad])


def load_dataset(folder):
    """Read, validate and parse <folder>/transactions.csv and accounts.csv; write rejected rows to rejected.csv."""
    folder = Path(folder)
    accounts = pd.read_csv(folder / "accounts.csv", dtype=str)  # strings keep IDs like "A00001" intact
    good, rejected = validate(pd.read_csv(folder / "transactions.csv", dtype=str), accounts)
    rejected.to_csv(folder / "rejected.csv", index=False)
    accounts["opened_on"] = pd.to_datetime(accounts["opened_on"], format=DATE_FORMAT)
    txns = good.assign(timestamp=pd.to_datetime(good["timestamp"], format=TIMESTAMP_FORMAT),
                       amount=good["amount"].astype(float))
    return accounts, txns


def read_ibm_rows(source, header=None):
    """Read IBM-format payment lines (a file path or text buffer) with IDs as strings and amounts as floats."""
    rows = pd.read_csv(source, names=IBM_TXN_COLUMNS, header=header, dtype=str)  # header=0 replaces the file's header
    return rows.astype({"amount_received": float, "amount_paid": float})


def read_ibm_patterns(path):
    """Read HI-Small_Patterns.txt into payment rows tagged with their block's case_id and scenario."""
    lines, case_ids, scenarios = [], [], []
    block = 0
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if line.startswith("BEGIN"):
            block += 1
            # "BEGIN LAUNDERING ATTEMPT - FAN-OUT:  Max 16-degree Fan-Out" -> "fan_out"
            scenario = line.split(" - ", 1)[1].split(":")[0].strip().lower().replace("-", "_")
        elif line and not line.startswith("END"):
            lines.append(line)
            case_ids.append(f"ibm_{block:04d}")
            scenarios.append(scenario)
    rows = read_ibm_rows(io.StringIO("\n".join(lines)))
    return rows.assign(case_id=case_ids, scenario=scenarios)


def ibm_to_txns(raw):
    """Map raw IBM rows (with a txn_id column) to our transactions schema."""
    timestamps = pd.to_datetime(raw["timestamp"], format=IBM_TIMESTAMP_FORMAT, errors="coerce")
    return pd.DataFrame({
        "txn_id": raw["txn_id"],
        "timestamp": timestamps.dt.strftime(TIMESTAMP_FORMAT),
        "from_account": raw["from_bank"] + "_" + raw["from_acct"],
        "to_account": raw["to_bank"] + "_" + raw["to_acct"],
        "amount": raw["amount_paid"],  # no currency conversion
        "channel": raw["payment_format"].replace(IBM_CHANNELS),  # unknown formats stay as-is and get rejected
        "device_id": None,  # IBM has no device IDs
    })


def ibm_accounts(accounts_path, txns):
    """Build our accounts table: type from the IBM entity name, opened_on = date of the first payment."""
    sides = [txns[[col, "timestamp"]].rename(columns={col: "account_id"}) for col in ["from_account", "to_account"]]
    first_seen = pd.concat(sides).groupby("account_id")["timestamp"].min()
    info = pd.read_csv(accounts_path, dtype=str)
    # Join on the bank without leading zeros, in case the two files write bank IDs differently ("012" vs "12")
    info_key = info["Bank ID"].str.lstrip("0") + "_" + info["Account Number"]
    entity = info.set_axis(info_key)["Entity Name"]
    entity = entity[~entity.index.duplicated()]
    names = entity.reindex(first_seen.index.str.lstrip("0")).fillna("")  # missing from the file -> individual
    account_type = np.select([names.str.startswith(COMPANY_PREFIXES), names.str.startswith(SHOP_PREFIXES)],
                             ["company", "shop"], default="individual")
    return pd.DataFrame({
        "account_id": first_seen.index,
        "type": account_type,
        "opened_on": first_seen.str[:10].values,  # date part of "YYYY-MM-DD HH:MM:SS"
    })[ACCOUNT_COLUMNS]


def label_rows(payments):
    """Turn each labelled IBM payment into a sender row and a receiver row in LABEL_COLUMNS."""
    senders = payments.assign(account_id=payments["from_bank"] + "_" + payments["from_acct"], role="sender")
    receivers = payments.assign(account_id=payments["to_bank"] + "_" + payments["to_acct"], role="receiver")
    return pd.concat([senders, receivers])[LABEL_COLUMNS]


def ibm_labels(raw, patterns_path):
    """Build label rows: one case per pattern block, plus one case per laundering payment in no block."""
    blocks = read_ibm_patterns(patterns_path)
    # Match block lines on every column; if identical Trans rows exist, the first copy wins
    first_copies = raw.drop_duplicates(IBM_TXN_COLUMNS)
    in_blocks = blocks.merge(first_copies, on=IBM_TXN_COLUMNS)
    unassigned = raw[(raw["is_laundering"] == "1") & ~raw["txn_id"].isin(in_blocks["txn_id"])]
    unassigned = unassigned.assign(case_id=[f"ibm_u{n:05d}" for n in range(1, len(unassigned) + 1)],
                                   scenario="unassigned")
    return pd.concat([label_rows(in_blocks), label_rows(unassigned)]).drop_duplicates()


def convert_ibm(raw_dir=RAW_DIR, out_dir=IBM_OUT_DIR):
    """Convert IBM HI-Small files to transactions.csv, accounts.csv and rejected.csv in out_dir, and save labels."""
    raw_dir, out_dir = Path(raw_dir), Path(out_dir)
    raw = read_ibm_rows(raw_dir / IBM_TRANS_FILE, header=0)
    raw["txn_id"] = "IBM" + (raw.index + 1).astype(str)  # IBM has no IDs: use the row number
    txns = ibm_to_txns(raw)
    accounts = ibm_accounts(raw_dir / IBM_ACCOUNTS_FILE, txns)
    good, rejected = validate(txns, accounts)
    out_dir.mkdir(parents=True, exist_ok=True)
    good.to_csv(out_dir / "transactions.csv", index=False)
    accounts.to_csv(out_dir / "accounts.csv", index=False)
    rejected.to_csv(out_dir / "rejected.csv", index=False)
    labels = ibm_labels(raw, raw_dir / IBM_PATTERNS_FILE)
    # Drop labels on rejected payments, since those never reach the engine
    save_labels(labels[labels["txn_id"].isin(good["txn_id"])], "ibm")
