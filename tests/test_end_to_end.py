"""End-to-end test: generate a small dataset, load it, train the models, run the pipeline and the evaluation.

Everything (answers, models, outputs) goes to a temporary folder, so the real data/ folder is never touched.
Takes about 90 seconds.
"""
import pandas as pd
import pytest

from engine import evaluation, pipeline
from engine.generator import generate
from engine.ingest import load_dataset
from engine.schema import DATE_FORMAT, TIMESTAMP_FORMAT

SMALL = 800  # accounts asked from the generator (about 700 after planting); the default is 5,000


@pytest.mark.slow  # about 90 seconds: skipped by plain `pytest`, run with `pytest -m slow`
def test_whole_chain_on_a_small_generated_dataset(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluation, "ANSWERS_DIR", tmp_path / "answers")
    monkeypatch.setattr(evaluation, "MODELS_DIR", tmp_path / "models")  # the evaluation's reruns load models here

    # 1. Generate and save the input CSVs and the answers
    accounts, txns, labels = generate(seed=42, n_accounts=SMALL)
    (tmp_path / "input").mkdir()
    accounts.to_csv(tmp_path / "input" / "accounts.csv", index=False, date_format=DATE_FORMAT)
    txns.to_csv(tmp_path / "input" / "transactions.csv", index=False, date_format=TIMESTAMP_FORMAT)
    evaluation.save_labels(labels, "generated")

    # 2. Load, train, run every stage, evaluate
    evaluation.train_models("generated", *load_dataset(tmp_path / "input"), folder=tmp_path / "models")
    out = pipeline.run(tmp_path / "input", tmp_path / "output", tmp_path / "models", "generated")
    evaluation.evaluate_generated(tmp_path / "output", tmp_path / "evaluation")

    # Every table the app reads is saved, and there are cases to review
    assert all((tmp_path / "output" / f"{name}.parquet").exists() for name in pipeline.OUTPUT_TABLES)
    assert len(out["cases"]) > 0

    # Every evaluation table is saved; the full system finds at least half the test rings, and no look-alike is High
    names = ["ablations", "rings_by_type", "sensitivity", "systems"]
    assert sorted(path.stem for path in (tmp_path / "evaluation").glob("*.csv")) == names
    systems = pd.read_csv(tmp_path / "evaluation" / "systems.csv").set_index("System")
    found, rings = map(int, systems.at["Full system", "Rings found"].split("/"))
    assert found >= rings / 2
    assert systems.at["Full system", "Look-alike accounts High"].startswith("0/")
