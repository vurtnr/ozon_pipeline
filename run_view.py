#!/usr/bin/env python3
"""选品任务结果与货源核验的中文页面。"""
import html
import json
import sqlite3
import sys
from pathlib import Path
from urllib.parse import quote, urlparse

import pipeline as P
import imaging_queue as IQ
import product_links as PL
import selection_runner as SR
import selection_view as SV
import source_research as SEARCH
import source_selection as SS

ESC = html.escape

STYLE = """
<style>
.run-summary{padding:20px;border-bottom:1px solid var(--border)}
.run-summary h2{margin:0 0 6px}
.run-results{padding:0 16px 16px;min-width:0}
.run-scroll{overflow-x:auto;max-width:100%;border:1px solid var(--border);border-radius:8px}
.run-results-table{width:100%;min-width:800px;table-layout:fixed;border-collapse:collapse;font-size:13px}
.run-results-table :is(th,td){text-align:left;padding:12px 10px;vertical-align:top;overflow-wrap:anywhere}
.run-results-table thead{background:var(--card2);color:var(--dim)}
.run-results-table tbody{border-top:1px solid var(--border)}
.run-results-table .run-select-col{width:42px}
.run-results-table .run-state-col{width:19%}
.run-results-table .run-action-col{width:126px}
.run-results-table input[type=checkbox]{accent-color:var(--accent);width:17px;height:17px;margin:0}
.run-results-table :focus-visible,.run-scroll:focus-visible,.run-archive summary:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.run-card:has(.run-select:checked) .run-data{background:color-mix(in srgb,var(--accent) 9%,var(--card))}
.run-summary-cell{display:flex;gap:10px;align-items:flex-start}
.run-summary-cell>div{min-width:0}
.run-data .run-thumb{display:block;width:52px;height:58px;object-fit:contain;border-radius:6px;background:var(--card2);flex-shrink:0}
.run-data :is(.run-thumb,.zoomable){flex-shrink:0}
.run-name{display:block;font-weight:600;line-height:1.45}
.run-meta{margin:4px 0 0;font-size:12px;color:var(--dim);font-variant-numeric:tabular-nums}
.run-facts{display:flex;flex-wrap:wrap;gap:3px 12px;margin:5px 0 0}
.run-facts div{display:flex;gap:4px;align-items:baseline}
.run-facts dt{color:var(--dim);font-size:12px}.run-facts dd{margin:0;font-variant-numeric:tabular-nums;font-weight:600}
.run-actions,.run-stage{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.run-actions>.btn{padding:5px 8px;text-align:left}
.run-actions>.run-discard{color:var(--dim)}
.run-details td{background:var(--card);padding:14px 18px;border-top:1px solid var(--border)}
.run-details-content{width:min(720px,calc(100vw - 76px));max-width:100%}
.run-details-content h3{margin:12px 0 6px}.run-details-content summary{cursor:pointer}
.run-details[hidden],.run-results [hidden]{display:none}
.run-empty{padding:12px 0;color:var(--dim)}
.run-archive{margin-top:12px}.run-archive summary{cursor:pointer;padding:8px 0}
.run-row-status:not(:empty){margin:8px 0;color:var(--dim)}
.run-table{margin:8px 0}
.run-flags{margin:8px 0}.run-flags .tag{margin:2px 4px 2px 0;display:inline-block}
.run-offer{border-top:1px solid var(--border);padding:10px 0}.run-offer h4{margin:0 0 6px}
.run-offer-head{display:flex;gap:8px;align-items:flex-start}
.run-offer-thumb{width:48px;height:60px;object-fit:cover;border-radius:6px;background:var(--card2)}
.queue-bar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-top:10px}
.queue-bar progress{width:100%;max-width:100%;height:10px;flex-basis:100%;accent-color:var(--accent)}
.img-progress{flex-basis:100%;display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:12px;color:var(--dim)}
.imaging-error[hidden]{display:none}
.img-progress progress{width:140px;max-width:40vw;height:6px;accent-color:var(--accent)}
.offer-pick{display:flex;flex-direction:column;align-items:center;gap:4px;font-size:12px;color:var(--dim);cursor:pointer}
.offer-pick input{accent-color:var(--accent);width:16px;height:16px;cursor:pointer}
.zoomable{cursor:zoom-in;display:block}
.run-offer-excluded{opacity:.55}
.run-excluded{margin:8px 0}.run-excluded summary{cursor:pointer;color:var(--dim);font-size:12px}
.source-research{margin-top:12px;padding-top:10px;border-top:1px solid var(--border);display:flex;flex-direction:column;gap:8px;align-items:flex-start}
.source-research .research-status{margin:0;font-size:13px}
.offer-pick input:disabled{cursor:not-allowed}
.offer-pick:has(input:disabled){opacity:.55;cursor:not-allowed}
.source-identity{margin-top:14px;padding-top:12px;border-top:1px solid var(--border);scroll-margin-top:16px}
.source-identity [hidden]{display:none}
.identity-head,.identity-actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.identity-head{justify-content:space-between;margin-bottom:10px}.run-details-content .identity-head h3{margin:0}
.identity-compare{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-bottom:12px}
.identity-compare figure{margin:0;min-width:0;overflow-wrap:anywhere}
.identity-compare figcaption{font-weight:600;margin-bottom:6px}
.identity-picture,.identity-offer-photo{display:grid;place-items:center}
.identity-picture{aspect-ratio:4/3;background:var(--card2);border-radius:6px;overflow:hidden;text-align:center}
.identity-picture :is(a,div){width:100%;height:100%;min-width:0;min-height:0}
.identity-picture img{display:block;width:100%;height:100%;object-fit:contain}
.identity-caption{margin:5px 0 0;font-size:12px}
.identity-controls{display:grid;gap:10px;border:0;padding:0;margin:0;min-width:0}
.identity-evidence{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,145px),1fr));gap:8px}
.identity-field{display:grid;gap:4px;min-width:0;font-size:13px}
.identity-field :is(input,select,textarea){width:100%;min-width:0;color-scheme:dark;background:var(--card2);color:var(--text);border:1px solid var(--border);border-radius:6px;padding:7px 9px;font:inherit}
.identity-field textarea{resize:vertical}.identity-field input[type=file]::file-selector-button{font:inherit}
.identity-field [aria-invalid=true]{border-color:var(--red)}
.identity-field :is(input,select,textarea):focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.identity-error{color:var(--red)}.identity-message{margin:0;font-size:13px;overflow-wrap:anywhere}
.run-stage .identity-stale{flex-basis:100%}.img-progress[hidden]{display:none}
.identity-message:not(:empty){margin-top:6px}
.source-identity .btn:disabled,.run-stage .btn:disabled,#batch-btn:disabled{cursor:not-allowed}
@media(max-width:660px){.run-summary{padding:14px}.run-results{padding:0 10px 10px}}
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
    "accepted": "同款核验通过", "review": "同款待复核", "error": "同款核验失败",
    "passed": "一致性检查通过", "rejected": "一致性检查未通过",
    "missing_image": "缺少货源图片，未检查一致性",
}
IDENTITY_UNRESOLVED = {
    "identity_error": "同款核验失败，请重试",
    "no_source_review": "同款证据不足，需要人工复核",
}
VERDICT_LABELS = {"pending": "待核验", "same": "确认同款", "review": "证据不足", "different": "明确不同款"}
EVIDENCE_HINTS = {
    "model": "例如型号、外形与构造", "function": "例如用途、功能或工作方式",
    "specs": "例如尺寸、容量或功率", "contents": "例如主体、配件及各自数量",
}
ISSUE_MESSAGES = {
    "missing_ozon_specs": "需要补充商品规格后才能自动匹配货源",
    "ozon_spec_conflict": "商品规格存在冲突，需要人工核对",
    "invalid_offers": "货源信息不完整，需要人工核对",
    "no_identity_passed": "没有通过一致性检查的货源",
    "similarity_below_threshold": "图搜相似度不足",
    "no_single_piece_moq": "无单件可拿货源（起订量均大于 1）",
    "offer_not_comparable": "货源价格或起订量信息不完整",
    "offer_detail_not_ready": "货源详情暂不可用，请稍后重试或人工处理",
    "sku_conflict": "货源规格存在冲突，需要人工核对",
    "no_matching_sku": "没有与商品规格完全匹配的货源规格",
    "sku_not_comparable": "匹配规格的采购价不完整",
    "all_different": "采集到的 SKU 明确不同款，请人工复核或重新找货。",
    "same_sku_unconfirmed": "当前 SKU 的同款证据不足，请人工复核。",
    "target_class_unknown": "缺少能够比较具体 SKU 的目标款证据，请人工复核。",
    "minimum_unresolved": "可能还有更便宜的合格 SKU，最低价未决。",
    "sku_unavailable": "同款 SKU 缺货或无法单件采购，请人工复核。"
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


def _offer(offer: dict, selection: dict | None = None, pid: int | None = None,
           chosen_url: str | None = None, urls: list | None = None,
           idx: int = 0, reason: str = "", pick_disabled: bool = False) -> str:
    title = ESC(_show(offer.get("title")))
    linked_title = PL.anchor(PL.offer_url(offer.get("url"), offer.get("offer_id")),
                             _show(offer.get("title"))) or title
    image_url = _url(offer.get("imageUrl"))
    zoom = (f' onclick="openLightbox({ESC(json.dumps(urls or [image_url]), quote=True)},'
            f'{idx});return false"' if image_url else "")
    image = (f'<a href="{image_url}" class="zoomable"{zoom}>'
             f'<img class="run-offer-thumb" src="{image_url}" alt="{title}" '
             f'loading="lazy" referrerpolicy="no-referrer"></a>'
             if image_url else "")
    identity = offer.get("identity_status")
    status = ("当前货源" if offer.get("url") == chosen_url else "候选货源") if pid is not None else (
        IDENTITY_LABELS.get(identity, "同一性由人工审图核对"))
    price = f"¥{_show(offer.get('price'))}" if offer.get("price") is not None else "未获取"
    if selection is None:
        choice = "尚未匹配货源"
    elif selection.get("status") == "selected":
        choice = "已选中" if offer.get("url") == selection.get("offer_url") else "未选中"
    elif selection.get("status") == "awaiting_choice":
        choice = "已选中" if chosen_url and offer.get("url") == chosen_url else "未选中"
    elif selection.get("status") == "need_confirm":
        choice = "需要人工确认"
    else:
        choice = "未选中"
    shipping = offer.get("shippingTime", offer.get("shipping_time"))
    stock = offer.get("stockAmount", offer.get("stock_amount"))
    rows = {
        "展示报价": price, "销量": offer.get("soldCount"), "起订量": offer.get("quantityBegin"),
        "相似度": offer.get("similarity"),
        "发货时效": "未获取" if shipping is None else shipping,
        "现货信息": "未获取" if stock is None else stock,
        "货源选择": choice,
    }
    if pid is not None:
        checked = " checked" if offer.get("url") == chosen_url else ""
        dis = " disabled" if pick_disabled else ""
        mark = "已选" if checked else "改选" if chosen_url else "选用"
        pick = (f'<label class="offer-pick"><input type="radio" name="source-{pid}" '
                f'value="{ESC(offer.get("url") or "", quote=True)}"{checked}{dis} '
                f'onchange="pickSource({pid}, this.value)">'
                f'<span class="pick-mark">{mark}</span></label>')
        rows.pop("货源选择")
    else:
        pick = ""
    tag = (f'<span class="tag t-warn">{ESC(reason)}</span>' if reason
           else f'<span class="tag t-info">{ESC(status)}</span>')
    cls = "run-offer run-offer-excluded" if reason else "run-offer"
    evidence = ((selection or {}).get('selection_evidence') or {}).get('sku_assessments') or []
    offer_id = SS._offer_id(offer)
    assessments = []
    for sku in evidence:
        if sku.get('offer_id') != offer_id:
            continue
        verdict = {'same': '同款证据通过', 'insufficient': '证据不足', 'different': '明确不同款'}.get(sku.get('verdict'), '待核对')
        name = 'SKU ' + str(sku['sku_id']) if sku.get('sku_id') else '货源资料'
        why = '；'.join(str(item['message']) for item in sku.get('reasons', []) if item.get('message'))
        price_detail = f"单件采购价 ¥{sku['unit_price_cny']}" if sku.get('unit_price_cny') is not None else ''
        facts = ' · '.join(str(v) for v in (sku.get('sku_text'), price_detail, why) if v)
        assessments.append(f'<li><strong>{ESC(name)} · {verdict}</strong>{f"<p>{ESC(facts)}</p>" if facts else ""}</li>')
    checks = (f'<details><summary>自动同款核验（{len(assessments)}）</summary><ul>{"".join(assessments)}</ul></details>'
              if assessments else '')
    return f"""<div class="{cls}"><div class="run-offer-head">{pick}{image}<div>
<h4>{linked_title}</h4>{tag}</div></div>{_rows(rows)}{checks}</div>"""


def _selection_message(selection: dict) -> str:
    for issue in selection.get("issues") or []:
        code = issue.get("code")
        if code in ISSUE_MESSAGES:
            return ISSUE_MESSAGES[code]
    return {
        "no_source": "暂未找到符合要求的货源",
    }.get(selection.get("status"), "需要人工确认后继续")


def _selection(selection: dict | None, product: dict | None = None) -> str:
    if selection is None or selection.get("status") == "query_failed":
        return ""
    if selection.get("status") == "awaiting_choice":
        # 重搜后旧系统选源证据作废：未重选只催促，已重选展示实际 sourcing_url
        chosen = (product or {}).get("sourcing_url")
        if not chosen:
            return ('<h3>货源匹配结果</h3><div class="warnbox">'
                    '待选择货源：重新图搜已完成，请在上方 1688 货源中重新选择</div>')
        link = PL.anchor(PL.offer_url(chosen), "查看所选货源")
        return ('<h3>货源匹配结果</h3><div class="okbox">已重新选择货源'
                + (f'：{link}' if link else '') + '</div>')
    if selection.get("status") != "selected":
        return (f'<h3>货源匹配结果</h3><div class="warnbox">'
                f'{ESC(_selection_message(selection))}</div>')
    override = (product and product.get("sourcing_url")
                and product["sourcing_url"] != selection.get("offer_url"))
    source = ((product or {}).get("metrics") or {}).get("sourcing") or {}
    changed_sku = source and str(source.get("sku_id") or "") != str(selection.get("sku_id") or "")
    heading = "货源匹配结果"
    note = '<div class="okbox">已找到匹配货源</div>'
    if override or changed_sku:
        heading = "系统原选货源记录"
        change = "已改选货源" if override else "已更换 SKU"
        note = f'<div class="warnbox">{change}，下方为原选 SKU 的规格与报价。</div>'
    snapshot = selection.get("detail_snapshot") or {}
    evidence = selection.get("selection_evidence") or {}
    sku = next((item for item in snapshot.get("skus") or []
                if str(item.get("sku_id")) == str(selection.get("sku_id"))), {})
    return f"<h3>{heading}</h3>{note}{_rows({
        '目标款规格': _specs(evidence.get('matched_specs')),
        '供应商 SKU 规格': _specs(sku.get('sku_specs')),
        '货源展示报价（元）': evidence.get('offer_unit_price_cny'),
        '起订量': evidence.get('quantity_begin'),
        '所选规格采购价（元）': evidence.get('sku_purchase_price_cny'),
        '包装重量（克）': sku.get('package_weight_g'),
        '包装尺寸（毫米）': _dimensions(sku.get('package_dimensions_mm')),
        '货源信息采集时间': snapshot.get('fetched_at'),
    })}"


def _research(product: dict | None, *, failed: bool = False) -> str:
    """重新图搜入口：仅 scored/sourced 开放；后续阶段说明不可改源。"""
    if not product:
        return ""
    state = product.get("state")
    if state not in ("scored", "sourced"):
        note = ("商品已毙，不可更换货源" if state == "dead"
                else "已进入生图/审核/上架流程，不可更换货源")
        return f'<div class="dim">{note}</div>'
    record = product.get("source_search") or {}
    rs = str(record.get("state") or "idle")
    pid = product["pid"]
    running = rs == "running"
    if running:
        status = ('<div class="research-status dim" role="status">'
                  + ESC(str(record.get("message") or "正在重新图搜，请稍候…")) + "</div>")
    elif rs in ("failed", "interrupted"):
        status = ('<div class="research-status warnbox" role="status">'
                  + ESC(SEARCH.search_message(record) or "重新图搜未完成，请重试。") + "</div>")
    elif rs == "succeeded" and not product.get("sourcing_url"):
        status = ('<div class="research-status okbox" role="status">'
                  + ESC(str(record.get("message") or "图搜完成，请重新选择货源。")) + "</div>")
    else:
        status = '<div class="research-status" role="status" hidden></div>'
    return (f'<div class="source-research" data-pid="{pid}" data-state="{ESC(rs, quote=True)}">'
            '<div class="dim">将使用原商品图 + 视觉模型识别出的商品文字，重新在 1688 图搜'
            '（需调用视觉模型与 1688，耗时较长）。</div>'
            f'<button class="btn btn-ghost btn-research" data-pid="{pid}"'
            f'{" disabled" if running else ""}>{"重新图搜" if failed else "货源不对？重新图搜"}</button>'
            f'{status}</div>')


def _offer_exclusion(offer: dict) -> str:
    reasons = []
    sim = SS._similarity(offer.get('similarity'))
    if sim < SS.SIM_MIN:
        reasons.append(f'相似度 {sim:.2f} < {SS.SIM_MIN}')
    if SS._moq(offer.get('quantityBegin')) != 1:
        reasons.append(f"起订量 {offer.get('quantityBegin')}，非单件")
    if SS._decimal(offer.get('price')) is None:
        reasons.append('报价不可解析')
    return '；'.join(reasons)


def _sourcing(sourcing: dict | None, selection: dict | None = None,
              product: dict | None = None) -> str:
    if selection and selection.get("status") == "query_failed":
        return _research(product)
    if sourcing is None:
        return '<h3>1688 货源</h3>' + _research(product) + '<div class="dim">尚未开始找货</div>'
    unresolved = IDENTITY_UNRESOLVED.get(sourcing.get("status"))
    if unresolved:
        pending = (offer for offer in sourcing.get("offer_checks") or []
                   if offer.get("identity_status") in ("review", "error", "missing_image"))
        cards = "".join(_offer(offer, selection) for offer in pending)
        return f'<h3>1688 货源</h3>{_research(product)}<div class="warnbox">{unresolved}</div>{cards}'
    if not sourcing.get("ok") and sourcing.get("error"):
        return _research(product)
    sups = sourcing.get("suppliers") or []
    pid = product["pid"] if product and product.get("state") in ("scored", "sourced") else None
    if pid is None:
        checks = sourcing.get("offer_checks")
        offers = ([o for o in checks if o.get("identity_status") == "passed"]
                  if checks and not any(s.get("identity_status") == "accepted" for s in sups) else sups)[:5]
        if selection and selection.get("status") in ("selected", "awaiting_choice"):
            # 起订量顺延可能让胜出 offer 跌出前 5，选中者必须可见
            url = (selection.get("offer_url") if selection.get("status") == "selected"
                   else (product or {}).get("sourcing_url"))
            if url and not any(o.get("url") == url for o in offers):
                chosen = next((o for o in sups if o.get("url") == url), None)
                if chosen:
                    offers = offers + [chosen]
        cards = "".join(_offer(offer, selection,
                               chosen_url=(product or {}).get("sourcing_url")) for offer in offers)
        empty = '<div class="dim">暂未找到货源</div>'
        return f'<h3>1688 货源</h3>{_research(product)}{cards or empty}'
    # user-decided 2026-11-17：sourced 品货源可单选；不合格灰显带原因
    elig, excl = [], []
    for o in sups:
        reason = _offer_exclusion(o)
        (excl if reason else elig).append((o, reason))
    urls = [_url(o.get("imageUrl")) for o, _ in elig if o.get("imageUrl")]
    pos = {u: i for i, u in enumerate(urls)}
    chosen = (product or {}).get("sourcing_url")
    running = (product.get("source_search") or {}).get("state") == "running"
    cards = "".join(_offer(o, selection, pid, chosen, urls,
                           pos.get(_url(o.get("imageUrl")), 0), pick_disabled=running)
                    for o, _ in elig)
    ex = "".join(_offer(o, selection, reason=r) for o, r in excl)
    empty = '<div class="dim">暂未找到合格货源</div>'
    return (f'<h3>1688 货源</h3>{_research(product)}'
            '<div class="dim">选用货源后核验具体 SKU。改选会清除原核验结果。</div>'
            '<p class="source-choice-message identity-message" role="status"></p>'
            f'{cards or empty}'
            + (f'<details class="run-excluded"><summary>排除货源（{len(excl)}）</summary>'
               f'{ex}</details>' if ex else ""))


def _stage(sourcing: dict | None, selection: dict | None = None,
           product: dict | None = None) -> str:
    if product and (product.get("source_search") or {}).get("state") == "running":
        return "重新图搜中"
    unresolved = IDENTITY_UNRESOLVED.get((sourcing or {}).get("status"))
    if unresolved:
        return unresolved
    if selection is not None:
        if selection.get("status") == "awaiting_choice":
            return "已匹配货源" if (product or {}).get("sourcing_url") else "待选择货源"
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


def _identity_image(url: str, alt: str) -> str:
    if not url:
        return '<span class="dim">未获取图片</span>'
    return (f'<a href="{url}" class="zoomable" data-identity-zoom><img src="{url}" '
            f'alt="{alt}" loading="lazy" referrerpolicy="no-referrer"></a>')


def _identity_review(product: dict | None, image_url: str, linked_title: str,
                     candidate: dict, ozon_specs: dict | None) -> str:
    if not product or product["state"] not in ("sourced", "imaging"):
        return ""
    pid = product["pid"]
    metrics = product["metrics"]
    source = metrics.get("sourcing") or {}
    record = product["source_identity"]
    expected = ESC(product["source_key"], quote=True)
    status = record.get("decision", "pending")
    status_class = {"same": "t-ok", "review": "t-warn", "different": "t-bad"}.get(status, "t-info")
    hidden = " hidden" if product["imaging_active"] else ""
    start = (f'<section class="source-identity" id="source-identity-{pid}" '
             f'aria-labelledby="identity-title-{pid}"{hidden}>'
             f'<div class="identity-head"><h3 id="identity-title-{pid}">1688 SKU 同款核验</h3>'
             f'<span class="tag {status_class} identity-status" role="status">'
             f'{VERDICT_LABELS[status]}</span></div>')
    if not expected:
        return start + '<p class="warnbox">请先选定可核验的 1688 货源。</p></section>'
    sku_id = str(source.get("sku_id") or "")
    sku = ESC(sku_id, quote=True)
    offer = PL.anchor(PL.offer_url(source.get("url"), source.get("offer_id")),
                      "打开所选货源") or "未获取货源链接"
    offer_image = _url(source.get("image_url"))
    saved = record.get("image_path") if status == "same" and record.get("sku_id") == sku_id else None
    saved_url = f"/media/{quote(saved)}" if saved else ""
    preview_attrs = f' href="{saved_url}"' if saved_url else " hidden"
    preview_image = f'<img src="{saved_url}" alt="所核对 1688 SKU 的实物参考图">' if saved_url else ''
    photo_label = ("所核对 SKU 的实物图" if saved_url else
                   "货源参考图（待核对 SKU）" if offer_image else "暂无 SKU 实物图")
    snapshot = candidate.get("source_metrics") or {}
    original_specs = {key: value for key, value in {
        "类目": candidate.get("categoryPath"), "选品快照尺寸": snapshot.get("dimension"),
        "选品快照重量（克）": candidate.get("weight"), **(ozon_specs or {}),
    }.items() if value is not None and value != ""}
    original_help = ("可打开原商品核对型号、规格和随箱件。"
                     if PL.ozon_url(candidate.get("productUrl"), candidate.get("ozonId"))
                     else "可按 Ozon 商品编号核对原商品详情。")
    evidence = record.get("evidence") or {}
    category_id = ESC(str(record.get("category_id") or ""), quote=True)
    category_label = ESC(str(record.get("category_label") or ""))
    selected_category = (f'<option value="{category_id}" selected>{category_label or category_id}</option>'
                         if category_id else '')
    fields = "".join(
        f'<label class="identity-field">{label}<textarea name="{key}" rows="2" maxlength="300" '
        f'placeholder="{EVIDENCE_HINTS[key]}">{ESC(str(evidence.get(key) or ""))}</textarea></label>'
        for key, label in SS.IDENTITY_FIELDS.items()
    )
    outcomes = "".join(
        f'<option value="{key}"{" selected" if status == key else ""}>{VERDICT_LABELS[key]}</option>'
        for key in ("same", "review", "different")
    )
    disabled = " disabled" if (product["source_search"] or {}).get("state") == "running" else ""
    return start + f"""
<div class="identity-compare">
  <figure><figcaption>原 Ozon 商品</figcaption>
    <div class="identity-picture">{_identity_image(image_url, "原 Ozon 商品")}</div>
    <p class="identity-caption">{linked_title}</p>
    {f'<p class="identity-caption">{ESC(_specs(original_specs))}</p>' if original_specs else ''}
    {f'<p class="dim identity-caption">{original_help}</p>' if not ozon_specs else ''}
  </figure>
  <figure><figcaption>所选 1688 货源</figcaption>
    <div class="identity-picture">
      <a class="zoomable identity-preview" data-identity-zoom{preview_attrs}>
        {preview_image}
      </a>
      <div class="identity-offer-photo"{' hidden' if saved_url else ''}>
        {_identity_image(offer_image, '1688 货源参考图（待核对 SKU）')}
      </div>
    </div>
    <p class="dim identity-caption identity-photo-label" data-fallback-label="{'货源参考图（待核对 SKU）' if offer_image else '暂无 SKU 实物图'}">{photo_label}</p>
    <p class="identity-caption"><span class="identity-sku-label">SKU {sku or '待核实'}</span> · {offer}</p>
  </figure>
</div>
<form class="source-identity-form" method="post" data-pid="{pid}" data-saved-photo="{saved_url}" novalidate>
  <input type="hidden" name="expected" value="{expected}">
  <fieldset class="identity-controls"{disabled}>
    <div>
      <button type="button" class="btn btn-ghost btn-source-details" aria-controls="identity-variants-{pid}">读取 1688 SKU 规格</button>
      <p class="dim identity-message identity-details-status" role="status"></p>
    </div>
    <label class="identity-field identity-variants" id="identity-variants-{pid}" hidden>选择具体规格
      <select><option value="">请选择 SKU</option></select>
    </label>
    <label class="identity-field">实际 SKU ID
      <input name="sku_id" value="{sku}" inputmode="numeric" autocomplete="off" maxlength="32" aria-describedby="identity-sku-help-{pid}">
      <span class="dim" id="identity-sku-help-{pid}">可从 1688 规格选项选择。未读到时，核对货源详情后手工填写实际编号。切换 SKU 后需重新填写证据。</span>
    </label>
    <div class="identity-evidence">{fields}</div>
    <label class="identity-field">核验依据
      <textarea name="note" required rows="2" maxlength="500" placeholder="例如对照商品详情、规格选项与供应商实拍">{ESC(str(record.get("note") or ""))}</textarea>
    </label>
    <label class="identity-field">该 SKU 的实物参考图
      <input type="file" name="photo" accept="image/jpeg,image/png,image/webp" aria-describedby="identity-photo-help-{pid}">
      <span class="dim" id="identity-photo-help-{pid}">请上传该 SKU 的实物照片，避开水印、营销图和无关商品。支持 JPEG、PNG、WebP，最大 6 MiB。</span>
    </label>
    <label><input type="checkbox" name="photo_authorized" value="1"{' checked' if record.get('photo_authorized') else ''}> 此照片可商用并公开用作主图</label>
    <div>
      <label class="identity-field">搜索 Ozon 上架类目与商品类型
        <input type="search" class="listing-category-query" maxlength="120" placeholder="中文、俄文品类或类目编号">
      </label>
      <button type="button" class="btn btn-ghost listing-category-find">搜索类目</button>
      <span class="dim listing-category-status" role="status"></span>
    </div>
    <label class="identity-field">实际 SKU 的上架类目与商品类型
      <select name="category_id" data-initial="{category_id}">
        <option value="">请选择对应实物功能与规格的类目</option>{selected_category}
      </select>
    </label>
    <label class="identity-field">核验结果
      <select name="decision" required aria-describedby="identity-decision-help-{pid}">
        <option value="">请选择核验结果</option>{outcomes}
      </select>
      <span class="dim" id="identity-decision-help-{pid}">确认同款须填写实际 SKU ID 与四项已核实的商品事实。</span>
    </label>
    <div class="identity-actions">
      <button type="submit" class="btn btn-identity-save">保存核验结果</button>
      <button type="reset" class="btn btn-ghost identity-reset" hidden>放弃草稿</button>
    </div>
  </fieldset>
  <p class="identity-error identity-message" role="alert"></p>
  <p class="dim identity-save-status identity-message" role="status"></p>
</form>
</section>"""


def _summary_image(url: str, alt: str) -> str:
    return (f'<a class="zoomable" data-identity-zoom href="{url}">'
            f'<img class="run-thumb" src="{url}" alt="{alt}" loading="lazy" referrerpolicy="no-referrer"></a>'
            if url else '')


def _facts(values: dict) -> str:
    return '<dl class="run-facts">' + ''.join(
        f'<div><dt>{label}</dt><dd>{ESC(str(value))}</dd></div>'
        for label, value in values.items() if value not in (None, '')) + '</dl>'


def _source_summary(sourcing: dict | None, selection: dict | None, product: dict | None) -> str:
    offers = (sourcing or {}).get('suppliers') or []
    by_url = {offer.get('url'): offer for offer in offers if offer.get('url')}
    source = ((product or {}).get('metrics') or {}).get('sourcing') or {}
    selected = (selection or {}).get('status') == 'selected'
    url = source.get('url') or (selection.get('offer_url') if selected and not product else '')
    offer = by_url.get(url) if url else next((item for item in offers if not _offer_exclusion(item)), None)
    if not url and not offer:
        label = _stage(sourcing, selection, product)
        return f'<span class="dim">{ESC(label)}</span>'
    offer = offer or {}
    title = offer.get('title') or '查看所选货源'
    link = PL.anchor(PL.offer_url(url or offer.get('url'), source.get('offer_id')), title) or ESC(title)
    evidence = (selection or {}).get('selection_evidence') or {}
    purchase = source.get('sku_purchase_price_cny')
    if selected and not product:
        purchase = evidence.get('sku_purchase_price_cny')
    price = offer.get('price', source.get('display_price_cny'))
    sku = source.get('sku_id') or (selection.get('sku_id') if selected and not product else None)
    sku = str(sku) if sku and str(sku).isdigit() else ''
    image = _summary_image(_url(offer.get('imageUrl') or source.get('image_url')), ESC(title, quote=True))
    caption = '当前货源' if url else '待选择'
    if not url and len(by_url) > 1:
        caption += f' · {len(by_url)} 条图搜结果'
    facts = _facts({'展示报价（元）': price, '单件采购价（元）': purchase,
                    '起订量': offer.get('quantityBegin', source.get('quantity_begin'))})
    return (f'<div class="run-summary-cell">{image}<div><strong class="run-name">{link}</strong>'
            f'<p class="run-meta">{caption}{f" · SKU {ESC(str(sku))}" if sku else ""}</p>{facts}</div></div>')


def _candidate_row(candidate: dict, sourcing: dict | None = None,
                   selection: dict | None = None, product: dict | None = None,
                   ozon_specs: dict | None = None, *, discarded: bool = False) -> str:
    ozon_id = ESC(str(candidate.get('ozonId') or ''), quote=True)
    title = ESC(_show(candidate.get("title") or candidate.get("query")))
    url = PL.ozon_url(candidate.get("productUrl"), candidate.get("ozonId"))
    linked_title = PL.anchor(url, _show(candidate.get("title") or candidate.get("query"))) or title
    source = candidate.get("imageUrl")
    image_url = _url(source)
    if image_url:
        parsed = urlparse(source)
        if (parsed.scheme == "https" and parsed.hostname in SV.SELECTION_IMAGE_HOSTS
                and parsed.path.startswith("/s3/") and not (parsed.username or parsed.password)):
            image_url = "/api/selection-image?url=" + quote(source, safe="")
    stage = _stage(sourcing, selection, product)
    failed = stage == "找货失败"
    failure = ""
    if failed:
        error = (sourcing or {}).get("error") or next(
            (issue.get("message") for issue in (selection or {}).get("issues") or []
             if issue.get("code") == "sourcing_query_failed"), "")
        message = SR.sourcing_failure_message(str(error or ""))
        failure = f'<p class="warnbox">失败原因：{ESC(message)}</p>'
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
    pid = product['pid'] if product else None
    can_discard = bool(ozon_id and (not product or (
        P.can_discard_candidate(product['state'], product['metrics']) and not product['imaging_active'])))
    can_image = bool(product and product['state'] == 'sourced' and product['can_image'] and not discarded)
    check = (f'<input type="checkbox" class="run-select" aria-label="勾选生图：{title}"'
             f'{"" if can_image else " disabled"}{" hidden" if discarded else ""}>' if pid else '')
    image = _summary_image(image_url, title)
    price = candidate.get('price')
    market = _facts({'售价（₽）': price, '月销量': candidate.get('sales'), '重量（克）': candidate.get('weight')})
    source_summary = _source_summary(sourcing, selection, product)
    metrics = candidate.get('source_metrics') or {}
    picker = bool(product and product['state'] in ('scored', 'sourced')
                  and any(not _offer_exclusion(offer) for offer in ((sourcing or {}).get('suppliers') or [])))
    action = '查看详情'
    if picker:
        action = '更换货源' if product.get('sourcing_url') else '选择货源'
    stage_html = _run_stage(product, failed) if product else ''
    stage_html = stage_html or f'<span class="dim">{stage}</span>'
    details_id = f'run-details-{ozon_id}'
    return f"""<tbody class="run-card" data-ozon-id="{ozon_id}" data-discarded="{str(discarded).lower()}">
<tr class="run-data"><td>{check}</td>
<th scope="row"><div class="run-summary-cell">{image}<div><strong class="run-name">{linked_title}</strong>
<p class="run-meta">Ozon 商品编号：{ozon_id}</p>{market}</div></div></th>
<td>{source_summary}</td>
<td><div class="run-live-stage"{' hidden' if discarded else ''}>{stage_html}</div>
<span class="run-discarded-label dim"{'' if discarded else ' hidden'}>已放弃</span></td>
<td><div class="run-actions"><button type="button" class="btn btn-ghost run-toggle" aria-controls="{details_id}" aria-expanded="false">{action}</button>
<button type="button" class="btn btn-ghost run-discard"{'' if can_discard and not discarded else ' hidden'}>放弃</button>
<button type="button" class="btn btn-ghost run-restore"{'' if discarded else ' hidden'}>恢复</button></div></td></tr>
<tr class="run-details" id="{details_id}" hidden><td colspan="5"><div class="run-details-content">
{failure}{_research(product, failed=True) if failed else ''}
{'' if failed else _sourcing(sourcing, selection, product)}
{_identity_review(product, image_url, linked_title, candidate, ozon_specs)}
{_selection(selection, product)}
<details><summary>Ozon 热销数据与评分</summary>
{_rows({'推荐方向': candidate.get('recommended_direction'), '类目': candidate.get('categoryPath'),
        '评论评分': candidate.get('reviewRating'), '选品评分': candidate.get('score_total'),
        '毛利率（平台估算）': metrics.get('grossMargin'), '退货率（平台估算）': metrics.get('returnCancellationRate')})}
<h3>评分构成</h3>{_rows(components)}
{f'<details class="run-flags"><summary>数据提醒（{len(flag_values)}）</summary>{flags}</details>' if flags else '<span class="dim">无特别风险提示</span>'}
{_source(candidate)}</details></div></td></tr></tbody>"""


STAGE_LABELS = {"scored": "待选择货源", "sourced": "可生图", "checked": "生图排队", "profitable": "生图排队",
                "imaging": "生图中", "review_pending": "待审图", "approved": "待上架（本地队列）",
                "listed": "已导入 Ozon", "dead": "已毙"}
_COST = f"≈${IQ.IW.PRICE_PER_IMAGE * (IQ.IW.SET_IMAGE_COUNT - 1):.2f}"


def _run_stage(product: dict | None, sourcing_failed: bool = False) -> str:
    if not product:
        return '' if sourcing_failed else '<div class="dim">尚未进入找货</div>'
    pid, state = product["pid"], product["state"]
    if sourcing_failed and state == "scored" and not product.get("sourcing_url"):
        return f'<div class="run-stage"><a href="/product/{pid}">商品资料与状态 →</a></div>'
    err = IQ.imaging_failure_detail(product.get("imaging_error"))
    # imaging 且不在执行中 = 停等（失败留痕或重启中断），标“生图中”会误导
    idle = state == "imaging" and not product["imaging_active"]
    researching = (product["source_search"] or {}).get("state") == "running"
    can_image = product["can_image"]
    label = ("重新图搜中" if researching else
             "生图失败" if idle and err else "空闲（未在生图）" if idle else
             "待完成生图前确认" if state == "sourced" and not can_image else STAGE_LABELS.get(state, state))
    badge = f'<span class="tag t-info stage-badge">{ESC(label)}</span>'
    error_text = f"上次生图失败：{err[:80]}" if (idle or state == 'sourced') and err else ""
    badge += f'<span class="tag t-warn imaging-error"{"" if error_text else " hidden"}>{ESC(error_text)}</span>'
    # 新品生图仅顶部批量入口；此处仅停等兜底重试
    retry_hidden = "" if idle else " hidden"
    retry_disabled = " disabled" if not can_image else ""
    verify_hidden = "" if (state == "sourced" or idle) and not can_image and not researching else " hidden"
    link_hidden = "" if state == "review_pending" else " hidden"
    prog = product.get("imaging_progress") or {}
    total = int(prog.get("total") or 0)
    completed = int(prog.get("completed") or 0)
    failed = int(prog.get("failed") or 0)
    # 未开始（queued/无数据）隐藏；只展示真实计数，不用 timer 编百分比
    p_hidden = "" if total and prog.get("stage") not in (None, "queued") else " hidden"
    pbar = (f'<div class="img-progress"{p_hidden}>'
            f'<progress aria-label="商品 #{pid} 图片处理进度" max="{max(total, 1)}" value="{completed}"></progress>'
            f'<span class="img-count">图片 {completed}/{total}'
            + (f' · 失败 {failed}' if failed else "") + '</span>'
            f'<span class="img-msg" role="status">{ESC(str(prog.get("message") or ""))}</span></div>')
    return (f'<div class="run-stage" data-pid="{pid}" data-state="{state}" '
            f'data-can-image="{str(can_image).lower()}" data-source-key="{product["source_key"]}" '
            f'data-imaging-active="{str(product["imaging_active"]).lower()}" '
            f'data-source-search-active="{str(researching).lower()}">{badge}'
            f'<button class="btn btn-ghost btn-imagine" data-pid="{pid}"{retry_hidden}{retry_disabled}>'
            f'重试生图（{_COST}）</button>'
            f'<a class="identity-link" href="#source-identity-{pid}"{verify_hidden}>核验 SKU ↓</a>'
            f'<a class="review-link" href="/review?pid={pid}"{link_hidden}>去审图 →</a>'
            f'<a href="/product/{pid}">商品资料与状态 →</a>{pbar}'
            '<p class="warnbox identity-stale identity-message" role="status" hidden>'
            '货源或核验记录已更新。请保留所需的草稿内容，刷新页面后重新核对。</p></div>')


RUN_STAGE_SCRIPT = ("<script>\nconst RUN_LABELS = "
                    + json.dumps(STAGE_LABELS, ensure_ascii=False)
                    + ";\nconst RUN_COST = " + json.dumps(_COST)
                    + ";\nconst RUN_IMAGE_COUNT = " + str(IQ.IW.SET_IMAGE_COUNT - 1)
                    + ";\nconst RUN_VERDICTS = " + json.dumps(VERDICT_LABELS, ensure_ascii=False)
                    + ";\nconst RUN_IDENTITY_FIELDS = " + json.dumps(SS.IDENTITY_FIELDS, ensure_ascii=False) + ";\n" + """
(() => {
  const LABELS = RUN_LABELS;
  const evidenceKeys = Object.keys(RUN_IDENTITY_FIELDS);
  const textFields = [...evidenceKeys, "note"];
  const states = new Map([...document.querySelectorAll(".run-stage[data-pid]")].map(el => {
    const card = el.closest(".run-card");
    const panel = card.querySelector(".source-identity");
    const form = panel?.querySelector(".source-identity-form");
    const decision = form?.elements.decision.value || "";
    const sku = form?.elements.sku_id.value.trim() || "";
    const check = card.querySelector('.run-select');
    const discarded = card.dataset.discarded === 'true';
    return [el.dataset.pid, {el, card, panel, form, check, discarded, decision, sku, initialDecision: decision,
      state: el.dataset.state, canImage: el.dataset.canImage === "true",
      imaging: el.dataset.imagingActive === "true", researching: el.dataset.sourceSearchActive === "true"}];
  }));
  const bar = document.querySelector(".queue-bar");
  const batch = document.getElementById("batch-btn");
  const queueStatus = document.getElementById("queue-status");
  const selectAll = document.getElementById('run-select-all');
  const liveTable = document.getElementById('run-active');
  const archiveTable = document.getElementById('run-discarded');
  const archive = document.querySelector('.run-archive');
  const rowStatus = document.querySelector('.run-row-status');
  const empty = document.querySelector('.run-empty');
  const stateByRow = new Map([...states.values()].map(s => [s.card, s]));
  let queueActive = false;
  let queueUnavailable = false;
  let batchRequest = "";
  let polling = false;
  let pollTimer;
  const terminal = new Set(["review_pending", "dead", "approved", "listed", "done"]);
  function setText(el, text) {
    if (el.textContent !== text) el.textContent = text;
  }
  function hasDraft(s) {
    if (!s.form) return false;
    const fields = s.form.elements;
    return fields.sku_id.value.trim() !== fields.sku_id.defaultValue.trim()
      || fields.decision.value !== s.initialDecision || fields.photo.files.length > 0
      || fields.category_id.value !== fields.category_id.dataset.initial
      || fields.photo_authorized.checked !== fields.photo_authorized.defaultChecked
      || textFields.some(key => fields[key].value.trim() !== fields[key].defaultValue.trim());
  }
  function isResearching(s) {
    return s.researching || s.card.querySelector('.source-research[data-state="running"]') !== null;
  }
  function canSelect(s) {
    return s.state === 'sourced' && s.canImage && !s.discarded && !s.queued && !s.imaging
      && !s.stale && !s.card.dataset.saving && !isResearching(s) && !s.operation && !hasDraft(s);
  }
  function selectedItems() {
    return [...states].filter(([, s]) => s.check.checked && canSelect(s))
      .map(([pid, s]) => pid + ':' + s.el.dataset.sourceKey);
  }
  function updateBatch() {
    let available = 0;
    let n = 0;
    for (const s of states.values()) {
      s.check.disabled = !canSelect(s);
      if (s.check.disabled) s.check.checked = false;
      else {
        available++;
        if (s.check.checked) n++;
      }
    }
    selectAll.disabled = !available;
    selectAll.checked = !!n && n === available;
    selectAll.indeterminate = !!n && n < available;
    batch.disabled = !n || queueActive || queueUnavailable || !!batchRequest;
    setText(batch, queueActive ? '生图队列执行中…' : '批量生图（' + n + ' 品）');
  }
  function showDetails(row, open) {
    row.querySelector('.run-details').hidden = !open;
    row.querySelector('.run-toggle').setAttribute('aria-expanded', String(open));
  }
  const resumeKey = 'run-result-resume:' + bar.dataset.run;
  function reloadResult(row) {
    try {
      sessionStorage.setItem(resumeKey, JSON.stringify({row: row.dataset.ozonId, items: selectedItems()}));
    } catch (err) { /* storage may be unavailable */ }
    location.reload();
  }
  function moveCandidate(row, discarded) {
    if ((row.dataset.discarded === 'true') === discarded) return;
    row.dataset.discarded = String(discarded);
    const s = stateByRow.get(row);
    if (s) {
      s.discarded = discarded;
      s.check.checked = false;
      s.check.hidden = discarded;
      updateControls(s);
    }
    row.querySelector('.run-live-stage').hidden = discarded;
    row.querySelector('.run-discarded-label').hidden = !discarded;
    row.querySelector('.run-restore').hidden = !discarded;
    row.querySelector('.run-discard').hidden = discarded;
    showDetails(row, false);
    (discarded ? archiveTable : liveTable).append(row);
    const archived = archiveTable.tBodies.length;
    archive.hidden = !archived;
    setText(document.getElementById('run-discard-count'), String(archived));
    empty.hidden = !!liveTable.tBodies.length;
    liveTable.parentElement.hidden = !empty.hidden;
    updateBatch();
  }
  function postRunAction(action, body) {
    return fetch('/api/runs/' + bar.dataset.run + '/' + action,
      {method: 'POST', headers: {'X-Review-Action': action}, body});
  }
  async function discardCandidate(button) {
    if (button.disabled) return;
    const row = button.closest('.run-card');
    const s = stateByRow.get(row);
    const discard = button.classList.contains('run-discard');
    if (discard && s && hasDraft(s)) {
      setText(rowStatus, '请先保存或放弃本行的核验草稿。');
      rowStatus.focus();
      return;
    }
    button.disabled = true;
    row.dataset.saving = 'true';
    if (s) updateGates(s);
    try {
      const r = await postRunAction('candidate-discard', new URLSearchParams({
        ozon_id: row.dataset.ozonId, choice: discard ? 'discard' : 'restore'}));
      const j = await r.json();
      if (!j.ok) throw new Error(j.message || '操作失败，请重试。');
      moveCandidate(row, j.discarded);
      setText(rowStatus, discard ? '已放弃该候选，可在「已放弃」中恢复。' : '候选已恢复。');
    } catch (err) {
      setText(rowStatus, err.message || '操作结果未确认，请刷新后查看。');
    } finally {
      delete row.dataset.saving;
      button.disabled = false;
      if (s) updateGates(s);
      else updateBatch();
      rowStatus.focus();
      tick();
    }
  }
  selectAll.addEventListener('change', () => {
    for (const s of states.values()) if (canSelect(s)) s.check.checked = selectAll.checked;
    updateBatch();
  });
  liveTable.addEventListener('change', event => {
    if (event.target.matches('.run-select')) updateBatch();
  });
  function updateIdentity(s, draft) {
    const {form, panel} = s;
    const sku = form.elements.sku_id.value.trim();
    const skuChanged = sku !== form.elements.sku_id.defaultValue.trim();
    const next = s.sku === sku ? form.elements.decision.value : "";
    const changed = skuChanged || next !== s.initialDecision;
    const decision = s.stale || changed ? "pending" : s.decision;
    const tag = panel.querySelector(".identity-status");
    const statusClass = {same: "t-ok", review: "t-warn", different: "t-bad"}[decision] || "t-info";
    tag.className = "tag identity-status " + statusClass;
    setText(tag, s.stale ? "核验记录已更新" : changed && next ? RUN_VERDICTS[next] + "（待保存）" :
      RUN_VERDICTS[decision] || RUN_VERDICTS.pending);
    setText(panel.querySelector(".identity-sku-label"), sku ? "SKU " + sku + (skuChanged ? "（待保存）" : "") : "SKU 待核实");
    const variant = form.querySelector(".identity-variants select");
    if (variant.value !== sku) {
      variant.value = sku;
      if (variant.selectedIndex === -1) variant.selectedIndex = 0;
    }
    const draftPhoto = s.sku === sku ? s.photoUrl : "";
    const photoUrl = draftPhoto || (!skuChanged && form.dataset.savedPhoto) || "";
    const preview = panel.querySelector(".identity-preview");
    if (photoUrl && preview.getAttribute("href") !== photoUrl) {
      const photo = new Image();
      photo.alt = "所核对 1688 SKU 的实物参考图";
      photo.src = photoUrl;
      preview.setAttribute("href", photoUrl);
      preview.replaceChildren(photo);
    }
    if (!photoUrl) {
      preview.removeAttribute("href");
      preview.replaceChildren();
    }
    preview.hidden = !photoUrl;
    panel.querySelector(".identity-offer-photo").hidden = !!photoUrl;
    const label = panel.querySelector(".identity-photo-label");
    setText(label, draftPhoto ? "所选 SKU 实物图预览" : photoUrl ? "所核对 SKU 的实物图" : label.dataset.fallbackLabel);
    form.querySelector(".identity-reset").hidden = !draft;
  }
  function updateControls(s) {
    const {card, el, form, panel} = s;
    const researching = isResearching(s);
    const busy = s.discarded || researching || s.queued || s.imaging || !!s.operation || !!card.dataset.saving;
    const idle = s.state === "imaging" && !s.imaging && !s.queued;
    const editable = s.state === "sourced" || idle;
    const draft = hasDraft(s);
    el.querySelector(".identity-stale").hidden = !s.stale;
    el.querySelector(".identity-link").hidden = !editable || researching || (s.canImage && !draft);
    const retry = el.querySelector(".btn-imagine");
    retry.hidden = !idle;
    retry.disabled = busy || !s.canImage || draft || !!s.stale;
    const sourceLocked = busy || s.stale || !["scored", "sourced"].includes(s.state);
    const discard = card.querySelector('.run-discard');
    discard.disabled = busy || !!card.dataset.saving;
    if (!['discovered', 'scored', 'sourced', 'dead'].includes(s.state)) discard.hidden = true;
    card.querySelectorAll(".offer-pick input, .btn-research").forEach(input => { input.disabled = !!sourceLocked; });
    if (!panel) return;
    const hasError = !!form?.querySelector(".identity-error").textContent;
    panel.hidden = !editable && !draft && !hasError;
    if (!form) return;
    form.querySelector(".identity-controls").disabled = busy || !editable;
    form.querySelector('.btn-source-details').disabled = busy || !!(s.stale || s.loadingDetails);
    form.querySelector(".btn-identity-save").disabled = !!s.stale;
    updateIdentity(s, draft);
  }
  function updateGates(s) {
    if (s) updateControls(s);
    updateBatch();
  }
  async function tick() {
    if (polling) return;
    polling = true;
    clearTimeout(pollTimer);
    const batchWasChecking = batchRequest === "checking";
    let active = false;
    let q = null;
    if (bar) {
      try {
        const latest = await (await fetch("/api/runs/" + bar.dataset.run + "/queue-status")).json();
        if (!latest.ok) throw new Error("queue-status");
        q = latest;
        queueActive = q.active;
        queueUnavailable = false;
        if (batchWasChecking) batchRequest = "";
      } catch (e) {
        active = true;
        queueUnavailable = true;
        setText(queueStatus, "进度获取失败，正在重试");
        updateBatch();
      }
    }
    const byPid = {};
    if (q && q.ok) for (const it of q.items) byPid[it.pid] = it;
    for (const [pid, s] of states) {
      const {el} = s;
      const checkingRetry = s.operation === "check-retry";
      try {
        const r = await fetch("/api/products/" + pid + "/stage");
        const j = await r.json();
        if (!j.ok) { active = true; continue; }
        const it = byPid[pid];
        s.state = j.state;
        s.imaging = j.imaging_active || !!it?.active;
        s.queued = !!it?.queued;
        s.researching = j.source_search_active === true || !!it?.source_search_active;
        s.canImage = j.can_image === true;
        s.decision = j.identity_status || "pending";
        if (typeof j.source_key === "string" && j.source_key !== el.dataset.sourceKey) s.stale = true;
        if (checkingRetry) s.operation = "";
        if (!s.card.dataset.saving) moveCandidate(s.card, j.discarded === true);
        const researching = isResearching(s);
        updateControls(s);
        el.querySelector(".stage-badge").textContent = researching ? "重新图搜中" :
          it && it.active ? "生图中" : it && it.queued ? "排队中" :
          (j.state === "imaging" && !s.imaging)
            ? (j.imaging_error ? "生图失败" : "空闲（未在生图）")
            : j.state === "sourced" && !s.canImage ? "待完成生图前确认" : (LABELS[j.state] || j.state);
        const btn = el.querySelector(".btn-imagine");
        const warning = el.querySelector(".imaging-error");
        const error = btn.hidden ? "" : j.imaging_error;
        warning.textContent = error ? "上次生图失败：" + error.slice(0, 80) : "";
        warning.hidden = !error;
        el.querySelector(".review-link").hidden = j.state !== "review_pending";
        const pg = (it && it.progress) || j.progress;
        const box = el.querySelector(".img-progress");
        if (box) {
          const on = !!(pg && pg.total > 0 && pg.stage && pg.stage !== "queued");
          box.hidden = !on;
          if (on) {
            const p = box.querySelector("progress");
            p.max = pg.total; p.value = pg.completed;
            box.querySelector(".img-count").textContent = "图片 " + pg.completed + "/" + pg.total
              + (pg.failed ? " · 失败 " + pg.failed : "");
            box.querySelector(".img-msg").textContent = pg.message || "";
          }
        }
        if (!terminal.has(j.state)) active = true;
      } catch (e) { active = true; }
    }
    if (bar && q && q.ok) {
      const n = [...states.values()].filter(canSelect).length;
      const unverified = q.items.filter(i => i.state === 'sourced' && i.has_source
        && !i.can_image && !i.discarded && !i.source_search_active).length;
      const waiting = n + " 品待生图" + (unverified ? " · " + unverified + " 品需核验 SKU" : "");
      const done = q.items.filter(i => i.state === "review_pending").length;
      const fail = q.items.filter(i => i.state === "imaging" && i.imaging_error).length;
      const bp = document.getElementById("batch-progress");
      const pg = q.progress;
      if (pg && pg.started) {
        bp.hidden = false;
        bp.value = pg.percent;
        setText(queueStatus, pg.percent + "% · 已处理商品 " + (pg.completed_products + pg.failed_products) + "/" + pg.total_products
          + (pg.failed_products ? "（失败 " + pg.failed_products + "）" : "")
          + " · 图片 " + pg.completed_images + "/" + pg.total_images
          + (pg.failed_images ? "（失败 " + pg.failed_images + "）" : "")
          + (pg.message ? " · " + pg.message : ""));
      } else {
        bp.hidden = true;
        setText(queueStatus, q.active ? "生图中 1 品 · 排队 " + q.items.filter(i => i.queued).length + " · 完成 " + done
          : q.finished ? "队列结束 · 待审 " + done + " · 失败 " + fail + " · " + waiting : waiting);
      }
      // 有品完成即可不刷新进审图；计数随 tick 更新，不整页 reload
      const qr = document.getElementById("queue-review");
      qr.hidden = !done;
      qr.textContent = "去审图（" + done + "）→";
      const reviewTab = document.querySelector('.tabs a[href="/review"]');
      if (reviewTab && Number.isInteger(q.review_pending_total)) {
        let badge = reviewTab.querySelector('.n');
        if (q.review_pending_total) {
          if (!badge) { badge = document.createElement('span'); badge.className = 'n'; reviewTab.append(badge); }
          badge.textContent = q.review_pending_total;
        } else if (badge) badge.remove();
      }
      if (q.active) active = true;
    }
    updateBatch();
    polling = false;
    if (active || batchRequest === "checking") pollTimer = setTimeout(tick, 3000);
  }
  function identityError(form, message = "", field) {
    form.querySelector('[aria-invalid="true"]')?.removeAttribute("aria-invalid");
    setText(form.querySelector(".identity-error"), message);
    if (field) field.setAttribute("aria-invalid", "true");
  }
  function photoProblem(file) {
    if (!file) return "";
    if (!file.size || file.size > 6 * 1024 * 1024) return "请选择不超过 6 MiB 的实物图。";
    if (file.type && !["image/jpeg", "image/png", "image/webp"].includes(file.type)) return "请选择 JPEG、PNG 或 WebP 图片。";
    return "";
  }
  function selectPhoto(s) {
    if (s.photoUrl) URL.revokeObjectURL(s.photoUrl);
    const input = s.form.elements.photo;
    const file = input.files[0];
    const problem = photoProblem(file);
    s.photoUrl = file && !problem ? URL.createObjectURL(file) : "";
    identityError(s.form, problem, problem ? input : undefined);
  }
  function selectSku(s) {
    const fields = s.form.elements;
    const sku = fields.sku_id.value.trim();
    if (sku === s.sku) return;
    if (s.sku || s.initialDecision) {
      const original = sku === fields.sku_id.defaultValue.trim();
      for (const key of textFields) fields[key].value = original ? fields[key].defaultValue : "";
      fields.decision.value = original ? s.initialDecision : "";
      fields.category_id.value = original ? fields.category_id.dataset.initial : "";
      fields.photo_authorized.checked = original && fields.photo_authorized.defaultChecked;
      fields.photo.value = "";
      selectPhoto(s);
    }
    s.sku = sku;
  }
  function readPhoto(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result).split(",", 2)[1]);
      reader.onabort = reader.onerror = reject;
      reader.readAsDataURL(file);
    });
  }
  async function postIdentity(s, action, body) {
    const r = await fetch("/api/products/" + s.el.dataset.pid + "/" + action, {
      method: "POST", headers: {"X-Review-Action": "source-identity"}, body
    });
    const j = await r.json().catch(() => ({}));
    if (r.status === 409) tick();
    return {...j, ok: r.ok && j.ok, message: j.message || (r.status === 401 ? "授权失效，请先保留草稿。" : "")};
  }
  async function loadSourceDetails(s, btn) {
    if (btn.matches(":disabled")) return;
    const form = s.form;
    const status = form.querySelector(".identity-details-status");
    s.loadingDetails = true;
    updateControls(s);
    setText(status, "正在读取 1688 规格…");
    try {
      const j = await postIdentity(s, "source-details", new URLSearchParams({expected: form.elements.expected.value}));
      if (!j.ok || s.stale) {
        setText(status, j.message || "规格读取失败。可打开货源链接核对后手工填写实际 SKU ID。");
        return;
      }
      const list = form.querySelector(".identity-variants");
      const options = j.skus.map(sku => {
        const id = String(sku.sku_id);
        const specs = Object.entries(sku.sku_specs || {}).map(([key, value]) => key + "：" + value).join(" · ");
        return new Option((specs ? specs + " · " : "") + "SKU " + id, id);
      });
      list.querySelector("select").replaceChildren(new Option("请选择 SKU", ""), ...options);
      list.hidden = options.length === 0;
      setText(status, j.message || (options.length ? "已读取 " + options.length + " 个 SKU" :
        "暂未读到规格。可打开货源链接核对后手工填写实际 SKU ID。"));
    } catch (err) {
      setText(status, "规格读取失败。可打开货源链接核对后手工填写实际 SKU ID。");
    } finally {
      s.loadingDetails = false;
      updateControls(s);
    }
  }
  async function saveIdentity(s, event) {
    event.preventDefault();
    const {form} = s;
    if (form.querySelector(".btn-identity-save").matches(":disabled")) return;
    selectSku(s);
    const fields = form.elements;
    const {decision, sku_id: skuId, note} = fields;
    const same = decision.value === "same";
    const sku = skuId.value.trim();
    const file = fields.photo.files[0];
    const invalid = (field, message) => { identityError(form, message, field); field.focus(); };
    if (!decision.value) return invalid(decision, "请选择核验结果。");
    if ((same || sku) && !/^[1-9][0-9]{0,31}$/.test(sku)) return invalid(skuId, "请填写实际的数字 SKU ID。");
    if (!note.value.trim()) return invalid(note, "请填写核验依据。");
    const body = new URLSearchParams({expected: fields.expected.value, sku_id: sku, decision: decision.value, note: note.value.trim()});
    for (const key of evidenceKeys) {
      const value = fields[key].value.trim();
      if (same && !value) return invalid(fields[key], "请填写已核实的「" + RUN_IDENTITY_FIELDS[key] + "」。");
      body.set(key, value);
    }
    if (same) {
      const message = photoProblem(file);
      if (message) return invalid(fields.photo, message);
      if (!file && !(sku === skuId.defaultValue.trim() && form.dataset.savedPhoto)) {
        return invalid(fields.photo, "请上传该 SKU 的实物参考图。");
      }
      body.set("category_id", fields.category_id.value);
      if (fields.photo_authorized.checked) body.set("photo_authorized", "1");
    }
    identityError(form);
    const status = form.querySelector(".identity-save-status");
    setText(status, "正在保存核验结果…");
    s.operation = "save";
    updateGates(s);
    try {
      if (same && file) body.set("photo", await readPhoto(file));
      const j = await postIdentity(s, "source-identity", body);
      if (!j.ok) {
        identityError(form, j.message || "核验结果保存失败，请重试。");
      } else {
        setText(status, RUN_VERDICTS[j.decision] + "已保存，正在更新页面…");
        reloadResult(s.card);
        return;
      }
    } catch (err) {
      identityError(form, "未收到保存结果。请保留草稿，查看页面状态后再重试。");
      tick();
    }
    s.operation = "";
    setText(status, "");
    updateGates(s);
  }
  for (const s of states.values()) {
    if (!s.form) continue;
    const {form} = s;
    const variants = form.querySelector(".identity-variants select");
    form.querySelector(".btn-source-details").addEventListener("click", e => loadSourceDetails(s, e.currentTarget));
    const category = form.elements.category_id;
    const query = form.querySelector(".listing-category-query");
    const find = form.querySelector(".listing-category-find");
    const catStatus = form.querySelector(".listing-category-status");
    find.addEventListener("click", async () => {
      if (!query.value.trim()) { query.focus(); return; }
      find.disabled = true;
      setText(catStatus, "正在查找类目…");
      try {
        const response = await fetch("/api/listing-categories?" + new URLSearchParams({q: query.value.trim()}));
        const options = await response.json();
        if (!response.ok) throw Error(options.message || "无法读取类目，请重试。");
        const previous = category.selectedOptions[0];
        const initial = [...category.options].find(option => option.value === category.dataset.initial);
        category.replaceChildren(new Option("请选择对应实物功能与规格的类目", ""),
          ...options.map(item => new Option(item.label, item.id)));
        for (const option of [previous, initial]) {
          if (option?.value && ![...category.options].some(item => item.value === option.value)) category.add(option);
        }
        category.value = previous?.value || "";
        setText(catStatus, options.length ? "请选择与实物功能和规格一致的类型。" : "未找到，请换个搜索词。");
      } catch (err) { setText(catStatus, err.message || "无法读取类目，请重试。"); }
      finally { find.disabled = false; }
    });
    query.addEventListener("keydown", event => {
      if (event.key === "Enter") { event.preventDefault(); find.click(); }
    });
    form.addEventListener("input", event => {
      if (event.target !== variants) {
        identityError(form);
        updateGates(s);
      }
    });
    form.addEventListener("change", event => {
      if (event.target === variants && variants.value) {
        form.elements.sku_id.value = variants.value;
        selectSku(s);
      } else if (event.target === form.elements.sku_id) selectSku(s);
      else if (event.target === form.elements.photo) {
        form.elements.photo_authorized.checked = false;
        selectPhoto(s);
      }
      updateGates(s);
    });
    form.addEventListener("submit", event => saveIdentity(s, event));
    form.addEventListener("reset", () => setTimeout(() => {
      s.sku = form.elements.sku_id.defaultValue.trim();
      category.value = category.dataset.initial;
      selectPhoto(s);
      updateGates(s);
    }, 0));
  }
  function researchStatus(block, cls, text) {
    const s = block.querySelector(".research-status");
    s.className = "research-status" + (cls ? " " + cls : "");
    s.textContent = text || "";
    s.hidden = !text;
  }
  function researchRunning(block, on) {
    const s = states.get(block.dataset.pid);
    if (s) {
      s.researching = on;
      updateGates(s);
    } else block.querySelector(".btn-research").disabled = on;
  }
  async function pollResearch(block) {
    try {
      const j = await (await fetch("/api/products/" + block.dataset.pid + "/source-search")).json();
      if (j.ok && j.state === "running") { setTimeout(() => pollResearch(block), 3000); return; }
      // 仅本轮 running（点击或刷新恢复）的成功才刷新一次；历史 succeeded 不触发 reload
      if (j.ok && j.state === 'succeeded') {
        if (block.dataset.state === 'running') reloadResult(block.closest('.run-card'));
        return;
      }
      block.dataset.state = (j.ok && j.state) || "failed";
      researchRunning(block, false);
      researchStatus(block, "warnbox", (j.ok && j.message) || "重新图搜未完成，原货源保留；请重试。");
    } catch (e) { setTimeout(() => pollResearch(block), 3000); }
  }
  window.pickSource = async (pid, url) => {
    const s = states.get(String(pid));
    if (!s) return;
    const msg = s.card.querySelector(".source-choice-message");
    s.operation = "choice";
    updateGates(s);
    setText(msg, "正在更新货源…");
    try {
      const r = await fetch("/api/products/" + pid + "/source-choice",
        {method: "POST", body: new URLSearchParams({offer_url: url})});
      const j = await r.json();
      if (j.ok) { reloadResult(s.card); return; }
      setText(msg, j.message || "选源失败，请重试。");
    } catch (err) {
      setText(msg, "未收到选源结果，正在查询状态。");
    }
    s.card.querySelectorAll(".offer-pick input").forEach(input => { input.checked = input.defaultChecked; });
    s.operation = "";
    updateGates(s);
    tick();
  };
  document.addEventListener("click", async e => {
    const image = e.target.closest("[data-identity-zoom]");
    if (image) {
      e.preventDefault();
      openLightbox([image.href], 0);
      return;
    }
    const toggle = e.target.closest('.run-toggle, .identity-link');
    if (toggle) {
      const row = toggle.closest('.run-card');
      const details = row.querySelector('.run-details');
      showDetails(row, toggle.matches('.identity-link') || details.hidden);
      if (toggle.matches('.run-toggle') && !details.hidden) {
        details.querySelector('.run-details-content').scrollIntoView({block: 'nearest', inline: 'start'});
      }
      return;
    }
    const discard = e.target.closest('.run-discard, .run-restore');
    if (discard) {
      await discardCandidate(discard);
      return;
    }
    const bb = e.target.closest("#batch-btn");
    if (bb) {
      if (bb.disabled) return;
      const items = selectedItems();
      if (!await ozonConfirm('批量生图 ' + items.length + ' 品。每品制作文案和实物主图，最多调用 ' + RUN_IMAGE_COUNT + ' 张付费图 ' + RUN_COST + '/品。开始？')) return;
      if (bb.disabled || items.join(',') !== selectedItems().join(',')) return;
      batchRequest = "posting";
      updateBatch();
      try {
        const body = new URLSearchParams(items.map(item => ['item', item]));
        const r = await postRunAction('imagine-batch', body);
        const j = await r.json();
        if (!j.ok) {
          batchRequest = "";
          alert(j.message || "启动失败");
          updateBatch();
          tick();
          return;
        }
        for (const pid of j.pids) {
          const s = states.get(String(pid));
          if (s) { s.check.checked = false; s.queued = true; }
        }
        document.getElementById("batch-progress").hidden = false;
        setText(queueStatus, "生图队列已启动，正在获取进度…");
      } catch (err) {
        setText(queueStatus, "提交结果未确认，正在查询队列状态");
      }
      batchRequest = "checking";
      updateBatch();
      tick();
      return;
    }
    const rb = e.target.closest(".btn-research");
    if (rb) {
      const block = rb.closest(".source-research");
      const s = states.get(rb.dataset.pid);
      if (rb.disabled || block.dataset.state === "running") return;
      if (!await ozonConfirm("重新图搜会调用视觉模型与 1688，耗时较长。搜索成功后请重新选货源并核验 SKU。确认开始？")) return;
      if (rb.disabled) return;
      rb.disabled = true;
      if (s) {
        s.operation = "search";
        updateGates(s);
      }
      try {
        const r = await fetch("/api/products/" + rb.dataset.pid + "/source-search", {
          method: "POST", headers: {"X-Review-Action": "source-search"},
          body: new URLSearchParams({confirm: "search"})});
        const j = await r.json();
        if (!j.ok) {
          researchStatus(block, "warnbox", j.message || "重新图搜启动失败，请重试。");
          return;
        }
        block.dataset.state = "running";
        researchRunning(block, true);
        researchStatus(block, "dim", j.message || "正在重新图搜，刷新页面可恢复进度…");
        const badge = block.closest(".run-card").querySelector(".stage-badge");
        if (badge) badge.textContent = "重新图搜中";
        pollResearch(block);
      } catch (err) {
        block.dataset.state = "running";
        researchRunning(block, true);
        researchStatus(block, "dim", "提交回复未确认，正在查询进度；请勿重复点击。");
        pollResearch(block);
      } finally {
        if (s) {
          s.operation = "";
          updateGates(s);
        } else rb.disabled = block.dataset.state === "running";
      }
      return;
    }
    const btn = e.target.closest(".btn-imagine");
    if (!btn || btn.hidden || btn.disabled) return;
    const s = states.get(btn.dataset.pid);
    if (!s || !await ozonConfirm("重试整套生图：文案、实物主图和最多 " + RUN_IMAGE_COUNT + " 张付费图 " + RUN_COST + "。开始？")) return;
    if (btn.hidden || btn.disabled) return;
    s.operation = "retry";
    updateGates(s);
    try {
      const r = await fetch("/api/products/" + btn.dataset.pid + "/imagine",
        {method: "POST", body: ""});
      const j = await r.json();
      if (!j.ok) {
        s.operation = "";
        alert(j.message || "启动失败");
        updateGates(s);
        tick();
        return;
      }
      s.imaging = true;
    } catch (err) {
      setText(queueStatus, "单品生图提交结果未确认，正在查询状态");
    }
    s.operation = "check-retry";
    updateGates(s);
    tick();
  });
  for (const s of states.values()) updateControls(s);
  try {
    const resume = JSON.parse(sessionStorage.getItem(resumeKey));
    sessionStorage.removeItem(resumeKey);
    if (resume) {
      for (const [pid, s] of states) {
        s.check.checked = resume.items.includes(pid + ':' + s.el.dataset.sourceKey) && canSelect(s);
      }
      const row = [...liveTable.tBodies].find(item => item.dataset.ozonId === resume.row);
      if (row) {
        showDetails(row, true);
        row.querySelector('.run-toggle').focus();
      }
    }
  } catch (err) { /* storage may be unavailable */ }
  updateBatch();
  document.querySelectorAll('.source-research[data-state="running"]').forEach(pollResearch);
  if (states.size || bar) tick();
})();
</script>""")


def _run_inputs(run_dir: Path) -> tuple[list, list]:
    payload = json.loads((run_dir / 'candidates.json').read_text(encoding='utf-8'))
    candidates = payload.get('candidates') or []
    sourcing_file = run_dir / "sourcing.json"
    sourcing = json.loads(sourcing_file.read_text(encoding="utf-8")) if sourcing_file.exists() else []
    if sourcing:
        selected = {str(item.get('ozonId')) for item in sourcing}
        candidates = [candidate for candidate in candidates if str(candidate.get('ozonId')) in selected]
    return candidates, sourcing


def render_run(run_dir: Path) -> str:
    """从任务快照和商品状态渲染结果。"""
    candidates, sourcing = _run_inputs(run_dir)
    sourcing_by_id = {str(s.get("ozonId")): s for s in sourcing if s.get("ozonId") is not None}
    selection_file = run_dir / "source-selection.json"
    selections = (json.loads(selection_file.read_text(encoding="utf-8"))
                  if selection_file.exists() else [])
    selection_by_id = {str(s.get("ozonId")): s for s in selections if s.get("ozonId") is not None}
    try:
        specs = json.loads((run_dir / "ozon-specs.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        specs = {}
    specs_by_ozon = ({ozon_id: values for ozon_id, values in specs.items() if isinstance(values, dict)}
                     if isinstance(specs, dict) else {})
    products_by_ozon = {}
    discarded = set()
    try:
        with P.conn() as c:
            P._migrate(c)
            discarded = {r['ozon_id'] for r in c.execute(
                'SELECT ozon_id FROM candidate_discards WHERE run_id=?', (run_dir.name,))}
            for r in c.execute("SELECT id,ozon_id,state,metrics_json FROM products").fetchall():
                mm = json.loads(r["metrics_json"] or "{}")
                if mm.get("run_id") == run_dir.name:
                    imaging_active = r["id"] in IQ._IN_FLIGHT
                    products_by_ozon[str(r["ozon_id"])] = {
                        "pid": r["id"], "state": r["state"], "metrics": mm,
                        "imaging_error": mm.get("imaging_error"), "imaging_active": imaging_active,
                        "sourcing_url": (mm.get("sourcing") or {}).get("url"),
                        "source_search": mm.get("source_search") or {},
                        "source_key": SS.source_key(mm), "source_identity": SS.identity(mm),
                        "can_image": r["state"] in ("sourced", "imaging") and IQ.imaging_block(mm) is None,
                        "imaging_progress": IQ.progress(r, active=imaging_active)}
    except sqlite3.OperationalError as exc:
        print(f"[run_view] 产品状态读取降级（纯 artifact 渲染）: {exc}", file=sys.stderr)
    rows, archived = [], []
    for candidate in candidates:
        ozon_id = str(candidate.get('ozonId'))
        is_discarded = ozon_id in discarded
        (archived if is_discarded else rows).append(_candidate_row(
            candidate, sourcing_by_id.get(ozon_id), selection_by_id.get(ozon_id),
            products_by_ozon.get(ozon_id), specs_by_ozon.get(ozon_id), discarded=is_discarded))
    visible_products = [p for ozon_id, p in products_by_ozon.items() if ozon_id not in discarded]
    n_sourced = sum(p['state'] == 'sourced' and p['can_image'] for p in visible_products)
    n_unverified = sum(p["state"] == "sourced" and not p["can_image"] and bool(p["sourcing_url"])
                       for p in visible_products)
    queue_status = f"{n_sourced} 品待生图" + (f" · {n_unverified} 品需核验 SKU" if n_unverified else "")
    model = {"qwen": IQ.IW.QWEN_MODEL, "packy": IQ.IW.MODEL, "seedream": IQ.IW.SEEDREAM_MODEL}[IQ.IW.BACKEND]
    summary = (f'<p class="dim">{ESC(SR.sourcing_outcome(sourcing)[1])} · 当前生图模型 {ESC(model)}</p>'
               if sourcing else "")
    header = ('<colgroup><col class="run-select-col"><col><col><col class="run-state-col">'
              '<col class="run-action-col"></colgroup>')
    columns = ('<th scope="col">Ozon 热销品</th><th scope="col">1688 货源</th>'
               '<th scope="col">处理状态</th><th scope="col">操作</th>')
    select_all = '<input type="checkbox" id="run-select-all" aria-label="全选可生图候选" disabled>'
    return f"""{STYLE}<header class="run-summary"><h2>选品任务结果</h2>
<div class="dim">{"已选" if sourcing else "候选"} {len(candidates)} 个商品 · 确认 SKU 同款后可批量生图</div>
{summary}
<a href="/runs/{ESC(run_dir.name, quote=True)}/log">查看选品日志</a> · <a href="/runs">全部选品记录</a>
<div class="queue-bar" data-run="{ESC(run_dir.name, quote=True)}">
<button class="btn" id="batch-btn" disabled>批量生图（0 品）</button>
<span class="dim" id="queue-status" role="status">{queue_status}</span>
<progress id="batch-progress" aria-label="本批商品生图处理进度" max="100" value="0" hidden></progress>
<a class="btn btn-ghost" id="queue-review" href="/review" hidden>去审图 →</a></div></header>
<main class="run-results"><p class="run-row-status" role="status" tabindex="-1"></p>
<div class="run-scroll" role="region" aria-label="待处理候选表格" tabindex="0"{' hidden' if not rows else ''}>
<table class="run-results-table" id="run-active" aria-label="待处理候选">{header}
<thead><tr><th scope="col">{select_all}</th>{columns}</tr></thead>{''.join(rows)}</table></div>
<p class="run-empty"{'' if not rows else ' hidden'}>暂无待处理候选</p>
<details class="run-archive"{' hidden' if not archived else ''}>
<summary>已放弃（<span id="run-discard-count">{len(archived)}</span>）</summary>
<div class="run-scroll" role="region" aria-label="已放弃候选表格" tabindex="0">
<table class="run-results-table" id="run-discarded" aria-label="已放弃候选">{header}
<thead><tr><th scope="col"></th>{columns}</tr></thead>{''.join(archived)}</table></div></details></main>
{RUN_STAGE_SCRIPT}"""
