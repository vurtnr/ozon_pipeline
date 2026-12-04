#!/usr/bin/env python3
"""中文选品页与启动/状态 HTTP 接口契约。"""
import io
import json
import sys
import time
import urllib.parse
from pathlib import Path
from threading import Event
from types import SimpleNamespace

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
    monkeypatch.setattr(RS, "page", lambda title, tab, body: body.encode())
    handler, sent = _handler("GET", "/select")

    handler.do_GET()

    html = sent["data"].decode()
    assert sent["code"] == 200
    assert "Ozon 选品助手" in html
    assert "由你挑选商品" in html
    assert '<label for="category">类目</label>' not in html
    assert 'name="category"' not in html
    assert 'name="price_min_cny" value="25"' in html
    assert 'name="price_max_cny" value="400"' in html
    assert 'name="weight_max_g" value="500"' in html
    assert ('name="candidate_count" value="20" type="number" '
            'min="1" max="100" step="1"') in html
    assert "榜单条数" in html
    assert 'name="gross_margin_min"' in html
    assert 'name="return_rate_max"' in html
    assert 'name="listing_months"' in html and 'value="3"' in html
    assert 'name="sales_growth_min"' in html
    assert 'name="sales_growth_max"' in html
    assert 'name="seller_type"' in html and "跨境卖家" in html
    assert 'name="fulfillment"' in html and "RFBS" in html
    assert "留空不限" in html
    assert "开始选品" in html
    assert 'location.href = "/selection/"' in html  # 启动后跳转榜单页
    assert 'id="hot-body"' not in html  # 榜单不在表单页渲染
    for technical in ("need_confirm", "rank_version", "parser_version", "RUB", "categoryId"):
        assert technical not in html


def test_setup_route_tests_bailian_before_selection(monkeypatch):
    handler, sent = _handler("GET", "/setup")
    handler.do_GET()
    assert sent["code"] == 200
    assert "正在测试 API Key" in sent["data"].decode()
    assert 'location.replace("/select")' in sent["data"].decode()

    monkeypatch.setattr(RS.SETUP, "test_bailian_connection",
                        lambda: {"ok": True, "model": "qwen-plus"})
    handler, sent = _handler("POST", "/api/setup/test")
    handler.do_POST()
    assert sent["code"] == 200
    assert json.loads(sent["data"]) == {"ok": True, "model": "qwen-plus"}

    calls = []
    monkeypatch.setattr(RS.SETUP, "save_bailian_key", calls.append)
    handler, sent = _handler("POST", "/api/setup/configure",
                             urllib.parse.urlencode({"api_key": "test-key"}).encode())
    handler.do_POST()
    assert sent["code"] == 200
    assert calls == ["test-key"]


def test_desktop_setup_gates_selection_and_recognizes_legacy_1688(monkeypatch):
    monkeypatch.setattr(RS, "DESKTOP", True)
    monkeypatch.setattr(RS, "DESKTOP_CONNECTED", Event())
    saved = {"bailian": True, "seerfar": True, "oss": True, "ali1688": False}
    monkeypatch.setattr(RS.SETUP, "integration_status", lambda _: saved.copy())
    monkeypatch.setattr(RS.SETUP, "configured_fields", lambda: set())
    monkeypatch.setattr(RS.AUTH1688, "legacy_ak_configured", lambda: False)
    tested = []
    initialized = []
    monkeypatch.setattr(RS.SETUP, "test_bailian_connection", lambda: tested.append(True))
    monkeypatch.setattr(RS.P, "cmd_init", lambda: initialized.append(True))

    def post(action="enter", *, origin="http://127.0.0.1:50200", body=b""):
        handler, sent = _handler("POST", RS.CONNECTIONS_PATH + "/" + action, body)
        handler.server = SimpleNamespace(server_port=50200)
        handler.headers.update({"Host": "127.0.0.1:50200", "Origin": origin,
                                "X-Review-Action": "configure-connections"})
        handler.do_POST()
        return sent["code"]

    handler, sent = _handler("GET", "/select")
    handler.do_GET()
    assert sent["redirect"] == "/setup"
    assert post(origin="https://example.org") == 403
    assert post("save", body=b"ALI_1688_AK=manual-not-allowed") == 400
    assert post() == 409
    assert not tested and not initialized
    monkeypatch.setattr(RS.AUTH1688, "legacy_ak_configured", lambda: True)
    assert post() == 200
    assert tested == initialized == [True]
    assert RS.DESKTOP_CONNECTED.is_set()


def test_desktop_seller_settings_persist_and_apply_to_new_requests(tmp_path, monkeypatch):
    monkeypatch.setattr(RS, "DESKTOP", True)
    monkeypatch.setattr(RS.SETUP, "ROOT", tmp_path)
    monkeypatch.setattr(RS.P, "DB", tmp_path / "data/pipeline.db")
    monkeypatch.setattr(RS.OC, "CACHE", tmp_path / "attrs")
    monkeypatch.setattr(RS.AUTH1688, "legacy_ak_configured", lambda: False)
    for key in ("OZON_CLIENT_ID", "OZON_API_KEY"):
        monkeypatch.setenv(key, "")

    handler, sent = _handler("GET", "/setup")
    handler.do_GET()
    assert b'name="OZON_CLIENT_ID"' in sent["data"] and b'name="OZON_API_KEY"' in sent["data"]

    def save(**fields):
        body = urllib.parse.urlencode(fields).encode()
        handler, sent = _handler("POST", RS.CONNECTIONS_PATH + "/save", body)
        handler.server = SimpleNamespace(server_port=50200)
        handler.headers.update({"Host": "127.0.0.1:50200", "X-Review-Action": "configure-connections"})
        handler.do_POST()
        return sent["code"], json.loads(sent["data"])

    assert save(OZON_CLIENT_ID="123")[0] == 400
    assert not (tmp_path / ".env").exists()
    code, status = save(OZON_CLIENT_ID="123", OZON_API_KEY="fixture-seller-key")
    assert code == 200 and status["integrations"]["ozon"] is True
    assert "fixture-seller-key" not in json.dumps(status)
    assert "OZON_API_KEY=fixture-seller-key\n" in (tmp_path / ".env").read_text()

    seen = []

    def seller_api(request, timeout):
        seen.append((request.get_header("Client-id"), request.get_header("Api-key")))
        return io.BytesIO(b'{"result":[{"id":4191,"name":"Title"}]}')

    monkeypatch.setattr(RS.OC.urllib.request, "urlopen", seller_api)
    with RS.SETUP.config.operation():
        assert save(OZON_CLIENT_ID="456", OZON_API_KEY="replacement-key")[0] == 200
        assert RS.OC.get_attributes(1, 2, refresh=True)[0]["id"] == 4191
    assert RS.OC.get_attributes(1, 2, refresh=True)[0]["id"] == 4191
    assert seen == [("123", "fixture-seller-key")] * 2 + [("456", "replacement-key")] * 2



def test_seerfar_key_unblocks_existing_failed_run(tmp_path, monkeypatch):
    sf = RS.SR.SF
    monkeypatch.setattr(sf, "SEERFAR_API_KEY", "")
    monkeypatch.setenv("SEERFAR_API_KEY", "")
    monkeypatch.setattr(RS.SETUP, "ROOT", tmp_path)
    monkeypatch.setattr(RS.SR, "DATA", tmp_path / "data")
    env = tmp_path / ".env"
    env.write_text("BAILIAN_API_KEY=fixture-bailian\n", encoding="utf-8")
    run = RS.SR.DATA / "runs" / "run-missing-key"
    run.mkdir(parents=True)
    (run / "selection-status.json").write_text(json.dumps({
        "run_id": run.name, "state": "failed",
        "message": "选品服务未配置，请补齐 SEERFAR_API_KEY 并重启服务",
        "error_detail": "未配置 SEERFAR_API_KEY，暂不能使用 Seerfar；请补齐配置并重启服务",
    }), encoding="utf-8")

    def status():
        handler, sent = _handler("GET", f"/api/selection-runs/{run.name}")
        handler.do_GET()
        return json.loads(sent["data"])

    assert status().get("needs_seerfar_key") is True
    body = urllib.parse.urlencode({"api_key": "fixture-seerfar"}).encode()
    handler, sent = _handler("POST", "/api/setup/seerfar", body)
    handler.do_POST()
    assert sent["code"] == 403
    assert "SEERFAR_API_KEY" not in env.read_text()
    handler, sent = _handler("POST", "/api/setup/seerfar", body)
    handler.headers["X-Review-Action"] = "configure-seerfar"
    handler.do_POST()
    assert sent["code"] == 200 and json.loads(sent["data"]) == {"ok": True}
    assert env.read_text() == "BAILIAN_API_KEY=fixture-bailian\nSEERFAR_API_KEY=fixture-seerfar\n"
    assert env.stat().st_mode & 0o777 == 0o600
    assert status().get("needs_seerfar_key") is False

    def opener(request, timeout):
        assert request.get_header("Authorization") == "Bearer fixture-seerfar"
        return io.BytesIO(b'{"code":200,"data":{}}')

    monkeypatch.setattr(sf.urllib.request, "urlopen", opener)
    assert sf.quota() == {}



def test_start_and_status_routes_return_chinese_progress(monkeypatch):
    forms = []
    monkeypatch.setattr(RS.SR, "start_selection", lambda form: forms.append(form) or {
        "run_id": "run-demo", "message": "选品任务已启动"})
    body = urllib.parse.urlencode({"candidate_count": "20"}).encode()
    handler, sent = _handler("POST", "/api/selection-runs", body)

    handler.do_POST()

    assert sent["code"] == 200
    assert forms == [{"candidate_count": "20"}]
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
    body = urllib.parse.urlencode({"candidate_count": "20"}).encode()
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
    handler, sent = _handler("GET", "/select")

    handler.do_GET()

    html = sent["data"].decode()
    assert "Ozon 运营助手" in html
    for technical in ("review_mode", "sample", "winning", "full 全检"):
        assert technical not in html


def test_editor_data_has_no_seerfar_specs_reference(tmp_path, monkeypatch):
    """变体接口已删（user-decided 2026-11-16）：规格参考展示不再存在，规格纯人工。"""
    monkeypatch.setattr(RS.P, "DB", tmp_path / "test.db")
    monkeypatch.setattr(RS, "ROOT", tmp_path)
    monkeypatch.setattr(RS.OC, "get_attributes", lambda *a: [])
    with RS.P.conn() as c:
        c.executescript(RS.P.SCHEMA)
        pid = c.execute(
            "INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
            " VALUES('商品1','1','review_pending',?, '2026-01-01','2026-01-01')",
            (json.dumps({"run_id": "r1"}),)).lastrowid

    assert "specs_ref" not in RS.editor_data(pid)


def test_candidates_route_returns_hot_list(monkeypatch):
    provided = "https://www.ozon.ru/product/termometr-2/?tab=reviews"
    monkeypatch.setattr(RS.SR, "selection_candidates", lambda run_id: [
        {"ozonId": "1", "title": "商品1"},
        {"ozonId": "2", "title": "商品2", "productUrl": provided},
        {"ozonId": "unknown", "title": "商品3", "productUrl": "javascript:alert(1)"},
    ])
    handler, sent = _handler("GET", "/api/selection-runs/r1/candidates")

    handler.do_GET()

    payload = json.loads(sent["data"])
    assert sent["code"] == 200
    assert [item["productUrl"] for item in payload["candidates"]] == [
        "https://www.ozon.ru/product/1/", provided, "",
    ]


@pytest.mark.parametrize("candidate_count", [3, 100])
def test_desktop_selection_pages_without_hidden_filters_and_keeps_revenue_order(
        tmp_path, monkeypatch, candidate_count):
    connected = Event()
    connected.set()
    monkeypatch.setattr(RS, "DESKTOP", True)
    monkeypatch.setattr(RS, "DESKTOP_CONNECTED", connected)
    monkeypatch.setattr(RS.SR, "DATA", tmp_path / "data")
    monkeypatch.setattr(RS.SR.SFP, "ROOT", tmp_path)
    monkeypatch.setattr(RS.P, "DB", tmp_path / "data/pipeline.db")
    monkeypatch.setattr(RS.SI, "fetch_cny_rub_rate", lambda: {"cny_to_rub": 10, "timestamp": 0})
    RS.P.cmd_init()
    with RS.P.conn() as db:
        db.execute("INSERT INTO products(query,ozon_id,state,created_at,updated_at)"
                   " VALUES('已在库','11','listed','2026-01-01','2026-01-01')")

    def record(sku, revenue, **fields):
        return {"sku": sku, "title": f"竞品 {sku}", "price": 800, "weight": 200,
                "revenue": revenue, "upDays": 5, "reviewCount": 0, **fields}

    category = {"cnTitlePath": "服装 > 配件", "category": {"crossBorderSellable": False}}
    first = record(21, 2000, categoryInfo=category, sales=1, salesRate=-30, reviewRating=1)
    pages = {
        1: [record(11, 4000), record(12, 3000, price=5000), first, first],
        2: [record(22, 1500, sales=2), record(23, 1000, sales=50, salesRate=50, reviewRating=5,
                    categoryInfo={"cnTitlePath": "家居 > 电池收纳盒"}),
            record(24, 500, sales=80, salesRate=80, reviewRating=5),
            *(record(sku, 500 - sku) for sku in range(25, 122))],
    }
    requests = []

    def report(body, run_id=None):
        requests.append(body)
        return {"total": 180, "records": pages[body["page"]["pageNumber"]]}

    monkeypatch.setattr(RS.SR.SF, "product_report", report)
    body = f"candidate_count={candidate_count}&listing_months=0&seller_type=any&fulfillment=".encode()
    handler, sent = _handler("POST", "/api/selection-runs", body)
    handler.do_POST()
    assert sent["code"] == 200, json.loads(sent["data"])
    run_id = json.loads(sent["data"])["run_id"]
    deadline = time.monotonic() + 3
    while True:
        handler, sent = _handler("GET", f"/api/selection-runs/{run_id}")
        handler.do_GET()
        status = json.loads(sent["data"])
        if status["state"] != "running" or time.monotonic() >= deadline:
            break
        time.sleep(.01)
    assert status["state"] == "awaiting_selection", status

    handler, sent = _handler("GET", f"/api/selection-runs/{run_id}/candidates")
    handler.do_GET()
    assert sent["code"] == 200
    candidates = json.loads(sent["data"])["candidates"]
    assert [candidate["ozonId"] for candidate in candidates] == [
        str(sku) for sku in range(21, 21 + candidate_count)
    ]
    assert candidates[0]["categoryPath"] == "服装 > 配件"
    assert candidates[2]["score_total"] > candidates[0]["score_total"]
    assert [body["page"]["pageNumber"] for body in requests] == [1, 2]
    for body in requests:
        assert body["categoryIds"] is None
        assert body["page"]["orders"] == [{"field": "revenue", "direction": "DESC"}]
        assert {"reviewCount", "creationDate", "sellerType", "fulfillment"}.isdisjoint(body)


def test_desktop_product_links_open_only_from_the_local_page(monkeypatch):
    monkeypatch.setattr(RS, "DESKTOP", True)
    opened = []

    def open_in_browser(url, new):
        opened.append((url, new))
        return True

    monkeypatch.setattr(RS.webbrowser, "open", open_in_browser)
    host = "127.0.0.1:50200"
    ozon = "https://www.ozon.ru/product/termometr-123/?from=ranking&tab=reviews"
    source = "https://detail.1688.com/offer/123.html"

    def post(url, origin=f"http://{host}", action="open-product-link"):
        body = urllib.parse.urlencode({"url": url}).encode()
        handler, sent = _handler("POST", "/api/open-product-link", body)
        handler.server = SimpleNamespace(server_port=50200)
        handler.headers.update({"Host": host, "Origin": origin, "X-Review-Action": action})
        handler.do_POST()
        return sent["code"]

    assert post(ozon) == post(source) == 204
    assert post(source, origin="https://www.ozon.ru") == post(source, action="") == 403
    assert post("file:///tmp/item.html") == 400
    assert post("https://www.ozon.ru@other.example/product/123/") == 400
    assert post("https://detail.1688.com/offer/123.html\\\n") == 400
    assert opened == [(ozon, 2), (source, 2)]
    monkeypatch.setattr(RS.webbrowser, "open", lambda url, new: False)
    assert post(source) == 503


def test_selection_image_proxy_serves_allowlisted_ozon_image(monkeypatch):
    source = "https://ir.ozone.ru/s3/multimedia-1-c/wc300/20710408116.jpg"
    calls = []

    class Response:
        headers = {"Content-Type": "image/jpeg"}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, limit=-1):
            calls.append(limit)
            return b"fake-jpeg"

    def fake_urlopen(request, timeout):
        calls.append((request.full_url, timeout, request.headers["User-agent"]))
        return Response()

    monkeypatch.setattr(RS.urllib.request, "urlopen", fake_urlopen)
    handler, sent = _handler(
        "GET", "/api/selection-image?url=" + urllib.parse.quote(source, safe=""))
    handler._send = lambda data, ctype="text/html", code=200, **kwargs: sent.update(
        data=data, ctype=ctype, code=code, **kwargs)

    handler.do_GET()

    assert sent == {"data": b"fake-jpeg", "ctype": "image/jpeg", "code": 200}
    assert calls == [(source, 15, "Mozilla/5.0"), RS.SELECTION_IMAGE_MAX_BYTES + 1]


def test_selection_image_proxy_rejects_non_ozon_image(monkeypatch):
    monkeypatch.setattr(RS.urllib.request, "urlopen", lambda *args: pytest.fail("不应请求外部地址"))
    handler, sent = _handler(
        "GET", "/api/selection-image?url=" + urllib.parse.quote("https://example.com/a.jpg", safe=""))

    handler.do_GET()

    assert sent["code"] == 404


def test_candidates_route_missing_list_is_404(monkeypatch):
    def missing(run_id):
        raise RS.SI.InputError("热销榜单尚未生成")
    monkeypatch.setattr(RS.SR, "selection_candidates", missing)
    handler, sent = _handler("GET", "/api/selection-runs/r1/candidates")

    handler.do_GET()

    assert sent["code"] == 404
    assert json.loads(sent["data"])["message"] == "热销榜单尚未生成"


def test_approve_requires_manual_review_then_starts_only_selected_sourcing(tmp_path, monkeypatch):
    monkeypatch.setattr(RS, "DESKTOP", True)
    monkeypatch.setattr(RS.SR, "DATA", tmp_path / "data")
    monkeypatch.setattr(RS.SR.SFP, "ROOT", tmp_path)
    monkeypatch.setattr(RS.SR.SYNC, "DATA", tmp_path / "data")
    monkeypatch.setattr(RS.P, "DB", tmp_path / "data/pipeline.db")
    RS.P.cmd_init()
    folder = tmp_path / "data/runs/r1"
    folder.mkdir(parents=True)
    (folder / "selection-status.json").write_text('{"state":"awaiting_selection"}')
    (folder / "candidates.json").write_text(json.dumps({"candidates": [
        {"ozonId": str(sku), "query": f"竞品 {sku}", "imageUrl": ""} for sku in (1, 2, 3)
    ]}))
    def source(run_id):
        (folder / "sourcing.json").write_text("[]")

    monkeypatch.setattr(RS.SR.SA, "run", source)

    def post(body):
        handler, sent = _handler("POST", "/api/selection-runs/r1/approve", body)
        handler.server = SimpleNamespace(server_port=50200)
        handler.headers.update({"Host": "127.0.0.1:50200", "X-Review-Action": "confirm-sourcing"})
        handler.do_POST()
        return sent["code"], json.loads(sent["data"])

    code, payload = post(b"ozon_ids=1&ozon_ids=2")
    assert code == 400
    assert "核对" in payload["message"]
    assert not (folder / "sourcing.json").exists()
    assert not (folder / "sourcing-approved.json").exists()

    code, payload = post(b"ozon_ids=1&ozon_ids=2&restrictions_checked=1")
    assert code == 200 and payload["inserted"] == 2
    deadline = time.monotonic() + 3
    status = RS.SR.get_selection_status("r1")
    while status["state"] == "running" and time.monotonic() < deadline:
        time.sleep(.01)
        status = RS.SR.get_selection_status("r1")
    assert status["state"] == "succeeded", status
    tasks = json.loads((folder / "sourcing-approved.json").read_text())
    assert [task["ozonId"] for task in tasks] == ["1", "2"]


def test_hot_list_escapes_single_quotes_and_has_exit(monkeypatch):
    """P1 回归：外部标题含单引号不得跳出属性；榜单必须有返回表单出口。"""
    monkeypatch.setattr(RS.SR, "get_selection_status",
                        lambda run_id: {"state": "awaiting_selection"})
    monkeypatch.setattr(RS, "page", lambda title, tab, body: body.encode())
    handler, sent = _handler("GET", "/selection/r1")

    handler.do_GET()

    html = sent["data"].decode()
    assert "&#39;" in html  # esc 映射覆盖单引号（属性用单引号包裹）
    assert 'id="hot-back"' in html
    assert 'class="btn btn-ghost" id="hot-back"' in html  # 统一壳按钮两档


def test_hot_page_has_filters_category_column_and_lightbox(monkeypatch):
    monkeypatch.setattr(RS.SR, "get_selection_status",
                        lambda run_id: {"state": "awaiting_selection"})
    monkeypatch.setattr(RS, "page", lambda title, tab, body: body.encode())
    handler, sent = _handler("GET", "/selection/r1")

    handler.do_GET()

    html = sent["data"].decode()
    assert sent["code"] == 200
    for fid in ("f-keyword", "f-category", "f-price-min", "f-price-max",
                "f-sales-min", "f-margin-min", "f-return-max"):
        assert f'id="{fid}"' in html
    assert "<th>类目</th>" in html
    assert "categoryPath" in html  # 行渲染类目列
    assert "openLightbox" in html and "data-full" in html  # 放大唯一实现在壳
    assert "/api/selection-image?url=" in html
    assert '"r1"' in html  # run_id 注入


def test_hot_page_unknown_run_is_404(monkeypatch):
    def missing(run_id):
        raise RS.SI.InputError("选品任务不存在")
    monkeypatch.setattr(RS.SR, "get_selection_status", missing)
    handler, sent = _handler("GET", "/selection/missing")

    handler.do_GET()

    assert sent["code"] == 404


def test_select_redirects_running_run_to_hot_page(monkeypatch):
    monkeypatch.setattr(RS.SR, "active_selection", lambda: "run-live")
    monkeypatch.setattr(RS.SR, "get_selection_status",
                        lambda run_id: {"state": "running"})
    handler, sent = _handler("GET", "/select")

    handler.do_GET()

    assert sent["code"] == 303
    assert sent["redirect"] == "/selection/run-live"


def test_select_shows_form_when_run_awaiting(monkeypatch):
    """awaiting 不强制跳转：用户可回表单换条件开新任务，旧榜单从选品记录进入。"""
    monkeypatch.setattr(RS.SR, "active_selection", lambda: "run-wait")
    monkeypatch.setattr(RS.SR, "get_selection_status",
                        lambda run_id: {"state": "awaiting_selection"})
    monkeypatch.setattr(RS, "page", lambda title, tab, body: body.encode())
    handler, sent = _handler("GET", "/select")

    handler.do_GET()

    assert sent["code"] == 200
    assert 'id="selection-form"' in sent["data"].decode()


def test_runs_list_links_awaiting_run_to_hot_page():
    html = RS.SV.render_runs([
        {"run_id": "r-wait", "state": "awaiting_selection", "message": "请挑选",
         "updated_at": "2026-11-16", "has_result": True},
        {"run_id": "r-done", "state": "succeeded", "message": "完成",
         "updated_at": "2026-11-16", "has_result": True},
    ])

    assert '<a href="/selection/r-wait">继续挑选</a>' in html
    assert '<a href="/run/r-done">查看结果</a>' in html


def test_stage_endpoint_returns_state_and_error(tmp_path, monkeypatch):
    monkeypatch.setattr(RS.P, "DB", tmp_path / "test.db")
    with RS.P.conn() as c:
        c.executescript(RS.P.SCHEMA)
        pid = c.execute(
            "INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
            " VALUES('q','1','imaging',?, '2026-01-01','2026-01-01')",
            (json.dumps({"imaging_error": "套图 0 张产出"}),)).lastrowid
    handler, sent = _handler("GET", f"/api/products/{pid}/stage")

    handler.do_GET()

    payload = json.loads(sent["data"])
    assert sent["code"] == 200
    assert payload["state"] == "imaging"
    assert payload["imaging_error"] == "套图 0 张产出"


def test_stage_endpoint_unknown_product_404(tmp_path, monkeypatch):
    monkeypatch.setattr(RS.P, "DB", tmp_path / "test.db")
    with RS.P.conn() as c:
        c.executescript(RS.P.SCHEMA)
    handler, sent = _handler("GET", "/api/products/999/stage")

    handler.do_GET()

    assert sent["code"] == 404


def test_imagine_endpoint_launches_queue_for_selected_sourced_product(tmp_path, monkeypatch):
    monkeypatch.setattr(RS.P, "DB", tmp_path / "test.db")
    calls = []
    monkeypatch.setattr(RS.IQ, "imagine_product", lambda pid: calls.append(pid))

    class ImmediateThread:
        def __init__(self, target=None, args=(), daemon=None):
            self.target, self.args = target, args

        def start(self):
            self.target(*self.args)

    monkeypatch.setattr(RS.threading, "Thread", ImmediateThread)
    metrics = {'selection': {'source_metrics': {
        'categoryInfo': {'category': {'id': '100_200_300'}}}},
               'sourcing': {'offer_id': '1234', 'sku_id': '570',
                            'url': 'https://detail.1688.com/offer/1234.html',
                            'image_url': 'https://img/1688.jpg'}}
    with RS.P.conn() as c:
        c.executescript(RS.P.SCHEMA)
        pid = c.execute(
            "INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
            " VALUES('q','1','sourced',?, '2026-01-01','2026-01-01')", (json.dumps(metrics),)).lastrowid
    handler, sent = _handler("POST", f"/api/products/{pid}/imagine")

    handler.do_POST()

    assert sent["code"] == 200 and calls == [pid]


def test_imagine_endpoint_rejects_review_pending(tmp_path, monkeypatch):
    monkeypatch.setattr(RS.P, "DB", tmp_path / "test.db")
    with RS.P.conn() as c:
        c.executescript(RS.P.SCHEMA)
        pid = c.execute(
            "INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
            " VALUES('q','1','review_pending','{}', '2026-01-01','2026-01-01')").lastrowid
    handler, sent = _handler("POST", f"/api/products/{pid}/imagine")

    handler.do_POST()

    assert sent["code"] == 400


def _regen_env(tmp_path, monkeypatch, state="review_pending", ozon_id="1"):
    monkeypatch.setattr(RS.P, "DB", tmp_path / "test.db")
    monkeypatch.setattr(RS, "ROOT", tmp_path)
    assets = tmp_path / "data/gen/abc"
    assets.mkdir(parents=True, exist_ok=True)
    (assets / "spec.json").write_text(json.dumps({"slots": [
        {"slot": "slot4", "action_en": "demo", "copy_line": "x"}]}), encoding="utf-8")
    (assets / "slot1.png").write_bytes(b"old")
    with RS.P.conn() as c:
        c.executescript(RS.P.SCHEMA)
        pid = c.execute(
            "INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
            " VALUES('q',?,?,?, '2026-01-01','2026-01-01')",
            (ozon_id, state, json.dumps({"spec_path": "data/gen/abc/spec.json",
                                "assets_dir": "data/gen/abc",
                                "sourcing": {"image_url": "https://img/x.jpg"},
                                "images": ["slot1.png"]}))).lastrowid

    def fake_slots(spec_path, image, out_dir, only=None):
        (Path(out_dir) / "slot4.png").write_bytes(b"new")
        return [{"slot": "slot4", "ok": True}]
    monkeypatch.setattr(RS.IW, "generate_slots", fake_slots)
    return pid


def test_slot_regen_persists_prompt_keeps_state(tmp_path, monkeypatch):
    pid = _regen_env(tmp_path, monkeypatch)
    body = f"pid={pid}&slot=4&extra_prompt=背景换纯白".encode()
    handler, sent = _handler("POST", "/api/slot-regen", body)

    handler.do_POST()

    assert sent["code"] == 200 and json.loads(sent["data"])["ok"] is True
    spec = json.loads((tmp_path / "data/gen/abc/spec.json").read_text(encoding="utf-8"))
    assert spec["slots"][0]["extra_prompt"] == "背景换纯白"
    with RS.P.conn() as c:
        row = c.execute("SELECT state,metrics_json FROM products WHERE id=?", (pid,)).fetchone()
        event = c.execute("SELECT to_state,note FROM events WHERE product_id=?", (pid,)).fetchone()
    assert row["state"] == "review_pending"  # 单图重生不改状态
    assert json.loads(row["metrics_json"])["images"] == ["slot1.png", "slot4.png"]
    assert event["to_state"] == "slot_regen" and "自定义提示词" in event["note"]


def test_six_image_review_fills_only_missing_size(tmp_path, monkeypatch):
    generate = RS.IW.generate_slots
    pid = _regen_env(tmp_path, monkeypatch)
    monkeypatch.setattr(RS.IW, "generate_slots", generate)
    monkeypatch.setattr(RS.LE, "ROOT", tmp_path)
    assets = tmp_path / "data/gen/abc"
    spec = {"_meta": {"prompt_version": "six-image-v1"}, "slots": [
        {"slot": "slot2", "direction_type": "size"}]}
    (assets / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
    (assets / "slot7.png").write_bytes(b"previous attempt")
    with RS.P.conn() as c:
        row = c.execute("SELECT metrics_json FROM products WHERE id=?", (pid,)).fetchone()
        metrics = json.loads(row["metrics_json"])
        metrics.update(image_set_version="six-image-v1", imaging_progress={
            "stage": "completed", "completed": 5, "total": 5, "failed": 0})
        c.execute("UPDATE products SET metrics_json=? WHERE id=?", (json.dumps(metrics), pid))

    calls = []
    def generate_image(prompt, reference, out_path):
        calls.append((out_path.name, prompt))
        out_path.write_bytes(b"size")
        return {}
    monkeypatch.setattr(RS.IW, "call_api", generate_image)

    forbidden, sent = _handler("POST", "/api/slot-regen", f"pid={pid}&slot=7".encode())
    forbidden.do_POST()
    assert sent["code"] == 400 and not calls
    invalid, sent = _handler("POST", "/slot7", f"pid={pid}&ajax=1&height=0".encode())
    invalid.do_POST()
    assert not json.loads(sent["data"])["ok"] and not calls

    request, sent = _handler("POST", "/slot7", f"pid={pid}&ajax=1&width=12.5".encode())
    request.do_POST()
    assert json.loads(sent["data"])["ok"] is True
    assert [name for name, _ in calls] == ["slot2.png"]
    assert "水平线测宽，线旁标签125 мм" in calls[0][1]
    assert (assets / "slot1.png").read_bytes() == b"old"
    with RS.P.conn() as c:
        fresh = c.execute("SELECT state,metrics_json FROM products WHERE id=?", (pid,)).fetchone()
    metrics = json.loads(fresh["metrics_json"])
    assert fresh["state"] == "review_pending"
    assert [p.name for p in RS.LE.slot_images(metrics)] == ["slot1.png", "slot2.png"]
    assert metrics["imaging_progress"]["total"] == 6


def test_slot_regen_validates_state_and_slot(tmp_path, monkeypatch):
    pid = _regen_env(tmp_path, monkeypatch, state="imaging")
    handler, sent = _handler("POST", "/api/slot-regen", f"pid={pid}&slot=4".encode())
    handler.do_POST()
    assert sent["code"] == 400 and "审图阶段" in json.loads(sent["data"])["message"]

    pid2 = _regen_env(tmp_path, monkeypatch, ozon_id="2")
    handler, sent = _handler("POST", "/api/slot-regen", f"pid={pid2}&slot=9".encode())
    handler.do_POST()
    assert sent["code"] == 400
    assert "旧版套图无第 9 张" in json.loads(sent["data"])["message"]
    handler, sent = _handler("POST", "/api/slot-regen", f"pid={pid2}&slot=10".encode())
    handler.do_POST()
    assert sent["code"] == 400
    assert "1–9" in json.loads(sent["data"])["message"]


def test_slot_regen_preserves_concurrent_metrics_write(tmp_path, monkeypatch):
    """P2 回归：阻塞重生期间写入的 imaging_error 不被陈旧快照抹掉。"""
    pid = _regen_env(tmp_path, monkeypatch)

    def slots_then_write(spec_path, image, out_dir, only=None):
        with RS.P.conn() as c:
            row = c.execute("SELECT metrics_json FROM products WHERE id=?", (pid,)).fetchone()
            mm = json.loads(row["metrics_json"])
            mm["imaging_error"] = "并发写入"
            c.execute("UPDATE products SET metrics_json=? WHERE id=?",
                      (json.dumps(mm, ensure_ascii=False), pid))
        (Path(out_dir) / "slot4.png").write_bytes(b"new")
        return [{"slot": "slot4", "ok": True}]
    monkeypatch.setattr(RS.IW, "generate_slots", slots_then_write)
    handler, sent = _handler("POST", "/api/slot-regen", f"pid={pid}&slot=4".encode())

    handler.do_POST()

    assert sent["code"] == 200
    with RS.P.conn() as c:
        mm = json.loads(c.execute("SELECT metrics_json FROM products WHERE id=?",
                                  (pid,)).fetchone()["metrics_json"])
    assert mm["imaging_error"] == "并发写入"
    assert mm["images"] == ["slot1.png", "slot4.png"]


def test_slot_regen_rejects_path_traversal(tmp_path, monkeypatch):
    pid = _regen_env(tmp_path, monkeypatch)
    with RS.P.conn() as c:
        row = c.execute("SELECT metrics_json FROM products WHERE id=?", (pid,)).fetchone()
        mm = json.loads(row["metrics_json"])
        mm["spec_path"] = "../../etc/passwd"
        c.execute("UPDATE products SET metrics_json=? WHERE id=?",
                  (json.dumps(mm), pid))
    handler, sent = _handler("POST", "/api/slot-regen", f"pid={pid}&slot=4".encode())

    handler.do_POST()

    assert sent["code"] == 400
    assert "路径非法" in json.loads(sent["data"])["message"]
