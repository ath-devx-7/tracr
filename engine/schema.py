"""Shared column names and allowed values for every engine module."""

# transactions.csv columns, in order
TXN_COLUMNS = ["txn_id", "timestamp", "from_account", "to_account", "amount", "channel", "device_id"]

# accounts.csv columns, in order
ACCOUNT_COLUMNS = ["account_id", "type", "opened_on"]

# Ground-truth label columns (only engine/evaluation saves or reads these files)
LABEL_COLUMNS = ["case_id", "scenario", "account_id", "role", "txn_id"]

CHANNELS = ["UPI", "IMPS", "NEFT", "ATM", "CASH"]
ACCOUNT_TYPES = ["individual", "shop", "company"]

# The missing side of a cash row: ATM withdrawal -> to_account, cash deposit -> from_account.
# Not listed in accounts.csv.
CASH_ACCOUNT = "CASH"

# UPI payments go up to Rs 1 lakh; bigger bank transfers use IMPS or NEFT
UPI_LIMIT = 100_000

TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S"
DATE_FORMAT = "%Y-%m-%d"

# FIFO tracing: the lot name for money already in an account before the data (its own funds)
OPENING_LOT = "OPENING"

# One row per detector hit. evidence = comma-separated txn IDs; reason = plain-English text.
SIGNAL_COLUMNS = ["account_id", "time", "family", "signal", "strength", "evidence", "reason"]
FAMILIES = ["volume", "flow", "group"]
