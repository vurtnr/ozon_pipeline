#!/usr/bin/env python3
"""选品任务结果页：只展示普通运营可理解的中文业务信息。"""
import base64
import io
from html.parser import HTMLParser
import json
import re
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import run_view
import review_server as RS
import pytest
from PIL import Image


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
    assert "未入选商品" not in html and "重量超限或缺失: 900" not in html
    assert "未进入候选的商品" not in html
    for technical in ("need_confirm", "rank_version", "returnCancellationRate",
                      "source_metrics", "conversionRate", "productReport/search/ozon",
                      "hard_filter", "Run r1"):
        assert technical not in html


def test_render_run_shows_only_identity_passed_offers(tmp_path):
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

    assert "货源1" in html
    for hidden in ("货源2", "货源3", "货源4", "货源5", "货源6"):
        assert hidden not in html
    assert "¥11" in html
    assert "<th>销量</th><td>99</td>" in html
    assert "<th>起订量</th><td>2</td>" in html
    assert "<th>相似度</th><td>0.9</td>" in html
    assert "一致性检查通过" in html and "一致性检查未通过" not in html
    assert "<th>发货时效</th><td>0</td>" in html
    assert "<th>现货信息</th><td>0</td>" in html
    assert "尚未匹配货源" in html
    assert 'referrerpolicy="no-referrer"' in html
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

    assert 'href="https://www.ozon.ru/product/1/" data-product-link' in selected
    assert 'href="https://detail.1688.com/offer/abc.html" data-product-link' in selected
    assert '已匹配货源</span>' in selected
    assert "颜色：红色" in selected and "12.5" in selected and "10" in selected
    assert "250" in selected and "300 × 200 × 100" in selected
    assert "2026-11-15T10:00:00+00:00" in selected
    assert "<th>货源选择</th><td>已选中</td>" in selected
    assert '需要补充规格</span>' in pending
    assert "需要补充商品规格后才能自动匹配货源" in pending
    body = re.sub(r'<(?:style|script)\b[^>]*>.*?</(?:style|script)>', '', html, flags=re.S)
    visible = re.sub(r'<[^>]+>', '', body)
    for technical in ("abc", "sku-1", "fixture-v1", "parser_version", "need_confirm",
                      "missing_ozon_specs", "selected", "RAW_MARKDOWN_SECRET"):
        assert technical not in visible


def _card(html, ozon_id):
    return html.split(f'data-ozon-id="{ozon_id}"', 1)[1].split('</tbody>', 1)[0]


def test_render_run_distinguishes_failure_no_source_review_and_legacy_data(tmp_path):
    image_url = "https://ir.ozone.ru/s3/item.jpg?size=300&v=1"
    error = "AK 未就绪。请先执行 cli.py get_ak。 authorization_header=SECRET"
    _write_json(tmp_path / "candidates.json", {
        "run_id": "r1",
        "candidates": [{"ozonId": str(i), "title": f"候选{i}", "imageUrl": image_url}
                       for i in range(1, 8)],
    })
    _write_json(tmp_path / "sourcing.json", [
        {"ozonId": "1", "ok": False, "error": error, "suppliers": []},
        {"ozonId": "2", "ok": True, "status": "no_source", "suppliers": [],
         "offer_checks": [{"title": "拒绝货源", "identity_status": "rejected"}]},
        {"ozonId": "3", "ok": True, "status": "review",
         "suppliers": [{"title": "低置信货源", "identity_status": "passed"}]},
        {"ozonId": "4", "ok": True, "suppliers": [{"title": "旧货源"}]},
        {"ozonId": "5", "ok": False, "suppliers": []},
        {"ozonId": "6", "ok": False, "status": "identity_error", "suppliers": [],
         "offer_checks": [{"title": "请求失败候选", "identity_status": "error"}]},
        {"ozonId": "7", "ok": False, "status": "no_source_review", "suppliers": [],
         "offer_checks": [{"title": "证据不足候选", "identity_status": "review"}]},
    ])
    _write_json(tmp_path / "source-selection.json", [{
        "ozonId": "1", "status": "query_failed",
        "issues": [{"code": "sourcing_query_failed", "message": error}],
    }])

    html = run_view.render_run(tmp_path)

    failed = _card(html, 1)
    assert '找货失败</span>' in failed
    assert 'src="/api/selection-image?url=' + urllib.parse.quote(image_url, safe="") + '"' in failed
    assert failed.index("失败原因：1688 找货授权未配置或不可用") < failed.index("评分构成")
    assert "SECRET" not in failed and "authorization_header" not in failed
    assert "1/7 个商品找货失败" in html
    assert '暂未找到货源</span>' in _card(html, 2)
    review = _card(html, 3)
    assert "需要人工确认" in review and "相似度较低" in review
    assert "need_confirm" not in review
    legacy = _card(html, 4)
    assert "旧货源" in legacy and "人工审图核对" in legacy
    assert '暂未找到货源</span>' in _card(html, 5)
    assert '同款核验失败，请重试</span>' in _card(html, 6)
    assert "请求失败候选" in _card(html, 6)
    assert '同款证据不足，需要人工复核</span>' in _card(html, 7)
    assert "证据不足候选" in _card(html, 7)
    assert 'type="radio"' not in _card(html, 7)


def test_render_run_hides_rejected_candidates_section(tmp_path):
    _write_json(tmp_path / "candidates.json", {"run_id": "legacy", "candidates": []})

    html = run_view.render_run(tmp_path)

    assert "未进入候选的商品" not in html
    assert "早期任务未记录筛选明细" not in html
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
    assert 'href="/runs/r1/log"' in sent["data"].decode()


def test_render_run_shows_new_failure_reasons_in_chinese(tmp_path):
    """user-decided 2026-11-16：sim 不足/无单件货源的死因在汇总可见，不露原始码。"""
    _write_json(tmp_path / "candidates.json", {
        "run_id": "r1", "candidates": [{"ozonId": "1", "title": "低相似品"},
                                       {"ozonId": "2", "title": "起订量品"}],
    })
    _write_json(tmp_path / "sourcing.json", [
        {"ozonId": "1", "ok": True, "suppliers": []},
        {"ozonId": "2", "ok": True, "suppliers": []},
    ])
    _write_json(tmp_path / "source-selection.json", [
        {"ozonId": "1", "status": "no_source",
         "issues": [{"code": "similarity_below_threshold", "message": "图搜相似度不足"}]},
        {"ozonId": "2", "status": "no_source",
         "issues": [{"code": "no_single_piece_moq", "message": "无单件可拿货源"}]},
    ])

    html = run_view.render_run(tmp_path)

    assert "图搜相似度不足" in _card(html, 1)
    assert "无单件可拿货源" in _card(html, 2)
    visible = re.sub(r"<[^>]+>", "", html)
    assert "similarity_below_threshold" not in visible
    assert "no_single_piece_moq" not in visible


def test_render_run_keeps_selected_offer_visible_beyond_top5(tmp_path):
    """起订量顺延（Q13）：胜出 offer 排第 6 也必须展示选中状态。"""
    _write_json(tmp_path / "candidates.json", {
        "run_id": "r1", "candidates": [{"ozonId": "1", "title": "候选商品"}],
    })
    offers = [{"title": f"货源{i}", "price": i, "quantityBegin": 100,
               "similarity": 0.9, "url": f"https://detail.1688.com/offer/{i}.html"}
              for i in range(1, 6)]
    winner = {"title": "单件货源", "price": 6, "quantityBegin": 1, "similarity": 0.85,
              "url": "https://detail.1688.com/offer/winner.html"}
    _write_json(tmp_path / "sourcing.json", [
        {"ozonId": "1", "ok": True, "suppliers": offers + [winner]},
    ])
    _write_json(tmp_path / "source-selection.json", [{
        "ozonId": "1", "status": "selected", "issues": [],
        "offer_id": "winner", "sku_id": "sku-1",
        "offer_url": "https://detail.1688.com/offer/winner.html",
        "selection_evidence": {"offer_unit_price_cny": 6, "quantity_begin": 1,
                               "matched_specs": {}, "sku_purchase_price_cny": 6},
    }])

    html = run_view.render_run(tmp_path)

    card = _card(html, 1)
    assert "单件货源" in card
    assert "<th>货源选择</th><td>已选中</td>" in card


def test_render_run_shows_only_approved_products_after_sourcing(tmp_path):
    """user-decided 2026-11-16：结果页只展示人工勾选进入找货的商品，未勾选不出现。"""
    _write_json(tmp_path / "candidates.json", {
        "run_id": "r1", "candidates": [{"ozonId": str(i), "title": f"候选{i}"}
                                       for i in (1, 2, 3)],
    })
    _write_json(tmp_path / "sourcing.json", [
        {"ozonId": "1", "ok": True, "suppliers": []},
        {"ozonId": "2", "ok": True, "suppliers": []},
    ])
    _write_json(tmp_path / "source-selection.json", [
        {"ozonId": "1", "status": "no_source",
         "issues": [{"code": "similarity_below_threshold", "message": "图搜相似度不足"}]},
        {"ozonId": "2", "status": "no_source",
         "issues": [{"code": "similarity_below_threshold", "message": "图搜相似度不足"}]},
    ])

    html = run_view.render_run(tmp_path)

    assert 'data-ozon-id="1"' in html
    assert 'data-ozon-id="2"' in html
    assert 'data-ozon-id="3"' not in html  # 未勾选商品不得出现
    assert "已选 2 个商品" in html


def test_render_run_before_sourcing_shows_all_candidates(tmp_path):
    """找货尚未开始（无 sourcing.json）时仍展示全部候选供预览。"""
    _write_json(tmp_path / "candidates.json", {
        "run_id": "r1", "candidates": [{"ozonId": str(i), "title": f"候选{i}"}
                                       for i in (1, 2, 3)],
    })

    html = run_view.render_run(tmp_path)

    for i in (1, 2, 3):
        assert f'data-ozon-id="{i}"' in html


def test_render_run_shows_product_stage_retry_and_review_link(tmp_path, monkeypatch):
    """Q7 user-decided：卡片显示生图阶段；失败出重试按钮；待审图出链接；过时文案删除。"""
    monkeypatch.setattr(run_view.P, "DB", tmp_path / "test.db")
    monkeypatch.setattr(run_view.IQ.IW, 'BACKEND', 'qwen')
    rid = tmp_path.name  # render_run 按 run_dir.name 匹配 metrics.run_id
    with run_view.P.conn() as c:
        c.executescript(run_view.P.SCHEMA)
        c.executemany(
            "INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
            " VALUES(?,?,?,?, '2026-01-01','2026-01-01')",
            [("失败品", "1", "imaging", json.dumps({"run_id": rid, "imaging_error":
                "套图 0 张产出：未配置 PACKY_IMAGE_API_KEY 或 PACKY_BASE_URL，暂不能使用 Packy 生图；请补齐配置并重启服务"})),
             ("待审品", "2", "review_pending", json.dumps({"run_id": rid})),
             ("待生品", "3", "sourced", json.dumps({"run_id": rid}))])
    _write_json(tmp_path / "candidates.json", {
        "run_id": rid, "candidates": [{"ozonId": "1", "title": "失败品"},
                                       {"ozonId": "2", "title": "待审品"},
                                       {"ozonId": "3", "title": "待生品"}],
    })
    _write_json(tmp_path / "sourcing.json", [
        {"ozonId": "1", "ok": True, "suppliers": []},
        {"ozonId": "2", "ok": True, "suppliers": []},
        {"ozonId": "3", "ok": True, "suppliers": []},
    ])

    html = run_view.render_run(tmp_path)

    failed = _card(html, 1)
    pending = _card(html, 2)
    assert "上次生图失败：Packy 配置缺失" in failed
    assert "请补齐配置" not in failed and "PACKY_IMAGE_API_KEY" not in failed
    assert "当前生图模型 qwen-image-3.0" in html
    assert ">生图失败</span>" in failed and ">生图中<" not in failed
    assert "重试生图" in failed
    assert 'class="review-link" href="/review?pid=1" hidden' in failed
    assert "待审图" in pending
    assert 'class="review-link" href="/review?pid=2"' in pending
    assert 'href="/product/1"' in failed and 'href="/product/2"' in pending
    assert "生成素材" not in _card(html, 3)  # user-decided 2026-11-17：新品仅顶部批量入口
    assert "趋势复核与收益检查将在你确认后继续" not in html
    assert "/api/products/" in html  # 轮询脚本接线


def test_failed_idle_stage_label_shows_running_when_in_flight(tmp_path, monkeypatch):
    """imaging+err 但正在重试（in-flight）时仍显示生图中，不误报失败。"""
    monkeypatch.setattr(run_view.P, "DB", tmp_path / "test.db")
    rid = tmp_path.name
    with run_view.P.conn() as c:
        c.executescript(run_view.P.SCHEMA)
        c.execute("INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
                  " VALUES('q','1','imaging',?,'2026-01-01','2026-01-01')",
                  (json.dumps({"run_id": rid, "imaging_error": "套图 0 张产出"}),))
    _write_json(tmp_path / "candidates.json", {
        "run_id": rid, "candidates": [{"ozonId": "1", "title": "q"}]})
    _write_json(tmp_path / "sourcing.json", [{"ozonId": "1", "ok": True, "suppliers": []}])
    monkeypatch.setattr(run_view.IQ, "_IN_FLIGHT", {1})
    assert ">生图中</span>" in _card(run_view.render_run(tmp_path), 1)


def test_stage_api_exposes_imaging_active(tmp_path, monkeypatch):
    monkeypatch.setattr(run_view.P, "DB", tmp_path / "test.db")
    with run_view.P.conn() as c:
        c.executescript(run_view.P.SCHEMA)
        c.execute("INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
                  " VALUES('q','1','imaging','{\"imaging_error\": \"x\"}','2026-01-01','2026-01-01')")
    handler = object.__new__(RS.Handler)
    handler.path = "/api/products/1/stage"
    sent = {}
    handler._send = lambda data, code=200, **kw: sent.update(data=data, code=code)
    handler.do_GET()
    j = json.loads(sent["data"])
    assert j["imaging_error"] == "x" and j["imaging_active"] is False
    monkeypatch.setattr(RS.IQ, "_IN_FLIGHT", {1})
    handler.do_GET()
    assert json.loads(sent["data"])["imaging_active"] is True


def test_review_tab_shows_imaging_failure_reason(tmp_path, monkeypatch):
    """图审 tab 的 imaging 条目须带阶段/失败原因，不再只有裸状态。"""
    monkeypatch.setattr(RS.P, "DB", tmp_path / "test.db")
    with RS.P.conn() as c:
        c.executescript(RS.P.SCHEMA)
        c.execute("INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
                  " VALUES('失败品','1','imaging',?,'2026-01-01','2026-01-01')",
                  (json.dumps({"imaging_error": "套图 0 张产出：HTTP 403 upstream"}),))
    html = RS.review(None).decode()
    assert "生图失败：套图 0 张产出" in html


def _post(path, fields, action=None):
    handler = object.__new__(RS.Handler)
    handler.path = path
    body = urllib.parse.urlencode(fields, doseq=True).encode()
    handler.headers = {"Content-Length": str(len(body))}
    if action:
        handler.headers['X-Review-Action'] = action
    handler.rfile = io.BytesIO(body)
    sent = {}
    handler._send = lambda data, ctype=None, code=200, **kw: sent.update(data=data, code=code)
    handler.do_POST()
    return sent


def _sourcing_run(tmp_path, monkeypatch, suppliers):
    monkeypatch.setattr(RS.P, "DB", tmp_path / "test.db")
    monkeypatch.setattr(RS.SR, "DATA", tmp_path / "data")
    with RS.P.conn() as c:
        c.executescript(RS.P.SCHEMA)
    run_dir = tmp_path / "data/runs/r1"
    _write_json(run_dir / "sourcing.json",
                [{"ozonId": "1", "ok": True, "suppliers": suppliers}])
    return run_dir


SUP = {"url": "https://detail.1688.com/offer/999.html",
       "imageUrl": "https://img/9.jpg", "price": 25.0, "soldCount": 10,
       "quantityBegin": 1, "sku_id": 7, "similarity": 0.9, "title": "货源999"}


def test_source_choice_writes_selected_offer(tmp_path, monkeypatch):
    _sourcing_run(tmp_path, monkeypatch, [SUP])
    with RS.P.conn() as c:
        c.execute("INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
                  " VALUES('q','1','sourced',?,'2026-01-01','2026-01-01')",
                  (json.dumps({"run_id": "r1", "sourcing": {"url": "old", "offer_id": "old"}}),))
    sent = _post("/api/products/1/source-choice", {"offer_url": SUP["url"]})
    assert sent["code"] == 200
    with RS.P.conn() as c:
        row = c.execute("SELECT state,metrics_json FROM products WHERE id=1").fetchone()
        ev = c.execute("SELECT note FROM events WHERE product_id=1").fetchall()
    m = json.loads(row["metrics_json"])
    assert row["state"] == "sourced"
    assert m["sourcing"]["offer_id"] == "999" and m["sourcing"]["url"] == SUP["url"]
    assert m["sourcing"]["image_url"] == SUP["imageUrl"]
    assert m["sourcing"]["price_cny"] == 25.0
    assert any("999" in r["note"] for r in ev)


def test_source_choice_guards_state_and_unknown_offer(tmp_path, monkeypatch):
    _sourcing_run(tmp_path, monkeypatch, [SUP])
    with RS.P.conn() as c:
        c.execute("INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
                  " VALUES('q','1','review_pending','{\"run_id\": \"r1\"}','2026-01-01','2026-01-01')")
    assert _post("/api/products/1/source-choice", {"offer_url": SUP["url"]})["code"] == 400
    with RS.P.conn() as c:
        c.execute("UPDATE products SET state='sourced' WHERE id=1")
    assert _post("/api/products/1/source-choice",
                 {"offer_url": "https://detail.1688.com/offer/111.html"})["code"] == 400


def test_unverified_source_cannot_enter_single_or_batch_imaging(tmp_path, monkeypatch):
    _sourcing_run(tmp_path, monkeypatch, [SUP])
    _insert_sourced(monkeypatch, tmp_path)
    assert _post('/api/products/1/source-choice', {'offer_url': SUP['url']})['code'] == 200
    assert _post('/api/products/1/imagine', {})['code'] == 409
    key = RS.SS.source_key({'sourcing': {'url': SUP['url'], 'offer_id': '1'}})
    assert _post('/api/runs/r1/imagine-batch', {'item': f'1:{key}'}, 'imagine-batch')['code'] == 409


def test_sku_evidence_controls_imaging_and_is_invalidated_by_reselection(tmp_path, monkeypatch):
    _sourcing_run(tmp_path, monkeypatch, [SUP, SUP2])
    _insert_sourced(monkeypatch, tmp_path)
    monkeypatch.setattr(RS, 'ROOT', tmp_path)
    monkeypatch.setattr(RS, 'GEN', tmp_path / 'data/gen')
    monkeypatch.setattr(RS.OC, 'active_listing_category', lambda cid: {'pathRu': 'Термометры'})
    endpoint = '/api/products/1/source-identity'
    assert _post('/api/products/1/source-choice', {'offer_url': SUP['url']})['code'] == 200

    def status():
        handler = object.__new__(RS.Handler)
        handler.path = '/api/products/1/stage'
        result = {}
        handler._send = lambda data, *_, **__: result.update(json.loads(data))
        handler.do_GET()
        return result

    def save(decision, **fields):
        return _post(endpoint, {'expected': status()['source_key'], 'sku_id': '7',
                                'note': '已核对供应商 SKU 说明书及规格图片',
                                'decision': decision, **fields}, 'source-identity')['code']

    assert save('review', note='缺外置探头随箱证据') == 200
    assert status()['identity_status'] == 'review' and not status()['can_image']
    assert save('different', note='机械控制器与窗式温度计功能冲突') == 200
    assert status()['identity_status'] == 'different' and not status()['can_image']
    assert _post('/api/runs/r1/imagine-batch', {'item': '1:' + status()['source_key']}, 'imagine-batch')['code'] == 409
    evidence = {'model': '窗式温度计 T1', 'function': '测量室内外温度',
                'specs': '白色、单显示屏、有线探头', 'contents': '主机、探头、窗把手支架'}
    assert save('same', **evidence) == 400
    photo = io.BytesIO()
    Image.new('RGB', (64, 64), 'white').save(photo, 'PNG')
    encoded = base64.b64encode(photo.getvalue()).decode()
    assert save('same', photo=encoded, **evidence) == 200
    assert status()['identity_status'] == 'same' and not status()['can_image']
    assert save('same', category_id='100_200_300', **evidence) == 200
    assert not status()['can_image']
    assert save('same', category_id='100_200_300', photo_authorized='1', **evidence) == 200
    assert status()['identity_status'] == 'same' and status()['can_image']
    assert save('same', sku_id='42', **evidence) == 400
    previous = status()['source_key']
    assert _post('/api/products/1/source-choice', {'offer_url': SUP2['url']})['code'] == 200
    assert status()['identity_status'] == 'pending' and not status()['can_image']
    assert _post(endpoint, {'expected': previous, 'decision': 'review', 'note': '草稿'},
                 'source-identity')['code'] == 409
    assert _post('/api/products/1/imagine', {})['code'] == 409


def _verified_source(url='https://detail.1688.com/offer/999.html', offer_id='999'):
    metrics = {'sourcing': {'offer_id': offer_id, 'url': url, 'sku_id': '7'}}
    metrics['source_identity'] = {'source_key': RS.SS.source_key(metrics), 'decision': 'same', 'sku_id': '7',
                                  'image_path': 'data/gen/reference.jpg',
                                  'category_id': '100_200_300', 'photo_authorized': True,
                                  'evidence': dict.fromkeys(RS.SS.IDENTITY_FIELDS, '已核实')}
    return metrics



def test_batch_queue_serial_isolated_and_status(tmp_path, monkeypatch):
    monkeypatch.setattr(RS, '_BATCH', {})
    monkeypatch.setattr(RS.P, "DB", tmp_path / "test.db")
    with RS.P.conn() as c:
        c.executescript(RS.P.SCHEMA)
        for pid, state in ((1, 'sourced'), (2, 'sourced'), (3, 'review_pending'), (4, 'sourced')):
            c.execute("INSERT INTO products(id,query,ozon_id,state,metrics_json,created_at,updated_at)"
                      " VALUES(?,?,?,?,?,'2026-01-01','2026-01-01')",
                      (pid, 'q', str(pid), state, json.dumps({'run_id': 'r1', **_verified_source()})))
    order = []

    def fake_imagine(pid):
        order.append(pid)
        time.sleep(0.15)
        return {"pid": pid, "state": "review_pending"}
    monkeypatch.setattr(RS.IQ, "imagine_product", fake_imagine)
    key = RS.SS.source_key(_verified_source())
    items = {'item': [f'2:{key}', f'1:{key}']}
    sent = _post('/api/runs/r1/imagine-batch', items, 'imagine-batch')
    assert sent['code'] == 200 and json.loads(sent['data'])['pids'] == [2, 1]
    assert _post('/api/runs/r1/imagine-batch', items, 'imagine-batch')['code'] == 409
    handler = object.__new__(RS.Handler)
    handler.path = "/api/runs/r1/queue-status"
    got = {}
    handler._send = lambda data, ctype=None, code=200, **kw: got.update(data=data, code=code)
    for _ in range(40):
        handler.do_GET()
        j = json.loads(got["data"])
        if not j["active"]:
            break
        time.sleep(0.1)
    assert order == [2, 1]
    assert all(i['pid'] != 4 or not i['queued'] for i in j['items'])
    assert j['finished'] is True


def test_discard_restore_preserves_source_and_blocks_mixed_batch(tmp_path, monkeypatch):
    monkeypatch.setattr(RS, '_BATCH', {})
    run_dir = _sourcing_run(tmp_path, monkeypatch, [SUP])
    _write_json(run_dir / 'candidates.json', {'candidates': [{'ozonId': '1', 'title': '目标商品'},
                                                           {'ozonId': '9', 'title': '无货源商品'}]})
    _write_json(run_dir / 'sourcing.json', [{'ozonId': '1', 'ok': True, 'suppliers': [SUP]},
                                         {'ozonId': '9', 'ok': True, 'suppliers': []}])
    metrics = {'run_id': 'r1', **_verified_source(SUP['url'], '999')}
    with RS.P.conn() as c:
        for pid, rid in ((1, 'r1'), (2, 'r1'), (3, 'other')):
            c.execute('INSERT INTO products(id,query,ozon_id,state,metrics_json,created_at,updated_at)'
                      " VALUES(?,?,?,'sourced',?,'2026-01-01','2026-01-01')",
                      (pid, 'q', str(pid), json.dumps({**metrics, 'run_id': rid})))

    def discard(ozon_id, choice):
        return _post('/api/runs/r1/candidate-discard', {'ozon_id': ozon_id, 'choice': choice}, 'candidate-discard')['code']

    key = RS.SS.source_key(metrics)
    path = '/api/runs/r1/imagine-batch'
    assert _post(path, {'item': f'1:{key}'})['code'] == 403
    assert _post(path, {}, 'imagine-batch')['code'] == 400
    for invalid in (f'1:{"0" * 64}', f'3:{key}'):
        assert _post(path, {'item': [f'2:{key}', invalid]}, 'imagine-batch')['code'] == 409
    assert discard('8', 'discard') == 404
    assert discard('1', 'discard') == discard('9', 'discard') == 200
    html = run_view.render_run(run_dir)
    assert 'data-discarded="true"' in _card(html, 1) and 'data-discarded="true"' in _card(html, 9)
    assert _post(path, {'item': [f'2:{key}', f'1:{key}']}, 'imagine-batch')['code'] == 409
    assert _post('/api/products/1/imagine', {})['code'] == 409
    assert _post('/api/products/1/source-choice', {'offer_url': SUP['url']})['code'] == 409
    assert discard('1', 'restore') == 200
    assert 'data-discarded="false"' in _card(run_view.render_run(run_dir), 1)
    with RS.P.conn() as c:
        row = c.execute('SELECT state,metrics_json FROM products WHERE id=1').fetchone()
        assert row['state'] == 'sourced' and RS.load(row) == metrics


SUP2 = {**SUP, "url": "https://detail.1688.com/offer/2.html",
        "imageUrl": "https://img/2.jpg", "title": "货源2"}


def test_render_run_source_picker_and_batch_bar(tmp_path, monkeypatch):
    """user-decided 2026-11-17：合格货源单选+预选+放大；排除灰显带原因；顶部批量。"""
    monkeypatch.setattr(run_view.P, "DB", tmp_path / "test.db")
    rid = tmp_path.name
    with run_view.P.conn() as c:
        c.executescript(run_view.P.SCHEMA)
        c.execute("INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
                  " VALUES('q','1','sourced',?,'2026-01-01','2026-01-01')",
                  (json.dumps({'run_id': rid, **_verified_source(SUP2['url'], '2')}),))
    sups = [SUP, SUP2,
            {**SUP, "url": "https://detail.1688.com/offer/3.html", "similarity": 0.5},
            {**SUP, "url": "https://detail.1688.com/offer/4.html", "quantityBegin": 5}]
    _write_json(tmp_path / "candidates.json", {
        "run_id": rid, "candidates": [{"ozonId": "1", "title": "q"}]})
    _write_json(tmp_path / "sourcing.json",
                [{"ozonId": "1", "ok": True, "suppliers": sups}])
    html = run_view.render_run(tmp_path)
    card = _card(html, 1)
    assert card.count('type="radio" name="source-1"') == 2  # 仅合格候选可点选
    assert f'value="{SUP2["url"]}" checked' in card  # 预选系统推荐
    assert "openLightbox(" in card  # 主图点击放大
    assert "相似度" in card and "起订量 5" in card  # 排除原因
    assert "生成素材" not in card
    assert '批量生图（0 品）' in html and '全选可生图候选' in html


def test_shell_unified_nav_lightbox_and_buttons(tmp_path, monkeypatch):
    """user-decided 2026-11-17：单导航壳（无占位 tab）、单 lightbox、按钮收敛壳类。"""
    monkeypatch.setattr(RS.P, "DB", tmp_path / "test.db")
    with RS.P.conn() as c:
        c.executescript(RS.P.SCHEMA)
    html = RS.page("选品", "select", "<div>x</div>").decode()
    assert 'href="/board"' not in html
    for path in ("/select", "/runs", "/review", "/products"):
        assert f'href="{path}"' in html
    assert "openLightbox" in html and 'id="zoom"' not in html  # 单放大实现
    assert ".btn{" in html and ".btn-ghost{" in html
    html2 = RS.page("图审", "review", "").decode()
    assert "Ozon 运营助手" in html2  # 顶栏文案统一
    import selection_view as SV
    form = SV.render()
    assert 'class="btn" id="selection-submit"' in form


def test_imaging_idle_without_error_shows_idle_and_retry(tmp_path, monkeypatch):
    """重启中断等 imaging 无 err 空闲态：不得标生图中，且给重试兜底。"""
    monkeypatch.setattr(run_view.P, "DB", tmp_path / "test.db")
    rid = tmp_path.name
    with run_view.P.conn() as c:
        c.executescript(run_view.P.SCHEMA)
        c.execute("INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
                  " VALUES('q','1','imaging',?,'2026-01-01','2026-01-01')",
                  (json.dumps({"run_id": rid}),))
    _write_json(tmp_path / "candidates.json", {
        "run_id": rid, "candidates": [{"ozonId": "1", "title": "q"}]})
    _write_json(tmp_path / "sourcing.json", [{"ozonId": "1", "ok": True, "suppliers": []}])
    card = _card(run_view.render_run(tmp_path), 1)
    assert ">空闲（未在生图）</span>" in card and "重试生图" in card


def test_manual_source_override_marks_system_evidence(tmp_path, monkeypatch):
    monkeypatch.setattr(run_view.P, "DB", tmp_path / "test.db")
    rid = tmp_path.name
    with run_view.P.conn() as c:
        c.executescript(run_view.P.SCHEMA)
        c.execute("INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
                  " VALUES('q','1','review_pending',?,'2026-01-01','2026-01-01')",
                  (json.dumps({"run_id": rid, "sourcing": {"url": SUP2["url"]}}),))
    _write_json(tmp_path / "candidates.json", {
        "run_id": rid, "candidates": [{"ozonId": "1", "title": "q"}]})
    _write_json(tmp_path / "sourcing.json", [{"ozonId": "1", "ok": True, "suppliers": [SUP2]}])
    _write_json(tmp_path / "source-selection.json", [
        {"ozonId": "1", "status": "selected", "offer_url": SUP["url"],
         "selection_evidence": {}, "detail_snapshot": {}}])
    assert "已改选货源" in _card(run_view.render_run(tmp_path), 1)


def _insert_sourced(monkeypatch, tmp_path, metrics=None):
    with RS.P.conn() as c:
        c.execute("INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
                  " VALUES('q','1','sourced',?,'2026-01-01','2026-01-01')",
                  (json.dumps(metrics if metrics is not None else {"run_id": "r1"}),))


def test_source_choice_rechecks_eligibility_and_price(tmp_path, monkeypatch):
    """P1：服务端复检 sim/moq/价格可解析，不得仅靠前端灰显。"""
    bad_sim = {**SUP, "url": "https://detail.1688.com/offer/5.html", "similarity": 0.5}
    bad_price = {**SUP, "url": "https://detail.1688.com/offer/6.html", "price": "1.90-2.50"}
    _sourcing_run(tmp_path, monkeypatch, [SUP, bad_sim, bad_price])
    _insert_sourced(monkeypatch, tmp_path)
    assert _post("/api/products/1/source-choice", {"offer_url": bad_sim["url"]})["code"] == 400
    assert _post("/api/products/1/source-choice", {"offer_url": bad_price["url"]})["code"] == 400
    assert _post("/api/products/1/source-choice", {"offer_url": SUP["url"]})["code"] == 200
    with RS.P.conn() as c:
        m = json.loads(c.execute("SELECT metrics_json FROM products WHERE id=1").fetchone()[0])
    assert m["sourcing"]["price_cny"] == 25.0


def test_source_choice_prefers_verified_evidence_price(tmp_path, monkeypatch):
    """P1：改选回系统原选 offer 时用取证单价，不用原始标价。"""
    run_dir = _sourcing_run(tmp_path, monkeypatch, [SUP])
    _write_json(run_dir / "source-selection.json", [
        {"ozonId": "1", "status": "selected", "offer_url": SUP["url"],
         "selection_evidence": {"offer_unit_price_cny": 23.8}}])
    _insert_sourced(monkeypatch, tmp_path)
    assert _post("/api/products/1/source-choice", {"offer_url": SUP["url"]})["code"] == 200
    with RS.P.conn() as c:
        m = json.loads(c.execute("SELECT metrics_json FROM products WHERE id=1").fetchone()[0])
    assert m["sourcing"]["price_cny"] == 23.8


def test_render_grays_unparseable_price(tmp_path, monkeypatch):
    monkeypatch.setattr(run_view.P, "DB", tmp_path / "test.db")
    rid = tmp_path.name
    with run_view.P.conn() as c:
        c.executescript(run_view.P.SCHEMA)
        c.execute("INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
                  " VALUES('q','1','sourced',?,'2026-01-01','2026-01-01')",
                  (json.dumps({"run_id": rid, "sourcing": {"url": SUP["url"]}}),))
    _write_json(tmp_path / "candidates.json", {
        "run_id": rid, "candidates": [{"ozonId": "1", "title": "q"}]})
    _write_json(tmp_path / "sourcing.json", [{"ozonId": "1", "ok": True, "suppliers": [
        SUP, {**SUP, "url": "https://detail.1688.com/offer/7.html", "price": "1.9-2.5"}]}])
    card = _card(run_view.render_run(tmp_path), 1)
    assert card.count('type="radio"') == 1 and "报价不可解析" in card


def test_batch_survives_corrupt_metrics(tmp_path, monkeypatch):
    """P2：单品外层异常（损坏 metrics）不得杀队列线程致假 finished。"""
    monkeypatch.setattr(RS.P, "DB", tmp_path / "test.db")
    with RS.P.conn() as c:
        c.executescript(RS.P.SCHEMA)
        c.execute("INSERT INTO products(id,query,ozon_id,state,metrics_json,created_at,updated_at)"
                  " VALUES(1,'q','1','sourced','{bad','2026-01-01','2026-01-01')")
        c.execute("INSERT INTO products(id,query,ozon_id,state,metrics_json,created_at,updated_at)"
                  " VALUES(2,'q','2','sourced',?,'2026-01-01','2026-01-01')",
                  (json.dumps({'run_id': 'r1', **_verified_source()}),))
    order = []
    monkeypatch.setattr(RS.IQ, "imagine_product",
                        lambda pid: order.append(pid) or {"pid": pid})
    key = RS.SS.source_key(_verified_source())
    assert _post('/api/runs/r1/imagine-batch', {'item': f'2:{key}'}, 'imagine-batch')['code'] == 200
    handler = object.__new__(RS.Handler)
    handler.path = "/api/runs/r1/queue-status"
    got = {}
    handler._send = lambda data, ctype=None, code=200, **kw: got.update(data=data)
    for _ in range(40):
        handler.do_GET()
        j = json.loads(got["data"])
        if j["finished"]:
            break
        time.sleep(0.1)
    assert j["finished"] is True and order == [2]


def test_batch_button_disabled_when_no_eligible_products(tmp_path, monkeypatch):
    monkeypatch.setattr(run_view.P, "DB", tmp_path / "test.db")
    rid = tmp_path.name
    with run_view.P.conn() as c:
        c.executescript(run_view.P.SCHEMA)
        c.execute("INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
                  " VALUES('q','1','review_pending',?,'2026-01-01','2026-01-01')",
                  (json.dumps({"run_id": rid}),))
    _write_json(tmp_path / "candidates.json", {
        "run_id": rid, "candidates": [{"ozonId": "1", "title": "q"}]})
    _write_json(tmp_path / "sourcing.json", [{"ozonId": "1", "ok": True, "suppliers": []}])
    assert 'id="batch-btn" disabled' in run_view.render_run(tmp_path)


class _SourceControls(HTMLParser):
    def __init__(self, markup):
        super().__init__()
        self.radios, self.buttons, self.statuses = [], [], []
        self.progresses, self.progress_sections = [], []
        self.feed(markup)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == 'input' and attrs.get('type') == 'radio':
            self.radios.append(attrs)
        if tag == 'button':
            self.buttons.append(attrs)
        if attrs.get('role') == 'status':
            self.statuses.append(attrs)
        if tag == 'progress':
            self.progresses.append(attrs)
        if 'img-progress' in attrs.get('class', '').split():
            self.progress_sections.append(attrs)


def _research_page(tmp_path, monkeypatch, state='scored', search='succeeded', chosen=False):
    monkeypatch.setattr(run_view.P, 'DB', tmp_path / 'test.db')
    metrics = {'run_id': tmp_path.name, 'source_search': {'state': search, 'message': '本次图搜状态'}}
    if chosen:
        metrics['sourcing'] = {'url': SUP['url'], 'offer_id': '999'}
    with run_view.P.conn() as c:
        c.executescript(run_view.P.SCHEMA)
        c.execute('INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)'
                  ' VALUES(\'q\',\'1\',?,?,?,?)', (state, json.dumps(metrics), '2026-01-01', '2026-01-01'))
    _write_json(tmp_path / 'candidates.json', {'candidates': [{'ozonId': '1', 'title': '目标商品'}]})
    _write_json(tmp_path / 'sourcing.json', [{'ozonId': '1', 'ok': True, 'suppliers': [SUP]}])
    _write_json(tmp_path / 'source-selection.json', [{'ozonId': '1', 'status': 'awaiting_choice'}])
    markup = run_view.render_run(tmp_path)
    return _SourceControls(_card(markup, 1)), _SourceControls(markup)


def test_research_results_require_choice_before_batch_imaging(tmp_path, monkeypatch):
    card, page = _research_page(tmp_path, monkeypatch)
    assert len(card.radios) == 1 and 'checked' not in card.radios[0] and 'disabled' not in card.radios[0]
    assert any(b.get('id') == 'batch-btn' and 'disabled' in b for b in page.buttons)
    assert card.statuses


@pytest.mark.parametrize('search,disabled', [('running', True), ('failed', False), ('interrupted', False)])
def test_research_state_preserves_choice_and_guards_controls(tmp_path, monkeypatch, search, disabled):
    card, _ = _research_page(tmp_path, monkeypatch, 'sourced', search, chosen=True)
    assert len(card.radios) == 1 and 'checked' in card.radios[0]
    assert ('disabled' in card.radios[0]) is disabled
    retry = next(b for b in card.buttons if 'btn-research' in b.get('class', '').split())
    assert ('disabled' in retry) is disabled
    assert any('hidden' not in s for s in card.statuses)


def test_reselected_source_must_be_verified_before_joining_batch(tmp_path, monkeypatch):
    card, page = _research_page(tmp_path, monkeypatch, 'sourced', chosen=True)
    assert 'checked' in card.radios[0] and 'disabled' not in card.radios[0]
    assert any(b.get('id') == 'batch-btn' and 'disabled' in b for b in page.buttons)


@pytest.mark.parametrize('state', ['imaging', 'review_pending', 'listed'])
def test_downstream_products_cannot_research_or_change_source(tmp_path, monkeypatch, state):
    card, _ = _research_page(tmp_path, monkeypatch, state, chosen=True)
    assert not card.radios
    assert not any('btn-research' in b.get('class', '').split() for b in card.buttons)


@pytest.mark.parametrize('stage,completed,hidden', [
    ('queued', 0, True), ('content', 0, False), ('images', 4, False),
    ('completed', 9, False), ('failed', 9, False), ('interrupted', 2, False)])
def test_render_run_item_progress_visibility_and_counts(tmp_path, monkeypatch, stage, completed, hidden):
    """从真实落库计数渲染可访问的进度控件；未开始隐藏，失败和中断不冒充成功。"""
    monkeypatch.setattr(run_view.P, 'DB', tmp_path / 'test.db')
    rid = tmp_path.name
    prog = {'stage': stage, 'completed': completed, 'total': 9,
            'failed': 2 if stage == 'failed' else 0}
    running = stage in ('content', 'images')
    monkeypatch.setattr(run_view.IQ, '_IN_FLIGHT', {1} if running else set())
    state = ('review_pending' if stage == 'completed'
             else 'sourced' if stage == 'queued' else 'imaging')
    metrics = {'run_id': rid, 'sourcing': {'url': SUP2['url'], 'offer_id': '2'}}
    metrics['imaging_progress'] = prog
    if stage == 'failed':
        metrics['imaging_error'] = '套图部分失败'
    with run_view.P.conn() as c:
        c.executescript(run_view.P.SCHEMA)
        c.execute('INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)'
                  " VALUES('q','1',?,?,'2026-01-01','2026-01-01')",
                  (state, json.dumps(metrics)))
    _write_json(tmp_path / 'candidates.json',
                {'run_id': rid, 'candidates': [{'ozonId': '1', 'title': 'q'}]})
    _write_json(tmp_path / 'sourcing.json', [{'ozonId': '1', 'ok': True, 'suppliers': [SUP2]}])

    card = _card(run_view.render_run(tmp_path), 1)

    controls = _SourceControls(card)
    assert ('hidden' in controls.progress_sections[0]) is hidden
    assert len(controls.progresses) == 1
    assert controls.progresses[0]['max'] == ('6' if stage == 'queued' else '9')
    assert controls.progresses[0]['value'] == str(completed)
    assert controls.progresses[0].get('aria-label')
    if not hidden:
        assert f'{completed}/9' in card
        if stage == 'failed':
            assert '失败 2' in card
        if stage == 'completed':
            assert 'class="review-link" href="/review?pid=1"' in card  # 历史完成静态展示，可直接进审图


def test_render_run_queue_bar_has_native_batch_progress(tmp_path, monkeypatch):
    """顶部批量操作旁有原生 <progress>，初始隐藏（首次 tick 从本地接口恢复，不预编百分比）。"""
    monkeypatch.setattr(run_view.P, 'DB', tmp_path / 'test.db')
    with run_view.P.conn() as c:
        c.executescript(run_view.P.SCHEMA)
    _write_json(tmp_path / 'candidates.json',
                {'run_id': 'r1', 'candidates': [{'ozonId': '1', 'title': 'q'}]})

    html = run_view.render_run(tmp_path)

    controls = _SourceControls(html)
    progress = next(p for p in controls.progresses if p.get('id') == 'batch-progress')
    assert progress['max'] == '100' and progress['value'] == '0'
    assert 'hidden' in progress and progress.get('aria-label')
