"""
Creator KPI insights - ranks skincare creators per market by a composite of
their real (illustrative/demo) campaign-measured KPIs, and surfaces those
KPIs for the shortlisted creators in a given campaign run.

Ported from CreatorKpiAgent's own tool implementation - that agent's tools
are pure pandas computations with no LLM reasoning involved, so this calls
the same logic directly rather than round-tripping through a deployed
Bedrock agent, which would add latency with no benefit for numbers that are
already deterministic.

Data source: CreatorKpiAgent's own workbook - a single Creator_Dataset
sheet covering the full 1000-creator pool (same row_id scheme as the main
shortlisting dataset), with four extra measured/illustrative KPI columns
(View-through rate, Saves per 1,000 views, Brand recall lift, Share of
voice) added directly onto each creator's existing profile fields. Every
creator the main shortlisting pipeline can pick has KPI data here - no
join/lookup gap, unlike the dataset's earlier 100-creator-only revision.
"""
import datetime as dt
import json
import os

import pandas as pd

DATASET_PATH = os.path.join(
    os.path.dirname(__file__), "..", "..", "data", "Solvane_HydraVeil_Campaign_KPI_Final.xlsx"
)

MARKET_ALIASES = {
    "india": "IN", "japan": "JP", "uk": "GB", "united kingdom": "GB",
    "brazil": "BR", "uae": "AE", "united arab emirates": "AE",
}

# The four KPIs CreatorKpiAgent's own dataset measures, equally weighted
# into one composite ranking score (each turned into a 0-100 percentile
# rank first, since they're on different units/scales).
KPI_COLUMNS = {
    "View-through rate (VTR) %": "vtr",
    "Saves per 1,000 views": "saves_per_1k",
    "Brand recall lift (pp)": "brand_recall_lift",
    "Share of voice (SOV) %": "share_of_voice",
}
TOP_N = 3
CANDIDATE_POOL_SIZE = 15

MARKET_ORDER = ["GB", "BR", "AE", "IN", "JP"]


def _pct_rank(series: pd.Series) -> pd.Series:
    return series.rank(pct=True) * 100.0


def _load_merged(path: str = DATASET_PATH) -> pd.DataFrame:
    """Loads the Creator_Dataset sheet and renames its four measured-KPI
    columns to the snake_case names used throughout this module - the KPI
    columns already live on the same row as every other creator field, so
    no join against a separate sheet is needed."""
    df = pd.read_excel(path, sheet_name="Creator_Dataset")
    return df.rename(columns=KPI_COLUMNS)


def load_eligible_skincare_creators(path: str = DATASET_PATH) -> pd.DataFrame:
    df = _load_merged(path)
    df = df[df["skincare_niche"] == True].copy()  # noqa: E712
    df = df[df["eligible"] == "Yes"].copy()
    return df


def _standout_pillar(row) -> str:
    pillars = {
        "vtr": row["vtr_pct"], "saves_per_1k": row["saves_pct"],
        "brand_recall_lift": row["recall_pct"], "share_of_voice": row["sov_pct"],
    }
    return max(pillars, key=pillars.get)


def _build_reason(row) -> str:
    pillar = _standout_pillar(row)
    pillar_text = {
        "vtr": "strong ad completion and viewer attention",
        "saves_per_1k": "strong save/bookmark intent",
        "brand_recall_lift": "strong brand recall lift",
        "share_of_voice": "strong category share of voice",
    }[pillar]
    return (
        f"Composite KPI score {row['composite_score']:.1f}/100 "
        f"(strongest in {pillar_text}); "
        f"VTR {row['vtr']:.1f}% (top {100 - row['vtr_pct']:.0f}% in-market); "
        f"{row['saves_per_1k']:.1f} saves per 1,000 views "
        f"(top {100 - row['saves_pct']:.0f}%); "
        f"brand recall lift +{row['brand_recall_lift']:.1f}pp "
        f"(top {100 - row['recall_pct']:.0f}%); "
        f"share of voice {row['share_of_voice']:.1f}% "
        f"(top {100 - row['sov_pct']:.0f}%); "
        f"brand safety: {row['brand_safety_rating']}."
    )


def get_top_creators(df: pd.DataFrame, markets: list[str], top_n: int = TOP_N) -> dict:
    """Return {market_code: [ {creator fields + composite_score + reason}, ... ]}."""
    codes = [MARKET_ALIASES.get(m.lower(), m.upper()) for m in markets]

    df = _with_composite_score(df)

    result = {}
    for code in codes:
        market_df = df[df["market"] == code].sort_values("composite_score", ascending=False)
        top = market_df.head(top_n)
        result[code] = [_pick_from_row(row) for _, row in top.iterrows()]
    return result


def _with_composite_score(df: pd.DataFrame) -> pd.DataFrame:
    """Adds vtr_pct/saves_pct/recall_pct/sov_pct/composite_score, all ranked
    within the given population - call this with the full in-market
    population before filtering down to any particular subset, so
    percentiles stay meaningful ("top X% of in-market creators") even when
    only a few of them end up shown."""
    df = df.copy()
    df["vtr_pct"] = _pct_rank(df["vtr"])
    df["saves_pct"] = _pct_rank(df["saves_per_1k"])
    df["recall_pct"] = _pct_rank(df["brand_recall_lift"])
    df["sov_pct"] = _pct_rank(df["share_of_voice"])
    df["composite_score"] = (
        df["vtr_pct"] + df["saves_pct"] + df["recall_pct"] + df["sov_pct"]
    ) / 4.0
    return df


def _pick_from_row(row) -> dict:
    return {
        "row_id": row["row_id"],
        "creator_name": row["creator_name"],
        "handle": row["handle"],
        "market": row["market"],
        "market_name": row["market_name"],
        "subscriber_count": int(row["subscriber_count"]),
        "views_count": int(row["views_count"]),
        "video_count": int(row["video_count"]),
        "average_views_per_video": int(row["average_views_per_video"]),
        "engagement_rate": round(float(row["engagement_rate"]), 4),
        "vtr": round(float(row["vtr"]), 2),
        "saves_per_1k": round(float(row["saves_per_1k"]), 2),
        "brand_recall_lift": round(float(row["brand_recall_lift"]), 2),
        "share_of_voice": round(float(row["share_of_voice"]), 2),
        "composite_score": round(float(row["composite_score"]), 2),
        "vtr_pct": round(float(row["vtr_pct"]), 2),
        "saves_pct": round(float(row["saves_pct"]), 2),
        "recall_pct": round(float(row["recall_pct"]), 2),
        "sov_pct": round(float(row["sov_pct"]), 2),
        "brand_safety_rating": row["brand_safety_rating"],
        "shortlist_status": row["shortlist_status"],
        "reason": _build_reason(row),
    }


def load_skincare_creators(path: str = DATASET_PATH) -> pd.DataFrame:
    """Every measured creator in the brand's skincare niche, regardless of
    the dataset's own static `eligible` column - used as the percentile
    reference population for `get_creators_by_row_ids`. A campaign run's
    shortlist comes from `rank_creators`'s own, per-campaign eligibility
    check (app/services/eligibility.py), which can disagree with this
    static flag - filtering by it here could silently drop a creator the
    campaign actually shortlisted out of the reference population entirely.
    """
    df = _load_merged(path)
    df = df[df["skincare_niche"] == True].copy()  # noqa: E712
    return df


def get_creators_by_row_ids(df: pd.DataFrame, market: str, row_ids: list) -> list:
    """Same per-creator fields/percentiles/reason as get_top_creators, but
    scoped to a caller-chosen set of creators (e.g. a campaign run's own
    shortlist for one market) instead of the top-N by composite score.
    Percentiles are still computed against the full in-market population
    first, so the reason text ("top X% of...") stays meaningful even
    though only the given creators are returned."""
    code = MARKET_ALIASES.get(market.lower(), market.upper())
    market_df = _with_composite_score(df[df["market"] == code])
    picks_df = market_df[market_df["row_id"].isin(row_ids)].sort_values(
        "composite_score", ascending=False
    )
    return [_pick_from_row(row) for _, row in picks_df.iterrows()]


def build_dashboard_html(
    candidates: dict, generated_at: str | None = None, default_top_n: int | None = None,
    no_match_markets: list[str] | None = None, reference_candidates: dict | None = None,
) -> str:
    """Pure function: returns the full interactive KPI dashboard HTML.

    default_top_n: initial value of the "Number of creators" selector - the
    dashboard's own JS re-slices `candidates` to this many per market on
    load. Defaults to TOP_N (3). Pass the exact shortlist size when
    `candidates` is already scoped to a specific set of creators (e.g. a
    campaign's shortlist), so the dashboard shows all of them up front
    instead of silently truncating to 3. The "Number of creators" select
    only offers 1-5, so this is clamped to that range.

    no_match_markets: market codes where none of a campaign shortlist's
    picks had measured KPI data - shouldn't normally happen now that
    CreatorKpiAgent's dataset covers the full 1000-creator pool, but stays
    as a defensive fallback (e.g. a shortlist pick outside the skincare
    niche) rather than silently rendering "0%"/"NaN%" stat tiles for an
    empty selection.

    reference_candidates: when given, rendered as a second, clearly-labeled
    "reference" section of dataset-wide top measured creators - not the
    actual shortlist - so a market with no real match still has something
    illustrative to show instead of being empty.
    """
    generated_at = generated_at or dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    no_match_markets = no_match_markets or []
    reference_candidates = reference_candidates or {}
    ref_ordered_codes = [c for c in MARKET_ORDER if c in reference_candidates]
    ref_market_names = {
        code: reference_candidates[code][0]["market_name"] if reference_candidates[code] else code
        for code in ref_ordered_codes
    }

    ordered_codes = [c for c in MARKET_ORDER if c in candidates]
    market_names = {
        code: candidates[code][0]["market_name"] if candidates[code]
        else ref_market_names.get(code, code)
        for code in ordered_codes
    }
    top_n = max(1, min(5, default_top_n)) if default_top_n else TOP_N

    data_payload = {
        "marketOrder": ordered_codes,
        "marketNames": market_names,
        "candidates": {code: candidates[code] for code in ordered_codes},
        "noMatchMarkets": no_match_markets,
        "defaults": {"topN": top_n},
        "reference": {
            "marketOrder": ref_ordered_codes,
            "marketNames": ref_market_names,
            "candidates": {code: reference_candidates[code] for code in ref_ordered_codes},
        },
    }
    data_json = json.dumps(data_payload).replace("</", "<\\/")

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Solvane HydraVeil — Creator Promotion KPI Dashboard</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.4/dist/chart.umd.min.js"></script>
<style>
.viz-root {{
  color-scheme: dark;
  --surface-1: #191919; --page: #0b0b0b;
  --text-primary: #efefef; --text-secondary: #9c9c9c;
  --grid: #303030; --baseline: #474747; --border: rgba(255,255,255,0.10);
  --series-1: #338ced; --series-2: #e76624; --series-3: #00a888;
  --series-4: #d28e05; --series-5: #e24d8b;
  --good: #0aac23; --accent-track: #303030;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0; font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  background: var(--page); color: var(--text-primary);
}}
.viz-root, .viz-root * {{ color: var(--text-primary); }}
.viz-root select, .viz-root select option {{
  color: var(--text-primary) !important; background: var(--surface-1) !important;
}}
.viz-root .subtitle, .viz-root .card-sub, .viz-root footer,
.viz-root th, .viz-root .reason, .viz-root .field label {{
  color: var(--text-secondary);
}}
.viz-root {{ padding: 24px 32px 48px; max-width: 1200px; margin: 0 auto; }}
h1 {{ font-size: 22px; font-weight: 700; margin: 0 0 4px; color: #ffffff; }}
.subtitle {{ color: var(--text-secondary); font-size: 14px; margin: 0 0 24px; }}
.stat-row {{ display: grid; grid-template-columns: repeat(5, 1fr); gap: 12px; margin-bottom: 24px; }}
.stat-tile {{
  background: var(--surface-1); border: 1px solid var(--border); border-radius: 10px;
  padding: 16px;
}}
.stat-tile .label {{ font-size: 12px; color: var(--text-secondary); margin-bottom: 6px; }}
.stat-tile .value {{ font-size: 28px; font-weight: 600; font-variant-numeric: proportional-nums; }}
.card {{
  background: var(--surface-1); border: 1px solid var(--border); border-radius: 10px;
  padding: 20px; margin-bottom: 24px;
}}
.card h2 {{ font-size: 15px; margin: 0 0 2px; }}
.card .card-sub {{ font-size: 12px; color: var(--text-secondary); margin: 0 0 16px; }}
table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
th, td {{ text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--grid); }}
th {{ color: var(--text-secondary); font-weight: 500; }}
td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
.swatch {{ display:inline-block; width:10px; height:10px; border-radius:2px; margin-right:6px; vertical-align:middle; }}
.reason {{ color: var(--text-secondary); max-width: 420px; }}
footer {{ font-size: 12px; color: var(--text-secondary); margin-top: 8px; }}
canvas {{ max-height: 360px; }}
.panel {{
  background: var(--surface-1); border: 1px solid var(--border); border-radius: 10px;
  padding: 20px; margin-bottom: 24px;
}}
.panel h2 {{ font-size: 15px; margin: 0 0 14px; }}
.panel-row.panel-row-2 {{ display: grid; grid-template-columns: repeat(2, 1fr); gap: 20px; max-width: 480px; }}
.field label {{ display: flex; justify-content: space-between; font-size: 12px;
  color: var(--text-secondary); margin-bottom: 6px; }}
.field label .val {{ color: var(--text-primary); font-variant-numeric: tabular-nums; }}
.field select {{
  width: 100%; background: var(--surface-1); color: var(--text-primary);
  border: 1px solid var(--border); border-radius: 6px; padding: 6px;
}}
</style>
</head>
<body>
<div class="viz-root" data-palette="#257de0,#f47230,#00b894,#f2a600,#ee7fac">

<h1>Creator Promotion KPI Dashboard — Solvane HydraVeil</h1>
<p class="subtitle">Generated {generated_at} · Illustrative campaign KPIs (VTR, saves, brand recall lift, share of voice) for skincare creators across GB, BR, AE, IN, JP</p>

<div class="card" id="noMatchBanner" style="display:none; border-color:#6b4a12; background:#241a0c;">
  <h2 style="margin-bottom:6px;">No measured KPI data for this shortlist</h2>
  <p class="card-sub" id="noMatchText" style="margin-bottom:0;"></p>
</div>

<div class="panel">
  <h2>Inputs</h2>
  <div class="panel-row panel-row-2">
    <div class="field">
      <label>Location</label>
      <select id="location">
        <option value="ALL" selected>All markets</option>
      </select>
    </div>
    <div class="field">
      <label>Number of creators <span class="val" id="topNVal"></span></label>
      <select id="topN">
        <option value="1">1</option><option value="2">2</option>
        <option value="3" selected>3</option><option value="4">4</option>
        <option value="5">5</option>
      </select>
    </div>
  </div>
</div>

<div class="stat-row">
  <div class="stat-tile"><div class="label">Avg VTR</div><div class="value" id="statVtr">—</div></div>
  <div class="stat-tile"><div class="label">Avg saves / 1,000 views</div><div class="value" id="statSaves">—</div></div>
  <div class="stat-tile"><div class="label">Avg brand recall lift</div><div class="value" id="statRecall">—</div></div>
  <div class="stat-tile"><div class="label">Avg share of voice</div><div class="value" id="statSov">—</div></div>
  <div class="stat-tile"><div class="label">Creators selected</div><div class="value" id="statCreators">—</div></div>
</div>

<div class="card">
  <h2>Selected creators by composite KPI score</h2>
  <p class="card-sub" id="compositeSub"></p>
  <div style="overflow:visible;">
    <canvas id="compositeChart"></canvas>
  </div>
</div>

<div class="card">
  <h2>KPI breakdown by creator</h2>
  <p class="card-sub">Each creator's percentile rank (0-100, in-market) on the four measured KPIs</p>
  <canvas id="kpiChart"></canvas>
</div>

<div class="card">
  <h2>Selected creators</h2>
  <p class="card-sub">Why each creator was chosen (reasons reflect each creator's measured campaign KPIs)</p>
  <table id="creatorTable">
    <thead><tr>
      <th>Market</th><th>Creator</th>
      <th class="num">VTR %</th><th class="num">Saves/1K</th>
      <th class="num">Recall lift (pp)</th><th class="num">SOV %</th>
      <th class="num">Composite</th><th>Reason</th>
    </tr></thead>
    <tbody></tbody>
  </table>
</div>

<div class="card" id="referenceCard" style="display:none;">
  <h2>Reference: top measured creators in this market</h2>
  <p class="card-sub">Not this shortlist - these are the best-performing creators by composite KPI score in this market, shown because none of the shortlist's own picks had measured KPI data.</p>
  <table id="referenceTable">
    <thead><tr>
      <th>Market</th><th>Creator</th>
      <th class="num">VTR %</th><th class="num">Saves/1K</th>
      <th class="num">Recall lift (pp)</th><th class="num">SOV %</th>
      <th class="num">Composite</th>
    </tr></thead>
    <tbody></tbody>
  </table>
</div>

<footer id="assumptionsFooter">All campaign KPI figures are from a synthetic/illustrative demo measurement, not real campaign-reported data.</footer>

</div>
<script>
const DATA = {data_json};
const COLORS = {{ GB: "#257de0", BR: "#f47230", AE: "#00b894", IN: "#f2a600", JP: "#ee7fac" }};
const root = document.querySelector('.viz-root');
const textColor = getComputedStyle(root).getPropertyValue('--text-secondary').trim();
const gridColor = getComputedStyle(root).getPropertyValue('--grid').trim();

function selectTopCreators(candidates, topN) {{
  const selected = {{}};
  for (const code of DATA.marketOrder) {{
    const scored = [...(candidates[code] || [])].sort((a, b) => b.composite_score - a.composite_score);
    selected[code] = scored.slice(0, topN);
  }}
  return selected;
}}

const compositeChart = new Chart(document.getElementById('compositeChart'), {{
  type: 'bar',
  data: {{ labels: [], datasets: [{{ label: 'Composite KPI score', data: [], backgroundColor: [], borderRadius: 4, maxBarThickness: 22 }}] }},
  options: {{
    indexAxis: 'y',
    responsive: true,
    maintainAspectRatio: false,
    plugins: {{
      legend: {{ display: false }},
      tooltip: {{ callbacks: {{ label: (ctx) => 'Composite KPI score: ' + ctx.parsed.x.toFixed(1) }} }},
    }},
    scales: {{
      x: {{ min: 0, max: 100, grid: {{ color: gridColor }}, ticks: {{ color: textColor }} }},
      y: {{ grid: {{ display: false }}, ticks: {{ color: textColor }} }},
    }},
  }},
}});

const kpiChart = new Chart(document.getElementById('kpiChart'), {{
  type: 'bar',
  data: {{
    labels: [],
    datasets: [
      {{ label: 'VTR pct', data: [], backgroundColor: '#338ced' }},
      {{ label: 'Saves pct', data: [], backgroundColor: '#00a888' }},
      {{ label: 'Recall lift pct', data: [], backgroundColor: '#d28e05' }},
      {{ label: 'SOV pct', data: [], backgroundColor: '#e24d8b' }},
    ],
  }},
  options: {{
    responsive: true,
    plugins: {{
      legend: {{ position: 'bottom', labels: {{ color: textColor }} }},
      tooltip: {{ mode: 'index', intersect: false }},
    }},
    scales: {{
      x: {{ grid: {{ color: gridColor }}, ticks: {{ color: textColor }} }},
      y: {{ min: 0, max: 100, grid: {{ color: gridColor }}, ticks: {{ color: textColor }} }},
    }},
  }},
}});

const el = (id) => document.getElementById(id);
const defaults = DATA.defaults;
const inputs = {{ location: el('location'), topN: el('topN') }};

for (const code of DATA.marketOrder) {{
  const opt = document.createElement('option');
  opt.value = code;
  opt.textContent = DATA.marketNames[code];
  inputs.location.appendChild(opt);
}}
inputs.topN.value = defaults.topN;

function readParams() {{
  return {{ location: inputs.location.value, topN: Number(inputs.topN.value) }};
}}

function renderReference(marketsInScope) {{
  const refCard = el('referenceCard');
  const refMarkets = marketsInScope.filter(code => DATA.noMatchMarkets.includes(code) && DATA.reference.marketOrder.includes(code));
  if (!refMarkets.length) {{
    refCard.style.display = 'none';
    return;
  }}
  refCard.style.display = '';
  const refSelected = refMarkets.flatMap(code => (DATA.reference.candidates[code] || []).slice(0, 5));
  const sortedRef = [...refSelected].sort((a, b) => b.composite_score - a.composite_score);

  const tbody = document.querySelector('#referenceTable tbody');
  tbody.innerHTML = '';
  for (const c of sortedRef) {{
    const tr = document.createElement('tr');
    const tdMarket = document.createElement('td');
    const sw = document.createElement('span');
    sw.className = 'swatch';
    sw.style.background = COLORS[c.market];
    tdMarket.appendChild(sw);
    tdMarket.appendChild(document.createTextNode(c.market_name));
    tr.appendChild(tdMarket);

    const tdName = document.createElement('td'); tdName.textContent = c.creator_name; tr.appendChild(tdName);
    const tdVtr = document.createElement('td'); tdVtr.className = 'num'; tdVtr.textContent = c.vtr.toFixed(1) + '%'; tr.appendChild(tdVtr);
    const tdSaves = document.createElement('td'); tdSaves.className = 'num'; tdSaves.textContent = c.saves_per_1k.toFixed(1); tr.appendChild(tdSaves);
    const tdRecall = document.createElement('td'); tdRecall.className = 'num'; tdRecall.textContent = '+' + c.brand_recall_lift.toFixed(1); tr.appendChild(tdRecall);
    const tdSov = document.createElement('td'); tdSov.className = 'num'; tdSov.textContent = c.share_of_voice.toFixed(1) + '%'; tr.appendChild(tdSov);
    const tdComposite = document.createElement('td'); tdComposite.className = 'num'; tdComposite.textContent = c.composite_score.toFixed(1); tr.appendChild(tdComposite);
    tbody.appendChild(tr);
  }}
}}

function render() {{
  const params = readParams();
  el('topNVal').textContent = params.topN;

  const marketsInScope = params.location === 'ALL' ? DATA.marketOrder : [params.location];
  const candidatesInScope = {{}};
  for (const code of marketsInScope) candidatesInScope[code] = DATA.candidates[code];

  const selected = selectTopCreators(candidatesInScope, params.topN);
  const allSelected = marketsInScope.flatMap(code => selected[code] || []);
  const hasData = allSelected.length > 0;
  const avg = (key) => hasData
    ? allSelected.reduce((s, c) => s + c[key], 0) / allSelected.length : null;

  el('statVtr').textContent = hasData ? avg('vtr').toFixed(1) + '%' : 'No data';
  el('statSaves').textContent = hasData ? avg('saves_per_1k').toFixed(1) : 'No data';
  el('statRecall').textContent = hasData ? '+' + avg('brand_recall_lift').toFixed(1) + 'pp' : 'No data';
  el('statSov').textContent = hasData ? avg('share_of_voice').toFixed(1) + '%' : 'No data';
  el('statCreators').textContent = allSelected.length;
  el('compositeSub').textContent = hasData
    ? `All ${{allSelected.length}} selected creators, colored by market`
    : 'No measured KPI data for the creators in scope';

  const inScopeNoMatch = marketsInScope.filter(code => DATA.noMatchMarkets.includes(code));
  const banner = el('noMatchBanner');
  if (inScopeNoMatch.length) {{
    banner.style.display = '';
    const names = inScopeNoMatch.map(code => DATA.marketNames[code] || code).join(', ');
    el('noMatchText').textContent =
      `None of the shortlisted creators for ${{names}} have measured KPI data, so there are no ` +
      `real KPI figures to show for them. See the reference table below for the ` +
      `best-performing creators in this market instead.`;
  }} else {{
    banner.style.display = 'none';
  }}

  renderReference(marketsInScope);

  const sortedCreators = [...allSelected].sort((a, b) => b.composite_score - a.composite_score);

  compositeChart.data.labels = sortedCreators.map(c => c.creator_name + ' (' + c.market + ')');
  compositeChart.data.datasets[0].data = sortedCreators.map(c => c.composite_score);
  compositeChart.data.datasets[0].backgroundColor = sortedCreators.map(c => COLORS[c.market]);
  document.getElementById('compositeChart').style.height = Math.max(240, sortedCreators.length * 28) + 'px';
  compositeChart.resize();
  compositeChart.update();

  kpiChart.data.labels = sortedCreators.map(c => c.creator_name + ' (' + c.market + ')');
  kpiChart.data.datasets[0].data = sortedCreators.map(c => c.vtr_pct);
  kpiChart.data.datasets[1].data = sortedCreators.map(c => c.saves_pct);
  kpiChart.data.datasets[2].data = sortedCreators.map(c => c.recall_pct);
  kpiChart.data.datasets[3].data = sortedCreators.map(c => c.sov_pct);
  kpiChart.update();

  const tbody = document.querySelector('#creatorTable tbody');
  tbody.innerHTML = '';
  for (const c of sortedCreators) {{
    const tr = document.createElement('tr');
    const tdMarket = document.createElement('td');
    const sw = document.createElement('span');
    sw.className = 'swatch';
    sw.style.background = COLORS[c.market];
    tdMarket.appendChild(sw);
    tdMarket.appendChild(document.createTextNode(c.market_name));
    tr.appendChild(tdMarket);

    const tdName = document.createElement('td'); tdName.textContent = c.creator_name; tr.appendChild(tdName);
    const tdVtr = document.createElement('td'); tdVtr.className = 'num'; tdVtr.textContent = c.vtr.toFixed(1) + '%'; tr.appendChild(tdVtr);
    const tdSaves = document.createElement('td'); tdSaves.className = 'num'; tdSaves.textContent = c.saves_per_1k.toFixed(1); tr.appendChild(tdSaves);
    const tdRecall = document.createElement('td'); tdRecall.className = 'num'; tdRecall.textContent = '+' + c.brand_recall_lift.toFixed(1); tr.appendChild(tdRecall);
    const tdSov = document.createElement('td'); tdSov.className = 'num'; tdSov.textContent = c.share_of_voice.toFixed(1) + '%'; tr.appendChild(tdSov);
    const tdComposite = document.createElement('td'); tdComposite.className = 'num'; tdComposite.textContent = c.composite_score.toFixed(1); tr.appendChild(tdComposite);
    const tdReason = document.createElement('td'); tdReason.className = 'reason'; tdReason.textContent = c.reason; tr.appendChild(tdReason);
    tbody.appendChild(tr);
  }}
}}

for (const key of Object.keys(inputs)) {{
  inputs[key].addEventListener('input', render);
}}

render();
</script>
</body>
</html>
"""
    return html
