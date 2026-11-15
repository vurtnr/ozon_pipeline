#!/usr/bin/env python3
"""简单选品任务的后台编排与状态恢复契约；外部服务全部 Mock。"""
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


def test_start_applies_defaults_and_runs_complete_flow_once(tmp_path, monkeypatch):
    monkeypatch.setattr(SR, "DATA", tmp_path / "data")
    monkeypatch.setattr(SR.threading, "Thread", ImmediateThread)
    monkeypatch.setattr(SI := SR.SI, "leaf_ids_for_category",
                        lambda category: ["leaf-1", "leaf-2"])
    rate_calls = []
    monkeypatch.setattr(SI, "fetch_cny_rub_rate",
                        lambda: rate_calls.append(1) or {
                            "timestamp": 1794715207, "cny_to_rub": 12.5})
    calls = []
    monkeypatch.setattr(SR.SFP, "run",
                        lambda *args, **kwargs: calls.append(("select", args, kwargs)) or {"kept": 1})
    monkeypatch.setattr(SR.SFP, "approve", lambda run_id: calls.append(("approve", run_id)))
    monkeypatch.setattr(SR.SA, "run", lambda run_id: calls.append(("source", run_id)))
    monkeypatch.setattr(SR.SYNC, "sync_run", lambda run_id: calls.append(("sync", run_id)))

    started = SR.start_selection({"category": "家用电器"})

    run_id = started["run_id"]
    assert rate_calls == [1]
    assert calls[0][0] == "select"
    assert calls[0][1][0] == ["leaf-1", "leaf-2"]
    assert calls[0][1][1] == run_id
    assert calls[0][2] == {
        "filters": {"price_min_rub": 312.5, "price_max_rub": 5000.0,
                    "weight_max_g": 500.0},
        "candidate_limit": 20,
    }
    assert calls[1:] == [("approve", run_id), ("source", run_id), ("sync", run_id)]
    status = SR.get_selection_status(run_id)
    assert status["state"] == "succeeded"
    assert status["message"] == "选品完成"
    assert SR.active_selection() is None
    saved = json.loads(
        (tmp_path / "data/runs" / run_id / "selection-input.json").read_text(encoding="utf-8"))
    assert saved["category"] == "家用电器"
    assert saved["price_min_cny"] == 25.0 and saved["price_max_cny"] == 400.0
    assert saved["candidate_count"] == 20
    assert saved["exchange_rate"] == {"timestamp": 1794715207, "cny_to_rub": 12.5}


def test_invalid_form_or_rate_failure_has_zero_external_selection(tmp_path, monkeypatch):
    monkeypatch.setattr(SR, "DATA", tmp_path / "data")
    monkeypatch.setattr(SR.SI, "leaf_ids_for_category", lambda category: ["leaf"])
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
    monkeypatch.setattr(SR.SI, "leaf_ids_for_category", lambda category: ["leaf"])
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
    monkeypatch.setattr(SR.SI, "leaf_ids_for_category", lambda category: ["leaf"])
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


def test_retry_resumes_failed_flow_without_repeating_completed_stages(tmp_path, monkeypatch):
    monkeypatch.setattr(SR, "DATA", tmp_path / "data")
    monkeypatch.setattr(SR, "_ACTIVE_RUN_ID", None)
    monkeypatch.setattr(SR.threading, "Thread", ImmediateThread)
    monkeypatch.setattr(SR.SI, "leaf_ids_for_category", lambda category: ["leaf"])
    monkeypatch.setattr(SR.SI, "fetch_cny_rub_rate",
                        lambda: {"timestamp": 1794715207, "cny_to_rub": 12.5})
    calls = []

    def select(leaf_ids, run_id, **kwargs):
        calls.append("select")
        (tmp_path / "data/runs" / run_id / "candidates.json").write_text("{}")
    def approve(run_id):
        calls.append("approve")
        (tmp_path / "data/runs" / run_id / "sourcing-approved.json").write_text("[]")
    monkeypatch.setattr(SR.SFP, "run", select)
    monkeypatch.setattr(SR.SFP, "approve", approve)
    monkeypatch.setattr(SR.SA, "run",
                        lambda run_id: (_ for _ in ()).throw(RuntimeError("source failed")))
    run_id = SR.start_selection({"category": "家用电器"})["run_id"]
    assert SR.get_selection_status(run_id)["state"] == "failed"

    def source(resume_id):
        calls.append("source")
        (tmp_path / "data/runs" / resume_id / "sourcing.json").write_text("[]")
    monkeypatch.setattr(SR.SA, "run", source)
    monkeypatch.setattr(SR.SYNC, "sync_run", lambda resume_id: calls.append("sync"))

    SR.retry_selection(run_id)

    assert calls == ["select", "approve", "source", "sync"]
    assert SR.get_selection_status(run_id)["state"] == "succeeded"


def test_system_exit_becomes_retryable_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(SR, "DATA", tmp_path / "data")
    monkeypatch.setattr(SR, "_ACTIVE_RUN_ID", None)
    monkeypatch.setattr(SR.threading, "Thread", ImmediateThread)
    monkeypatch.setattr(SR.SI, "leaf_ids_for_category", lambda category: ["leaf"])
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
