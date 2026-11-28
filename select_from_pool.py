#!/usr/bin/env python3
"""品级选品模块：Seerfar 商品池 → 硬过滤 → 去重 → Run 目录落盘。

输入是「目标叶子类目 id 切片」（由上层 agent 或中文选品表单给定），不是全量白名单——
全量 6354 叶子分批需上百次调用，违背每 Run 预算 [user-decided Q3]。

链路：build_body 下推（weight/price/reviewCount + categoryIds，PoC 已实测 100% 命中）
→ check_record 兜底（crossBorder/禁售词/upDays/退货率）
→ sku 去重（run 内 + products 表已有 ozon_id）
→ data/runs/<run_id>/ 落盘 candidates.json + image-search-tasks.json + shortlist.md。

Run 目录隔离 [plan-review A2]，不再用全局日期文件。下游 sourcing_agent 吃 {query,imageUrl,ozonId}。
本模块使用已购响应进行确定性评分；LLM 不参与数值计算。
"""
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import pipeline as P
import seerfar_client as SF
import ranking as R
from selection_policy import check_record, WEIGHT_MAX_G, PRICE_MIN_RUB, PRICE_MAX_RUB, MIN_REVIEW_COUNT

from runtime import ROOT
BATCH = 50          # categoryIds 每批叶子数（数组上限未实测，保守 50，可下调）
PAGE_SIZE = 100
SOURCE_ENDPOINT = "productReport/search/ozon"


def build_body(leaf_ids: list[str], page_number: int = 1, *, filters: dict | None = None) -> dict:
    """组装请求体：全部硬约束尽量下推服务端（过滤不额外计费）。"""
    filters = filters or {}
    body = {
        "weight": {"max": filters.get("weight_max_g", WEIGHT_MAX_G)},
        "price": {"min": filters.get("price_min_rub", PRICE_MIN_RUB),
                  "max": filters.get("price_max_rub", PRICE_MAX_RUB)},
        "reviewCount": {"min": MIN_REVIEW_COUNT},
        "categoryIds": list(leaf_ids),
        "variationsMerge": 1,
        "page": {"pageNumber": page_number, "pageSize": PAGE_SIZE,
                 "orders": [{"field": "revenue", "direction": "DESC"}]},
    }
    if filters.get("gross_margin_min") is not None:
        body["grossMargin"] = {"min": filters["gross_margin_min"]}
    if filters.get("return_rate_max") is not None:
        body["returnCancellationRate"] = {"max": filters["return_rate_max"]}
    if filters.get("listing_months") is not None:
        body["creationDate"] = filters["listing_months"]
    if filters.get("sales_growth_min") is not None or filters.get("sales_growth_max") is not None:
        body["monthlySalesRate"] = {
            "min": filters.get("sales_growth_min"),
            "max": filters.get("sales_growth_max"),
        }
    if filters.get("fulfillment"):
        body["fulfillment"] = [filters["fulfillment"]]
    return body


def batches(items: list, n: int):
    for i in range(0, len(items), n):
        yield items[i:i + n]


def to_candidate(rec: dict, fetched_at: str | None = None) -> dict:
    """品级记录 → 候选契约，保留原始指标供评分与审计使用。"""
    return {
        "ozonId": str(rec["sku"]),
        "source_metrics": rec,
        "fetched_at": fetched_at or datetime.now().isoformat(timespec="seconds"),
        "source_endpoint": SOURCE_ENDPOINT,
        "query": rec.get("title") or "",
        "title": rec.get("title"),
        "imageUrl": rec.get("imageUrl"),
        "productUrl": rec.get("productUrl"),
        "price": rec.get("price"),
        "weight": rec.get("weight"),
        "sales": rec.get("sales"),
        "revenue": rec.get("revenue"),
        "reviewRating": rec.get("reviewRating"),
        "sellerType": rec.get("sellerType"),
        "categoryPath": (rec.get("categoryInfo") or {}).get("cnTitlePath") or "",
    }


def _check_with_filters(rec: dict, filters: dict | None):
    if filters is None:
        return check_record(rec)
    # 在旧默认有效值上复用其他禁售规则，再按本 Run 条件复核价格和重量。
    probe = dict(rec, weight=WEIGHT_MAX_G, price=PRICE_MIN_RUB)
    decision = check_record(probe)
    custom_reasons = []
    weight = rec.get("weight")
    if weight is None or weight > filters["weight_max_g"]:
        custom_reasons.append(f"重量超限或缺失: {weight}")
    price = rec.get("price")
    if price is None or not filters["price_min_rub"] <= price <= filters["price_max_rub"]:
        custom_reasons.append(f"价格出界或缺失: {price}")
    seller_type = filters.get("seller_type")
    if seller_type is not None and rec.get("sellerType") != seller_type:
        custom_reasons.append("卖家类型不符合条件")
    fulfillment = filters.get("fulfillment")
    if fulfillment and fulfillment not in (rec.get("fulfillment") or []):
        custom_reasons.append("发货方式不符合条件")
    decision.reasons[:0] = custom_reasons
    decision.ok = not decision.reasons
    return decision


def evaluate_records(recs: list[dict], fetched_at: str | None = None, *,
                     filters: dict | None = None) -> tuple[list, list]:
    """check_record 兜底 + run 内 sku 去重，同时保留硬过滤淘汰证据。"""
    seen: set[str] = set()
    kept: list[dict] = []
    rejected: list[dict] = []
    for r in recs:
        decision = _check_with_filters(r, filters)
        if not decision.ok:
            rejected.append({**to_candidate(r, fetched_at=fetched_at),
                             "elimination_stage": "hard_filter",
                             "elimination_reasons": decision.reasons})
            continue
        sku = str(r["sku"])
        if sku in seen:
            continue
        seen.add(sku)
        kept.append(to_candidate(r, fetched_at=fetched_at))
    return kept, rejected


def filter_records(recs: list[dict], fetched_at: str | None = None) -> list[dict]:
    return evaluate_records(recs, fetched_at=fetched_at)[0]


def _existing_ozon_ids() -> set[str]:
    with P.conn() as c:
        P._migrate(c)
        return {row["ozon_id"] for row in
                c.execute("SELECT ozon_id FROM products WHERE ozon_id IS NOT NULL")}


def run(leaf_ids: list[str], run_id: str | None = None, max_calls: int = 10, *,
        filters: dict | None = None, candidate_limit: int | None = None) -> dict:
    """对叶子切片分批拉池，过滤去重后落 Run 目录。max_calls=Run 调用硬上限。"""
    run_id = run_id or "run-" + datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = ROOT / "data/runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    fetched_at = datetime.now().isoformat(timespec="seconds")

    candidates: list[dict] = []
    rejected: list[dict] = []
    calls = 0
    fill_target = (candidate_limit is not None and filters
                   and filters.get("seller_type") is not None)
    for batch in batches(list(leaf_ids), BATCH):
        if calls >= max_calls:
            break
        page_number = 1
        while calls < max_calls:
            data = SF.product_report(build_body(batch, page_number=page_number,
                                                 filters=filters), run_id=run_id)
            calls += 1
            records = data.get("records") or []
            kept, rejected_batch = evaluate_records(records,
                                                    fetched_at=fetched_at, filters=filters)
            candidates.extend(kept)
            rejected.extend(rejected_batch)
            unique_count = len({c["ozonId"] for c in candidates})
            if not fill_target or unique_count >= candidate_limit:
                break
            total = data.get("total")
            if not records or not isinstance(total, int) or page_number * PAGE_SIZE >= total:
                break
            page_number += 1
        if fill_target and len({c["ozonId"] for c in candidates}) >= candidate_limit:
            break
    existing = _existing_ozon_ids()
    unique_candidates = list({c["ozonId"]: c for c in candidates}.values())
    fresh = R.rank_candidates([c for c in unique_candidates if c["ozonId"] not in existing])
    if candidate_limit is not None:
        fresh = fresh[:candidate_limit]

    (run_dir / "candidates.json").write_text(json.dumps(
        {"run_id": run_id, "source": f"seerfar {SOURCE_ENDPOINT}",
         "fetched_at": fetched_at, "rank_version": R.RANK_VERSION,
         "candidates": fresh, "rejected_candidates": rejected},
        ensure_ascii=False, indent=1), encoding="utf-8")
    tasks = [{"query": c["query"], "imageUrl": c["imageUrl"], "ozonId": c["ozonId"]}
             for c in fresh]
    (run_dir / "image-search-tasks.json").write_text(
        json.dumps(tasks, ensure_ascii=False, indent=1), encoding="utf-8")

    lines = [f"# 选品短名单 {run_id}", "",
             f"候选 {len(fresh)} 条（拉取 {calls} 次调用，去重后）", "",
             "| ozonId | 重量g | 价格₽ | 月销量 | 评分 | 类目 | 标题 |",
             "|---|---|---|---|---|---|---|"]
    for c in fresh:
        lines.append(f"| {c['ozonId']} | {c['weight']} | {c['price']} | {c['sales']} "
                     f"| {c['reviewRating']} | {c['categoryPath']} | {(c['title'] or '')[:40]} |")
    (run_dir / "shortlist.md").write_text("\n".join(lines), encoding="utf-8")

    return {"run_id": run_id, "calls": calls, "kept": len(fresh),
            "run_dir": str(run_dir)}


def approve(run_id: str, ozon_ids: list[str] | None = None) -> dict:
    """人工确认热销榜单后：按勾选去重入库 products 并推进到 scored，生成正式图搜任务。

    ozon_ids=None（CLI）确认全部；Web 传入勾选子集。
    复用 sync_to_db 去重语义：① 同 ozon_id 活跃行已存在→跳过；② 毙过不复活。
    品级无「来源关键词」，products.query 用 title（UNIQUE(query,ozon_id) 不冲突）。
    """
    run_dir = ROOT / "data/runs" / run_id
    cands = json.loads((run_dir / "candidates.json").read_text(encoding="utf-8"))["candidates"]
    if ozon_ids is not None:
        wanted = {str(i) for i in ozon_ids}
        cands = [c for c in cands if c["ozonId"] in wanted]
    inserted: list[dict] = []
    with P.conn() as c:
        P._migrate(c)
        for cand in cands:
            oz = cand["ozonId"]
            active = c.execute("SELECT 1 FROM products WHERE ozon_id=? AND state != 'dead'",
                               (oz,)).fetchone()
            if active:
                continue  # ① 活跃去重
            dead = c.execute("SELECT 1 FROM products WHERE ozon_id=?", (oz,)).fetchone()
            if dead:
                continue  # ② 毙过不复活
            metrics = {"selection": cand, "run_id": run_id}
            cur = c.execute(
                "INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
                " VALUES(?,?,?,?,?,?)",
                (cand["query"], oz, "discovered",
                 json.dumps(metrics, ensure_ascii=False), P.now(), P.now()))
            pid = cur.lastrowid
            P._event(c, pid, None, "discovered", f"approve 入库 run={run_id}")
            c.execute("UPDATE products SET state='scored', updated_at=? WHERE id=?",
                      (P.now(), pid))
            P._event(c, pid, "discovered", "scored", "品级选品确认")
            inserted.append(cand)
    tasks = [{"query": c["query"], "imageUrl": c["imageUrl"], "ozonId": c["ozonId"]}
             for c in inserted]
    (run_dir / "sourcing-approved.json").write_text(
        json.dumps(tasks, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"run_id": run_id, "inserted": len(inserted), "skipped": len(cands) - len(inserted)}


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        sys.exit(__doc__)
    if args[0] == "approve":
        print(json.dumps(approve(args[1]), ensure_ascii=False, indent=1))
        sys.exit(0)
    wl = json.loads((ROOT / "data/selection-whitelist.json").read_text(encoding="utf-8"))
    ids = wl["leaf_ids"]
    n = int(args[0]) if args else 50
    print(json.dumps(run(ids[:n]), ensure_ascii=False, indent=1))
