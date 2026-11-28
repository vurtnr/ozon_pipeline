#!/usr/bin/env python3
"""定价计算器回归：六档物流、费率边界与最低合规售价。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import pricing


@pytest.mark.parametrize("cost,weight,dims,name,billable,fee,commission,rub", [
    (25, 500, None, "超级轻小件", 500, 15.25, 12, 622.4),
    (25, 501, None, "低客单轻小件", 501, 29.97, 12, 850),
    (80, 2000, None, "小件", 2000, 63.88, 15, 2333.1),
    (100, 2001, (40, 30, 30), "大件", 3000, 84.02, 15, 2984),
    (350, 5000, None, "高客单轻小件", 5000, 142.28, 17, 8250.1),
    (400, 5001, (60, 40, 30), "高客单大件", 6000, 193.17, 17, 9940.9),
])
def test_pricing_uses_final_sale_price_and_package(cost, weight, dims, name, billable, fee, commission, rub):
    dimensions = dict(zip(("length", "width", "height"), dims)) if dims else None
    result = pricing.calc(cost, weight, rate_cnyrub=10, dimensions_cm=dimensions)
    assert result["logistics"] == {"name": name, "billable_weight_g": billable, "fee": fee}
    assert result["price_rub"] == rub
    assert result["price_cny"] == pytest.approx(rub / 10)
    assert result["commission_pct"] == commission


@pytest.mark.parametrize("cost,rub,commission,name", [
    (81.75, 1500, 12, "超级轻小件"),
    (81.76, 1773, 15, "小件"),
    (280.77, 5000, 15, "小件"),
    (280.78, 5167.8, 17, "小件"),
    (390.11, 7000, 17, "小件"),
    (390.12, 7097.4, 17, "高客单轻小件"),
])
def test_price_boundary_uses_final_rub_price(cost, rub, commission, name):
    result = pricing.calc(cost, 500, rate_cnyrub=10)
    assert (result["price_rub"], result["commission_pct"], result["logistics"]["name"]) == (rub, commission, name)


def test_skips_weight_ineligible_band_and_uses_minimum_rounded_price():
    result = pricing.calc(25, 32000, rate_cnyrub=0.5,
                          dimensions_cm={"length": 40, "width": 30, "height": 30})
    assert (result["price_cny"], result["price_rub"]) == (3000.01, 1500.01)
    assert result["logistics"] == {"name": "大件", "billable_weight_g": 32000, "fee": 559.62}
    assert result["profit_cny"] > result["price_cny"] * 0.20


def test_dimensional_weight_above_mid_band_limit_can_use_high_band():
    result = pricing.calc(25, 30001, rate_cnyrub=1,
                          dimensions_cm={"length": 80, "width": 80, "height": 80})
    assert result["price_cny"] == 7000.01
    assert result["logistics"]["name"] == "高客单大件"
    assert result["logistics"]["billable_weight_g"] == 42666.67


def test_no_shipping_band_above_weight_or_price_limit():
    for purchase, weight in ((25, 350001), (25000, 300)):
        with pytest.raises(ValueError, match="超出可用物流档"):
            pricing.calc(purchase, weight, rate_cnyrub=10)


def test_package_dimensions_required_for_volumetric_freight():
    with pytest.raises(ValueError, match="包装长"):
        pricing.calc(100, 2500, rate_cnyrub=10)


def test_editor_attrs_whitelist():
    """编辑器属性区=固定白名单（必填+筛选+运营必填），其余一律不显示。"""
    sys.path.insert(0, str(Path(__file__).parent.parent))
    import review_server as RS
    attrs = [{"id": i} for i in (4180, 6403, 85, 23171, 22232, 4389, 11650)]
    out = RS._editor_attrs(attrs)
    ids = [a["id"] for a in out]
    assert 4180 not in ids and 6403 not in ids  # 更多属性里的字段被删除
    assert ids == [85, 23171, 4389, 11650, 22232]  # 保留且按后台顺序


def test_negative_denominator_raises():
    """费率合计≥100% 必须报错而非算出负价。"""
    with pytest.raises(ValueError):
        pricing.calc(25, 500, rate_cnyrub=12.4649,
                     profit_rate=0.95, other_rate=0.05, ad_rate=0.05)
