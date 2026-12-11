"""
Picks the top 3 skincare creators per market from the Solvane HydraVeil
creator dataset, ranked by a composite of ABCD_Score, engagement_rate, and
views_count. Designed to be imported (get_top_creators) as well as run
standalone.

CLI:
    python3 -I predict_top_creators.py

Output:
    outputs/top_creators_by_market.json
    outputs/top_creators_by_market.csv
"""
import json
import os

import numpy as np
import pandas as pd

DATASET_PATH = os.path.join(os.path.dirname(__file__),
                             "Solvane_HydraVeil_Creator_Dataset_1000.xlsx")
OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "outputs")

MARKET_ALIASES = {
    "india": "IN", "japan": "JP", "uk": "GB", "united kingdom": "GB",
    "brazil": "BR", "uae": "AE", "united arab emirates": "AE",
}

# Composite ranking weights: ABCD score matters most, then engagement rate,
# then raw views (reach). Engagement rate and views are turned into 0-100
# percentile ranks first so they combine fairly with ABCD_Score (already 0-100).
WEIGHTS = {"abcd": 0.5, "engagement": 0.3, "views": 0.2}
TOP_N = 3


def _pct_rank(series: pd.Series) -> pd.Series:
    return series.rank(pct=True) * 100.0


def load_eligible_skincare_creators(path: str = DATASET_PATH,
                                     only_eligible: bool = True) -> pd.DataFrame:
    """Load Creator_Dataset and filter to the skincare category.

    only_eligible=True (default) additionally restricts to eligible=="Yes"
    rows, since picking a creator the campaign brief already rejected
    (under 18, no rights consent, etc.) would not be usable for promotion.
    """
    df = pd.read_excel(path, sheet_name="Creator_Dataset")
    df = df[df["skincare_niche"] == True].copy()  # noqa: E712
    if only_eligible:
        df = df[df["eligible"] == "Yes"].copy()
    return df


def _standout_pillar(row) -> str:
    pillars = {
        "Attract": row["Attract_Score"], "Brand": row["Brand_Score"],
        "Connect": row["Connect_Score"], "Direct": row["Direct_Score"],
    }
    return max(pillars, key=pillars.get)


def _build_reason(row, engagement_pct, views_pct) -> str:
    pillar = _standout_pillar(row)
    pillar_text = {
        "Attract": "strong reach and discoverability",
        "Brand": "high relevance and brand-safety fit",
        "Connect": "highly engaged, on-interest audience",
        "Direct": "clear calls-to-action and partnership readiness",
    }[pillar]
    return (
        f"ABCD score {row['ABCD_Score']:.1f}/100 (strongest in {pillar}: {pillar_text}); "
        f"engagement rate {row['engagement_rate']*100:.2f}% "
        f"(top {100 - engagement_pct:.0f}% of skincare creators in-market); "
        f"{int(row['views_count']):,} lifetime views "
        f"(top {100 - views_pct:.0f}% by reach); "
        f"{row['audience_skincare_interest_pct']*100:.0f}% of audience already "
        f"skincare-interested; brand safety: {row['brand_safety_rating']}."
    )


def get_top_creators(df: pd.DataFrame, markets: list[str], top_n: int = TOP_N) -> dict:
    """Return {market_code: [ {creator fields + composite_score + reason}, ... ]}."""
    codes = [MARKET_ALIASES.get(m.lower(), m.upper()) for m in markets]

    df = df.copy()
    df["engagement_pct"] = _pct_rank(df["engagement_rate"])
    df["views_pct"] = _pct_rank(df["views_count"])
    df["composite_score"] = (
        WEIGHTS["abcd"] * df["ABCD_Score"]
        + WEIGHTS["engagement"] * df["engagement_pct"]
        + WEIGHTS["views"] * df["views_pct"]
    )

    result = {}
    for code in codes:
        market_df = df[df["market"] == code].sort_values("composite_score", ascending=False)
        top = market_df.head(top_n)
        picks = []
        for _, row in top.iterrows():
            picks.append({
                "row_id": row["row_id"],
                "creator_name": row["creator_name"],
                "handle": row["handle"],
                "market": row["market"],
                "market_name": row["market_name"],
                "subscriber_count": int(row["subscriber_count"]),
                "views_count": int(row["views_count"]),
                "video_count": int(row["video_count"]),
                "average_views_per_video": int(row["average_views_per_video"]),
                "engagement_rate": round(float(row["engagement_rate"]), 4),
                "ABCD_Score": float(row["ABCD_Score"]),
                "Attract_Score": float(row["Attract_Score"]),
                "Brand_Score": float(row["Brand_Score"]),
                "Connect_Score": float(row["Connect_Score"]),
                "Direct_Score": float(row["Direct_Score"]),
                "composite_score": round(float(row["composite_score"]), 2),
                "engagement_pct": round(float(row["engagement_pct"]), 2),
                "views_pct": round(float(row["views_pct"]), 2),
                "audience_skincare_interest_pct": float(row["audience_skincare_interest_pct"]),
                "brand_safety_rating": row["brand_safety_rating"],
                "shortlist_status": row["shortlist_status"],
                "reason": _build_reason(row, row["engagement_pct"], row["views_pct"]),
            })
        result[code] = picks
    return result


def main():
    markets = ["india", "japan", "uk", "brazil", "uae"]
    df = load_eligible_skincare_creators()
    top_creators = get_top_creators(df, markets)

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    with open(os.path.join(OUTPUT_DIR, "top_creators_by_market.json"), "w") as f:
        json.dump(top_creators, f, indent=2)

    rows_for_csv = []
    for code, picks in top_creators.items():
        for rank, pick in enumerate(picks, start=1):
            rows_for_csv.append({"rank_in_market": rank, **pick})
    pd.DataFrame(rows_for_csv).to_csv(
        os.path.join(OUTPUT_DIR, "top_creators_by_market.csv"), index=False)

    for code, picks in top_creators.items():
        market_name = picks[0]["market_name"] if picks else code
        print(f"\n=== {market_name} ({code}) — Top {len(picks)} skincare creators ===")
        for rank, pick in enumerate(picks, start=1):
            print(f"{rank}. {pick['creator_name']} ({pick['handle']}) — "
                  f"composite {pick['composite_score']:.1f}, ABCD {pick['ABCD_Score']:.1f}")
            print(f"   Why: {pick['reason']}")

    print(f"\nSaved: {OUTPUT_DIR}/top_creators_by_market.json / .csv")


if __name__ == "__main__":
    main()
