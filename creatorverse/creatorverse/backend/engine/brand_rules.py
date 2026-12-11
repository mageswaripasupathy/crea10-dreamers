"""Deterministic brand and compliance checks. AI may assist; these checks decide.

Rules come from the official brief. Placeholder items are flagged in PENDING and
must be confirmed against brand_rules.json / market_guidance.json before release.
"""
from __future__ import annotations

import re

PRODUCT_NAME = "HydraVeil™"
WORDMARK = "SOLVANE"
MANDATORY_CLAIM = "Dermatologist tested"
QUALIFIER = "72-hour hydration"
BANNED_COMPETITORS = ["Kesmira", "Orvelle", "Taluno", "Mirashe"]
VEGAN_ALLOWED_MARKETS = {"GB", "BR", "IN"}
WORDMARK_LAST_SECONDS = 1.5
QUALIFIER_MIN_SECONDS = 2.0
# From the Markets sheet of Solvane_HydraVeil_Creator_Dataset.xlsx.
# AE label is typed in Arabic script and must be confirmed with the AE market reviewer.
MARKET_DISCLOSURE = {"GB": "#ad", "BR": "#publi", "AE": "#إعلان", "IN": "#ad", "JP": "#PR"}

_PRODUCT_PATTERN = re.compile(r"hydra\s?veil\S*", re.IGNORECASE)


def check_copy(text: str, market: str) -> list[str]:
    issues = []
    for match in _PRODUCT_PATTERN.findall(text):
        if match != PRODUCT_NAME:
            issues.append(f"PRODUCT_NAME_MISMATCH: found '{match}', required '{PRODUCT_NAME}'")
    for name in BANNED_COMPETITORS:
        if re.search(rf"\b{name}\b", text, re.IGNORECASE):
            issues.append(f"BANNED_COMPETITOR: '{name}' must not appear")
    if re.search(r"\bvegan\b", text, re.IGNORECASE) and market not in VEGAN_ALLOWED_MARKETS:
        issues.append(f"VEGAN_CLAIM_NOT_ALLOWED_IN_{market}")
    return issues


def check_caption(caption: str, market: str) -> list[str]:
    if not caption.lstrip().startswith(MARKET_DISCLOSURE[market]):
        return ["PAID_DISCLOSURE_MISSING_AT_START_OF_CAPTION"]
    return []


def check_timeline(duration_s: float, overlays: list[dict]) -> list[str]:
    """overlays: [{"text": str, "start": float, "end": float}] describing on-screen text."""
    issues = []
    wordmark = [o for o in overlays if WORDMARK in o["text"]]
    window_start = duration_s - WORDMARK_LAST_SECONDS
    if not any(o["start"] <= window_start and o["end"] >= duration_s for o in wordmark):
        issues.append(f"WORDMARK_NOT_IN_FINAL_{WORDMARK_LAST_SECONDS}S")
    qualifier = [o for o in overlays if QUALIFIER in o["text"]]
    if not any(o["end"] - o["start"] >= QUALIFIER_MIN_SECONDS for o in qualifier):
        issues.append(f"QUALIFIER_BELOW_{QUALIFIER_MIN_SECONDS}S")
    return issues


def check_claims_present(text: str) -> list[str]:
    if MANDATORY_CLAIM not in text:
        return [f"MANDATORY_CLAIM_MISSING: '{MANDATORY_CLAIM}'"]
    return []


def release_gate(issues: list[str], approvals: dict[str, bool]) -> bool:
    """Block release unless there are no issues and brand, market and legal (when required) are approved."""
    if issues:
        return False
    required = ["brand", "market"]
    if approvals.get("legal_required"):
        required.append("legal")
    return all(approvals.get(role, False) for role in required)
