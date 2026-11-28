#!/usr/bin/env python3
"""把现有 artifacts（candidates / sourcing / specs / gen 图片）幂等回填进 pipeline.db。

workers 本体暂不写 DB（留待 image_worker 升级切片），本脚本是唯一事实源的桥。
重复运行安全：已存在的产品只补 metrics_json，状态不回头；trend/econ 两道闸
worker 未实现，跳过并在 events 里明示。
品级 Run 首次执行读取可选 ozon-specs.json，未登录只读抓取 1688 详情并写入
不可变 source-selection.json；重复执行复用快照，不重新抓取。

用法: python3 sync_to_db.py
     python3 sync_to_db.py --run <run_id>  # 仅 selected：scored→sourced
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import pipeline as P
import source_selection as SS

from runtime import ROOT
DATA = ROOT / "data"


# PoC 手工生图目录名（非 offer_id 命名的遗留），image_worker 升级后统一 offer_id，此表可删
GEN_DIR_ALIASES = {"дозатор для жидкого мыла": "soap"}

# 同义 query 变体合并：多个俄语关键词指向同一物理品时共用一份货源/spec/套图，
# 防止重复生图。key=变体 query，value=主 query（需在 GEN_DIR_ALIASES 或 offer 目录里有资产）
QUERY_ALIASES = {
    "дозатор для жидкого мыла сенсорный": "дозатор для жидкого мыла",
    "сенсорный дозатор для жидкого мыла": "дозатор для жидкого мыла",
}


def _offer_id(url: str) -> str:
    return url.split("/offer/")[-1].split(".")[0].split("?")[0]


def latest(pattern: str) -> Path | None:
    files = sorted(DATA.glob(pattern))
    return files[-1] if files else None


def sync_run(run_id: str) -> int:
    """品级 Run 的自动选源与入库；只推进 selected，不越过后续闸门。"""
    run_dir = DATA / "runs" / run_id
    src_file = run_dir / "sourcing.json"
    if not src_file.is_file():
        raise SystemExit(f"找货结果不存在: {src_file}")
    report = json.load(open(src_file, encoding="utf-8"))
    selection_file = run_dir / "source-selection.json"
    if selection_file.exists():
        selections = json.load(open(selection_file, encoding="utf-8"))
    else:
        specs_file = run_dir / "ozon-specs.json"
        specs_by_ozon = (json.load(open(specs_file, encoding="utf-8"))
                         if specs_file.exists() else {})
        if not isinstance(specs_by_ozon, dict):
            raise SystemExit(f"Ozon 规格必须是 ozonId 到规格字典的映射: {specs_file}")
        selections = []
        for result in report:
            ozon_id = str(result.get("ozonId"))
            status = result.get("status")
            if status in ("identity_error", "no_source_review"):
                message = "同款核验失败，请重试" if status == "identity_error" else "同款证据不足，需要人工复核"
                selection = {"status": "need_confirm", "issues": [{"code": status, "message": message}]}
            elif not result.get("ok"):
                selection = {"status": "query_failed", "issues": [{
                    "code": "sourcing_query_failed",
                    "message": str(result.get("error") or "找货查询失败"),
                }]}
            else:
                selection = SS.select_source(
                    specs_by_ozon.get(ozon_id), result.get("suppliers") or [],
                    ozon_title=result.get("query") or "")
            selections.append({"ozonId": result.get("ozonId"), **selection})
        selection_file.write_text(
            json.dumps(selections, ensure_ascii=False, indent=2), encoding="utf-8")

    advanced = 0
    with P.conn() as c:
        P._migrate(c)
        selections_by_ozon = {str(s.get("ozonId")): s for s in selections}
        for result in report:
            ozon_id = str(result.get("ozonId"))
            selection = selections_by_ozon.get(ozon_id)
            if selection is None:
                raise SystemExit(f"选源快照与找货结果不一致: ozonId={ozon_id}")
            if selection["status"] != "selected":
                if selection["status"] == "no_source":
                    # user-decided 2026-11-16：sim 不达标/无单件货源 → dead，不进审图队列
                    reason = next((i.get("message") for i in selection.get("issues") or []
                                   if i.get("message")), "无合格货源")
                    dead_rows = c.execute(
                        "SELECT id,metrics_json FROM products WHERE ozon_id=? AND state='scored'",
                        (ozon_id,)).fetchall()
                    for row in dead_rows:
                        if json.loads(row["metrics_json"] or "{}").get("run_id") != run_id:
                            continue
                        c.execute("UPDATE products SET state='dead', death_reason=?,"
                                  " updated_at=? WHERE id=?", (reason, P.now(), row["id"]))
                        P._event(c, row["id"], "scored", "dead", reason)
                continue
            sup = next((s for s in result["suppliers"]
                        if s.get("url") == selection["offer_url"]), None)
            if sup is None:
                raise SystemExit(f"选源快照与找货结果不一致: ozonId={ozon_id}")
            evidence = selection["selection_evidence"]
            rows = c.execute(
                "SELECT id,metrics_json FROM products WHERE ozon_id=? AND state='scored'",
                (str(result.get("ozonId")),)).fetchall()
            for row in rows:
                metrics = json.loads(row["metrics_json"] or "{}")
                if metrics.get("run_id") != run_id:
                    continue
                metrics["sourcing"] = {
                    "price_cny": evidence["sku_purchase_price_cny"],
                    "sold_count": sup.get("soldCount"),
                    "offer_id": selection["offer_id"], "sku_id": selection["sku_id"],
                    "image_url": sup.get("imageUrl"), "url": selection["offer_url"],
                    "quantity_begin": evidence["quantity_begin"],
                    "matched_specs": evidence["matched_specs"],
                    "sku_purchase_price_cny": evidence["sku_purchase_price_cny"],
                }
                c.execute("UPDATE products SET metrics_json=?, updated_at=? WHERE id=?",
                          (json.dumps(metrics, ensure_ascii=False), P.now(), row["id"]))
                _advance(c, row["id"], "scored", "sourced",
                         f"1688 自动选源 run={run_id}")
                advanced += 1
    return advanced


def _advance(c, pid, frm, to, note):
    c.execute("UPDATE products SET state=?, updated_at=? WHERE id=?",
              (to, P.now(), pid))
    P._event(c, pid, frm, to, note)


def sync() -> None:
    cand_file = latest("candidates-*.json")
    src_file = latest("sourcing-*.json")
    if not cand_file or not src_file:
        sys.exit("缺 candidates 或 sourcing 报告")
    candidates = {c["query"]: c for c in
                  json.load(open(cand_file, encoding="utf-8"))["candidates"]}
    sourced = {s["query"]: s for s in
               json.load(open(src_file, encoding="utf-8")) if s.get("ok")}
    specs = {json.load(open(f, encoding="utf-8"))["_meta"]["query"]: f
             for f in (DATA / "specs").glob("*.json")}

    n_new = 0
    with P.conn() as c:
        P._migrate(c)
        for query, cand in candidates.items():
            asset_q = QUERY_ALIASES.get(query, query)  # 变体 query 共享主 query 的 spec/套图
            top = cand["topProducts"][0]
            row = c.execute("SELECT id,state FROM products"
                            " WHERE query=? AND ozon_id=? AND state != 'dead'",
                            (query, top["ozonId"])).fetchone()
            metrics = {
                "selection": {k: cand[k] for k in
                              ("searchVolume", "growth30d", "competingProducts",
                               "avgPrice", "returnRate")},
                "queryCn": cand.get("queryCn", ""),
            }
            if query in sourced and sourced[query]["suppliers"]:
                sup = sourced[query]["suppliers"][0]
                metrics["sourcing"] = {
                    "price_cny": sup["price"], "sold_count": sup["soldCount"],
                    "offer_id": _offer_id(sup["url"]),
                    "image_url": sup["imageUrl"], "url": sup["url"],
                }
            if asset_q in specs:
                spec = json.load(open(specs[asset_q], encoding="utf-8"))
                metrics["spec_path"] = str(specs[asset_q].relative_to(ROOT))
                metrics["need_confirm"] = bool(spec.get("need_confirm"))
                metrics["spec_validation"] = spec["_meta"].get("validation")
                metrics["ozon_title"] = spec.get("ozon_title", "")
                metrics["description_ru"] = spec.get("description_ru", "")
            # 生图资产目录（存在即视为 imaging 完成）。sourcing 重跑 top1 会飘，
            # 用全部供应商的 offer_id 匹配资产目录，并让 sourcing 记录对齐有资产的供应商
            offer_ids = {_offer_id(s["url"])
                         for s in sourced.get(query, {}).get("suppliers", [])}
            want = {GEN_DIR_ALIASES.get(asset_q, "")} | offer_ids
            gen_dir = next((d for d in (DATA / "gen").iterdir()
                            if d.is_dir() and d.name in want), None)
            if gen_dir and "sourcing" in metrics \
                    and metrics["sourcing"]["offer_id"] != gen_dir.name \
                    and gen_dir.name in offer_ids:
                sup = next(s for s in sourced[query]["suppliers"]
                           if _offer_id(s["url"]) == gen_dir.name)
                metrics["sourcing"] = {
                    "price_cny": sup["price"], "sold_count": sup["soldCount"],
                    "offer_id": gen_dir.name, "image_url": sup["imageUrl"],
                    "url": sup["url"],
                }
            if gen_dir:
                metrics["assets_dir"] = str(gen_dir.relative_to(ROOT))
                metrics["images"] = sorted(
                    p.name for p in gen_dir.glob("slot[0-9].png"))

            if not row:
                # 去重闸（[user-decided] 2026-11-10，防 id=1/3/5、id=2/7 两类重复）：
                # ① 同 ozon 商品的活跃行已存在（query 变体）→ 不重复建仓
                dup = c.execute("SELECT id,state FROM products"
                                " WHERE ozon_id=? AND state != 'dead'",
                                (top["ozonId"],)).fetchone()
                if dup:
                    P._event(c, dup["id"], None, dup["state"],
                             f"sync 去重: 跳过 query 变体 {query!r}")
                    continue
                # 已毙痕迹：同 pair 或同 ozon 品被毙过 → 禁止新建（不复活），
                # 但同 query 的活跃行仍可刷新
                blocked = c.execute("SELECT 1 FROM products"
                                    " WHERE (query=? AND ozon_id=?) OR ozon_id=?",
                                    (query, top["ozonId"],
                                     top["ozonId"])).fetchone()
                # ② 同 query 换 top1：同一 1688 货源 → 原位更新 ozon_id
                #    （新 pair 被已毙行占位则只刷新 metrics）；换品 → 保留原行
                same_q = c.execute(
                    "SELECT id,state,metrics_json FROM products"
                    " WHERE query=? AND state != 'dead'", (query,)).fetchone()
                if same_q:
                    old = json.loads(same_q["metrics_json"] or "{}")
                    new_offer = metrics.get("sourcing", {}).get("offer_id")
                    if new_offer and new_offer == old.get("sourcing", {}).get("offer_id"):
                        if blocked:
                            P._event(c, same_q["id"], None, same_q["state"],
                                     f"sync 复用: top1 {top['ozonId']} 已变更且被已毙行占位，"
                                     "同货源仅刷新原行 metrics")
                        else:
                            c.execute("UPDATE products SET ozon_id=?, updated_at=?"
                                      " WHERE id=?",
                                      (top["ozonId"], P.now(), same_q["id"]))
                            P._event(c, same_q["id"], None, same_q["state"],
                                     f"ozon top1 更换 → {top['ozonId']}（同货源，原位更新）")
                        row = same_q
                    else:
                        P._event(c, same_q["id"], None, same_q["state"],
                                 f"sync 去重: query top1 换品 {top['ozonId']}，保留原行")
                        continue
                elif blocked:
                    continue  # 毙过不复活
            if not row:
                cur = c.execute(
                    "INSERT INTO products(query,ozon_id,state,metrics_json,"
                    "created_at,updated_at) VALUES(?,?,?,?,?,?)",
                    (query, top["ozonId"], "discovered",
                     json.dumps(metrics, ensure_ascii=False),
                     P.now(), P.now()))
                pid = cur.lastrowid
                P._event(c, pid, None, "discovered", "sync 回填")
                n_new += 1
                state = "discovered"
            else:
                pid, state = row["id"], row["state"]
                c.execute("UPDATE products SET metrics_json=?, updated_at=?"
                          " WHERE id=?",
                          (json.dumps(metrics, ensure_ascii=False), P.now(), pid))

            # 按 artifacts 推进到应有状态（不回头；跳闸在 events 里明示）
            def to(target, note):
                nonlocal state
                if P.TRANSITIONS.get(state, []) and target in P.TRANSITIONS[state]:
                    _advance(c, pid, state, target, note)
                    state = target

            to("scored", f"六维漏斗 {metrics['selection']}")
            if "sourcing" in metrics:
                to("sourced", "1688 图搜命中")
                to("checked", "sync 跳过：trend worker 未实现（任务3）")
                to("profitable", "sync 跳过：econ worker 未实现（任务4）")
            if "assets_dir" in metrics:
                to("imaging", "套图已生成（packy 直渲）")
                to("review_pending", "sync：素材齐备，进图审队列")

    print(f"新增 {n_new}，候选总数 {len(candidates)} -> {P.DB}")


if __name__ == "__main__":
    P.cmd_init()
    if len(sys.argv) == 3 and sys.argv[1] == "--run":
        print(f"scored→sourced 推进 {sync_run(sys.argv[2])} 条")
    else:
        sync()
        P.cmd_list()
