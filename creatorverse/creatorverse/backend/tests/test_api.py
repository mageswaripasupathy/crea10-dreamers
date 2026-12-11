import json

from backend.api import handler as h


class FakeTable:
    def __init__(self, key):
        self.key, self.items = key, {}

    def put_item(self, Item):
        self.items[Item[self.key]] = dict(Item)

    def get_item(self, Key):
        item = self.items.get(Key[self.key])
        return {"Item": dict(item)} if item else {}

    def scan(self, **kwargs):
        return {"Items": [dict(v) for v in self.items.values()]}


def ev(method, path, body=None):
    return {"requestContext": {"http": {"method": method}}, "rawPath": path,
            "body": json.dumps(body) if body is not None else None}


def call(method, path, body=None):
    h.CREATORS = h.CREATORS or FakeTable("creator_id")
    h.ASSETS = h.ASSETS or FakeTable("asset_id")
    resp = h.handler(ev(method, path, body), None)
    return resp["statusCode"], json.loads(resp["body"])


def test_health():
    assert call("GET", "/api/health") == (200, {"ok": True})


def test_checks_catch_banned_and_vegan():
    _, out = call("POST", "/api/checks", {"market": "AE", "copy": "Vegan Taluno HydraVeil™ Dermatologist tested",
                                         "caption": "#إعلان hi"})
    assert any("BANNED" in i for i in out["issues"])
    assert any("VEGAN" in i for i in out["issues"])


def test_release_blocked_then_allowed():
    _, asset = call("POST", "/api/assets", {"title": "t", "market": "GB",
                                           "copy": "HydraVeil™ Serum. Dermatologist tested.", "caption": "#ad hi"})
    aid = asset["asset_id"]
    assert asset["issues"] == []
    code, body = call("POST", f"/api/assets/{aid}/release")
    assert code == 409 and set(body["details"]["missing_approvals"]) == {"brand", "market"}
    call("POST", f"/api/assets/{aid}/approvals", {"role": "brand", "decision": "approve", "reviewer": "A"})
    call("POST", f"/api/assets/{aid}/approvals", {"role": "market", "decision": "approve", "reviewer": "B"})
    code, body = call("POST", f"/api/assets/{aid}/release")
    assert code == 200 and body["status"] == "released"


def test_failing_asset_cannot_release_even_if_approved():
    _, asset = call("POST", "/api/assets", {"title": "bad", "market": "JP",
                                           "copy": "Vegan HydraVeil™ Dermatologist tested.", "caption": "#PR hi"})
    aid = asset["asset_id"]
    call("POST", f"/api/assets/{aid}/approvals", {"role": "brand", "decision": "approve", "reviewer": "A"})
    call("POST", f"/api/assets/{aid}/approvals", {"role": "market", "decision": "approve", "reviewer": "B"})
    code, body = call("POST", f"/api/assets/{aid}/release")
    assert code == 409 and body["details"]["issues"]


def test_approval_validation():
    _, asset = call("POST", "/api/assets", {"title": "v", "market": "GB", "copy": "Dermatologist tested HydraVeil™",
                                           "caption": "#ad x"})
    aid = asset["asset_id"]
    assert call("POST", f"/api/assets/{aid}/approvals", {"role": "ceo", "decision": "approve", "reviewer": "A"})[0] == 400
    assert call("POST", f"/api/assets/{aid}/approvals", {"role": "brand", "decision": "approve", "reviewer": ""})[0] == 400


def test_unknown_route():
    assert call("GET", "/api/nope")[0] == 404
