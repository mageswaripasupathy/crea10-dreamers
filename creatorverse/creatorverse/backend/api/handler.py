"""CreatorVerse AI API (AWS Lambda). Deterministic checks only; no AI in the decision path.

Routes (served under /api via CloudFront):
  GET  /health
  GET  /creators
  GET  /shortlist
  POST /checks                       dry-run brand checks, nothing stored
  GET  /assets, POST /assets         create a localized asset version (checks run on save)
  GET  /assets/{id}
  POST /assets/{id}/approvals        {role, decision, reviewer}  (self-declared, no login)
  POST /assets/{id}/release          blocked unless checks pass and approvals exist
"""
from __future__ import annotations

import base64
import json
import logging
import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal

try:
    from backend.engine import brand_rules as rules  # repo layout
except ImportError:
    import brand_rules as rules  # flat Lambda bundle

log = logging.getLogger()
log.setLevel(logging.INFO)

VALID_MARKETS = {"GB", "BR", "AE", "IN", "JP"}
ROLES = ("brand", "market", "legal")
CREATORS = None
ASSETS = None


class ApiError(Exception):
    def __init__(self, status: int, message: str, details=None):
        super().__init__(message)
        self.status, self.message, self.details = status, message, details


def _tables():
    global CREATORS, ASSETS
    if CREATORS is None:
        import boto3  # imported lazily so tests run without AWS
        ddb = boto3.resource("dynamodb")
        CREATORS = ddb.Table(os.environ["CREATORS_TABLE"])
        ASSETS = ddb.Table(os.environ["ASSETS_TABLE"])
    return CREATORS, ASSETS


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _default(o):
    if isinstance(o, Decimal):
        return int(o) if o == o.to_integral_value() else float(o)
    raise TypeError(f"not serializable: {type(o)}")


def _resp(status: int, payload) -> dict:
    return {"statusCode": status, "headers": {"content-type": "application/json"},
            "body": json.dumps(payload, default=_default)}


def _body(event) -> dict:
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        raise ApiError(400, "body is not valid JSON")
    if not isinstance(data, dict):
        raise ApiError(400, "body must be a JSON object")
    return data


def _scan_all(table) -> list:
    items, kwargs = [], {}
    while True:
        resp = table.scan(**kwargs)
        items.extend(resp.get("Items", []))
        if "LastEvaluatedKey" not in resp:
            return items
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]


def run_checks(market: str, copy: str, caption: str, overlays: dict | None) -> list[str]:
    if market not in VALID_MARKETS:
        return [f"UNKNOWN_MARKET: {market}"]
    issues = []
    issues += rules.check_copy(copy, market)
    issues += rules.check_caption(caption, market)
    issues += rules.check_claims_present(copy)
    if overlays:
        issues += rules.check_timeline(float(overlays["duration"]), overlays["items"])
    return issues


# ---- handlers -------------------------------------------------------------

def list_creators() -> list:
    creators, _ = _tables()
    items = _scan_all(creators)
    return sorted(items, key=lambda c: (c.get("market", ""), c.get("shortlist_rank") or 999, c["creator_id"]))


def shortlist() -> dict:
    grouped = {m: [] for m in sorted(VALID_MARKETS)}
    for c in list_creators():
        if c.get("shortlist_status") == "Shortlisted":
            grouped[c["market"]].append(c)
    return grouped


def check_only(body: dict) -> dict:
    issues = run_checks(body.get("market", ""), body.get("copy", ""), body.get("caption", ""), body.get("overlays"))
    return {"issues": issues, "passed": not issues}


def create_asset(body: dict) -> dict:
    title, market, copy = body.get("title", "").strip(), body.get("market", ""), body.get("copy", "")
    if not title or not copy.strip():
        raise ApiError(400, "title and copy are required")
    caption = body.get("caption", "")
    item = {
        "asset_id": str(uuid.uuid4()), "title": title, "market": market,
        "copy": copy, "caption": caption,
        "legal_required": bool(body.get("legal_required", False)),
        "issues": run_checks(market, copy, caption, body.get("overlays")),
        "approvals": {}, "status": "draft", "created_at": _now(),
        "history": [{"at": _now(), "event": "created"}],
    }
    _, assets = _tables()
    assets.put_item(Item=item)
    return item


def list_assets() -> list:
    _, assets = _tables()
    return sorted(_scan_all(assets), key=lambda a: a["created_at"], reverse=True)


def get_asset(asset_id: str) -> dict:
    _, assets = _tables()
    item = assets.get_item(Key={"asset_id": asset_id}).get("Item")
    if not item:
        raise ApiError(404, "asset not found")
    return item


def approve(asset_id: str, body: dict) -> dict:
    role, decision = body.get("role"), body.get("decision")
    reviewer = (body.get("reviewer") or "").strip()
    if role not in ROLES:
        raise ApiError(400, f"role must be one of {ROLES}")
    if decision not in ("approve", "reject"):
        raise ApiError(400, "decision must be approve or reject")
    if not reviewer or len(reviewer) > 80:
        raise ApiError(400, "reviewer name is required (max 80 characters)")
    item = get_asset(asset_id)
    if item["status"] == "released":
        raise ApiError(409, "asset already released; create a new version to change it")
    item["approvals"][role] = {"decision": decision, "reviewer": reviewer, "at": _now()}
    item["history"].append({"at": _now(), "event": f"{role} {decision}d by {reviewer}"})
    _, assets = _tables()
    assets.put_item(Item=item)
    return item


def release(asset_id: str) -> dict:
    item = get_asset(asset_id)
    approved = {r: item["approvals"].get(r, {}).get("decision") == "approve" for r in ROLES}
    gate_input = {**approved, "legal_required": item["legal_required"]}
    if not rules.release_gate(item["issues"], gate_input):
        required = ["brand", "market"] + (["legal"] if item["legal_required"] else [])
        missing = [r for r in required if not approved[r]]
        raise ApiError(409, "release blocked", {"issues": item["issues"], "missing_approvals": missing})
    item["status"] = "released"
    item["history"].append({"at": _now(), "event": "released"})
    _, assets = _tables()
    assets.put_item(Item=item)
    return item


# ---- routing ----------------------------------------------------------------

def route(method: str, path: str, event: dict):
    parts = [p for p in path.split("/") if p]
    if parts[:1] == ["api"]:
        parts = parts[1:]
    if method == "GET" and parts == ["health"]:
        return 200, {"ok": True}
    if method == "GET" and parts == ["creators"]:
        return 200, list_creators()
    if method == "GET" and parts == ["shortlist"]:
        return 200, shortlist()
    if method == "POST" and parts == ["checks"]:
        return 200, check_only(_body(event))
    if parts == ["assets"] and method == "GET":
        return 200, list_assets()
    if parts == ["assets"] and method == "POST":
        return 201, create_asset(_body(event))
    if len(parts) == 2 and parts[0] == "assets" and method == "GET":
        return 200, get_asset(parts[1])
    if len(parts) == 3 and parts[0] == "assets" and parts[2] == "approvals" and method == "POST":
        return 200, approve(parts[1], _body(event))
    if len(parts) == 3 and parts[0] == "assets" and parts[2] == "release" and method == "POST":
        return 200, release(parts[1])
    raise ApiError(404, "not found")


def handler(event, context):
    try:
        method = event["requestContext"]["http"]["method"]
        status, payload = route(method, event.get("rawPath", ""), event)
        return _resp(status, payload)
    except ApiError as e:
        return _resp(e.status, {"error": e.message, "details": e.details})
    except Exception:
        log.exception("unhandled error")
        return _resp(500, {"error": "internal error"})
