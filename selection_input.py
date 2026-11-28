#!/usr/bin/env python3
"""简单选品入口：用户条件与人民币汇率。"""
import json
import math
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

from runtime import ROOT
LEAVES = ROOT / "data/categories-leaf.json"

class InputError(ValueError):
    """用户输入可以修正的校验错误。"""


class ExchangeRateUnavailable(RuntimeError):
    """汇率不可用时不得启动选品。"""


def _leaves(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def enabled_leaf_ids(path: Path = LEAVES) -> list[str]:
    leaf_ids = [str(item["categoryId"]) for item in _leaves(path)
                if not item.get("disabled") and item.get("categoryId")]
    if not leaf_ids:
        raise InputError("暂无可分析的类目")
    return leaf_ids


DEFAULTS = {"price_min_cny": 25.0, "price_max_cny": 400.0,
            "weight_max_g": 500.0, "candidate_count": 20,
            "listing_months": 3, "seller_type": "cross_border",
            "fulfillment": "RFBS"}
LISTING_MONTHS = {"0": None, "1": 1, "3": 3, "6": 6, "12": 12, "24": 24}
SELLER_TYPES = {"any": None, "local": 0, "cross_border": 1}
FULFILLMENTS = {"": None, "FBO": "FBO", "FBS": "FBS", "RFBS": "RFBS",
                "FBP": "FBP", "OZON": "OZON"}


def _decimal(form: dict, key: str, message: str) -> Decimal:
    value = form.get(key)
    if isinstance(value, list):
        value = value[0] if value else ""
    if value is None or str(value).strip() == "":
        value = DEFAULTS[key]
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation as exc:
        raise InputError(message) from exc
    if not number.is_finite() or number <= 0:
        raise InputError(message)
    return number


def _optional_pct(form: dict, key: str, message: str) -> float | None:
    """可选百分比筛选：留空不限（None），有效范围 0–100。"""
    value = form.get(key)
    if isinstance(value, list):
        value = value[0] if value else ""
    if value is None or str(value).strip() == "":
        return None
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation as exc:
        raise InputError(message) from exc
    if not number.is_finite() or not 0 <= number <= 100:
        raise InputError(message)
    return float(number)

def _optional_number(form: dict, key: str, message: str) -> float | None:
    value = form.get(key)
    if isinstance(value, list):
        value = value[0] if value else ""
    if value is None or str(value).strip() == "":
        return None
    try:
        number = float(Decimal(str(value).strip()))
    except (InvalidOperation, ValueError) as exc:
        raise InputError(message) from exc
    if not math.isfinite(number):
        raise InputError(message)
    return number


def _choice(form: dict, key: str, default: str, choices: dict, message: str):
    value = form.get(key)
    if isinstance(value, list):
        value = value[0] if value else None
    if value is None:
        value = default
    if value not in choices:
        raise InputError(message)
    return choices[value]


def parse_selection_form(form: dict) -> dict:
    price_min = _decimal(form, "price_min_cny", "请输入有效的期望售价")
    price_max = _decimal(form, "price_max_cny", "请输入有效的期望售价")
    if price_min > price_max:
        raise InputError("售价下限不能高于上限")
    weight = _decimal(form, "weight_max_g", "请输入有效的重量上限")
    raw_count = form.get("candidate_count") or DEFAULTS["candidate_count"]
    try:
        count = int(str(raw_count))
    except ValueError as exc:
        raise InputError("榜单条数需为 1–50 的整数") from exc
    if str(raw_count) != str(count) or not 1 <= count <= 50:
        raise InputError("榜单条数需为 1–50 的整数")
    listing_months = _choice(form, "listing_months", str(DEFAULTS["listing_months"]),
                             LISTING_MONTHS, "上架时间范围无效")
    seller_type = _choice(form, "seller_type", DEFAULTS["seller_type"],
                          SELLER_TYPES, "卖家类型无效")
    fulfillment = _choice(form, "fulfillment", DEFAULTS["fulfillment"],
                          FULFILLMENTS, "发货方式无效")
    sales_growth_min = _optional_number(form, "sales_growth_min", "销量增长率下限无效")
    sales_growth_max = _optional_number(form, "sales_growth_max", "销量增长率上限无效")
    if (sales_growth_min is not None and sales_growth_max is not None
            and sales_growth_min > sales_growth_max):
        raise InputError("销量增长率下限不能高于上限")
    return {
        "leaf_ids": enabled_leaf_ids(),
        "price_min_cny": float(price_min), "price_max_cny": float(price_max),
        "weight_max_g": float(weight), "candidate_count": count,
        "gross_margin_min": _optional_pct(form, "gross_margin_min", "毛利率下限需为 0–100 的数字"),
        "return_rate_max": _optional_pct(form, "return_rate_max", "退货率上限需为 0–100 的数字"),
        "listing_months": listing_months, "sales_growth_min": sales_growth_min,
        "sales_growth_max": sales_growth_max, "seller_type": seller_type,
        "fulfillment": fulfillment,
    }


def rub_filters(criteria: dict, exchange_rate: dict) -> dict:
    rate = Decimal(str(exchange_rate["cny_to_rub"]))
    def convert(key):
        return float((Decimal(str(criteria[key])) * rate).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP))
    filters = {"price_min_rub": convert("price_min_cny"),
               "price_max_rub": convert("price_max_cny"),
               "weight_max_g": criteria["weight_max_g"]}
    for key in ("gross_margin_min", "return_rate_max", "sales_growth_min", "sales_growth_max"):
        if criteria.get(key) is not None:
            filters[key] = criteria[key]
    filters["listing_months"] = criteria["listing_months"]
    filters["seller_type"] = criteria["seller_type"]
    filters["fulfillment"] = criteria["fulfillment"]
    return filters


EXCHANGE_RATE_URL = "https://api.exchangerate.fun/latest?base=CNY"
OFFICIAL_EXCHANGE_RATE_URL = "https://www.chinamoney.com.cn/r/cms/www/chinamoney/data/fx/ccpr.json"


def fetch_cny_rub_rate(now: float | None = None) -> dict:
    """优先读取实时 CNY→RUB，失败时使用官方最新人民币中间价。"""
    try:
        return _fetch_live_cny_rub_rate(now)
    except ExchangeRateUnavailable:
        return _fetch_official_cny_rub_rate(now)


def _fetch_live_cny_rub_rate(now: float | None = None) -> dict:
    """读取实时 CNY→RUB；拒绝无效、未来或超过两小时的汇率。"""
    try:
        request = urllib.request.Request(
            EXCHANGE_RATE_URL,
            headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=10) as response:
            payload = json.loads(response.read())
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise ExchangeRateUnavailable("汇率暂不可用，请稍后重试") from exc
    try:
        timestamp = payload["timestamp"]
        value = float(payload["rates"]["RUB"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ExchangeRateUnavailable("汇率暂不可用，请稍后重试") from exc
    current = time.time() if now is None else now
    valid = (payload.get("base") == "CNY" and isinstance(timestamp, int)
             and not isinstance(timestamp, bool) and math.isfinite(value) and value > 0
             and -300 <= current - timestamp <= 7200)
    if not valid:
        raise ExchangeRateUnavailable("汇率暂不可用，请稍后重试")
    return {"timestamp": timestamp, "cny_to_rub": value}


def _fetch_official_cny_rub_rate(now: float | None = None) -> dict:
    """中国货币网最新中间价在下次发布前有效，周末不按两小时过期。"""
    try:
        request = urllib.request.Request(
            OFFICIAL_EXCHANGE_RATE_URL,
            headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=10) as response:
            payload = json.loads(response.read())
        published = datetime.strptime(
            payload["data"]["lastDate"], "%Y-%m-%d %H:%M").replace(
                tzinfo=timezone(timedelta(hours=8)))
        value = float(next(
            record["price"] for record in payload["records"]
            if record.get("vrtEName") == "CNY/RUB"))
    except (urllib.error.URLError, TimeoutError, KeyError, TypeError,
            ValueError, StopIteration) as exc:
        raise ExchangeRateUnavailable("汇率暂不可用，请稍后重试") from exc
    current = time.time() if now is None else now
    timestamp = int(published.timestamp())
    if not math.isfinite(value) or value <= 0 or timestamp > current + 300:
        raise ExchangeRateUnavailable("汇率暂不可用，请稍后重试")
    return {"timestamp": timestamp, "cny_to_rub": value}
