"""桌面/源码共用的资源路径与受控子进程入口。"""
import os
import shutil
import sys
from pathlib import Path

ASSET_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
ROOT = Path(os.environ.get("OZON_RUNTIME_ROOT", ASSET_ROOT)).expanduser().resolve()
DATA = ROOT / "data"
SEED_FILES = (
    "categories-leaf.json",
    "category-tree-ru.json",
    "selection-whitelist.json",
)


def _prepare_runtime() -> None:
    for directory in (DATA / "gen", DATA / "runs", DATA / "attr-cache", DATA / "specs"):
        directory.mkdir(parents=True, exist_ok=True)
    if ROOT == ASSET_ROOT:
        return
    for name in SEED_FILES:
        source = ASSET_ROOT / "data" / name
        target = DATA / name
        if source.is_file() and not target.exists():
            shutil.copy2(source, target)
    if getattr(sys, "frozen", False):
        os.environ["PATH"] = str(ASSET_ROOT) + os.pathsep + os.environ.get("PATH", "")


def module_command(module: str) -> list[str]:
    """冻結后通过桌面入口执行已有 worker，不依赖系统 Python。"""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--worker-module", module]
    return [sys.executable, str(ASSET_ROOT / f"{module}.py")]


def script_command(script: Path) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--worker-script", str(script)]
    return [sys.executable, str(script)]


_prepare_runtime()
