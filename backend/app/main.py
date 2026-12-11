
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi import UploadFile, File, HTTPException
from pypdf import PdfReader
from io import BytesIO
from app.agents.campaign_analyst import analyze_campaign_brief
from app.services.data_loader import load_creators
from app.services.ranking import rank_creators
from app.services import kpi as KpiService
from fastapi.responses import HTMLResponse
import pandas as pd
from fastapi import Query
import json

app = FastAPI(title="Creator Intelligence API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def root():
    return {"message": "Creator Intelligence API is running"}


@app.get("/api/health")
def health():
    return {
        "status": "healthy",
        "service": "Creator Intelligence Backend"
    }

@app.post("/api/campaign/analyze")
async def analyze_campaign(file: UploadFile = File(...)):

    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=400,
            detail="Only PDF files are supported"
        )

    try:
        contents = await file.read()

        reader = PdfReader(BytesIO(contents))

        brief_text = "\n".join(
            page.extract_text() or ""
            for page in reader.pages
        )

        if not brief_text.strip():
            raise HTTPException(
                status_code=400,
                detail="Could not extract text from PDF"
            )

        # Run Agent 1
        requirements = analyze_campaign_brief(brief_text)

        # Load creator dataset
        creators_df = load_creators()

        # Shortlist size per market must come from what the brief actually
        # asked for, not a fixed default - otherwise the "Required
        # Creators" shown in the UI (from `requirements`) can silently
        # diverge from the actual shortlisted count below it.
        market_targets = {
            market.market_code: market.required_creators
            for market in requirements.markets
        }

        # Run Python eligibility and ranking
        ranked_creators, rejected_creators = rank_creators(creators_df, market_targets)

        # Total creator-pool size per market, regardless of eligibility -
        # the UI shows this next to each market's required-creators figure.
        market_pool_sizes = creators_df["market"].value_counts().to_dict()

        # Separate shortlisted and reserve creators
        shortlisted = ranked_creators[
            ranked_creators["shortlist_status"] == "Shortlisted"
        ].copy()

        reserves = ranked_creators[
            ranked_creators["shortlist_status"] == "Reserve"
        ].copy()

        # Sort shortlisted creators by market and rank
        shortlisted = shortlisted.sort_values(
            ["market", "shortlist_rank"]
        )

        # Select fields required by the UI
        display_columns = [
            "row_id",
            "creator_name",
            "display_name",
            "market",
            "content_language",
            "handle",
            "channel_url",
            "subscriber_count",
            "engagement_rate",
            "home_market_audience_pct",
            "campaign_match_score",
            "shortlist_rank",
            "shortlist_status",
            "recommendation_reasons"
        ]

        # Keep only columns that exist
        display_columns = [
            col for col in display_columns
            if col in shortlisted.columns
        ]

        # Convert DataFrames to JSON-safe records

        shortlist_data = json.loads(
            shortlisted[display_columns].to_json(orient="records")
        )

        reserve_data = json.loads(
            reserves[display_columns].to_json(orient="records")
        )

        return {
            "status": "success",
            "filename": file.filename,
            "campaign_requirements": requirements.model_dump(),
            "market_pool_sizes": {
                market: int(count) for market, count in market_pool_sizes.items()
            },
            "summary": {
                "total_creators": len(creators_df),
                "eligible_creators": len(ranked_creators),
                "rejected_creators": len(rejected_creators),
                "shortlisted_count": len(shortlisted),
                "reserve_count": len(reserves)
            },
            "creators": shortlist_data,
            "reserves": reserve_data
        }

    except HTTPException:
        raise

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/kpi/top-creators")
def kpi_top_creators(markets: str = "GB,BR,AE,IN,JP", top_n: int = 3):
    """Top-N skincare creators per market by composite VTR/saves/brand-recall-
    lift/share-of-voice score, with a plain-language reason for each pick."""
    market_list = [m.strip() for m in markets.split(",") if m.strip()]
    df = KpiService.load_eligible_skincare_creators()
    candidates = KpiService.get_top_creators(df, market_list, top_n=top_n)
    return {"status": "success", "markets": candidates}


@app.get("/api/kpi/dashboard", response_class=HTMLResponse)
def kpi_dashboard(markets: str = "GB,BR,AE,IN,JP", row_ids: str = ""):
    """Full interactive KPI dashboard (self-contained HTML, meant to be
    embedded in an iframe or opened directly).

    row_ids: optional comma-separated creator row_ids (as returned by
    /api/campaign/analyze's shortlist) to scope the dashboard to - used by
    the Dashboard page to show KPIs for exactly the creators a campaign run
    just shortlisted, instead of the dataset-wide top-N by composite score.

    CreatorKpiAgent's dataset now covers the full 1000-creator pool used
    for shortlisting, so every shortlist pick should have measured KPI
    data. If a market's picks still come up empty (e.g. a non-skincare
    creator), that market is flagged in `no_match_markets` and the
    dashboard falls back to showing dataset-wide top measured creators as
    a labeled reference instead of silently rendering all-zero KPI tiles.
    """
    market_list = [m.strip() for m in markets.split(",") if m.strip()]

    if row_ids:
        ids = [r.strip() for r in row_ids.split(",") if r.strip()]
        df = KpiService.load_skincare_creators()
        candidates = {
            KpiService.MARKET_ALIASES.get(m.lower(), m.upper()):
                KpiService.get_creators_by_row_ids(df, m, ids)
            for m in market_list
        }
        no_match_markets = [code for code, picks in candidates.items() if not picks]

        reference_candidates = {}
        if no_match_markets:
            eligible_df = KpiService.load_eligible_skincare_creators()
            reference_candidates = KpiService.get_top_creators(
                eligible_df, no_match_markets, top_n=KpiService.CANDIDATE_POOL_SIZE
            )

        default_top_n = max((len(picks) for picks in candidates.values()), default=0)
        return KpiService.build_dashboard_html(
            candidates, default_top_n=default_top_n,
            no_match_markets=no_match_markets, reference_candidates=reference_candidates,
        )

    df = KpiService.load_eligible_skincare_creators()
    candidates = KpiService.get_top_creators(
        df, market_list, top_n=KpiService.CANDIDATE_POOL_SIZE
    )
    return KpiService.build_dashboard_html(candidates)


def _kpi_totals(picks: list) -> dict:
    if not picks:
        return {"avg_vtr": None, "avg_saves_per_1k": None, "avg_brand_recall_lift": None, "avg_share_of_voice": None}
    return {
        "avg_vtr": round(sum(p["vtr"] for p in picks) / len(picks), 2),
        "avg_saves_per_1k": round(sum(p["saves_per_1k"] for p in picks) / len(picks), 2),
        "avg_brand_recall_lift": round(sum(p["brand_recall_lift"] for p in picks) / len(picks), 2),
        "avg_share_of_voice": round(sum(p["share_of_voice"] for p in picks) / len(picks), 2),
    }


@app.get("/api/kpi/forecast")
def kpi_forecast(markets: str = "GB,BR,AE,IN,JP", row_ids: str = ""):
    """JSON VTR/saves/brand-recall-lift/share-of-voice KPIs for a scoped
    creator set - same figures as /api/kpi/dashboard's own chart/table, used
    by the approval PDF export so its KPI numbers match the dashboard
    instead of a separately-invented figure.

    CreatorKpiAgent's dataset now covers the full 1000-creator pool used
    for shortlisting, so every shortlist pick should have measured KPI
    data. If a market's picks still come up empty (e.g. a non-skincare
    creator), `per_creator`/`totals` reflect only the markets that *did*
    match (both are `None`/empty if none did), `no_match_markets` lists
    which requested markets had no match, and `reference` gives the
    dataset-wide top measured creators for just those markets so the
    caller still has something to show instead of a bare zero.
    """
    market_list = [m.strip() for m in markets.split(",") if m.strip()]
    ids = [r.strip() for r in row_ids.split(",") if r.strip()]

    if ids:
        df = KpiService.load_skincare_creators()
        per_market = {
            KpiService.MARKET_ALIASES.get(m.lower(), m.upper()):
                KpiService.get_creators_by_row_ids(df, m, ids)
            for m in market_list
        }
    else:
        df = KpiService.load_eligible_skincare_creators()
        per_market = KpiService.get_top_creators(df, market_list, top_n=KpiService.TOP_N)

    picks = [pick for market_picks in per_market.values() for pick in market_picks]
    no_match_markets = [code for code, market_picks in per_market.items() if not market_picks]

    reference_picks = []
    if no_match_markets:
        eligible_df = KpiService.load_eligible_skincare_creators()
        reference_candidates = KpiService.get_top_creators(
            eligible_df, no_match_markets, top_n=KpiService.TOP_N
        )
        reference_picks = [pick for market_picks in reference_candidates.values() for pick in market_picks]

    return {
        "status": "success",
        "per_creator": picks,
        "totals": _kpi_totals(picks),
        "no_match_markets": no_match_markets,
        "reference": {"per_creator": reference_picks, "totals": _kpi_totals(reference_picks)},
    }


@app.get("/api/creators")
def get_creators(
    search: str = "",
    market: str = "",
    language: str = "",
    niche: str = "",
    brand_safety: str = "",
    sort_by: str = "subscriber_count"
):
    creators_df = load_creators()
    df = creators_df.copy()

    # Search creator name and handle
    if search:
        mask = (
            df["creator_name"].astype(str).str.contains(
                search, case=False, na=False
            )
            |
            df["handle"].astype(str).str.contains(
                search, case=False, na=False
            )
        )
        df = df[mask]

    # Market filter
    if market:
        df = df[df["market"] == market]

    # Language filter
    if language:
        df = df[
            df["content_language"].astype(str).str.contains(
                language, case=False, na=False
            )
        ]

    # Niche filter
    if niche == "Skincare":
        df = df[df["skincare_niche"] == True]
    elif niche == "Other":
        df = df[df["skincare_niche"] == False]

    # Brand safety filter
    if brand_safety:
        df = df[
            df["brand_safety_rating"].astype(str).str.lower()
            == brand_safety.lower()
        ]

    # Sorting
    allowed_sorts = [
        "subscriber_count",
        "engagement_rate",
        "average_views_per_video"
    ]

    if sort_by not in allowed_sorts:
        sort_by = "subscriber_count"

    df[sort_by] = pd.to_numeric(df[sort_by], errors="coerce")
    df = df.sort_values(sort_by, ascending=False, na_position="last")

    # Return only fields required by the directory
    columns = [
        "creator_name",
        "display_name",
        "market",
        "market_name",
        "content_language",
        "handle",
        "channel_url",
        "channel_type",
        "subscriber_count",
        "engagement_rate",
        "average_views_per_video",
        "average_likes_per_video",
        "home_market_audience_pct",
        "audience_female_pct",
        "audience_age_18_24_pct",
        "audience_age_25_34_pct",
        "audience_top_interest",
        "brand_safety_rating",
        "skincare_niche",
        "rights_consent_granted",
        "rights_consent_valid_to"
    ]

    columns = [col for col in columns if col in df.columns]

    records = json.loads(
        df[columns].to_json(orient="records")
    )

    return {
        "status": "success",
        "total": len(records),
        "creators": records
    }
