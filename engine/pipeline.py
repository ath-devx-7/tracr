"""Runs every engine stage on one dataset folder and saves the tables the app reads. The app only calls this module.

Usage: python -m engine.pipeline data/generated
"""
import sys
from pathlib import Path

import pandas as pd

from engine import models
from engine.cases import build_cases
from engine.detectors.group import find_communities
from engine.evaluation import MODELS_DIR, rule_signals
from engine.explain import innocent_checks
from engine.features import measure
from engine.ingest import load_dataset
from engine.propagation import propagate
from engine.scoring import score_accounts
from engine.tracing import trace

OUTPUT_DIR = Path(__file__).resolve().parent.parent / "data" / "output"
# Every table run() returns and saves (features are kept so the case page can ask SHAP for reasons)
OUTPUT_TABLES = ["accounts", "txns", "features", "signals", "communities", "ai", "checks", "scores", "cases",
                 "members", "exposure"]


def ai_scores(features, signals, models_dir, model_name):
    """XGBoost and Isolation Forest percentiles (0-100) for every features snapshot, from the saved models."""
    forest, booster = models.load(models_dir, model_name)
    return pd.DataFrame({"account_id": features["account_id"], "time": features["time"],
                         "xgb": models.xgb_scores(booster, models.model_inputs(features, signals)),
                         "iforest": models.forest_scores(forest, models.measurement_inputs(features))})


def run(folder, out_dir, models_dir=MODELS_DIR, model_name="generated"):
    """Run every stage on <folder>/transactions.csv and accounts.csv; save each table as <out_dir>/<name>.parquet."""
    accounts, txns = load_dataset(folder)
    flows = trace(txns)
    features = measure(txns, accounts, flows)
    signals = rule_signals(features, txns, flows, accounts)
    ai = ai_scores(features, signals, models_dir, model_name)
    checks = innocent_checks(txns)
    scores = score_accounts(txns, signals, ai, checks)
    cases, members = build_cases(scores, signals, checks, txns)
    outputs = {"accounts": accounts, "txns": txns, "features": features, "signals": signals,
               "communities": find_communities(txns), "ai": ai, "checks": checks, "scores": scores,
               "cases": cases, "members": members, "exposure": propagate(txns, scores)}
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, table in outputs.items():
        table.to_parquet(out_dir / f"{name}.parquet", index=False)
    return outputs


def load(out_dir):
    """Read back every table run() saved in `out_dir`."""
    return {name: pd.read_parquet(Path(out_dir) / f"{name}.parquet") for name in OUTPUT_TABLES}


if __name__ == "__main__":
    source = Path(sys.argv[1])
    run(source, OUTPUT_DIR / source.name)
