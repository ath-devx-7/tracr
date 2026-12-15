"""Evaluation code. The only engine module allowed to touch data/answers/."""
from pathlib import Path

import numpy as np
import pandas as pd

from engine import models
from engine.detectors import flow, group, volume
from engine.features import measure
from engine.schema import LABEL_COLUMNS, SIGNAL_COLUMNS
from engine.tracing import trace

ANSWERS_DIR = Path(__file__).resolve().parent.parent / "data" / "answers"
MODELS_DIR = Path(__file__).resolve().parent.parent / "data" / "models"

# Which file each data source's labels go to
ANSWER_FILES = {"generated": "answers.csv", "ibm": "ibm_answers.csv"}

# Roles on the fraud side (label 1). Victims, senders and sources in our data may be innocent, so they stay 0.
FRAUD_ROLES = {"generated": {"collector", "mule", "exit", "layer", "sink", "member", "middle", "dormant", "slow_mule"},
               "ibm": {"sender", "receiver"}}
CASE_SPAN_AFTER = pd.Timedelta(hours=24)  # snapshots up to 24h after a case's last payment still count as fraud

PARTS = ["train", "validation", "test"]
SPLIT = [0.6, 0.2, 0.2]
SPLIT_SEED = 42
HELD_OUT_SCENARIO = "scatter_gather"  # never trained on, in both datasets: tests an unseen fraud type
IBM_TRAIN_PAYMENTS = 2_000_000        # models train on the first 2M IBM payments (all of it needs too much memory)


def save_labels(labels, source):
    """Write ground-truth label rows (a DataFrame) for 'generated' or 'ibm' data into data/answers/."""
    ANSWERS_DIR.mkdir(parents=True, exist_ok=True)
    labels[LABEL_COLUMNS].to_csv(ANSWERS_DIR / ANSWER_FILES[source], index=False)


def load_answers(source):
    """Read the ground-truth label rows for 'generated' or 'ibm' data."""
    return pd.read_csv(ANSWERS_DIR / ANSWER_FILES[source], dtype=str)


def snapshot_labels(features, case_labels, txns, source):
    """0/1 per features row: 1 for a fraud-side account from its case's first payment to 24h after its last.

    Label rows whose payment is not in `txns` are skipped (IBM training loads only the first 2M payments).
    """
    times = case_labels["txn_id"].map(txns.set_index("txn_id")["timestamp"])
    spans = case_labels.assign(t=times).dropna(subset=["t"]).groupby("case_id")["t"].agg(["min", "max"])
    fraud = case_labels[case_labels["role"].isin(FRAUD_ROLES[source])][["case_id", "account_id"]].drop_duplicates()
    fraud = fraud.join(spans, on="case_id", how="inner")
    rows = features[["account_id", "time"]].reset_index().merge(fraud, on="account_id")
    inside = rows[(rows["time"] >= rows["min"]) & (rows["time"] <= rows["max"] + CASE_SPAN_AFTER)]
    return pd.Series(features.index.isin(inside["index"]).astype(int), index=features.index)


def split_parts(normal_accounts, case_labels):
    """Map account -> 'train' / 'validation' / 'test'.

    Cases are split 60/20/20 within each scenario, so a whole case stays in one part; the held-out scenario goes
    only to test. An account in several cases follows its first case (in case_id order). Accounts in no case are
    split 60/20/20 at random.
    """
    rng = np.random.default_rng(SPLIT_SEED)
    case_part = {}
    cases = case_labels.drop_duplicates("case_id").sort_values("case_id")
    for scenario, group_cases in cases.groupby("scenario"):
        ids = list(rng.permutation(group_cases["case_id"]))
        n_train, n_validation = round(SPLIT[0] * len(ids)), round(SPLIT[1] * len(ids))
        for k, case_id in enumerate(ids):
            if scenario == HELD_OUT_SCENARIO:
                case_part[case_id] = "test"
            else:
                case_part[case_id] = "train" if k < n_train else "validation" if k < n_train + n_validation else "test"
    parts = {}
    ordered = case_labels.sort_values("case_id", kind="stable")
    for case_id, account in zip(ordered["case_id"], ordered["account_id"]):
        parts.setdefault(account, case_part[case_id])  # keeps the first case's part
    parts.update(zip(normal_accounts, rng.choice(PARTS, size=len(normal_accounts), p=SPLIT)))
    return parts


def rule_signals(features, txns, flows, accounts):
    """Volume, flow and group signals for one dataset."""
    communities = group.find_communities(txns)
    found = pd.concat([volume.detect(features, txns, accounts),
                       flow.detect(features, txns, flows, accounts, communities)], ignore_index=True)
    return pd.concat([found, group.detect(txns, accounts, found, communities)], ignore_index=True)


def train_models(source, accounts, txns, folder=MODELS_DIR):
    """Train Isolation Forest and XGBoost on the training part of 'generated' or 'ibm' data and save them.

    IBM uses only its first 2M payments and gets no rule signals (the rule checks take hours on IBM), so its
    XGBoost uses measurements only. Returns (features, inputs, labels, parts) so validation and test can be checked.
    """
    if source == "ibm":
        txns = txns.sort_values("timestamp", kind="stable").head(IBM_TRAIN_PAYMENTS)
    flows = trace(txns)
    features = measure(txns, accounts, flows)
    if source == "generated":
        signals = rule_signals(features, txns, flows, accounts)
    else:
        signals = pd.DataFrame(columns=SIGNAL_COLUMNS)
    case_labels = load_answers(source)
    labels = snapshot_labels(features, case_labels, txns, source)
    normal = sorted(set(features["account_id"]) - set(case_labels["account_id"]))
    parts = features["account_id"].map(split_parts(normal, case_labels))
    train = parts == "train"
    forest = models.train_forest(models.measurement_inputs(features[train]))
    inputs = models.model_inputs(features, signals)
    booster = models.train_xgb(inputs[train], labels[train])
    models.save(forest, booster, folder, source)
    return features, inputs, labels, parts
