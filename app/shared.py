"""Shared helpers for the tracr pages: where the outputs are, cached loading, and plain-English wording."""
import os
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # so pages can import the engine when started with `streamlit run app/main.py`

from engine import models, pipeline  # noqa: E402  (needs the path line above)
from engine.evaluation import MODELS_DIR  # noqa: E402

# Which pipeline outputs and models to show (tests point these at small temporary ones)
OUTPUT = Path(os.environ.get("TRACR_OUTPUT", pipeline.OUTPUT_DIR / "generated"))
MODELS = Path(os.environ.get("TRACR_MODELS", MODELS_DIR))
MODEL_NAME = os.environ.get("TRACR_MODEL", "generated")

LEVEL_COLOURS = {"High": "#c0392b", "Medium": "#d68910", "Low": "#7f8c8d", "outside": "#bdc3c7"}

# Plain-English names for every signal
PATTERN_WORDS = {
    "fan_in": "many senders (fan-in)", "fan_out": "many receivers (fan-out)", "burst": "burst of payments",
    "structuring": "amounts just under limits", "dormant_wakeup": "dormant account woke up",
    "new_account_big_money": "new account with big money", "pass_through": "money passed straight on",
    "layering_chain": "layering chain", "channel_switch": "channel switch or cash-out",
    "nothing_stays": "nothing stays in the account", "scatter_gather": "scatter-gather",
    "money_loop": "money loop", "community": "tight group", "shared_device": "shared device",
    "shared_contacts": "shared contacts",
}


@st.cache_data
def outputs():
    """All pipeline tables for the dataset being shown (read once, then cached)."""
    return pipeline.load(OUTPUT)


@st.cache_resource
def booster():
    """The saved XGBoost model, for SHAP reasons."""
    return models.load(MODELS, MODEL_NAME)[1]


def ready():
    """True when pipeline outputs exist; otherwise shows how to create them and returns False."""
    if (OUTPUT / "cases.parquet").exists():
        return True
    st.warning(f"No results yet in {OUTPUT}. From the project folder run: python -m engine.pipeline data/generated")
    return False


def words(patterns):
    """Comma-separated signal names -> plain English list."""
    return ", ".join(PATTERN_WORDS.get(p, p) for p in patterns.split(",") if p)


def rupees(amount):
    """Rs amount with thousands separators."""
    return f"Rs {amount:,.0f}"


def bullets(text):
    """Show ' | '-separated lines as a bullet list."""
    for line in text.split(" | "):
        if line:
            st.markdown(f"- {line}")


def money_graph_elements(pays, levels):
    """st-cytoscape elements: one node per account (coloured by level) and one arrow per payment."""
    accounts = sorted(set(pays["from_account"]) | set(pays["to_account"]))
    nodes = [{"data": {"id": acc, "label": acc, "colour": LEVEL_COLOURS[levels.get(acc, "outside")]}}
             for acc in accounts]
    edges = [{"data": {"id": tid, "source": src, "target": dst, "label": rupees(amount)}}
             for tid, src, dst, amount in zip(pays["txn_id"], pays["from_account"], pays["to_account"], pays["amount"])]
    return nodes + edges


GRAPH_STYLE = [
    {"selector": "node", "style": {"label": "data(label)", "background-color": "data(colour)", "font-size": "10px"}},
    {"selector": "edge", "style": {"label": "data(label)", "curve-style": "bezier", "target-arrow-shape": "triangle",
                                   "width": 2, "font-size": "8px", "line-color": "#95a5a6",
                                   "target-arrow-color": "#95a5a6"}},
    {"selector": ":selected", "style": {"border-width": 3, "border-color": "#2c3e50", "line-color": "#2c3e50"}},
]
