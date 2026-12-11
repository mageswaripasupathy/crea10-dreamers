
from typing import List, Optional
from pydantic import BaseModel, Field


class CampaignPeriod(BaseModel):
    start_date: str
    end_date: str


class MarketRequirement(BaseModel):
    market_code: str
    market_name: str
    required_languages: List[str]
    required_creators: int


class TargetAudience(BaseModel):
    age_groups: List[str]
    primary_gender: str
    all_genders_welcome: bool
    audience_needs: List[str]


class CreatorEligibility(BaseModel):
    minimum_age: int
    required_niche: str
    required_brand_safety_rating: str
    minimum_home_market_audience: float

    authentic_engagement_required: bool

    consent_required: bool
    consent_for_market_required: bool
    rights_valid_through: str
    usage_scope_must_cover_campaign: bool

    competitor_exclusivity_allowed: bool
    undisclosed_paid_partnership_last_12_months_allowed: bool


class CampaignRequirements(BaseModel):
    campaign_name: str
    campaign_objective: str
    campaign_period: CampaignPeriod
    markets: List[MarketRequirement]
    target_audience: TargetAudience
    eligibility: CreatorEligibility
    extraction_warnings: List[str] = Field(
        default_factory=list,
        description="Any missing, ambiguous, or unclear requirements in the brief"
    )
