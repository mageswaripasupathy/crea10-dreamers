from backend.api.seed import build_items, clean
from backend.data.load_dataset import load_dataset
from backend.data.generate_synthetic import MARKETS

WORKBOOK = "backend/data/source/Solvane_HydraVeil_Creator_Dataset.xlsx"


def test_clean_types():
    assert clean(float("nan")) is None
    assert clean(None) is None
    assert clean(True) is True


def test_seed_matches_workbook():
    items = build_items(load_dataset(WORKBOOK))
    assert len(items) == 100
    assert sum(i["eligible"] for i in items) == sum(1 for i in items if i["dataset_eligible"])
    assert all(i["eligible"] == i["dataset_eligible"] for i in items)
    for market, cfg in MARKETS.items():
        picked = [i for i in items if i["market"] == market and i["shortlist_status"] == "Shortlisted"]
        assert len(picked) == cfg["required"]
        assert sorted(i["shortlist_rank"] for i in picked) == list(range(1, cfg["required"] + 1))
