#!/usr/bin/env python3
"""简单中文选品任务：一次启动、后台编排与可恢复状态。"""
import json
import re
import threading
import urllib.error
from datetime import datetime
from pathlib import Path

import selection_input as SI
import select_from_pool as SFP
import seerfar_client as SF
import sourcing_agent as SA
import config
import sync_to_db as SYNC

from runtime import ROOT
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
    status_file = run_dir / "selection-status.json"
    temporary = status_file.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(status_file)
    event = {key: payload[key] for key in ("state", "message", "updated_at")}
    with (run_dir / "selection-log.jsonl").open("a", encoding="utf-8") as log:
        log.write(json.dumps(event, ensure_ascii=False) + "\n")


def _latest_by_states(states: tuple) -> str | None:
    runs = DATA / "runs"
    if not runs.exists():
        return None
    files = sorted(runs.glob("*/selection-status.json"),
                   key=lambda path: path.stat().st_mtime, reverse=True)
    for status_file in files:
        payload = json.loads(status_file.read_text(encoding="utf-8"))
        if payload.get("state") in states:
            return status_file.parent.name
    return None


def _latest_running() -> str | None:
    return _latest_by_states(("running",))


def get_selection_status(run_id: str) -> dict:
    status_file = _run_dir(run_id) / "selection-status.json"
    if not status_file.is_file():
        raise SI.InputError("选品任务不存在")
    payload = json.loads(status_file.read_text(encoding="utf-8"))
    if payload.get("state") == "running" and _ACTIVE_RUN_ID != run_id:
        _write_status(_run_dir(run_id), "failed", "任务已中断，请重新尝试",
                      "服务重启或后台任务中断")
        payload = json.loads(status_file.read_text(encoding="utf-8"))
    return _public_status(payload, status_file.parent)


def _public_status(payload: dict, run_dir: Path) -> dict:
    detail = payload.pop("error_detail", "")
    if payload["state"] == "failed" and detail.split("，", 1)[0] == "未配置 SEERFAR_API_KEY":
        needs_key = not (config.current("SEERFAR_API_KEY") or SF.SEERFAR_API_KEY).strip()
        payload["needs_seerfar_key"] = needs_key
        payload["message"] = ("尚未配置 Seerfar API Key。保存后可重试此任务。" if needs_key
                              else "Seerfar API Key 已保存，可以重试此任务。")
    if payload["state"] in ("succeeded", "sourcing_failed"):
        sourcing = _read_sourcing(run_dir)
        if sourcing:
            payload["state"], payload["message"] = sourcing_outcome(sourcing)
    return payload


def active_selection() -> str | None:
    # awaiting_selection 也需恢复：刷新页面后回到热销榜单继续挑选
    return _ACTIVE_RUN_ID or _latest_by_states(("running", "awaiting_selection"))


def list_selections() -> list[dict]:
    runs = DATA / "runs"
    if not runs.exists():
        return []
    files = sorted(runs.glob("*/selection-status.json"),
                   key=lambda path: path.stat().st_mtime, reverse=True)
    return [_public_status(json.loads(path.read_text(encoding="utf-8")), path.parent)
            | {"has_result": (path.parent / "candidates.json").is_file()}
            for path in files]


def _read_sourcing(run_dir: Path) -> list[dict]:
    path = run_dir / "sourcing.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []


def sourcing_failure_message(error: str) -> str:
    if "AppKey 已过期" in error or "AppKeyExpired" in error:
        return "1688 AppKey 已过期，请重新配置"
    if "AK 未就绪" in error or "AK 未配置" in error:
        return "1688 找货授权未配置或不可用，请完成 1688 授权后重新图搜。"
    if error == "1688 授权检查失败":
        return "无法检查 1688 找货授权，请检查本地服务配置后重新图搜。"
    if error.startswith("VL 识别失败"):
        return "主图识别失败，请检查百炼模型配置后重新图搜。"
    return "找货查询失败，请稍后重试"


def sourcing_outcome(sourcing: list[dict]) -> tuple[str, str]:
    total = len(sourcing)
    failed = sum(1 for item in sourcing if not item.get("ok") and item.get("error"))
    if total and failed == total:
        return "sourcing_failed", f"找货失败（{failed}/{total} 个商品）"
    if failed:
        return "succeeded", f"找货已结束，{failed}/{total} 个商品找货失败"
    return "succeeded", "找货已结束，请查看货源结果"


def selection_log(run_id: str) -> dict:
    run_dir = _run_dir(run_id)
    status = get_selection_status(run_id)
    log_file = run_dir / "selection-log.jsonl"
    events = []
    if log_file.exists():
        for line in log_file.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    if not events:
        events = [status]
    sourcing = _read_sourcing(run_dir)
    failures = []
    for item in sourcing:
        error = str(item.get("error") or "")
        if not item.get("ok") and error:
            failures.append({"ozonId": item.get("ozonId"),
                             "query": item.get("query") or "未命名商品",
                             "message": sourcing_failure_message(error)})
    return {"run_id": run_id, "status": status, "events": events,
            "failures": failures,
            "has_result": (run_dir / "candidates.json").is_file()}


def selection_candidates(run_id: str) -> list[dict]:
    run_dir = _run_dir(run_id)
    candidates_file = run_dir / "candidates.json"
    if not candidates_file.is_file():
        raise SI.InputError("热销榜单尚未生成")
    return json.loads(candidates_file.read_text(encoding="utf-8"))["candidates"]


def _sourcing_phase(run_dir: Path, run_id: str):
    _write_status(run_dir, "running", "正在匹配货源")
    if not (run_dir / "sourcing.json").exists():
        SA.run(run_id)
    SYNC.sync_run(run_id)
    # user-decided 2026-11-17：找货后停下，结果页选货源+批量按钮触发生图
    _write_status(run_dir, *sourcing_outcome(_read_sourcing(run_dir)))


@config.operation()
def _execute(run_dir: Path, criteria: dict):
    global _ACTIVE_RUN_ID
    run_id = run_dir.name
    try:
        _write_status(run_dir, "running", "正在分析商品")
        message = "热销榜单已生成，请挑选需要找货的商品"
        if not (run_dir / "candidates.json").exists():
            result = SFP.run(None, run_id, filters=criteria["filters"],
                             candidate_limit=criteria["candidate_count"])
            message = result.get("shortfall") or message
        if not (run_dir / "sourcing-approved.json").exists():
            # user-decided 2026-11-16：榜单生成后停下，等人工挑选再找货
            _write_status(run_dir, "awaiting_selection", message)
            return
        _sourcing_phase(run_dir, run_id)
    except (Exception, SystemExit) as exc:
        _write_status(run_dir, "failed", _failure_message(exc), str(exc))
    finally:
        with _LOCK:
            if _ACTIVE_RUN_ID == run_id:
                _ACTIVE_RUN_ID = None


@config.operation()
def _execute_sourcing(run_dir: Path):
    global _ACTIVE_RUN_ID
    run_id = run_dir.name
    try:
        _sourcing_phase(run_dir, run_id)
    except (Exception, SystemExit) as exc:
        _write_status(run_dir, "failed", _failure_message(exc), str(exc))
    finally:
        with _LOCK:
            if _ACTIVE_RUN_ID == run_id:
                _ACTIVE_RUN_ID = None


def _failure_message(exc) -> str:
    if isinstance(exc, SF.CreditFuseError):
        return "今日选品积分已用完（每日上限），请明日 08:00 后重试"
    if isinstance(exc, urllib.error.HTTPError) and exc.code == 429:
        return "选品接口限流（请求过密），请稍后重新尝试"
    if isinstance(exc, SF.MissingAPIKeyError):
        return "尚未配置 Seerfar API Key。保存后可重试此任务。"
    return "选品暂时未完成，请稍后重新尝试"


def confirm_selection(run_id: str, ozon_ids: list[str], *, restrictions_checked: bool = False) -> dict:
    """人工挑选确认后启动找货；一次性执行，补选需新任务（缓存命中不重复扣费）。"""
    global _ACTIVE_RUN_ID
    run_dir = _run_dir(run_id)
    with _LOCK:
        if get_selection_status(run_id)["state"] != "awaiting_selection":
            raise SI.InputError("当前任务不在等待挑选状态")
        if not ozon_ids:
            raise SI.InputError("请先勾选需要找货的商品")
        if not (run_dir / "candidates.json").is_file():
            raise SI.InputError("热销榜单尚未生成")
        if restrictions_checked is not True:
            raise SI.InputError("请核对所选候选的店铺和配送限制，再确认找货")
        if _ACTIVE_RUN_ID is not None:
            raise SelectionBusy("已有选品任务正在进行，请等待完成")
        result = SFP.approve(run_id, ozon_ids, restrictions_checked=True)
        if result["inserted"] == 0:
            (run_dir / "sourcing-approved.json").unlink(missing_ok=True)
            raise SI.InputError("所选商品已在库或已毙，请重新挑选")
        _write_status(run_dir, "running", "正在匹配货源")
        _ACTIVE_RUN_ID = run_id
        worker = threading.Thread(target=_execute_sourcing, args=(run_dir,), daemon=True)
    worker.start()
    return {"run_id": run_id, "message": "找货任务已启动",
            "inserted": result["inserted"], "skipped": result["skipped"]}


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
