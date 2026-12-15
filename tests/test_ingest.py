"""Tests for engine/ingest.py: validation, load_dataset and the IBM HI-Small converter."""
import pandas as pd

import engine.evaluation
from engine.ingest import convert_ibm, load_dataset, validate
from engine.schema import CASH_ACCOUNT, TXN_COLUMNS

ACCOUNTS = pd.DataFrame({"account_id": ["A1", "A2"], "type": ["individual", "shop"], "opened_on": ["2026-01-01"] * 2})


def make_txns(rows):
    """Build a string transactions DataFrame from (txn_id, timestamp, from, to, amount, channel, device) tuples."""
    return pd.DataFrame(rows, columns=TXN_COLUMNS, dtype=str)


def test_validate_rejects_each_bad_kind_with_reason():
    """Each bad row gets its own reason; good rows (empty device, CASH sentinel) are kept."""
    txns = make_txns([
        ("T1", "2026-01-02 10:00:00", "A1", "A2", "100", "UPI", "D1"),     # good
        ("T2", "2026-01-02 10:00:00", "A1", "A2", "100", "UPI", None),     # good, empty device
        ("T3", "2026-01-02 10:00:00", "A1", CASH_ACCOUNT, "100", "ATM", None),  # good, ATM withdrawal
        ("T4", None, "A1", "A2", "100", "UPI", "D1"),                      # missing timestamp
        ("T5", "yesterday", "A1", "A2", "100", "UPI", "D1"),               # bad timestamp
        ("T6", "2026-01-02 10:00:00", "A1", "A2", "0", "UPI", "D1"),       # zero amount
        ("T7", "2026-01-02 10:00:00", "A1", "A2", "abc", "UPI", "D1"),     # non-numeric amount
        ("T8", "2026-01-02 10:00:00", "A1", "A2", "100", "PAYPAL", "D1"),  # unknown channel
        ("T9", "2026-01-02 10:00:00", "A1", "A1", "100", "UPI", "D1"),     # same sender and receiver
        ("T10", "2026-01-02 10:00:00", "A1", "ZZ", "100", "UPI", "D1"),    # unknown account
        ("T1", "2026-01-02 11:00:00", "A2", "A1", "50", "UPI", "D1"),      # duplicate txn_id
    ])
    good, rejected = validate(txns, ACCOUNTS)

    assert list(good["txn_id"]) == ["T1", "T2", "T3"]
    reasons = dict(zip(rejected["txn_id"] + "@" + rejected["timestamp"].fillna(""), rejected["reason"]))
    assert reasons == {
        "T4@": "missing value",
        "T5@yesterday": "bad timestamp",
        "T6@2026-01-02 10:00:00": "amount not positive",
        "T7@2026-01-02 10:00:00": "amount not positive",
        "T8@2026-01-02 10:00:00": "unknown channel",
        "T9@2026-01-02 10:00:00": "same sender and receiver",
        "T10@2026-01-02 10:00:00": "unknown account",
        "T1@2026-01-02 11:00:00": "duplicate txn_id",
    }
    # Rejected rows keep the original columns plus the reason
    assert list(rejected.columns) == TXN_COLUMNS + ["reason"]


def test_load_dataset_parses_types_and_writes_rejected(tmp_path):
    """load_dataset returns parsed data, keeps IDs as strings and writes rejected.csv."""
    ACCOUNTS.assign(account_id=["A00001", "A00002"]).to_csv(tmp_path / "accounts.csv", index=False)
    make_txns([
        ("T1", "2026-01-02 10:00:00", "A00001", "A00002", "100.5", "UPI", None),
        ("T2", "2026-01-02 10:05:00", "A00001", "A00001", "100", "UPI", None),
    ]).to_csv(tmp_path / "transactions.csv", index=False)

    accounts, txns = load_dataset(tmp_path)

    assert list(txns["txn_id"]) == ["T1"]
    assert txns["from_account"].iloc[0] == "A00001"
    assert txns["timestamp"].iloc[0] == pd.Timestamp("2026-01-02 10:00:00")
    assert txns["amount"].iloc[0] == 100.5
    assert pd.isna(txns["device_id"].iloc[0])
    assert accounts["opened_on"].iloc[0] == pd.Timestamp("2026-01-01")
    rejected = pd.read_csv(tmp_path / "rejected.csv", dtype=str)
    assert list(rejected["txn_id"]) == ["T2"]
    assert rejected["reason"].iloc[0] == "same sender and receiver"


# Tiny hand-made files in the IBM HI-Small format (note the duplicate "Account" header)
IBM_TRANS = """Timestamp,From Bank,Account,To Bank,Account,Amount Received,Receiving Currency,Amount Paid,Payment Currency,Payment Format,Is Laundering
2022/09/01 00:20,010,8000EBD30,010,8000EBD30,3697.34,US Dollar,3697.34,US Dollar,Reinvestment,1
2022/09/01 00:06,021174,800737690,012,80011F990,2848.96,Euro,2848.96,Euro,ACH,1
2022/09/01 00:07,021174,800737690,020,80020C5B0,1000.00,Euro,1100.00,US Dollar,Wire,1
2022/09/02 10:15,012,80011F990,0110,8000A1B20,500.00,US Dollar,500.00,US Dollar,Cash,0
2022/09/03 11:00,020,80020C5B0,021174,800737690,200.00,US Dollar,200.00,US Dollar,Credit Card,1
2022/09/03 12:00,0110,8000A1B20,012,80011F990,50.00,US Dollar,50.00,US Dollar,Cheque,0
2022/09/04 09:00,012,80011F990,020,80020C5B0,300.0,US Dollar,300.0,US Dollar,ACH,1
2022/09/04 09:00,012,80011F990,020,80020C5B0,300.0,US Dollar,300.0,US Dollar,ACH,1
"""

# Bank ID "12" has no leading zero here on purpose, to check the join still works
IBM_ACCOUNTS = """Bank Name,Bank ID,Account Number,Entity ID,Entity Name
First Bank #1,021174,800737690,E1,Corporation #33520
Second Bank #2,12,80011F990,E2,Sole Proprietorship #50438
Third Bank #3,020,80020C5B0,E3,Partnership #12
Fourth Bank #4,0110,8000A1B20,E4,Person #77
Fifth Bank #5,999,DEADBEEF,E5,Corporation #1
"""

# Amounts written as 300.00 here but 300.0 in the Trans file: still the same payment
IBM_PATTERNS = """BEGIN LAUNDERING ATTEMPT - FAN-OUT:  Max 16-degree Fan-Out
2022/09/01 00:06,021174,800737690,012,80011F990,2848.96,Euro,2848.96,Euro,ACH,1
2022/09/01 00:07,021174,800737690,020,80020C5B0,1000.00,Euro,1100.00,US Dollar,Wire,1
END LAUNDERING ATTEMPT - FAN-OUT

BEGIN LAUNDERING ATTEMPT - SCATTER-GATHER
2022/09/04 09:00,012,80011F990,020,80020C5B0,300.00,US Dollar,300.00,US Dollar,ACH,1
END LAUNDERING ATTEMPT - SCATTER-GATHER
"""


def run_ibm(tmp_path, monkeypatch):
    """Write the tiny IBM files, convert them, and return (txns, accounts, rejected, labels)."""
    raw, out, label_dir = tmp_path / "raw", tmp_path / "ibm", tmp_path / "labels"
    raw.mkdir()
    (raw / "HI-Small_Trans.csv").write_text(IBM_TRANS)
    (raw / "HI-Small_accounts.csv").write_text(IBM_ACCOUNTS)
    (raw / "HI-Small_Patterns.txt").write_text(IBM_PATTERNS)
    monkeypatch.setattr(engine.evaluation, "ANSWERS_DIR", label_dir)

    convert_ibm(raw, out)

    read = lambda path: pd.read_csv(path, dtype=str)
    labels = read(label_dir / engine.evaluation.ANSWER_FILES["ibm"])
    return read(out / "transactions.csv"), read(out / "accounts.csv"), read(out / "rejected.csv"), labels


def test_convert_ibm_transactions(tmp_path, monkeypatch):
    """IDs, timestamps, amounts and channels follow the approved mapping."""
    txns, _, rejected, _ = run_ibm(tmp_path, monkeypatch)
    by_id = txns.set_index("txn_id")

    # Row 1 pays itself (a reinvestment), so validation rejects it
    assert list(rejected["txn_id"]) == ["IBM1"]
    assert rejected["reason"].iloc[0] == "same sender and receiver"
    assert list(txns["txn_id"]) == ["IBM2", "IBM3", "IBM4", "IBM5", "IBM6", "IBM7", "IBM8"]

    assert by_id.loc["IBM2", "from_account"] == "021174_800737690"
    assert by_id.loc["IBM2", "to_account"] == "012_80011F990"
    assert by_id.loc["IBM2", "timestamp"] == "2022-09-01 00:06:00"
    assert float(by_id.loc["IBM3", "amount"]) == 1100.0  # Amount Paid, not Amount Received
    channels = dict(zip(txns["txn_id"], txns["channel"]))
    assert channels == {"IBM2": "NEFT", "IBM3": "IMPS", "IBM4": "CASH", "IBM5": "UPI",
                        "IBM6": "NEFT", "IBM7": "NEFT", "IBM8": "NEFT"}
    assert rejected["channel"].iloc[0] == "NEFT"  # Reinvestment
    # Cash rows keep both real accounts, and IBM has no device IDs
    assert by_id.loc["IBM4", "to_account"] == "0110_8000A1B20"
    assert txns["device_id"].isna().all()


def test_convert_ibm_accounts(tmp_path, monkeypatch):
    """Entity name sets the type; opened_on is the first payment date; unpaid accounts are dropped."""
    _, accounts, _, _ = run_ibm(tmp_path, monkeypatch)
    by_id = accounts.set_index("account_id")

    assert by_id["type"].to_dict() == {
        "010_8000EBD30": "individual",     # not in the accounts file
        "0110_8000A1B20": "individual",    # "Person #77"
        "012_80011F990": "shop",           # Sole Proprietorship (Bank ID "12" in the accounts file)
        "020_80020C5B0": "company",        # Partnership
        "021174_800737690": "company",     # Corporation
    }
    assert by_id.loc["0110_8000A1B20", "opened_on"] == "2022-09-02"
    assert by_id.loc["021174_800737690", "opened_on"] == "2022-09-01"


def test_convert_ibm_labels(tmp_path, monkeypatch):
    """Each pattern block is one case; unassigned laundering payments get their own case."""
    real_file = engine.evaluation.ANSWERS_DIR / engine.evaluation.ANSWER_FILES["ibm"]
    real_before = real_file.stat().st_mtime if real_file.exists() else None

    _, _, _, labels = run_ibm(tmp_path, monkeypatch)
    rows = set(labels.itertuples(index=False, name=None))

    assert rows == {
        ("ibm_0001", "fan_out", "021174_800737690", "sender", "IBM2"),
        ("ibm_0001", "fan_out", "012_80011F990", "receiver", "IBM2"),
        ("ibm_0001", "fan_out", "021174_800737690", "sender", "IBM3"),
        ("ibm_0001", "fan_out", "020_80020C5B0", "receiver", "IBM3"),
        # Identical rows IBM7 and IBM8: the block line matches the first copy
        ("ibm_0002", "scatter_gather", "012_80011F990", "sender", "IBM7"),
        ("ibm_0002", "scatter_gather", "020_80020C5B0", "receiver", "IBM7"),
        ("ibm_u00002", "unassigned", "020_80020C5B0", "sender", "IBM5"),
        ("ibm_u00002", "unassigned", "021174_800737690", "receiver", "IBM5"),
        ("ibm_u00003", "unassigned", "012_80011F990", "sender", "IBM8"),
        ("ibm_u00003", "unassigned", "020_80020C5B0", "receiver", "IBM8"),
    }
    # IBM1 is laundering but pays itself, so it is rejected and its label (ibm_u00001) is dropped
    assert "IBM1" not in set(labels["txn_id"])
    # The real label folder was not touched
    assert (real_file.stat().st_mtime if real_file.exists() else None) == real_before
