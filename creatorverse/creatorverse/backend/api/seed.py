"""Load the creator workbook into DynamoDB. Run from repo root (deploy.sh does this)."""
from __future__ import annotations

import argparse
import json
import math
from decimal import Decimal
from pathlib import Path

import pandas as pd

from backend.data.generate_synthetic import MARKETS
from backend.data.load_dataset import load_dataset
from backend.engine.gates import evaluate


def clean(v):
    """Convert pandas/numpy values to DynamoDB-safe types. Returns None for missing values."""
    if hasattr(v, "item") and not isinstance(v, (str, bytes)):
        v = v.item()
    if v is None or v is pd.NA or v is pd.NaT:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, float):
        return None if math.isnan(v) else Decimal(str(round(v, 4)))
    if isinstance(v, int):
        return Decimal(v)
    return str(v)


def build_items(tables: dict) -> list[dict]:
    m = tables["creator_master"].set_index("Creator_ID", drop=False)
    a = tables["creator_audience"].set_index("Creator_ID")
    r = tables["eligibility_rights"].set_index("Creator_ID")
    ref = tables["dataset_reference"].set_index("Creator_ID")

    gates = {cid: evaluate(c.to_dict(), a.loc[cid].to_dict(), r.loc[cid].to_dict(), c["Country"])
             for cid, c in m.iterrows()}

    # Shortlist: top-N eligible per market by relevance score (verified to reproduce the workbook shortlist).
    rank = {}
    for market, cfg in MARKETS.items():
        pool = [cid for cid in m.index if m.loc[cid, "Country"] == market and gates[cid].passed]
        pool.sort(key=lambda cid: (-float(m.loc[cid, "Content_Quality_Score"]), cid))
        for i, cid in enumerate(pool[: cfg["required"]], start=1):
            rank[cid] = i

    items = []
    for cid, c in m.iterrows():
        g, ar, rr, rf = gates[cid], a.loc[cid], r.loc[cid], ref.loc[cid]
        if cid in rank:
            status = "Shortlisted"
        elif g.passed:
            status = "Reserve"
        else:
            status = "Rejected"
        scalars = {
            "creator_id": cid, "creator_name": c["Creator_Name"], "channel_id": c["Channel_ID"],
            "market": c["Country"], "language": c["Language"], "is_adult": bool(c["Is_Adult"]),
            "category": c["Category"], "followers": c["Followers_Count"],
            "engagement_rate_pct": c["Engagement_Rate_Pct"], "relevance_score": c["Content_Quality_Score"],
            "home_market_audience_pct": ar["Home_Market_Audience_Pct"], "age_18_34_pct": ar["Age_18_34_Pct"],
            "usage_scope": rr["Usage_Scope"], "consent_expiry": rr["Consent_Expiry_Date"],
            "brand_safety_risk": rr["Brand_Safety_Risk"], "eligible": g.passed,
            "shortlist_rank": rank.get(cid), "shortlist_status": status,
            "dataset_eligible": bool(rf["Dataset_Eligible"]), "dataset_status": rf["Dataset_Status"],
        }
        item = {k: clean(v) for k, v in scalars.items()}
        item = {k: v for k, v in item.items() if v is not None}
        item["rejection_reasons"] = list(g.reasons)
        items.append(item)
    return items


def main() -> None:
    import boto3

    parser = argparse.ArgumentParser()
    parser.add_argument("--workbook", default="backend/data/source/Solvane_HydraVeil_Creator_Dataset.xlsx")
    parser.add_argument("--outputs", default="cdk-outputs.json")
    parser.add_argument("--region", required=True)
    args = parser.parse_args()

    stack = json.loads(Path(args.outputs).read_text())["CreatorVerseStack"]
    table_name = stack["CreatorsTableName"]

    items = build_items(load_dataset(args.workbook))
    table = boto3.resource("dynamodb", region_name=args.region).Table(table_name)
    with table.batch_writer() as writer:
        for item in items:
            writer.put_item(Item=item)

    shortlisted = sum(1 for i in items if i["shortlist_status"] == "Shortlisted")
    eligible = sum(1 for i in items if i["eligible"])
    print(f"Seeded {len(items)} creators ({eligible} eligible, {shortlisted} shortlisted) into {table_name}")


if __name__ == "__main__":
    main()
