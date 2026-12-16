"""tracr API: serves the pipeline's outputs to the React app (web/) and saves analyst decisions.

Run from the project folder:  uvicorn api.main:app --port 8000
After `npm run build` in web/, the same server also serves the built app at http://localhost:8000.
"""
import json
import os
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import decisions  # the same SQLite decisions file the Streamlit app uses
from engine import models, pipeline
from engine.evaluation import MODELS_DIR
from engine.explain import check_text

OUTPUT = Path(os.environ.get("TRACR_OUTPUT", pipeline.OUTPUT_DIR / "generated"))
MODELS = Path(os.environ.get("TRACR_MODELS", MODELS_DIR))
MODEL_NAME = os.environ.get("TRACR_MODEL", "generated")
WEB_DIST = Path(__file__).resolve().parent.parent / "web" / "dist"

PAYMENT_LIMIT = 500  # an account page lists at most this many of its latest payments
TRAIL_SIGNALS = {"layering_chain", "money_loop", "scatter_gather"}  # signals whose evidence is a traced money trail
# Evaluation tables in reading order (file name -> title)
EVALUATION_TABLES = {"systems": "Three systems compared", "rings_by_type": "Rings found by type",
                     "ablations": "Removing one part at a time", "sensitivity": "Cut-off and weights on validation",
                     "ibm_scale": "IBM HI-Small: time and memory"}

app = FastAPI(title="tracr API")


class Decision(BaseModel):
    """An analyst decision sent by the case page."""
    decision: str
    note: str = ""


@lru_cache
def outputs():
    """All pipeline tables (read once, then kept in memory)."""
    return pipeline.load(OUTPUT)


@lru_cache
def booster():
    """The saved XGBoost model, for SHAP reasons."""
    return models.load(MODELS, MODEL_NAME)[1]


def records(table):
    """A DataFrame as JSON-ready dicts: times as ISO text, missing values as None."""
    return json.loads(table.to_json(orient="records", date_format="iso"))


def ids(text):
    """Comma-separated IDs -> list."""
    return [part for part in str(text).split(",") if part]


def lines(text):
    """' | '-separated lines -> list."""
    return [line for line in str(text or "").split(" | ") if line]


def best_levels(scores):
    """Account -> its best level over all days (High beats Medium beats Low)."""
    return scores.groupby("account_id")["level"].agg(
        lambda levels: "High" if (levels == "High").any() else "Medium" if (levels == "Medium").any() else "Low")


def ring_json(kind, k, row, found, txns, best):
    """One ring as JSON: its members with their best level, and the payments behind it."""
    pays = txns.loc[ids(row["evidence"])].reset_index().sort_values("timestamp")
    return {"id": f"{kind}-{k + 1}", "kind": kind, "found": found.isoformat(), "score": float(row["score"]),
            "reason": row["reason"], "payments": records(pays),
            "members": [{"account_id": a, "level": best.get(a, "Low")} for a in row["members"]]}


def case_rows():
    """Every case with its number of High accounts and its latest analyst decision."""
    out = outputs()
    cases, members = out["cases"], out["members"]
    high = members[members["level"] == "High"].groupby("case_id").size()
    status = decisions.latest()
    table = cases.drop(columns="payments").assign(
        high_accounts=cases["case_id"].map(high).fillna(0).astype(int),
        n_payments=cases["payments"].map(lambda p: len(ids(p))),
        patterns=cases["patterns"].map(ids),
        decision=cases["payments"].map(lambda p: status.get(decisions.case_key(p))))
    return records(table)


@app.get("/api/meta")
def meta():
    """What the app is showing: dataset, size, period, when the pipeline ran, and how many cases await review."""
    out = outputs()
    txns, cases = out["txns"], out["cases"]
    status = decisions.latest()
    ran = datetime.fromtimestamp((OUTPUT / "cases.parquet").stat().st_mtime)
    return {"dataset": OUTPUT.name, "accounts": len(out["accounts"]), "payments": len(txns),
            "first_payment": txns["timestamp"].min().isoformat(), "last_payment": txns["timestamp"].max().isoformat(),
            "pipeline_ran": ran.isoformat(timespec="minutes"), "cases": len(cases),
            "not_reviewed": int(sum(decisions.case_key(p) not in status for p in cases["payments"]))}


@app.get("/api/overview")
def overview():
    """Numbers for the overview: levels, High accounts per day, patterns across cases and the evaluation summary."""
    out = outputs()
    scores, cases = out["scores"], out["cases"]
    best = best_levels(scores)
    per_day = scores[scores["level"] == "High"].groupby("midnight")["account_id"].nunique()
    days = pd.date_range(scores["midnight"].min(), scores["midnight"].max(), freq="D")
    per_day = per_day.reindex(days, fill_value=0)  # days with no High account show as 0, not as a gap
    patterns = pd.Series([p for text in cases["patterns"] for p in ids(text)]).value_counts()
    systems = OUTPUT.parent / "evaluation" / "systems.csv"
    return {"levels": {level: int((best == level).sum()) for level in ["High", "Medium", "Low"]},
            "money_in_cases": float(cases["money"].sum()),
            "high_per_day": [{"day": day.date().isoformat(), "high": int(n)} for day, n in per_day.items()],
            "patterns": [{"pattern": p, "cases": int(n)} for p, n in patterns.items()],
            "systems": records(pd.read_csv(systems)) if systems.exists() else []}


@app.get("/api/cases")
def cases_list():
    """The case queue, highest review priority first."""
    return case_rows()


@app.get("/api/cases/{case_id}")
def case_detail(case_id: str):
    """One case: its accounts with reasons and checks, its payments (trail payments marked) and its decisions."""
    out = outputs()
    found = out["cases"][out["cases"]["case_id"] == case_id]
    if found.empty:
        raise HTTPException(404, f"No case {case_id}")
    case = found.iloc[0]
    members = out["members"][out["members"]["case_id"] == case_id]
    payment_ids = ids(case["payments"])
    pays = out["txns"].set_index("txn_id").loc[payment_ids].reset_index().sort_values("timestamp")
    # Payments that belong to a traced trail (chain, loop or scatter-gather) of this case's accounts
    signals = out["signals"]
    trail = signals[signals["account_id"].isin(members["account_id"]) & signals["signal"].isin(TRAIL_SIGNALS)]
    trail_ids = {t for proof in trail["evidence"] for t in ids(proof)}
    exposure = out["exposure"].groupby("account_id")["exposure"].max()
    accounts = [{"account_id": row["account_id"], "score": row["score"], "level": row["level"],
                 "reasons": lines(row["reasons"]), "innocent_checks": lines(row["innocent_checks"]),
                 "exposure": float(exposure.get(row["account_id"], 0.0))} for _, row in members.iterrows()]
    summary = next(row for row in case_rows() if row["case_id"] == case_id)
    return {"case": summary, "accounts": accounts,
            "payments": records(pays.assign(trail=pays["txn_id"].isin(trail_ids))),
            "decisions": records(decisions.history(decisions.case_key(case["payments"]))), "choices": decisions.CHOICES}


@app.post("/api/cases/{case_id}/decision")
def save_decision(case_id: str, body: Decision):
    """Save an analyst decision on a case and return the case's decision history."""
    cases = outputs()["cases"]
    found = cases[cases["case_id"] == case_id]
    if found.empty:
        raise HTTPException(404, f"No case {case_id}")
    if body.decision not in decisions.CHOICES:
        raise HTTPException(400, f"Decision must be one of: {', '.join(decisions.CHOICES)}")
    key = decisions.case_key(found.iloc[0]["payments"])
    decisions.save(key, case_id, body.decision, body.note.strip())
    return records(decisions.history(key))


@app.get("/api/rings")
def rings():
    """Suspicious groups (communities scoring 50+, each on its best day) and money loops, with their payments."""
    out = outputs()
    signals, txns = out["signals"], out["txns"].set_index("txn_id")
    best = best_levels(out["scores"])
    flagged = signals[signals["signal"] == "community"].merge(
        out["communities"], left_on=["account_id", "time"], right_on=["account_id", "midnight"])
    groups = flagged.groupby(["midnight", "community"]).agg(
        members=("account_id", lambda a: sorted(a)), score=("strength", "max"), reason=("reason", "first"),
        evidence=("evidence", "first")).reset_index()
    groups["key"] = groups["members"].map(",".join)
    groups = groups.sort_values("score", ascending=False, kind="stable").drop_duplicates("key")  # best day only
    loops = signals[signals["signal"] == "money_loop"].groupby("evidence").agg(
        members=("account_id", lambda a: sorted(set(a))), score=("strength", "max"), reason=("reason", "first"),
        time=("time", "max")).reset_index().sort_values("score", ascending=False, kind="stable")
    return ([ring_json("group", k, row, row["midnight"], txns, best) for k, (_, row) in enumerate(groups.iterrows())]
            + [ring_json("loop", k, row, row["time"], txns, best) for k, (_, row) in enumerate(loops.iterrows())])


@app.get("/api/accounts")
def accounts_list():
    """Every account with a score, highest best score first."""
    out = outputs()
    scores, members = out["scores"], out["members"]
    best = scores.sort_values("score", ascending=False, kind="stable").drop_duplicates("account_id")
    high = set(scores.loc[scores["level"] == "High", "account_id"])
    in_cases = members.groupby("account_id")["case_id"].agg(list)
    info = out["accounts"].set_index("account_id")
    return [{"account_id": a, "type": info.at[a, "type"], "best_score": float(s),
             "level": "High" if a in high else level, "cases": in_cases.get(a, [])}
            for a, s, level in zip(best["account_id"], best["score"], best["level"])]


@app.get("/api/accounts/{account_id}")
def account_detail(account_id: str):
    """One account: details, score and exposure per day, signals with payment IDs, checks and latest payments."""
    out = outputs()
    info = out["accounts"][out["accounts"]["account_id"] == account_id]
    if info.empty:
        raise HTTPException(404, f"No account {account_id}")
    info = info.iloc[0]
    own = out["scores"][out["scores"]["account_id"] == account_id].sort_values("midnight")
    exposure = out["exposure"][out["exposure"]["account_id"] == account_id]
    series = own[["midnight", "score", "level"]].merge(exposure, on="midnight", how="outer").sort_values("midnight")
    signals = out["signals"][out["signals"]["account_id"] == account_id].sort_values("time", ascending=False)
    txns = out["txns"]
    pays = txns[(txns["from_account"] == account_id) | (txns["to_account"] == account_id)]
    pays = pays.sort_values("timestamp", ascending=False)
    checks = []
    if not own.empty:
        best_day = own.loc[own["score"].idxmax(), "midnight"]
        row = out["checks"][(out["checks"]["account_id"] == account_id) & (out["checks"]["midnight"] == best_day)]
        checks = check_text(row.iloc[0]) if len(row) else []
    level = None if own.empty else ("High" if (own["level"] == "High").any() else own.loc[own["score"].idxmax(), "level"])
    members = out["members"]
    return {"account_id": account_id, "type": info["type"], "opened_on": info["opened_on"].date().isoformat(),
            "best_score": None if own.empty else float(own["score"].max()), "level": level,
            "cases": members.loc[members["account_id"] == account_id, "case_id"].tolist(),
            "series": records(series[["midnight", "score", "exposure"]]),
            "signals": records(signals.assign(evidence=signals["evidence"].map(ids))),
            "checks": checks, "payments": records(pays.head(PAYMENT_LIMIT)), "total_payments": len(pays)}


@app.get("/api/accounts/{account_id}/why")
def account_why(account_id: str):
    """SHAP reasons: the inputs that raised this account's XGBoost score most, at its highest-scoring hour."""
    out = outputs()
    ai = out["ai"][out["ai"]["account_id"] == account_id]
    if ai.empty:
        raise HTTPException(404, f"No AI score for {account_id}")
    snapshot = ai.loc[ai["xgb"].idxmax(), "time"]
    feats = out["features"]
    rows = feats[(feats["account_id"] == account_id) & (feats["time"] == snapshot)]
    reasons = models.explain(booster(), models.model_inputs(rows, out["signals"]))
    return {"time": snapshot.isoformat(), "xgb": float(ai["xgb"].max()),
            "reasons": records(reasons[["input", "value", "contribution"]])}


@app.get("/api/evaluation")
def evaluation():
    """Every evaluation table that exists, in reading order."""
    folder = OUTPUT.parent / "evaluation"
    tables = []
    for name, title in EVALUATION_TABLES.items():
        path = folder / f"{name}.csv"
        if path.exists():
            table = pd.read_csv(path, keep_default_na=False)  # empty cells stay "" rather than NaN
            tables.append({"name": name, "title": title, "columns": list(table.columns), "rows": records(table)})
    return tables


# The built React app (web/dist), when it exists: its files, and index.html for every other page address
if WEB_DIST.exists():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def web_app(path: str):
        """Serve a file from the built app, or index.html so the app's own router shows the page."""
        file = WEB_DIST / path
        if path and file.is_file():
            return FileResponse(file)
        return FileResponse(WEB_DIST / "index.html")
