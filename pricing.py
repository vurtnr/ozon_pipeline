#!/usr/bin/env python3
"""按 info.md 的佣金和物流档反算上架人民币售价。"""
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_HALF_UP

CENT = Decimal("0.01")
HALF_CENT = CENT / 2
ITO_RATE = Decimal("0.0033")  # 国际运输服务
WC_RATE = Decimal("0.02")     # 尾程

# 物流档：(名称，重量上限 g，基础运费 ¥，每克运费 ¥，是否计抛)。
_LOW = (("超级轻小件", 500, "2.90", "0.0247", False),
        ("低客单轻小件", 30000, "22.25", "0.0154", False))
_MID = (("小件", 2000, "15.48", "0.0242", False),
        ("大件", 35000, "34.82", "0.0164", True))
_HIGH = (("高客单轻小件", 5000, "21.28", "0.0242", False),
         ("高客单大件", 350000, "59.97", "0.0222", True))

# 同时满足佣金和物流的售价区间，按卢布分表示边界。
_BANDS = (("1.00", 1500, 12, _LOW),
          ("1500.01", 5000, 15, _MID),
          ("5000.01", 7000, 17, _MID),
          ("7000.01", 250000, 17, _HIGH))


def _number(value, label: str, *, positive: bool = False) -> Decimal:
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise ValueError(f"请填写有效的{label}") from None
    if not number.is_finite() or number < 0 or (positive and number == 0):
        raise ValueError(f"请填写有效的{label}")
    return number


def _amount(value: Decimal) -> float:
    return float(value.quantize(CENT, rounding=ROUND_HALF_UP))


def calc(purchase_cny: float, weight_g: float, *, rate_cnyrub: float,
         dimensions_cm: dict | None = None, china_fee: float = 0.0,
         ad_rate: float = 0.0, other_rate: float = 0.01,
         profit_rate: float = 0.20, old_price_rate: float = 0.50) -> dict:
    """返回符合目标利润率、佣金档及物流档的最低可上架售价和费用明细。"""
    purchase = _number(purchase_cny, "采购价", positive=True)
    domestic = _number(china_fee, "国内运费")
    gross = _number(weight_g, "含包装重量", positive=True)
    fx = _number(rate_cnyrub, "汇率", positive=True)
    ad = _number(ad_rate, "广告费率")
    other = _number(other_rate, "其他费率")
    profit = _number(profit_rate, "目标利润率")
    discount = _number(old_price_rate, "划线折扣")
    if discount >= 1:
        raise ValueError("划线折扣须小于 100%")

    fixed_cost = purchase + domestic
    for low, high, commission_pct, (light, large) in _BANDS:
        name, limit, base, per_g, volumetric = light if gross <= light[1] else large
        if gross > limit:
            continue
        comm = Decimal(commission_pct) / 100
        denom = 1 - comm - ad - other - ITO_RATE - WC_RATE - profit
        if denom <= 0:
            raise ValueError("佣金和其他费率与目标利润率合计须小于 100%")

        base, per_g = Decimal(base), Decimal(per_g)
        # 最终卢布价四舍五入到分，半分是相邻档的交界。
        upper = Decimal(high) + HALF_CENT
        if (fixed_cost + base + per_g * gross) * fx >= upper * denom:
            continue
        billable = gross
        if volumetric:
            dims = dimensions_cm or {}
            length, width, height = (_number(dims.get(k), label, positive=True) for k, label in
                                     (("length", "包装长（cm）"), ("width", "包装宽（cm）"),
                                      ("height", "包装高（cm）")))
            volumetric_g = length * width * height / 12  # cm³ ÷ 12000 得 kg
            billable = max(gross, volumetric_g)
            if billable > limit:
                continue

        freight = base + per_g * billable
        total_cost = fixed_cost + freight
        minimum = max(total_cost / denom, (Decimal(low) - HALF_CENT) / fx)
        price = minimum.quantize(CENT, rounding=ROUND_CEILING)
        rub = price * fx
        if rub >= upper:
            continue
        return {
            "price_cny": float(price),
            "old_price_cny": _amount(price / (1 - discount)),
            "price_rub": _amount(rub),
            "currency": "CNY",
            "commission_pct": commission_pct,
            "cate_fee": _amount(price * comm),
            "logistics": {"name": name, "billable_weight_g": _amount(billable),
                          "fee": _amount(freight)},
            "purchase_cny": float(purchase),
            "china_fee": float(domestic),
            "ad_fee": _amount(price * ad),
            "other_fee": _amount(price * other),
            "ito_fee": _amount(price * ITO_RATE),
            "wc_fee": _amount(price * WC_RATE),
            "profit_cny": _amount(price * (denom + profit) - total_cost),
            "rate_cnyrub": float(fx),
        }
    raise ValueError("当前成本、包裹重量或目标利润率超出可用物流档，请核对包装和定价参数")
