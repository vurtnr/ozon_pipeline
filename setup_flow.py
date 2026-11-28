"""桌面集成凭证保存与百炼连通性检查。

保存契约（save_integrations）：白名单键、部分更新、先校验后原子写盘；
写盘成功才更新进程环境，让后续新任务/子进程立即生效，在跑操作用自己的快照不受影响。
状态契约（integration_status/configured_fields）：纯本地解析，不发网络请求，不返回任何密钥值。
"""
import base64
import json
import os
import re
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

import config
from config import BAILIAN_API_KEY, BAILIAN_BASE_URL
from runtime import ROOT

MODEL = "qwen-plus"
_CONFIG_LOCK = threading.Lock()

_BAILIAN = "BAILIAN_API_KEY"
_SEERFAR = "SEERFAR_API_KEY"
_ALI = "ALI_1688_AK"
_OSS = ("OSS_ACCESS_KEY_ID", "OSS_ACCESS_KEY_SECRET", "OSS_BUCKET", "OSS_ENDPOINT")
_OZON = ("OZON_CLIENT_ID", "OZON_API_KEY")
_SAVEABLE = frozenset({_BAILIAN, _SEERFAR, _ALI, *_OSS, *_OZON})
_OSS_REQUIRED = "请完整填写 OSS 四项配置（AccessKey ID、AccessKey Secret、Bucket、Endpoint）"
_OZON_REQUIRED = "请填写 Ozon 店铺的 Client ID 和 API Key"

_BUCKET_RE = re.compile(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]")
_ENDPOINT_RE = re.compile(r"oss-[a-z0-9][a-z0-9-]{0,58}\.aliyuncs\.com", re.IGNORECASE)
_INTERNAL_ENDPOINT_RE = re.compile(r"internal\.aliyuncs\.com\Z", re.IGNORECASE)


class SetupError(RuntimeError):
    """集成配置校验或百炼连通性检查失败。"""


def _secret_ok(value: str) -> bool:
    return bool(value) and len(value) <= 4096 and all(
        c.isascii() and not c.isspace() and c.isprintable() for c in value)


def _ali_ak_ok(raw: str) -> bool:
    """与 vendor 1688-product-find/scripts/_auth.extract_ak_keys 同形：
    base64url 解码后前 32 位为 Secret、其余为 ID；无法解码时接受“前 32 位 Secret + 剩余 ID”裸串。"""
    if not _secret_ok(raw):
        return False
    try:
        decoded = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode("utf-8")
        if decoded[32:]:
            return True
    except (ValueError, UnicodeError):
        pass
    return len(raw) > 32


def _field_ok(key: str, value: str) -> bool:
    if key == _ALI:
        return _ali_ak_ok(value)
    if key == "OSS_BUCKET":
        return bool(_BUCKET_RE.fullmatch(value))
    if key == "OSS_ENDPOINT":
        # 外链图片走 bucket 前缀公网地址：必须是不带协议的域名，且不能是 OSS 内网 Endpoint。
        return bool(_ENDPOINT_RE.fullmatch(value)
                    and not _INTERNAL_ENDPOINT_RE.search(value))
    if key == "OZON_CLIENT_ID":
        return bool(re.fullmatch(r"[1-9][0-9]{0,19}", value))
    return _secret_ok(value)


def _field_error(key: str) -> str:
    if key == "OSS_BUCKET":
        return "OSS Bucket 无效：3-63 位小写字母、数字或连字符，且以字母或数字开头和结尾"
    if key == "OSS_ENDPOINT":
        return "OSS Endpoint 无效：请填写不带协议的公网域名，如 oss-cn-hangzhou.aliyuncs.com，不能用内网地址"
    if key == _ALI:
        return "请输入有效的 1688 AK"
    if key == _SEERFAR:
        return "请输入有效的 Seerfar API Key"
    if key == _BAILIAN:
        return "请输入有效的 百炼 API Key"
    if key == "OZON_CLIENT_ID":
        return "Ozon 店铺 Client ID 须为正整数"
    if key == "OZON_API_KEY":
        return "请输入有效的 Ozon 店铺 API Key"
    if key == "OSS_ACCESS_KEY_ID":
        return "请输入有效的 OSS AccessKey ID"
    return "请输入有效的 OSS AccessKey Secret"


def configured_fields() -> set[str]:
    """已保存且本地格式有效的字段名（白名单字面量键名），供表单占位提示；不返回任何值本身。"""
    values = config.snapshot()
    return {key for key in _SAVEABLE if _field_ok(key, values[key])}


def integration_status(fields: set[str] | None = None) -> dict[str, bool]:
    """集成完成状态，字段与连接状态使用同一次配置快照。"""
    if fields is None:
        fields = configured_fields()
    return {
        "bailian": _BAILIAN in fields,
        "seerfar": _SEERFAR in fields,
        "oss": all(key in fields for key in _OSS),
        "ali1688": _ALI in fields,
        "ozon": all(key in fields for key in _OZON),
    }


def _write_entries(entries: dict[str, str]) -> None:
    """原子写 .env：仅替换提交的键，保留无关行；失败时原文件不变。"""
    path = ROOT / ".env"
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    lines = []
    replaced: set[str] = set()
    for line in existing.splitlines():
        key, separator, _ = line.partition("=")
        name = key.strip()
        if separator and name in entries:
            if name not in replaced:
                lines.append(f"{name}={entries[name]}")
            replaced.add(name)
        else:
            lines.append(line)
    for name, value in entries.items():
        if name not in replaced:
            lines.append(f"{name}={value}")
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, prefix=".env.",
                                     encoding="utf-8", delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write("\n".join(lines) + "\n")
            file.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def save_integrations(updates: dict[str, str], *, verify_bailian: bool = False) -> None:
    """部分保存白名单集成键：先本地校验，再原子写盘；成功后才更新进程环境。

    - 忽略未知键与空白值（表单占位 = 沿用已保存值）；
    - OSS、Ozon 店铺凭据按组校验：合并已保存值后须齐全且格式有效；
    - verify_bailian 且提交了与当前不同的新百炼 Key 时，先实测新 Key 再替换，
      失败抛 SetupError 且原值保留；除此之外不做任何网络请求。
    """
    if not isinstance(updates, dict):
        raise SetupError("配置数据格式无效")
    clean: dict[str, str] = {}
    for key, value in updates.items():
        if key in _SAVEABLE and isinstance(value, str) and value.strip():
            clean[key] = value.strip()
    if not clean:
        return
    with _CONFIG_LOCK:
        base = config.snapshot()
        for key, value in clean.items():
            if not _field_ok(key, value):
                raise SetupError(_field_error(key))
        for keys, required_message in ((_OSS, _OSS_REQUIRED), (_OZON, _OZON_REQUIRED)):
            if any(key in clean for key in keys):
                for key in keys:
                    value = (clean.get(key) or base[key]).strip()
                    if not value:
                        raise SetupError(required_message)
                    if not _field_ok(key, value):
                        raise SetupError(_field_error(key))
        if (verify_bailian and _BAILIAN in clean
                and clean[_BAILIAN] != base[_BAILIAN]):
            test_bailian_connection(api_key=clean[_BAILIAN])
        _write_entries(clean)
        config.apply_integrations(clean)


def save_bailian_key(api_key: str) -> None:
    if not api_key.strip():
        raise SetupError(_field_error(_BAILIAN))
    save_integrations({_BAILIAN: api_key})


def save_seerfar_key(api_key: str) -> None:
    if not api_key.strip():
        raise SetupError(_field_error(_SEERFAR))
    save_integrations({_SEERFAR: api_key})


def test_bailian_connection(opener=None, api_key: str | None = None) -> dict:
    api_key = (config.current(_BAILIAN) or BAILIAN_API_KEY) if api_key is None else api_key
    if not api_key.strip():
        raise SetupError("尚未配置百炼 API Key")
    request = urllib.request.Request(
        f"{BAILIAN_BASE_URL.rstrip('/')}/chat/completions",
        data=json.dumps({
            "model": MODEL,
            "enable_thinking": False,
            "messages": [{"role": "user", "content": "只回复 OK"}],
            "max_tokens": 8,
        }).encode(),
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
    )
    try:
        with (opener or urllib.request.urlopen)(request, timeout=15) as response:
            payload = json.load(response)
        content = payload["choices"][0]["message"]["content"]
        if not isinstance(content, str) or not content.strip():
            raise ValueError
    except urllib.error.HTTPError as exc:
        messages = {
            400: "百炼拒绝了测试请求，请检查模型或地域配置",
            401: "百炼 API Key 无效，请核对后重试",
            403: "当前百炼 API Key 没有模型调用权限",
            404: "百炼接口或模型不可用，请检查地域配置",
            429: "百炼调用受限，请检查额度或稍后重试",
        }
        raise SetupError(messages.get(exc.code, "百炼服务暂时不可用，请稍后重试")) from exc
    except (TimeoutError, urllib.error.URLError) as exc:
        raise SetupError("无法连接百炼服务，请检查网络后重试") from exc
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise SetupError("百炼返回格式异常，请稍后重试") from exc
    return {"ok": True, "model": MODEL}
