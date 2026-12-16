"""Stage 6: account scores. At each midnight: the strongest signal per family over 7 days, then families + AI -> 0-100.

High needs a score of 70+, 2+ families in the same 7 days and no innocent explanation that fits. In the first 14 days
of data (the warm-up) one of the families must also be the group family. Scores mean review priority, not
probability of guilt.
"""
import numpy as np
import pandas as pd

from engine.detectors.group import midnights
from engine.schema import FAMILIES

SCORE_WINDOW = pd.Timedelta(days=7)
FAMILY_WEIGHT = 0.7   # on the average of the two strongest families, so one family alone gives at most 35
AI_WEIGHT = 0.3
AI_TOP = 99.0         # AI percentiles only count in the top 1%: 50 there, 100 at the top 0.1%
AI_EXTREME = 99.9
HIGH_SCORE = 70
MEDIUM_SCORE = 40
HIGH_MIN_FAMILIES = 2
# First 14 days of data: the innocent checks have no history yet, so High also needs group evidence (accounts linked
# by a shared device, contacts, a tight group or a ring pattern), not just one account's own activity
WARM_UP = pd.Timedelta(days=14)

SCORE_COLUMNS = ["account_id", "midnight", *FAMILIES, "xgb", "iforest", "score", "families", "innocent", "level"]


def ai_part(percentiles):
    """0 below the top 1%, 50 at the top 1%, 100 at the top 0.1%, linear in between."""
    scaled = 50 + 50 * ((percentiles - AI_TOP) / (AI_EXTREME - AI_TOP)).clip(0, 1)
    return scaled.where(percentiles >= AI_TOP, 0.0)


def strongest(signals, ai, midnight):
    """Per account with a signal in the 7 days up to `midnight`: strongest strength per family and best AI scores."""
    recent = signals[(signals["time"] > midnight - SCORE_WINDOW) & (signals["time"] <= midnight)]
    if recent.empty:
        return recent
    families = recent.pivot_table(index="account_id", columns="family", values="strength", aggfunc="max")
    families = families.reindex(columns=FAMILIES).fillna(0.0)
    recent_ai = ai[(ai["time"] > midnight - SCORE_WINDOW) & (ai["time"] <= midnight)]
    best_ai = recent_ai.groupby("account_id")[["xgb", "iforest"]].max()
    rows = families.join(best_ai).fillna(0.0).astype(float)
    return rows.rename_axis(index="account_id", columns=None).reset_index().assign(midnight=midnight)


def score_accounts(txns, signals, ai, checks, family_weight=FAMILY_WEIGHT, ai_weight=AI_WEIGHT,
                   ai_columns=("xgb", "iforest"), high_score=HIGH_SCORE):
    """Account scores (SCORE_COLUMNS) at every midnight, for accounts with a signal in the 7 days up to it.

    `ai` has one row per features snapshot (account_id, time, xgb, iforest percentiles); `checks` is
    explain.innocent_checks output. The weights, AI columns and High cut-off can be changed for evaluation.
    """
    rows = [strongest(signals, ai, midnight) for midnight in midnights(txns)]
    rows = [r for r in rows if not r.empty]
    if not rows:
        return pd.DataFrame(columns=SCORE_COLUMNS)
    scores = pd.concat(rows, ignore_index=True)
    top_two = np.sort(scores[FAMILIES].to_numpy(), axis=1)[:, -2:].mean(axis=1)
    ai_score = sum(ai_part(scores[column]) for column in ai_columns) / len(ai_columns)
    scores["score"] = (family_weight * top_two + ai_weight * ai_score).round(1)
    scores["families"] = (scores[FAMILIES] > 0).sum(axis=1)
    # Innocent: any check fits for this account at this midnight
    fit = checks[checks["known_contacts"].astype(bool) | checks["steady_history"].astype(bool)]
    fit_keys = set(zip(fit["account_id"], fit["midnight"]))
    scores["innocent"] = [key in fit_keys for key in zip(scores["account_id"], scores["midnight"])]
    warmed_up = (scores["midnight"] >= txns["timestamp"].min().normalize() + WARM_UP) | (scores["group"] > 0)
    high = (scores["score"] >= high_score) & (scores["families"] >= HIGH_MIN_FAMILIES) & ~scores["innocent"] & warmed_up
    scores["level"] = np.select([high, scores["score"] >= MEDIUM_SCORE], ["High", "Medium"], "Low")
    return scores[SCORE_COLUMNS].sort_values(["midnight", "account_id"], ignore_index=True)
