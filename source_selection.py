#!/usr/bin/env python3
"""确定性选源（user-decided 2026-11-16）：图搜 sim≥0.70 且单件起订中取最低价 offer，
再取最低价 SKU；无 VL 同一性闸、无文字搜降级；规格不校验，仅留痕参考。"""
import hashlib
import json
import re
from decimal import Decimal, InvalidOperation
from typing import TypedDict
from urllib.parse import urlparse

import offer_detail

SIM_MIN = 0.70  # 低于阈值即失败（dead），不再降级文字搜；0.80→0.70 user-decided 同日
SELECTION_RULE = "sim>=0.70,moq=1,min_price"

IDENTITY_FIELDS = {"model": "本体与型号", "function": "核心功能",
                   "specs": "关键规格", "contents": "随箱件"}


def source_key(metrics: dict) -> str:
    """标识当前选择和 SKU，兼容此前没有选择版本的记录。"""
    source = metrics.get('sourcing') or {}
    url = source.get('url')
    if not url or not source.get('offer_id'):
        return ''
    key = (url, str(source['offer_id']), str(source.get('sku_id') or ''), source.get('choice_token'))
    return hashlib.sha256(json.dumps(key, ensure_ascii=False).encode()).hexdigest()


def identity(metrics: dict) -> dict:
    record = metrics.get('source_identity')
    if not record:
        return {}
    key = source_key(metrics)
    sku = str((metrics.get('sourcing') or {}).get('sku_id') or '')
    return record if key and record.get('source_key') == key and record.get('sku_id') == sku else {}


def imaging_block(metrics: dict) -> str | None:
    if (metrics.get('source_search') or {}).get('state') == 'running':
        return '此商品正在重新图搜，请完成后重新选源再生图。'
    record = identity(metrics)
    decision = record.get('decision')
    if decision == 'different':
        return '已确认货源不同款，请改选后重新核验。'
    if decision == 'review':
        return '同款证据不足，请补齐资料再生图。'
    if (decision != 'same' or not record.get('sku_id') or not record.get('image_path')
            or not all((record.get('evidence') or {}).get(key) for key in IDENTITY_FIELDS)):
        return '请先核验所选货源的具体 SKU 并确认同款。'
    return None


class SourceSelectionResult(TypedDict, total=False):
    status: str
    issues: list[dict]
    offer_id: str
    sku_id: str
    offer_url: str
    detail_snapshot: offer_detail.OfferDetailSnapshot
    selection_evidence: dict


def _offer_id(offer: dict) -> str:
    parsed = urlparse(str(offer.get("url") or ""))
    match = re.fullmatch(r"/offer/([A-Za-z0-9_-]+)\.html/?", parsed.path)
    valid = parsed.scheme in {"http", "https"} and parsed.hostname == "detail.1688.com"
    return match.group(1) if valid and match else ""


def _decimal(value):
    if isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() and number > 0 else None


def _moq(value):
    number = _decimal(value)
    return int(number) if number is not None and number == int(number) else None


def _number(value: Decimal):
    return int(value) if value == int(value) else float(value)


def _failure(status: str, code: str, message: str, **extra) -> SourceSelectionResult:
    return SourceSelectionResult(
        status=status, issues=[{"code": code, "message": message}], **extra)


def _similarity(value) -> float:
    number = _decimal(value)
    return float(number) if number is not None else 0.0


def select_source(ozon_specs: dict, offers: list[dict]) -> SourceSelectionResult:
    """sim 达标且单件起订的 offer 中取最低价；只抓取胜出 offer，不降级到次低价 offer。"""
    if not isinstance(offers, list) or any(not isinstance(offer, dict) for offer in offers):
        return _failure("need_confirm", "invalid_offers", "offers 必须是字典列表")
    similar = [offer for offer in offers
               if _similarity(offer.get("similarity")) >= SIM_MIN]
    if not similar:
        return _failure("no_source", "similarity_below_threshold", "图搜相似度不足")
    comparable = []
    for offer in similar:
        offer_id = _offer_id(offer)
        price = _decimal(offer.get("price"))
        moq = _moq(offer.get("quantityBegin"))
        if not offer_id or price is None or moq is None:
            return _failure("need_confirm", "offer_not_comparable",
                            f"offer {offer_id or 'unknown'} 缺少有效 URL、单件价或起订量")
        comparable.append((price, offer_id, moq, offer))
    single_piece = [item for item in comparable if item[2] == 1]
    if not single_piece:
        return _failure("no_source", "no_single_piece_moq", "无单件可拿货源")
    _, offer_id, moq, selected_offer = min(single_piece, key=lambda item: (item[0], item[1]))

    # offer_detail 仅可选增强：失败降级图搜列表级锚点，不阻塞（user-decided 2026-11-16）。
    snapshot = offer_detail.load_offer_detail(selected_offer["url"])
    offer_price = _number(_decimal(selected_offer["price"]))
    sku_id = str(selected_offer.get("sku_id") or "")
    sku_price = None
    if snapshot.get("status") == "ok":
        priced = [(_decimal(sku.get("purchase_price")), str(sku.get("sku_id") or ""))
                  for sku in snapshot["skus"]]
        priced = [(price, sid) for price, sid in priced if price is not None and sid]
        if priced:
            best_price, sku_id = min(priced, key=lambda item: (item[0], item[1]))
            sku_price = _number(best_price)
    return SourceSelectionResult(
        status="selected", issues=[], offer_id=offer_id,
        sku_id=sku_id, offer_url=selected_offer["url"],
        detail_snapshot=snapshot,
        selection_evidence={
            "offer_unit_price_cny": offer_price,
            "quantity_begin": moq,
            "matched_specs": dict(ozon_specs or {}),
            "selection_rule": SELECTION_RULE,
            # 降级时此值实为图搜列表级单价（S3 认可）；人工在审图核价。
            "sku_purchase_price_cny": sku_price if sku_price is not None else offer_price,
        },
    )
