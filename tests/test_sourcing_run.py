#!/usr/bin/env python3
"""品级 Run 的找货接线与 scored→sourced 推进契约。"""
import json
import sys
import threading
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import pipeline as P
import sourcing_agent as SA
import source_selection as SS
import sync_to_db as SYNC


def test_app_key_expired_is_an_actionable_auth_error(monkeypatch):
    monkeypatch.syspath_prepend(str(SA.SKILL.parent / "scripts"))
    import _http

    class Response:
        status_code = 400

        def json(self):
            return {"code": "AppKeyExpired", "message": "appKey expired"}

    monkeypatch.setattr(_http, "get_auth_headers", lambda *args: {"Authorization": "test"})
    monkeypatch.setattr(_http.requests, "post", lambda *args, **kwargs: Response())

    with pytest.raises(_http.AuthError, match="AppKey 已过期"):
        _http.api_post(_http.FIND_PRODUCT_API, {})


def test_1688_skill_search_starts_at_most_once_per_second(monkeypatch):
    sleeps = []
    times = iter([100.0, 100.2])
    monkeypatch.setattr(SA, "time", types.SimpleNamespace(
        monotonic=lambda: next(times), sleep=sleeps.append), raising=False)
    monkeypatch.setattr(SA, "_NEXT_1688_CALL", 0.0, raising=False)
    monkeypatch.setattr(SA.subprocess, "run", lambda *args, **kwargs: types.SimpleNamespace(
        stdout='{"success": true}', stderr=""))

    SA.run_skill(["image_search"])
    SA.run_skill(["image_search"])

    assert sleeps == [pytest.approx(0.8)]


def test_localize_reuses_downloaded_image(tmp_path, monkeypatch):
    downloads = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b"image"

    def fake_urlopen(request, timeout):
        downloads.append(request.full_url)
        return Response()

    monkeypatch.setattr(SA.urllib.request, "urlopen", fake_urlopen)
    url = "https://cdn.example.com/product.jpg"

    first = SA.localize(url, tmp_path)
    second = SA.localize(url, tmp_path)

    assert first == second
    assert downloads == [url]
    assert Path(first).read_bytes() == b"image"


def test_localize_retries_after_main_and_mirror_tls_failure(tmp_path, monkeypatch):
    attempts = []
    sleeps = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b"image"

    def fake_urlopen(request, timeout):
        attempts.append(request.full_url)
        if len(attempts) <= 2:
            raise SA.urllib.error.URLError("transient TLS EOF")
        return Response()

    monkeypatch.setattr(SA.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(SA.time, "sleep", sleeps.append)
    url = "https://ir.ozone.ru/s3/multimedia-1-c/wc300/product.jpg"

    local = SA.localize(url, tmp_path)

    assert Path(local).read_bytes() == b"image"
    assert attempts == [url, url.replace("ir.ozone.ru", "ir-20.ozone.ru"), url]
    assert sleeps == [0.5]


def test_run_mode_reads_and_writes_run_directory(tmp_path, monkeypatch):
    run_dir = tmp_path / "data/runs/r1"
    run_dir.mkdir(parents=True)
    tasks = [
        {"query": "同标题商品", "imageUrl": "https://img/1.jpg", "ozonId": "1"},
        {"query": "同标题商品", "imageUrl": "https://img/2.jpg", "ozonId": "2"},
    ]
    (run_dir / "sourcing-approved.json").write_text(json.dumps(tasks), encoding="utf-8")
    monkeypatch.setattr(SA, "DATA", tmp_path / "data")
    monkeypatch.setattr(SA, "search_trace", lambda image, tmp: {
        "ok": True, "suppliers": [{"title": "货源1"}], "raw_count": 1,
        "trace": {"request": {"image": image},
                  "response": {"success": True, "data": {"raw": 1}}},
    })
    monkeypatch.setattr(sys, "argv", ["sourcing_agent.py", "--run", "r1"])

    SA.main()

    report = json.loads((run_dir / "sourcing.json").read_text(encoding="utf-8"))
    assert [r["ozonId"] for r in report] == ["1", "2"]
    assert report[0]["suppliers"] == [{"title": "货源1"}]
    assert "trace" not in report[0]  # 原始响应只落轨迹文件，不膨胀 sourcing.json
    trace = json.loads((run_dir / "image-search-trace" / "1.json").read_text(encoding="utf-8"))
    assert trace["ozonId"] == "1"
    assert trace["response"] == {"success": True, "data": {"raw": 1}}


def test_run_processes_products_concurrently_in_isolated_tmp_dirs(tmp_path, monkeypatch):
    run_dir = tmp_path / "data/runs/r1"
    run_dir.mkdir(parents=True)
    tasks = [
        {"query": "商品1", "imageUrl": "https://img/1.jpg", "ozonId": "1"},
        {"query": "商品2", "imageUrl": "https://img/2.jpg", "ozonId": "2"},
    ]
    (run_dir / "sourcing-approved.json").write_text(json.dumps(tasks), encoding="utf-8")
    monkeypatch.setattr(SA, "DATA", tmp_path / "data")
    barrier = threading.Barrier(2)
    tmp_dirs = []

    def fake_search(image, tmp):
        tmp_dirs.append(tmp)
        barrier.wait(timeout=1)
        return {"ok": True, "suppliers": [], "raw_count": 0}

    monkeypatch.setattr(SA, "search_trace", fake_search)

    SA.run("r1")

    report = json.loads((run_dir / "sourcing.json").read_text(encoding="utf-8"))
    assert [r["ozonId"] for r in report] == ["1", "2"]
    assert len(set(tmp_dirs)) == 2


def test_run_text_mode_records_missing_query_cn(tmp_path, monkeypatch):
    run_dir = tmp_path / "data/runs/r1"
    run_dir.mkdir(parents=True)
    tasks = [{"query": "商品", "imageUrl": "https://img/1.jpg", "ozonId": "1"}]
    (run_dir / "sourcing-approved.json").write_text(json.dumps(tasks), encoding="utf-8")
    monkeypatch.setattr(SA, "DATA", tmp_path / "data")
    monkeypatch.setattr(SA, "search_text", lambda *a, **k: pytest.fail("缺 queryCn 不应调用搜索"))
    monkeypatch.setattr(sys, "argv", ["sourcing_agent.py", "--run", "r1", "--text", "关键词"])

    SA.main()

    report = json.loads((run_dir / "sourcing.json").read_text(encoding="utf-8"))
    assert report[0]["ok"] is False
    assert "queryCn" in report[0]["error"]


def test_run_mode_missing_tasks_file_has_clear_error(tmp_path, monkeypatch):
    monkeypatch.setattr(SA, "DATA", tmp_path / "data")
    monkeypatch.setattr(sys, "argv", ["sourcing_agent.py", "--run", "missing"])

    with pytest.raises(SystemExit, match="sourcing-approved.json"):
        SA.main()


def test_sync_run_missing_report_has_clear_error(tmp_path, monkeypatch):
    monkeypatch.setattr(SYNC, "DATA", tmp_path / "data")

    with pytest.raises(SystemExit, match="sourcing.json"):
        SYNC.sync_run("missing")


def test_sync_run_selects_lowest_offer_and_sku_and_advances_scored(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "DB", tmp_path / "test.db")
    monkeypatch.setattr(SYNC, "DATA", tmp_path / "data")
    with P.conn() as c:
        c.executescript(P.SCHEMA)
        c.execute(
            "INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
            " VALUES('商品1','1','scored',?, '2026-01-01','2026-01-01')",
            (json.dumps({"selection": {"price": 1000}, "run_id": "r1"}),))
    run_dir = tmp_path / "data/runs/r1"
    run_dir.mkdir(parents=True)
    (run_dir / "ozon-specs.json").write_text(
        json.dumps({"1": {"颜色": "红色"}}), encoding="utf-8")
    report = [{"ok": True, "ozonId": "1", "query": "Термометр", "suppliers": [
        {"title": "电子温度计", "price": 30, "quantityBegin": 1,
         "soldCount": 42, "similarity": 0.99,
         "url": "https://detail.1688.com/offer/top1.html",
         "imageUrl": "https://img/top1.jpg"},
        {"title": "电子温度计", "price": 12.5, "quantityBegin": 1,
         "soldCount": 7, "similarity": 0.9,
         "url": "https://detail.1688.com/offer/abc.html",
         "imageUrl": "https://img/1688.jpg"},
    ]}]
    (run_dir / "sourcing.json").write_text(json.dumps(report), encoding="utf-8")
    snapshots = {
        "abc": {
            "offer_id": "abc", "offer_url": "https://detail.1688.com/offer/abc.html",
            "fetched_at": "2026-11-15T10:00:00+00:00",
            "parser_version": "fixture-v1", "raw_content": "fixture",
            "status": "ok", "issues": [], "skus": [
                {"sku_id": "sku-2", "sku_specs": {"颜色": "红色"},
                 "purchase_price": 11, "package_weight_g": 250,
                 "package_dimensions_mm": {"length": 300, "width": 200, "height": 100}},
                {"sku_id": "sku-1", "sku_specs": {"颜色": "红色"},
                 "purchase_price": 10, "package_weight_g": 250,
                 "package_dimensions_mm": {"length": 300, "width": 200, "height": 100}},
            ],
        },
        "top1": {
            "offer_id": "top1", "offer_url": "https://detail.1688.com/offer/top1.html",
            "fetched_at": "2026-11-15T10:00:00+00:00",
            "parser_version": "fixture-v1", "raw_content": "fixture",
            "status": "ok", "issues": [], "skus": [
                {"sku_id": "sku-top", "sku_specs": {"颜色": "红色"},
                 "purchase_price": 30, "package_weight_g": 250,
                 "package_dimensions_mm": {"length": 300, "width": 200, "height": 100}},
            ],
        },
    }
    calls = []
    monkeypatch.setattr(
        SS.offer_detail, "load_offer_detail",
        lambda url: calls.append(url) or snapshots[url.rsplit("/", 1)[-1][:-5]])

    assert SYNC.sync_run("r1") == 1

    with P.conn() as c:
        row = c.execute("SELECT state,metrics_json FROM products WHERE ozon_id='1'").fetchone()
        event = c.execute("SELECT from_state,to_state FROM events").fetchone()
    metrics = json.loads(row["metrics_json"])
    selection = json.loads((run_dir / "source-selection.json").read_text(encoding="utf-8"))
    assert row["state"] == "sourced"
    assert metrics["selection"] == {"price": 1000}
    assert metrics["sourcing"] == {
        "price_cny": 10, "sold_count": 7, "offer_id": "abc", "sku_id": "sku-1",
        "image_url": "https://img/1688.jpg",
        "url": "https://detail.1688.com/offer/abc.html",
        "quantity_begin": 1, "matched_specs": {"颜色": "红色"},
        "sku_purchase_price_cny": 10,
    }
    assert selection[0]["ozonId"] == "1"
    assert selection[0]["status"] == "selected"
    assert selection[0]["issues"] == []
    assert selection[0]["offer_id"] == "abc"
    assert selection[0]["sku_id"] == "sku-1"
    assert selection[0]["offer_url"] == "https://detail.1688.com/offer/abc.html"
    assert selection[0]["detail_snapshot"] == snapshots["abc"]
    evidence = selection[0]["selection_evidence"]
    assert evidence["offer_unit_price_cny"] == 12.5
    assert evidence["quantity_begin"] == 1
    assert evidence["matched_specs"] == {"颜色": "红色"}
    assert evidence["selection_rule"] == SS.SELECTION_RULE
    assert evidence["sku_purchase_price_cny"] == 10
    assert evidence["minimum_unresolved"] is False
    assert evidence["raw_display_minimum"]["offer_id"] == "abc"
    assert calls == ["https://detail.1688.com/offer/abc.html",
                     "https://detail.1688.com/offer/top1.html"]
    assert dict(event) == {"from_state": "scored", "to_state": "sourced"}


def test_sync_run_bad_detail_keeps_need_confirm_and_scored(tmp_path, monkeypatch):
    """roadmap 2026-11-28：详情不可用不再用列表级锚点放行，保持 need_confirm 与人工复核。"""
    monkeypatch.setattr(P, "DB", tmp_path / "test.db")
    monkeypatch.setattr(SYNC, "DATA", tmp_path / "data")
    snapshot = {"offer_id": "abc", "status": "need_confirm", "issues": [], "skus": []}
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", lambda url: snapshot)
    with P.conn() as c:
        c.executescript(P.SCHEMA)
        c.execute(
            "INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
            " VALUES('商品1','1','scored',?, '2026-01-01','2026-01-01')",
            (json.dumps({"run_id": "r1"}),))
    run_dir = tmp_path / "data/runs/r1"
    run_dir.mkdir(parents=True)
    report = [{"ok": True, "ozonId": "1", "query": "Термометр", "suppliers": [{
        "title": "电子温度计", "price": 12.5, "quantityBegin": 1,
        "soldCount": 7, "similarity": 0.9, "sku_id": "sku-list",
        "url": "https://detail.1688.com/offer/abc.html",
        "imageUrl": "https://img/1688.jpg",
    }]}]
    (run_dir / "sourcing.json").write_text(json.dumps(report), encoding="utf-8")

    assert SYNC.sync_run("r1") == 0

    with P.conn() as c:
        row = c.execute("SELECT state,metrics_json FROM products WHERE ozon_id='1'").fetchone()
    selection = json.loads((run_dir / "source-selection.json").read_text(encoding="utf-8"))
    assert row["state"] == "scored"
    assert "sourcing" not in json.loads(row["metrics_json"])
    assert selection[0]["status"] == "need_confirm"
    assert selection[0]["issues"][0]["code"] == "same_sku_unconfirmed"
    assert selection[0]["selection_evidence"]["minimum_unresolved"] is True


def test_sync_run_all_different_keeps_scored_for_manual_review(tmp_path, monkeypatch):
    """全明确不同款不 dead：保留 scored，人工复核/重新找货入口仍在。"""
    monkeypatch.setattr(P, "DB", tmp_path / "test.db")
    monkeypatch.setattr(SYNC, "DATA", tmp_path / "data")
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: pytest.fail("类别冲突不应抓详情"))
    with P.conn() as c:
        c.executescript(P.SCHEMA)
        c.execute(
            "INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
            " VALUES('商品1','1','scored',?, '2026-01-01','2026-01-01')",
            (json.dumps({"run_id": "r1"}),))
    run_dir = tmp_path / "data/runs/r1"
    run_dir.mkdir(parents=True)
    report = [{"ok": True, "ozonId": "1", "query": "Термометр", "suppliers": [{
        "title": "机械式采暖温控器RTC70地暖温控器电采暖温控器含探头16A",
        "sku_title": "RTC70.26 电暖16A", "price": 19, "quantityBegin": 1,
        "similarity": 0.99, "url": "https://detail.1688.com/offer/abc.html",
    }]}]
    (run_dir / "sourcing.json").write_text(json.dumps(report), encoding="utf-8")

    assert SYNC.sync_run("r1") == 0

    with P.conn() as c:
        row = c.execute("SELECT state,death_reason FROM products WHERE ozon_id='1'").fetchone()
        events = c.execute("SELECT COUNT(*) n FROM events").fetchone()["n"]
    selection = json.loads((run_dir / "source-selection.json").read_text(encoding="utf-8"))
    assert row["state"] == "scored"
    assert row["death_reason"] is None
    assert events == 0
    assert selection[0]["status"] == "need_confirm"
    assert selection[0]["issues"][0]["code"] == "all_different"


def test_sync_run_reuses_immutable_selection_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "DB", tmp_path / "test.db")
    monkeypatch.setattr(SYNC, "DATA", tmp_path / "data")
    monkeypatch.setattr(SYNC.SS, "select_source",
                        lambda *args: pytest.fail("已有选源快照不应重新选源"))
    run_dir = tmp_path / "data/runs/r1"
    run_dir.mkdir(parents=True)
    (run_dir / "sourcing.json").write_text(json.dumps([{
        "ok": True, "ozonId": "1", "suppliers": [],
    }]), encoding="utf-8")
    existing = [{
        "ozonId": "1", "status": "need_confirm",
        "issues": [{"code": "missing_ozon_specs", "message": "首次运行保留"}],
    }]
    (run_dir / "source-selection.json").write_text(
        json.dumps(existing), encoding="utf-8")

    assert SYNC.sync_run("r1") == 0

    assert json.loads(
        (run_dir / "source-selection.json").read_text(encoding="utf-8")) == existing


def test_sync_run_rejects_selection_snapshot_offer_mismatch(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "DB", tmp_path / "test.db")
    monkeypatch.setattr(SYNC, "DATA", tmp_path / "data")
    run_dir = tmp_path / "data/runs/r1"
    run_dir.mkdir(parents=True)
    (run_dir / "sourcing.json").write_text(json.dumps([{
        "ok": True, "ozonId": "1", "suppliers": [{
            "url": "https://detail.1688.com/offer/abc.html",
        }],
    }]), encoding="utf-8")
    (run_dir / "source-selection.json").write_text(json.dumps([{
        "ozonId": "1", "status": "selected", "offer_id": "other", "sku_id": "sku-1",
        "offer_url": "https://detail.1688.com/offer/other.html",
    }]), encoding="utf-8")

    with pytest.raises(SystemExit, match="选源快照与找货结果不一致"):
        SYNC.sync_run("r1")


def test_sync_run_skips_no_source_and_non_scored(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "DB", tmp_path / "test.db")
    monkeypatch.setattr(SYNC, "DATA", tmp_path / "data")
    with P.conn() as c:
        c.executescript(P.SCHEMA)
        c.executemany(
            "INSERT INTO products(query,ozon_id,state,created_at,updated_at)"
            " VALUES(?,?,?,'2026-01-01','2026-01-01')",
            [("无货源", "1", "scored"), ("已推进", "2", "checked"),
             ("幂等", "3", "sourced")])
        c.executemany(
            "INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
            " VALUES(?,?,'scored',?,'2026-01-01','2026-01-01')",
            [("核验失败", "4", '{"run_id":"r2"}'), ("同款待复核", "5", '{"run_id":"r2"}')])
    run_dir = tmp_path / "data/runs/r2"
    run_dir.mkdir(parents=True)
    report = [
        {"ok": False, "ozonId": "1", "error": "gateway timeout", "suppliers": []},
        {"ok": True, "ozonId": "2", "suppliers": [{"price": 1}]},
        {"ok": True, "ozonId": "3", "suppliers": [{"price": 1}]},
        {"ok": False, "ozonId": "4", "status": "identity_error", "suppliers": []},
        {"ok": False, "ozonId": "5", "status": "no_source_review", "suppliers": []},
    ]
    (run_dir / "sourcing.json").write_text(json.dumps(report), encoding="utf-8")
    (run_dir / "ozon-specs.json").write_text(json.dumps({
        "2": {"颜色": "红色"}, "3": {"颜色": "红色"},
    }), encoding="utf-8")

    assert SYNC.sync_run("r2") == 0

    with P.conn() as c:
        states = c.execute("SELECT ozon_id,state FROM products ORDER BY ozon_id").fetchall()
        assert c.execute("SELECT COUNT(*) n FROM events").fetchone()["n"] == 0
    selection = json.loads((run_dir / "source-selection.json").read_text(encoding="utf-8"))
    assert [tuple(r) for r in states] == [
        ("1", "scored"), ("2", "checked"), ("3", "sourced"), ("4", "scored"), ("5", "scored"),
    ]
    assert [(s["ozonId"], s["status"]) for s in selection] == [
        ("1", "query_failed"), ("2", "no_source"), ("3", "no_source"),
        ("4", "need_confirm"), ("5", "need_confirm"),
    ]
    assert selection[0]["issues"] == [{
        "code": "sourcing_query_failed", "message": "gateway timeout",
    }]
    assert [s["issues"][0]["code"] for s in selection[3:]] == ["identity_error", "no_source_review"]


def test_sync_run_marks_low_similarity_dead(tmp_path, monkeypatch):
    """user-decided 2026-11-16：sim 全不达标 → dead + 死因，不进审图队列。"""
    monkeypatch.setattr(P, "DB", tmp_path / "test.db")
    monkeypatch.setattr(SYNC, "DATA", tmp_path / "data")
    with P.conn() as c:
        c.executescript(P.SCHEMA)
        c.execute(
            "INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
            " VALUES('商品1','1','scored',?, '2026-01-01','2026-01-01')",
            (json.dumps({"run_id": "r1"}),))
    run_dir = tmp_path / "data/runs/r1"
    run_dir.mkdir(parents=True)
    payload = json.dumps([{"ok": True, "ozonId": "1", "suppliers": [{
        "price": 12.5, "soldCount": 42, "similarity": 0.5, "quantityBegin": 1,
        "url": "https://detail.1688.com/offer/abc.html",
        "imageUrl": "https://img/1688.jpg",
    }]}])
    (run_dir / "sourcing.json").write_text(payload, encoding="utf-8")

    assert SYNC.sync_run("r1") == 0

    with P.conn() as c:
        row = c.execute("SELECT state,death_reason FROM products WHERE ozon_id='1'").fetchone()
        event = c.execute("SELECT from_state,to_state,note FROM events").fetchone()
    selection = json.loads((run_dir / "source-selection.json").read_text(encoding="utf-8"))
    assert row["state"] == "dead"
    assert row["death_reason"] == "图搜相似度不足"
    assert dict(event) == {"from_state": "scored", "to_state": "dead", "note": "图搜相似度不足"}
    assert selection[0]["issues"][0]["code"] == "similarity_below_threshold"


def test_sync_run_marks_bulk_moq_dead(tmp_path, monkeypatch):
    """派生边界 [agent-suggested 已确认]：sim 达标但全部起订>1 → dead。"""
    monkeypatch.setattr(P, "DB", tmp_path / "test.db")
    monkeypatch.setattr(SYNC, "DATA", tmp_path / "data")
    with P.conn() as c:
        c.executescript(P.SCHEMA)
        c.execute(
            "INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
            " VALUES('商品1','1','scored',?, '2026-01-01','2026-01-01')",
            (json.dumps({"run_id": "r1"}),))
    run_dir = tmp_path / "data/runs/r1"
    run_dir.mkdir(parents=True)
    payload = json.dumps([{"ok": True, "ozonId": "1", "suppliers": [{
        "price": 12.5, "similarity": 0.9, "quantityBegin": 100,
        "url": "https://detail.1688.com/offer/abc.html",
    }]}])
    (run_dir / "sourcing.json").write_text(payload, encoding="utf-8")

    assert SYNC.sync_run("r1") == 0

    with P.conn() as c:
        row = c.execute("SELECT state,death_reason FROM products WHERE ozon_id='1'").fetchone()
    assert row["state"] == "dead"
    assert row["death_reason"] == "无单件可拿货源"


def test_search_trace_keeps_full_raw_and_sorts_by_price(tmp_path, monkeypatch):
    """轨迹契约：全量原始响应保留；suppliers 不裁剪不滤销量，按价格升序。"""
    products = [
        {"title": "贵", "price": "30", "sold_count": 5, "similarity_score": 0.99,
         "detail_url": "https://detail.1688.com/offer/a.html", "quantity_begin": 1},
        {"title": "便宜低销量", "price": "10", "sold_count": 0, "similarity_score": 0.81,
         "detail_url": "https://detail.1688.com/offer/b.html", "quantity_begin": 1},
        {"title": "低相似", "price": "1", "sold_count": 999, "similarity_score": 0.3,
         "detail_url": "https://detail.1688.com/offer/c.html", "quantity_begin": 1},
    ]
    raw = {"success": True, "data": {"data": {"similar_products": products}}}
    calls = []
    monkeypatch.setattr(SA, "vl_describe", lambda image, tmp: {
        "ok": True, "description": "电子计价秤，厨房称重计数，最大量程30kg",
        "keyword": "电子秤"})
    def skill(args, timeout=60):
        if args == ["check_ak"]:
            return {"success": True, "data": {"ready": True}}
        calls.append(args)
        return raw
    monkeypatch.setattr(SA, "run_skill", skill)
    monkeypatch.setattr(SA, "localize", lambda image, tmp: image)

    r = SA.search_trace("https://img/x.jpg", tmp_path)

    assert r["ok"] is True and r["mode"] == "image" and r["raw_count"] == 3
    assert [s["url"] for s in r["suppliers"]] == [
        "https://detail.1688.com/offer/c.html",
        "https://detail.1688.com/offer/b.html",
        "https://detail.1688.com/offer/a.html"]
    assert r["trace"]["response"] == raw
    assert r["trace"]["request"]["image"] == "https://img/x.jpg"
    query = "电子秤 电子计价秤，厨房称重计数，最大量程30kg"
    assert calls[0][calls[0].index("-i") + 1] == "https://img/x.jpg"
    assert calls[0][calls[0].index("-q") + 1] == query
    assert r["trace"]["request"]["query"] == query
    assert r["vl_keyword"] == "电子秤"
    assert r["vl_description"] == "电子计价秤，厨房称重计数，最大量程30kg"


def test_search_trace_failure_keeps_raw_response(tmp_path, monkeypatch):
    raw = {"success": False, "markdown": "gateway timeout"}
    monkeypatch.setattr(SA, "vl_describe", lambda image, tmp: {
        "ok": True, "description": "电子计价秤", "keyword": "电子秤"})
    monkeypatch.setattr(SA, "run_skill", lambda args, timeout=60:
                        {"success": True, "data": {"ready": True}} if args == ["check_ak"] else raw)
    monkeypatch.setattr(SA, "localize", lambda image, tmp: image)

    r = SA.search_trace("https://img/x.jpg", tmp_path)

    assert r["ok"] is False
    assert r["trace"]["response"] == raw


@pytest.mark.parametrize("vl", [
    {"ok": False, "error": "模型超时"},
    {"ok": True, "description": "   ", "keyword": "电子秤"},
])
def test_search_trace_empty_vl_fails_without_image_search(tmp_path, monkeypatch, vl):
    """识别失败/空文本必须明确失败，不得降级纯图搜。"""
    monkeypatch.setattr(SA, "vl_describe", lambda image, tmp: vl)
    monkeypatch.setattr(SA, "run_skill", lambda args, timeout=60:
                        {"success": True, "data": {"ready": True}} if args == ["check_ak"]
                        else pytest.fail("识别失败/空文本不应调用图搜"))

    r = SA.search_trace("https://img/x.jpg", tmp_path)

    assert r["ok"] is False
    assert "VL 识别失败" in r["error"]
    assert r["trace"]["request"]["image"] == "https://img/x.jpg"


def test_sync_run_only_advances_products_from_same_run(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "DB", tmp_path / "test.db")
    monkeypatch.setattr(SYNC, "DATA", tmp_path / "data")
    monkeypatch.setattr(SYNC.SS, "select_source", lambda specs, offers, ozon_title="": {
        "status": "selected", "issues": [], "offer_id": "abc", "sku_id": "sku-1",
        "offer_url": "https://detail.1688.com/offer/abc.html",
        "selection_evidence": {
            "offer_unit_price_cny": 12.5, "quantity_begin": 1,
            "matched_specs": {"颜色": "红色"}, "sku_purchase_price_cny": 10,
        },
    })
    with P.conn() as c:
        c.executescript(P.SCHEMA)
        c.executemany(
            "INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
            " VALUES(?,'1','scored',?, '2026-01-01','2026-01-01')",
            [("当前 Run", json.dumps({"run_id": "r1"})),
             ("其他 Run", json.dumps({"run_id": "r2"}))])
    run_dir = tmp_path / "data/runs/r1"
    run_dir.mkdir(parents=True)
    report = [{"ok": True, "ozonId": "1", "suppliers": [{
        "price": 12.5, "soldCount": 42, "similarity": 0.9,
        "url": "https://detail.1688.com/offer/abc.html",
        "imageUrl": "https://img/1688.jpg",
    }]}]
    (run_dir / "sourcing.json").write_text(json.dumps(report), encoding="utf-8")

    assert SYNC.sync_run("r1") == 1

    with P.conn() as c:
        states = c.execute("SELECT query,state FROM products ORDER BY query").fetchall()
    assert [(r["query"], r["state"]) for r in states] == [
        ("其他 Run", "scored"), ("当前 Run", "sourced"),
    ]
