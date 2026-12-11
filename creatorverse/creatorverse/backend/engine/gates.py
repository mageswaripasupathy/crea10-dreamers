"""Hard eligibility gates. Run BEFORE any scoring. Each failure returns a reason code."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from backend.data.generate_synthetic import CAMPAIGN_END, MARKETS


@dataclass
class GateResult:
    creator_id: str
    market: str
    passed: bool
    reasons: list[str] = field(default_factory=list)


def evaluate(creator: dict, audience: dict, rights: dict, market: str) -> GateResult:
    reasons = []
    cfg = MARKETS[market]
    approved = cfg["languages"] + cfg["extra_languages"]

    if not creator["Is_Adult"]:
        reasons.append("NOT_ADULT")
    if creator["Category"] != "Skincare":
        reasons.append("NOT_SKINCARE_CONTENT")
    if not rights.get("Audience_Data_Consent", True):
        reasons.append("NO_AUDIENCE_DATA_CONSENT")
    home = audience["Home_Market_Audience_Pct"]
    if pd.isna(home) or home < 50:
        reasons.append("HOME_MARKET_AUDIENCE_BELOW_50")
    if not rights["Authentic_Engagement_Flag"]:
        reasons.append("INAUTHENTIC_ENGAGEMENT")
    if rights["Brand_Safety_Risk"] != "low":
        reasons.append("BRAND_SAFETY_NOT_LOW_RISK")
    if rights["Consent_Status"] != "valid":
        reasons.append("NO_RIGHTS_CONSENT")
    expiry = rights["Consent_Expiry_Date"]
    if not isinstance(expiry, str) or date.fromisoformat(expiry) < CAMPAIGN_END:
        reasons.append("CONSENT_EXPIRES_BEFORE_CAMPAIGN_END")
    if rights["Consent_Market"] != creator["Country"]:
        reasons.append("CONSENT_MARKET_MISMATCH")
    if "paid" not in str(rights["Usage_Scope"]).lower():
        reasons.append("USAGE_SCOPE_NOT_PAID")
    if rights["Competitor_Exclusivity"]:
        reasons.append("COMPETITOR_EXCLUSIVITY")
    if rights["Undisclosed_Partnership_12M"]:
        reasons.append("UNDISCLOSED_PARTNERSHIP")
    if creator["Language"] not in approved:
        reasons.append("LANGUAGE_NOT_APPROVED_FOR_MARKET")

    return GateResult(creator["Creator_ID"], market, not reasons, reasons)
