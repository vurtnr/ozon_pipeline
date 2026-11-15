#!/usr/bin/env python3
"""品级 Run 的找货接线与 scored→sourced 推进契约。"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import pipeline as P
import sourcing_agent as SA
import source_selection as SS
import sync_to_db as SYNC


def test_run_mode_reads_and_writes_run_directory(tmp_path, monkeypatch):
    run_dir = tmp_path / "data/runs/r1"
    run_dir.mkdir(parents=True)
    tasks = [
        {"query": "同标题商品", "imageUrl": "https://img/1.jpg", "ozonId": "1"},
        {"query": "同标题商品", "imageUrl": "https://img/2.jpg", "ozonId": "2"},
    ]
    (run_dir / "sourcing-approved.json").write_text(json.dumps(tasks), encoding="utf-8")
    monkeypatch.setattr(SA, "DATA", tmp_path / "data")
    monkeypatch.setattr(SA, "search_vl", lambda image, tmp, ozon_title="": {
        "ok": True, "suppliers": [{"title": "货源1"}], "raw_count": 1,
    })
    monkeypatch.setattr(sys, "argv", ["sourcing_agent.py", "--run", "r1"])

    SA.main()

    report = json.loads((run_dir / "sourcing.json").read_text(encoding="utf-8"))
    assert [r["ozonId"] for r in report] == ["1", "2"]
    assert report[0]["suppliers"] == [{"title": "货源1"}]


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
    report = [{"ok": True, "ozonId": "1", "suppliers": [
        {"price": 30, "quantityBegin": 1, "soldCount": 42,
         "identity_status": "passed",
         "url": "https://detail.1688.com/offer/top1.html",
         "imageUrl": "https://img/top1.jpg"},
        {"price": 12.5, "quantityBegin": 2, "soldCount": 7,
         "identity_status": "passed",
         "url": "https://detail.1688.com/offer/abc.html",
         "imageUrl": "https://img/1688.jpg"},
    ]}]
    (run_dir / "sourcing.json").write_text(json.dumps(report), encoding="utf-8")
    snapshot = {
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
    }
    calls = []
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: calls.append(url) or snapshot)

    assert SYNC.sync_run("r1") == 1

    with P.conn() as c:
        row = c.execute("SELECT state,metrics_json FROM products WHERE ozon_id='1'").fetchone()
        event = c.execute("SELECT from_state,to_state FROM events").fetchone()
    metrics = json.loads(row["metrics_json"])
    selection = json.loads((run_dir / "source-selection.json").read_text(encoding="utf-8"))
    assert row["state"] == "sourced"
    assert metrics["selection"] == {"price": 1000}
    assert metrics["sourcing"] == {
        "price_cny": 12.5, "sold_count": 7, "offer_id": "abc", "sku_id": "sku-1",
        "image_url": "https://img/1688.jpg",
        "url": "https://detail.1688.com/offer/abc.html",
        "quantity_begin": 2, "matched_specs": {"颜色": "红色"},
        "sku_purchase_price_cny": 10,
    }
    assert selection == [{
        "ozonId": "1", "status": "selected", "issues": [],
        "offer_id": "abc", "sku_id": "sku-1",
        "offer_url": "https://detail.1688.com/offer/abc.html",
        "detail_snapshot": snapshot,
        "selection_evidence": {
            "offer_unit_price_cny": 12.5, "quantity_begin": 2,
            "matched_specs": {"颜色": "红色"}, "sku_purchase_price_cny": 10,
        },
    }]
    assert calls == ["https://detail.1688.com/offer/abc.html"]
    assert dict(event) == {"from_state": "scored", "to_state": "sourced"}


def test_sync_run_missing_specs_records_need_confirm_without_detail(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "DB", tmp_path / "test.db")
    monkeypatch.setattr(SYNC, "DATA", tmp_path / "data")
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: pytest.fail("缺规格不应抓取详情"))
    with P.conn() as c:
        c.executescript(P.SCHEMA)
        c.execute(
            "INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
            " VALUES('商品1','1','scored',?, '2026-01-01','2026-01-01')",
            (json.dumps({"run_id": "r1"}),))
    run_dir = tmp_path / "data/runs/r1"
    run_dir.mkdir(parents=True)
    report = [{"ok": True, "ozonId": "1", "suppliers": [{
        "price": 12.5, "quantityBegin": 1, "identity_status": "passed",
        "url": "https://detail.1688.com/offer/abc.html",
    }]}]
    (run_dir / "sourcing.json").write_text(json.dumps(report), encoding="utf-8")

    assert SYNC.sync_run("r1") == 0

    with P.conn() as c:
        state = c.execute(
            "SELECT state FROM products WHERE ozon_id='1'").fetchone()["state"]
    selection = json.loads((run_dir / "source-selection.json").read_text(encoding="utf-8"))
    assert state == "scored"
    assert selection == [{
        "ozonId": "1", "status": "need_confirm",
        "issues": [{"code": "missing_ozon_specs", "message": "缺少明确的 Ozon 规格"}],
    }]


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
    run_dir = tmp_path / "data/runs/r2"
    run_dir.mkdir(parents=True)
    report = [
        {"ok": False, "ozonId": "1", "error": "gateway timeout", "suppliers": []},
        {"ok": True, "ozonId": "2", "suppliers": [{"price": 1}]},
        {"ok": True, "ozonId": "3", "suppliers": [{"price": 1}]},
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
    assert [tuple(r) for r in states] == [("1", "scored"), ("2", "checked"), ("3", "sourced")]
    assert [(s["ozonId"], s["status"]) for s in selection] == [
        ("1", "query_failed"), ("2", "need_confirm"), ("3", "need_confirm"),
    ]
    assert selection[0]["issues"] == [{
        "code": "sourcing_query_failed", "message": "gateway timeout",
    }]


def test_sync_run_skips_supplier_without_passed_identity(tmp_path, monkeypatch):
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
        "price": 12.5, "soldCount": 42,
        "url": "https://detail.1688.com/offer/abc.html",
        "imageUrl": "https://img/1688.jpg",
    }]}])
    (run_dir / "sourcing.json").write_text(payload, encoding="utf-8")
    (run_dir / "ozon-specs.json").write_text(
        json.dumps({"1": {"颜色": "红色"}}), encoding="utf-8")

    assert SYNC.sync_run("r1") == 0

    with P.conn() as c:
        state = c.execute("SELECT state FROM products WHERE ozon_id='1'").fetchone()["state"]
    selection = json.loads((run_dir / "source-selection.json").read_text(encoding="utf-8"))
    assert state == "scored"
    assert selection[0]["status"] == "need_confirm"
    assert selection[0]["issues"][0]["code"] == "no_identity_passed"


def test_sync_run_only_advances_products_from_same_run(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "DB", tmp_path / "test.db")
    monkeypatch.setattr(SYNC, "DATA", tmp_path / "data")
    monkeypatch.setattr(SYNC.SS, "select_source", lambda specs, offers: {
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
        "price": 12.5, "soldCount": 42, "identity_status": "passed",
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
