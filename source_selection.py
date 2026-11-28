"""选源后的生图资格检查。用户选择的货源直接作为生图依据。"""
import hashlib
import json
import re
from decimal import Decimal, InvalidOperation
from typing import TypedDict
from urllib.parse import urlparse

import offer_detail

SIM_MIN = 0.70  # 低于阈值即失败（dead），不再降级文字搜；0.80→0.70 user-decided 同日
SELECTION_RULE = "same_sku_evidence,moq=1,min_verified_unit_price"

IDENTITY_FIELDS = {"model": "本体与型号", "function": "核心功能",
                   "specs": "关键规格", "contents": "随箱件"}


def category_id(metrics: dict) -> str:
    source_metrics = ((metrics.get('selection') or {}).get('source_metrics') or {})
    category_info = source_metrics.get('categoryInfo') or {}
    category = category_info.get('category') or {}
    value = category.get('id') or (category_info.get('fullCategoryId') or [''])[-1]
    return str(value or (metrics.get('source_identity') or {}).get('category_id') or '')


def source_key(metrics: dict) -> str:
    """标识当前选中的 1688 货源和 SKU。"""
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
    source = metrics.get('sourcing') or {}
    if not source.get('url') or not source.get('offer_id'):
        return '请先选择 1688 货源。'
    if not source.get('image_url'):
        return '所选货源缺少商品图片，无法生图。'
    if not category_id(metrics):
        return '原商品缺少官方类目，无法生图。'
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


# 同款证据词表：只认结构性的类别/功能/变体规格词，不做品牌或型号特判；
# 高相似度、商品级标题、单纯无冲突都不构成同款。
_TARGET_CLASSES = {
    "measure": ("термометр", "гигрометр"),
    "control": ("термостат", "терморегулятор"),
}
_TARGET_ATTRS = {
    "external_probe": ("выносн",),
    "dual_screen": ("двухэкран",),
    "humidity": ("влажност", "гигрометр"),
    "outdoor": ("уличн",),
    "window_mount": ("окн",),
    "wireless": ("беспроводн",),
}
_ATTR_LABELS = {
    "external_probe": "外置探头", "dual_screen": "双物理屏", "humidity": "湿度测量",
    "outdoor": "室外使用", "window_mount": "窗户安装", "wireless": "无线传输",
}
_MEASURE_TOKENS = ("温度计", "温湿度计", "湿度计", "温度表", "湿度表", "测温仪")
_CONTROL_TOKENS = ("温控", "恒温", "控温", "温度控制", "调温")
_PART_TOKENS = ("把手", "执手", "拉手", "支架", "配件", "外壳")
_ATTR_TOKENS = {
    "external_probe": (("外置探头", "外接探头", "外探头", "带探头", "含探头", "配探头"),
                       ("内置探头", "无探头", "不带探头")),
    "dual_screen": (("双屏", "双显", "两屏", "双表分显"), ("同屏", "单屏")),
    "humidity": (("湿度",), ()),
    "outdoor": (("室外", "户外"), ()),
    "window_mount": (("窗式", "窗户", "窗用", "挂窗"), ()),
    "wireless": (("无线",), ("有线", "带线")),
}

# 通用结构化规格对照：目标变体字段必须在 SKU 上有正面证据，冲突即排除。
_SPEC_KEYS = {
    "颜色": "color", "颜色分类": "color", "color": "color", "colour": "color", "цвет": "color",
    "尺码": "size", "尺寸": "size", "size": "size", "размер": "size",
    "型号": "model", "model": "model", "модель": "model",
    "品牌": "brand", "brand": "brand", "бренд": "brand",
    "gtin": "gtin", "条形码": "gtin", "条码": "gtin", "ean": "gtin", "ean13": "gtin",
    "штрихкод": "gtin",
}
_COLOR_WORDS = {
    "red": "红", "красный": "红", "blue": "蓝", "синий": "蓝",
    "white": "白", "белый": "白", "black": "黑", "черный": "黑", "чёрный": "黑",
    "green": "绿", "зеленый": "绿", "зелёный": "绿",
    "yellow": "黄", "желтый": "黄", "жёлтый": "黄",
}


def _norm_specs(specs: dict) -> dict:
    result = {}
    for key, value in (specs or {}).items():
        text = str(value).strip()
        if text:
            name = str(key).casefold().strip()
            result[_SPEC_KEYS.get(name, name)] = text
    return result


def _norm_value(key: str, value: str) -> str:
    text = " ".join(str(value).casefold().split())
    if key == "color":
        text = _COLOR_WORDS.get(text, text.rstrip("色"))
    return text


def _spec_check(target_specs: dict, candidate_specs: dict):
    conflicts, unconfirmed = [], []
    for key, value in target_specs.items():
        if key not in candidate_specs:
            unconfirmed.append(key)
        elif _norm_value(key, value) != _norm_value(key, candidate_specs[key]):
            conflicts.append(key)
    return conflicts, unconfirmed


def _valid_gtin(value: str) -> bool:
    text = str(value).strip()
    if not text.isdigit() or len(text) not in (8, 12, 13, 14):
        return False
    digits = [int(char) for char in text]
    total = sum(digit * (3 if index % 2 == 0 else 1)
                for index, digit in enumerate(reversed(digits[:-1])))
    return (10 - total % 10) % 10 == digits[-1]


def _strong_identity(target_specs: dict, candidate_specs: dict):
    """跨品类强证据：同一有效 GTIN，或结构化品牌+型号一致；其余字段仍须逐项核对。"""
    gtin = target_specs.get("gtin")
    if gtin and candidate_specs.get("gtin") == gtin and _valid_gtin(gtin):
        return "gtin"
    if (target_specs.get("brand") and target_specs.get("model")
            and candidate_specs.get("brand") and candidate_specs.get("model")
            and _norm_value("brand", target_specs["brand"])
            == _norm_value("brand", candidate_specs["brand"])
            and _norm_value("model", target_specs["model"])
            == _norm_value("model", candidate_specs["model"])):
        return "brand_model"
    return None


def _target_evidence(ozon_title: str, ozon_specs: dict) -> dict:
    text = str(ozon_title or "").casefold()
    return {
        "class": next((name for name, tokens in _TARGET_CLASSES.items()
                       if any(token in text for token in tokens)), None),
        "attrs": [name for name, tokens in _TARGET_ATTRS.items()
                  if any(token in text for token in tokens)],
        "specs": ozon_specs or {},
    }


def _attr_state(text: str, attr: str) -> str | None:
    positive, negative = _ATTR_TOKENS[attr]
    has_positive = any(token in text for token in positive)
    has_negative = any(token in text for token in negative)
    if has_positive and has_negative:
        return "ambiguous"
    return "yes" if has_positive else "no" if has_negative else None


def _combine_attr_state(offer_state, sku_state):
    """SKU 级证据比商品级标题更具体，优先；SKU 无证据时才看 offer 标题。
    同一文本内正反词并存（如「无线/带线」）才是歧义，不得当作已确认。"""
    return sku_state if sku_state is not None else offer_state


def _class_conflict(target_class: str, text: str):
    measure = any(token in text for token in _MEASURE_TOKENS)
    control = any(token in text for token in _CONTROL_TOKENS)
    part = any(token in text for token in _PART_TOKENS)
    if target_class == "measure":
        if measure and not control:
            return None
        if control and not measure:
            return {"code": "function_conflict",
                    "message": "候选是温控/恒温控制设备，目标是测量显示仪器，核心功能冲突"}
        if part and not measure and not control:
            return {"code": "category_conflict",
                    "message": "候选是部件/配件，不是目标仪器本体"}
        return {"code": "class_ambiguous" if measure and control else "class_unconfirmed",
                "message": "候选文本不足以确认与目标一致的测量仪器类别"}
    if target_class == "control":
        if control and not measure:
            return None
        if measure and not control:
            return {"code": "function_conflict",
                    "message": "候选是测量显示仪器，目标是温控设备，核心功能冲突"}
        return {"code": "class_ambiguous" if measure and control else "class_unconfirmed",
                "message": "候选文本不足以确认与目标一致的温控设备类别"}
    return {"code": "target_class_unknown", "message": "目标标题缺少可识别的商品类别词"}


def _assess_sku(target: dict, offer: dict, sku_id: str, sku_specs: dict,
                sku_title: str, unit_price) -> dict:
    offer_title = str(offer.get("title") or "")
    sku_text = (sku_title + " "
                + "; ".join(f"{key}: {value}" for key, value in sku_specs.items())).strip()
    target_specs = _norm_specs(target["specs"])
    candidate_specs = _norm_specs(sku_specs)
    conflicts: list[dict] = []
    unconfirmed: list[dict] = []
    strong = None
    conflict = _class_conflict(target["class"], offer_title + " " + sku_text)
    if conflict:
        if conflict["code"] in ("function_conflict", "category_conflict"):
            conflicts.append(conflict)
        else:
            strong = _strong_identity(target_specs, candidate_specs)
            if not strong:
                unconfirmed.append(conflict)
    spec_conflicts, spec_unconfirmed = _spec_check(target_specs, candidate_specs)
    conflicts += [{"code": f"spec_conflict:{key}",
                   "message": f"SKU 规格「{key}」与目标明确冲突"} for key in spec_conflicts]
    unconfirmed += [{"code": f"unconfirmed_spec:{key}",
                     "message": f"目标规格「{key}」在 SKU 上缺少正面证据"}
                    for key in spec_unconfirmed]
    for attr in target["attrs"]:
        state = _combine_attr_state(_attr_state(offer_title, attr),
                                    _attr_state(sku_text, attr))
        if state == "no":
            conflicts.append({"code": f"attribute_conflict:{attr}",
                              "message": f"候选证据与目标「{_ATTR_LABELS[attr]}」明确冲突"})
        elif state != "yes":
            unconfirmed.append({"code": f"unconfirmed:{attr}",
                                "message": f"目标「{_ATTR_LABELS[attr]}」缺少充分证据"})
    if conflicts:
        verdict, reasons = "different", conflicts
    elif unconfirmed:
        verdict, reasons = "insufficient", unconfirmed
    elif not sku_text:
        verdict = "insufficient"
        reasons = [{"code": "missing_sku_evidence",
                    "message": "只有商品级标题，缺少具体 SKU 证据"}]
    else:
        verdict, reasons = "same", []
    if verdict == "same" and unit_price is None:
        verdict = "insufficient"
        reasons.append({"code": "price_unverified", "message": "单件采购价未核实"})
    if verdict == "same" and not sku_id:
        verdict = "insufficient"
        reasons.append({"code": "missing_sku_id", "message": "缺少 SKU ID"})
    assessment = {
        "offer_id": _offer_id(offer), "sku_id": sku_id, "verdict": verdict,
        "reasons": reasons,
        "unit_price_cny": _number(unit_price) if unit_price is not None else None,
        "display_price_cny": _number(_decimal(offer.get("price"))),
        "quantity_begin": _moq(offer.get("quantityBegin")),
        "offer_title": offer_title, "sku_text": sku_text,
    }
    if strong:
        assessment["strong_identity"] = strong
    return assessment


def select_source(ozon_specs: dict, offers: list[dict],
                  ozon_title: str = "") -> SourceSelectionResult:
    """比价前先筛同款：目标变体规格须有 SKU 正面证据，冲突即排除；仅已核实
    单件价参与比价；任何未决候选都无法排除更低 → need_confirm 与最低价未决。"""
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

    target = _target_evidence(ozon_title, ozon_specs)
    assessments: list[dict] = []
    verified: list[tuple] = []
    for price, offer_id, moq, offer in sorted(single_piece, key=lambda item: (item[0], item[1])):
        sku_title = str(offer.get("sku_title") or "")
        # offer 级文本已证明类别冲突时直接排除，不消耗详情抓取
        conflict = _class_conflict(target["class"],
                                   str(offer.get("title") or "") + " " + sku_title)
        if conflict and conflict["code"] in ("function_conflict", "category_conflict"):
            assessments.append(_assess_sku(target, offer, str(offer.get("sku_id") or ""),
                                           {}, sku_title, None))
            continue
        snapshot = offer_detail.load_offer_detail(offer["url"])
        skus = snapshot.get("skus") or []
        distinct = {}
        ambiguous = set()
        for sku in skus:
            sid = str(sku.get('sku_id') or '')
            previous = distinct.setdefault(sid, sku)
            if any(sku.get(field) != previous.get(field)
                   for field in ('sku_specs', 'purchase_price', 'quantity_begin', 'stock')):
                ambiguous.add(sid)
        if skus:
            for sku_id, sku in distinct.items():
                if sku_id in ambiguous:
                    assessments.append({'offer_id': offer_id, 'sku_id': sku_id, 'verdict': 'insufficient',
                                        'reasons': [{'code': 'conflicting_sku_rows',
                                                     'message': '同一 SKU 有冲突的规格、价格或库存记录'}]})
                    continue
                sku_specs = sku.get("sku_specs") or {}
                matched_title = (sku_title if sku_id
                                 and sku_id == str(offer.get("sku_id") or "") else "")
                sku_price = _decimal(sku.get("purchase_price"))
                assessment = _assess_sku(target, offer, sku_id, sku_specs,
                                         matched_title, sku_price)
                if sku.get('stock') == 0 or (sku.get('quantity_begin') or 1) > 1:
                    assessment['purchasable'] = False
                    assessment['reasons'].append({'code': 'not_purchasable',
                                                  'message': '该 SKU 无库存或无法单件采购'})
                assessments.append(assessment)
                if assessment['verdict'] == 'same' and assessment.get('purchasable') is not False:
                    verified.append((sku_price, offer_id, sku_id, offer, snapshot))
        else:
            assessment = _assess_sku(target, offer, str(offer.get("sku_id") or ""),
                                     {}, sku_title, None)
            assessment["reasons"].append({"code": "detail_unavailable",
                                          "message": "详情不可用，单件采购价未核实"})
            assessments.append(assessment)

    raw_price, raw_offer_id, _, _ = min(single_piece, key=lambda item: (item[0], item[1]))
    unresolved = [a for a in assessments if a['verdict'] == 'insufficient' and a.get('purchasable') is not False]
    base_evidence = {
        "matched_specs": dict(ozon_specs or {}),
        "selection_rule": SELECTION_RULE,
        "sku_assessments": assessments,
    }
    if verified:
        best_price, offer_id, sku_id, offer, snapshot = min(
            verified, key=lambda item: (item[0], item[1], item[2]))
        # 未核价候选不得用展示价推断下界：任何未决候选都无法排除更低 → 最低价未决
        if not unresolved:
            raw_assessment = next(a for a in assessments if a["offer_id"] == raw_offer_id)
            return SourceSelectionResult(
                status="selected", issues=[], offer_id=offer_id, sku_id=sku_id,
                offer_url=offer["url"], detail_snapshot=snapshot,
                selection_evidence={
                    **base_evidence,
                    "offer_unit_price_cny": _number(_decimal(offer.get("price"))),
                    "quantity_begin": _moq(offer.get("quantityBegin")),
                    "sku_purchase_price_cny": _number(best_price),
                    "minimum_unresolved": False,
                    "raw_display_minimum": {
                        "offer_id": raw_offer_id,
                        "display_price_cny": _number(raw_price),
                        "verdict": raw_assessment["verdict"],
                        "reasons": raw_assessment["reasons"],
                        "price_delta_cny": _number(best_price - raw_price),
                    },
                },
            )
        return _failure("need_confirm", "minimum_unresolved",
                        "存在未核验候选，无法排除更低价格，最低价未决，需人工复核",
                        selection_evidence={
                            **base_evidence, "minimum_unresolved": True,
                            "provisional_same": {"offer_id": offer_id, "sku_id": sku_id,
                                                 "unit_price_cny": _number(best_price)}})
    if unresolved:
        return _failure("need_confirm", "same_sku_unconfirmed",
                        "没有证据充分的同款 SKU，需人工复核",
                        selection_evidence={**base_evidence, "minimum_unresolved": True})
    if any(a.get('purchasable') is False and a['verdict'] != 'different' for a in assessments):
        return _failure('need_confirm', 'sku_unavailable', '同款 SKU 缺货或无法单件采购，请人工复核',
                        selection_evidence={**base_evidence, 'minimum_unresolved': False})
    return _failure("need_confirm", "all_different",
                    "全部候选 SKU 明确不同款，请人工复核或重新找货",
                    selection_evidence={**base_evidence, "minimum_unresolved": False})
