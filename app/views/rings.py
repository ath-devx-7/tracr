"""Rings page: suspicious groups (communities scoring 50+) and money loops, each with its money graph."""
import streamlit as st
from st_cytoscape import cytoscape

import shared

st.title("Rings")
st.caption("Tight groups found after removing big hubs, scored on flagged members, money kept inside and new "
           "accounts. Being in a group raises review priority but never flags anyone on its own.")


def best_levels(scores):
    """Map account -> its best level over all midnights (High beats Medium beats Low)."""
    order = {"High": 3, "Medium": 2, "Low": 1}
    best = scores.assign(rank=scores["level"].map(order)).sort_values("rank").drop_duplicates("account_id", keep="last")
    return dict(zip(best["account_id"], best["level"]))


def show_group(table, key):
    """Table of groups; the selected one is drawn as a money graph."""
    picked = st.dataframe(table.drop(columns="evidence"), hide_index=True, on_select="rerun",
                          selection_mode="single-row", width="stretch", key=f"table-{key}")
    rows = picked.selection.rows if picked else []
    if rows:
        ids = table.iloc[rows[0]]["evidence"].split(",")
        pays = out["txns"].set_index("txn_id").loc[ids].reset_index()
        cytoscape(shared.money_graph_elements(pays, levels), shared.GRAPH_STYLE, height="420px",
                  selection_type="single", key=f"graph-{key}-{rows[0]}")


if shared.ready():
    out = shared.outputs()
    signals = out["signals"]
    levels = best_levels(out["scores"])

    st.subheader("Suspicious groups")
    flagged = signals[signals["signal"] == "community"].merge(
        out["communities"], left_on=["account_id", "time"], right_on=["account_id", "midnight"])
    groups = flagged.groupby(["midnight", "community"]).agg(
        members=("account_id", lambda a: ", ".join(sorted(a))), size=("account_id", "size"),
        score=("strength", "max"), reason=("reason", "first"), evidence=("evidence", "first")).reset_index()
    # The same group is found again on later days: keep its best day only
    groups = groups.sort_values("score", ascending=False).drop_duplicates("members").reset_index(drop=True)
    if groups.empty:
        st.info("No group scored 50 or more.")
    else:
        groups["found"] = groups["midnight"].dt.strftime("%d %b")
        show_group(groups[["found", "size", "score", "members", "reason", "evidence"]], "groups")

    st.subheader("Money loops")
    loops = signals[signals["signal"] == "money_loop"].groupby("evidence").agg(
        members=("account_id", lambda a: ", ".join(sorted(set(a)))), strength=("strength", "max"),
        reason=("reason", "first")).reset_index()
    if loops.empty:
        st.info("No money loops found.")
    else:
        loops = loops.sort_values("strength", ascending=False).reset_index(drop=True)
        show_group(loops[["strength", "members", "reason", "evidence"]], "loops")
