export interface Creator {
  creator_id: string;
  creator_name: string;
  market: string;
  language: string;
  eligible: boolean;
  rejection_reasons: string[];
  shortlist_rank?: number;
  shortlist_status: string;
  engagement_rate_pct?: number;
  relevance_score?: number;
  home_market_audience_pct?: number;
  dataset_eligible: boolean;
}

export interface Approval {
  decision: string;
  reviewer: string;
  at: string;
}

export interface Asset {
  asset_id: string;
  title: string;
  market: string;
  copy: string;
  caption: string;
  issues: string[];
  legal_required: boolean;
  approvals: Record<string, Approval>;
  status: string;
  created_at: string;
  history: { at: string; event: string }[];
}

const BASE = "/api";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(BASE + path, {
    headers: { "content-type": "application/json" },
    ...init,
  });
  const data = await res.json().catch(() => ({ error: res.statusText }));
  if (!res.ok) throw data;
  return data as T;
}

export const api = {
  creators: () => req<Creator[]>("/creators"),
  shortlist: () => req<Record<string, Creator[]>>("/shortlist"),
  assets: () => req<Asset[]>("/assets"),
  createAsset: (body: unknown) => req<Asset>("/assets", { method: "POST", body: JSON.stringify(body) }),
  approve: (id: string, body: unknown) =>
    req<Asset>(`/assets/${id}/approvals`, { method: "POST", body: JSON.stringify(body) }),
  release: (id: string) => req<Asset>(`/assets/${id}/release`, { method: "POST" }),
};

export function errorMessage(e: unknown): string {
  const err = e as { error?: string; details?: { issues?: string[]; missing_approvals?: string[] } };
  if (err && err.error) {
    const issues = err.details?.issues?.length ? ` Issues: ${err.details.issues.join("; ")}.` : "";
    const missing = err.details?.missing_approvals?.length
      ? ` Missing approvals: ${err.details.missing_approvals.join(", ")}.`
      : "";
    return err.error + issues + missing;
  }
  return e instanceof Error ? e.message : "Request failed";
}
