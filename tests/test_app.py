"""Smoke tests for the Streamlit pages: each page renders on real pipeline outputs, and a decision can be saved.

The outputs come from the worked example (run through the whole pipeline with tiny throwaway models). The chain's
accounts are then made High so that one case exists to click through.
"""
import os
import sys
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from engine import pipeline
from engine.cases import build_cases
from tests.conftest import build_worked_example
from tests.test_pipeline import tiny_models, write_dataset

ROOT = Path(__file__).resolve().parent.parent
MAIN = str(ROOT / "app" / "main.py")
sys.path.insert(0, str(ROOT / "app"))  # the pages import `shared` and `decisions` from app/


@pytest.fixture(scope="module")
def app_env(tmp_path_factory):
    """Pipeline outputs, models and a decisions database in a temporary folder; env vars point the app at them."""
    accounts, txns = build_worked_example()
    base = tmp_path_factory.mktemp("app")
    write_dataset(base / "input", accounts, txns)
    tiny_models(base / "models", accounts, txns)
    out = pipeline.run(base / "input", base / "output", base / "models", "tiny")
    scores = out["scores"]
    scores.loc[scores["account_id"].isin(["M1", "M2", "M3", "M4"]), "level"] = "High"
    cases, members = build_cases(scores, out["signals"], out["checks"], out["txns"])
    cases.to_parquet(base / "output" / "cases.parquet", index=False)
    members.to_parquet(base / "output" / "members.parquet", index=False)
    os.environ.update({"TRACR_OUTPUT": str(base / "output"), "TRACR_MODELS": str(base / "models"),
                       "TRACR_MODEL": "tiny", "TRACR_DECISIONS": str(base / "decisions.sqlite")})
    return base


def open_page(page, state=None):
    """Run the app on one page (optionally with session state set first) and return the AppTest."""
    at = AppTest.from_file(MAIN, default_timeout=60)
    for key, value in (state or {}).items():
        at.session_state[key] = value
    at.run()
    if page != "queue":
        at.switch_page(f"views/{page}.py").run()
    assert not at.exception, at.exception
    return at


def test_queue_lists_the_case(app_env):
    at = open_page("queue")
    assert at.title[0].value == "Case queue"
    assert at.metric[0].value == "1"  # one case
    assert "review recommended" in at.caption[0].value


def test_case_page_shows_graph_timeline_reasons_and_shap(app_env):
    at = open_page("case", {"case_id": "C001"})
    assert at.title[0].value == "Case"
    assert any("Pattern consistent with" in m.value for m in at.markdown)
    why = [b for b in at.button if b.label == "Why did the AI score it?"][0]
    why.click().run()
    assert not at.exception, at.exception


def test_case_page_saves_an_analyst_decision(app_env):
    at = open_page("case", {"case_id": "C001"})
    at.radio[0].set_value("Needs more information")
    at.text_area[0].input("check the senders")
    [b for b in at.button if b.label == "Save decision"][0].click().run()
    assert not at.exception, at.exception
    import decisions
    saved = decisions.history("W1")  # the case is stored by its first payment, W1
    assert saved.iloc[0]["decision"] == "Needs more information" and saved.iloc[0]["note"] == "check the senders"


@pytest.mark.parametrize("page", ["rings", "account", "evaluation"])
def test_other_pages_render(app_env, page):
    open_page(page)


def test_wording_never_accuses():
    for path in (ROOT / "app").rglob("*.py"):
        text = path.read_text().lower()
        assert "fraudster" not in text and "guilty" not in text, path
