from backend.data.generate_synthetic import MARKETS, generate, integrity_checks
from backend.engine.brand_rules import (check_caption, check_claims_present, check_copy,
                                        check_timeline, release_gate)
from backend.engine.scoring import build_shortlist


def test_dataset_passes_integrity():
    tables = generate()
    assert integrity_checks(tables) == []


def test_shortlist_quotas_are_exact_or_flagged():
    result = build_shortlist(generate())
    for market, cfg in MARKETS.items():
        picked = len(result["shortlist"][market])
        assert picked <= cfg["required"]
        assert picked + result["shortages"].get(market, 0) == cfg["required"]


def test_every_rejection_has_a_reason():
    result = build_shortlist(generate())
    for row in result["audit"]:
        assert row["eligible"] == (len(row["reasons"]) == 0)


def test_only_eligible_creators_are_ranked():
    result = build_shortlist(generate())
    eligible = {r["creator_id"] for r in result["audit"] if r["eligible"]}
    for market, rows in result["shortlist"].items():
        assert all(r["creator_id"] in eligible for r in rows)


def test_copy_checks():
    assert check_copy("Meet HydraVeil™ today", "GB") == []
    assert any("PRODUCT_NAME" in i for i in check_copy("Meet Hydraveil today", "GB"))
    assert any("BANNED" in i for i in check_copy("Better than Taluno", "GB"))
    assert any("VEGAN" in i for i in check_copy("Vegan formula", "AE"))
    assert check_copy("Vegan formula", "IN") == []


def test_caption_and_claims():
    assert check_caption("#ad Loving my routine", "GB") == []
    assert check_caption("#publi Loving my routine", "BR") == []
    assert check_caption("#ad Loving my routine", "BR") != []
    assert check_caption("Loving my routine", "GB") != []
    assert check_claims_present("Dermatologist tested, fragrance-free") == []
    assert check_claims_present("Fragrance-free") != []


def test_timeline():
    ok = [{"text": "SOLVANE", "start": 13.5, "end": 15.0},
          {"text": "72-hour hydration", "start": 4.0, "end": 6.5}]
    assert check_timeline(15.0, ok) == []
    late = [{"text": "SOLVANE", "start": 10.0, "end": 11.0},
            {"text": "72-hour hydration", "start": 4.0, "end": 5.0}]
    issues = check_timeline(15.0, late)
    assert any("WORDMARK" in i for i in issues) and any("QUALIFIER" in i for i in issues)


def test_release_gate():
    assert release_gate([], {"brand": True, "market": True})
    assert not release_gate([], {"brand": True, "market": False})
    assert not release_gate([], {"brand": True, "market": True, "legal_required": True})
    assert not release_gate(["X"], {"brand": True, "market": True})
