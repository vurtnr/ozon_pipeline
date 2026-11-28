#!/usr/bin/env python3
"""选品阶段进度、历史结果与用户可读日志契约。"""
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import review_server as RS
import selection_runner as SR
import selection_view as SV


def _handler(path):
    handler = object.__new__(RS.Handler)
    handler.path = path
    sent = {}
    handler._send = lambda data, code=200, **kwargs: sent.update(
        data=data, code=code, **kwargs)
    return handler, sent


def test_status_timeline_history_and_sourcing_errors_are_safe(tmp_path, monkeypatch):
    monkeypatch.setattr(SR, "DATA", tmp_path / "data")
    run_dir = tmp_path / "data/runs/r1"
    run_dir.mkdir(parents=True)
    SR._write_status(run_dir, "running", "正在分析商品")
    SR._write_status(run_dir, "running", "正在匹配货源", "SECRET")
    SR._write_status(run_dir, "succeeded", "选品完成")
    (run_dir / "candidates.json").write_text('{"candidates": []}', encoding="utf-8")
    (run_dir / "sourcing.json").write_text(json.dumps([
        {"ozonId": "1", "query": "商品1", "ok": False,
         "error": "混合图搜失败: 1688 AppKey 已过期，请重新配置"},
        {"ozonId": "2", "query": "商品2", "ok": False,
         "error": "authorization_header=SECRET"},
    ]), encoding="utf-8")

    history = SR.list_selections()
    log = SR.selection_log("r1")
    rendered = SV.render_log(log)

    assert history == [{
        "run_id": "r1", "state": "sourcing_failed", "message": "找货失败（2/2 个商品）",
        "updated_at": history[0]["updated_at"], "has_result": True,
    }]
    assert [event["message"] for event in log["events"]] == [
        "正在分析商品", "正在匹配货源", "选品完成"]
    assert log["failures"] == [
        {"ozonId": "1", "query": "商品1", "message": "1688 AppKey 已过期，请重新配置"},
        {"ozonId": "2", "query": "商品2", "message": "找货查询失败，请稍后重试"},
    ]
    assert "SECRET" not in rendered and "authorization_header" not in rendered
    assert "SECRET" not in (run_dir / "selection-log.jsonl").read_text(encoding="utf-8")
    assert "商品1" in rendered and "AppKey 已过期" in rendered


def test_legacy_run_without_log_falls_back_to_public_status(tmp_path, monkeypatch):
    monkeypatch.setattr(SR, "DATA", tmp_path / "data")
    run_dir = tmp_path / "data/runs/legacy"
    run_dir.mkdir(parents=True)
    (run_dir / "selection-status.json").write_text(json.dumps({
        "run_id": "legacy", "state": "failed", "message": "选品暂时未完成",
        "updated_at": "2026-11-15T17:35:21", "error_detail": "SECRET",
    }), encoding="utf-8")

    log = SR.selection_log("legacy")

    assert log["events"] == [{
        "run_id": "legacy", "state": "failed", "message": "选品暂时未完成",
        "updated_at": "2026-11-15T17:35:21",
    }]
    assert "SECRET" not in json.dumps(log)


def test_history_and_log_routes_link_existing_results(monkeypatch):
    monkeypatch.setattr(RS.SR, "list_selections", lambda: [{
        "run_id": "r1", "state": "succeeded", "message": "选品完成",
        "updated_at": "2026-11-15T17:35:21", "has_result": True,
    }])
    monkeypatch.setattr(RS.SR, "selection_log", lambda run_id: {
        "run_id": run_id, "status": {"state": "succeeded", "message": "选品完成"},
        "events": [{"updated_at": "2026-11-15T17:35:21", "message": "选品完成"}],
        "failures": [], "has_result": True,
    })
    monkeypatch.setattr(RS, "page", lambda title, tab, body: body.encode())

    history_handler, history = _handler("/runs")
    history_handler.do_GET()
    log_handler, log = _handler("/runs/r1/log")
    log_handler.do_GET()

    history_html = history["data"].decode()
    assert history["code"] == 200
    assert 'href="/run/r1"' in history_html
    assert 'href="/runs/r1/log"' in history_html
    assert "选品完成" in log["data"].decode()
    assert 'href="/run/r1"' in log["data"].decode()


def test_review_navigation_links_back_to_selection_history(tmp_path, monkeypatch):
    monkeypatch.setattr(RS.P, "DB", tmp_path / "test.db")
    with RS.P.conn() as connection:
        connection.executescript(RS.P.SCHEMA)

    html = RS.page("图审", "review", "").decode()

    assert 'href="/runs"' in html and "选品记录" in html
