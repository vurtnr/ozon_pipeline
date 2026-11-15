#!/usr/bin/env python3
"""中文选品页与启动/状态 HTTP 接口契约。"""
import io
import json
import sys
import urllib.parse
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import review_server as RS


def _handler(method, path, body=b""):
    handler = object.__new__(RS.Handler)
    handler.path = path
    handler.headers = {"Content-Length": str(len(body))}
    handler.rfile = io.BytesIO(body)
    sent = {}
    handler._send = lambda data, ctype="text/html", code=200, **kwargs: sent.update(
        data=data, code=code, **kwargs)
    handler._redirect = lambda url: sent.update(redirect=url, code=303)
    return handler, sent


def test_default_selection_page_has_simple_chinese_form(monkeypatch):
    monkeypatch.setattr(RS.SR, "active_selection", lambda: None)
    monkeypatch.setattr(RS.SI, "category_options", lambda: ["家用电器", "家具"])
    monkeypatch.setattr(RS, "page", lambda title, tab, body: body.encode())
    handler, sent = _handler("GET", "/select")

    handler.do_GET()

    html = sent["data"].decode()
    assert sent["code"] == 200
    assert "Ozon 选品助手" in html
    assert "选择类目，其他条件已为你填好" in html
    assert '<label for="category">类目</label>' in html
    assert "家用电器" in html and "家具" in html
    assert 'name="price_min_cny" value="25"' in html
    assert 'name="price_max_cny" value="400"' in html
    assert 'name="weight_max_g" value="500"' in html
    assert 'name="candidate_count" value="20"' in html
    assert "开始选品" in html
    for technical in ("need_confirm", "rank_version", "parser_version", "RUB", "categoryId"):
        assert technical not in html


def test_start_and_status_routes_return_chinese_progress(monkeypatch):
    forms = []
    monkeypatch.setattr(RS.SR, "start_selection", lambda form: forms.append(form) or {
        "run_id": "run-demo", "message": "选品任务已启动"})
    body = urllib.parse.urlencode({"category": "家用电器", "candidate_count": "20"}).encode()
    handler, sent = _handler("POST", "/api/selection-runs", body)

    handler.do_POST()

    assert sent["code"] == 200
    assert forms == [{"category": "家用电器", "candidate_count": "20"}]
    assert json.loads(sent["data"])["run_id"] == "run-demo"

    monkeypatch.setattr(RS.SR, "get_selection_status", lambda run_id: {
        "run_id": run_id, "state": "running", "message": "正在匹配货源"})
    handler, sent = _handler("GET", "/api/selection-runs/run-demo")
    handler.do_GET()
    assert sent["code"] == 200
    assert json.loads(sent["data"])["message"] == "正在匹配货源"


def test_start_route_maps_user_errors_without_internal_detail(monkeypatch):
    monkeypatch.setattr(RS.SR, "start_selection",
                        lambda form: (_ for _ in ()).throw(
                            RS.SI.ExchangeRateUnavailable("汇率暂不可用，请稍后重试")))
    body = urllib.parse.urlencode({"category": "家用电器"}).encode()
    handler, sent = _handler("POST", "/api/selection-runs", body)

    handler.do_POST()

    assert sent["code"] == 503
    payload = json.loads(sent["data"])
    assert payload == {"ok": False, "message": "汇率暂不可用，请稍后重试"}


def test_retry_route_resumes_same_selection(monkeypatch):
    calls = []
    monkeypatch.setattr(RS.SR, "retry_selection", lambda run_id: calls.append(run_id) or {
        "run_id": run_id, "message": "正在重新尝试"})
    handler, sent = _handler("POST", "/api/selection-runs/run-demo/retry")

    handler.do_POST()

    assert sent["code"] == 200
    assert calls == ["run-demo"]
    assert json.loads(sent["data"])["message"] == "正在重新尝试"


def test_selection_chrome_contains_no_review_or_internal_terms(tmp_path, monkeypatch):
    monkeypatch.setattr(RS.P, "DB", tmp_path / "test.db")
    with RS.P.conn() as c:
        c.executescript(RS.P.SCHEMA)
    monkeypatch.setattr(RS.SR, "active_selection", lambda: None)
    monkeypatch.setattr(RS.SI, "category_options", lambda: ["家用电器"])
    handler, sent = _handler("GET", "/select")

    handler.do_GET()

    html = sent["data"].decode()
    assert "Ozon 运营助手" in html
    for technical in ("review_mode", "sample", "winning", "full 全检"):
        assert technical not in html
