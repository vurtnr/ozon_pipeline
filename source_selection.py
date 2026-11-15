#!/usr/bin/env python3
"""C7：确定性选择最低价 offer，再选择严格匹配规格的最低价 SKU。"""
import re
from decimal import Decimal, InvalidOperation
from typing import TypedDict
from urllib.parse import urlparse

import offer_detail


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


def _normalized_specs(specs: dict):
    normalized = {}
    for key, value in specs.items():
        normalized_key = str(key).strip().casefold()
        normalized_value = str(value).strip().casefold()
        if normalized_key in normalized and normalized[normalized_key] != normalized_value:
            return None
        normalized[normalized_key] = normalized_value
    return normalized


def _failure(status: str, code: str, message: str, **extra) -> SourceSelectionResult:
    return SourceSelectionResult(
        status=status, issues=[{"code": code, "message": message}], **extra)


def select_source(ozon_specs: dict, offers: list[dict]) -> SourceSelectionResult:
    """同一性通过后比较 offer；只抓取胜出 offer，不降级到次低价 offer。"""
    if not isinstance(ozon_specs, dict) or not ozon_specs:
        return _failure("need_confirm", "missing_ozon_specs", "缺少明确的 Ozon 规格")
    expected = _normalized_specs(ozon_specs)
    if expected is None:
        return _failure("need_confirm", "ozon_spec_conflict", "Ozon 规格归一化后存在冲突")
    if not isinstance(offers, list) or any(not isinstance(offer, dict) for offer in offers):
        return _failure("need_confirm", "invalid_offers", "offers 必须是字典列表")
    eligible = [offer for offer in offers if offer.get("identity_status") == "passed"]
    if not eligible:
        status = "no_source" if not offers or all(
            offer.get("identity_status") == "rejected" for offer in offers) else "need_confirm"
        return _failure(status, "no_identity_passed", "没有通过同一性检查的货源")

    comparable = []
    for offer in eligible:
        offer_id = _offer_id(offer)
        price = _decimal(offer.get("price"))
        moq = _moq(offer.get("quantityBegin"))
        if not offer_id or price is None or moq is None:
            return _failure("need_confirm", "offer_not_comparable",
                            f"offer {offer_id or 'unknown'} 缺少有效 URL、单件价或起订量")
        comparable.append((price, offer_id, moq, offer))
    _, offer_id, moq, selected_offer = min(comparable, key=lambda item: (item[0], item[1]))

    snapshot = offer_detail.load_offer_detail(selected_offer["url"])
    if snapshot.get("status") != "ok":
        return _failure("need_confirm", "offer_detail_not_ready", "胜出 offer 详情不可自动选源",
                        offer_id=offer_id, offer_url=selected_offer["url"],
                        detail_snapshot=snapshot)
    seen_skus = {}
    for sku in snapshot["skus"]:
        sku_id = str(sku.get("sku_id") or "")
        signature = (sku.get("sku_specs"), sku.get("purchase_price"),
                     sku.get("package_weight_g"), sku.get("package_dimensions_mm"))
        normalized = _normalized_specs(sku.get("sku_specs") or {})
        if (not sku_id or normalized is None
                or (sku_id in seen_skus and seen_skus[sku_id] != signature)):
            return _failure("need_confirm", "sku_conflict", "SKU ID 缺失或规格存在冲突记录",
                            offer_id=offer_id, offer_url=selected_offer["url"],
                            detail_snapshot=snapshot)
        seen_skus[sku_id] = signature
    matches = [sku for sku in snapshot["skus"]
               if _normalized_specs(sku.get("sku_specs") or {}) == expected]
    if not matches:
        return _failure("need_confirm", "no_matching_sku", "胜出 offer 没有严格匹配规格的 SKU",
                        offer_id=offer_id, offer_url=selected_offer["url"],
                        detail_snapshot=snapshot)
    priced = [(_decimal(sku.get("purchase_price")), sku) for sku in matches]
    if any(price is None for price, _ in priced):
        return _failure("need_confirm", "sku_not_comparable", "匹配 SKU 存在无效采购价",
                        offer_id=offer_id, offer_url=selected_offer["url"],
                        detail_snapshot=snapshot)
    selected_sku = min(priced, key=lambda item: (item[0], str(item[1].get("sku_id") or "")))[1]
    return SourceSelectionResult(
        status="selected", issues=[], offer_id=offer_id,
        sku_id=selected_sku["sku_id"], offer_url=selected_offer["url"],
        detail_snapshot=snapshot,
        selection_evidence={
            "offer_unit_price_cny": _number(_decimal(selected_offer["price"])),
            "quantity_begin": moq,
            "matched_specs": dict(ozon_specs),
            "sku_purchase_price_cny": _number(_decimal(selected_sku["purchase_price"])),
        },
    )
