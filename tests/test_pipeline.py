"""Tests for engine/pipeline.py: run every stage on the worked example and save, then load, the outputs."""
import pandas as pd

from engine import models, pipeline
from engine.features import measure
from engine.schema import TIMESTAMP_FORMAT
from engine.tracing import trace


def write_dataset(folder, accounts, txns):
    """Save accounts and transactions as the input CSVs load_dataset expects."""
    folder.mkdir(parents=True, exist_ok=True)
    accounts.assign(opened_on=accounts["opened_on"].dt.strftime("%Y-%m-%d")).to_csv(folder / "accounts.csv", index=False)
    txns.assign(timestamp=txns["timestamp"].dt.strftime(TIMESTAMP_FORMAT)).to_csv(folder / "transactions.csv",
                                                                                   index=False)


def tiny_models(folder, accounts, txns):
    """Train throwaway models on the worked example so the test never needs the real (git-ignored) ones."""
    features = measure(txns, accounts, trace(txns))
    inputs = models.measurement_inputs(features)
    labels = pd.Series([k % 2 for k in range(len(features))])  # any mix of 0 and 1 will do
    models.save(models.train_forest(inputs), models.train_xgb(inputs, labels), folder, "tiny")


def test_run_saves_every_table_and_load_reads_them_back(tmp_path, worked_example):
    accounts, txns = worked_example
    write_dataset(tmp_path / "input", accounts, txns)
    tiny_models(tmp_path / "models", accounts, txns)
    outputs = pipeline.run(tmp_path / "input", tmp_path / "output", tmp_path / "models", "tiny")
    assert set(outputs) == set(pipeline.OUTPUT_TABLES)
    assert len(outputs["txns"]) == len(txns)
    assert "layering_chain" in set(outputs["signals"]["signal"])  # the worked example's chain is found
    loaded = pipeline.load(tmp_path / "output")
    for name in pipeline.OUTPUT_TABLES:
        assert list(loaded[name].columns) == list(outputs[name].columns), name
        assert len(loaded[name]) == len(outputs[name]), name


def test_ai_scores_cover_every_snapshot(worked_example, tmp_path):
    accounts, txns = worked_example
    tiny_models(tmp_path, accounts, txns)
    features = measure(txns, accounts, trace(txns))
    ai = pipeline.ai_scores(features, pd.DataFrame(columns=["account_id", "time", "family", "signal", "strength",
                                                             "evidence", "reason"]), tmp_path, "tiny")
    assert list(ai.columns) == ["account_id", "time", "xgb", "iforest"]
    assert len(ai) == len(features)
    assert ai["xgb"].between(0, 100).all() and ai["iforest"].between(0, 100).all()
