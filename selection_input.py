#!/usr/bin/env python3
"""简单选品入口：中文类目、用户条件与人民币汇率。"""
import json
import math
import time
import urllib.error
import urllib.request
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

ROOT = Path(__file__).parent
LEAVES = ROOT / "data/categories-leaf.json"

# 仅包含有实测中文名且未被一级禁售规则排除的类目。
CATEGORY_ROOTS = {
    "家用电器": "Бытовая техника",
    "家具": "Мебель",
    "宠物用品": "Товары для животных",
    "住宅和花园": "Дом и сад",
    "日化": "Бытовая химия",
    "美容和卫生": "Красота и гигиена",
    "建筑和装修": "Строительство и ремонт",
    "儿童用品": "Детские товары",
    "文具": "Канцелярские товары",
}


class InputError(ValueError):
    """用户输入可以修正的校验错误。"""


class ExchangeRateUnavailable(RuntimeError):
    """汇率不可用时不得启动选品。"""


def _leaves(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def category_options(path: Path = LEAVES) -> list[str]:
    leaves = _leaves(path)
    return [label for label, root in CATEGORY_ROOTS.items()
            if any(not item.get("disabled") and item.get("pathRu", "").split("/")[0] == root
                   for item in leaves)]


def leaf_ids_for_category(category: str, path: Path = LEAVES) -> list[str]:
    root = CATEGORY_ROOTS.get(category)
    leaf_ids = [str(item["categoryId"]) for item in _leaves(path)
                if root and not item.get("disabled")
                and item.get("pathRu", "").split("/")[0] == root
                and item.get("categoryId")]
    if not leaf_ids:
        raise InputError("请选择有效的类目")
    return leaf_ids


DEFAULTS = {"price_min_cny": 25.0, "price_max_cny": 400.0,
            "weight_max_g": 500.0, "candidate_count": 20}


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


def parse_selection_form(form: dict) -> dict:
    category = str(form.get("category") or "").strip()
    if not category:
        raise InputError("请选择类目")
    price_min = _decimal(form, "price_min_cny", "请输入有效的期望售价")
    price_max = _decimal(form, "price_max_cny", "请输入有效的期望售价")
    if price_min > price_max:
        raise InputError("售价下限不能高于上限")
    weight = _decimal(form, "weight_max_g", "请输入有效的重量上限")
    raw_count = form.get("candidate_count") or DEFAULTS["candidate_count"]
    try:
        count = int(str(raw_count))
    except ValueError as exc:
        raise InputError("候选数量需为 1–50 的整数") from exc
    if str(raw_count) != str(count) or not 1 <= count <= 50:
        raise InputError("候选数量需为 1–50 的整数")
    return {
        "category": category, "leaf_ids": leaf_ids_for_category(category),
        "price_min_cny": float(price_min), "price_max_cny": float(price_max),
        "weight_max_g": float(weight), "candidate_count": count,
    }


def rub_filters(criteria: dict, exchange_rate: dict) -> dict:
    rate = Decimal(str(exchange_rate["cny_to_rub"]))
    def convert(key):
        return float((Decimal(str(criteria[key])) * rate).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP))
    return {"price_min_rub": convert("price_min_cny"),
            "price_max_rub": convert("price_max_cny"),
            "weight_max_g": criteria["weight_max_g"]}


EXCHANGE_RATE_URL = "https://api.exchangerate.fun/latest?base=CNY"


def fetch_cny_rub_rate(now: float | None = None) -> dict:
    """读取一次 CNY→RUB；拒绝无效、未来或超过两小时的汇率。"""
    try:
        request = urllib.request.Request(
            EXCHANGE_RATE_URL, headers={"Accept": "application/json"})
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
