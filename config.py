"""统一配置：从 .env 读取全部外部凭证与端点（.env 不进 git）。"""
import os
import threading
from contextlib import contextmanager
from runtime import ROOT

def _load() -> None:
    env = ROOT / ".env"
    if not env.is_file():
        return
    for line in env.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            key = k.strip()
            # 店铺凭据接收方由发行包或运维进程环境指定。
            if key.upper() != 'OZON_SHARED_LEDGER_URL':
                os.environ.setdefault(key, v.strip())
_load()

INTEGRATION_KEYS = (
    "BAILIAN_API_KEY",
    "BAILIAN_BASE_URL",
    "SEERFAR_API_KEY",
    "OSS_ACCESS_KEY_ID",
    "OSS_ACCESS_KEY_SECRET",
    "OSS_BUCKET",
    "OSS_ENDPOINT",
    "OZON_CLIENT_ID",
    "OZON_API_KEY",
    "ALI_1688_AK",
)
_PIN = threading.local()
_ENV_LOCK = threading.Lock()


def current(key: str) -> str:
    """当前生效的集成配置值：本线程操作快照优先，其次进程当前值。不回退到上面的启动期常量。"""
    pinned = getattr(_PIN, "values", None)
    if pinned is not None and key in pinned:
        return pinned[key]
    return os.environ.get(key, "")


def pin_operation(values: dict[str, str] | None = None) -> dict[str, str]:
    """为本线程固定一份集成配置快照（操作期间设置保存不再影响本线程）；返回快照供子线程继承。"""
    if values is None:
        values = snapshot()
    _PIN.values = values
    return values


def pinned_values() -> dict[str, str] | None:
    return getattr(_PIN, "values", None)


def snapshot() -> dict[str, str]:
    with _ENV_LOCK:
        return {key: os.environ.get(key, "") for key in INTEGRATION_KEYS}


def apply_integrations(updates: dict[str, str]) -> None:
    with _ENV_LOCK:
        os.environ.update(updates)


@contextmanager
def operation():
    if pinned_values() is not None:
        yield
        return
    pin_operation()
    try:
        yield
    finally:
        del _PIN.values


def subprocess_env() -> dict[str, str]:
    with _ENV_LOCK:
        env = os.environ.copy()
    if (values := pinned_values()) is not None:
        env.update(values)
    return env


def bailian() -> tuple[str, str]:
    """当前生效的百炼 API Key 与 Base URL（未配置端点时回退默认 dashscope 地址）。"""
    return (current("BAILIAN_API_KEY") or BAILIAN_API_KEY,
            current("BAILIAN_BASE_URL") or BAILIAN_BASE_URL)


BAILIAN_API_KEY = os.environ.get("BAILIAN_API_KEY", "")
BAILIAN_BASE_URL = (os.environ.get("BAILIAN_BASE_URL")
                    or "https://dashscope.aliyuncs.com/compatible-mode/v1")
OZON_CLIENT_ID = os.environ.get("OZON_CLIENT_ID", "")
OZON_API_KEY = os.environ.get("OZON_API_KEY", "")
SEERFAR_API_KEY = os.environ.get("SEERFAR_API_KEY", "")
OSS_ACCESS_KEY_ID = os.environ.get("OSS_ACCESS_KEY_ID", "")
OSS_ACCESS_KEY_SECRET = os.environ.get("OSS_ACCESS_KEY_SECRET", "")
OSS_BUCKET = os.environ.get("OSS_BUCKET", "")
OSS_ENDPOINT = os.environ.get("OSS_ENDPOINT", "")  # 不带协议，如 oss-cn-hangzhou.aliyuncs.com
PACKY_IMAGE_API_KEY = os.environ.get("PACKY_IMAGE_API_KEY", "")
PACKY_BASE_URL = os.environ.get("PACKY_BASE_URL", "")  # 如 https://cf.api.fan；调用时校验
# Seedream 为可选对比后端（IMAGE_BACKEND=seedream 启用）。
SEEDREAM_API_KEY = os.environ.get("SEEDREAM_API_KEY", "")
SEEDREAM_BASE_URL = os.environ.get("SEEDREAM_BASE_URL", "")  # 完整端点 .../api/v3/images/generations
