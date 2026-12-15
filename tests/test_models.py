"""Tests for engine/models.py on tiny hand-made features, signals and labels."""
import numpy as np
import pandas as pd

from engine import models
from engine.schema import SIGNAL_COLUMNS

DAY0 = pd.Timestamp("2026-10-15 00:00")
NO_SIGNALS = pd.DataFrame(columns=SIGNAL_COLUMNS)


def at(hours=0, days=0):
    """A timestamp this far after DAY0."""
    return DAY0 + pd.Timedelta(days=days, hours=hours)


def features(rows):
    """Features table from (account_id, time, type, n_in_24h, pass_on_share_24h) tuples."""
    return pd.DataFrame(rows, columns=["account_id", "time", "type", "n_in_24h", "pass_on_share_24h"])


def signal(account, time, name, score):
    """One signals row."""
    return (account, time, "flow", name, float(score), "T1", "")


def toy_data(n=200, seed=0):
    """Features where fraud rows (label 1) have many payments in and pass almost everything on."""
    rng = np.random.default_rng(seed)
    labels = pd.Series([1] * 20 + [0] * (n - 20))
    n_in = np.where(labels == 1, rng.integers(20, 30, n), rng.integers(0, 5, n))
    share = np.where(labels == 1, rng.uniform(0.9, 1.0, n), rng.uniform(0.0, 0.5, n))
    rows = [(f"A{k}", at(k), "individual", int(n_in[k]), float(share[k])) for k in range(n)]
    return features(rows), labels


# ---------- inputs ----------

def test_measurement_inputs_drop_ids_and_encode_type():
    feats = features([("A1", at(1), "shop", 3, 0.5), ("A2", at(2), "individual", 1, None)])
    inputs = models.measurement_inputs(feats)
    assert "account_id" not in inputs and "time" not in inputs and "type" not in inputs
    assert list(inputs["type_shop"]) == [1, 0] and list(inputs["type_individual"]) == [0, 1]
    assert list(inputs["type_company"]) == [0, 0]  # every type gets a column, even if unseen
    assert pd.isna(inputs.loc[1, "pass_on_share_24h"])  # blanks stay blank here


def test_signal_inputs_take_strongest_in_last_7_days():
    feats = features([("A1", at(days=8), "individual", 0, 0.0), ("A2", at(days=8), "individual", 0, 0.0)])
    signals = pd.DataFrame([signal("A1", at(days=2), "fan_in", 60),     # 6 days before: counts
                            signal("A1", at(days=8), "fan_in", 70),     # at the row time: counts
                            signal("A1", at(days=1), "fan_in", 99),     # 7 days before: too old
                            signal("A1", at(1, days=8), "fan_in", 95),  # after the row: future
                            signal("A1", at(days=3), "money_loop", 55)], columns=SIGNAL_COLUMNS)
    inputs = models.signal_inputs(feats, signals)
    assert inputs.loc[0, "sig_fan_in"] == 70 and inputs.loc[0, "sig_money_loop"] == 55
    assert inputs.loc[1, "sig_fan_in"] == 0 and inputs.loc[1, "sig_money_loop"] == 0  # no signals: 0


def test_model_inputs_without_signals_are_measurements_only():
    feats, _ = toy_data()
    pd.testing.assert_frame_equal(models.model_inputs(feats, NO_SIGNALS), models.measurement_inputs(feats))


# ---------- scores ----------

def test_percentile_top_is_100_and_ties_get_the_lower_rank():
    assert list(models.percentile(np.array([0.1, 0.5, 0.5, 0.9]))) == [25.0, 50.0, 50.0, 100.0]


def test_isolation_forest_puts_the_outlier_on_top():
    feats, _ = toy_data()
    feats.loc[5, ["n_in_24h", "pass_on_share_24h"]] = [500, 1.0]  # one very unusual row
    inputs = models.measurement_inputs(feats)
    scores = models.forest_scores(models.train_forest(inputs), inputs)
    assert scores.between(0, 100).all()
    assert scores[5] == 100.0


def test_isolation_forest_handles_blanks():
    feats, _ = toy_data()
    feats.loc[3, "pass_on_share_24h"] = None
    inputs = models.measurement_inputs(feats)
    assert models.forest_scores(models.train_forest(inputs), inputs).notna().all()


def test_xgboost_ranks_fraud_rows_higher():
    feats, labels = toy_data()
    inputs = models.measurement_inputs(feats)
    scores = models.xgb_scores(models.train_xgb(inputs, labels), inputs)
    assert scores[labels == 1].min() > scores[labels == 0].max()


def test_xgboost_scores_rows_missing_a_signal_column():
    feats, labels = toy_data()
    signals = pd.DataFrame([signal("A0", at(0), "fan_in", 80)], columns=SIGNAL_COLUMNS)
    model = models.train_xgb(models.model_inputs(feats, signals), labels)
    # New data where no fan_in signal fired, so that column is missing: it counts as 0
    scores = models.xgb_scores(model, models.model_inputs(feats, NO_SIGNALS))
    assert len(scores) == len(feats)


def test_training_is_repeatable():
    feats, labels = toy_data()
    inputs = models.measurement_inputs(feats)
    first = models.xgb_scores(models.train_xgb(inputs, labels), inputs)
    again = models.xgb_scores(models.train_xgb(inputs, labels), inputs)
    pd.testing.assert_series_equal(first, again)
    pd.testing.assert_series_equal(models.forest_scores(models.train_forest(inputs), inputs),
                                   models.forest_scores(models.train_forest(inputs), inputs))


# ---------- explain ----------

def test_explain_names_the_inputs_that_pushed_a_fraud_row_up():
    feats, labels = toy_data()
    inputs = models.measurement_inputs(feats)
    reasons = models.explain(models.train_xgb(inputs, labels), inputs.iloc[[0]])  # row 0 is fraud
    assert list(reasons.columns) == ["row", "input", "value", "contribution"]
    assert set(reasons["input"]) <= {"n_in_24h", "pass_on_share_24h"}
    assert (reasons["contribution"] > 0).all()
    assert len(reasons) <= models.TOP_REASONS


# ---------- save and load ----------

def test_saved_models_give_the_same_scores(tmp_path):
    feats, labels = toy_data()
    inputs = models.measurement_inputs(feats)
    forest, booster = models.train_forest(inputs), models.train_xgb(inputs, labels)
    models.save(forest, booster, tmp_path, "toy")
    forest2, booster2 = models.load(tmp_path, "toy")
    pd.testing.assert_series_equal(models.forest_scores(forest, inputs), models.forest_scores(forest2, inputs))
    pd.testing.assert_series_equal(models.xgb_scores(booster, inputs), models.xgb_scores(booster2, inputs))
