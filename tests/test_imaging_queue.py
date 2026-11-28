#!/usr/bin/env python3
"""生图队列契约（user-decided 2026-11-16）：sourced→文案→套图→review_pending 串行自动。"""
import json
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import pipeline as P
import imaging_queue as IQ
import source_selection as SS
from PIL import Image

OFFER_URL = "https://detail.1688.com/offer/abc.html"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "DB", tmp_path / "test.db")
    monkeypatch.setattr(IQ, "ROOT", tmp_path)
    monkeypatch.setattr(IQ, "DATA", tmp_path / "data")
    def category_tree(*args):
        return {"result": [{"description_category_id": 1, "category_name": "A", "children": [
            {"description_category_id": 2, "category_name": "B", "children": [
                {"type_id": 3, "type_name": "C", "disabled": False}]}]}]}
    monkeypatch.setattr(IQ.OC, '_post', category_tree)
    with P.conn() as c:
        c.executescript(P.SCHEMA)
        P._migrate(c)
    run_dir = tmp_path / "data/runs/r1"
    run_dir.mkdir(parents=True)
    (run_dir / "sourcing.json").write_text(json.dumps([{
        "ozonId": "1", "ok": True, "suppliers": [{
            "title": "供应商标题", "imageUrl": "https://img/1688.jpg",
            "url": OFFER_URL}],
    }]), encoding="utf-8")
    (run_dir / "candidates.json").write_text(json.dumps({"candidates": [{
        "ozonId": "1", "title": "Тест товар",
        "source_metrics": {"categoryInfo": {"fullCategoryId": ["1", "1_2", "1_2_3"]}},
    }]}), encoding="utf-8")

    ref = tmp_path / 'data/gen/source-references/test.jpg'
    ref.parent.mkdir(parents=True)
    Image.new('RGB', (64, 64), 'white').save(ref)

    def insert(state="sourced", run_id="r1", ozon_id="1", metrics=None):
        m = metrics if metrics is not None else {
            "run_id": run_id,
            "sourcing": {"offer_id": "abc", "url": OFFER_URL,
                         'sku_id': '7', 'image_url': 'https://img/1688.jpg'}}
        m['sourcing'].setdefault('sku_id', '7')
        m['source_identity'] = {'source_key': SS.source_key(m), 'decision': 'same', 'sku_id': '7',
                                'image_path': str(ref.relative_to(tmp_path)),
                                'category_id': '1_2_3', 'photo_authorized': True,
                                'evidence': dict.fromkeys(SS.IDENTITY_FIELDS, '已核实')}
        with P.conn() as c:
            return c.execute(
                "INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
                " VALUES('Тест товар',?,?,?,'2026-01-01','2026-01-01')",
                (ozon_id, state, json.dumps(m, ensure_ascii=False))).lastrowid

    def fake_content(args, **kwargs):
        out = Path(args[args.index("--out") + 1])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"_meta": {}, "slots": [
            {"slot": "slot4", "action_en": "demo", "copy_line": "x"}]}), encoding="utf-8")
        return types.SimpleNamespace(returncode=0, stderr="", stdout="")
    monkeypatch.setattr(IQ.subprocess, "run", fake_content)

    def fake_slots(spec_path, image, out_dir, only=None, on_progress=None):
        names = sorted(only) if only else ["slot1", "slot2", "slot4"]
        records = []
        for n in names:
            (Path(out_dir) / f"{n}.png").write_bytes(b"png")
            records.append({"slot": n, "ok": True, "cost_usd": 0.033})
            if on_progress:
                on_progress(len(records), len(names), 0)
        return records
    monkeypatch.setattr(IQ.IW, "generate_slots", fake_slots)
    return types.SimpleNamespace(insert=insert, tmp=tmp_path,
                                 fake_slots=fake_slots, monkeypatch=monkeypatch)


def test_imagine_product_advances_to_review_pending(env):
    pid = env.insert()

    result = IQ.imagine_product(pid)

    assert result["state"] == "review_pending" and result["ok_slots"] == 3
    with P.conn() as c:
        row = c.execute("SELECT state,metrics_json FROM products WHERE id=?", (pid,)).fetchone()
        chain = [r["to_state"] for r in c.execute(
            "SELECT to_state FROM events WHERE product_id=? ORDER BY id", (pid,))]
    m = json.loads(row["metrics_json"])
    assert row["state"] == "review_pending"
    assert chain == ["checked", "profitable", "imaging", "review_pending"]
    assert m["assets_dir"] == f"data/gen/abc/six-{pid}"
    assert m["spec_path"] == f"data/gen/abc/six-{pid}/spec.json"
    assert m["images"] == ["slot1.png", "slot2.png", "slot4.png"]
    assert "imaging_error" not in m


def test_imagine_product_zero_slots_stays_imaging_and_retryable(env):
    pid = env.insert()
    env.monkeypatch.setattr(IQ.IW, "generate_slots",
                            lambda *a, **k: [{"slot": "slot1", "ok": False,
                                             "error": "HTTP 403: upstream blocked"}])

    failed = IQ.imagine_product(pid)

    assert "error" in failed
    with P.conn() as c:
        row = c.execute("SELECT state,metrics_json FROM products WHERE id=?", (pid,)).fetchone()
    assert row["state"] == "imaging"
    m = json.loads(row["metrics_json"])
    assert "套图 0 张" in m["imaging_error"] and "upstream blocked" in m["imaging_error"]
    assert m["imaging_progress"]["stage"] == "failed"
    assert m["imaging_progress"]["completed"] == 0

    env.monkeypatch.setattr(IQ.IW, "generate_slots", env.fake_slots)
    retry = IQ.imagine_product(pid)  # imaging 状态可直接重试
    assert retry["state"] == "review_pending"
    with P.conn() as c:
        m = json.loads(c.execute("SELECT metrics_json FROM products WHERE id=?",
                                 (pid,)).fetchone()["metrics_json"])
    assert "imaging_error" not in m
    assert m["imaging_progress"] == {"stage": "completed", "completed": 3,
                                     "total": 3, "failed": 0}


def test_imagine_product_rejects_wrong_state(env):
    pid = env.insert(state="review_pending")
    result = IQ.imagine_product(pid)
    assert "不支持生图" in result["error"]
    with P.conn() as c:
        assert c.execute("SELECT state FROM products WHERE id=?",
                         (pid,)).fetchone()["state"] == "review_pending"


def test_imagine_product_blocks_disabled_type_before_paid_work(env):
    pid = env.insert()
    env.monkeypatch.setattr(IQ.OC, '_post', lambda *args: {"result": [
        {"description_category_id": 1, "category_name": "A", "disabled": True, "children": [
            {"description_category_id": 2, "category_name": "B", "children": [
                {"type_id": 3, "type_name": "C"}]}]}]})
    env.monkeypatch.setattr(IQ.subprocess, 'run', lambda *args, **kw: pytest.fail('停用类目不可付费生图'))

    assert "已停用" in IQ.imagine_product(pid)["error"]
    with P.conn() as c:
        row = c.execute("SELECT state,death_reason FROM products WHERE id=?", (pid,)).fetchone()
    assert row["state"] == "sourced" and row["death_reason"] is None


def test_need_confirm_spec_flagged_for_review(env):
    pid = env.insert()

    def content_with_flag(args, **kwargs):
        out = Path(args[args.index("--out") + 1])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"_meta": {}, "need_confirm": True, "slots": []}),
                       encoding="utf-8")
        return types.SimpleNamespace(returncode=0, stderr="", stdout="")
    env.monkeypatch.setattr(IQ.subprocess, "run", content_with_flag)

    IQ.imagine_product(pid)

    with P.conn() as c:
        m = json.loads(c.execute("SELECT metrics_json FROM products WHERE id=?",
                                 (pid,)).fetchone()["metrics_json"])
    assert m["content_need_confirm"] is True


def test_run_queue_serial_only_own_run_sourced(env):
    run_dir = env.tmp / "data/runs/r1"
    src = json.loads((run_dir / "sourcing.json").read_text(encoding="utf-8"))
    src.append({**src[0], "ozonId": "2"})
    (run_dir / "sourcing.json").write_text(json.dumps(src), encoding="utf-8")
    cands = json.loads((run_dir / "candidates.json").read_text(encoding="utf-8"))
    cands["candidates"].append({**cands["candidates"][0], "ozonId": "2"})
    (run_dir / "candidates.json").write_text(json.dumps(cands), encoding="utf-8")
    p1 = env.insert()
    p2 = env.insert(ozon_id="2")
    env.insert(run_id="r2", ozon_id="3")          # 其他 Run 不动
    env.insert(state="review_pending", ozon_id="4")  # 已过 imaging 幂等跳过
    calls = []
    orig = IQ.imagine_product
    env.monkeypatch.setattr(IQ, "imagine_product",
                            lambda pid: calls.append(pid) or orig(pid))

    results = IQ.run_queue("r1")

    assert calls == [p1, p2]  # 串行、按入库顺序
    assert all(r["state"] == "review_pending" for r in results)
    with P.conn() as c:
        states = dict(c.execute("SELECT ozon_id,state FROM products").fetchall())
    assert states["3"] == "sourced" and states["4"] == "review_pending"


def test_concurrent_state_change_not_pulled_back_to_review(env):
    """P1 回归：生成期间人工 approve→listed，慢线程不得把已上架品拽回待审。"""
    pid = env.insert()

    def slots_then_approve(spec_path, image, out_dir, only=None, on_progress=None):
        with P.conn() as c:
            c.execute("UPDATE products SET state='listed' WHERE id=?", (pid,))
        return env.fake_slots(spec_path, image, out_dir, only, on_progress)
    env.monkeypatch.setattr(IQ.IW, "generate_slots", slots_then_approve)

    result = IQ.imagine_product(pid)

    assert "error" in result
    with P.conn() as c:
        assert c.execute("SELECT state FROM products WHERE id=?",
                         (pid,)).fetchone()["state"] == "listed"


def test_double_submit_rejected_while_in_flight(env):
    """P1 回归：同一品生图中重复提交（双击/队列+重试重叠）被拒。"""
    pid = env.insert()
    inner = {}

    def slots_reentrant(spec_path, image, out_dir, only=None, on_progress=None):
        inner["result"] = IQ.imagine_product(pid)  # 模拟并发第二入口
        return env.fake_slots(spec_path, image, out_dir, only, on_progress)
    env.monkeypatch.setattr(IQ.IW, "generate_slots", slots_reentrant)

    outer = IQ.imagine_product(pid)

    assert outer["state"] == "review_pending"
    assert "请勿重复提交" in inner["result"]["error"]


def test_run_queue_skips_corrupt_metrics_row(env):
    """P2 回归：单条损坏 metrics_json 不中断整 Run。"""
    env.insert()
    with P.conn() as c:
        c.execute("INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
                  " VALUES('bad','9','sourced','{corrupt','2026-01-01','2026-01-01')")

    results = IQ.run_queue("r1")

    assert len(results) == 1 and results[0]["state"] == "review_pending"


def test_advance_cas_refuses_wrong_current_state(env):
    """P1 回归：_advance 是 CAS——当前态不符拒绝推进，不覆盖已上架/已毙品。"""
    pid = env.insert(state="listed")

    with P.conn() as c:
        moved = IQ._advance(c, pid, "sourced", "checked", "非法推进")
        row = c.execute("SELECT state FROM products WHERE id=?", (pid,)).fetchone()
        events = c.execute("SELECT COUNT(*) n FROM events WHERE product_id=?",
                           (pid,)).fetchone()["n"]

    assert moved is False
    assert row["state"] == "listed"
    assert events == 0


def test_content_stage_progress_persisted_before_images(env):
    """文案开始即落 imaging_progress：0/6，明确尚未出图。"""
    pid = env.insert()
    seen = {}
    fake_content = IQ.subprocess.run

    def watching_content(args, **kwargs):
        with P.conn() as c:
            row = c.execute("SELECT id,state,metrics_json FROM products WHERE id=?",
                            (pid,)).fetchone()
        seen["p"] = IQ.progress(row, active=True)
        return fake_content(args, **kwargs)
    env.monkeypatch.setattr(IQ.subprocess, "run", watching_content)

    assert IQ.imagine_product(pid)["state"] == "review_pending"
    assert (seen["p"]["stage"], seen["p"]["completed"], seen["p"]["total"]) == ("content", 0, 6)
    assert seen["p"]["percent"] == 0 and "文案" in seen["p"]["message"]


def test_slot_progress_persisted_mid_run_and_after_completion(env):
    """slot1 完成即写库、刷新（新连接）读得到；成功写入合并当前 metrics，不丢中途计数/并发键。"""
    pid = env.insert()
    seen = {}

    def watching_slots(spec_path, image, out_dir, only=None, on_progress=None):
        names = ["slot1", "slot2", "slot4"]
        records = []
        for n in names:
            (Path(out_dir) / f"{n}.png").write_bytes(b"png")
            records.append({"slot": n, "ok": True, "cost_usd": 0.033})
            if on_progress:
                on_progress(len(records), len(names), 0)
            if n == "slot1":
                with P.conn() as c:  # 模拟刷新：新连接读当前 DB
                    row = c.execute("SELECT id,state,metrics_json FROM products WHERE id=?",
                                    (pid,)).fetchone()
                seen["mid"] = json.loads(row["metrics_json"])["imaging_progress"]
                seen["mid_p"] = IQ.progress(row, active=True)
            if n == "slot2":  # 生成期间并发写入的其他 metrics 键不得被最终旧快照覆盖
                with P.conn() as c:
                    mm = json.loads(c.execute("SELECT metrics_json FROM products WHERE id=?",
                                              (pid,)).fetchone()["metrics_json"])
                    mm["operator_note"] = "keep"
                    c.execute("UPDATE products SET metrics_json=? WHERE id=?",
                              (json.dumps(mm, ensure_ascii=False), pid))
        return records
    env.monkeypatch.setattr(IQ.IW, "generate_slots", watching_slots)

    assert IQ.imagine_product(pid)["state"] == "review_pending"
    assert seen["mid"] == {"stage": "images", "completed": 1, "total": 3, "failed": 0}
    assert seen["mid_p"]["stage"] == "images" and seen["mid_p"]["percent"] == 33
    with P.conn() as c:
        row = c.execute("SELECT id,state,metrics_json FROM products WHERE id=?",
                        (pid,)).fetchone()
    m = json.loads(row["metrics_json"])
    assert m["operator_note"] == "keep"
    assert m["imaging_progress"] == {"stage": "completed", "completed": 3,
                                     "total": 3, "failed": 0}
    p = IQ.progress(row)
    assert p["stage"] == "completed" and p["percent"] == 100 and p["completed"] == 3


def test_partial_slot_failure_keeps_going_and_counts(env):
    """一个 slot 失败不中断其余；失败不算成功；进审图后计数保留且可解释。"""
    pid = env.insert()

    def flaky_slots(spec_path, image, out_dir, only=None, on_progress=None):
        names = ["slot1", "slot2", "slot4"]
        records = []
        for n in names:
            ok = n != "slot2"
            if ok:
                (Path(out_dir) / f"{n}.png").write_bytes(b"png")
            records.append({"slot": n, "ok": ok, "cost_usd": 0.033,
                            **({} if ok else {"error": "HTTP 500"})})
            if on_progress:
                on_progress(len(records), len(names),
                            sum(1 for r in records if not r["ok"]))
        return records
    env.monkeypatch.setattr(IQ.IW, "generate_slots", flaky_slots)

    result = IQ.imagine_product(pid)

    assert result["state"] == "review_pending" and result["ok_slots"] == 2
    with P.conn() as c:
        row = c.execute("SELECT id,state,metrics_json FROM products WHERE id=?",
                        (pid,)).fetchone()
    m = json.loads(row["metrics_json"])
    assert m["images"] == ["slot1.png", "slot4.png"]
    assert m["imaging_progress"] == {"stage": "completed", "completed": 3,
                                     "total": 3, "failed": 1}
    p = IQ.progress(row)
    assert p["failed"] == 1 and p["completed"] == 3 and p["percent"] == 100
    assert "1 张失败" in p["message"]


def test_retry_interruption_does_not_reuse_previous_failure(env):
    pid = env.insert(state='imaging', metrics={
        'run_id': 'r1', 'sourcing': {'offer_id': 'abc', 'url': OFFER_URL},
        'imaging_error': '上一轮生成失败'})

    def interrupted(spec_path, image, out_dir, on_progress=None):
        on_progress(4, 9, 0)
        raise SystemExit('模拟重试期间进程退出')

    env.monkeypatch.setattr(IQ.IW, 'generate_slots', interrupted)
    with pytest.raises(SystemExit):
        IQ.imagine_product(pid)
    with P.conn() as c:
        row = c.execute('SELECT id,state,metrics_json FROM products WHERE id=?', (pid,)).fetchone()
    progress = IQ.progress(row, active=False)
    assert progress['stage'] == 'interrupted' and progress['completed'] == 4
    batch = IQ.batch_progress([{'pid': pid, 'state': row['state'], 'progress': progress}])
    assert batch['percent'] == 44 and batch['failed_products'] == 0
