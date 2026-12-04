#!/usr/bin/env python3
"""简单选品条件与汇率契约。"""
import json
import sys
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import selection_input as SI


class _Response:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def read(self):
        return json.dumps(self.payload).encode()


def test_fetch_cny_rub_rate_uses_cny_base_and_validates_timestamp(monkeypatch):
    def fake_urlopen(request, timeout):
        assert request.full_url == "https://api.exchangerate.fun/latest?base=CNY"
        assert request.get_header("User-agent") == "Mozilla/5.0"
        assert timeout == 10
        return _Response({"timestamp": 1794715207, "base": "CNY",
                          "rates": {"RUB": 12.414986}})
    monkeypatch.setattr(SI.urllib.request, "urlopen", fake_urlopen)

    rate = SI.fetch_cny_rub_rate(now=1794715267)

    assert rate == {"timestamp": 1794715207, "cny_to_rub": 12.414986}


def test_fetch_cny_rub_rate_falls_back_to_official_weekend_rate(monkeypatch):
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(request.full_url)
        if len(calls) == 1:
            raise urllib.error.URLError("primary unavailable")
        assert request.full_url == "https://www.chinamoney.com.cn/r/cms/www/chinamoney/data/fx/ccpr.json"
        return _Response({
            "data": {"lastDate": "2026-11-20 9:15"},
            "records": [{"vrtEName": "CNY/RUB", "price": "12.2811"}],
        })

    monkeypatch.setattr(SI.urllib.request, "urlopen", fake_urlopen)
    now = datetime(2026, 11, 22, 12, tzinfo=timezone.utc).timestamp()

    rate = SI.fetch_cny_rub_rate(now=now)

    timestamp = datetime(2026, 11, 20, 9, 15,
                         tzinfo=timezone(timedelta(hours=8))).timestamp()
    assert rate == {"timestamp": timestamp, "cny_to_rub": 12.2811}
    assert len(calls) == 2


@pytest.mark.parametrize("payload,now", [
    ({"timestamp": 1794715207, "base": "CNY", "rates": {"RUB": 12.4}}, 1794722408),
    ({"timestamp": 1794715207, "base": "CNY", "rates": {"RUB": 0}}, 1794715267),
    ({"timestamp": 1794715207, "base": "USD", "rates": {"RUB": 12.4}}, 1794715267),
    ({"timestamp": 1794715207, "base": "CNY", "rates": {}}, 1794715267),
])
def test_fetch_cny_rub_rate_rejects_stale_or_invalid_payload(monkeypatch, payload, now):
    monkeypatch.setattr(SI.urllib.request, "urlopen",
                        lambda request, timeout: _Response(payload))

    with pytest.raises(SI.ExchangeRateUnavailable, match="汇率暂不可用"):
        SI.fetch_cny_rub_rate(now=now)


# ---- 扩展热销榜筛选条件 ----

def _form(**kw):
    base = {"price_min_cny": "25", "price_max_cny": "400",
            "weight_max_g": "500", "candidate_count": "20"}
    base.update(kw)
    return base


def test_selection_filters_have_recommended_defaults():
    criteria = SI.parse_selection_form(_form())
    assert criteria["listing_months"] == 3
    assert criteria["seller_type"] == 1
    assert criteria["fulfillment"] == "RFBS"
    assert criteria["sales_growth_min"] is None
    assert criteria["sales_growth_max"] is None


@pytest.mark.parametrize("value", [1, 100])
def test_candidate_count_accepts_bounds(value):
    assert SI.parse_selection_form(_form(candidate_count=str(value)))["candidate_count"] == value


@pytest.mark.parametrize("value", ["0", "101", "100.5"])
def test_candidate_count_rejects_invalid_values(value):
    with pytest.raises(SI.InputError, match="榜单条数需为 1–100 的整数"):
        SI.parse_selection_form(_form(candidate_count=value))


def test_sales_growth_range_is_optional_and_ordered():
    criteria = SI.parse_selection_form(_form(sales_growth_min="-10", sales_growth_max="80.5"))
    assert criteria["sales_growth_min"] == -10.0
    assert criteria["sales_growth_max"] == 80.5
    with pytest.raises(SI.InputError, match="下限不能高于上限"):
        SI.parse_selection_form(_form(sales_growth_min="80", sales_growth_max="20"))


def test_selection_filter_choices_are_mapped():
    criteria = SI.parse_selection_form(_form(listing_months="12", seller_type="local",
                                              fulfillment="FBO"))
    filters = SI.rub_filters(criteria, {"cny_to_rub": 12.0})
    assert filters["listing_months"] == 12
    assert filters["seller_type"] == 0
    assert filters["fulfillment"] == "FBO"
    unlimited = SI.parse_selection_form(_form(fulfillment=""))
    assert unlimited["fulfillment"] is None


def test_selection_filter_choices_reject_unknown_values():
    for key, value in (("listing_months", "2"), ("seller_type", "vendor"),
                       ("fulfillment", "cargo")):
        with pytest.raises(SI.InputError):
            SI.parse_selection_form(_form(**{key: value}))


# ---- 毛利率/退货率可选筛选（2026-11-16 user-decided：留空不限，API 下推）----

def test_margin_and_return_field_default_to_none():
    criteria = SI.parse_selection_form(_form())
    assert criteria["gross_margin_min"] is None
    assert criteria["return_rate_max"] is None


def test_margin_and_return_field_accept_zero_and_boundary():
    criteria = SI.parse_selection_form(_form(gross_margin_min="0", return_rate_max="100"))
    assert criteria["gross_margin_min"] == 0.0
    assert criteria["return_rate_max"] == 100.0


@pytest.mark.parametrize("key", ["gross_margin_min", "return_rate_max"])
@pytest.mark.parametrize("value", ["-1", "101", "abc", "1e999"])
def test_margin_and_return_field_rejects_out_of_range(key, value):
    with pytest.raises(SI.InputError):
        SI.parse_selection_form(_form(**{key: value}))


def test_rub_filters_passes_percent_fields_through():
    criteria = SI.parse_selection_form(_form(gross_margin_min="30", return_rate_max="8.5"))
    filters = SI.rub_filters(criteria, {"cny_to_rub": 12.0})
    assert filters["gross_margin_min"] == 30.0
    assert filters["return_rate_max"] == 8.5
    empty = SI.rub_filters(SI.parse_selection_form(_form()), {"cny_to_rub": 12.0})
    assert "gross_margin_min" not in empty and "return_rate_max" not in empty
