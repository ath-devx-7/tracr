"""Queue page: every case, ranked by review priority, with the analyst's latest decision."""
import streamlit as st

import decisions
import shared

st.title("Case queue")
st.caption("Cases ranked by review priority (0-100). Each case shows a pattern consistent with money-mule or "
           "layering activity, review recommended. A score is not proof of wrongdoing: a person decides.")

if shared.ready():
    out = shared.outputs()
    cases, members = out["cases"], out["members"]
    high = members[members["level"] == "High"].groupby("case_id").size()
    status = decisions.latest()
    table = cases.assign(high_accounts=cases["case_id"].map(high).fillna(0).astype(int),
                         patterns=cases["patterns"].map(shared.words), money=cases["money"].map(shared.rupees),
                         window=cases["start"].dt.strftime("%d %b %H:%M") + " to " + cases["end"].dt.strftime("%d %b %H:%M"),
                         decision=cases["payments"].map(lambda p: status.get(decisions.case_key(p), "Not reviewed")))

    left, middle, right = st.columns(3)
    left.metric("Cases", len(cases))
    middle.metric("High accounts", int((out["scores"]["level"] == "High").groupby(out["scores"]["account_id"]).any().sum()))
    right.metric("Not reviewed", int((table["decision"] == "Not reviewed").sum()))

    min_score = st.slider("Minimum case score", 0, 100, 0)
    shown = table[table["score"] >= min_score].reset_index(drop=True)
    columns = ["case_id", "score", "n_accounts", "high_accounts", "patterns", "money", "window", "decision"]
    picked = st.dataframe(shown[columns], hide_index=True, on_select="rerun", selection_mode="single-row",
                          width="stretch")
    rows = picked.selection.rows if picked else []
    if rows:
        case_id = shown.at[rows[0], "case_id"]
        if st.button(f"Open case {case_id}"):
            st.session_state["case_id"] = case_id
            st.switch_page("views/case.py")
    else:
        st.info("Select a row to open its case.")
