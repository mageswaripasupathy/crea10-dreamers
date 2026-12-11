"""Load the official-input creator workbook and map it to the engine's table shape.

Source: Solvane_HydraVeil_Creator_Dataset.xlsx (sheets: Creator_Dataset, Markets, Field_Notes).
Dataset fractions (0.573) become percentages (57.3). Missing audience data is kept as NaN.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from backend.data.generate_synthetic import CAMPAIGN_ID, MARKETS


def _iso(value):
    return None if pd.isna(value) else pd.Timestamp(value).date().isoformat()


def load_dataset(path: str | Path) -> dict[str, pd.DataFrame]:
    raw = pd.read_excel(path, sheet_name="Creator_Dataset")
    raw = raw.dropna(subset=["row_id"])
    ids = raw["row_id"].astype(str)

    master = pd.DataFrame({
        "Creator_ID": ids,
        "Creator_Name": raw["display_name"],
        "Channel_ID": raw["youtube_channel.channel_id"],
        "Country": raw["market"],
        "Language": raw["content_language"],
        "Is_Adult": raw["creator_age_18_plus"].astype(bool),
        "Category": raw["skincare_niche"].map({True: "Skincare", False: "Other"}),
        "Engagement_Rate_Pct": raw["engagement_rate"] * 100,  # dataset stores fractions
        "Content_Quality_Score": raw["relevance_score"],
        "Followers_Count": raw["subscriber_count"],
        "Platform": "YouTube",
    })

    audience = pd.DataFrame({
        "Creator_ID": ids,
        "Home_Market_Audience_Pct": raw["home_market_audience_pct"] * 100,
        "Age_18_34_Pct": (raw["audience_age_18_24_pct"] + raw["audience_age_25_34_pct"]) * 100,
        "Skincare_Interest_Pct": pd.NA,  # not in dataset; scoring falls back to age share
        "Audience_Data_Consent": raw["data_sharing_consent_given"].astype(bool),
    })

    rights = pd.DataFrame({
        "Creator_ID": ids,
        "Campaign_ID": CAMPAIGN_ID,
        "Consent_Status": raw["rights_consent_granted"].map({True: "valid", False: "none"}),
        "Consent_Expiry_Date": raw["rights_consent_valid_to"].map(_iso),
        "Consent_Market": raw["market"],
        "Usage_Scope": raw["rights_usage_scope"],
        "Authentic_Engagement_Flag": True,  # not in dataset; assumed, flagged in report
        "Brand_Safety_Risk": raw["brand_safety_rating"].map({"Low risk": "low", "Medium risk": "medium"}).fillna("unknown"),
        "Competitor_Exclusivity": raw["competitor_exclusivity_in_window"].astype(bool),
        "Undisclosed_Partnership_12M": raw["undisclosed_paid_partnership_12m"].astype(bool),
        "Audience_Data_Consent": raw["data_sharing_consent_given"].astype(bool),
    })

    reference = pd.DataFrame({
        "Creator_ID": ids,
        "Dataset_Eligible": raw["eligible"].eq("Yes"),
        "Dataset_Rejection_Reason": raw["rejection_reason"],
        "Dataset_Rank": raw["shortlist_rank"],
        "Dataset_Status": raw["shortlist_status"],
    })

    markets = pd.read_excel(path, sheet_name="Markets").dropna(subset=["creators_needed"])
    return {"creator_master": master, "creator_audience": audience,
            "eligibility_rights": rights, "dataset_reference": reference, "markets": markets}
