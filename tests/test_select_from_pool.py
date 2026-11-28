#!/usr/bin/env python3
"""select_from_pool 品级选品测试：mock seerfar_client，零积分。

契约：白名单切片下推 → check_record 兜底 → sku 去重（DB+run内）→ Run 目录落盘。
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import pipeline as P
import select_from_pool as SFP


def rec(sku, weight=300.0, price=1000.0, path="Одежда/Носки/Мужские", **kw):
    base = {"sku": sku, "title": f"商品{sku}", "imageUrl": f"https://img/{sku}.jpg",
            "productUrl": f"https://ozon/p/{sku}", "price": price, "weight": weight,
            "sales": 1000, "revenue": 1000000, "reviewRating": 4.8, "reviewCount": 50,
            "upDays": 100, "sellerType": 0, "returnCancellationRate": None,
            "categoryInfo": {"category": {"crossBorderSellable": True},
                             "cnTitlePath": "美容和卫生 > 面膜 > 面膜"}}
    base.update(kw)
    return base


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "DB", tmp_path / "test.db")
    with P.conn() as c:
        c.executescript(P.SCHEMA)
        P._migrate(c)
    return tmp_path


def test_build_body_pushes_filters_down():
    body = SFP.build_body(["1_2_3"], page_number=1)
    assert body["weight"]["max"] == 500
    assert body["price"] == {"min": 300, "max": 5000}
    assert body["reviewCount"]["min"] == 10
    assert body["categoryIds"] == ["1_2_3"]
    assert body["page"]["pageSize"] == 100
    assert body["variationsMerge"] == 1

def test_build_body_pushes_new_search_filters():
    body = SFP.build_body(["1_2_3"], filters={
        "weight_max_g": 500.0, "price_min_rub": 300.0, "price_max_rub": 5000.0,
        "listing_months": 3, "sales_growth_min": 20.0, "sales_growth_max": 80.0,
        "fulfillment": "RFBS"})
    assert body["creationDate"] == 3
    assert body["monthlySalesRate"] == {"min": 20.0, "max": 80.0}
    assert body["fulfillment"] == ["RFBS"]


def test_filtered_records_require_seller_type_and_fulfillment():
    filters = {"weight_max_g": 500.0, "price_min_rub": 300.0, "price_max_rub": 5000.0,
               "seller_type": 1, "fulfillment": "RFBS"}
    kept, rejected = SFP.evaluate_records(
        [rec(1, sellerType=1, fulfillment=["RFBS"]),
         rec(2, sellerType=0, fulfillment=["RFBS"]),
         rec(3, sellerType=1, fulfillment=["FBO"])], filters=filters)
    assert [item["ozonId"] for item in kept] == ["1"]
    assert len(rejected) == 2



def test_batches_split():
    assert list(SFP.batches(list(range(120)), 50)) == [list(range(50)), list(range(50, 100)), list(range(100, 120))]


def test_filter_records_policy_and_run_dedup():
    recs = [rec(1), rec(1), rec(2, weight=9000), rec(3)]  # 1重复、2超重
    out = SFP.filter_records(recs)
    skus = [c["ozonId"] for c in out]
    assert skus == ["1", "3"]


def test_to_candidate_contract():
    raw = rec(42, salesRate=12.5, revenueRate=20.0, returnCancellationRate=3.1,
              variants=4, discount=15, promoRevenueShare=30.0, drr=8.2,
              sessionCount=9000, sessionCountSearch=4000, conversionRate=5.5,
              missedRevenue=12000, volume=2.3, dimension={"width": 20})
    c = SFP.to_candidate(raw, fetched_at="2026-11-14T19:00:00")
    assert c["ozonId"] == "42"
    assert c["imageUrl"] == "https://img/42.jpg"
    assert c["query"]  # 下游 sourcing 需要
    assert c["categoryPath"] == "美容和卫生 > 面膜 > 面膜"
    assert c["source_metrics"] == raw
    assert c["fetched_at"] == "2026-11-14T19:00:00"
    assert c["source_endpoint"] == "productReport/search/ozon"


def test_run_dedups_existing_products_and_writes_run_dir(db, tmp_path, monkeypatch):
    with P.conn() as c:  # 已存在 ozon_id=1，应被去重
        c.execute("INSERT INTO products(query,ozon_id,state,created_at,updated_at)"
                  " VALUES('q','1','listed','2026-01-01','2026-01-01')")
    monkeypatch.setattr(SFP, "ROOT", tmp_path)
    calls = []

    def fake_report(body, run_id=None):
        calls.append(body)
        return {"total": 2, "records": [rec(1), rec(2)]}
    monkeypatch.setattr(SFP.SF, "product_report", fake_report)

    out = SFP.run(["1_2_3"], run_id="test-run")
    assert len(calls) == 1
    run_dir = tmp_path / "data/runs/test-run"
    cand = json.load(open(run_dir / "candidates.json"))
    assert [c["ozonId"] for c in cand["candidates"]] == ["2"]  # 1 被 DB 去重
    assert cand["rank_version"] == "seerfar-free-v1"
    assert cand["candidates"][0]["score_total"] == 44.75
    assert cand["candidates"][0]["source_metrics"].get("salesRate") is None
    tasks = json.load(open(run_dir / "image-search-tasks.json"))
    assert tasks[0]["imageUrl"] == "https://img/2.jpg"
    assert tasks[0]["ozonId"] == "2"
    assert (run_dir / "shortlist.md").exists()
    assert out["kept"] == 1 and out["run_id"] == "test-run"


def test_run_respects_max_calls(db, tmp_path, monkeypatch):
    monkeypatch.setattr(SFP, "ROOT", tmp_path)
    calls = []

    def fake_report(body, run_id=None):
        calls.append(body)
        return {"total": 1, "records": [rec(len(calls))]}
    monkeypatch.setattr(SFP.SF, "product_report", fake_report)
    leaf_ids = [f"b{i}" for i in range(200)]  # 4 批(50/批)，但 max_calls=2
    SFP.run(leaf_ids, run_id="r", max_calls=2)
    assert len(calls) == 2

def test_run_pages_when_seller_filter_needs_more_candidates(db, tmp_path, monkeypatch):
    monkeypatch.setattr(SFP, "ROOT", tmp_path)
    calls = []

    def fake_report(body, run_id=None):
        calls.append(body)
        page = body["page"]["pageNumber"]
        seller_type = 0 if page == 1 else 1
        return {"total": 200, "records": [rec(page, sellerType=seller_type,
                                                 fulfillment=["RFBS"])]}

    monkeypatch.setattr(SFP.SF, "product_report", fake_report)
    filters = {"weight_max_g": 500.0, "price_min_rub": 300.0, "price_max_rub": 5000.0,
               "seller_type": 1, "fulfillment": "RFBS"}
    out = SFP.run(["leaf"], run_id="filtered", max_calls=2,
                  filters=filters, candidate_limit=1)
    assert [body["page"]["pageNumber"] for body in calls] == [1, 2]
    assert out["kept"] == 1


def _write_run(tmp_path, run_id, candidates):
    d = tmp_path / "data/runs" / run_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "candidates.json").write_text(json.dumps({"candidates": candidates}))
    return d


def test_approve_inserts_and_advances_to_scored(db, tmp_path, monkeypatch):
    monkeypatch.setattr(SFP, "ROOT", tmp_path)
    _write_run(tmp_path, "r1", [SFP.to_candidate(rec(1)), SFP.to_candidate(rec(2))])
    out = SFP.approve("r1")
    assert out["inserted"] == 2
    with P.conn() as c:
        rows = c.execute("SELECT ozon_id,state,metrics_json FROM products ORDER BY ozon_id").fetchall()
    assert [r["ozon_id"] for r in rows] == ["1", "2"]
    assert all(r["state"] == "scored" for r in rows)
    m = json.loads(rows[0]["metrics_json"])
    assert m["selection"]["categoryPath"] == "美容和卫生 > 面膜 > 面膜"
    assert m["selection"]["source_metrics"]["revenue"] == 1000000
    assert m["selection"]["source_metrics"]["returnCancellationRate"] is None
    assert m["selection"]["source_endpoint"] == "productReport/search/ozon"


def test_approve_skips_existing_active_and_dead(db, tmp_path, monkeypatch):
    monkeypatch.setattr(SFP, "ROOT", tmp_path)
    with P.conn() as c:
        c.execute("INSERT INTO products(query,ozon_id,state,created_at,updated_at)"
                  " VALUES('q','1','listed','2026-01-01','2026-01-01')")  # 活跃
        c.execute("INSERT INTO products(query,ozon_id,state,created_at,updated_at)"
                  " VALUES('q','2','dead','2026-01-01','2026-01-01')")    # 毙过不复活
    _write_run(tmp_path, "r2", [SFP.to_candidate(rec(1)), SFP.to_candidate(rec(2)),
                                SFP.to_candidate(rec(3))])
    out = SFP.approve("r2")
    assert out["inserted"] == 1  # 只有 3 入库
    with P.conn() as c:
        n = c.execute("SELECT COUNT(*) n FROM products").fetchone()["n"]
    assert n == 3  # 原有2 + 新增1


def test_approve_generates_sourcing_tasks_for_inserted(db, tmp_path, monkeypatch):
    monkeypatch.setattr(SFP, "ROOT", tmp_path)
    _write_run(tmp_path, "r3", [SFP.to_candidate(rec(7))])
    SFP.approve("r3")
    tasks = json.load(open(tmp_path / "data/runs/r3/sourcing-approved.json"))
    assert tasks[0]["ozonId"] == "7" and tasks[0]["imageUrl"] == "https://img/7.jpg"


def test_approve_only_inserts_checked_subset(db, tmp_path, monkeypatch):
    """user-decided 2026-11-16：人工勾选子集进找货，未勾选不入库。"""
    monkeypatch.setattr(SFP, "ROOT", tmp_path)
    _write_run(tmp_path, "r4", [SFP.to_candidate(rec(1)), SFP.to_candidate(rec(2)),
                                SFP.to_candidate(rec(3))])
    out = SFP.approve("r4", ["2", "3", "999"])
    assert out["inserted"] == 2  # 999 不在榜单，忽略
    with P.conn() as c:
        rows = c.execute("SELECT ozon_id FROM products ORDER BY ozon_id").fetchall()
    assert [r["ozon_id"] for r in rows] == ["2", "3"]
    tasks = json.load(open(tmp_path / "data/runs/r4/sourcing-approved.json"))
    assert [t["ozonId"] for t in tasks] == ["2", "3"]


def test_build_body_pushes_margin_and_return_filters():
    body = SFP.build_body(["1_2_3"], filters={
        "weight_max_g": 500, "price_min_rub": 300, "price_max_rub": 5000,
        "gross_margin_min": 30.0, "return_rate_max": 8.5})
    assert body["grossMargin"] == {"min": 30.0}
    assert body["returnCancellationRate"] == {"max": 8.5}


def test_build_body_omits_margin_and_return_when_unset():
    body = SFP.build_body(["1_2_3"], filters={
        "weight_max_g": 500, "price_min_rub": 300, "price_max_rub": 5000})
    assert "grossMargin" not in body
    assert "returnCancellationRate" not in body
