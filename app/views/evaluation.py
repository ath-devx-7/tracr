"""Evaluation page: shows every table the evaluation run saved in data/output/evaluation/ (CSV files)."""
import streamlit as st
import pandas as pd

import shared

EVALUATION_DIR = shared.OUTPUT.parent / "evaluation"

st.title("Evaluation")
st.caption("How well tracr finds the planted patterns, and how often it flags the innocent look-alikes.")

files = sorted(EVALUATION_DIR.glob("*.csv")) if EVALUATION_DIR.exists() else []
if not files:
    st.info(f"No evaluation results yet. They appear here once the evaluation run saves CSV files in {EVALUATION_DIR}.")
for path in files:
    st.subheader(path.stem.replace("_", " ").capitalize())
    st.dataframe(pd.read_csv(path), hide_index=True, width="stretch")
