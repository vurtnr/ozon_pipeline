#!/usr/bin/env python3
"""简单中文选品任务：一次启动、后台编排与可恢复状态。"""
import json
import re
import threading
from datetime import datetime
from pathlib import Path

import selection_input as SI
import select_from_pool as SFP
import sourcing_agent as SA
import sync_to_db as SYNC

ROOT = Path(__file__).parent
DATA = ROOT / "data"
_LOCK = threading.Lock()
_ACTIVE_RUN_ID = None


class SelectionBusy(RuntimeError):
    """已有任务运行时拒绝重复启动。"""


def _run_dir(run_id: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9-]+", run_id or ""):
        raise SI.InputError("选品任务不存在")
    return DATA / "runs" / run_id


def _write_status(run_dir: Path, state: str, message: str, error_detail: str = ""):
    payload = {"run_id": run_dir.name, "state": state, "message": message,
               "updated_at": datetime.now().isoformat(timespec="seconds")}
    if error_detail:
        payload["error_detail"] = error_detail
    (run_dir / "selection-status.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _latest_running() -> str | None:
    runs = DATA / "runs"
    if not runs.exists():
        return None
    files = sorted(runs.glob("*/selection-status.json"),
                   key=lambda path: path.stat().st_mtime, reverse=True)
    for status_file in files:
        payload = json.loads(status_file.read_text(encoding="utf-8"))
        if payload.get("state") == "running":
            return status_file.parent.name
    return None


def get_selection_status(run_id: str) -> dict:
    status_file = _run_dir(run_id) / "selection-status.json"
    if not status_file.is_file():
        raise SI.InputError("选品任务不存在")
    payload = json.loads(status_file.read_text(encoding="utf-8"))
    if payload.get("state") == "running" and _ACTIVE_RUN_ID != run_id:
        _write_status(_run_dir(run_id), "failed", "任务已中断，请重新尝试",
                      "服务重启或后台任务中断")
        payload = json.loads(status_file.read_text(encoding="utf-8"))
    payload.pop("error_detail", None)
    return payload


def active_selection() -> str | None:
    return _ACTIVE_RUN_ID or _latest_running()


def _execute(run_dir: Path, criteria: dict):
    global _ACTIVE_RUN_ID
    run_id = run_dir.name
    try:
        _write_status(run_dir, "running", "正在分析商品")
        if not (run_dir / "candidates.json").exists():
            SFP.run(criteria["leaf_ids"], run_id, filters=criteria["filters"],
                    candidate_limit=criteria["candidate_count"])
        if not (run_dir / "sourcing-approved.json").exists():
            SFP.approve(run_id)
        _write_status(run_dir, "running", "正在匹配货源")
        if not (run_dir / "sourcing.json").exists():
            SA.run(run_id)
        SYNC.sync_run(run_id)
        _write_status(run_dir, "succeeded", "选品完成")
    except (Exception, SystemExit) as exc:
        _write_status(run_dir, "failed", "选品暂时未完成，请稍后重新尝试", str(exc))
    finally:
        with _LOCK:
            if _ACTIVE_RUN_ID == run_id:
                _ACTIVE_RUN_ID = None


def start_selection(form: dict) -> dict:
    """校验并启动一个任务；汇率失败时不创建 Run、不调用选品。"""
    global _ACTIVE_RUN_ID
    criteria = SI.parse_selection_form(form)
    with _LOCK:
        if _ACTIVE_RUN_ID is not None or _latest_running() is not None:
            raise SelectionBusy("已有选品任务正在进行，请等待完成")
    exchange_rate = SI.fetch_cny_rub_rate()
    criteria["exchange_rate"] = exchange_rate
    criteria["filters"] = SI.rub_filters(criteria, exchange_rate)
    run_id = "run-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    run_dir = _run_dir(run_id)
    with _LOCK:
        if _ACTIVE_RUN_ID is not None or _latest_running() is not None:
            raise SelectionBusy("已有选品任务正在进行，请等待完成")
        run_dir.mkdir(parents=True)
        (run_dir / "selection-input.json").write_text(
            json.dumps(criteria, ensure_ascii=False, indent=2), encoding="utf-8")
        _write_status(run_dir, "running", "正在准备选品")
        _ACTIVE_RUN_ID = run_id
        worker = threading.Thread(target=_execute, args=(run_dir, criteria), daemon=True)
    worker.start()
    return {"run_id": run_id, "message": "选品任务已启动"}


def retry_selection(run_id: str) -> dict:
    """从已完成的 artifact 后续跑失败任务，不重复付费选品或找货。"""
    global _ACTIVE_RUN_ID
    run_dir = _run_dir(run_id)
    if get_selection_status(run_id)["state"] != "failed":
        raise SI.InputError("当前任务不需要重新尝试")
    criteria = json.loads((run_dir / "selection-input.json").read_text(encoding="utf-8"))
    with _LOCK:
        if _ACTIVE_RUN_ID is not None:
            raise SelectionBusy("已有选品任务正在进行，请等待完成")
        _write_status(run_dir, "running", "正在重新尝试")
        _ACTIVE_RUN_ID = run_id
        worker = threading.Thread(target=_execute, args=(run_dir, criteria), daemon=True)
    worker.start()
    return {"run_id": run_id, "message": "正在重新尝试"}
