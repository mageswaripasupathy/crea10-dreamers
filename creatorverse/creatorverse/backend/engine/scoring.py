"""Deterministic scoring and market-wise shortlist selection. Only eligible creators are scored."""
from __future__ import annotations

import pandas as pd

from backend.data.generate_synthetic import MARKETS
from backend.engine.gates import evaluate

WEIGHTS = {
    "audience_match": 0.25,
    "market_fit": 0.25,
    "language_fit": 0.15,
    "content_relevance": 0.15,
    "engagement": 0.20,
}
ENGAGEMENT_CAP_PCT = 8.0  # engagement rates above this are scored as 1.0


def score_creator(master: pd.Series, audience: pd.Series, market: str) -> dict:
    cfg = MARKETS[market]
    age_share = audience["Age_18_34_Pct"] / 100
    skin = audience["Skincare_Interest_Pct"]
    # Dataset has no skincare-interest percentage; fall back to age share alone.
    audience_match = age_share if pd.isna(skin) else 0.5 * age_share + 0.5 * skin / 100
    market_fit = audience["Home_Market_Audience_Pct"] / 100
    language_fit = 1.0 if master["Language"] in cfg["languages"] else 0.5  # regional extras score lower
    content_relevance = master["Content_Quality_Score"]
    engagement = min(master["Engagement_Rate_Pct"] / ENGAGEMENT_CAP_PCT, 1.0)
    parts = {
        "audience_match": audience_match, "market_fit": market_fit, "language_fit": language_fit,
        "content_relevance": content_relevance, "engagement": engagement,
    }
    overall = sum(WEIGHTS[k] * v for k, v in parts.items())
    return {**{k: round(float(v), 3) for k, v in parts.items()}, "overall_score": round(float(overall), 3)}


def build_shortlist(tables: dict[str, pd.DataFrame]) -> dict:
    master = tables["creator_master"].set_index("Creator_ID", drop=False)
    audience = tables["creator_audience"].set_index("Creator_ID")
    rights = tables["eligibility_rights"].set_index("Creator_ID")

    audit, shortlist, shortages = [], {}, {}
    for market, cfg in MARKETS.items():
        eligible_scores = []
        for cid, m in master[master["Country"] == market].iterrows():
            gate = evaluate(m.to_dict(), audience.loc[cid].to_dict(), rights.loc[cid].to_dict(), market)
            audit.append({"creator_id": cid, "market": market,
                          "eligible": gate.passed, "reasons": gate.reasons})
            if gate.passed:
                scores = score_creator(m, audience.loc[cid], market)
                eligible_scores.append({"creator_id": cid, **scores})

        ranked = sorted(eligible_scores, key=lambda r: (-r["overall_score"], r["creator_id"]))
        picked = ranked[: cfg["required"]]
        shortlist[market] = picked
        if len(picked) < cfg["required"]:
            shortages[market] = cfg["required"] - len(picked)

    return {"shortlist": shortlist, "audit": audit, "shortages": shortages}
