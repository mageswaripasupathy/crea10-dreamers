"""Relational synthetic dataset for CreatorVerse AI.

All names, handles and URLs are fictional (example.com). No real creator data,
rights, performance or approvals are represented here.
"""
from __future__ import annotations

import random
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

SEED = 2027
CAMPAIGN_ID = "CMP-2027-HV01"
CAMPAIGN_START = date(2027, 2, 1)
CAMPAIGN_END = date(2027, 3, 31)
CREATORS_PER_MARKET = 20  # source pool; more than the 24 required shortlist

# Market code -> config. Required shortlist sizes come from the official brief.
MARKETS = {
    "GB": {"name": "United Kingdom", "languages": ["en-GB"], "extra_languages": [], "required": 5},
    "BR": {"name": "Brazil", "languages": ["pt-BR"], "extra_languages": [], "required": 5},
    "AE": {"name": "UAE", "languages": ["ar-AE", "en-AE"], "extra_languages": [], "required": 4},
    "IN": {"name": "India", "languages": ["en-IN", "hi-IN"], "extra_languages": ["ta-IN", "te-IN", "kn-IN"], "required": 5},
    "JP": {"name": "Japan", "languages": ["ja-JP"], "extra_languages": [], "required": 5},
}


def _creator_master(rng: random.Random) -> pd.DataFrame:
    rows = []
    for code, cfg in MARKETS.items():
        for i in range(1, CREATORS_PER_MARKET + 1):
            cid = f"CR-{code}-{i:03d}"
            langs = cfg["languages"] + cfg["extra_languages"]
            language = rng.choice(cfg["languages"]) if rng.random() < 0.85 else rng.choice(langs)
            age = rng.randint(18, 42)
            if rng.random() < 0.05:  # a few minors so the adult gate has something to reject
                age = rng.randint(15, 17)
            rows.append({
                "Creator_ID": cid,
                "Creator_Name": f"Fictional Creator {code}{i:02d}",
                "Profile_URL": f"https://example.com/creators/{cid.lower()}",
                "Age": age,
                "Gender": rng.choice(["Female", "Female", "Male", "Non-binary"]),
                "Country": code,
                "Language": language,
                "Category": "Skincare" if rng.random() < 0.92 else rng.choice(["Fashion", "Lifestyle", "Fitness"]),
                "Platform": rng.choice(["TikTok", "Instagram Reels", "YouTube Shorts"]),
                "Followers_Count": rng.randint(20_000, 900_000),
                "Content_Quality_Score": round(rng.uniform(0.4, 0.98), 2),
                "Creator_Data_Source": "synthetic",
                "Is_Adult": age >= 18,
            })
    return pd.DataFrame(rows)


def _creator_audience(master: pd.DataFrame, rng: random.Random) -> pd.DataFrame:
    rows = []
    for _, c in master.iterrows():
        rows.append({
            "Creator_ID": c["Creator_ID"],
            "Home_Market_Audience_Pct": round(rng.uniform(45, 95), 1),
            "Age_18_34_Pct": round(rng.uniform(40, 82), 1),
            "Skincare_Interest_Pct": round(rng.uniform(25, 85), 1),
            "Audience_Authenticity_Score": round(rng.uniform(0.5, 1.0), 2),
            "Audience_Evidence_Source": "synthetic_estimate",
        })
    return pd.DataFrame(rows)


def _eligibility_rights(master: pd.DataFrame, rng: random.Random) -> pd.DataFrame:
    rows = []
    for _, c in master.iterrows():
        roll = rng.random()
        if roll < 0.92:
            consent, expiry = "valid", CAMPAIGN_END + timedelta(days=rng.randint(30, 240))
        elif roll < 0.96:
            consent, expiry = "valid", CAMPAIGN_START - timedelta(days=rng.randint(1, 60))  # expires before launch
        else:
            consent, expiry = "pending", CAMPAIGN_END + timedelta(days=90)
        risk_roll = rng.random()
        risk = "low" if risk_roll < 0.85 else "medium" if risk_roll < 0.97 else "high"
        rows.append({
            "Creator_ID": c["Creator_ID"],
            "Campaign_ID": CAMPAIGN_ID,
            "Consent_Status": consent,
            "Consent_Expiry_Date": expiry.isoformat(),
            "Consent_Market": c["Country"],
            "Usage_Scope": "paid_social" if rng.random() < 0.88 else "organic_only",
            "Authentic_Engagement_Flag": rng.random() < 0.96,
            "Brand_Safety_Risk": risk,
            "Competitor_Exclusivity": rng.random() < 0.05,
            "Undisclosed_Partnership_12M": rng.random() < 0.03,
            "Evidence_Reference": f"rights_doc://example.com/{c['Creator_ID'].lower()}",
        })
    return pd.DataFrame(rows)


def _content(master: pd.DataFrame, rng: random.Random) -> pd.DataFrame:
    rows = []
    n = 0
    for _, c in master.iterrows():
        for k in range(6):
            n += 1
            views = rng.randint(5_000, 300_000)
            likes = int(views * rng.uniform(0.03, 0.08))
            comments = int(views * rng.uniform(0.002, 0.01))
            shares = int(views * rng.uniform(0.001, 0.01))
            saves = int(views * rng.uniform(0.002, 0.02))
            rows.append({
                "Content_ID": f"CT-{n:05d}",
                "Creator_ID": c["Creator_ID"],
                "Duration_Seconds": rng.choice([6, 15, 30]),
                "Aspect_Ratio": "9:16",
                "Views": views, "Likes": likes, "Comments": comments,
                "Shares": shares, "Saves": saves,
                "Watch_Completion_Rate_Pct": round(rng.uniform(20, 60), 1),
                "Analysis_Permission": rng.random() < 0.85,
            })
    return pd.DataFrame(rows)


def _derive_creator_averages(master: pd.DataFrame, content: pd.DataFrame) -> pd.DataFrame:
    """Derive averages and engagement rate from content counts, never independently."""
    agg = content.groupby("Creator_ID").agg(
        Average_Views=("Views", "mean"), Average_Likes=("Likes", "mean"),
        Average_Comments=("Comments", "mean"), Average_Shares=("Shares", "mean"),
        Average_Saves=("Saves", "mean"), Total_Views=("Views", "sum"),
        Total_Engagements=("Likes", "sum"),
    ).reset_index()
    total_eng = content.assign(e=content[["Likes", "Comments", "Shares", "Saves"]].sum(axis=1)) \
                       .groupby("Creator_ID")["e"].sum().rename("Total_Interactions").reset_index()
    agg = agg.merge(total_eng, on="Creator_ID")
    agg["Engagement_Rate_Pct"] = (agg["Total_Interactions"] / agg["Total_Views"] * 100).round(2)
    for col in ["Average_Views", "Average_Likes", "Average_Comments", "Average_Shares", "Average_Saves"]:
        agg[col] = agg[col].round(0).astype(int)
    keep = ["Creator_ID", "Average_Views", "Average_Likes", "Average_Comments",
            "Average_Shares", "Average_Saves", "Engagement_Rate_Pct"]
    return master.merge(agg[keep], on="Creator_ID")


def integrity_checks(tables: dict[str, pd.DataFrame]) -> list[str]:
    """Return a list of problems. Empty list means the dataset passes."""
    problems = []
    master = tables["creator_master"]
    ids = set(master["Creator_ID"])
    if master["Creator_ID"].duplicated().any():
        problems.append("creator_master has duplicate Creator_ID")
    for name in ["creator_audience", "eligibility_rights", "content"]:
        if not set(tables[name]["Creator_ID"]).issubset(ids):
            problems.append(f"{name} references unknown Creator_ID")
    for name in ["creator_audience", "eligibility_rights"]:
        if tables[name]["Creator_ID"].duplicated().any():
            problems.append(f"{name} has more than one row per creator")
    content = tables["content"]
    recomputed = (content[["Likes", "Comments", "Shares", "Saves"]].sum(axis=1)
                  / content["Views"]).between(0, 1).all()
    if not recomputed:
        problems.append("content interaction counts exceed views")
    for code in MARKETS:
        if (master["Country"] == code).sum() == 0:
            problems.append(f"no creators for market {code}")
    return problems


def generate(seed: int = SEED) -> dict[str, pd.DataFrame]:
    rng = random.Random(seed)
    master = _creator_master(rng)
    audience = _creator_audience(master, rng)
    rights = _eligibility_rights(master, rng)
    content = _content(master, rng)
    master = _derive_creator_averages(master, content)
    tables = {
        "creator_master": master,
        "creator_audience": audience,
        "eligibility_rights": rights,
        "content": content,
    }
    problems = integrity_checks(tables)
    if problems:
        raise ValueError("Synthetic dataset failed integrity checks: " + "; ".join(problems))
    return tables


def write_csv(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, df in generate().items():
        df.to_csv(out_dir / f"{name}.csv", index=False)


if __name__ == "__main__":
    write_csv(Path(__file__).resolve().parent / "synthetic")
    print("Wrote synthetic tables to backend/data/synthetic/")
