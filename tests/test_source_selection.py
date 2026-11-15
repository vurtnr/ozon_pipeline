#!/usr/bin/env python3
"""C7 确定性选源：最低单价 offer 与严格规格匹配的最低价 SKU。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import source_selection as SS


def offer(offer_id, price, moq=1, identity="passed"):
    return {
        "title": f"货源 {offer_id}", "price": price, "quantityBegin": moq,
        "identity_status": identity,
        "url": f"https://detail.1688.com/offer/{offer_id}.html",
    }


def sku(sku_id, specs, price):
    return {
        "sku_id": sku_id, "sku_specs": specs, "purchase_price": price,
        "package_weight_g": 250,
        "package_dimensions_mm": {"length": 300, "width": 200, "height": 100},
        "evidence": {},
    }


def detail(offer_id, skus, status="ok"):
    return {
        "offer_id": offer_id,
        "offer_url": f"https://detail.1688.com/offer/{offer_id}.html",
        "fetched_at": "2026-11-15T10:00:00+00:00",
        "parser_version": "1688-markdown-v1", "raw_content": "fixture",
        "status": status, "issues": [], "skus": skus,
    }


def test_select_source_ignores_rank_and_rejected_offers_then_picks_matching_sku(monkeypatch):
    offers = [
        offer("top1", 30, moq=1),
        offer("winner", 10, moq=2),
        offer("rejected", 1, moq=1, identity="rejected"),
    ]
    snapshot = detail("winner", [
        sku("sku-expensive", {"颜色": "红色", "尺码": "M"}, 12),
        sku("sku-winner", {"颜色": "红色", "尺码": "M"}, 10),
        sku("sku-wrong", {"颜色": "蓝色", "尺码": "M"}, 1),
    ])
    calls = []
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: calls.append(url) or snapshot)

    result = SS.select_source({"颜色": "红色", "尺码": "M"}, offers)

    assert result["status"] == "selected"
    assert result["offer_id"] == "winner"
    assert result["sku_id"] == "sku-winner"
    assert result["offer_url"] == offers[1]["url"]
    assert result["detail_snapshot"] == snapshot
    assert result["issues"] == []
    assert result["selection_evidence"] == {
        "offer_unit_price_cny": 10,
        "quantity_begin": 2,
        "matched_specs": {"颜色": "红色", "尺码": "M"},
        "sku_purchase_price_cny": 10,
    }
    assert calls == [offers[1]["url"]]


def test_select_source_distinguishes_no_source_from_identity_pending(monkeypatch):
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: (_ for _ in ()).throw(AssertionError("不应抓详情")))

    assert SS.select_source({"颜色": "红色"}, [])["status"] == "no_source"
    rejected = SS.select_source({"颜色": "红色"}, [offer("a", 1, identity="rejected")])
    pending = SS.select_source({"颜色": "红色"}, [offer("b", 1, identity="review")])
    missing = SS.select_source({"颜色": "红色"}, [offer("c", 1, identity="")])

    assert rejected["status"] == "no_source"
    assert pending["status"] == "need_confirm"
    assert missing["status"] == "need_confirm"
    assert pending["issues"][0]["code"] == "no_identity_passed"


def test_select_source_rejects_empty_ozon_specs_before_fetch(monkeypatch):
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: (_ for _ in ()).throw(AssertionError("不应抓详情")))

    result = SS.select_source({}, [offer("a", 10)])

    assert result["status"] == "need_confirm"
    assert result["issues"][0]["code"] == "missing_ozon_specs"


@pytest.mark.parametrize("overrides", [
    {"price": "10~12"}, {"price": None}, {"price": 0},
    {"quantityBegin": None}, {"quantityBegin": 0}, {"quantityBegin": 1.5},
    {"url": "https://example.com/offer/bad.html"},
])
@pytest.mark.parametrize("valid_price", [1, 30])
def test_select_source_rejects_incomparable_passed_offer(
        monkeypatch, overrides, valid_price):
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: (_ for _ in ()).throw(AssertionError("不应抓详情")))
    invalid = {**offer("bad", 10), **overrides}

    result = SS.select_source({"颜色": "红色"}, [offer("valid", valid_price), invalid])

    assert result["status"] == "need_confirm"
    assert result["issues"][0]["code"] == "offer_not_comparable"


def test_select_source_breaks_offer_and_sku_ties_by_id(monkeypatch):
    specs = {"颜色": "红色"}
    snapshots = {
        offer_id: detail(offer_id, [sku("sku-b", specs, 10), sku("sku-a", specs, 10)])
        for offer_id in ("offer-a", "offer-b")
    }
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: snapshots[url.rsplit("/", 1)[-1].removesuffix(".html")])

    forward = SS.select_source(specs, [offer("offer-b", 10), offer("offer-a", 10)])
    reverse = SS.select_source(specs, [offer("offer-a", 10), offer("offer-b", 10)])

    assert forward == reverse
    assert forward["offer_id"] == "offer-a"
    assert forward["sku_id"] == "sku-a"


def test_select_source_marks_conflicting_duplicate_sku_id(monkeypatch):
    specs = {"颜色": "红色"}
    snapshot = detail("winner", [
        sku("duplicate", specs, 12), sku("duplicate", specs, 10),
    ])
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", lambda url: snapshot)

    result = SS.select_source(specs, [offer("winner", 10)])

    assert result["status"] == "need_confirm"
    assert result["issues"][0]["code"] == "sku_conflict"
    assert result["detail_snapshot"] == snapshot
    assert "sku_id" not in result


def test_select_source_rejects_invalid_matching_sku_price(monkeypatch):
    specs = {"颜色": "红色"}
    snapshot = detail("winner", [
        sku("valid", specs, 12), sku("unknown-price", specs, None),
    ])
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", lambda url: snapshot)

    result = SS.select_source(specs, [offer("winner", 10)])

    assert result["status"] == "need_confirm"
    assert result["issues"][0]["code"] == "sku_not_comparable"
    assert "sku_id" not in result


def test_select_source_does_not_fallback_when_winning_offer_has_extra_specs(monkeypatch):
    snapshots = {
        "winner": detail("winner", [sku("extra", {"颜色": "红色", "尺码": "M"}, 10)]),
        "other": detail("other", [sku("matching", {"颜色": "红色"}, 20)]),
    }
    calls = []
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: calls.append(url) or snapshots[url.rsplit("/", 1)[-1][:-5]])

    result = SS.select_source({"颜色": "红色"}, [offer("other", 20), offer("winner", 10)])

    assert result["status"] == "need_confirm"
    assert result["issues"][0]["code"] == "no_matching_sku"
    assert result["offer_id"] == "winner"
    assert calls == [offer("winner", 10)["url"]]


def test_select_source_propagates_detail_not_ready(monkeypatch):
    snapshot = detail("winner", [], status="need_confirm")
    snapshot["issues"] = [{"code": "mixed_sale_conflict", "message": "混卖"}]
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", lambda url: snapshot)

    result = SS.select_source({"颜色": "红色"}, [offer("winner", 10)])

    assert result["status"] == "need_confirm"
    assert result["issues"][0]["code"] == "offer_detail_not_ready"
    assert result["detail_snapshot"]["issues"][0]["code"] == "mixed_sale_conflict"
    assert "sku_id" not in result


def test_select_source_normalizes_spec_key_and_value_case_and_whitespace(monkeypatch):
    snapshot = detail("winner", [sku("matching", {"color": "red"}, 10)])
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", lambda url: snapshot)

    result = SS.select_source({" Color ": " RED "}, [offer("winner", 10)])

    assert result["status"] == "selected"
    assert result["sku_id"] == "matching"


def test_select_source_rejects_normalized_ozon_spec_conflict_before_fetch(monkeypatch):
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: (_ for _ in ()).throw(AssertionError("不应抓详情")))

    result = SS.select_source({"Color": "red", "color": "blue"}, [offer("winner", 10)])

    assert result["status"] == "need_confirm"
    assert result["issues"][0]["code"] == "ozon_spec_conflict"


@pytest.mark.parametrize("offers", [None, [None], "not-a-list"])
def test_select_source_rejects_invalid_offers_input(monkeypatch, offers):
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: (_ for _ in ()).throw(AssertionError("不应抓详情")))

    result = SS.select_source({"颜色": "红色"}, offers)

    assert result["status"] == "need_confirm"
    assert result["issues"][0]["code"] == "invalid_offers"


def test_select_source_marks_normalized_sku_spec_conflict(monkeypatch):
    snapshot = detail("winner", [
        sku("conflict", {"Color": "red", "color": "blue"}, 1),
        sku("matching", {"color": "red"}, 10),
    ])
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", lambda url: snapshot)

    result = SS.select_source({"color": "red"}, [offer("winner", 10)])

    assert result["status"] == "need_confirm"
    assert result["issues"][0]["code"] == "sku_conflict"
    assert "sku_id" not in result
