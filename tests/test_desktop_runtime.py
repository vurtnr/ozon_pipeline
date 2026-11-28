import os
import subprocess
import sys
from pathlib import Path


def test_desktop_runtime_seeds_writable_data_and_worker_commands():
    root = Path(__file__).resolve().parent.parent
    script = r'''
import os
import tempfile
from pathlib import Path

with tempfile.TemporaryDirectory() as directory:
    os.environ["OZON_RUNTIME_ROOT"] = directory
    import runtime
    assert runtime.ROOT == Path(directory).resolve()
    assert (runtime.DATA / "categories-leaf.json").is_file()
    assert not (runtime.DATA / "pipeline.db").exists()
    command = runtime.module_command("content_agent")
    assert Path(command[-1]).name == "content_agent.py"
    assert Path(command[-1]).is_file()
print("PASS：桌面数据目录初始化与 worker 入口可用")
'''
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=root,
        env={**os.environ, "PYTHONPATH": str(root)},
        capture_output=True, text=True, timeout=20,
    )
    assert result.returncode == 0, result.stdout + result.stderr
