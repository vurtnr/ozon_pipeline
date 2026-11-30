#!/usr/bin/env python3
"""Seerfar 已购响应的免费确定性评分；权重为 [planned]，只排序不硬淘汰。"""
import math
import statistics

RANK_VERSION = "seerfar-free-v1"
WEIGHTS = {
    "growth": 0.25, "demand": 0.20, "price_headroom": 0.20,
    "competition_health": 0.15, "return_health": 0.10, "review_quality": 0.10,
}


def _metric(candidate: dict, field: str):
    value = candidate.get(field)
    if value is not None:
        return value
    return (candidate.get("source_metrics") or {}).get(field)


def _number(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return float(value)
    return None


def _quantile(values: list[float], q: float) -> float:
    values = sorted(values)
    pos = (len(values) - 1) * q
    lower = math.floor(pos)
    upper = math.ceil(pos)
    if lower == upper:
        return values[lower]
    return values[lower] + (values[upper] - values[lower]) * (pos - lower)


def _scale(value, values: list[float], default: float = 0.5) -> float:
    """按批内 P25–P95 稳健缩放到 0..1；缺失或零方差为中性。"""
    number = _number(value)
    if number is None or not values:
        return default
    low = _quantile(values, 0.25)
    high = _quantile(values, 0.95)
    if high == low:
        return default
    return min(1.0, max(0.0, (number - low) / (high - low)))


def _category(candidate: dict) -> str:
    direct = candidate.get("categoryPath")
    if direct:
        return direct
    source = candidate.get("source_metrics") or {}
    return (source.get("categoryInfo") or {}).get("cnTitlePath") or ""


def _numbers(candidates: list[dict], field: str) -> list[float]:
    return [n for c in candidates if (n := _number(_metric(c, field))) is not None]


def _category_evidence(candidates: list[dict]) -> dict[str, dict]:
    grouped: dict[str, list[dict]] = {}
    for candidate in candidates:
        grouped.setdefault(_category(candidate), []).append(candidate)
    out = {}
    for category, rows in grouped.items():
        revenues = [n for c in rows if (n := _number(_metric(c, "revenue"))) is not None]
        total_revenue = sum(revenues)
        top3_revenue = sum(sorted(revenues, reverse=True)[:3])
        seller_types = [_metric(c, "sellerType") for c in rows]
        known_sellers = [_number(v) for v in seller_types if _number(v) is not None]
        prices = [n for c in rows if (n := _number(_metric(c, "price"))) is not None]
        out[category] = {
            "category_candidate_count": len(rows),
            "category_top3_revenue_share": top3_revenue / total_revenue if total_revenue else 0.5,
            "category_local_seller_share": (
                sum(v == 0 for v in known_sellers) / len(known_sellers) if known_sellers else 0.5
            ),
            "category_price_median": statistics.median(prices) if prices else None,
        }
    return out


def score_candidates(candidates: list[dict]) -> list[dict]:
    """给候选添加参考分，保持输入顺序。"""
    sales_rates = _numbers(candidates, "salesRate")
    revenue_rates = _numbers(candidates, "revenueRate")
    log_sales = [math.log1p(n) for n in _numbers(candidates, "sales") if n >= 0]
    returns = _numbers(candidates, "returnCancellationRate")
    ratings = _numbers(candidates, "reviewRating")
    variants = _numbers(candidates, "variants")
    category_evidence = _category_evidence(candidates)

    scored = []
    for candidate in candidates:
        sales_rate = _metric(candidate, "salesRate")
        revenue_rate = _metric(candidate, "revenueRate")
        growth_value = sales_rate if _number(sales_rate) is not None else revenue_rate
        growth_values = sales_rates if _number(sales_rate) is not None else revenue_rates
        category = category_evidence[_category(candidate)]

        price = _number(_metric(candidate, "price"))
        median_price = category["category_price_median"]
        price_headroom = min(1.0, max(0.0, price / median_price / 2)) \
            if price is not None and median_price else 0.5
        variant_intensity = _scale(_metric(candidate, "variants"), variants)
        competition = (0.4 * category["category_top3_revenue_share"]
                       + 0.3 * category["category_local_seller_share"]
                       + 0.3 * variant_intensity)
        sales = _number(_metric(candidate, "sales"))
        components = {
            "growth": _scale(growth_value, growth_values),
            "demand": _scale(math.log1p(sales) if sales is not None and sales >= 0 else None,
                             log_sales),
            "price_headroom": price_headroom,
            "competition_health": 1.0 - competition,
            "return_health": 1.0 - _scale(_metric(candidate, "returnCancellationRate"), returns),
            "review_quality": _scale(_metric(candidate, "reviewRating"), ratings),
        }
        components = {k: round(v, 6) for k, v in components.items()}
        score = round(100 * sum(WEIGHTS[k] * v for k, v in components.items()), 2)

        flags = ["growth_semantics_unverified", "price_headroom_proxy",
                 "seller_type_semantics_unverified"]
        if _number(growth_value) is None:
            flags.append("growth_missing")
        if _number(_metric(candidate, "returnCancellationRate")) is None:
            flags.append("return_missing")
        if _number(_metric(candidate, "sellerType")) is None:
            flags.append("seller_type_missing")
        evidence = {
            field: _metric(candidate, field) for field in (
                "sales", "revenue", "salesRate", "revenueRate", "price",
                "returnCancellationRate", "reviewRating", "variants", "sellerType",
                "promoRevenueShare", "discount", "drr", "volume", "dimension",
            )
        }
        evidence.update(category)
        item = dict(candidate)
        item.update({
            "score_total": score, "score_components": components,
            "evidence_fields": evidence, "flags": flags, "rank_version": RANK_VERSION,
        })
        scored.append(item)

    return scored


def rank_candidates(candidates: list[dict]) -> list[dict]:
    return sorted(score_candidates(candidates), key=lambda c: (-c["score_total"], c.get("ozonId") or ""))
