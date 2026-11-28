"""1688 桌面授权：回环回调直存 + 状态机契约（全程本地回环，无外部服务）。

覆盖：state 校验/拒绝、AK 不进页面与日志语义（页面断言）、save_ak 恰好一次、
失败不触碰旧 AK、重复/晚到/取消回调拒绝、无浏览器端保存路由、
start/status/cancel/超时状态机、legacy 只读检查。
"""
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

import desktop_1688_auth as auth


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    auth._STATE.update(state=auth.STATE_IDLE, message="")
    auth._ATTEMPT = None
    vendor = auth._load_vendor()
    monkeypatch.setattr(vendor, "AUTHORIZATION_TIMEOUT", 1)
    monkeypatch.setattr(auth.webbrowser, "open", lambda url: True)
    monkeypatch.setattr(auth, "_activate_desktop_async", lambda: None)
    yield
    attempt = auth._ATTEMPT
    if attempt is not None and attempt.alive():
        attempt.cancel()


def _get(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8")


def _drive_server(save_ak, code, state, path="/callback"):
    server = auth._LoopbackServer(auth._load_vendor(), state, save_ak)
    server.start()
    try:
        status, body = _get(f"http://127.0.0.1:{server.port}{path}?{code}&state={state}")
        return server, status, body
    finally:
        server.stop()


def _wait_terminal(timeout=5.0):
    deadline = time.monotonic() + timeout
    while auth.status()["state"] == auth.STATE_PENDING and time.monotonic() < deadline:
        time.sleep(0.05)
    return auth.status()


def test_callback_rejects_wrong_state_without_finishing():
    server = auth._LoopbackServer(auth._load_vendor(), "S1", lambda ak: pytest.fail("不应保存"))
    server.start()
    try:
        status, body = _get(f"http://127.0.0.1:{server.port}/callback?code={'A' * 40}&state=WRONG")
        assert status == 400 and "state" in body
        assert not server._done_event.is_set()  # 正常回调仍可完成
        status, _ = _get(f"http://127.0.0.1:{server.port}/callback?error=denied&state=WRONG")
        assert status == 400 and not server._done_event.is_set()
    finally:
        server.stop()


def test_callback_invalid_ak_format_is_not_saved():
    saved = []
    server, status, body = _drive_server(saved.append, "code=short", "S2")
    assert status == 400 and "格式" in body
    assert saved == []  # 校验失败绝不触碰存储
    assert not server.success


def test_callback_saves_once_and_never_renders_ak():
    saved = []
    server = auth._LoopbackServer(auth._load_vendor(), "S3", saved.append)
    server.start()
    try:
        status, body = _get(f"http://127.0.0.1:{server.port}/callback?code={'B' * 40}&state=S3")
        assert status == 200 and "授权成功" in body and "返回" in body
        assert "B" * 40 not in body  # AK 不进页面
        assert saved == ["B" * 40] and server.success

        # 重复/晚到回调被拒，不再保存
        status, body = _get(f"http://127.0.0.1:{server.port}/callback?code={'C' * 40}&state=S3")
        assert status == 200 and "已结束" in body
        assert saved == ["B" * 40]
    finally:
        server.stop()


def test_no_browser_side_save_route():
    saved = []
    server = auth._LoopbackServer(auth._load_vendor(), "S4", saved.append)
    server.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.port}/api/save-ak",
            data=json.dumps({"ak": "D" * 40}).encode(), method="POST")
        with pytest.raises(urllib.error.HTTPError) as excinfo:
            urllib.request.urlopen(request, timeout=5)
        assert excinfo.value.code == 404  # 桌面模式无任何未鉴权保存路由
        assert saved == []
    finally:
        server.stop()


def test_save_failure_reports_safe_message():
    def boom(_ak):
        raise OSError("disk full")

    server, status, body = _drive_server(boom, f"code={'E' * 40}", "S5")
    assert status == 400 and "保存失败" in body
    assert "E" * 40 not in body  # 失败消息不带密钥


def test_start_flow_authorizes_and_calls_save_once():
    saved = []
    result = auth.start(saved.append)
    assert result["state"] == auth.STATE_PENDING

    duplicate = auth.start(saved.append)
    assert duplicate["state"] == auth.STATE_PENDING and "进行中" in duplicate["message"]

    attempt = auth._ATTEMPT
    status, body = _get(f"http://127.0.0.1:{attempt._server.port}"
                        f"/callback?code={'F' * 40}&state={attempt._state}")
    assert status == 200 and "F" * 40 not in body
    state = _wait_terminal()
    assert state["state"] == auth.STATE_AUTHORIZED
    assert saved == ["F" * 40]
    assert set(state) <= {"state", "message"}  # 契约：绝无密钥字段


def test_cancel_stops_listener_and_late_callback_is_refused():
    saved = []
    assert auth.start(saved.append)["state"] == auth.STATE_PENDING
    port = auth._ATTEMPT._server.port
    result = auth.cancel()
    assert result["state"] == auth.STATE_CANCELED
    with pytest.raises((urllib.error.URLError, ConnectionError, OSError)):
        _get(f"http://127.0.0.1:{port}/callback?code={'G' * 40}&state=x")
    assert saved == []


def test_timeout_fails_attempt():
    assert auth.start(lambda ak: None)["state"] == auth.STATE_PENDING
    state = _wait_terminal(timeout=3.0)
    assert state["state"] == auth.STATE_FAILED and "超时" in state["message"]


def test_legacy_ak_configured_read_only(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_WORK_ROOT", str(tmp_path))
    before = {p: p.exists() for p in tmp_path.rglob("*")}

    assert auth.legacy_ak_configured() is False
    assert {p: p.exists() for p in tmp_path.rglob("*")} == before  # 不产生任何写入

    store = tmp_path / "workspace" / ".1688-AK" / ".ak_store.json"
    store.parent.mkdir(parents=True)
    store.write_text(json.dumps({"ak": "Z" * 40}), encoding="utf-8")
    assert auth.legacy_ak_configured() is True  # 只读发现已有 AK

    store.write_text(json.dumps({"ak": ""}), encoding="utf-8")
    assert auth.legacy_ak_configured() is False


def test_message_clipping_keeps_snapshots_safe():
    auth._set_locked(auth.STATE_FAILED, "x" * 500 + "\n<script>alert(1)</script>")
    snapshot = auth._snap_locked()
    assert len(snapshot["message"]) <= 120 and "<" not in snapshot["message"]
    assert set(snapshot) <= {"state", "message"}
