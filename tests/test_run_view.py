#!/usr/bin/env python3
"""选品任务结果页：只展示普通运营可理解的中文业务信息。"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import run_view
import review_server as RS


def _write_json(path: Path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def test_render_run_shows_business_evidence_without_internal_fields(tmp_path):
    _write_json(tmp_path / "candidates.json", {
        "run_id": "r1", "rank_version": "seerfar-free-v1",
        "candidates": [{
            "ozonId": "1", "title": "候选商品", "query": "收纳",
            "categoryPath": "家居 > 收纳", "productUrl": "https://ozon.example/p/1",
            "price": 1200, "weight": 300, "sales": 100, "reviewRating": 4.7,
            "score_total": 72.5, "score_components": {
                "growth": 0.8, "demand": 0.486338, "unknown_a": 0.1, "unknown_b": 0.2},
            "evidence_fields": {"returnCancellationRate": None},
            "source_metrics": {"conversionRate": None},
            "flags": ["price_headroom_proxy", "return_missing"],
            "source_endpoint": "productReport/search/ozon",
            "fetched_at": "2026-11-14T20:00:00",
        }],
        "rejected_candidates": [{
            "ozonId": "2", "title": "未入选商品", "categoryPath": "家居 > 超重",
            "elimination_stage": "hard_filter",
            "elimination_reasons": ["重量超限或缺失: 900"],
            "source_metrics": {"weight": 900},
        }],
    })

    html = run_view.render_run(tmp_path)

    assert "候选商品" in html and "72.5" in html
    assert "增长" in html and "0.8" in html
    assert "0.49" in html and "0.486338" not in html
    assert "其他评分项 1" in html and "其他评分项 2" in html
    assert "0.1" in html and "0.2" in html
    assert "数据提醒（2）" in html
    assert "1200" in html and "300" in html and "100" in html and "4.7" in html
    assert "价格空间为估算" in html and "退货未获取" in html
    assert "市场数据采集时间" in html and "2026-11-14T20:00:00" in html
    assert "未入选商品" in html and "重量超限或缺失: 900" in html
    assert "未进入候选的商品" in html
    for technical in ("need_confirm", "rank_version", "returnCancellationRate",
                      "source_metrics", "conversionRate", "productReport/search/ozon",
                      "hard_filter", "Run r1"):
        assert technical not in html


def test_render_run_maps_top_five_offers_with_chinese_status(tmp_path):
    _write_json(tmp_path / "candidates.json", {
        "run_id": "r1", "candidates": [{"ozonId": "1", "title": "候选商品"}],
    })
    offers = [{
        "title": f"货源{i}", "price": 10 + i, "soldCount": 100 - i,
        "quantityBegin": 2, "similarity": 0.9, "shippingTime": 0, "stockAmount": 0,
        "url": f"https://detail.1688.com/offer/{i}.html",
        "imageUrl": f"https://img.example/{i}.jpg",
        "identity_status": "passed" if i == 1 else "rejected",
    } for i in range(1, 7)]
    _write_json(tmp_path / "sourcing.json", [{
        "ozonId": "1", "ok": True, "suppliers": offers[:1], "offer_checks": offers,
    }])

    html = run_view.render_run(tmp_path)

    assert "货源1" in html and "货源5" in html and "货源6" not in html
    assert "¥11" in html
    assert "<th>销量</th><td>99</td>" in html
    assert "<th>起订量</th><td>2</td>" in html
    assert "<th>相似度</th><td>0.9</td>" in html
    assert "一致性检查通过" in html and "一致性检查未通过" in html
    assert "<th>发货时效</th><td>0</td>" in html
    assert "<th>现货信息</th><td>0</td>" in html
    assert "尚未匹配货源" in html
    assert "价格/规格依据" not in html


def test_render_run_shows_chinese_selection_evidence_without_raw_data(tmp_path):
    _write_json(tmp_path / "candidates.json", {
        "run_id": "r1", "candidates": [{"ozonId": "1", "title": "已选商品"},
                                       {"ozonId": "2", "title": "待确认商品"}],
    })
    _write_json(tmp_path / "sourcing.json", [
        {"ozonId": "1", "ok": True, "suppliers": [{
            "title": "货源1", "url": "https://detail.1688.com/offer/abc.html"}]},
        {"ozonId": "2", "ok": True, "suppliers": [{"title": "货源2"}]},
    ])
    _write_json(tmp_path / "source-selection.json", [
        {
            "ozonId": "1", "status": "selected", "issues": [],
            "offer_id": "abc", "sku_id": "sku-1",
            "offer_url": "https://detail.1688.com/offer/abc.html",
            "detail_snapshot": {
                "fetched_at": "2026-11-15T10:00:00+00:00",
                "parser_version": "fixture-v1", "raw_content": "RAW_MARKDOWN_SECRET",
                "skus": [{"sku_id": "sku-1", "package_weight_g": 250,
                          "package_dimensions_mm": {"length": 300, "width": 200, "height": 100}}],
            },
            "selection_evidence": {
                "offer_unit_price_cny": 12.5, "quantity_begin": 2,
                "matched_specs": {"颜色": "红色"}, "sku_purchase_price_cny": 10,
            },
        },
        {"ozonId": "2", "status": "need_confirm",
         "issues": [{"code": "missing_ozon_specs", "message": "缺少明确的 Ozon 规格"}]},
    ])

    html = run_view.render_run(tmp_path)
    selected = _card(html, 1)
    pending = _card(html, 2)

    assert "当前阶段：已匹配货源" in selected
    assert "颜色：红色" in selected and "12.5" in selected and "10" in selected
    assert "250" in selected and "300 × 200 × 100" in selected
    assert "2026-11-15T10:00:00+00:00" in selected
    assert "<th>货源选择</th><td>已选中</td>" in selected
    assert "当前阶段：需要补充规格" in pending
    assert "需要补充商品规格后才能自动匹配货源" in pending
    visible = re.sub(r"<[^>]+>", "", html)
    for technical in ("abc", "sku-1", "fixture-v1", "parser_version", "need_confirm",
                      "missing_ozon_specs", "selected", "RAW_MARKDOWN_SECRET"):
        assert technical not in visible


def _card(html, ozon_id):
    return html.split(f'data-ozon-id="{ozon_id}"', 1)[1].split("</article>", 1)[0]


def test_render_run_distinguishes_failure_no_source_review_and_legacy_data(tmp_path):
    _write_json(tmp_path / "candidates.json", {
        "run_id": "r1",
        "candidates": [{"ozonId": str(i), "title": f"候选{i}"} for i in range(1, 6)],
    })
    _write_json(tmp_path / "sourcing.json", [
        {"ozonId": "1", "ok": False, "error": "gateway timeout", "suppliers": []},
        {"ozonId": "2", "ok": True, "status": "no_source", "suppliers": [],
         "offer_checks": [{"title": "拒绝货源", "identity_status": "rejected"}]},
        {"ozonId": "3", "ok": True, "status": "review",
         "suppliers": [{"title": "低置信货源", "identity_status": "passed"}]},
        {"ozonId": "4", "ok": True, "suppliers": [{"title": "旧货源"}]},
        {"ozonId": "5", "ok": False, "suppliers": []},
    ])
    _write_json(tmp_path / "source-selection.json", [{
        "ozonId": "1", "status": "query_failed",
        "issues": [{"code": "sourcing_query_failed", "message": "gateway timeout"}],
    }])

    html = run_view.render_run(tmp_path)

    failed = _card(html, 1)
    assert "当前阶段：找货失败" in failed
    assert failed.count("找货查询失败，请稍后重试") == 1
    assert "gateway timeout" not in failed
    assert "当前阶段：暂未找到货源" in _card(html, 2)
    review = _card(html, 3)
    assert "需要人工确认" in review and "相似度较低" in review
    assert "need_confirm" not in review
    legacy = _card(html, 4)
    assert "旧货源" in legacy and "尚未检查" in legacy
    assert "当前阶段：暂未找到货源" in _card(html, 5)


def test_render_run_marks_legacy_rejection_facts_unrecorded(tmp_path):
    _write_json(tmp_path / "candidates.json", {"run_id": "legacy", "candidates": []})

    html = run_view.render_run(tmp_path)

    assert "未进入候选的商品：数量未记录" in html
    assert "早期任务未记录筛选明细" in html
    assert "Run legacy" not in html


def test_run_route_returns_artifact_page(tmp_path, monkeypatch):
    run_dir = tmp_path / "data/runs/r1"
    _write_json(run_dir / "candidates.json", {
        "run_id": "r1", "candidates": [{"ozonId": "1", "title": "路由候选"}],
    })
    monkeypatch.setattr(RS, "ROOT", tmp_path)
    monkeypatch.setattr(RS, "page", lambda title, tab, body: b"wrapped:" + body.encode())
    handler = object.__new__(RS.Handler)
    handler.path = "/run/r1"
    sent = {}
    handler._send = lambda data, code=200, **kwargs: sent.update(data=data, code=code, **kwargs)

    handler.do_GET()

    assert sent["code"] == 200
    assert sent["data"].startswith(b"wrapped:")
    assert "路由候选" in sent["data"].decode()
