"""Analyst decisions on cases, kept in a small SQLite file (data/decisions.sqlite) so they survive restarts.

Case IDs (C001, C002...) are renumbered every time the pipeline runs, so decisions are stored against a stable key:
the case's first payment ID. The case ID at the time of saving is kept too, for the record.
"""
import os
import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd

DB = Path(os.environ.get("TRACR_DECISIONS", Path(__file__).resolve().parent.parent / "data" / "decisions.sqlite"))
CHOICES = ["Pattern confirmed, escalate", "Innocent explanation, close", "Needs more information"]
COLUMNS = ["case_id", "decision", "note", "saved_at"]


def case_key(payments):
    """A case's stable key: its first payment ID (a case's payments are listed oldest first)."""
    return payments.split(",")[0]


def connect():
    """Open the database, creating the decisions table the first time."""
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB)
    con.execute("CREATE TABLE IF NOT EXISTS case_decisions "
                "(case_key TEXT, case_id TEXT, decision TEXT, note TEXT, saved_at TEXT)")
    return con


def save(key, case_id, decision, note):
    """Record one decision for a case (by its stable key), with the case ID shown and the time it was saved."""
    con = connect()
    con.execute("INSERT INTO case_decisions VALUES (?, ?, ?, ?, ?)",
                (key, case_id, decision, note, datetime.now().isoformat(sep=" ", timespec="seconds")))
    con.commit()
    con.close()


def history(key):
    """All decisions saved for one case, newest first."""
    con = connect()
    rows = pd.read_sql_query("SELECT * FROM case_decisions WHERE case_key = ? ORDER BY saved_at DESC, rowid DESC",
                             con, params=(key,))
    con.close()
    return rows[COLUMNS]


def latest():
    """Map case key -> its most recent decision."""
    con = connect()
    rows = pd.read_sql_query("SELECT case_key, decision FROM case_decisions ORDER BY saved_at, rowid", con)
    con.close()
    return dict(zip(rows["case_key"], rows["decision"]))  # later rows overwrite earlier ones
