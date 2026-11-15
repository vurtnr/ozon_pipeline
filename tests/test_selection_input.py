#!/usr/bin/env python3
"""简单选品入口的中文类目与汇率 Adapter 契约。"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import selection_input as SI


def _leaves(tmp_path):
    path = tmp_path / "categories.json"
    path.write_text(json.dumps([
        {"categoryId": "1_2_3", "pathRu": "Бытовая техника/小家电/厨房",
         "disabled": False},
        {"categoryId": "1_2_4", "pathRu": "Бытовая техника/小家电/停用",
         "disabled": True},
        {"categoryId": "9_8_7", "pathRu": "Электроника/电池/锂电池",
         "disabled": False},
    ], ensure_ascii=False), encoding="utf-8")
    return path


def test_chinese_category_maps_to_enabled_leaf_ids(tmp_path):
    leaves = _leaves(tmp_path)

    assert SI.category_options(leaves) == ["家用电器"]
    assert SI.leaf_ids_for_category("家用电器", leaves) == ["1_2_3"]
    with pytest.raises(SI.InputError, match="请选择有效的类目"):
        SI.leaf_ids_for_category("电子产品", leaves)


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
        assert timeout == 10
        return _Response({"timestamp": 1794715207, "base": "CNY",
                          "rates": {"RUB": 12.414986}})
    monkeypatch.setattr(SI.urllib.request, "urlopen", fake_urlopen)

    rate = SI.fetch_cny_rub_rate(now=1794715267)

    assert rate == {"timestamp": 1794715207, "cny_to_rub": 12.414986}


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
