"""Evaluation page: shows every table the evaluation run saved in data/output/evaluation/ (CSV files)."""
import streamlit as st
import pandas as pd

import shared

EVALUATION_DIR = shared.OUTPUT.parent / "evaluation"
# Tables in reading order (file name -> title)
TABLES = {"systems": "Three systems compared", "rings_by_type": "Rings found by type",
          "ablations": "Removing one part at a time", "sensitivity": "Cut-off and weights on validation",
          "ibm_scale": "IBM HI-Small: time and memory"}

st.title("Evaluation")
st.caption("How well tracr finds the planted patterns, and how often it flags the innocent look-alikes.")

files = [EVALUATION_DIR / f"{name}.csv" for name in TABLES if (EVALUATION_DIR / f"{name}.csv").exists()]
if not files:
    st.info(f"No evaluation results yet. They appear here once the evaluation run saves CSV files in {EVALUATION_DIR}.")
for path in files:
    st.subheader(TABLES[path.stem])
    st.dataframe(pd.read_csv(path), hide_index=True, width="stretch")
