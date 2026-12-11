import { useEffect, useState } from "react";
import { api, Asset, Creator, errorMessage } from "./api";

const TABS = ["Overview", "Creators", "Shortlist", "Compliance"] as const;
type Tab = (typeof TABS)[number];
const MARKET_NAMES: Record<string, string> = { GB: "United Kingdom", BR: "Brazil", AE: "UAE", IN: "India", JP: "Japan" };

export default function App() {
  const [tab, setTab] = useState<Tab>("Overview");
  return (
    <div className="app">
      <header>
        <h1>CreatorVerse AI</h1>
        <p>Solvane HydraVeil™ Serum · CMP-2027-HV01 · prototype, no login</p>
      </header>
      <nav>
        {TABS.map((t) => (
          <button key={t} className={t === tab ? "active" : ""} onClick={() => setTab(t)}>
            {t}
          </button>
        ))}
      </nav>
      <main>
        {tab === "Overview" && <Overview />}
        {tab === "Creators" && <Creators />}
        {tab === "Shortlist" && <Shortlist />}
        {tab === "Compliance" && <Compliance />}
      </main>
    </div>
  );
}

function Overview() {
  return (
    <section>
      <h2>Campaign</h2>
      <ul>
        <li>Product: HydraVeil™ Serum, fragrance-free, 2% niacinamide, for sensitive skin</li>
        <li>Campaign: CMP-2027-HV01, 1 Feb to 31 Mar 2027</li>
        <li>Core proposition: “Hydration you can see.”</li>
        <li>Audience: ages 18–34, skincare, dehydration, sensitivity and dullness interests</li>
        <li>Markets and shortlist: UK 5, Brazil 5, UAE 4, India 5, Japan 5 (24 creators)</li>
      </ul>
      <h2>How it works</h2>
      <p>
        Creators are screened by hard eligibility gates first, then ranked within each market by relevance score.
        Localized copy is checked against brand rules, and release requires brand and market approval
        (legal when claim wording changes).
      </p>
      <p className="note">
        Creator data is synthetic. Reviewer approvals are self-declared because this prototype has no login.
      </p>
    </section>
  );
}

function Creators() {
  const [rows, setRows] = useState<Creator[]>([]);
  const [market, setMarket] = useState("ALL");
  const [error, setError] = useState("");
  useEffect(() => {
    api.creators().then(setRows).catch((e) => setError(errorMessage(e)));
  }, []);
  const shown = market === "ALL" ? rows : rows.filter((r) => r.market === market);
  return (
    <section>
      <h2>Creators ({rows.length})</h2>
      <label>
        Market{" "}
        <select value={market} onChange={(e) => setMarket(e.target.value)}>
          <option value="ALL">All</option>
          {Object.keys(MARKET_NAMES).map((m) => (
            <option key={m} value={m}>
              {MARKET_NAMES[m]}
            </option>
          ))}
        </select>
      </label>
      {error && <p className="error">{error}</p>}
      <table>
        <thead>
          <tr>
            <th>ID</th><th>Name</th><th>Market</th><th>Language</th><th>Eligible</th>
            <th>Rejection reasons</th><th>Status</th><th>Rank</th>
          </tr>
        </thead>
        <tbody>
          {shown.map((c) => (
            <tr key={c.creator_id}>
              <td>{c.creator_id}</td>
              <td>{c.creator_name}</td>
              <td>{c.market}</td>
              <td>{c.language}</td>
              <td>{c.eligible ? "Yes" : "No"}</td>
              <td>{c.rejection_reasons?.join(", ") || "—"}</td>
              <td>{c.shortlist_status}</td>
              <td>{c.shortlist_rank ?? "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function Shortlist() {
  const [data, setData] = useState<Record<string, Creator[]> | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api.shortlist().then(setData).catch((e) => setError(errorMessage(e)));
  }, []);
  if (error) return <p className="error">{error}</p>;
  if (!data) return <p>Loading…</p>;
  const total = Object.values(data).reduce((n, list) => n + list.length, 0);
  return (
    <section>
      <h2>Shortlist ({total} creators)</h2>
      {Object.entries(data).map(([m, list]) => (
        <div key={m} className="market">
          <h3>{MARKET_NAMES[m] ?? m}</h3>
          <ol>
            {list.map((c) => (
              <li key={c.creator_id}>
                {c.creator_name} <span className="muted">({c.creator_id}, {c.language})</span>
              </li>
            ))}
          </ol>
        </div>
      ))}
    </section>
  );
}

const DEFAULT_FORM = {
  title: "UK master adaptation",
  market: "GB",
  copy: "HydraVeil™ Serum. Hydration you can see. Dermatologist tested. Fragrance-free.",
  caption: "#ad Hydration you can see.",
  legal_required: false,
};

function Compliance() {
  const [assets, setAssets] = useState<Asset[]>([]);
  const [form, setForm] = useState(DEFAULT_FORM);
  const [reviewer, setReviewer] = useState("");
  const [message, setMessage] = useState("");

  const refresh = () => api.assets().then(setAssets).catch((e) => setMessage(errorMessage(e)));
  useEffect(() => {
    refresh();
  }, []);

  const create = async () => {
    try {
      const a = await api.createAsset(form);
      setMessage(a.issues.length ? `Saved with ${a.issues.length} issue(s).` : "Saved. All brand checks passed.");
      refresh();
    } catch (e) {
      setMessage(errorMessage(e));
    }
  };

  const decide = async (id: string, role: string, decision: string) => {
    if (!reviewer.trim()) return setMessage("Enter a reviewer name first.");
    try {
      await api.approve(id, { role, decision, reviewer });
      refresh();
    } catch (e) {
      setMessage(errorMessage(e));
    }
  };

  const release = async (id: string) => {
    try {
      await api.release(id);
      setMessage("Released.");
      refresh();
    } catch (e) {
      setMessage(errorMessage(e));
    }
  };

  return (
    <section>
      <h2>New localized asset</h2>
      <div className="form">
        <label>Title <input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} /></label>
        <label>Market
          <select value={form.market} onChange={(e) => setForm({ ...form, market: e.target.value })}>
            {Object.keys(MARKET_NAMES).map((m) => <option key={m} value={m}>{MARKET_NAMES[m]}</option>)}
          </select>
        </label>
        <label>Copy <textarea rows={3} value={form.copy} onChange={(e) => setForm({ ...form, copy: e.target.value })} /></label>
        <label>Caption <textarea rows={2} value={form.caption} onChange={(e) => setForm({ ...form, caption: e.target.value })} /></label>
        <label className="inline">
          <input type="checkbox" checked={form.legal_required} onChange={(e) => setForm({ ...form, legal_required: e.target.checked })} />
          Claim wording changed (legal review required)
        </label>
        <button onClick={create}>Run checks and save</button>
      </div>

      <h2>Reviewer</h2>
      <label>Name <input value={reviewer} onChange={(e) => setReviewer(e.target.value)} placeholder="Your name (self-declared)" /></label>
      {message && <p className="message">{message}</p>}

      <h2>Assets ({assets.length})</h2>
      {assets.map((a) => (
        <div key={a.asset_id} className="asset">
          <h3>{a.title} <span className="muted">({a.market}, {a.status})</span></h3>
          {a.issues.length ? (
            <ul className="issues">{a.issues.map((i) => <li key={i}>{i}</li>)}</ul>
          ) : (
            <p className="ok">All brand checks passed.</p>
          )}
          <p className="muted">
            Approvals:{" "}
            {Object.keys(a.approvals).length
              ? Object.entries(a.approvals).map(([r, ap]) => `${r} ${ap.decision}d by ${ap.reviewer}`).join("; ")
              : "none"}
          </p>
          <div className="actions">
            <button onClick={() => decide(a.asset_id, "brand", "approve")}>Approve brand</button>
            <button onClick={() => decide(a.asset_id, "market", "approve")}>Approve market</button>
            {a.legal_required && <button onClick={() => decide(a.asset_id, "legal", "approve")}>Approve legal</button>}
            <button disabled={a.status === "released"} onClick={() => release(a.asset_id)}>Release</button>
          </div>
        </div>
      ))}
    </section>
  );
}
