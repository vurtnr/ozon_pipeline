#!/usr/bin/env python3
"""C4–C5 Run 只读详情页的用户可见契约。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import run_view
import review_server as RS


def _write_json(path: Path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def test_render_run_shows_scoring_evidence_flags_and_elimination(tmp_path):
    _write_json(tmp_path / "candidates.json", {
        "run_id": "r1", "rank_version": "seerfar-free-v1",
        "candidates": [{
            "ozonId": "1", "title": "候选商品", "query": "收纳",
            "categoryPath": "家居 > 收纳", "productUrl": "https://ozon.example/p/1",
            "score_total": 72.5, "score_components": {"growth": 0.8},
            "evidence_fields": {"sales": 100, "returnCancellationRate": None},
            "source_metrics": {"sales": 100, "conversionRate": None},
            "flags": ["price_headroom_proxy", "return_missing"],
            "rank_version": "seerfar-free-v1",
            "source_endpoint": "productReport/search/ozon",
            "fetched_at": "2026-11-14T20:00:00",
        }],
        "rejected_candidates": [{
            "ozonId": "2", "title": "淘汰商品", "categoryPath": "家居 > 超重",
            "elimination_stage": "hard_filter",
            "elimination_reasons": ["重量超限或缺失: 900"],
            "source_metrics": {"weight": 900},
            "source_endpoint": "productReport/search/ozon",
            "fetched_at": "2026-11-14T20:00:00",
        }],
    })

    html = run_view.render_run(tmp_path)

    assert "候选商品" in html
    assert "72.5" in html
    assert "增长" in html and "0.8" in html
    assert "price_headroom_proxy" in html and "估算" in html
    assert "returnCancellationRate" in html
    assert "return_missing" in html
    assert "productReport/search/ozon" in html
    assert "2026-11-14T20:00:00" in html
    assert "conversionRate" in html
    assert "未获取" in html
    assert "淘汰商品" in html
    assert "重量超限或缺失: 900" in html
    assert "确定性评分" in html


def test_render_run_maps_top_five_offers_with_identity_status(tmp_path):
    _write_json(tmp_path / "candidates.json", {
        "run_id": "r1", "candidates": [{
            "ozonId": "1", "title": "候选商品", "score_total": 60,
        }],
    })
    offers = [{
        "title": f"货源{i}", "price": 10 + i, "soldCount": 100 - i,
        "quantityBegin": 2, "similarity": 0.9,
        "url": f"https://detail.1688.com/offer/{i}.html",
        "imageUrl": f"https://img.example/{i}.jpg",
        "identity_status": "passed" if i == 1 else "rejected",
    } for i in range(1, 7)]
    _write_json(tmp_path / "sourcing.json", [{
        "ozonId": "1", "ok": True, "suppliers": offers[:1], "offer_checks": offers,
    }])

    html = run_view.render_run(tmp_path)

    assert "货源1" in html and "货源5" in html
    assert "货源6" not in html
    assert "¥11" in html
    assert "<th>销量</th><td>99</td>" in html
    assert "<th>起订量</th><td>2</td>" in html
    assert "<th>相似度</th><td>0.9</td>" in html
    assert "同一性通过" in html
    assert "同一性未通过" in html
    assert "同一性未通过 / 低置信" not in html
    assert "发货时效" in html and "现货信息" in html
    assert "未执行自动选源" in html
    assert "价格/规格依据" in html


def test_render_run_shows_source_selection_and_issues_without_raw_markdown(tmp_path):
    _write_json(tmp_path / "candidates.json", {
        "run_id": "r1",
        "candidates": [{"ozonId": "1", "title": "已选商品"},
                       {"ozonId": "2", "title": "待确认商品"}],
    })
    _write_json(tmp_path / "sourcing.json", [
        {"ozonId": "1", "ok": True, "suppliers": [{
            "title": "货源1", "url": "https://detail.1688.com/offer/abc.html",
        }]},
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
                "skus": [{
                    "sku_id": "sku-1", "package_weight_g": 250,
                    "package_dimensions_mm": {"length": 300, "width": 200, "height": 100},
                }],
            },
            "selection_evidence": {
                "offer_unit_price_cny": 12.5, "quantity_begin": 2,
                "matched_specs": {"颜色": "红色"}, "sku_purchase_price_cny": 10,
            },
        },
        {
            "ozonId": "2", "status": "need_confirm",
            "issues": [{"code": "missing_ozon_specs", "message": "缺少明确的 Ozon 规格"}],
        },
    ])

    html = run_view.render_run(tmp_path)

    selected = _card(html, 1)
    assert "当前阶段：1688 已选源" in selected
    assert "abc" in selected and "sku-1" in selected
    assert "红色" in selected and "12.5" in selected and "10" in selected
    assert "250" in selected and "300" in selected
    assert "fixture-v1" in selected and "2026-11-15T10:00:00+00:00" in selected
    assert "未执行自动选源" not in selected
    assert "<th>自动选源</th><td>已选中</td>" in selected
    pending = _card(html, 2)
    assert "need_confirm" in pending
    assert "missing_ozon_specs" in pending and "缺少明确的 Ozon 规格" in pending
    assert "RAW_MARKDOWN_SECRET" not in html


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

    html = run_view.render_run(tmp_path)

    failed = _card(html, 1)
    assert "当前阶段：1688 查询失败" in failed
    assert "gateway timeout" in failed
    assert "当前阶段：无货源" in _card(html, 2)
    review = _card(html, 3)
    assert "need_confirm" in review and "相似度低置信" in review
    legacy = _card(html, 4)
    assert "旧货源" in legacy and "未记录" in legacy
    no_text_match = _card(html, 5)
    assert "当前阶段：无货源" in no_text_match
    assert "查询失败" not in no_text_match


def test_render_run_marks_legacy_rejection_facts_unrecorded(tmp_path):
    _write_json(tmp_path / "candidates.json", {
        "run_id": "legacy", "candidates": [],
    })

    html = run_view.render_run(tmp_path)

    assert "硬过滤淘汰 未记录" in html
    assert "硬过滤淘汰（未记录）" in html
    assert "旧 Run 未记录硬过滤淘汰数据" in html
    assert "硬过滤淘汰 0" not in html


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
