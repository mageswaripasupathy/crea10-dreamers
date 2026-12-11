
from datetime import date

import pandas as pd


def is_true(value):
    """
    Safely evaluate boolean values from Pandas / Excel.
    Handles Python bool, numpy.bool_, NaN and None.
    """
    if value is None or pd.isna(value):
        return False

    return bool(value)


def evaluate_creator(
    creator,
    campaign_end_date="2027-03-31",
    required_usage_scope=None
):
    """
    Evaluate whether a creator meets mandatory campaign eligibility.

    Parameters:
        creator: Dictionary containing creator attributes.
        campaign_end_date: Last date of the campaign.
        required_usage_scope: Optional required usage scope.

    Returns:
        Dictionary containing eligibility and rejection reasons.
    """

    reasons = []

    # 1. Creator must be 18+
    if not is_true(creator.get("creator_age_18_plus")):
        reasons.append("Creator is under 18 or age eligibility is missing")

    # 2. Brand safety must be low risk
    brand_safety = str(
        creator.get("brand_safety_rating") or ""
    ).strip().lower()

    if brand_safety != "low risk":
        reasons.append("Brand safety rating is not low risk")

    # 3. Creator must belong to skincare niche
    if not is_true(creator.get("skincare_niche")):
        reasons.append("Creator does not meet skincare niche requirement")

    # 4. At least 50% of audience must be from home market
    value = creator.get("home_market_audience_pct")

    if value is None or pd.isna(value):
        reasons.append("Home-market audience data is missing")
    else:
        home_audience = float(value)

        if home_audience < 0.50:
            reasons.append("Home-market audience is below 50%")

    # 5. Usage rights consent must be granted
    if not is_true(creator.get("rights_consent_granted")):
        reasons.append("Usage rights consent not granted")

    # 6. Usage rights must remain valid through campaign end
    expiry = creator.get("rights_consent_valid_to")

    try:
        if expiry is None or pd.isna(expiry):
            reasons.append("Usage rights expiry date is missing")
        else:
            expiry_date = pd.to_datetime(expiry).date()
            required_end = date.fromisoformat(campaign_end_date)

            if expiry_date < required_end:
                reasons.append(
                    "Usage rights expire before campaign end"
                )

    except (ValueError, TypeError):
        reasons.append("Invalid usage rights expiry date")

    # 7. Usage rights scope must be available
    usage_scope = creator.get("rights_usage_scope")

    if usage_scope is None or pd.isna(usage_scope):
        reasons.append("Usage rights scope is missing")

    elif required_usage_scope:
        if required_usage_scope.lower() not in str(usage_scope).lower():
            reasons.append(
                f"Usage rights do not cover {required_usage_scope}"
            )

    # 8. No competitor exclusivity during the campaign window
    if is_true(
        creator.get("competitor_exclusivity_in_window")
    ):
        reasons.append("Competitor exclusivity conflict")

    # 9. No undisclosed paid partnership in the last 12 months
    if is_true(
        creator.get("undisclosed_paid_partnership_12m")
    ):
        reasons.append(
            "Undisclosed paid partnership in last 12 months"
        )

    return {
        "eligible": len(reasons) == 0,
        "rejection_reasons": reasons
    }


def evaluate_all_creators(
    creators_df,
    campaign_end_date="2027-03-31",
    required_usage_scope=None
):
    """
    Evaluate all creators in a DataFrame.

    Returns:
        eligible_creators: DataFrame
        rejected_creators: DataFrame
    """

    eligible_records = []
    rejected_records = []

    for _, row in creators_df.iterrows():

        creator = row.to_dict()

        result = evaluate_creator(
            creator,
            campaign_end_date=campaign_end_date,
            required_usage_scope=required_usage_scope
        )

        creator["eligible"] = result["eligible"]
        creator["rejection_reasons"] = result["rejection_reasons"]

        if result["eligible"]:
            eligible_records.append(creator)
        else:
            rejected_records.append(creator)

    eligible_df = pd.DataFrame(eligible_records)
    rejected_df = pd.DataFrame(rejected_records)

    return eligible_df, rejected_df
