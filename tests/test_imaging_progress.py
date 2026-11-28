#!/usr/bin/env python3
"""生图进度契约：IW 逐 slot 回调（失败/缺 slot/only/异常）+ IQ.progress/batch_progress 诊断边界。"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import image_worker as IW
import imaging_queue as IQ


def _row(state, metrics=None, pid=1):
    return {"id": pid, "state": state,
            "metrics_json": None if metrics is None
            else json.dumps(metrics, ensure_ascii=False)}


def test_progress_legacy_and_interrupted():
    # 旧 review_pending：按已落库 images 显示历史完成，不要求重生
    p = IQ.progress(_row("review_pending",
                         {"images": [f"slot{i}.png" for i in range(1, 10)]}))
    assert p["stage"] == "completed" and p["completed"] == 9 and p["total"] == 9
    assert p["failed"] == 0 and p["percent"] == 100
    # 旧 imaging 不在活动集合：中断而非假装在跑；无持久化计数不依据旧文件猜
    p = IQ.progress(_row("imaging", {"images": ["slot1.png"]}))
    assert p["stage"] == "interrupted" and p["completed"] == 0 and p["percent"] == 0
    # 有持久化计数则保留
    ip = {"stage": "images", "completed": 4, "total": 9, "failed": 1}
    p = IQ.progress(_row("imaging", {"imaging_progress": ip}))
    assert p["stage"] == "interrupted" and (p["completed"], p["failed"]) == (4, 1)
    assert p["percent"] == 44
    # 活动 imaging：content 阶段 0/9 且明确文案；images 阶段按计数
    p = IQ.progress(_row("imaging", {"imaging_progress": {
        "stage": "content", "completed": 0, "total": 9, "failed": 0}}), active=True)
    assert p["stage"] == "content" and p["percent"] == 0 and "文案" in p["message"]
    p = IQ.progress(_row("imaging", {"imaging_progress": ip}), active=True)
    assert p["stage"] == "images" and p["percent"] == 44
    # 失败留痕 / 毙品 / 排队
    assert IQ.progress(_row("imaging", {"imaging_error": "x"}))["stage"] == "failed"
    assert IQ.progress(_row("dead", {}))["stage"] == "failed"
    assert IQ.progress(_row("sourced", {}))["stage"] == "queued"


def test_progress_safe_on_corrupt_and_zero_denominator():
    assert IQ.progress({"id": 1, "state": "sourced",
                        "metrics_json": "{corrupt"})["percent"] == 0
    p = IQ.progress(_row("review_pending", {"images": []}))
    assert p["percent"] == 100 and p["total"] == 0
    p = IQ.progress(_row("imaging", {"imaging_progress": {
        "stage": "images", "completed": 0, "total": 0, "failed": 0}}), active=True)
    assert p["percent"] == 0
    # 诊断不回显上游原文，且 JSON 安全
    p = IQ.progress(_row("imaging", {"imaging_error": "HTTP 403: upstream secret body"}))
    assert "upstream" not in p["message"]
    json.dumps(p, ensure_ascii=False)


def test_batch_progress_recovery_mix():
    """父端恢复场景：legacy review_pending 9 图 + 活动中 3/9（1 失败）。"""
    legacy = IQ.progress(_row("review_pending", {
        "images": [f"slot{i}.png" for i in range(1, 10)]}, pid=14))
    active = IQ.progress(_row("imaging", {"imaging_progress": {
        "stage": "images", "completed": 3, "total": 9, "failed": 1}}, pid=15), active=True)
    b = IQ.batch_progress([{"pid": 14, "state": "review_pending", "progress": legacy},
                           {"pid": 15, "state": "imaging", "progress": active}])
    assert b["started"] is True and b["total_products"] == 2
    assert b["completed_products"] == 1 and b["failed_products"] == 0
    assert b["completed_images"] == 12 and b["total_images"] == 18
    assert b["failed_images"] == 1
    assert b["current_pid"] == 15 and b["percent"] == 67
    json.dumps(b, ensure_ascii=False)


def test_batch_progress_empty_failed_and_queued():
    b = IQ.batch_progress([])
    assert b["started"] is False and b["percent"] == 0 and b["total_products"] == 0
    done = IQ.progress(_row("review_pending", {"imaging_progress": {
        "stage": "completed", "completed": 9, "total": 9, "failed": 2}}))
    failed = IQ.progress(_row("imaging", {"imaging_error": "x", "imaging_progress": {
        "stage": "failed", "completed": 9, "total": 9, "failed": 9}}))
    queued = IQ.progress(_row("sourced", {}))
    b = IQ.batch_progress([{"pid": 1, "state": "review_pending", "progress": done},
                           {"pid": 2, "state": "imaging", "progress": failed},
                           {"pid": 3, "state": "sourced", "progress": queued}])
    # 失败终结算处理完成：2/3 品终结 → 67%，不伪造成功图片
    assert b["percent"] == 67 and b["failed_products"] == 1 and b["current_pid"] is None
    b2 = IQ.batch_progress([{"pid": 1, "state": "review_pending", "progress": done},
                            {"pid": 2, "state": "imaging", "progress": failed}])
    assert b2["percent"] == 100 and b2["failed_images"] == 11


def test_interrupted_batch_does_not_claim_it_is_still_generating():
    item = IQ.progress(_row('imaging', {'imaging_progress': {
        'stage': 'images', 'completed': 4, 'total': 9, 'failed': 0}}), active=False)
    batch = IQ.batch_progress([{'pid': 1, 'state': 'imaging', 'progress': item}])
    assert batch['current_pid'] is None and batch['percent'] == 44
    assert '中断' in batch['message']


@pytest.fixture()
def gen_env(tmp_path, monkeypatch):
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps({
        "_meta": {"prompt_version": "packy-v1"},
        "slots": [{"slot": f"slot{i}"} for i in range(1, 10)]}), encoding="utf-8")
    monkeypatch.setattr(IW, "build_main_prompt", lambda s, a: "p")
    monkeypatch.setattr(IW, "build_direction_prompt", lambda s, a=None: "p")

    def fake_api(prompt, source, out):
        if out.name == "slot3.png":
            raise RuntimeError("boom")
        out.write_bytes(b"png")
        return {"cost_usd": 0.5}
    monkeypatch.setattr(IW, "call_api", fake_api)
    return spec_path


def test_callback_counts_every_slot_including_failure(gen_env, tmp_path):
    seen = []
    records = IW.generate_slots(str(gen_env), "ref.jpg", tmp_path / "gen",
                                on_progress=lambda c, t, f: seen.append((c, t, f)))
    assert seen == [(i, 9, 1 if i >= 3 else 0) for i in range(1, 10)]
    assert sum(r["ok"] for r in records) == 8  # 失败不算成功


def test_callback_only_and_missing_slot(gen_env, tmp_path):
    seen = []
    IW.generate_slots(str(gen_env), "ref.jpg", tmp_path / "g1", only={"slot2"},
                      on_progress=lambda c, t, f: seen.append((c, t, f)))
    assert seen == [(1, 1, 0)]  # only 时 total 仅该请求 slot 数
    spec = json.loads(gen_env.read_text(encoding="utf-8"))
    spec["slots"] = [s for s in spec["slots"] if s["slot"] != "slot2"]
    gen_env.write_text(json.dumps(spec), encoding="utf-8")
    seen = []
    records = IW.generate_slots(str(gen_env), "ref.jpg", tmp_path / "g2",
                                on_progress=lambda c, t, f: seen.append((c, t, f)))
    assert seen[-1] == (9, 9, 2)  # slot2 缺编排 + slot3 失败都计入
    bad = next(r for r in records if r["slot"] == "slot2")
    assert not bad["ok"] and "未编排" in bad["error"]


def test_callback_exception_not_swallowed_as_model_error(gen_env, tmp_path):
    def bad_cb(c, t, f):
        raise ValueError("progress write failed")
    with pytest.raises(ValueError):
        IW.generate_slots(str(gen_env), "ref.jpg", tmp_path / "gen", on_progress=bad_cb)
    assert (tmp_path / "gen/slot1.png").exists()  # 已生成图不被记成失败（避免误重生收费）


def test_no_callback_still_compatible(gen_env, tmp_path):
    records = IW.generate_slots(str(gen_env), "ref.jpg", tmp_path / "gen")
    assert len(records) == 9 and sum(r["ok"] for r in records) == 8
