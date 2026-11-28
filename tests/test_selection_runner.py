#!/usr/bin/env python3
"""简单选品任务的后台编排与状态恢复契约；外部服务全部 Mock。

user-decided 2026-11-16：榜单生成后暂停（awaiting_selection），人工勾选确认后才找货。
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import selection_runner as SR


class ImmediateThread:
    def __init__(self, target=None, args=(), daemon=None, **kwargs):
        self.target = target
        self.args = args

    def start(self):
        self.target(*self.args)


def _start_mocks(monkeypatch, calls):
    monkeypatch.setattr(SI := SR.SI, "enabled_leaf_ids",
                        lambda: ["leaf-1", "leaf-2"])
    monkeypatch.setattr(SI, "fetch_cny_rub_rate",
                        lambda: {"timestamp": 1794715207, "cny_to_rub": 12.5})

    def select(leaf_ids, run_id, **kwargs):
        calls.append(("select", leaf_ids, run_id, kwargs))
        (SR.DATA / "runs" / run_id / "candidates.json").write_text(
            json.dumps({"candidates": [{"ozonId": "1", "query": "商品1",
                                        "imageUrl": "https://img/1.jpg"}]}))
    monkeypatch.setattr(SR.SFP, "run", select)

    def approve(run_id, ozon_ids=None):
        calls.append(("approve", run_id, ozon_ids))
        (SR.DATA / "runs" / run_id / "sourcing-approved.json").write_text("[]")
        return {"run_id": run_id, "inserted": len(ozon_ids or []), "skipped": 0}
    monkeypatch.setattr(SR.SFP, "approve", approve)
    monkeypatch.setattr(SR.SA, "run", lambda run_id: calls.append(("source", run_id)))
    monkeypatch.setattr(SR.SYNC, "sync_run", lambda run_id: calls.append(("sync", run_id)))


def test_start_pauses_at_hot_list_for_manual_selection(tmp_path, monkeypatch):
    monkeypatch.setattr(SR, "DATA", tmp_path / "data")
    monkeypatch.setattr(SR, "_ACTIVE_RUN_ID", None)
    monkeypatch.setattr(SR.threading, "Thread", ImmediateThread)
    calls = []
    _start_mocks(monkeypatch, calls)

    started = SR.start_selection({})

    run_id = started["run_id"]
    assert calls[0][0] == "select"
    assert calls[0][1] == ["leaf-1", "leaf-2"]
    assert calls[0][2] == run_id
    assert calls[0][3] == {
        "filters": {"price_min_rub": 312.5, "price_max_rub": 5000.0,
                    "weight_max_g": 500.0, "listing_months": 3,
                    "seller_type": 1, "fulfillment": "RFBS"},
        "candidate_limit": 20,
    }
    assert [c[0] for c in calls] == ["select"]  # 未确认不得 approve/找货
    status = SR.get_selection_status(run_id)
    assert status["state"] == "awaiting_selection"
    assert "挑选" in status["message"]
    assert SR.active_selection() == run_id  # 刷新页面可恢复榜单
    assert SR.selection_candidates(run_id)[0]["ozonId"] == "1"
    saved = json.loads(
        (tmp_path / "data/runs" / run_id / "selection-input.json").read_text(encoding="utf-8"))
    assert "category" not in saved
    assert saved["price_min_cny"] == 25.0 and saved["price_max_cny"] == 400.0
    assert saved["candidate_count"] == 20
    assert saved["gross_margin_min"] is None and saved["return_rate_max"] is None
    assert saved["listing_months"] == 3 and saved["seller_type"] == 1
    assert saved["fulfillment"] == "RFBS"
    assert saved["sales_growth_min"] is None and saved["sales_growth_max"] is None
    assert saved["exchange_rate"] == {"timestamp": 1794715207, "cny_to_rub": 12.5}


def test_confirm_selection_runs_sourcing_to_success(tmp_path, monkeypatch):
    monkeypatch.setattr(SR, "DATA", tmp_path / "data")
    monkeypatch.setattr(SR, "_ACTIVE_RUN_ID", None)
    monkeypatch.setattr(SR.threading, "Thread", ImmediateThread)
    calls = []
    _start_mocks(monkeypatch, calls)
    run_id = SR.start_selection({})["run_id"]

    result = SR.confirm_selection(run_id, ["1"])

    assert result["inserted"] == 1
    # user-decided 2026-11-17：找货后停下等用户选货源+批量生图，不再自动 run_queue
    assert [c[0] for c in calls] == ["select", "approve", "source", "sync"]
    assert calls[1] == ("approve", run_id, ["1"])
    assert SR.get_selection_status(run_id)["state"] == "succeeded"
    assert SR.active_selection() is None


def test_confirm_rejects_empty_selection_or_wrong_state(tmp_path, monkeypatch):
    monkeypatch.setattr(SR, "DATA", tmp_path / "data")
    monkeypatch.setattr(SR, "_ACTIVE_RUN_ID", None)
    monkeypatch.setattr(SR.threading, "Thread", ImmediateThread)
    calls = []
    _start_mocks(monkeypatch, calls)
    run_id = SR.start_selection({})["run_id"]

    with pytest.raises(SR.SI.InputError, match="勾选"):
        SR.confirm_selection(run_id, [])
    SR.confirm_selection(run_id, ["1"])
    with pytest.raises(SR.SI.InputError, match="等待挑选"):
        SR.confirm_selection(run_id, ["1"])  # 已 succeeded，不可重复确认


def test_confirm_all_skipped_stays_awaiting_without_tasks(tmp_path, monkeypatch):
    monkeypatch.setattr(SR, "DATA", tmp_path / "data")
    monkeypatch.setattr(SR, "_ACTIVE_RUN_ID", None)
    monkeypatch.setattr(SR.threading, "Thread", ImmediateThread)
    calls = []
    _start_mocks(monkeypatch, calls)
    run_id = SR.start_selection({})["run_id"]
    def approve_all_skipped(run_id, ozon_ids=None):
        (SR.DATA / "runs" / run_id / "sourcing-approved.json").write_text("[]")
        return {"inserted": 0, "skipped": 1}
    monkeypatch.setattr(SR.SFP, "approve", approve_all_skipped)

    with pytest.raises(SR.SI.InputError, match="已在库或已毙"):
        SR.confirm_selection(run_id, ["1"])

    assert SR.get_selection_status(run_id)["state"] == "awaiting_selection"
    assert not (tmp_path / "data/runs" / run_id / "sourcing-approved.json").exists()
    assert SR.active_selection() == run_id


def test_invalid_form_or_rate_failure_has_zero_external_selection(tmp_path, monkeypatch):
    monkeypatch.setattr(SR, "DATA", tmp_path / "data")
    monkeypatch.setattr(SR.SI, "enabled_leaf_ids", lambda: ["leaf"])
    rate_calls = []
    monkeypatch.setattr(SR.SI, "fetch_cny_rub_rate", lambda: rate_calls.append(1))

    with pytest.raises(SR.SI.InputError, match="售价下限"):
        SR.start_selection({"category": "家用电器",
                            "price_min_cny": "400", "price_max_cny": "25"})
    assert rate_calls == []

    def rate_failed():
        raise SR.SI.ExchangeRateUnavailable("汇率暂不可用，请稍后重试")
    monkeypatch.setattr(SR.SI, "fetch_cny_rub_rate", rate_failed)
    monkeypatch.setattr(SR.SFP, "run", lambda *a, **k: pytest.fail("汇率失败不得选品"))
    with pytest.raises(SR.SI.ExchangeRateUnavailable, match="汇率暂不可用"):
        SR.start_selection({"category": "家用电器"})
    assert not (tmp_path / "data/runs").exists()


class IdleThread:
    def __init__(self, **kwargs):
        pass

    def start(self):
        pass


def test_duplicate_start_is_rejected_before_another_rate_request(tmp_path, monkeypatch):
    monkeypatch.setattr(SR, "DATA", tmp_path / "data")
    monkeypatch.setattr(SR, "_ACTIVE_RUN_ID", None)
    monkeypatch.setattr(SR.threading, "Thread", IdleThread)
    monkeypatch.setattr(SR.SI, "enabled_leaf_ids", lambda: ["leaf"])
    rate_calls = []
    monkeypatch.setattr(SR.SI, "fetch_cny_rub_rate",
                        lambda: rate_calls.append(1) or {
                            "timestamp": 1794715207, "cny_to_rub": 12.5})

    SR.start_selection({"category": "家用电器"})
    with pytest.raises(SR.SelectionBusy, match="已有选品任务"):
        SR.start_selection({"category": "家用电器"})
    assert rate_calls == [1]


def test_failed_flow_has_chinese_status_without_internal_detail(tmp_path, monkeypatch):
    monkeypatch.setattr(SR, "DATA", tmp_path / "data")
    monkeypatch.setattr(SR, "_ACTIVE_RUN_ID", None)
    monkeypatch.setattr(SR.threading, "Thread", ImmediateThread)
    monkeypatch.setattr(SR.SI, "enabled_leaf_ids", lambda: ["leaf"])
    monkeypatch.setattr(SR.SI, "fetch_cny_rub_rate",
                        lambda: {"timestamp": 1794715207, "cny_to_rub": 12.5})
    monkeypatch.setattr(SR.SFP, "run",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("technical secret")))

    run_id = SR.start_selection({"category": "家用电器"})["run_id"]

    status = SR.get_selection_status(run_id)
    assert status["state"] == "failed"
    assert status["message"] == "选品暂时未完成，请稍后重新尝试"
    assert "technical secret" not in json.dumps(status)
    assert SR.active_selection() is None


def test_retry_resumes_failed_sourcing_without_repeating_selection(tmp_path, monkeypatch):
    monkeypatch.setattr(SR, "DATA", tmp_path / "data")
    monkeypatch.setattr(SR, "_ACTIVE_RUN_ID", None)
    monkeypatch.setattr(SR.threading, "Thread", ImmediateThread)
    calls = []
    _start_mocks(monkeypatch, calls)
    run_id = SR.start_selection({})["run_id"]
    monkeypatch.setattr(SR.SA, "run",
                        lambda rid: calls.append(("source", rid))
                        or (_ for _ in ()).throw(RuntimeError("source failed")))
    SR.confirm_selection(run_id, ["1"])  # 异常被编排层捕获落 failed
    assert SR.get_selection_status(run_id)["state"] == "failed"

    def source(resume_id):
        calls.append(("source", resume_id))
        (tmp_path / "data/runs" / resume_id / "sourcing.json").write_text("[]")
    monkeypatch.setattr(SR.SA, "run", source)

    SR.retry_selection(run_id)

    assert [c[0] for c in calls] == ["select", "approve", "source", "source", "sync"]
    assert SR.get_selection_status(run_id)["state"] == "succeeded"


def test_system_exit_becomes_retryable_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(SR, "DATA", tmp_path / "data")
    monkeypatch.setattr(SR, "_ACTIVE_RUN_ID", None)
    monkeypatch.setattr(SR.threading, "Thread", ImmediateThread)
    monkeypatch.setattr(SR.SI, "enabled_leaf_ids", lambda: ["leaf"])
    monkeypatch.setattr(SR.SI, "fetch_cny_rub_rate",
                        lambda: {"timestamp": 1794715207, "cny_to_rub": 12.5})
    monkeypatch.setattr(SR.SFP, "run",
                        lambda *a, **k: (_ for _ in ()).throw(SystemExit("missing artifact")))

    run_id = SR.start_selection({"category": "家用电器"})["run_id"]

    status = SR.get_selection_status(run_id)
    assert status["state"] == "failed"
    assert "missing artifact" not in json.dumps(status)


def test_interrupted_running_task_is_recovered_as_retryable(tmp_path, monkeypatch):
    monkeypatch.setattr(SR, "DATA", tmp_path / "data")
    monkeypatch.setattr(SR, "_ACTIVE_RUN_ID", None)
    run_dir = tmp_path / "data/runs/run-interrupted"
    run_dir.mkdir(parents=True)
    (run_dir / "selection-status.json").write_text(json.dumps({
        "run_id": "run-interrupted", "state": "running", "message": "正在分析商品",
    }), encoding="utf-8")
    (run_dir / "selection-input.json").write_text(json.dumps({
        "leaf_ids": ["leaf"], "filters": {}, "candidate_count": 20,
    }), encoding="utf-8")
    for name in ("candidates.json", "sourcing-approved.json", "sourcing.json"):
        (run_dir / name).write_text("[]", encoding="utf-8")

    assert SR.active_selection() == "run-interrupted"
    status = SR.get_selection_status("run-interrupted")
    assert status["state"] == "failed"
    assert status["message"] == "任务已中断，请重新尝试"

    monkeypatch.setattr(SR.threading, "Thread", ImmediateThread)
    monkeypatch.setattr(SR.SYNC, "sync_run", lambda run_id: None)
    SR.retry_selection("run-interrupted")
    assert SR.get_selection_status("run-interrupted")["state"] == "succeeded"


def test_confirm_without_candidates_file_is_user_error(tmp_path, monkeypatch):
    """P2 回归：榜单文件缺失时给中文 400，不得裸抛 FileNotFoundError。"""
    monkeypatch.setattr(SR, "DATA", tmp_path / "data")
    monkeypatch.setattr(SR, "_ACTIVE_RUN_ID", None)
    monkeypatch.setattr(SR.threading, "Thread", ImmediateThread)
    calls = []
    _start_mocks(monkeypatch, calls)
    run_id = SR.start_selection({})["run_id"]
    (tmp_path / "data/runs" / run_id / "candidates.json").unlink()

    with pytest.raises(SR.SI.InputError, match="榜单尚未生成"):
        SR.confirm_selection(run_id, ["1"])


def test_credit_fuse_shows_actionable_message(tmp_path, monkeypatch):
    """日熔断是可行动错误：不得吞进通用文案（2026-11-16 用户报障）。"""
    monkeypatch.setattr(SR, "DATA", tmp_path / "data")
    monkeypatch.setattr(SR, "_ACTIVE_RUN_ID", None)
    monkeypatch.setattr(SR.threading, "Thread", ImmediateThread)
    monkeypatch.setattr(SR.SI, "enabled_leaf_ids", lambda: ["leaf"])
    monkeypatch.setattr(SR.SI, "fetch_cny_rub_rate",
                        lambda: {"timestamp": 1794715207, "cny_to_rub": 12.5})
    monkeypatch.setattr(SR.SFP, "run", lambda *a, **k: (_ for _ in ()).throw(
        SR.SF.CreditFuseError("日熔断：今日已 330 + 本次 10 > 上限 330")))

    run_id = SR.start_selection({})["run_id"]

    status = SR.get_selection_status(run_id)
    assert status["state"] == "failed"
    assert status["message"] == "今日选品积分已用完（每日上限），请明日 08:00 后重试"
    # 内部数字不露给用户：只断言 message（run_id 时间戳可能巧合含 330，属时间 flaky）
    assert "330" not in status["message"]


def test_rate_limit_shows_actionable_message(tmp_path, monkeypatch):
    """429 限流是可行动错误：不得吞进通用文案（2026-11-16 用户报障）。"""
    monkeypatch.setattr(SR, "DATA", tmp_path / "data")
    monkeypatch.setattr(SR, "_ACTIVE_RUN_ID", None)
    monkeypatch.setattr(SR.threading, "Thread", ImmediateThread)
    monkeypatch.setattr(SR.SI, "enabled_leaf_ids", lambda: ["leaf"])
    monkeypatch.setattr(SR.SI, "fetch_cny_rub_rate",
                        lambda: {"timestamp": 1794715207, "cny_to_rub": 12.5})
    monkeypatch.setattr(SR.SFP, "run", lambda *a, **k: (_ for _ in ()).throw(
        SR.SF.urllib.error.HTTPError("u", 429, "rate", {}, None)))

    run_id = SR.start_selection({})["run_id"]

    status = SR.get_selection_status(run_id)
    assert status["state"] == "failed"
    assert "限流" in status["message"]
    assert status["message"] != "选品暂时未完成，请稍后重新尝试"


def test_missing_config_shows_actionable_message(tmp_path, monkeypatch):
    """缺配置是可行动错误：不得吞进通用「稍后重试」文案（2026-11-20 用户报障）。"""
    monkeypatch.setattr(SR, "DATA", tmp_path / "data")
    monkeypatch.setattr(SR, "_ACTIVE_RUN_ID", None)
    monkeypatch.setattr(SR.threading, "Thread", ImmediateThread)
    monkeypatch.setattr(SR.SI, "enabled_leaf_ids", lambda: ["leaf"])
    monkeypatch.setattr(SR.SI, "fetch_cny_rub_rate",
                        lambda: {"timestamp": 1794715207, "cny_to_rub": 12.5})
    monkeypatch.setattr(SR.SF, "SEERFAR_API_KEY", "")
    monkeypatch.setenv("SEERFAR_API_KEY", "")
    monkeypatch.setattr(SR.SFP, "run", lambda *a, **k: SR.SF.quota())

    run_id = SR.start_selection({})["run_id"]

    status = SR.get_selection_status(run_id)
    assert status["state"] == "failed"
    assert "未配置" in status["message"]
    assert status["needs_seerfar_key"] is True
    assert status["message"] != "选品暂时未完成，请稍后重新尝试"
