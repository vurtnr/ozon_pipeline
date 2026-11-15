#!/usr/bin/env python3
"""用户选品条件进入现有选品流程的端到端契约（Seerfar Mock）。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import pipeline as P
import select_from_pool as SFP


def _rec(sku, price, weight, sales=1000):
    return {
        "sku": str(sku), "title": f"商品{sku}", "imageUrl": "https://img/x.jpg",
        "price": price, "weight": weight, "sales": sales, "revenue": price * sales,
        "reviewRating": 4.8, "reviewCount": 50, "upDays": 100,
        "categoryInfo": {"category": {"crossBorderSellable": True},
                         "cnTitlePath": "家用电器 > 厨房用品 > 收纳"},
    }


def test_run_applies_custom_filters_and_candidate_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "DB", tmp_path / "test.db")
    monkeypatch.setattr(SFP, "ROOT", tmp_path)
    with P.conn() as c:
        c.executescript(P.SCHEMA)
    bodies = []
    def fake_report(body, run_id=None):
        bodies.append(body)
        return {"records": [
            _rec(1, 6000, 600),       # 超出旧默认值，但符合本任务条件
            _rec(2, 350, 300),        # 低于本任务 400₽ 下限
            _rec(3, 1000, 300, 2000),
            _rec(4, 1200, 400, 1000),
        ]}
    monkeypatch.setattr(SFP.SF, "product_report", fake_report)

    result = SFP.run(["leaf"], run_id="custom", filters={
        "price_min_rub": 400.0, "price_max_rub": 7000.0, "weight_max_g": 700.0,
    }, candidate_limit=1)

    assert bodies[0]["price"] == {"min": 400.0, "max": 7000.0}
    assert bodies[0]["weight"] == {"max": 700.0}
    payload = json.loads(
        (tmp_path / "data/runs/custom/candidates.json").read_text(encoding="utf-8"))
    assert len(payload["candidates"]) == 1
    assert payload["candidates"][0]["ozonId"] in {"1", "3", "4"}
    rejected_ids = {c["ozonId"] for c in payload["rejected_candidates"]}
    assert "2" in rejected_ids
    assert result["kept"] == 1


def test_run_deduplicates_same_product_across_category_batches(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "DB", tmp_path / "test.db")
    monkeypatch.setattr(SFP, "ROOT", tmp_path)
    with P.conn() as c:
        c.executescript(P.SCHEMA)
    monkeypatch.setattr(SFP.SF, "product_report",
                        lambda body, run_id=None: {"records": [_rec(1, 1000, 300)]})

    result = SFP.run([f"leaf-{i}" for i in range(51)], run_id="dedup")

    payload = json.loads(
        (tmp_path / "data/runs/dedup/candidates.json").read_text(encoding="utf-8"))
    assert len(payload["candidates"]) == 1
    assert result["kept"] == 1
