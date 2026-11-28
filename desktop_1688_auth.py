#!/usr/bin/env python3
"""通过 1688 官方系统浏览器授权和本机回调，为当前桌面实例保存 AK。"""
from __future__ import annotations

import json
import logging
import os
import secrets
import subprocess
import sys
import threading
import webbrowser
from html import escape as _escape_html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlencode, urlparse

from runtime import ASSET_ROOT

logger = logging.getLogger(__name__)

# 状态机（auth dict 只含 state + 可选 message，绝不含密钥）
STATE_IDLE = "idle"
STATE_PENDING = "pending"
STATE_AUTHORIZED = "authorized"
STATE_FAILED = "failed"
STATE_CANCELED = "canceled"

_LOCK = threading.Lock()
_STATE: dict = {"state": STATE_IDLE, "message": ""}
_ATTEMPT: "_Attempt | None" = None
_VENDOR_CACHE = None

def _page(title: str, message: str) -> str:
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_escape_html(title)}</title>
<style>body{{font:16px/1.6 system-ui,sans-serif;margin:64px auto;padding:0 24px;max-width:34rem}}</style>
<h1>{_escape_html(title)}</h1><p>{_escape_html(message)}</p>
<script>history.replaceState(null, "", "/callback")</script></html>"""


def _clip(text, limit: int = 120) -> str:
    """压平并截断外部文本，防止超长/换行注入页面或状态消息。"""
    return " ".join(str(text).split())[:limit]



def _load_vendor():
    """安全加载 vendor _auth 常量模块（源码与 PyInstaller 打包均可用）。

    build-backend.mjs 已把 vendor/1688-product-find/scripts 整目录作为数据文件
    打进 _MEIPASS，运行时插入 sys.path 即可按普通模块导入（同 desktop_backend
    的 vendor 脚本执行方式）。首次导入会解析候选目录（可能创建空的
    .1688-AK/.1688-oauth 目录，与 vendor CLI 首次运行一致，不写任何值）。
    """
    global _VENDOR_CACHE
    if _VENDOR_CACHE is not None:
        return _VENDOR_CACHE
    scripts = ASSET_ROOT / "vendor" / "1688-product-find" / "scripts"
    if not scripts.is_dir():
        raise ImportError("vendor 1688 脚本目录缺失")
    entry = str(scripts)
    if entry not in sys.path:
        sys.path.insert(0, entry)
    import _auth
    _VENDOR_CACHE = _auth
    return _VENDOR_CACHE


def _validate_ak(ak: str) -> tuple:
    """复用 vendor 的 AK 格式校验（纯函数：无网络、无写入）。"""
    try:
        from capabilities.configure.service import validate_ak
        return validate_ak(ak)
    except Exception:
        return False, ""


def _ak_store_candidates(scripts_dir: Path) -> list:
    """只读复刻 vendor _auth.AK_CONFIG_PATH_CANDIDATES 的候选路径。

    不导入 _auth 是因为其模块级解析会 mkdir（副作用），而本函数只读。
    # ponytail: 若 vendor 改动候选目录逻辑会与此漂移，届时改调 vendor 实现
    """
    roots = []
    env_root = os.environ.get("AGENT_WORK_ROOT")
    if env_root:
        roots.append(Path(env_root) / "workspace")
    try:
        roots.append(Path.home() / "workspace")
    except Exception:
        pass
    roots.append(scripts_dir.parent / "workspace")
    parts = scripts_dir.parts
    if len(parts) >= 3:
        roots.append(Path(*parts[:3]) / "workspace")
    seen, stores = set(), []
    for root in roots:
        if str(root) not in seen:
            seen.add(str(root))
            stores.append(root / ".1688-AK" / ".ak_store.json")
    return stores


class _LoopbackServer:
    """与官方 AK 登录使用相同的回环协议，在服务端一次性保存结果。"""

    def __init__(self, auth, state: str, save_ak: Callable[[str], None]) -> None:
        self._auth = auth
        self._state = state
        self._save_ak = save_ak
        self._port: int = 0
        self._server: ThreadingHTTPServer | None = None
        self._close_lock = threading.Lock()
        self._done_event = threading.Event()
        self._final_lock = threading.Lock()
        self._result: dict = {}

    @property
    def port(self) -> int:
        return self._port

    @property
    def success(self) -> bool:
        return self._result.get("success", False)

    @property
    def result(self) -> dict:
        return dict(self._result)

    def start(self) -> None:
        handler = self._create_handler()
        start = self._auth.CALLBACK_PORT_START
        retries = self._auth.CALLBACK_PORT_RETRIES
        for attempt in range(retries):
            port = start + attempt
            try:
                self._server = ThreadingHTTPServer(
                    (self._auth.CALLBACK_BIND_ADDRESS, port), handler)
                self._port = port
                break
            except OSError:
                if attempt == retries - 1:
                    raise OSError(f"无法绑定端口 {start}-{port}")
        threading.Thread(target=self._server.serve_forever, name="auth-1688-callback",
                         daemon=True).start()

    def wait(self, timeout: float) -> bool:
        return self._done_event.wait(timeout=timeout)

    def stop(self) -> None:
        with self._close_lock:
            if self._server is not None:
                self._server.shutdown()
                self._server.server_close()
                self._server = None

    def _complete(self, *, success=False, message="", canceled=False) -> None:
        self._result = {"success": success, "error_description": message, "canceled": canceled}
        self._done_event.set()

    def finish(self, message: str, *, canceled=False) -> None:
        with self._final_lock:
            if not self._done_event.is_set():
                self._complete(message=message, canceled=canceled)

    def accept(self, params: dict) -> tuple[int, str]:
        if params.get("state") != [self._state]:
            return 400, _page("1688 授权失败", "安全校验失败（state 不匹配）。")
        with self._final_lock:
            if self._done_event.is_set():
                return 200, _page("授权已结束", "请返回 Ozon 运营助手查看结果。")
            if "error" in params:
                message = "1688 未完成授权，请返回桌面端重试。"
            else:
                codes = params.get("code", [])
                ak = codes[0] if len(codes) == 1 else ""
                if len(ak) <= 4096 and _validate_ak(ak)[0]:
                    try:
                        self._save_ak(ak)
                    except Exception as error:
                        logger.warning("1688 AK 保存失败: %s", type(error).__name__)
                        message = "1688 AK 保存失败，请返回桌面端重试。"
                    else:
                        self._complete(success=True)
                        return 200, _page("1688 授权成功", "请返回 Ozon 运营助手继续操作。")
                else:
                    message = "1688 AK 格式校验未通过，请返回桌面端重试。"
            self._complete(message=message)
            return 400, _page("1688 授权失败", message)

    def _create_handler(self) -> type:
        server_ref = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                parsed = urlparse(self.path)
                if parsed.path == "/callback":
                    self._handle_callback(parsed)
                else:
                    self.send_error(404)

            def do_POST(self):
                # 桌面授权不接受任何浏览器端保存/交换路由（防绕过回调校验）
                self.send_error(404)

            def _handle_callback(self, parsed):
                try:
                    params = parse_qs(parsed.query, max_num_fields=16)
                except ValueError:
                    self._send_html(400, _page("1688 授权失败", "回调参数无效。"))
                    return
                self._send_html(*server_ref.accept(params))

            def _send_html(self, status: int, html: str) -> None:
                encoded = html.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(encoded)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                self.wfile.write(encoded)

            def log_message(self, fmt, *args):
                pass  # 回调 URL 携带 AK，请求行一律不落日志

        return Handler


class _Attempt:
    """一次桌面授权尝试：绑定回环服务 → 打开系统浏览器 → 等待回调/超时/取消。"""

    def __init__(self, save_ak: Callable[[str], None], auth) -> None:
        self._save_ak = save_ak
        self._auth = auth
        self._timeout = int(getattr(auth, "AUTHORIZATION_TIMEOUT", 300) or 300)
        self._server: _LoopbackServer | None = None
        self._state = ""
        self._redirect_uri = ""
        self._done = threading.Event()

    def begin(self) -> str | None:
        """同步绑定回环回调服务；失败返回安全原因（不含密钥/路径）。"""
        state = secrets.token_urlsafe(32)  # 每次尝试独立高熵 state
        server = _LoopbackServer(self._auth, state, self._save_ak)
        try:
            server.start()
        except OSError:
            return "本地回调服务启动失败（端口被占用）"
        self._server = server
        self._state = state
        self._redirect_uri = f"http://{self._auth.CALLBACK_HOST}:{server.port}/callback"
        return None

    def run(self) -> None:
        url = f"{self._auth.AUTHORIZE_ENDPOINT}?{urlencode({
            'mode': self._auth.AUTH_MODE_AK,
            'state': self._state,
            'redirect_uri': self._redirect_uri,
        })}"
        try:
            opened = webbrowser.open(url)
        except Exception:
            opened = False
        if not opened:
            self._server.finish("无法打开系统浏览器，请重新发起授权")
        if not self._server.wait(self._timeout):
            self._server.finish(f"授权超时（{self._timeout} 秒未完成），请重新发起")
        self._server.stop()
        self._finish()

    def alive(self) -> bool:
        return not self._done.is_set()

    def cancel(self) -> None:
        self._server.finish("已取消授权", canceled=True)
        self._server.stop()
        self._finish()

    def _finish(self) -> None:
        result = self._server.result
        with _LOCK:
            if self._done.is_set():
                return
            if result["success"]:
                _set_locked(STATE_AUTHORIZED, "1688 已授权")
            else:
                state = STATE_CANCELED if result["canceled"] else STATE_FAILED
                _set_locked(state, result["error_description"])
            self._done.set()
        if result["success"]:
            _activate_desktop_async()


def _set_locked(state: str, message: str = "") -> None:
    _STATE["state"] = state
    _STATE["message"] = _clip(message)


def _snap_locked() -> dict:
    out = {"state": _STATE["state"]}
    if _STATE["message"]:
        out["message"] = _STATE["message"]
    return out


def start(save_ak: Callable[[str], None]) -> dict:
    """发起一次桌面授权（异步）。save_ak 仅在有效回调后由服务端调用一次。"""
    global _ATTEMPT
    with _LOCK:
        if _ATTEMPT is not None and _ATTEMPT.alive():
            out = _snap_locked()
            out["message"] = "已有授权流程进行中，请先完成或取消"
            return out
        try:
            auth = _load_vendor()
        except Exception as error:
            logger.warning("1688 vendor 组件加载失败: %s", type(error).__name__)
            _set_locked(STATE_FAILED, "无法加载 1688 授权组件，请检查应用安装")
            _ATTEMPT = None
            return _snap_locked()
        attempt = _Attempt(save_ak, auth)
        error_message = attempt.begin()
        if error_message:
            _set_locked(STATE_FAILED, error_message)
            _ATTEMPT = None
            return _snap_locked()
        _ATTEMPT = attempt
        _set_locked(STATE_PENDING, "请在系统浏览器中完成 1688 登录与授权")
        threading.Thread(target=attempt.run, daemon=True,
                         name="auth-1688-desktop").start()
        return _snap_locked()


def status() -> dict:
    with _LOCK:
        return _snap_locked()


def cancel() -> dict:
    with _LOCK:
        attempt = _ATTEMPT
        if attempt is None or not attempt.alive():
            return _snap_locked()
    attempt.cancel()
    return status()


def legacy_ak_configured() -> bool:
    """只读检查 vendor 旧版 AK 存储（.ak_store.json 候选路径）是否已有 AK。

    不读取 OAuth token、不联网、不写任何文件、不返回 AK 值。
    """
    scripts = ASSET_ROOT / "vendor" / "1688-product-find" / "scripts"
    for store in _ak_store_candidates(scripts):
        try:
            if not store.is_file():
                continue
            data = json.loads(store.read_text(encoding="utf-8"))
            ak = data.get("ak")
            if isinstance(ak, str) and ak:
                return True
        except Exception:
            continue
    return False


# ── 授权成功后把桌面应用带到前台（尽力而为，绝不拉起第二个实例） ─────────────

def _activate_desktop_async() -> None:
    threading.Thread(target=_activate_desktop, daemon=True,
                     name="auth-1688-activate").start()


def _activate_desktop() -> None:
    try:
        if sys.platform == "darwin":
            _activate_macos()
        elif os.name == "nt":
            _activate_windows()
    except Exception:
        logger.debug("桌面应用前台激活失败", exc_info=True)


def _desktop_pid() -> int:
    return int(os.environ.get("OZON_DESKTOP_PID", "0"))


def _activate_macos() -> None:
    pid = _desktop_pid()
    if pid:
        subprocess.run(["osascript", "-l", "JavaScript", "-e",
                        "ObjC.import('AppKit'); "
                        f"$.NSRunningApplication.runningApplicationWithProcessIdentifier({pid})"
                        ".activateWithOptions(3)"], capture_output=True, timeout=3)


def _activate_windows() -> None:
    import ctypes
    from ctypes import wintypes

    pid = _desktop_pid()
    if not pid:
        return
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user32.IsWindowVisible.argtypes = (wintypes.HWND,)
    user32.IsIconic.argtypes = (wintypes.HWND,)
    user32.ShowWindowAsync.argtypes = (wintypes.HWND, ctypes.c_int)
    user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
    user32.FlashWindow.argtypes = (wintypes.HWND, wintypes.BOOL)

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def activate(hwnd, _lparam):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value != pid or not user32.IsWindowVisible(hwnd):
            return True
        if user32.IsIconic(hwnd):
            user32.ShowWindowAsync(hwnd, 9)
        if not user32.SetForegroundWindow(hwnd):
            user32.FlashWindow(hwnd, False)
        return False

    user32.EnumWindows(activate, 0)
