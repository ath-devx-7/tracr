"""Account page: one account's scores and network exposure over time, its signals with payment IDs, and payments."""
import plotly.graph_objects as go
import streamlit as st

import shared
from engine.explain import check_text

st.title("Account")

if shared.ready():
    out = shared.outputs()
    scores = out["scores"]
    if scores.empty:
        st.info("No account has a signal yet.")
        st.stop()
    # Accounts with a score, highest best score first
    ranked = scores.groupby("account_id")["score"].max().sort_values(ascending=False).index.tolist()
    wanted = st.session_state.get("account_id", ranked[0])
    account = st.selectbox("Account", ranked, index=ranked.index(wanted) if wanted in ranked else 0)
    info = out["accounts"].set_index("account_id").loc[account]
    own = scores[scores["account_id"] == account].sort_values("midnight")
    best = own.loc[own["score"].idxmax()]

    st.write(f"**Type:** {info['type']} · **Opened:** {info['opened_on']:%d %b %Y}")  # text, so it is never cut off
    cols = st.columns(2)
    cols[0].metric("Best score", best["score"])
    cols[1].metric("Best level", "High" if (own["level"] == "High").any() else best["level"])
    in_cases = out["members"].loc[out["members"]["account_id"] == account, "case_id"].tolist()
    st.write("In cases: " + (", ".join(in_cases) if in_cases else "none"))

    st.subheader("Score and network exposure over time")
    exposure = out["exposure"][out["exposure"]["account_id"] == account].sort_values("midnight")
    chart = go.Figure([go.Scatter(x=own["midnight"], y=own["score"], name="Account score", mode="lines+markers"),
                       go.Scatter(x=exposure["midnight"], y=exposure["exposure"], name="Network exposure",
                                  mode="lines+markers")])
    chart.add_hline(y=70, line_dash="dot", annotation_text="High needs 70+ and 2 families")
    chart.update_layout(yaxis_range=[0, 100], height=320)
    st.plotly_chart(chart, width="stretch")
    st.caption("Network exposure is shown separately and never makes an account High on its own.")

    st.subheader("Signals (with the payment IDs behind each)")
    own_signals = out["signals"][out["signals"]["account_id"] == account].sort_values("time")
    st.dataframe(own_signals[["time", "family", "signal", "strength", "reason", "evidence"]], hide_index=True,
                 width="stretch")

    st.subheader("Innocent explanations checked (best day)")
    checks = out["checks"]
    row = checks[(checks["account_id"] == account) & (checks["midnight"] == best["midnight"])]
    if row.empty:
        st.write("No checks recorded for that day.")
    else:
        for line in check_text(row.iloc[0]):
            st.markdown(f"- {line}")

    st.subheader("Payments")
    txns = out["txns"]
    own_pays = txns[(txns["from_account"] == account) | (txns["to_account"] == account)].sort_values("timestamp")
    st.dataframe(own_pays, hide_index=True, width="stretch")
