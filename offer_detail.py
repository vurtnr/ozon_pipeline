#!/usr/bin/env python3
"""1688 offer 详情：Moli 未登录只读抓取与 Markdown 快照解析。"""
import re
import subprocess
from datetime import datetime, timezone
from typing import TypedDict
from urllib.parse import urlparse

PARSER_VERSION = "1688-markdown-v1"
PACKAGE_SECTION = "包装信息 → 商品件重尺"


class OfferDetailSnapshot(TypedDict):
    offer_id: str
    offer_url: str
    fetched_at: str
    parser_version: str
    raw_content: str
    status: str
    issues: list[dict]
    skus: list[dict]


def _number(value: float):
    return int(value) if value.is_integer() else value


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _tables(markdown: str) -> list[tuple[str, list[str], list[list[str]]]]:
    lines = markdown.splitlines()
    section = ""
    tables = []
    i = 0
    while i < len(lines):
        if lines[i].startswith("#"):
            section = lines[i].lstrip("#").strip()
        if (lines[i].lstrip().startswith("|") and i + 1 < len(lines)
                and re.fullmatch(r"[|:\-\s]+", lines[i + 1])):
            headers = _cells(lines[i])
            rows = []
            i += 2
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                cells = _cells(lines[i])
                if len(cells) == len(headers):
                    rows.append(cells)
                i += 1
            tables.append((section, headers, rows))
            continue
        i += 1
    return tables


def _package_section(markdown: str) -> str:
    lines = markdown.splitlines()
    start = None
    level = 0
    packaging_level = None
    for i, line in enumerate(lines):
        heading = re.match(r"^(#+)\s*([^#]+?)\s*$", line)
        if not heading:
            continue
        heading_level = len(heading.group(1))
        title = heading.group(2).strip()
        if packaging_level is not None and heading_level <= packaging_level:
            packaging_level = None
        if title == "包装信息":
            packaging_level = heading_level
        elif (title == "商品件重尺" and packaging_level is not None
              and heading_level > packaging_level):
            start = i + 1
            level = heading_level
            break
    if start is None:
        return ""
    end = len(lines)
    for i in range(start, len(lines)):
        heading = re.match(r"^(#+)\s", lines[i])
        if heading and len(heading.group(1)) <= level:
            end = i
            break
    return "\n".join(lines[start:end])


def _weight(section: str):
    match = re.search(r"(?:^|\n)\s*(?:重量|商品重量|件重)\s*[:：]\s*([^\n]+)", section)
    if not match:
        return None, None
    raw = match.group(1).strip()
    parsed = re.fullmatch(r"([+-]?[0-9]+(?:\.[0-9]+)?)\s*(kg|g)", raw, re.I)
    evidence = {"raw_text": raw, "raw_unit": parsed.group(2) if parsed else None,
                "source_section": PACKAGE_SECTION}
    if not parsed:
        return None, evidence
    value, unit = parsed.groups()
    grams = float(value) * (1000 if unit.lower() == "kg" else 1)
    return _number(grams), evidence


def _dimensions(section: str):
    match = re.search(r"(?:^|\n)\s*(?:尺寸|商品尺寸|件尺)\s*[:：]\s*([^\n]+)", section)
    if not match:
        return None, None
    raw = match.group(1).strip()
    parsed = re.fullmatch(
        r"([+-]?[0-9]+(?:\.[0-9]+)?)\s*[×xX*]\s*"
        r"([+-]?[0-9]+(?:\.[0-9]+)?)\s*[×xX*]\s*"
        r"([+-]?[0-9]+(?:\.[0-9]+)?)\s*(mm|cm|m)", raw, re.I)
    evidence = {"raw_text": raw, "raw_unit": parsed.group(4) if parsed else None,
                "source_section": PACKAGE_SECTION}
    if not parsed:
        return None, evidence
    raw_l, raw_w, raw_h, unit = parsed.groups()
    factor = {"mm": 1, "cm": 10, "m": 1000}[unit.lower()]
    dims = {"length": _number(float(raw_l) * factor),
            "width": _number(float(raw_w) * factor),
            "height": _number(float(raw_h) * factor)}
    return dims, evidence


def _skus(markdown: str, weight, weight_evidence, dimensions, dimensions_evidence):
    result = []
    for section, headers, rows in _tables(markdown):
        lowered = [h.lower().replace("_", " ") for h in headers]
        id_index = next((i for i, h in enumerate(lowered) if h in {"sku id", "skuid"}), None)
        price_index = next((i for i, h in enumerate(headers) if h in {"价格", "采购价"}), None)
        if id_index is None or price_index is None:
            continue
        ignored = {id_index, price_index}
        purchase_columns = {name: headers.index(label) for name, label in (
            ('stock', '库存'), ('quantity_begin', '起订量')) if label in headers}
        ignored.update(purchase_columns.values())
        for row in rows:
            raw_price = row[price_index]
            price_match = re.fullmatch(r"[¥￥]?\s*((?:[0-9]{1,16}|[0-9]{1,3}(?:,[0-9]{3}){1,5})"
                                       r"(?:\.[0-9]{1,6})?)\s*(?:元(?:/件)?)?", raw_price)
            price = _number(float(price_match[1].replace(",", ""))) if price_match else None
            specs = {h: row[i] for i, h in enumerate(headers) if i not in ignored and row[i]}
            result.append({
                "sku_id": row[id_index],
                "sku_specs": specs,
                "purchase_price": price,
                **{name: int(row[i]) if re.fullmatch(r'[0-9]{1,20}', row[i]) else None
                   for name, i in purchase_columns.items()},
                "package_weight_g": weight,
                "package_dimensions_mm": dimensions,
                "evidence": {
                    "sku_specs": {
                        "raw_text": "; ".join(f"{h}: {row[i]}" for i, h in enumerate(headers)
                                               if i not in ignored and row[i]),
                        "raw_unit": None, "source_section": section,
                    },
                    "purchase_price": {"raw_text": raw_price, "raw_unit": "CNY",
                                       "source_section": section},
                    "package_weight_g": weight_evidence,
                    "package_dimensions_mm": dimensions_evidence,
                },
            })
    return result


def load_offer_detail(offer_url: str) -> OfferDetailSnapshot:
    """抓取并解析一个 1688 offer；预期内页面问题写入快照，不向调用方抛错。"""
    parsed_url = urlparse(offer_url)
    offer_match = re.fullmatch(r"/offer/([A-Za-z0-9_-]+)\.html/?", parsed_url.path)
    valid_url = (parsed_url.scheme in {"http", "https"}
                 and parsed_url.hostname == "detail.1688.com" and offer_match)
    offer_id = offer_match.group(1) if valid_url else ""
    fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    snapshot = OfferDetailSnapshot(
        offer_id=offer_id, offer_url=offer_url, fetched_at=fetched_at,
        parser_version=PARSER_VERSION, raw_content="", status="ok", issues=[], skus=[])
    if not valid_url:
        snapshot.update(status="query_failed", issues=[{
            "code": "invalid_offer_url", "message": "仅支持 detail.1688.com 的 offer URL",
        }])
        return snapshot
    try:
        proc = subprocess.run(
            ["moli", "fetch", "--dump", "markdown", "--wait", "done",
             "--block-private-networks", offer_url],
            capture_output=True, text=True, timeout=45, check=False)
    except subprocess.TimeoutExpired:
        snapshot.update(status="query_failed", issues=[{
            "code": "fetch_timeout", "message": "Moli 抓取超时",
        }])
        return snapshot
    except OSError as exc:
        snapshot.update(status="query_failed", issues=[{
            "code": "fetch_unavailable", "message": f"Moli 无法执行：{exc}",
        }])
        return snapshot
    raw = proc.stdout or ""
    snapshot["raw_content"] = raw
    if proc.returncode:
        snapshot.update(status="query_failed", issues=[{
            "code": "fetch_failed", "message": proc.stderr.strip() or "Moli 抓取失败",
        }])
        return snapshot
    if re.search(r"请登录后查看|登录后.{0,12}(?:查看|继续)|验证码验证|安全验证", raw):
        snapshot.update(status="need_confirm", issues=[{
            "code": "access_confirmation_required",
            "message": "页面要求登录或验证码，未绕过访问限制",
        }])
        return snapshot
    package = _package_section(raw)
    weight, weight_evidence = _weight(package)
    dimensions, dimensions_evidence = _dimensions(package)
    package_codes = {}
    if weight is not None and weight <= 0:
        package_codes["package_weight_g"] = "invalid_package_weight"
        weight = None
    elif weight == 1:
        package_codes["package_weight_g"] = "placeholder_package_weight"
        weight = None
    elif weight is None:
        package_codes["package_weight_g"] = (
            "invalid_package_weight" if weight_evidence else "missing_package_weight")
    if dimensions is not None and any(value <= 0 for value in dimensions.values()):
        package_codes["package_dimensions_mm"] = "invalid_package_dimensions"
        dimensions = None
    elif dimensions is not None and any(value == 10 for value in dimensions.values()):
        package_codes["package_dimensions_mm"] = "placeholder_package_dimensions"
        dimensions = None
    elif dimensions is None:
        package_codes["package_dimensions_mm"] = (
            "invalid_package_dimensions" if dimensions_evidence else "missing_package_dimensions")
    snapshot["skus"] = _skus(raw, weight, weight_evidence, dimensions, dimensions_evidence)
    if not snapshot["skus"]:
        snapshot["issues"].append({"code": "no_skus", "message": "未解析到 SKU 表格"})
    # shortcut: 混卖仅识别显式“销售规格”列，取得真实页面其他列名 fixture 后再扩展。
    sale_specs = {sku["sku_specs"].get("销售规格") for sku in snapshot["skus"]}
    sale_specs.discard(None)
    if len(sale_specs) > 1:
        snapshot["issues"].append({
            "code": "mixed_sale_conflict",
            "message": "销售规格混卖，包装数据无法可靠归属到单个 SKU",
        })
    for sku in snapshot["skus"]:
        if not sku["sku_specs"]:
            snapshot["issues"].append({
                "code": "missing_sku_specs", "sku_id": sku["sku_id"],
                "message": "缺少 SKU 规格",
            })
        for field, code in (("purchase_price", "missing_purchase_price"),
                            ("package_weight_g", "missing_package_weight"),
                            ("package_dimensions_mm", "missing_package_dimensions")):
            if sku[field] is None:
                snapshot["issues"].append({
                    "code": package_codes.get(field, code), "sku_id": sku["sku_id"],
                    "message": f"缺少或无效 {field}",
                })
    if snapshot["issues"]:
        snapshot["status"] = "need_confirm"
    return snapshot
