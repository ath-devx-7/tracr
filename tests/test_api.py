"""Tests for api/main.py: every endpoint answers on real pipeline outputs of the worked example, and decisions save.

The outputs come from the worked example run through the whole pipeline with tiny throwaway models; the chain's
accounts are made High so that one case exists (the same set-up as test_app.py).
"""
import pytest
from fastapi.testclient import TestClient

import api.main as api
from engine import pipeline
from engine.cases import build_cases
from tests.conftest import build_worked_example
from tests.test_pipeline import tiny_models, write_dataset

CHAIN = ["M1", "M2", "M3", "M4"]


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    """A test client for the API, pointed at worked-example outputs and a throwaway decisions file."""
    accounts, txns = build_worked_example()
    base = tmp_path_factory.mktemp("api")
    write_dataset(base / "input", accounts, txns)
    tiny_models(base / "models", accounts, txns)
    out = pipeline.run(base / "input", base / "output", base / "models", "tiny")
    scores = out["scores"]
    scores.loc[scores["account_id"].isin(CHAIN), "level"] = "High"
    scores.to_parquet(base / "output" / "scores.parquet", index=False)
    cases, members = build_cases(scores, out["signals"], out["checks"], out["txns"])
    cases.to_parquet(base / "output" / "cases.parquet", index=False)
    members.to_parquet(base / "output" / "members.parquet", index=False)

    patch = pytest.MonkeyPatch()
    patch.setattr(api, "OUTPUT", base / "output")
    patch.setattr(api, "MODELS", base / "models")
    patch.setattr(api, "MODEL_NAME", "tiny")
    patch.setattr(api.decisions, "DB", base / "decisions.sqlite")
    api.outputs.cache_clear()
    api.booster.cache_clear()
    yield TestClient(api.app)
    patch.undo()
    api.outputs.cache_clear()
    api.booster.cache_clear()


def test_meta_and_overview(client):
    meta = client.get("/api/meta").json()
    assert meta["payments"] == 8 and meta["cases"] == 1 and meta["not_reviewed"] == 1
    overview = client.get("/api/overview").json()
    assert overview["levels"]["High"] == len(CHAIN)
    assert {"pattern": "layering_chain", "cases": 1} in overview["patterns"]


def test_case_detail_marks_the_traced_trail(client):
    [case] = client.get("/api/cases").json()
    detail = client.get(f"/api/cases/{case['case_id']}").json()
    assert set(CHAIN) <= {a["account_id"] for a in detail["accounts"]}  # X, the exit, may join too
    assert all(a["reasons"] for a in detail["accounts"])
    trail = {p["txn_id"] for p in detail["payments"] if p["trail"]}
    assert {"W4", "W5", "W6", "W7", "W8"} <= trail  # the chain's hops from M1 onwards
    assert client.get("/api/cases/NOPE").status_code == 404


def test_saving_a_decision(client):
    case_id = client.get("/api/cases").json()[0]["case_id"]
    assert client.post(f"/api/cases/{case_id}/decision", json={"decision": "Maybe"}).status_code == 400
    saved = client.post(f"/api/cases/{case_id}/decision", json={"decision": "Needs more information", "note": " ask bank "})
    assert saved.status_code == 200 and saved.json()[0]["note"] == "ask bank"
    assert client.get("/api/cases").json()[0]["decision"] == "Needs more information"
    assert client.get("/api/meta").json()["not_reviewed"] == 0
    assert not api.decisions.history("W1").empty  # stored by the case's first payment, not by its case ID


def test_accounts_and_ai_reasons(client):
    ranked = client.get("/api/accounts").json()
    assert {row["account_id"] for row in ranked} >= set(CHAIN)
    m1 = client.get("/api/accounts/M1").json()
    assert m1["level"] == "High" and m1["signals"] and m1["total_payments"] == 5
    assert all(isinstance(s["evidence"], list) for s in m1["signals"])
    assert "reasons" in client.get("/api/accounts/M1/why").json()
    assert client.get("/api/accounts/NOPE").status_code == 404


def test_rings_and_evaluation_answer(client):
    assert isinstance(client.get("/api/rings").json(), list)
    assert isinstance(client.get("/api/evaluation").json(), list)
