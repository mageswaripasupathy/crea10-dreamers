
from collections import Counter

from app.services.data_loader import load_creators
from app.services.eligibility import evaluate_creator

creators = load_creators()

print("HOME MARKET AUDIENCE VALUES")
print("Minimum:", creators["home_market_audience_pct"].min())
print("Maximum:", creators["home_market_audience_pct"].max())
print("First 20 values:")
print(creators["home_market_audience_pct"].head(20).tolist())

print("\nCreators meeting 50% threshold:")
print(
    (creators["home_market_audience_pct"] >= 50).sum()
)

print("Creators meeting 0.50 threshold:")
print(
    (creators["home_market_audience_pct"] >= 0.50).sum()
)

reason_counts = Counter()
rejected_by_market = Counter()

print("REJECTION ANALYSIS\n")

for _, row in creators.iterrows():
    creator = row.to_dict()
    result = evaluate_creator(creator)

    if not result["eligible"]:
        rejected_by_market[creator["market"]] += 1

        for reason in result["rejection_reasons"]:
            reason_counts[reason] += 1

print("REJECTION REASONS:")
for reason, count in reason_counts.most_common():
    print(f"{reason}: {count}")

print("\nREJECTED BY MARKET:")
for market, count in rejected_by_market.items():
    print(f"{market}: {count}")

print("\nSAMPLE REJECTED CREATORS:")
shown = 0

for _, row in creators.iterrows():
    creator = row.to_dict()
    result = evaluate_creator(creator)

    if not result["eligible"]:
        print(f"\n{creator['creator_name']} ({creator['market']})")
        for reason in result["rejection_reasons"]:
            print(" -", reason)

        shown += 1
        if shown == 5:
            break
