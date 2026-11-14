#!/usr/bin/env python3
"""品级 Run 的找货接线与 scored→sourced 推进契约。"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import pipeline as P
import sourcing_agent as SA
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


def test_sync_run_stores_supplier_and_advances_scored(tmp_path, monkeypatch):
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
    report = [{"ok": True, "ozonId": "1", "suppliers": [{
        "price": 12.5, "soldCount": 42, "identity_status": "passed",
        "url": "https://detail.1688.com/offer/abc.html",
        "imageUrl": "https://img/1688.jpg",
    }]}]
    (run_dir / "sourcing.json").write_text(json.dumps(report), encoding="utf-8")

    assert SYNC.sync_run("r1") == 1

    with P.conn() as c:
        row = c.execute("SELECT state,metrics_json FROM products WHERE ozon_id='1'").fetchone()
        event = c.execute("SELECT from_state,to_state FROM events").fetchone()
    metrics = json.loads(row["metrics_json"])
    assert row["state"] == "sourced"
    assert metrics["selection"] == {"price": 1000}
    assert metrics["sourcing"] == {
        "price_cny": 12.5, "sold_count": 42, "offer_id": "abc",
        "image_url": "https://img/1688.jpg",
        "url": "https://detail.1688.com/offer/abc.html",
    }
    assert dict(event) == {"from_state": "scored", "to_state": "sourced"}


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
        {"ok": False, "ozonId": "1", "suppliers": []},
        {"ok": True, "ozonId": "2", "suppliers": [{"price": 1}]},
        {"ok": True, "ozonId": "3", "suppliers": [{"price": 1}]},
    ]
    (run_dir / "sourcing.json").write_text(json.dumps(report), encoding="utf-8")

    assert SYNC.sync_run("r2") == 0

    with P.conn() as c:
        states = c.execute("SELECT ozon_id,state FROM products ORDER BY ozon_id").fetchall()
        assert c.execute("SELECT COUNT(*) n FROM events").fetchone()["n"] == 0
    assert [tuple(r) for r in states] == [("1", "scored"), ("2", "checked"), ("3", "sourced")]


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

    assert SYNC.sync_run("r1") == 0

    with P.conn() as c:
        state = c.execute("SELECT state FROM products WHERE ozon_id='1'").fetchone()["state"]
    assert state == "scored"


def test_sync_run_only_advances_products_from_same_run(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "DB", tmp_path / "test.db")
    monkeypatch.setattr(SYNC, "DATA", tmp_path / "data")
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
