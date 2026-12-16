"""Flow checks: pass-through, traced layering chains, channel switch, nothing stays (slow mule), scatter-gather
and money loops."""
import networkx as nx
import pandas as pd

from engine.detectors import strength
from engine.detectors.group import window
from engine.schema import CASH_ACCOUNT, OPENING_LOT, SIGNAL_COLUMNS, UPI_LIMIT

FAMILY = "flow"
MIN_FLOW_AMOUNT = 10_000  # flow checks ignore money (and inflow) under Rs 10,000

# Layering chains
CHAIN_WINDOW = pd.Timedelta(hours=24)  # money must leave an account within 24 hours to link two payments
CONTINUE_SHARE = 0.7    # 70%+ of the money paid at one level must continue to later levels
MIN_HOPS = 3            # a chain needs 3+ levels of payments
HOPS_EXTREME = 5        # 5+ hops gives full hop strength (the generator plants 3 to 5)
TRACED_EXTREME = 0.95   # 95%+ of the source money reaching the end gives full traced strength
LAYERING_RECENT = pd.Timedelta(days=7)  # a snapshot only shows chains that ended in the 7 days before it
HOUR = pd.Timedelta(hours=1)  # a pattern is also reported at the end of the clock hour in which it completed

# Pass-through and channel switch look at money that came in during the last 24 hours
RECENT_WINDOW = pd.Timedelta(hours=24)
PASS_THROUGH_TIME = pd.Timedelta(minutes=60)
PASS_THROUGH_SHARE = 0.8
PASS_THROUGH_EXTREME = 0.95  # a mule keeps only a small cut, so 95%+ passed on is as strong as it gets
SWITCH_SHARE = 0.7
SWITCH_EXTREME = 0.95        # almost all of it changed channel
CASH_OUT_CHANNELS = ["ATM", "CASH"]
BANK_CHANNELS = ["UPI", "IMPS", "NEFT"]
BANK_TRANSFERS = ["IMPS", "NEFT"]  # both are plain bank transfers for any amount, so moving between them is no switch

# Nothing stays (slow mule)
SLOW_WINDOW = pd.Timedelta(days=7)
SLOW_OUT_SHARE = 0.9      # outflow at least 90% of inflow
SLOW_BALANCE_SHARE = 0.1  # average traced balance under 10% of inflow
SLOW_OUT_EXTREME = 1.0    # everything that came in went out

# Scatter-gather
GATHER_WINDOW = pd.Timedelta(hours=48)
GATHER_MIN_MIDDLES = 3
GATHER_SHARE = 0.7
GATHER_EXTREME = 0.95     # almost all of what S sent reached G

# Money loops (searched inside each midnight community, in the 7 days before it)
LOOP_MIN_ACCOUNTS = 3
LOOP_MAX_ACCOUNTS = 6
LOOP_WINDOW = pd.Timedelta(hours=72)  # first to last payment
LOOP_RETURN_SHARE = 0.5   # 50%+ of the first payment's traced money comes back to its payer
LOOP_RETURN_EXTREME = 0.95


def by_time(txn_ids, times):
    """Unique txn IDs in time order, as one comma-separated string."""
    return ",".join(sorted(set(txn_ids), key=lambda t: (times[t], t)))


def hour_ends(moments):
    """Sorted ends of the clock hours that these moments fall in (10:30 -> 11:00)."""
    return sorted(set(pd.Series(list(moments)).dt.floor("h") + HOUR))


def snapshots_by_account(features):
    """Map account -> its features rows as dicts."""
    return {acc: rows.to_dict("records") for acc, rows in features.groupby("account_id")}


def hit(row, signal, score, evidence, reason):
    """One output row for a signal that fired at a features row."""
    return {"account_id": row["account_id"], "time": row["time"], "family": FAMILY, "signal": signal,
            "strength": score, "evidence": evidence, "reason": reason}


# ---------- layering chains ----------

def payment_links(txns, flows):
    """Flows that link two payments: Rs 10,000+ that came in by one payment and left by another within 24 hours.

    Money from OPENING or a cash deposit has no incoming payment, so the payment it funds starts a chain.
    """
    cash_deposits = txns.loc[txns["from_account"] == CASH_ACCOUNT, "txn_id"]
    keep = ((flows["in_txn_id"] != OPENING_LOT) & ~flows["in_txn_id"].isin(cash_deposits)
            & (flows["amount"] >= MIN_FLOW_AMOUNT) & (flows["out_time"] - flows["in_time"] <= CHAIN_WINDOW))
    return flows[keep]


def link_graph(links):
    """Directed graph of payments: edge in_txn -> out_txn, weighted by the rupees that went through."""
    graph = nx.DiGraph()
    graph.add_weighted_edges_from(zip(links["in_txn_id"], links["out_txn_id"], links["amount"]))
    return graph


def payment_levels(graph):
    """Lists of payments by level: level 0 has no linked inflow; otherwise 1 + the highest level feeding it."""
    level = {}
    for payment in nx.topological_sort(graph):  # every payment comes after the ones that fund it
        level[payment] = max((level[p] + 1 for p in graph.predecessors(payment)), default=0)
    levels = [[] for _ in range(max(level.values()) + 1)]
    for payment, k in level.items():
        levels[k].append(payment)
    return levels


def chain_from(graph, info):
    """One chain from a connected group of linked payments, or None if it has under 3 hops.

    Keeps adding payment levels while 70%+ of the money paid at the last kept level continues onward.
    """
    amount = info["amount"]
    levels = payment_levels(graph)
    kept = [levels[0]]
    for next_level in levels[1:]:
        continued = sum(w for _, _, w in graph.out_edges(kept[-1], data="weight"))
        if continued < CONTINUE_SHARE * amount[kept[-1]].sum():
            break
        kept.append(next_level)
    if len(kept) < MIN_HOPS:
        return None
    txn_ids = [p for level in kept for p in level]
    times = info.loc[txn_ids, "timestamp"]
    source_amount = amount[kept[0]].sum()
    reached = sum(w for _, _, w in graph.in_edges(kept[-1], data="weight"))  # traced money in the last payments
    # Account levels: who paid the first payments (sources), then who received each level (CASH is not an account)
    accounts = [set(info.loc[kept[0], "from_account"])]
    accounts += [set(info.loc[level, "to_account"]) - {CASH_ACCOUNT} for level in kept]
    return {"levels": accounts, "hops": len(kept), "txn_ids": txn_ids, "start": times.min(), "end": times.max(),
            "source_amount": source_amount, "traced_share": reached / source_amount,
            "accounts": set().union(*accounts)}


def chains_in(graph, info):
    """All chains of 3+ hops in a payment graph, at most one per connected group of payments."""
    chains = [chain_from(graph.subgraph(group), info) for group in nx.weakly_connected_components(graph)]
    return [chain for chain in chains if chain]


def find_chains(txns, flows):
    """Layering chains found by following FIFO-traced money from payment to payment (see chain_from)."""
    return chains_in(link_graph(payment_links(txns, flows)), txns.set_index("txn_id"))


def chain_hit(row, chain, times):
    """layering_chain row for one member of a chain."""
    score = (strength(chain["hops"], MIN_HOPS, HOPS_EXTREME)
             + strength(chain["traced_share"], CONTINUE_SHARE, TRACED_EXTREME)) / 2
    sources = len(chain["levels"][0])
    reason = (f"Part of a {chain['hops']}-hop money chain ({chain['start']:%d %b %H:%M} to "
              f"{chain['end']:%d %b %H:%M}): {chain['traced_share']:.0%} of Rs {chain['source_amount']:,.0f} "
              f"from {sources} source account(s) traced to the last account")
    if chain["traced_share"] > 1:  # the middle accounts added their own or untraced money along the way
        reached = chain["traced_share"] * chain["source_amount"]
        reason = (f"Part of a {chain['hops']}-hop money chain ({chain['start']:%d %b %H:%M} to "
                  f"{chain['end']:%d %b %H:%M}): Rs {reached:,.0f} reached the last account, more than the "
                  f"Rs {chain['source_amount']:,.0f} sent by {sources} source account(s), because accounts "
                  f"along the chain added money of their own")
    return hit(row, "layering_chain", round(score, 1), by_time(chain["txn_ids"], times), reason)


def chain_members(chain):
    """Accounts that received money in the chain (everyone but pure sources, who may be victims)."""
    return set().union(*chain["levels"][1:])


def chains_before(time, graph, group, pay_time, info, cache):
    """Chains in one linked group of payments, using only its payments before `time`.

    `cache` maps a payment count to chains: the same count before a time always means the same payments.
    """
    before = [p for p in group if pay_time[p] < time]
    if len(before) not in cache:
        cache[len(before)] = chains_in(graph.subgraph(before), info)
    return cache[len(before)]


def layering_chain(features, txns, flows, times):
    """Middle and end members of layering chains, rebuilt from only the payments before each row's time.

    Rows: every member at the end of the hour in which its chain completed, and members' own snapshots
    while the chain ended less than 7 days before.
    """
    info = txns.set_index("txn_id")
    graph = link_graph(payment_links(txns, flows))
    snaps = snapshots_by_account(features)
    hits = []
    for group in nx.weakly_connected_components(graph):
        if len(payment_levels(graph.subgraph(group))) < MIN_HOPS:
            continue  # with fewer payments it can only be shorter, so it is never a chain
        pay_time = info.loc[list(group), "timestamp"].to_dict()
        cache = {}
        # Pattern complete: chains whose last payment was in the hour just ended
        for end in hour_ends(pay_time.values()):
            for chain in chains_before(end, graph, group, pay_time, info, cache):
                if chain["end"] >= end - HOUR:
                    hits += [chain_hit({"account_id": acc, "time": end}, chain, times) for acc in chain_members(chain)]
        # Members' own snapshots, for chains that ended in the last 7 days
        receivers = set(info.loc[list(group), "to_account"])
        for acc in receivers & snaps.keys():
            for row in snaps[acc]:
                for chain in chains_before(row["time"], graph, group, pay_time, info, cache):
                    if acc in chain_members(chain) and chain["end"] >= row["time"] - LAYERING_RECENT:
                        hits.append(chain_hit(row, chain, times))
    return hits


# ---------- per-account checks ----------

def paid_in_pieces(txns, flows):
    """Map account -> its traced money that came in by payment (not OPENING), with in and out channels and amounts."""
    info = txns.set_index("txn_id")
    pieces = flows[flows["in_txn_id"] != OPENING_LOT]
    pieces = pieces.assign(in_channel=pieces["in_txn_id"].map(info["channel"]),
                           out_channel=pieces["out_txn_id"].map(info["channel"]),
                           in_paid=pieces["in_txn_id"].map(info["amount"]),
                           out_paid=pieces["out_txn_id"].map(info["amount"]))
    return dict(tuple(pieces.groupby("account_id")))


def recent_pieces(pieces, row):
    """The account's traced money that came in during the 24 hours before the snapshot and left before it."""
    p = pieces[row["account_id"]]
    return p[(p["in_time"] >= row["time"] - RECENT_WINDOW) & (p["in_time"] < row["time"]) & (p["out_time"] < row["time"])]


def busy_rows(features, pieces, inflow_col):
    """Features rows with Rs 10,000+ inflow in the window and some traced money to look at."""
    return features[(features[inflow_col] >= MIN_FLOW_AMOUNT) & features["account_id"].isin(list(pieces))]


def passed_on_rows(features, pieces, min_share):
    """Busy rows where at least min_share of the 24h inflow already left (a quick filter; nothing can pass otherwise)."""
    rows = busy_rows(features, pieces, "in_amount_24h")
    return rows[rows["pass_on_share_24h"] >= min_share]


def pass_through(features, pieces, times):
    """80%+ of the last 24 hours' inflow left within 60 minutes of arriving."""
    hits = []
    for row in passed_on_rows(features, pieces, PASS_THROUGH_SHARE).to_dict("records"):
        recent = recent_pieces(pieces, row)
        fast = recent[recent["out_time"] - recent["in_time"] <= PASS_THROUGH_TIME]
        share = fast["amount"].sum() / row["in_amount_24h"]
        if share >= PASS_THROUGH_SHARE:
            reason = (f"{share:.0%} of Rs {row['in_amount_24h']:,.0f} received in the last 24h "
                      f"left within 60 minutes of arriving")
            evidence = by_time([*fast["in_txn_id"], *fast["out_txn_id"]], times)
            hits.append(hit(row, "pass_through", strength(share, PASS_THROUGH_SHARE, PASS_THROUGH_EXTREME),
                            evidence, reason))
    return hits


def forced_by_upi_limit(pieces):
    """True where a UPI <-> IMPS/NEFT change was forced: one of the two payments was too big for UPI."""
    bank_only = pieces["in_channel"].isin(BANK_CHANNELS) & pieces["out_channel"].isin(BANK_CHANNELS)
    upi_side = (pieces["in_channel"] == "UPI") | (pieces["out_channel"] == "UPI")
    too_big = (pieces["in_paid"] > UPI_LIMIT) | (pieces["out_paid"] > UPI_LIMIT)
    return bank_only & upi_side & too_big


def channel_switch(features, pieces, times):
    """70%+ of the last 24 hours' inflow left on a different channel than it came in on, or as cash."""
    hits = []
    for row in passed_on_rows(features, pieces, SWITCH_SHARE).to_dict("records"):
        recent = recent_pieces(pieces, row)
        both_transfers = recent["in_channel"].isin(BANK_TRANSFERS) & recent["out_channel"].isin(BANK_TRANSFERS)
        switched = (recent["out_channel"] != recent["in_channel"]) & ~both_transfers & ~forced_by_upi_limit(recent)
        moved = recent[recent["out_channel"].isin(CASH_OUT_CHANNELS) | switched]
        share = moved["amount"].sum() / row["in_amount_24h"]
        if share >= SWITCH_SHARE:
            reason = (f"{share:.0%} of Rs {row['in_amount_24h']:,.0f} received in the last 24h "
                      f"left on a different channel or as cash")
            evidence = by_time([*moved["in_txn_id"], *moved["out_txn_id"]], times)
            hits.append(hit(row, "channel_switch", strength(share, SWITCH_SHARE, SWITCH_EXTREME), evidence, reason))
    return hits


def seconds_until(end, moments, start):
    """Seconds from each moment (or the window start, if later) until the window end."""
    return (end - moments.clip(lower=start)).dt.total_seconds()


def nothing_stays(features, pieces, incoming, times):
    """Over 7 days, 90%+ of the inflow was traced leaving again and the traced balance averaged under 10% of it.

    Measured on traced money, so paying out older savings (e.g. salaries) does not count as passing money on.
    """
    hits = []
    rows = busy_rows(features, pieces, "in_amount_7d")
    rows = rows[rows["pass_on_share_7d"] >= SLOW_OUT_SHARE]
    for row in rows.to_dict("records"):
        end, start = row["time"], row["time"] - SLOW_WINDOW
        lots = incoming[row["account_id"]]
        lots = lots[lots["timestamp"] < end]
        spent = pieces[row["account_id"]]
        spent = spent[spent["out_time"] < end]
        # Rupee-seconds held in the window: each rupee counts from arrival until the end, minus from leaving until the end
        held = ((lots["amount"] * seconds_until(end, lots["timestamp"], start)).sum()
                - (spent["amount"] * seconds_until(end, spent["out_time"], start)).sum())
        balance_share = held / SLOW_WINDOW.total_seconds() / row["in_amount_7d"]
        if balance_share < SLOW_BALANCE_SHARE:
            out_share = row["pass_on_share_7d"]
            reason = (f"Over 7 days {out_share:.0%} of Rs {row['in_amount_7d']:,.0f} received was traced leaving "
                      f"again; the average balance of that money was only {balance_share:.0%} of it")
            evidence = by_time([*lots.loc[lots["timestamp"] >= start, "txn_id"],
                                *spent.loc[spent["out_time"] >= start, "out_txn_id"]], times)
            hits.append(hit(row, "nothing_stays", strength(out_share, SLOW_OUT_SHARE, SLOW_OUT_EXTREME),
                            evidence, reason))
    return hits


# ---------- scatter-gather ----------

def gather_pieces(txns, flows):
    """Traced money that went source -> middle (account_id) -> gatherer, for pairs that ever had 3+ middles."""
    info = txns.set_index("txn_id")
    p = flows[flows["in_txn_id"] != OPENING_LOT]
    p = p.assign(source=p["in_txn_id"].map(info["from_account"]), gatherer=p["out_txn_id"].map(info["to_account"]))
    p = p[(p["source"] != CASH_ACCOUNT) & (p["gatherer"] != CASH_ACCOUNT) & (p["gatherer"] != p["source"])
          & (p["out_time"] - p["in_time"] < GATHER_WINDOW)]  # money held 48h+ never fits in a 48h window
    # Fewer middles or less money over all time means the same at any single time, so drop those pairs early
    pair = p.groupby(["source", "gatherer"])
    keep = ((pair["account_id"].transform("nunique") >= GATHER_MIN_MIDDLES)
            & (pair["amount"].transform("sum") >= MIN_FLOW_AMOUNT))
    return p[keep]


def gather_pattern(group, paid, end):
    """Check one (source, gatherer) pair in the 48 hours before `end`.

    Returns (pieces in the window, rupees S sent to those middles, share traced to G), or None if no pattern.
    """
    start = end - GATHER_WINDOW
    group = group[(group["in_time"] >= start) & (group["out_time"] < end)]
    middles = set(group["account_id"])
    if len(middles) < GATHER_MIN_MIDDLES:
        return None
    sent = paid.loc[(paid["from_account"] == group["source"].iloc[0]) & paid["to_account"].isin(middles)
                    & (paid["timestamp"] >= start) & (paid["timestamp"] < end), "amount"].sum()
    traced = group["amount"].sum()
    if traced < MIN_FLOW_AMOUNT or traced < GATHER_SHARE * sent:
        return None
    return group, sent, traced / sent


def gather_hit(row, pattern, times):
    """scatter_gather row for one middle or gatherer of a found pattern."""
    group, sent, share = pattern
    reason = (f"{group['source'].iloc[0]} spread Rs {sent:,.0f} over {group['account_id'].nunique()} accounts "
              f"within 48h and {share:.0%} of it was traced to {group['gatherer'].iloc[0]}")
    evidence = by_time([*group["in_txn_id"], *group["out_txn_id"]], times)
    return hit(row, "scatter_gather", strength(share, GATHER_SHARE, GATHER_EXTREME), evidence, reason)


def scatter_gather(features, txns, flows, times):
    """S pays 3+ middles that each pass money to the same G within 48 hours, and G gets 70%+ of what S sent.

    Flags the middles and G (S may be a victim, so not S). Rows: every member at the end of the hour in which
    the pattern completed, and members' own snapshots while the pattern is inside their 48-hour window.
    """
    pieces = gather_pieces(txns, flows)
    paid = txns[txns["from_account"].isin(pieces["source"])]  # payments by possible sources
    snaps = snapshots_by_account(features)
    hits = []
    for (source, gatherer), group in pieces.groupby(["source", "gatherer"]):
        # Pattern complete: it holds now and a middle paid G in the hour just ended
        for end in hour_ends(group["out_time"]):
            pattern = gather_pattern(group, paid, end)
            if pattern and pattern[0]["out_time"].max() >= end - HOUR:
                members = {gatherer, *pattern[0]["account_id"]}
                hits += [gather_hit({"account_id": acc, "time": end}, pattern, times) for acc in members]
        # Members' own snapshots
        for acc in {gatherer, *group["account_id"]} & snaps.keys():
            for row in snaps[acc]:
                pattern = gather_pattern(group, paid, row["time"])
                if pattern and acc in {gatherer, *pattern[0]["account_id"]}:
                    hits.append(gather_hit(row, pattern, times))
    return hits


# ---------- money loops ----------

def loops_from(first, graph, info):
    """Loops of 3-6 accounts that start with payment `first`, following linked payments in `graph`.

    Returns (payments, share of the first payment's traced money that came back to its payer) pairs.
    """
    origin, start = info.at[first, "from_account"], info.at[first, "timestamp"]
    found = []
    stack = [([first], [origin, info.at[first, "to_account"]], 1.0)]  # (payments, accounts so far, share)
    while stack:
        path, accounts, share = stack.pop()
        if accounts[-1] == origin:  # money is back with the first payer
            if len(path) >= LOOP_MIN_ACCOUNTS:
                found.append((path, share))
            continue
        if len(path) == LOOP_MAX_ACCOUNTS:
            continue
        for nxt in graph.successors(path[-1]):  # linked payments always come later in time
            receiver = info.at[nxt, "to_account"]
            if receiver in accounts[1:] or info.at[nxt, "timestamp"] - start > LOOP_WINDOW:
                continue
            # Share of this payment's money that went on in the next one
            part = graph[path[-1]][nxt]["weight"] / info.at[path[-1], "amount"]
            stack.append((path + [nxt], accounts + [receiver], share * part))
    return found


def loop_hit(account_id, midnight, path, share, info, times):
    """money_loop row for one member, timed at the midnight the loop was found."""
    origin = info.at[path[0], "from_account"]
    reason = (f"Money loop through {len(path)} accounts ({info.at[path[0], 'timestamp']:%d %b %H:%M} to "
              f"{info.at[path[-1], 'timestamp']:%d %b %H:%M}): {share:.0%} of Rs {info.at[path[0], 'amount']:,.0f} "
              f"traced back to {origin}")
    score = strength(share, LOOP_RETURN_SHARE, LOOP_RETURN_EXTREME)
    return hit({"account_id": account_id, "time": midnight}, "money_loop", score, by_time(path, times), reason)


def money_loops(txns, flows, communities, times):
    """Loops of 3-6 accounts inside one community, in time order within 72 hours, with 50%+ of the traced money back.

    Uses the communities found at each midnight and only the 7 days of payments before it. One row per member,
    timed at that midnight.
    """
    info = txns.set_index("txn_id")
    graph = link_graph(payment_links(txns, flows))
    linked = info.loc[list(graph.nodes)].reset_index()  # payments that pass traced money on, or carry it
    hits = []
    for midnight, found in communities.groupby("midnight"):
        group_of = dict(zip(found["account_id"], found["community"]))
        recent = window(linked, midnight)
        recent = recent.assign(group=recent["from_account"].map(group_of))
        inside = recent[recent["group"] == recent["to_account"].map(group_of)]  # both ends in the same community
        for _, payments in inside.groupby("group"):
            sub = graph.subgraph(payments["txn_id"])
            for first in sub:
                for path, share in loops_from(first, sub, info):
                    if share < LOOP_RETURN_SHARE:
                        continue
                    members = {info.at[p, "from_account"] for p in path}
                    hits += [loop_hit(acc, midnight, path, share, info, times) for acc in sorted(members)]
    return hits


def detect(features, txns, flows, accounts, communities):
    """All flow signals at the features snapshots (plus pattern-completion rows), using only data before each time.

    `flows` is the FIFO tracing output. `communities` is group.find_communities output (money loops are searched
    inside them). `accounts` is not needed by flow checks; it keeps detector inputs alike.
    """
    times = txns.set_index("txn_id")["timestamp"]
    pieces = paid_in_pieces(txns, flows)
    incoming = dict(tuple(txns[txns["to_account"] != CASH_ACCOUNT].groupby("to_account")))
    hits = (pass_through(features, pieces, times) + layering_chain(features, txns, flows, times)
            + channel_switch(features, pieces, times) + nothing_stays(features, pieces, incoming, times)
            + scatter_gather(features, txns, flows, times) + money_loops(txns, flows, communities, times))
    signals = pd.DataFrame(hits, columns=SIGNAL_COLUMNS)
    # One row per (account, time, signal): keep the strongest (e.g. a completion row that is also a snapshot)
    signals = signals.sort_values(["strength", "evidence"], ascending=[False, True], kind="stable")
    signals = signals.drop_duplicates(["account_id", "time", "signal"])
    return signals.sort_values(["time", "account_id", "signal"], ignore_index=True)
