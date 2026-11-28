"""PyInstaller 单一入口：本地 HTTP 服务及原有 Python worker。"""
import runpy
import sys
from pathlib import Path

import runtime

WORKER_MODULES = {"content_agent", "image_worker", "listing_worker"}


def _run_script(raw_path: str, args: list[str]) -> None:
    script = Path(raw_path).resolve()
    vendor_root = (runtime.ASSET_ROOT / "vendor").resolve()
    if script.suffix != ".py" or not script.is_relative_to(vendor_root) or not script.is_file():
        raise SystemExit("仅允许执行应用内置 vendor 脚本")
    scripts = script.parent / "scripts"
    if scripts.is_dir():
        sys.path.insert(0, str(scripts))
    sys.argv = [str(script), *args]
    runpy.run_path(str(script), run_name="__main__")


def main() -> None:
    args = sys.argv[1:]
    if args[:1] == ["--worker-module"]:
        if len(args) < 2 or args[1] not in WORKER_MODULES:
            raise SystemExit("未知 worker 模块")
        sys.argv = [args[1], *args[2:]]
        runpy.run_module(args[1], run_name="__main__", alter_sys=True)
        return
    if args[:1] == ["--worker-script"]:
        if len(args) < 2:
            raise SystemExit("缺少 worker 脚本")
        _run_script(args[1], args[2:])
        return
    # vendor 自身的 OAuth 子进程使用 sys.executable + script 形式。
    if args and args[0].endswith(".py"):
        _run_script(args[0], args[1:])
        return
    sys.argv = ["review_server.py", *args]
    runpy.run_module("review_server", run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()
