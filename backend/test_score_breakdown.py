
from app.services.data_loader import load_creators
from app.services.ranking import rank_creators

creators = load_creators()
ranked, rejected = rank_creators(creators)

columns = [
    "creator_name",
    "market",
    "campaign_match_score",
    "content_relevance_score",
    "audience_demographics_score",
    "home_market_score",
    "engagement_score",
    "relevance_score",
    "engagement_rate",
    "home_market_audience_pct",
]

print("\nTOP SHORTLISTED CREATORS BY MARKET\n")

for market, group in ranked.groupby("market"):
    print(f"\n--- {market} ---")

    shortlisted = group[
        group["shortlist_status"] == "Shortlisted"
    ].head(2)

    print(shortlisted[columns].to_string(index=False))
