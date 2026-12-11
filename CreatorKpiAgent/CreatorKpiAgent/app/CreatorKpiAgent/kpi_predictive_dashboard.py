"""
Builds a static KPI predictive-reach dashboard (single self-contained HTML
page) projecting product reach over the next few months if creators are used
for promotion. Ships a live input panel (ranking weights + projection
assumptions) that recomputes everything in the browser — no server round trip.

Designed to be reusable:
    from kpi_predictive_dashboard import compute_projections, build_dashboard_html
    html = build_dashboard_html(candidates)
    # embed `html` in any future Flask/FastAPI route, or write it to a file.

CLI:
    python3 kpi_predictive_dashboard.py
    # writes outputs/kpi_predictive_dashboard.html
"""
import argparse
import datetime as dt
import json
import os

from predict_top_creators import (DATASET_PATH, WEIGHTS, TOP_N,
                                   load_eligible_skincare_creators, get_top_creators)

OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "outputs")

# How many candidates per market to ship to the browser so the ranking
# weight sliders have something to re-rank. Must be >= the largest Top-N the
# UI allows (5).
CANDIDATE_POOL_SIZE = 15

# --- Projection model (illustrative, documented assumptions — not a trained
# forecast). Mirrored in JS for the live panel; kept here too so this module
# stays usable server-side (e.g. an API that returns numbers, not HTML). ---
DEFAULT_MONTHS = 6
DEFAULT_POSTS_PER_MONTH = 4
DEFAULT_OVERLAP_FACTOR = 0.85   # each month's *new* audience shrinks by this factor
                                 # (repeat viewers from prior months overlap)
DEFAULT_PROMO_UPLIFT = 0.12     # month-1 paid-partnership boost over organic baseline
DEFAULT_UPLIFT_DECAY = 0.7      # how fast the promo boost fades after month 1

MARKET_ORDER = ["GB", "BR", "AE", "IN", "JP"]  # fixed categorical color order


def compute_projections(selected: dict, months: int = DEFAULT_MONTHS,
                         posts_per_month: int = DEFAULT_POSTS_PER_MONTH,
                         overlap_factor: float = DEFAULT_OVERLAP_FACTOR,
                         promo_uplift: float = DEFAULT_PROMO_UPLIFT,
                         uplift_decay: float = DEFAULT_UPLIFT_DECAY) -> dict:
    """Project monthly + cumulative reach/engagement for each chosen creator.

    Model (deliberately simple and stated here, not hidden — the identical
    formula is reimplemented in JS as `computeProjections` for the live panel):
      base_monthly_reach   = average_views_per_video * posts_per_month
      month m new reach    = base_monthly_reach * overlap_factor**(m-1)
                              * (1 + promo_uplift * uplift_decay**(m-1))
      cumulative reach(m)  = running sum of new reach through month m
      engagement(m)        = cumulative reach(m) * engagement_rate

    overlap_factor < 1 models audience saturation (later posts reach fewer
    *new* viewers as the subscriber base is increasingly already-reached).
    promo_uplift models a paid-partnership bump that fades by uplift_decay.
    """
    per_creator = {}
    per_market = {code: {"monthly_reach": [0.0] * months, "cumulative_reach": [0.0] * months,
                          "cumulative_engagement": [0.0] * months} for code in selected}

    for code, picks in selected.items():
        for pick in picks:
            base_monthly = pick["average_views_per_video"] * posts_per_month
            monthly_reach, cumulative_reach, cumulative_engagement = [], [], []
            running = 0.0
            for m in range(1, months + 1):
                new_reach = base_monthly * (overlap_factor ** (m - 1)) * (
                    1 + promo_uplift * (uplift_decay ** (m - 1)))
                running += new_reach
                monthly_reach.append(round(new_reach))
                cumulative_reach.append(round(running))
                cumulative_engagement.append(round(running * pick["engagement_rate"]))

            per_creator[pick["row_id"]] = {
                "creator_name": pick["creator_name"], "market": code,
                "monthly_reach": monthly_reach, "cumulative_reach": cumulative_reach,
                "cumulative_engagement": cumulative_engagement,
            }
            for m in range(months):
                per_market[code]["monthly_reach"][m] += monthly_reach[m]
                per_market[code]["cumulative_reach"][m] += cumulative_reach[m]
                per_market[code]["cumulative_engagement"][m] += cumulative_engagement[m]

    total_reach_final = sum(per_market[c]["cumulative_reach"][-1] for c in per_market)
    total_engagement_final = sum(per_market[c]["cumulative_engagement"][-1] for c in per_market)

    return {
        "months": months, "posts_per_month": posts_per_month,
        "overlap_factor": overlap_factor, "promo_uplift": promo_uplift,
        "uplift_decay": uplift_decay,
        "per_creator": per_creator, "per_market": per_market,
        "totals": {"reach": total_reach_final, "engagement": total_engagement_final},
    }


def build_dashboard_html(candidates: dict, generated_at: str | None = None) -> str:
    """Pure function: returns the full dashboard HTML as a string.

    `candidates` is {market_code: [creator dict, ...]} with up to
    CANDIDATE_POOL_SIZE creators per market (see predict_top_creators.get_top_creators),
    each carrying ABCD_Score, engagement_pct, views_pct, average_views_per_video,
    engagement_rate, reason, etc. All ranking + projection math runs client-side
    against this pool, driven by the input panel — no server round trip.

    No file I/O here — the caller decides whether to write it to disk or hand
    the string to a web framework's response. This is the integration point
    for a future project.
    """
    generated_at = generated_at or dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    ordered_codes = [c for c in MARKET_ORDER if c in candidates]
    market_names = {code: candidates[code][0]["market_name"] if candidates[code] else code
                     for code in ordered_codes}

    data_payload = {
        "marketOrder": ordered_codes,
        "marketNames": market_names,
        "candidates": {code: candidates[code] for code in ordered_codes},
        "defaults": {
            "weights": WEIGHTS, "topN": TOP_N, "months": DEFAULT_MONTHS,
            "postsPerMonth": DEFAULT_POSTS_PER_MONTH, "overlapFactor": DEFAULT_OVERLAP_FACTOR,
            "promoUplift": DEFAULT_PROMO_UPLIFT, "upliftDecay": DEFAULT_UPLIFT_DECAY,
        },
    }
    data_json = json.dumps(data_payload).replace("</", "<\\/")

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Solvane HydraVeil — Creator Promotion KPI Forecast</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.4/dist/chart.umd.min.js"></script>
<style>
.viz-root {{
  /* Dark theme is the default (white text on a dark surface) regardless of
     system preference. Add data-theme="light" on an ancestor to opt back
     into the light palette below. */
  color-scheme: dark;
  --surface-1: #191919; --page: #0b0b0b;
  --text-primary: #efefef; --text-secondary: #9c9c9c;
  --grid: #303030; --baseline: #474747; --border: rgba(255,255,255,0.10);
  --series-1: #338ced; --series-2: #e76624; --series-3: #00a888;
  --series-4: #d28e05; --series-5: #e24d8b;
  --good: #0aac23; --accent-track: #303030;
}}
:root[data-theme="light"] .viz-root {{
  color-scheme: light;
  --surface-1: #ffffff; --page: #f9f9f9;
  --text-primary: #191919; --text-secondary: #666666;
  --grid: #e7e7e7; --baseline: #c2c2c2; --border: rgba(11,11,11,0.10);
  --series-1: #257de0; --series-2: #f47230; --series-3: #00b894;
  --series-4: #f2a600; --series-5: #ee7fac;
  --good: #0aac23; --accent-track: #e7e7e7;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0; font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
  background: var(--page); color: var(--text-primary);
}}
/* Force every text element to a theme color explicitly (white in the
   default dark theme) so nothing falls back to a browser-default black —
   includes native form controls, whose popup text some browsers otherwise
   render in OS black regardless of CSS. */
.viz-root, .viz-root * {{ color: var(--text-primary); }}
.viz-root select, .viz-root select option {{
  color: var(--text-primary) !important; background: var(--surface-1) !important;
}}
.viz-root .subtitle, .viz-root .card-sub, .viz-root footer,
.viz-root th, .viz-root .reason, .viz-root .stat-tile .label, .viz-root .field label {{
  color: var(--text-secondary);
}}
.viz-root {{ padding: 24px 32px 48px; max-width: 1200px; margin: 0 auto; }}
h1 {{ font-size: 22px; margin: 0 0 4px; }}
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

/* --- input panel --- */
.panel {{
  background: var(--surface-1); border: 1px solid var(--border); border-radius: 10px;
  padding: 20px; margin-bottom: 24px;
}}
.panel h2 {{ font-size: 15px; margin: 0 0 14px; }}
.panel-row {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 20px; margin-bottom: 16px; }}
.panel-row.panel-row-2 {{ grid-template-columns: repeat(2, 1fr); max-width: 480px; margin-bottom: 0; }}
.field label {{ display: flex; justify-content: space-between; font-size: 12px;
  color: var(--text-secondary); margin-bottom: 6px; }}
.field label .val {{ color: var(--text-primary); font-variant-numeric: tabular-nums; }}
.field input[type="range"] {{
  width: 100%; accent-color: var(--series-1); background: var(--accent-track);
}}
.field select {{
  width: 100%; background: var(--surface-1); color: var(--text-primary);
  border: 1px solid var(--border); border-radius: 6px; padding: 6px;
}}
</style>
</head>
<body>
<div class="viz-root" data-palette="#257de0,#f47230,#00b894,#f2a600,#ee7fac">

<h1>Creator Promotion KPI Forecast — Solvane HydraVeil</h1>
<p class="subtitle">Generated {generated_at} · Skincare creators across GB, BR, AE, IN, JP · Adjust the inputs below — everything recalculates live</p>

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
  <div class="stat-tile"><div class="label" id="reachLabel">Projected reach</div><div class="value" id="statReach">—</div></div>
  <div class="stat-tile"><div class="label" id="engLabel">Projected engagements</div><div class="value" id="statEngagement">—</div></div>
  <div class="stat-tile"><div class="label">Creators selected</div><div class="value" id="statCreators">—</div></div>
  <div class="stat-tile"><div class="label">Markets covered</div><div class="value" id="statMarkets">—</div></div>
  <div class="stat-tile"><div class="label">Avg ABCD score</div><div class="value" id="statAbcd">—</div></div>
</div>

<div class="card">
  <h2>Cumulative projected reach by creator</h2>
  <p class="card-sub">Each selected creator's cumulative reach, month over month (colored by market)</p>
  <canvas id="reachChart"></canvas>
</div>

<div class="card">
  <h2>Selected creators by ABCD score</h2>
  <p class="card-sub" id="abcdSub"></p>
  <div style="overflow:visible;">
    <canvas id="abcdChart"></canvas>
  </div>
</div>

<div class="card">
  <h2>Selected creators</h2>
  <p class="card-sub">Why each creator was chosen (reasons reflect each creator's fixed percentile standing; ranking order follows the weights above)</p>
  <table id="creatorTable">
    <thead><tr>
      <th>Market</th><th>Creator</th><th class="num">ABCD</th>
      <th class="num">Engagement</th><th class="num">Views</th>
      <th class="num" id="reachColHeader">Projected reach</th><th>Reason</th>
    </tr></thead>
    <tbody></tbody>
  </table>
</div>

<footer id="assumptionsFooter"></footer>

</div>
<script>
const DATA = {data_json};
const COLORS = {{ GB: "#257de0", BR: "#f47230", AE: "#00b894", IN: "#f2a600", JP: "#ee7fac" }};
const root = document.querySelector('.viz-root');
const textColor = getComputedStyle(root).getPropertyValue('--text-secondary').trim();
const gridColor = getComputedStyle(root).getPropertyValue('--grid').trim();

function fmtCompact(n) {{
  n = Number(n);
  const abs = Math.abs(n);
  if (abs >= 1e9) return (n/1e9).toFixed(1) + 'B';
  if (abs >= 1e6) return (n/1e6).toFixed(1) + 'M';
  if (abs >= 1e3) return (n/1e3).toFixed(1) + 'K';
  return n.toLocaleString();
}}

// ---- Same ranking + projection formulas as predict_top_creators.py /
// kpi_predictive_dashboard.py's Python compute_projections — kept in sync
// by hand; see those modules' docstrings for the canonical description. ----
function selectTopCreators(candidates, weights, topN) {{
  const sum = weights.abcd + weights.engagement + weights.views || 1;
  const wa = weights.abcd / sum, we = weights.engagement / sum, wv = weights.views / sum;
  const selected = {{}};
  for (const code of DATA.marketOrder) {{
    const scored = (candidates[code] || []).map(c => ({{
      ...c,
      composite_score: wa * c.ABCD_Score + we * c.engagement_pct + wv * c.views_pct,
    }}));
    scored.sort((a, b) => b.composite_score - a.composite_score);
    selected[code] = scored.slice(0, topN);
  }}
  return selected;
}}

function computeProjections(selected, params) {{
  const {{ months, postsPerMonth, overlapFactor, promoUplift, upliftDecay }} = params;
  const perMarket = {{}};
  const perCreator = {{}};
  for (const code of DATA.marketOrder) {{
    perMarket[code] = {{
      cumulativeReach: new Array(months).fill(0),
      cumulativeEngagement: new Array(months).fill(0),
    }};
    for (const pick of (selected[code] || [])) {{
      const baseMonthly = pick.average_views_per_video * postsPerMonth;
      let running = 0;
      const cumulativeReach = [];
      const cumulativeEngagement = [];
      for (let m = 1; m <= months; m++) {{
        const newReach = baseMonthly * Math.pow(overlapFactor, m - 1) *
          (1 + promoUplift * Math.pow(upliftDecay, m - 1));
        running += newReach;
        cumulativeReach.push(Math.round(running));
        cumulativeEngagement.push(Math.round(running * pick.engagement_rate));
      }}
      perCreator[pick.row_id] = {{ cumulativeReach, cumulativeEngagement }};
      for (let m = 0; m < months; m++) {{
        perMarket[code].cumulativeReach[m] += cumulativeReach[m];
        perMarket[code].cumulativeEngagement[m] += cumulativeEngagement[m];
      }}
    }}
  }}
  const totalReach = Object.values(perMarket).reduce((s, m) => s + m.cumulativeReach[months-1], 0);
  const totalEngagement = Object.values(perMarket).reduce((s, m) => s + m.cumulativeEngagement[months-1], 0);
  return {{ perMarket, perCreator, totals: {{ reach: totalReach, engagement: totalEngagement }} }};
}}

// ---- chart instances (created once, updated on every recompute) ----
const reachChart = new Chart(document.getElementById('reachChart'), {{
  type: 'line',
  data: {{ labels: [], datasets: [] }},
  options: {{
    responsive: true,
    interaction: {{ mode: 'index', intersect: false }},
    plugins: {{
      legend: {{ position: 'bottom', labels: {{ color: textColor }} }},
      tooltip: {{ mode: 'index', intersect: false }},
    }},
    scales: {{
      x: {{ grid: {{ color: gridColor }}, ticks: {{ color: textColor }} }},
      y: {{ grid: {{ color: gridColor }}, ticks: {{ color: textColor, callback: v => fmtCompact(v) }} }},
    }},
  }},
}});

const abcdChart = new Chart(document.getElementById('abcdChart'), {{
  type: 'bar',
  data: {{ labels: [], datasets: [{{ label: 'ABCD score', data: [], backgroundColor: [], borderRadius: 4, maxBarThickness: 22 }}] }},
  options: {{
    indexAxis: 'y',
    responsive: true,
    maintainAspectRatio: false,
    plugins: {{
      legend: {{ display: false }},
      tooltip: {{ callbacks: {{ label: (ctx) => 'ABCD score: ' + ctx.parsed.x.toFixed(1) }} }},
    }},
    scales: {{
      x: {{ min: 0, max: 100, grid: {{ color: gridColor }}, ticks: {{ color: textColor }} }},
      y: {{ grid: {{ display: false }}, ticks: {{ color: textColor }} }},
    }},
  }},
}});

// ---- input panel wiring ----
// Only Location and Number of creators are user inputs. Ranking weights and
// the reach-projection assumptions (months, posts/month, overlap, uplift)
// stay fixed at the documented defaults from DATA.defaults.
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
  return {{
    location: inputs.location.value,
    weights: defaults.weights,
    topN: Number(inputs.topN.value),
    months: defaults.months,
    postsPerMonth: defaults.postsPerMonth,
    overlapFactor: defaults.overlapFactor,
    promoUplift: defaults.promoUplift,
    upliftDecay: defaults.upliftDecay,
  }};
}}

function render() {{
  const params = readParams();
  el('topNVal').textContent = params.topN;

  const marketsInScope = params.location === 'ALL' ? DATA.marketOrder : [params.location];
  const candidatesInScope = {{}};
  for (const code of marketsInScope) candidatesInScope[code] = DATA.candidates[code];

  const selected = selectTopCreators(candidatesInScope, params.weights, params.topN);
  const projections = computeProjections(selected, params);

  const allSelected = marketsInScope.flatMap(code => selected[code] || []);
  const avgAbcd = allSelected.length
    ? allSelected.reduce((s, c) => s + c.ABCD_Score, 0) / allSelected.length : 0;

  el('reachLabel').textContent = `Projected reach (${{params.months}} mo)`;
  el('engLabel').textContent = `Projected engagements (${{params.months}} mo)`;
  el('reachColHeader').textContent = `Projected reach (${{params.months}} mo)`;
  el('statReach').textContent = fmtCompact(projections.totals.reach);
  el('statEngagement').textContent = fmtCompact(projections.totals.engagement);
  el('statCreators').textContent = allSelected.length;
  el('statMarkets').textContent = marketsInScope.length;
  el('statAbcd').textContent = avgAbcd.toFixed(1);
  el('abcdSub').textContent = `All ${{allSelected.length}} selected creators, colored by market`;

  // shared creator order (by ABCD score) for both charts + table
  const sortedCreators = [...allSelected].sort((a, b) => b.ABCD_Score - a.ABCD_Score);

  // reach chart
  reachChart.data.labels = Array.from({{length: params.months}}, (_, i) => 'Month ' + (i+1));
  reachChart.data.datasets = sortedCreators.map(c => ({{
    label: `${{c.creator_name}} (${{c.market}})`,
    data: projections.perCreator[c.row_id].cumulativeReach,
    borderColor: COLORS[c.market], backgroundColor: COLORS[c.market],
    borderWidth: 2, pointRadius: 3, pointBackgroundColor: COLORS[c.market],
    tension: 0.25, fill: false,
  }}));
  reachChart.update();

  // abcd chart
  abcdChart.data.labels = sortedCreators.map(c => c.creator_name + ' (' + c.market + ')');
  abcdChart.data.datasets[0].data = sortedCreators.map(c => c.ABCD_Score);
  abcdChart.data.datasets[0].backgroundColor = sortedCreators.map(c => COLORS[c.market]);
  document.getElementById('abcdChart').style.height = Math.max(240, sortedCreators.length * 28) + 'px';
  abcdChart.resize();
  abcdChart.update();

  // table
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
    const tdAbcd = document.createElement('td'); tdAbcd.className = 'num'; tdAbcd.textContent = c.ABCD_Score.toFixed(1); tr.appendChild(tdAbcd);
    const tdEng = document.createElement('td'); tdEng.className = 'num'; tdEng.textContent = (c.engagement_rate*100).toFixed(2) + '%'; tr.appendChild(tdEng);
    const tdViews = document.createElement('td'); tdViews.className = 'num'; tdViews.textContent = c.views_count.toLocaleString(); tr.appendChild(tdViews);
    const tdReach = document.createElement('td'); tdReach.className = 'num';
    const reach = projections.perCreator[c.row_id] ? projections.perCreator[c.row_id].cumulativeReach.slice(-1)[0] : 0;
    tdReach.textContent = reach.toLocaleString(); tr.appendChild(tdReach);
    const tdReason = document.createElement('td'); tdReason.className = 'reason'; tdReason.textContent = c.reason; tr.appendChild(tdReason);
    tbody.appendChild(tr);
  }}

  el('assumptionsFooter').textContent =
    `Projection assumptions: ${{params.postsPerMonth}} sponsored posts/month per creator; ` +
    `month-over-month audience overlap factor ${{params.overlapFactor.toFixed(2)}}; ` +
    `paid-partnership uplift ${{Math.round(params.promoUplift*100)}}% in month 1, decaying ${{params.upliftDecay}} per month. ` +
    `This is an illustrative planning estimate from documented assumptions, not a trained forecasting model.`;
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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--serve-port", type=int, default=None,
                         help="If set, serve outputs/ on this port with http.server")
    args = parser.parse_args()

    df = load_eligible_skincare_creators(DATASET_PATH)
    candidates = get_top_creators(df, ["india", "japan", "uk", "brazil", "uae"],
                                   top_n=CANDIDATE_POOL_SIZE)
    html = build_dashboard_html(candidates)

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    out_path = os.path.join(OUTPUT_DIR, "kpi_predictive_dashboard.html")
    with open(out_path, "w") as f:
        f.write(html)
    print(f"Wrote {out_path}")

    if args.serve_port:
        import http.server
        import functools
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=OUTPUT_DIR)
        with http.server.HTTPServer(("127.0.0.1", args.serve_port), handler) as httpd:
            print(f"Serving {OUTPUT_DIR} on http://127.0.0.1:{args.serve_port}/ "
                  "(Ctrl+C to stop)")
            httpd.serve_forever()


if __name__ == "__main__":
    main()
