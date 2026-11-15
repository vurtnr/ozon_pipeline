#!/usr/bin/env python3
"""Run candidates/sourcing/source-selection JSON 的只读展示，不触发外部调用。"""
import html
import json
from pathlib import Path
from urllib.parse import urlparse

ESC = html.escape

STYLE = """
<style>
.run-summary{padding:16px 20px;border-bottom:1px solid var(--border)}
.run-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:12px;padding:14px;align-items:start}
.run-card{margin:0;padding:16px;min-width:0}.run-card h3{margin-top:0}
.run-head{display:flex;gap:12px;align-items:flex-start}.run-head>div{min-width:0}
.run-thumb{width:88px;height:110px;object-fit:cover;border-radius:8px;background:var(--card2)}
.run-score{font-size:28px;font-weight:700;color:var(--green)}
.run-table{width:100%;border-collapse:collapse;font-size:12px;margin:8px 0}
.run-table th,.run-table td{text-align:left;padding:5px;border-bottom:1px solid var(--border);vertical-align:top}
.run-table th{color:var(--dim);font-weight:500}.run-table td:last-child{text-align:right;word-break:break-word}
.run-flags{margin:8px 0}.run-flags code{margin:2px 4px 2px 0;display:inline-block}
.run-raw{max-height:300px;overflow:auto;white-space:pre-wrap;word-break:break-word;font-size:11px}
.run-section-title{padding:14px 20px 0;margin-bottom:0}
.run-offer{border-top:1px solid var(--border);padding:10px 0}.run-offer h4{margin:0 0 6px}
.run-offer-head{display:flex;gap:8px;align-items:flex-start}
.run-offer-thumb{width:48px;height:60px;object-fit:cover;border-radius:6px;background:var(--card2)}
</style>
"""

FLAG_LABELS = {
    "growth_semantics_unverified": "增长语义未核实",
    "price_headroom_proxy": "价格空间为估算",
    "seller_type_semantics_unverified": "卖家类型语义未核实",
    "growth_missing": "增长未获取",
    "return_missing": "退货未获取",
    "seller_type_missing": "卖家类型未获取",
}
COMPONENT_LABELS = {
    "growth": "增长", "demand": "需求", "price_headroom": "价格可穿透度（估算）",
    "competition_health": "竞争健康度", "return_health": "退货健康度",
    "review_quality": "评论质量",
}
IDENTITY_LABELS = {
    "passed": "同一性通过", "rejected": "同一性未通过",
    "missing_image": "缺货源图，未执行同一性检查",
}


def _url(value) -> str:
    if isinstance(value, str) and urlparse(value).scheme in {"http", "https"}:
        return ESC(value, quote=True)
    return ""


def _show(value) -> str:
    if value is None or value == "":
        return "未获取"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _rows(values: dict, labels: dict | None = None) -> str:
    if not values:
        return '<div class="dim">未获取</div>'
    labels = labels or {}
    return '<table class="run-table">' + "".join(
        f"<tr><th>{ESC(labels.get(key, key))}</th><td>{ESC(_show(value))}</td></tr>"
        for key, value in values.items()) + "</table>"


def _source(c: dict) -> str:
    return (f'<div class="dim">来源：{ESC(_show(c.get("source_endpoint")))} · '
            f'采集时间：{ESC(_show(c.get("fetched_at")))}</div>')


def _offer(o: dict, selection: dict | None = None) -> str:
    title = ESC(_show(o.get("title")))
    url = _url(o.get("url"))
    linked_title = (f'<a href="{url}" target="_blank" rel="noopener noreferrer">{title} ↗</a>'
                    if url else title)
    image_url = _url(o.get("imageUrl"))
    image = (f'<img class="run-offer-thumb" src="{image_url}" alt="{title}" loading="lazy">'
             if image_url else "")
    identity = o.get("identity_status")
    status = IDENTITY_LABELS.get(identity, identity or "未记录")
    price = f"¥{_show(o.get('price'))}" if o.get("price") is not None else "未获取"
    stock = o.get("stockAmount", o.get("stock_amount"))
    shipping = o.get("shippingTime", o.get("shipping_time"))
    rows = {'价格': price, '销量': o.get('soldCount'), '起订量': o.get('quantityBegin'),
            '相似度': o.get('similarity'), '发货时效': shipping, '现货信息': stock}
    if selection is None:
        rows.update({'自动选源': '未执行自动选源',
                     '价格/规格依据': o.get('selection_evidence')})
    elif selection.get("status") == "selected":
        rows['自动选源'] = ('已选中' if o.get('url') == selection.get('offer_url')
                          else '未选中')
    else:
        rows['自动选源'] = selection.get('status') or '未记录'
    return f"""<div class="run-offer"><div class="run-offer-head">{image}<div>
<h4>{linked_title}</h4><span class="tag t-info">{ESC(status)}</span></div></div>
{_rows(rows)}</div>"""


def _selection(s: dict | None) -> str:
    if s is None:
        return ""
    status = str(s.get("status") or "未记录")
    if status != "selected":
        issues = "".join(
            f'<div class="warnbox">{ESC(_show(i.get("code")))}：'
            f'{ESC(_show(i.get("message")))}</div>' for i in s.get("issues") or [])
        return f'<h3>自动选源：{ESC(status)}</h3>{issues}'
    snapshot = s.get("detail_snapshot") or {}
    evidence = s.get("selection_evidence") or {}
    sku = next((item for item in snapshot.get("skus") or []
                if str(item.get("sku_id")) == str(s.get("sku_id"))), {})
    return f"<h3>自动选源：selected</h3>{_rows({
        'offer_id': s.get('offer_id'), 'sku_id': s.get('sku_id'),
        '匹配规格': evidence.get('matched_specs'),
        'offer 单件价（CNY）': evidence.get('offer_unit_price_cny'),
        '起订量': evidence.get('quantity_begin'),
        'SKU 采购价（CNY）': evidence.get('sku_purchase_price_cny'),
        '包装重量（g）': sku.get('package_weight_g'),
        '包装尺寸（mm）': sku.get('package_dimensions_mm'),
        'parser_version': snapshot.get('parser_version'),
        '详情采集时间': snapshot.get('fetched_at'),
    })}"


def _sourcing(s: dict | None, selection: dict | None = None) -> str:
    if s is None:
        return '<h3>1688 货源</h3><div class="dim">尚未执行 1688 找货</div>'
    if not s.get("ok") and s.get("error"):
        return (f'<h3>1688 货源</h3><div class="warnbox">查询失败：'
                f'{ESC(_show(s.get("error")))}</div>')
    offers = (s.get("offer_checks") or s.get("suppliers") or [])[:5]
    cards = "".join(_offer(o, selection) for o in offers)
    empty = '<div class="dim">无货源</div>'
    return f'<h3>1688 货源（top {len(offers)}）</h3>{cards or empty}'


def _stage(s: dict | None, selection: dict | None = None) -> str:
    if selection is not None:
        return {
            "selected": "1688 已选源",
            "need_confirm": "need_confirm · 自动选源",
            "no_source": "无货源",
            "query_failed": "1688 查询失败",
        }.get(selection.get("status"), "need_confirm · 自动选源")
    if s is None:
        return "确定性评分"
    if not s.get("ok") and s.get("error"):
        return "1688 查询失败"
    if s.get("status") == "review":
        return "need_confirm · 相似度低置信"
    if not s.get("suppliers"):
        return "无货源"
    return "1688 已找货 · 待详情选源"


def _candidate_card(c: dict, sourcing: dict | None = None,
                    selection: dict | None = None) -> str:
    title = ESC(_show(c.get("title") or c.get("query")))
    url = _url(c.get("productUrl"))
    linked_title = f'<a href="{url}" target="_blank" rel="noopener noreferrer">{title} ↗</a>' if url else title
    image_url = _url(c.get("imageUrl"))
    image = (f'<img class="run-thumb" src="{image_url}" alt="{title}" loading="lazy">'
             if image_url else "")
    flags = "".join(
        f'<span class="tag t-warn">{ESC(FLAG_LABELS.get(flag, flag))}</span><code>{ESC(flag)}</code>'
        for flag in c.get("flags") or [])
    raw = ESC(json.dumps(c.get("source_metrics") or {}, ensure_ascii=False, indent=2))
    stage = _stage(sourcing, selection)
    return f"""<article class="card run-card" data-ozon-id="{ESC(str(c.get('ozonId') or ''))}">
<div class="run-head">{image}<div><h3>{linked_title}</h3>
<div class="dim">Ozon ID：{ESC(_show(c.get('ozonId')))} · 当前阶段：{stage}</div>
<div class="run-score">{ESC(_show(c.get('score_total')))}<small>/100</small></div>
<div class="dim">rank_version：{ESC(_show(c.get('rank_version')))}</div></div></div>
{_rows({'命中热词/查询': c.get('query'), '推荐方向': c.get('recommended_direction'),
        '类目': c.get('categoryPath'), '类目确认状态': c.get('category_confirmation_status'),
        '淘汰原因': '无（仍在候选池）'})}
<h3>分项得分</h3>{_rows(c.get('score_components') or {}, COMPONENT_LABELS)}
<div class="run-flags">{flags or '<span class="dim">无 flags</span>'}</div>
<h3>评分证据与原始指标</h3>{_rows(c.get('evidence_fields') or {})}
<details><summary>查看完整 source_metrics</summary><pre class="run-raw">{raw}</pre></details>
{_source(c)}
{_sourcing(sourcing, selection)}
{_selection(selection)}
<div class="dim">趋势复查：未执行 · 经济检查：未执行；评分仅用于排序，不代表硬闸通过。</div>
</article>"""


def _rejected_card(c: dict) -> str:
    reasons = c.get("elimination_reasons") or []
    reason_html = "".join(f"<li>{ESC(_show(reason))}</li>" for reason in reasons) or "<li>未记录</li>"
    raw = ESC(json.dumps(c.get("source_metrics") or {}, ensure_ascii=False, indent=2))
    return f"""<article class="card run-card"><h3>{ESC(_show(c.get('title') or c.get('query')))}</h3>
<div class="dim">Ozon ID：{ESC(_show(c.get('ozonId')))} · 当前阶段：已淘汰</div>
{_rows({'类目': c.get('categoryPath'), '淘汰阶段': c.get('elimination_stage')})}
<strong>淘汰原因</strong><ul>{reason_html}</ul>
<details><summary>查看完整 source_metrics</summary><pre class="run-raw">{raw}</pre></details>
{_source(c)}</article>"""


def render_run(run_dir: Path) -> str:
    """从 Run artifact 渲染候选分析 body；调用方负责 HTML 页面外壳。"""
    payload = json.loads((run_dir / "candidates.json").read_text(encoding="utf-8"))
    candidates = payload.get("candidates") or []
    rejected_values = payload.get("rejected_candidates")
    rejected = rejected_values or []
    rejected_count = len(rejected) if rejected_values is not None else "未记录"
    rejected_empty = "无淘汰记录" if rejected_values is not None else "旧 Run 未记录硬过滤淘汰数据"
    sourcing_file = run_dir / "sourcing.json"
    sourcing = json.loads(sourcing_file.read_text(encoding="utf-8")) if sourcing_file.exists() else []
    by_ozon_id = {str(s.get("ozonId")): s for s in sourcing if s.get("ozonId") is not None}
    selection_file = run_dir / "source-selection.json"
    selections = (json.loads(selection_file.read_text(encoding="utf-8"))
                  if selection_file.exists() else [])
    selection_by_ozon_id = {
        str(s.get("ozonId")): s for s in selections if s.get("ozonId") is not None}
    cards = "".join(_candidate_card(
        c, by_ozon_id.get(str(c.get("ozonId"))),
        selection_by_ozon_id.get(str(c.get("ozonId")))) for c in candidates)
    rejected_cards = "".join(_rejected_card(c) for c in rejected)
    return f"""{STYLE}<header class="run-summary"><h2>Run {ESC(_show(payload.get('run_id') or run_dir.name))} · 候选分析</h2>
<div class="dim">候选 {len(candidates)} · 硬过滤淘汰 {rejected_count} · 只读页面，不触发外部 API</div></header>
<main class="run-grid">{cards or '<div class="dim">无候选</div>'}</main>
<h3 class="run-section-title">硬过滤淘汰（{rejected_count}）</h3>
<section class="run-grid">{rejected_cards or rejected_empty}</section>"""
