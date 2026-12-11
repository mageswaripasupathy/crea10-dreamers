
from app.services.data_loader import load_creators
from app.services.ranking import rank_creators

creators = load_creators()

ranked, rejected = rank_creators(creators)

print("\nTOTAL CREATORS:", len(creators))
print("ELIGIBLE:", len(ranked))
print("REJECTED:", len(rejected))

print("\nMARKET-WISE SHORTLIST:")

for market, group in ranked.groupby("market"):
    shortlisted = group[group["shortlist_status"] == "Shortlisted"]
    reserves = group[group["shortlist_status"] == "Reserve"]

    print(f"\n{market}")
    print("Shortlisted:", len(shortlisted))
    print("Reserves:", len(reserves))

    print(
        shortlisted[
            [
                "creator_name",
                "campaign_match_score",
                "shortlist_rank",
                "shortlist_status"
            ]
        ].to_string(index=False)
    )

print("\nTOP 5 OVERALL:")
print(
    ranked.sort_values(
        "campaign_match_score",
        ascending=False
    )[
        ["creator_name", "market", "campaign_match_score"]
    ].head(5).to_string(index=False)
)
