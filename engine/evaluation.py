"""Evaluation code. The only engine module allowed to touch data/answers/.

Usage: python -m engine.evaluation        (our data: needs `python -m engine.pipeline data/generated` first)
       python -m engine.evaluation ibm    (time and memory on IBM HI-Small)
"""
import resource
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from engine import models
from engine.cases import build_cases
from engine.detectors import flow, group, volume
from engine.features import measure
from engine.schema import CASH_ACCOUNT, FAMILIES, LABEL_COLUMNS, OPENING_LOT, SIGNAL_COLUMNS
from engine.scoring import FAMILY_WEIGHT, HIGH_SCORE, score_accounts
from engine.tracing import FLOW_COLUMNS, trace

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
ANSWERS_DIR = DATA_DIR / "answers"
MODELS_DIR = DATA_DIR / "models"
GENERATED_OUTPUT = DATA_DIR / "output" / "generated"  # the pipeline's tables for our data
EVALUATION_DIR = DATA_DIR / "output" / "evaluation"   # the Evaluation page shows every CSV saved here
IBM_DIR = DATA_DIR / "raw" / "ibm"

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
IBM_RULE_PAYMENTS = 500_000           # rule checks are timed on the first 500k IBM payments (all 5M takes hours)

LOOKALIKE = "lookalike"  # scenario names of the innocent look-alikes start with this
TOP_K = [10, 20]         # precision and recall among the top 10 and top 20 cases
RING_SHARE = 0.5         # a ring is found when one case holds 50%+ of its fraud-side accounts
SHUFFLE_SEED = 42        # the 'no time order' check traces payments in this fixed shuffled order

# The 3 systems compared: options passed to scoring.score_accounts (rules only gives the families the full weight)
SYSTEMS = {"Rules only": {"family_weight": 1.0, "ai_weight": 0.0},
           "Rules + Isolation Forest": {"ai_columns": ["iforest"]},
           "Full system": {}}
# Sensitivity table on the validation part (values are reported, not picked)
GRID_HIGH = [60, 70, 80]
GRID_FAMILY_WEIGHT = [0.6, 0.7, 0.8]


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


def trace_previous(txns):
    """Naive tracing for the 'no FIFO' check: each payment out is matched only to the account's last payment in.

    The part bigger than that payment counts as own funds; nothing is used up, so one payment in can be matched
    again and again (this is the 'compare with the previous payment' method CLAUDE.md rules out).
    """
    txns = txns.sort_values("timestamp", kind="stable")
    last_in = {}  # account_id -> (txn_id, amount, time) of its latest payment in
    rows = []
    for tid, ts, src, dst, amt in zip(txns["txn_id"], txns["timestamp"], txns["from_account"],
                                      txns["to_account"], txns["amount"]):
        if src != CASH_ACCOUNT:
            in_tid, in_amount, in_time = last_in.get(src, (OPENING_LOT, 0.0, pd.NaT))
            part = min(in_amount, amt)
            if part > 0:
                rows.append((src, in_tid, tid, round(part, 2), in_time, ts))
            if amt > part:
                rows.append((src, OPENING_LOT, tid, round(amt - part, 2), pd.NaT, ts))
        if dst != CASH_ACCOUNT:
            last_in[dst] = (tid, amt, ts)
    return pd.DataFrame(rows, columns=FLOW_COLUMNS)


def main_part(accounts, parts):
    """The part ('train', 'validation' or 'test') most of these accounts are in; accounts with no part are skipped."""
    known = pd.Series([parts[a] for a in sorted(accounts) if a in parts], dtype=object)
    return known.mode().iloc[0] if len(known) else None


def planted_rings(case_labels, txns):
    """One row per planted fraud ring (look-alikes left out): scenario, set of fraud-side accounts, first payment time."""
    fraud = case_labels[~case_labels["scenario"].str.startswith(LOOKALIKE)]
    times = fraud["txn_id"].map(txns.set_index("txn_id")["timestamp"])
    side = fraud[fraud["role"].isin(FRAUD_ROLES["generated"])]
    return pd.DataFrame({"scenario": fraud.groupby("case_id")["scenario"].first(),
                         "accounts": side.groupby("case_id")["account_id"].agg(set),
                         "start": times.groupby(fraud["case_id"]).min()}).dropna(subset=["accounts"])


def holds(case_accounts, case_ids, accounts):
    """True if one of these cases holds 50%+ of a ring's accounts. `case_accounts` maps case_id -> set of accounts."""
    return any(len(case_accounts[c] & accounts) >= RING_SHARE * len(accounts) for c in case_ids)


def system_metrics(scores, cases, members, rings, case_labels, parts, part):
    """Metrics for one system on one part ('test' or 'validation'). Returns (row of metrics, found per ring).

    Only cases, rings and accounts whose main part is `part` count. Precision = share of the top K cases holding any
    planted fraud-side account; recall = share of rings where one top-K case holds 50%+ of the ring.
    """
    fraud_side = set().union(*rings["accounts"])
    rings = rings[[main_part(accounts, parts) == part for accounts in rings["accounts"]]]
    case_accounts = members.groupby("case_id")["account_id"].agg(set)
    ranked = cases.sort_values("score", ascending=False, kind="stable")["case_id"]
    in_part = [c for c in ranked if main_part(case_accounts[c], parts) == part]
    row = {}
    for k in TOP_K:
        top = in_part[:k]
        row[f"Precision top {k} (%)"] = round(100 * sum(bool(case_accounts[c] & fraud_side) for c in top) / k)
        row[f"Recall top {k} (%)"] = round(100 * np.mean([holds(case_accounts, top, a) for a in rings["accounts"]]))
    found = pd.Series([holds(case_accounts, in_part, a) for a in rings["accounts"]], index=rings.index, dtype=bool)
    row["Rings found"] = f"{found.sum()}/{len(rings)}"
    first_high = scores[scores["level"] == "High"].groupby("account_id")["midnight"].min()
    high = set(first_high.index)
    labelled = set(case_labels["account_id"])
    lookalikes = {a for a in case_labels.loc[case_labels["scenario"].str.startswith(LOOKALIKE), "account_id"]
                  if parts.get(a) == part}
    normal = {a for a, p in parts.items() if p == part and a not in labelled}
    row["Look-alike accounts High"] = f"{len(lookalikes & high)}/{len(lookalikes)}"
    row["Normal accounts High"] = f"{len(normal & high)}/{len(normal)}"
    # Hours from a ring's first payment to the first midnight one of its fraud-side accounts is High
    hours = [(first_high[list(accounts & high)].min() - start) / pd.Timedelta(hours=1)
             for accounts, start in zip(rings["accounts"], rings["start"]) if accounts & high]
    row["Median hours to flag"] = round(float(np.median(hours))) if hours else None
    return row, found


def rescore(txns, signals, ai, checks, **options):
    """Account scores and cases again with other scoring options. Returns (scores, cases, members)."""
    scores = score_accounts(txns, signals, ai, checks, **options)
    cases, members = build_cases(scores, signals, checks, txns)
    return scores, cases, members


def rerun(accounts, txns, flows, checks):
    """Measurements, rule checks, AI scores (saved models, no retraining), scores and cases on another tracing."""
    features = measure(txns, accounts, flows)
    signals = rule_signals(features, txns, flows, accounts)
    forest, booster = models.load(MODELS_DIR, "generated")
    ai = pd.DataFrame({"account_id": features["account_id"], "time": features["time"],
                       "xgb": models.xgb_scores(booster, models.model_inputs(features, signals)),
                       "iforest": models.forest_scores(forest, models.measurement_inputs(features))})
    return rescore(txns, signals, ai, checks)


def evaluate_generated(folder=GENERATED_OUTPUT, out_dir=EVALUATION_DIR):
    """Compare the 3 systems, remove one part at a time and check the High cut-off and weights; save CSVs."""
    tables = {name: pd.read_parquet(Path(folder) / f"{name}.parquet")
              for name in ["accounts", "txns", "features", "signals", "ai", "checks"]}
    accounts, txns, signals, ai, checks = (tables[n] for n in ["accounts", "txns", "signals", "ai", "checks"])
    case_labels = load_answers("generated")
    # The same split as train_models (same normal-account list), so test accounts were never trained on
    normal = sorted(set(tables["features"]["account_id"]) - set(case_labels["account_id"]))
    parts = split_parts(normal, case_labels)
    rings = planted_rings(case_labels, txns)

    systems, by_type = [], {}
    for name, options in SYSTEMS.items():
        row, found = system_metrics(*rescore(txns, signals, ai, checks, **options), rings, case_labels, parts, "test")
        systems.append({"System": name, **row})
        by_type[name] = found
    print("systems done", flush=True)

    full = {key: value for key, value in systems[-1].items() if key != "System"}
    ablations = [{"Removed": "Nothing (full system)", **full}]
    for family in FAMILIES:
        row, _ = system_metrics(*rescore(txns, signals[signals["family"] != family], ai, checks),
                                rings, case_labels, parts, "test")
        ablations.append({"Removed": f"{family.capitalize()} checks", **row})
    for name, kept in [("XGBoost", "iforest"), ("Isolation Forest", "xgb")]:
        row, _ = system_metrics(*rescore(txns, signals, ai, checks, ai_columns=[kept]),
                                rings, case_labels, parts, "test")
        ablations.append({"Removed": name, **row})
    shuffled = txns.sample(frac=1, random_state=SHUFFLE_SEED)
    for name, flows in [("FIFO tracing (matched to the previous payment instead)", trace_previous(txns)),
                        ("Time order (payments traced in shuffled order)", trace(shuffled, in_time_order=False))]:
        row, _ = system_metrics(*rerun(accounts, txns, flows, checks), rings, case_labels, parts, "test")
        ablations.append({"Removed": name, **row})
        print(name, "done", flush=True)

    sensitivity = []
    for high in GRID_HIGH:
        for weight in GRID_FAMILY_WEIGHT:
            options = {"family_weight": weight, "ai_weight": round(1 - weight, 1), "high_score": high}
            row, _ = system_metrics(*rescore(txns, signals, ai, checks, **options),
                                    rings, case_labels, parts, "validation")
            in_use = "yes" if (high, weight) == (HIGH_SCORE, FAMILY_WEIGHT) else "no"
            sensitivity.append({"High cut-off": high, "Family weight": weight, "AI weight": round(1 - weight, 1),
                                "In use": in_use, **row})

    test_rings = rings.loc[by_type["Full system"].index]
    found_by_type = pd.DataFrame({name: found.groupby(test_rings["scenario"]).agg(lambda f: f"{f.sum()}/{len(f)}")
                                  for name, found in by_type.items()}).rename_axis("Scenario").reset_index()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(systems).to_csv(out_dir / "systems.csv", index=False)
    pd.DataFrame(ablations).to_csv(out_dir / "ablations.csv", index=False)
    found_by_type.to_csv(out_dir / "rings_by_type.csv", index=False)
    pd.DataFrame(sensitivity).to_csv(out_dir / "sensitivity.csv", index=False)


def stage_row(stage, payments, started):
    """One IBM scale row: seconds since `started` and the process's peak memory so far (MB)."""
    return {"Stage": stage, "Payments": payments, "Seconds": round(time.perf_counter() - started, 1),
            "Peak memory so far (MB)": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)}


def ibm_scale(folder=IBM_DIR, out_dir=EVALUATION_DIR):
    """Time and peak memory on IBM HI-Small: rule checks on the first 500k payments, then tracing, measurements and
    AI scores on all of it. The small run goes first, because peak memory only ever goes up."""
    from engine.ingest import load_dataset  # imported here, not at the top: ingest imports this module
    rows = []
    started = time.perf_counter()
    accounts, txns = load_dataset(folder)
    rows.append(stage_row("Load and check the CSVs", len(txns), started))
    print(rows[-1], flush=True)

    sample = txns.sort_values("timestamp", kind="stable").head(IBM_RULE_PAYMENTS)
    flows = trace(sample)
    features = measure(sample, accounts, flows)
    started = time.perf_counter()
    rule_signals(features, sample, flows, accounts)
    rows.append(stage_row("Rule checks (volume, flow, group)", len(sample), started))
    print(rows[-1], flush=True)
    del sample, flows, features

    started = time.perf_counter()
    flows = trace(txns)
    rows.append(stage_row("FIFO tracing", len(txns), started))
    print(rows[-1], flush=True)
    started = time.perf_counter()
    features = measure(txns, accounts, flows)
    rows.append(stage_row("Measurements (1h, 24h, 7d)", len(txns), started))
    print(rows[-1], flush=True)
    del flows
    started = time.perf_counter()
    forest, booster = models.load(MODELS_DIR, "ibm")
    models.xgb_scores(booster, models.model_inputs(features, pd.DataFrame(columns=SIGNAL_COLUMNS)))
    models.forest_scores(forest, models.measurement_inputs(features))
    rows.append(stage_row("AI scores (XGBoost + Isolation Forest)", len(txns), started))
    print(rows[-1], flush=True)

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(out_dir / "ibm_scale.csv", index=False)


if __name__ == "__main__":
    if sys.argv[1:] == ["ibm"]:
        ibm_scale()
    else:
        evaluate_generated()
