
import pandas as pd

from app.services.eligibility import evaluate_all_creators


# Required shortlist count per market
MARKET_TARGETS = {
    "GB": 5,
    "BR": 5,
    "AE": 4,
    "IN": 5,
    "JP": 5,
}


# Initial prototype weights
WEIGHTS = {
    "content_relevance": 0.30,
    "audience_demographics": 0.25,
    "home_market": 0.25,
    "engagement": 0.20,
}


def percentile_score(series):
    """
    Convert raw values into percentile scores from 0 to 100.
    Comparisons are performed within each market.
    """
    values = pd.to_numeric(series, errors="coerce")

    if values.notna().sum() <= 1:
        return pd.Series(
            [100.0 if pd.notna(v) else 0.0 for v in values],
            index=series.index
        )

    return values.rank(pct=True, method="average") * 100


def calculate_scores(creators):
    """
    Calculate individual ranking components and final
    campaign match score for eligible creators.
    """

    df = creators.copy()

    # 1. Content relevance
    df["content_relevance_score"] = (
        df.groupby("market")["relevance_score"]
        .transform(percentile_score)
    )

    # 2. Audience demographics
    # Source values are fractions: 0.40 = 40%
    age_18_34 = (
        pd.to_numeric(df["audience_age_18_24_pct"], errors="coerce").fillna(0)
        + pd.to_numeric(df["audience_age_25_34_pct"], errors="coerce").fillna(0)
    ).clip(0, 1) * 100

    female_audience = (
        pd.to_numeric(df["audience_female_pct"], errors="coerce")
        .fillna(0)
        .clip(0, 1) * 100
    )

    df["audience_demographics_score"] = (
        age_18_34 * 0.80
        + female_audience * 0.20
    )

    # 3. Home-market audience
    df["home_market_score"] = (
        pd.to_numeric(df["home_market_audience_pct"], errors="coerce")
        .fillna(0)
        .clip(0, 1) * 100
    )

    # 4. Engagement
    df["engagement_score"] = (
        df.groupby("market")["engagement_rate"]
        .transform(percentile_score)
    )

    # Final weighted score
    df["campaign_match_score"] = (
        df["content_relevance_score"] * WEIGHTS["content_relevance"]
        + df["audience_demographics_score"] * WEIGHTS["audience_demographics"]
        + df["home_market_score"] * WEIGHTS["home_market"]
        + df["engagement_score"] * WEIGHTS["engagement"]
    ).round(2)

    return df


def rank_creators(creators_df, market_targets=None):
    """
    Evaluate eligibility, score eligible creators,
    and produce market-wise shortlisted and reserve creators.

    market_targets: optional {market_code: required_creators} override,
    normally derived from the AI-extracted campaign brief requirements
    (campaign_analyst.analyze_campaign_brief) so the shortlist size
    actually matches what the brief asked for, per market. Falls back to
    MARKET_TARGETS when not supplied or when a market isn't in it.
    """

    targets = market_targets if market_targets is not None else MARKET_TARGETS

    eligible, rejected = evaluate_all_creators(creators_df)

    if eligible.empty:
        return pd.DataFrame(), rejected

    ranked = calculate_scores(eligible)

    ranked = ranked.sort_values(
        by=["market", "campaign_match_score"],
        ascending=[True, False]
    ).copy()

    # Assign ranks and shortlist statuses market-wise
    ranked["shortlist_rank"] = (
        ranked.groupby("market")["campaign_match_score"]
        .rank(method="first", ascending=False)
        .astype(int)
    )

    ranked["shortlist_status"] = ranked.apply(
        lambda row: (
            "Shortlisted"
            if row["shortlist_rank"] <= targets.get(row["market"], MARKET_TARGETS.get(row["market"], 0))
            else "Reserve"
        ),
        axis=1
    )

    ranked["recommendation_reasons"] = ranked.apply(
        generate_recommendation_reasons,
        axis=1
    )

    return ranked, rejected


def generate_recommendation_reasons(row):
    reasons = []

    # Content relevance
    if row["content_relevance_score"] >= 80:
        reasons.append(
            "Strong content relevance compared with creators in this market."
        )

    # Audience demographics
    if row["audience_demographics_score"] >= 75:
        reasons.append(
            "Audience demographics align well with the campaign's target audience."
        )

    # Home-market audience
    if row["home_market_score"] >= 70:
        reasons.append(
            "Strong representation of the target home-market audience."
        )

    # Engagement
    if row["engagement_score"] >= 80:
        reasons.append(
            "Engagement performance is strong relative to eligible creators in this market."
        )

    if not reasons:
        reasons.append(
            "Creator meets mandatory eligibility requirements and has a competitive campaign match score."
        )

    return reasons

