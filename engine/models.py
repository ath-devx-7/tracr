"""Stage 5: AI models. Isolation Forest (no labels needed) and XGBoost with SHAP reasons.

Scores run 0-100 as review priority (percentile rank), not probability of guilt. Labels are passed in by
engine/evaluation; this module never reads them from disk. Account IDs and times are never model inputs.
"""
from pathlib import Path

import joblib
import pandas as pd
import shap
from sklearn.ensemble import IsolationForest
from xgboost import XGBClassifier

from engine.schema import ACCOUNT_TYPES

SEED = 42  # fixed, so the same data always gives the same models
SIGNAL_WINDOW = pd.Timedelta(days=7)  # a row sees each signal's strongest strength in the 7 days up to it
NOT_INPUTS = ["account_id", "time", "type"]  # IDs and times are never inputs; type is one-hot encoded instead
TOP_REASONS = 3


def measurement_inputs(features):
    """Model inputs from the measurements: every numeric column, plus one 0/1 column per account type."""
    inputs = features.drop(columns=NOT_INPUTS)
    for kind in ACCOUNT_TYPES:
        inputs[f"type_{kind}"] = (features["type"] == kind).astype(int)
    return inputs


def signal_inputs(features, signals):
    """One `sig_<signal>` column per signal: its strongest strength in the 7 days up to each row's time (0 if none)."""
    rows = features[["account_id", "time"]].reset_index()  # "index" keeps each features row's position
    pairs = rows.merge(signals[["account_id", "time", "signal", "strength"]], on="account_id", suffixes=("", "_sig"))
    recent = pairs[(pairs["time_sig"] <= pairs["time"]) & (pairs["time_sig"] > pairs["time"] - SIGNAL_WINDOW)]
    best = recent.pivot_table(index="index", columns="signal", values="strength", aggfunc="max")
    return best.reindex(features.index).fillna(0.0).add_prefix("sig_").rename_axis(columns=None)


def model_inputs(features, signals):
    """Measurements plus signal columns. With an empty signals table this is the measurements only (as for IBM)."""
    return pd.concat([measurement_inputs(features), signal_inputs(features, signals)], axis=1)


def percentile(values):
    """0-100 rank of each value among all values given (top = 100; ties get the lower rank)."""
    return (pd.Series(values).rank(pct=True, method="min") * 100).round(1)


def train_forest(inputs):
    """Isolation Forest on measurement inputs; blanks count as 0 (nothing to measure)."""
    return IsolationForest(random_state=SEED).fit(inputs.fillna(0))


def forest_scores(forest, inputs):
    """0-100 unusualness: percentile of how easy each row is to isolate from the rest."""
    unusual = -forest.score_samples(inputs.fillna(0))  # score_samples is lower for more unusual rows
    return percentile(unusual).set_axis(inputs.index)


def train_xgb(inputs, labels):
    """XGBoost on inputs and 0/1 labels; fraud rows are weighted up so both classes count equally."""
    balance = (labels == 0).sum() / max((labels == 1).sum(), 1)
    return XGBClassifier(random_state=SEED, scale_pos_weight=balance).fit(inputs, labels)


def same_columns(model, inputs):
    """Inputs with exactly the model's columns: a signal that never fired in this data counts as 0."""
    return inputs.reindex(columns=model.get_booster().feature_names, fill_value=0)


def xgb_scores(model, inputs):
    """0-100 review priority: percentile of XGBoost's output for each row."""
    output = model.predict_proba(same_columns(model, inputs))[:, 1]
    return percentile(output).set_axis(inputs.index)


def explain(model, inputs):
    """SHAP reasons: for each row, up to 3 inputs that pushed its XGBoost score up the most.

    Returns rows of (row, input, value, contribution), where row is the inputs index label.
    """
    inputs = same_columns(model, inputs)
    contributions = shap.TreeExplainer(model).shap_values(inputs)
    reasons = []
    for k, row in enumerate(inputs.index):
        pushes = pd.Series(contributions[k], index=inputs.columns)
        for name, push in pushes[pushes > 0].nlargest(TOP_REASONS).items():
            reasons.append((row, name, inputs.at[row, name], float(push)))
    return pd.DataFrame(reasons, columns=["row", "input", "value", "contribution"])


def save(forest, booster, folder, name):
    """Save both models as <name>_forest.joblib and <name>_xgb.json in `folder`."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    joblib.dump(forest, folder / f"{name}_forest.joblib")  # scikit-learn has no JSON format
    booster.save_model(folder / f"{name}_xgb.json")


def load(folder, name):
    """Load the (forest, booster) pair saved by save()."""
    folder = Path(folder)
    booster = XGBClassifier()
    booster.load_model(folder / f"{name}_xgb.json")
    return joblib.load(folder / f"{name}_forest.joblib"), booster
