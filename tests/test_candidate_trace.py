#!/usr/bin/env python3
"""C4–C5：候选淘汰与货源同一性记录的公开契约。"""
import json
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import pipeline as P
import select_from_pool as SFP
import sourcing_agent as SA


def _record(sku, **overrides):
    record = {
        "sku": sku, "title": f"商品{sku}", "imageUrl": f"https://img/{sku}.jpg",
        "price": 1000, "weight": 300, "sales": 100, "revenue": 10000,
        "reviewRating": 4.8, "reviewCount": 50, "upDays": 100,
        "categoryInfo": {"category": {"crossBorderSellable": True},
                         "cnTitlePath": "美容和卫生 > 面膜"},
    }
    record.update(overrides)
    return record


def test_run_persists_hard_filter_rejection_without_scoring(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "DB", tmp_path / "test.db")
    monkeypatch.setattr(SFP, "ROOT", tmp_path)
    with P.conn() as conn:
        conn.executescript(P.SCHEMA)
    monkeypatch.setattr(SFP.SF, "product_report", lambda *a, **k: {
        "records": [_record(1), _record(2, weight=900, reviewCount=2)],
    })

    SFP.run(["leaf"], run_id="r1")

    payload = json.loads((tmp_path / "data/runs/r1/candidates.json").read_text())
    assert [c["ozonId"] for c in payload["candidates"]] == ["1"]
    rejected = payload["rejected_candidates"]
    assert len(rejected) == 1
    assert rejected[0]["ozonId"] == "2"
    assert rejected[0]["elimination_stage"] == "hard_filter"
    assert rejected[0]["elimination_reasons"] == [
        "重量超限或缺失: 900", "评论数不足: 2",
    ]
    assert "score_total" not in rejected[0]
    assert rejected[0]["source_metrics"]["weight"] == 900


def test_text_search_preserves_identity_audit_and_keeps_suppliers_qualified(tmp_path, monkeypatch):
    products = [
        {"title": "错误商品", "price": 10, "sold_count": 100,
         "similarity_score": 0.5, "image_url": "https://img/wrong.jpg"},
        {"title": "匹配商品", "price": 12, "sold_count": 90,
         "similarity_score": 0.6, "image_url": "https://img/right.jpg"},
    ]
    monkeypatch.setattr(SA, "run_skill", lambda *a: {
        "success": True, "data": {"data": {"similar_products": products}},
    })
    monkeypatch.setattr(SA, "vl_same_product",
                        lambda ozon, url, tmp, **kwargs: {"decision": "accept" if "right" in url else "reject"})

    result = SA.search_text("商品", ozon_image="ozon.jpg", tmp=tmp_path)

    assert [s["title"] for s in result["suppliers"]] == ["匹配商品"]
    assert result["suppliers"][0]["identity_status"] == "accepted"
    # top-1：相似度最高的匹配商品先过闸即停，低相似候选不再对拍
    assert [(s["title"], s["identity_status"]) for s in result["offer_checks"]] == [
        ("匹配商品", "accepted"),
    ]


def test_text_search_keeps_timed_out_offer_for_retry(tmp_path, monkeypatch):
    from PIL import Image

    image = tmp_path / "product.png"
    Image.new("RGB", (32, 32)).save(image)
    monkeypatch.setattr(SA, "run_skill", lambda *_: {
        "success": True, "data": {"products": [{
            "title": "商品", "sold_count": 100, "image_url": str(image),
        }]},
    })

    def timeout(*args, **kwargs):
        raise TimeoutError("请求细节不应进入审计")

    monkeypatch.setattr(SA.urllib.request, "urlopen", timeout)
    result = SA.search_text("商品", ozon_image=str(image), tmp=tmp_path)

    assert result["suppliers"] == []
    assert result.get("status") == "identity_error"
    check, = result["offer_checks"]
    assert check["identity_status"] == "error"
    assert check["identity_result"]["failure_code"] == "timeout"
    assert "请求细节" not in json.dumps(result, ensure_ascii=False)


def test_identity_gate_records_missing_image(tmp_path):
    audit = []

    kept = SA.identity_gate("ozon.jpg", [{"title": "无图货源"}], tmp_path, audit=audit)

    assert kept == []
    check, = audit
    assert check["title"] == "无图货源" and check["identity_status"] == "missing_image"


def test_vl_search_returns_identity_offer_checks(tmp_path, monkeypatch):
    image = tmp_path / "ozon.jpg"
    image.write_bytes(b"jpg")
    products = [{"title": "匹配商品", "price": 12, "sold_count": 90,
                 "similarity_score": 0.95, "image_url": "https://img/right.jpg"}]
    monkeypatch.setattr(SA, "vl_describe", lambda *a: {
        "ok": True, "keyword": "商品", "description": "商品描述",
    })
    monkeypatch.setattr(SA, "localize", lambda *a: str(image))
    monkeypatch.setitem(sys.modules, "_http", types.SimpleNamespace(
        search_products=lambda body: products,
    ))
    monkeypatch.setattr(SA, "vl_same_product", lambda *a, **kwargs: {"decision": "accept"})

    result = SA.search_vl("ozon.jpg", tmp_path)

    assert result["status"] == "auto"
    assert result["offer_checks"][0]["identity_status"] == "accepted"
