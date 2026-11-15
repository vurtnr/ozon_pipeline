#!/usr/bin/env python3
"""选品任务结果的中文只读展示；内部字段与原始响应不进入页面。"""
import html
import json
from pathlib import Path
from urllib.parse import urlparse

ESC = html.escape

STYLE = """
<style>
.run-summary{padding:20px;border-bottom:1px solid var(--border)}
.run-summary h2{margin-bottom:6px}.run-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:12px;padding:14px;align-items:start}
.run-card{margin:0;padding:16px;min-width:0}.run-card h3{margin-top:12px}
.run-head{display:flex;gap:12px;align-items:flex-start}.run-head>div{min-width:0}
.run-thumb{width:88px;height:110px;object-fit:cover;border-radius:8px;background:var(--card2)}
.run-score{font-size:28px;font-weight:700;color:var(--green)}
.run-table{width:100%;border-collapse:collapse;font-size:12px;margin:8px 0}
.run-table th,.run-table td{text-align:left;padding:5px;border-bottom:1px solid var(--border);vertical-align:top}
.run-table th{color:var(--dim);font-weight:500}.run-table td:last-child{text-align:right;word-break:break-word}
.run-flags{margin:8px 0}.run-flags .tag{margin:2px 4px 2px 0;display:inline-block}
.run-section-title{padding:14px 20px 0;margin-bottom:0}
.run-offer{border-top:1px solid var(--border);padding:10px 0}.run-offer h4{margin:0 0 6px}
.run-offer-head{display:flex;gap:8px;align-items:flex-start}
.run-offer-thumb{width:48px;height:60px;object-fit:cover;border-radius:6px;background:var(--card2)}
@media(max-width:480px){.run-grid{grid-template-columns:1fr;padding:10px}.run-card{padding:14px}}
</style>
"""

FLAG_LABELS = {
    "growth_semantics_unverified": "增长口径尚未核实",
    "price_headroom_proxy": "价格空间为估算",
    "seller_type_semantics_unverified": "卖家类型口径尚未核实",
    "growth_missing": "增长数据未获取",
    "return_missing": "退货未获取",
    "seller_type_missing": "卖家类型未获取",
}
COMPONENT_LABELS = {
    "growth": "增长", "demand": "需求", "price_headroom": "价格可穿透度（估算）",
    "competition_health": "竞争健康度", "return_health": "退货健康度",
    "review_quality": "评论质量",
}
IDENTITY_LABELS = {
    "passed": "一致性检查通过", "rejected": "一致性检查未通过",
    "missing_image": "缺少货源图片，未检查一致性",
}
ISSUE_MESSAGES = {
    "missing_ozon_specs": "需要补充商品规格后才能自动匹配货源",
    "ozon_spec_conflict": "商品规格存在冲突，需要人工核对",
    "invalid_offers": "货源信息不完整，需要人工核对",
    "no_identity_passed": "没有通过一致性检查的货源",
    "offer_not_comparable": "货源价格或起订量信息不完整",
    "offer_detail_not_ready": "货源详情暂不可用，请稍后重试或人工处理",
    "sku_conflict": "货源规格存在冲突，需要人工核对",
    "no_matching_sku": "没有与商品规格完全匹配的货源规格",
    "sku_not_comparable": "匹配规格的采购价不完整",
    "sourcing_query_failed": "找货查询失败，请稍后重试",
}


def _url(value) -> str:
    if isinstance(value, str) and urlparse(value).scheme in {"http", "https"}:
        return ESC(value, quote=True)
    return ""


def _show(value) -> str:
    return "未获取" if value is None or value == "" else str(value)


def _rows(values: dict) -> str:
    visible = {key: value for key, value in values.items() if value is not None}
    if not visible:
        return '<div class="dim">未获取</div>'
    return '<table class="run-table">' + "".join(
        f"<tr><th>{ESC(key)}</th><td>{ESC(_show(value))}</td></tr>"
        for key, value in visible.items()) + "</table>"


def _source(c: dict) -> str:
    return f'<div class="dim">市场数据采集时间：{ESC(_show(c.get("fetched_at")))}</div>'


def _specs(specs: dict | None) -> str:
    if not specs:
        return "未获取"
    return "；".join(f"{key}：{value}" for key, value in specs.items())


def _dimensions(dimensions: dict | None) -> str:
    if not dimensions:
        return "未获取"
    values = [dimensions.get(key) for key in ("length", "width", "height")]
    return " × ".join(_show(value) for value in values)


def _offer(offer: dict, selection: dict | None = None) -> str:
    title = ESC(_show(offer.get("title")))
    url = _url(offer.get("url"))
    linked_title = (f'<a href="{url}" target="_blank" rel="noopener noreferrer">{title} ↗</a>'
                    if url else title)
    image_url = _url(offer.get("imageUrl"))
    image = (f'<img class="run-offer-thumb" src="{image_url}" alt="{title}" loading="lazy">'
             if image_url else "")
    identity = offer.get("identity_status")
    status = IDENTITY_LABELS.get(identity, "尚未检查一致性")
    price = f"¥{_show(offer.get('price'))}" if offer.get("price") is not None else "未获取"
    if selection is None:
        choice = "尚未匹配货源"
    elif selection.get("status") == "selected":
        choice = "已选中" if offer.get("url") == selection.get("offer_url") else "未选中"
    elif selection.get("status") == "need_confirm":
        choice = "需要人工确认"
    else:
        choice = "未选中"
    shipping = offer.get("shippingTime", offer.get("shipping_time"))
    stock = offer.get("stockAmount", offer.get("stock_amount"))
    rows = {
        "价格": price, "销量": offer.get("soldCount"), "起订量": offer.get("quantityBegin"),
        "相似度": offer.get("similarity"),
        "发货时效": "未获取" if shipping is None else shipping,
        "现货信息": "未获取" if stock is None else stock,
        "货源选择": choice,
    }
    return f"""<div class="run-offer"><div class="run-offer-head">{image}<div>
<h4>{linked_title}</h4><span class="tag t-info">{ESC(status)}</span></div></div>{_rows(rows)}</div>"""


def _selection_message(selection: dict) -> str:
    for issue in selection.get("issues") or []:
        code = issue.get("code")
        if code in ISSUE_MESSAGES:
            return ISSUE_MESSAGES[code]
    return {
        "no_source": "暂未找到符合要求的货源",
        "query_failed": "找货查询失败，请稍后重试",
    }.get(selection.get("status"), "需要人工确认后继续")


def _selection(selection: dict | None) -> str:
    if selection is None:
        return ""
    if selection.get("status") != "selected":
        return (f'<h3>货源匹配结果</h3><div class="warnbox">'
                f'{ESC(_selection_message(selection))}</div>')
    snapshot = selection.get("detail_snapshot") or {}
    evidence = selection.get("selection_evidence") or {}
    sku = next((item for item in snapshot.get("skus") or []
                if str(item.get("sku_id")) == str(selection.get("sku_id"))), {})
    return f"<h3>货源匹配结果</h3><div class=\"okbox\">已找到匹配货源</div>{_rows({
        '匹配规格': _specs(evidence.get('matched_specs')),
        '货源报价（元）': evidence.get('offer_unit_price_cny'),
        '起订量': evidence.get('quantity_begin'),
        '所选规格采购价（元）': evidence.get('sku_purchase_price_cny'),
        '包装重量（克）': sku.get('package_weight_g'),
        '包装尺寸（毫米）': _dimensions(sku.get('package_dimensions_mm')),
        '货源信息采集时间': snapshot.get('fetched_at'),
    })}"


def _sourcing(sourcing: dict | None, selection: dict | None = None) -> str:
    if selection and selection.get("status") == "query_failed":
        return ""
    if sourcing is None:
        return '<h3>1688 货源</h3><div class="dim">尚未开始找货</div>'
    if not sourcing.get("ok") and sourcing.get("error"):
        return '<h3>1688 货源</h3><div class="warnbox">找货查询失败，请稍后重试</div>'
    offers = (sourcing.get("offer_checks") or sourcing.get("suppliers") or [])[:5]
    cards = "".join(_offer(offer, selection) for offer in offers)
    empty = '<div class="dim">暂未找到货源</div>'
    return f'<h3>1688 货源（最多展示 5 个）</h3>{cards or empty}'


def _stage(sourcing: dict | None, selection: dict | None = None) -> str:
    if selection is not None:
        if selection.get("status") == "selected":
            return "已匹配货源"
        if selection.get("status") == "need_confirm":
            codes = {issue.get("code") for issue in selection.get("issues") or []}
            return "需要补充规格" if "missing_ozon_specs" in codes else "需要人工确认"
        if selection.get("status") == "query_failed":
            return "找货失败"
        return "暂未找到货源"
    if sourcing is None:
        return "正在评估商品"
    if not sourcing.get("ok") and sourcing.get("error"):
        return "找货失败"
    if sourcing.get("status") == "review":
        return "需要人工确认 · 相似度较低"
    if not sourcing.get("suppliers"):
        return "暂未找到货源"
    return "正在匹配货源"


def _score(value):
    if isinstance(value, (int, float)):
        return f"{value:.2f}".rstrip("0").rstrip(".")
    return value


def _candidate_card(candidate: dict, sourcing: dict | None = None,
                    selection: dict | None = None) -> str:
    title = ESC(_show(candidate.get("title") or candidate.get("query")))
    url = _url(candidate.get("productUrl"))
    linked_title = (f'<a href="{url}" target="_blank" rel="noopener noreferrer">{title} ↗</a>'
                    if url else title)
    image_url = _url(candidate.get("imageUrl"))
    image = (f'<img class="run-thumb" src="{image_url}" alt="{title}" loading="lazy">'
             if image_url else "")
    flag_values = candidate.get("flags") or []
    flags = "".join(
        f'<span class="tag t-warn">{ESC(FLAG_LABELS.get(flag, "需要关注的数据质量"))}</span>'
        for flag in flag_values)
    components = {}
    unknown = 0
    for key, value in (candidate.get("score_components") or {}).items():
        if key in COMPONENT_LABELS:
            label = COMPONENT_LABELS[key]
        else:
            unknown += 1
            label = f"其他评分项 {unknown}"
        components[label] = _score(value)
    return f"""<article class="card run-card" data-ozon-id="{ESC(str(candidate.get('ozonId') or ''))}">
<div class="run-head">{image}<div><h3>{linked_title}</h3>
<div class="dim">Ozon 商品编号：{ESC(_show(candidate.get('ozonId')))} · 当前阶段：{_stage(sourcing, selection)}</div>
<div class="run-score">{ESC(_show(candidate.get('score_total')))}<small>/100</small></div></div></div>
{_rows({'推荐方向': candidate.get('recommended_direction'), '类目': candidate.get('categoryPath'),
        '售价（卢布）': candidate.get('price'), '重量（克）': candidate.get('weight'),
        '月销量': candidate.get('sales'), '评论评分': candidate.get('reviewRating')})}
<h3>评分构成</h3>{_rows(components)}
{f'<details class="run-flags"><summary>数据提醒（{len(flag_values)}）</summary>{flags}</details>' if flags else '<span class="dim">无特别风险提示</span>'}
{_source(candidate)}
{_sourcing(sourcing, selection)}
{_selection(selection)}
<div class="dim">趋势复核与收益检查将在你确认后继续</div>
</article>"""


def _rejected_card(candidate: dict) -> str:
    reasons = candidate.get("elimination_reasons") or []
    reason_html = "".join(f"<li>{ESC(_show(reason))}</li>" for reason in reasons) or "<li>未记录</li>"
    return f"""<article class="card run-card"><h3>{ESC(_show(candidate.get('title') or candidate.get('query')))}</h3>
{_rows({'类目': candidate.get('categoryPath')})}<strong>未入选原因</strong><ul>{reason_html}</ul></article>"""


def render_run(run_dir: Path) -> str:
    """从任务 artifact 渲染中文结果；只读，不触发外部调用。"""
    payload = json.loads((run_dir / "candidates.json").read_text(encoding="utf-8"))
    candidates = payload.get("candidates") or []
    rejected_values = payload.get("rejected_candidates")
    rejected = rejected_values or []
    sourcing_file = run_dir / "sourcing.json"
    sourcing = json.loads(sourcing_file.read_text(encoding="utf-8")) if sourcing_file.exists() else []
    sourcing_by_id = {str(s.get("ozonId")): s for s in sourcing if s.get("ozonId") is not None}
    selection_file = run_dir / "source-selection.json"
    selections = (json.loads(selection_file.read_text(encoding="utf-8"))
                  if selection_file.exists() else [])
    selection_by_id = {str(s.get("ozonId")): s for s in selections if s.get("ozonId") is not None}
    cards = "".join(_candidate_card(
        candidate, sourcing_by_id.get(str(candidate.get("ozonId"))),
        selection_by_id.get(str(candidate.get("ozonId")))) for candidate in candidates)
    rejected_cards = "".join(_rejected_card(candidate) for candidate in rejected)
    rejected_summary = ("数量未记录" if rejected_values is None else f"{len(rejected)} 个商品")
    rejected_empty = ("早期任务未记录筛选明细" if rejected_values is None else "没有未入选商品")
    return f"""{STYLE}<header class="run-summary"><h2>选品任务结果</h2>
<div class="dim">候选 {len(candidates)} 个 · 只读结果，不会自动生图或上架</div></header>
<main class="run-grid">{cards or '<div class="dim">暂无符合条件的候选商品</div>'}</main>
<h3 class="run-section-title">未进入候选的商品：{rejected_summary}</h3>
<section class="run-grid">{rejected_cards or rejected_empty}</section>"""
