"""Case page: the money graph (click an account or payment), the timeline, reasons, checks and the analyst decision."""
import plotly.express as px
import streamlit as st
from st_cytoscape import cytoscape

import decisions
import shared
from engine import models

st.title("Case")

if shared.ready():
    out = shared.outputs()
    cases = out["cases"]
    if cases.empty:
        st.info("No cases: no account reached High.")
        st.stop()
    ids = cases["case_id"].tolist()
    wanted = st.session_state.get("case_id", ids[0])
    case_id = st.selectbox("Case", ids, index=ids.index(wanted) if wanted in ids else 0)
    case = cases.set_index("case_id").loc[case_id]
    members = out["members"][out["members"]["case_id"] == case_id]
    pays = out["txns"].set_index("txn_id").loc[case["payments"].split(",")].reset_index()

    cols = st.columns(2)
    cols[0].metric("Case score", case["score"])
    cols[1].metric("Accounts", int(case["n_accounts"]))
    st.markdown(f"**Money in evidence:** {shared.rupees(case['money'])} · "
                f"**Time window:** {case['start']:%d %b %Y %H:%M} to {case['end']:%d %b %Y %H:%M}")
    st.markdown(f"**Pattern consistent with:** {shared.words(case['patterns'])}. **Review recommended.**")

    graph_col, detail_col = st.columns([3, 2])
    with graph_col:
        st.subheader("Money graph")
        st.caption("Red = High, orange = Medium, grey = outside the case. Click an account or a payment.")
        levels = dict(zip(members["account_id"], members["level"]))
        picked = cytoscape(shared.money_graph_elements(pays, levels), shared.GRAPH_STYLE, height="460px",
                           selection_type="single", key=f"graph-{case_id}")
        picked = picked or {"nodes": [], "edges": []}  # nothing clicked yet

    with detail_col:
        if picked["edges"]:
            payment = pays[pays["txn_id"] == picked["edges"][0]].iloc[0]
            st.subheader(f"Payment {payment['txn_id']}")
            st.write(f"{payment['from_account']} paid {payment['to_account']} {shared.rupees(payment['amount'])} "
                     f"by {payment['channel']} on {payment['timestamp']:%d %b %Y %H:%M}.")
        else:
            account = picked["nodes"][0] if picked["nodes"] else members.iloc[0]["account_id"]
            st.subheader(f"Account {account}")
            row = members[members["account_id"] == account]
            if row.empty:
                st.write("This account is outside the case: it only appears as a payer or payee.")
            else:
                row = row.iloc[0]
                st.write(f"Level **{row['level']}**, best score **{row['score']}**.")
                st.markdown("**Reasons** (each tied to payment IDs on the Account page)")
                shared.bullets(row["reasons"])
                st.markdown("**Innocent explanations checked**")
                shared.bullets(row["innocent_checks"] or "No checks recorded for this account's best day.")
                exposure = out["exposure"][out["exposure"]["account_id"] == account]
                if not exposure.empty:
                    st.write(f"Network exposure (highest): {exposure['exposure'].max():.1f}")
                if st.button("Why did the AI score it?", key=f"shap-{account}"):
                    ai = out["ai"][out["ai"]["account_id"] == account]
                    snapshot = ai.loc[ai["xgb"].idxmax(), "time"]  # its highest-scoring hour
                    feats = out["features"]
                    rows = feats[(feats["account_id"] == account) & (feats["time"] == snapshot)]
                    reasons = models.explain(shared.booster(), models.model_inputs(rows, out["signals"]))
                    st.write(f"Top inputs that raised the AI score at {snapshot:%d %b %H:%M}:")
                    st.dataframe(reasons[["input", "value", "contribution"]], hide_index=True)
            if st.button(f"Open account {account}"):
                st.session_state["account_id"] = account
                st.switch_page("views/account.py")

    st.subheader("Timeline")
    timeline = px.scatter(pays, x="timestamp", y="from_account", size="amount", color="channel",
                          hover_data=["txn_id", "to_account", "amount"],
                          labels={"timestamp": "Time", "from_account": "Paid by"})
    st.plotly_chart(timeline, width="stretch")
    st.dataframe(pays[["txn_id", "timestamp", "from_account", "to_account", "amount", "channel"]], hide_index=True,
                 width="stretch")

    st.subheader("Analyst decision")
    with st.form(f"decision-{case_id}"):
        choice = st.radio("Decision", decisions.CHOICES)
        note = st.text_area("Note")
        if st.form_submit_button("Save decision"):
            decisions.save(decisions.case_key(case["payments"]), case_id, choice, note)
            st.success("Saved.")
    st.dataframe(decisions.history(decisions.case_key(case["payments"])), hide_index=True, width="stretch")
