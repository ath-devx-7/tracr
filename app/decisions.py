"""Analyst decisions on cases, kept in a small SQLite file (data/decisions.sqlite) so they survive restarts."""
import os
import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd

DB = Path(os.environ.get("TRACR_DECISIONS", Path(__file__).resolve().parent.parent / "data" / "decisions.sqlite"))
CHOICES = ["Pattern confirmed, escalate", "Innocent explanation, close", "Needs more information"]
COLUMNS = ["case_id", "decision", "note", "saved_at"]


def connect():
    """Open the database, creating the decisions table the first time."""
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB)
    con.execute("CREATE TABLE IF NOT EXISTS decisions (case_id TEXT, decision TEXT, note TEXT, saved_at TEXT)")
    return con


def save(case_id, decision, note):
    """Record one decision for a case, with the time it was saved."""
    con = connect()
    con.execute("INSERT INTO decisions VALUES (?, ?, ?, ?)",
                (case_id, decision, note, datetime.now().isoformat(sep=" ", timespec="seconds")))
    con.commit()
    con.close()


def history(case_id):
    """All decisions saved for one case, newest first."""
    con = connect()
    rows = pd.read_sql_query("SELECT * FROM decisions WHERE case_id = ? ORDER BY saved_at DESC, rowid DESC", con,
                             params=(case_id,))
    con.close()
    return rows[COLUMNS]


def latest():
    """Map case_id -> its most recent decision."""
    con = connect()
    rows = pd.read_sql_query("SELECT case_id, decision FROM decisions ORDER BY saved_at, rowid", con)
    con.close()
    return dict(zip(rows["case_id"], rows["decision"]))  # later rows overwrite earlier ones
