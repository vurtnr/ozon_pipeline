#!/usr/bin/env python3
"""生图队列（user-decided 2026-11-16）：找货后 sourced 品串行自动推进 文案→套图→审图。

整品失败（文案异常/0 图）停 imaging 留痕，结果页可重试；部分 slot 失败照常进审图。
趋势/经济闸未实现，advance 留痕跳过；单 slot 修复走审图页单图重生，不在本模块。
"""
import json
import subprocess
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import config
import pipeline as P
import image_worker as IW
import source_selection as SS

from runtime import ROOT, module_command
DATA = ROOT / "data"
LEAVES = DATA / "categories-leaf.json"
_IN_FLIGHT: set[int] = set()
_FLIGHT_LOCK = threading.Lock()


def imaging_failure_detail(error: str | None) -> str | None:
    if error and IW.BACKEND != "packy" and "未配置 PACKY_IMAGE_API_KEY 或 PACKY_BASE_URL" in error:
        return "Packy 配置缺失"
    return error


class PermanentError(RuntimeError):
    """数据性永久失败（重试无意义）→ dead，区别于可重试的 transient 失败。"""


def _advance(c, pid, frm, to, note) -> bool:
    """CAS 推进：当前态不符则不动（防并发双跑/把已上架品拽回）。"""
    cur = c.execute("UPDATE products SET state=?, updated_at=? WHERE id=? AND state=?",
                    (to, P.now(), pid, frm))
    if cur.rowcount == 0:
        return False
    P._event(c, pid, frm, to, note)
    return True


def _leaf_ids() -> set:
    return {str(item["categoryId"])
            for item in json.loads(LEAVES.read_text(encoding="utf-8"))}


@config.operation()
def imagine_product(pid: int) -> dict:
    """单品生图：sourced/imaging（重试）→ review_pending；失败留 imaging_error。"""
    with P.conn() as c:
        P._migrate(c)
        row = c.execute("SELECT id,state,metrics_json,ozon_id FROM products"
                        " WHERE id=?", (pid,)).fetchone()
    if not row:
        return {"pid": pid, "error": "产品不存在"}
    if row["state"] not in ("sourced", "imaging"):
        return {"pid": pid,
                "error": f"当前状态 {row['state']} 不支持生图（审图阶段请用单图重生）"}
    m = json.loads(row["metrics_json"] or "{}")
    if reason := SS.imaging_block(m):
        return {"pid": pid, "error": reason}
    run_id, offer_id = m.get("run_id"), m.get("sourcing", {}).get("offer_id")
    if not (run_id and offer_id):
        return {"pid": pid, "error": "缺 run_id/offer_id，无法生图"}
    with _FLIGHT_LOCK:
        if pid in _IN_FLIGHT:
            return {"pid": pid, "error": "该品正在生图，请勿重复提交"}
        _IN_FLIGHT.add(pid)
    try:
        return _work(pid, row, m, run_id, offer_id)
    except Exception as exc:
        with P.conn() as c:
            cur = c.execute("SELECT state,metrics_json FROM products WHERE id=?",
                            (pid,)).fetchone()
            if cur is None:
                return {"pid": pid, "error": "产品不存在"}
            if isinstance(exc, PermanentError):
                if _advance(c, pid, cur["state"], "dead", str(exc)[:200]):
                    c.execute("UPDATE products SET death_reason=? WHERE id=?",
                              (str(exc)[:200], pid))
            elif cur["state"] == "imaging":  # 状态守卫：不污染其他态的 metrics
                mm = json.loads(cur["metrics_json"] or "{}")
                mm["imaging_error"] = str(exc)[:300]
                ip = mm.get("imaging_progress")
                ip = dict(ip) if isinstance(ip, dict) else {}
                ip["stage"] = "failed"
                mm["imaging_progress"] = ip
                c.execute("UPDATE products SET metrics_json=?, updated_at=? WHERE id=?",
                          (json.dumps(mm, ensure_ascii=False), P.now(), pid))
                P._event(c, pid, None, "imaging", f"生图失败: {str(exc)[:200]}")
        return {"pid": pid, "error": str(exc)[:300]}
    finally:
        with _FLIGHT_LOCK:
            _IN_FLIGHT.discard(pid)


def _work(pid, row, m, run_id, offer_id) -> dict:
    with P.conn() as c:
        c.execute('BEGIN IMMEDIATE')
        latest = c.execute("SELECT state,metrics_json FROM products WHERE id=?", (pid,)).fetchone()
        if latest is None or latest["state"] != row["state"]:
            raise RuntimeError("状态已被并发修改，中止生图")
        current = json.loads(latest["metrics_json"] or "{}")
        if reason := SS.imaging_block(current):
            raise RuntimeError(reason)
        binding = SS.identity(current)
        if (current.get("run_id") != run_id or current.get("sourcing") != m.get("sourcing")
                or binding != SS.identity(m)):
            raise RuntimeError("货源或 SKU 核验已变化，请重新提交生图")
        src_img = str(IW.production_reference(binding["image_path"], ROOT))
        if row["state"] == "sourced":
            if not (_advance(c, pid, "sourced", "checked", "自动生图队列：趋势闸未实现")
                    and _advance(c, pid, "checked", "profitable", "自动生图队列：经济闸未实现")
                    and _advance(c, pid, "profitable", "imaging", "自动生图队列")):
                raise RuntimeError("状态已被并发修改，中止生图")
    _save_progress(pid, "content")
    run_dir = DATA / "runs" / run_id
    report = json.loads((run_dir / "sourcing.json").read_text(encoding="utf-8"))
    sup = next((s for r in report if str(r.get("ozonId")) == str(row["ozon_id"])
                for s in r.get("suppliers") or []
                if s.get("url") == m["sourcing"].get("url")), None)
    if sup is None:
        raise RuntimeError("找货快照缺少选中 offer")
    cands = json.loads((run_dir / "candidates.json").read_text(encoding="utf-8"))["candidates"]
    cand = next((x for x in cands if str(x["ozonId"]) == str(row["ozon_id"])), None)
    full = (((cand or {}).get("source_metrics") or {}).get("categoryInfo") or {}) \
        .get("fullCategoryId") or []
    cid = str(full[-1]) if full else ""
    if cid not in _leaf_ids():
        raise PermanentError(f"类目 {cid or '缺失'} 不在官方类目树")

    assets = DATA / "gen" / str(offer_id) / f"six-{pid}"
    assets.mkdir(parents=True, exist_ok=True)
    spec_path = assets / "spec.json"
    r = subprocess.run([*module_command("content_agent"),
                        "--category-id", cid, "--out", str(spec_path),
                        "--verified-sku", json.dumps(binding, ensure_ascii=False)],
                       capture_output=True, text=True, cwd=ROOT, timeout=180,
                       env=config.subprocess_env())
    if r.returncode or not spec_path.is_file():
        raise RuntimeError(f"文案生成失败: {(r.stderr or '')[-200:]}")
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    _save_progress(pid, "images", total=len(IW.planned_slots(spec)))

    def _slot_progress(completed, total, failed):
        try:
            _save_progress(pid, "images", completed, total, failed)
        except Exception as exc:
            print(f"生图进度写入失败：{type(exc).__name__}；图片生成继续，最终回执会重写计数", file=sys.stderr)

    records = IW.generate_slots(str(spec_path), src_img, assets,
                                on_progress=_slot_progress)
    ok = sum(1 for x in records if x.get("ok"))
    if ok == 0:
        first_err = next((r.get("error") for r in records if r.get("error")), "")
        raise RuntimeError(f"套图 0 张产出：{first_err[:150]}" if first_err
                           else "套图 0 张产出")
    with P.conn() as c:
        cur = c.execute("SELECT state,metrics_json FROM products WHERE id=?",
                        (pid,)).fetchone()
        if cur["state"] != "imaging":
            return {"pid": pid, "error": f"生成期间状态已变为 {cur['state']}，中止写入"}
        mm = json.loads(cur["metrics_json"] or "{}")  # 读当前 metrics 合并，不用旧快照 m 覆盖计数
        mm["spec_path"] = str(spec_path.relative_to(ROOT))
        mm["assets_dir"] = str(assets.relative_to(ROOT))
        mm["images"] = [f"{r['slot']}.png" for r in records if r.get("ok")]
        mm["image_set_version"] = (spec.get("_meta") or {}).get("prompt_version")
        mm.pop("imaging_error", None)
        if spec.get("need_confirm"):
            mm["content_need_confirm"] = True
        mm["imaging_progress"] = {"stage": "completed", "completed": len(records),
                                  "total": len(records), "failed": len(records) - ok}
        c.execute("UPDATE products SET metrics_json=?, prompt_version=?, updated_at=? WHERE id=?",
                  (json.dumps(mm, ensure_ascii=False), mm["image_set_version"], P.now(), pid))
        if not _advance(c, pid, "imaging", "review_pending", f"生图完成 {ok}/{len(records)}，待审图"):
            return {"pid": pid, "error": "状态已被并发修改，未推进审图"}
    return {"pid": pid, "state": "review_pending", "ok_slots": ok}


def run_queue(run_id: str) -> list[dict]:
    """串行队列：仅处理本 Run 已核验同款且有实物图的 sourced 品。"""
    with P.conn() as c:
        P._migrate(c)
        rows = c.execute("SELECT id,metrics_json FROM products"
                         " WHERE state='sourced'").fetchall()
    pids = []
    for r in rows:
        try:
            metrics = json.loads(r["metrics_json"] or "{}")
            if (not isinstance(metrics, dict) or metrics.get("run_id") != run_id
                    or SS.imaging_block(metrics)):
                continue
            IW.production_reference(SS.identity(metrics)["image_path"], ROOT)
        except (ValueError, RuntimeError, OSError):
            continue  # 单条损坏 metrics 或缺失实物图不中断整 Run
        pids.append(r["id"])
    return [imagine_product(pid) for pid in pids]


def _save_progress(pid, stage, completed=0, total=IW.SET_IMAGE_COUNT, failed=0) -> None:
    """合并写 imaging_progress：每次读当前 metrics；仅 imaging 态可写，不改状态。"""
    with P.conn() as c:
        row = c.execute("SELECT state,metrics_json FROM products WHERE id=?",
                        (pid,)).fetchone()
        if not row or row["state"] != "imaging":
            return
        mm = json.loads(row["metrics_json"] or "{}")
        if stage == 'content':
            mm.pop('imaging_error', None)
        mm["imaging_progress"] = {"stage": stage, "completed": completed,
                                  "total": total, "failed": failed}
        c.execute("UPDATE products SET metrics_json=?, updated_at=? WHERE id=?",
                  (json.dumps(mm, ensure_ascii=False), P.now(), pid))


def _pint(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


_DONE_STATES = {"review_pending", "approved", "listed", "syncing", "winning",
                "videoing", "video_pending", "done"}


def progress(row, active: bool = False) -> dict:
    """单品生图进度（父端 queue-status/stage 用）。row 含 id/state/metrics_json。

    JSON 安全、0 分母安全；message 为中文诊断，不回显上游原文。
    旧数据无 imaging_progress：review_pending 按已落库 images 显示历史完成；
    imaging 不在活动集合 → 中断/失败，不假装在跑，不依据旧文件猜重试计数。
    """
    try:
        m = json.loads(row["metrics_json"] or "{}")
    except (json.JSONDecodeError, TypeError):
        m = {}
    if not isinstance(m, dict):
        m = {}
    ip = m.get("imaging_progress") or {}
    if not isinstance(ip, dict):
        ip = {}
    completed, failed = _pint(ip.get("completed")), _pint(ip.get("failed"))
    total = _pint(ip.get("total"), IW.SET_IMAGE_COUNT)
    state = row["state"]
    if state in _DONE_STATES:
        stage = "completed"
        if not ip:
            imgs = m.get("images")
            completed = total = len(imgs) if isinstance(imgs, list) else 0
            failed = 0
    elif state == "imaging":
        if active:
            stage = ip.get("stage") if ip.get("stage") in ("content", "images") else "content"
        elif m.get("imaging_error"):
            stage = "failed"
        else:
            stage = "interrupted"
    elif state == "dead":
        stage = "failed"
    else:
        stage, completed, failed, total = "queued", 0, 0, IW.SET_IMAGE_COUNT
    percent = (100 if stage == "completed" else
               min(100, round(100 * completed / total)) if total > 0 else 0)
    counts = f"{completed}/{total} 张已处理" + (f"（{failed} 张失败）" if failed else "")
    if stage == "queued":
        message = "排队中，等待生图"
    elif stage == "content":
        message = f"正在生成文案，尚未出图（{completed}/{total}）"
    elif stage == "images":
        message = f"正在生图：{counts}"
    elif stage == "completed":
        message = f"生图完成：{counts}" + ("，等待审图" if state == "review_pending" else "")
    elif stage == "interrupted":
        message = f"生图中断（进程未在运行）：{counts}，可重试"
    elif state == "dead":
        message = "商品已毙品，生图终止"
    else:
        message = f"生图失败：{counts}，可重试"
    return {"stage": stage, "completed": completed, "total": total,
            "failed": failed, "percent": percent, "message": message}


def batch_progress(items: list[dict]) -> dict:
    """队列汇总进度。items 含 pid/state/progress；调用方按当前/上次批次 pids 过滤后传入。

    percent 按每品是否处理结束 + 进行中图片分数；失败终结算处理完成，但不伪造已生成图片。
    """
    progs = [(it.get("pid"), it.get("progress") or {}) for it in items]
    n = len(progs)
    done = sum(p.get("stage") == "completed" for _, p in progs)
    failed = sum(p.get("stage") == "failed" for _, p in progs)
    imgs = sum(_pint(p.get("completed")) for _, p in progs)
    total_imgs = sum(_pint(p.get("total")) for _, p in progs)
    failed_imgs = sum(_pint(p.get("failed")) for _, p in progs)
    current_pid = next((pid for pid, p in progs
                        if p.get("stage") in ("content", "images")), None)
    frac = 0.0
    for _, p in progs:
        st = p.get("stage")
        if st in ("completed", "failed"):
            frac += 1.0
        elif st in ("images", "interrupted"):
            t = _pint(p.get("total"))
            if t > 0:
                frac += min(1.0, _pint(p.get("completed")) / t)
    percent = min(100, round(100 * frac / n)) if n else 0
    if not n:
        message = "队列暂无商品"
    elif done + failed == n:
        message = f"生图结束：{done} 品完成"
        if failed:
            message += f"，{failed} 品失败"
        if failed_imgs:
            message += f"；共 {failed_imgs} 张图片失败"
    elif current_pid is not None:
        current = next(p for pid, p in progs if pid == current_pid)
        phase = '正在生成文案，尚未出图' if current.get('stage') == 'content' else '正在生成商品图片'
        message = f'商品 #{current_pid}：{phase}'
    elif any(p.get('stage') == 'interrupted' for _, p in progs):
        message = '生图已中断，已保留处理进度；不会自动重跑，请确认后重试。'
    else:
        message = '等待处理后续商品'
    return {"started": any(p.get("stage") != "queued" for _, p in progs),
            "total_products": n, "completed_products": done, "failed_products": failed,
            "completed_images": imgs, "total_images": total_imgs,
            "failed_images": failed_imgs, "percent": percent,
            "current_pid": current_pid, "message": message}
