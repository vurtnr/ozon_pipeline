#!/usr/bin/env python3
"""确定性选源（user-decided 2026-11-16）：sim≥0.70 且单件起订中取最低价 offer + 最低价 SKU。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import source_selection as SS


def offer(offer_id, price, moq=1, sim=0.95):
    return {
        "title": f"货源 {offer_id}", "price": price, "quantityBegin": moq,
        "similarity": sim,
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


def test_select_source_ignores_low_sim_and_bulk_moq_then_picks_cheapest_sku(monkeypatch):
    offers = [
        offer("top1", 30, moq=1, sim=0.99),
        offer("winner", 10, moq=1, sim=0.85),
        offer("low-sim", 1, moq=1, sim=0.5),
        offer("bulk", 2, moq=100, sim=0.99),
    ]
    snapshot = detail("winner", [
        sku("sku-expensive", {"颜色": "红色", "尺码": "M"}, 12),
        sku("sku-mid", {"颜色": "红色", "尺码": "M"}, 10),
        sku("sku-cheapest", {"颜色": "蓝色", "尺码": "M"}, 1),
    ])
    calls = []
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: calls.append(url) or snapshot)

    result = SS.select_source({"颜色": "红色", "尺码": "M"}, offers)

    assert result["status"] == "selected"
    assert result["offer_id"] == "winner"
    assert result["sku_id"] == "sku-cheapest"
    assert result["offer_url"] == offers[1]["url"]
    assert result["detail_snapshot"] == snapshot
    assert result["issues"] == []
    assert result["selection_evidence"] == {
        "offer_unit_price_cny": 10,
        "quantity_begin": 1,
        "matched_specs": {"颜色": "红色", "尺码": "M"},
        "selection_rule": "sim>=0.70,moq=1,min_price",
        "sku_purchase_price_cny": 1,
    }
    assert calls == [offers[1]["url"]]


def test_select_source_failure_codes_separate_sim_from_moq(monkeypatch):
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: (_ for _ in ()).throw(AssertionError("不应抓详情")))

    empty = SS.select_source({}, [])
    low = SS.select_source({}, [offer("a", 1, sim=0.69)])
    missing_sim = SS.select_source({}, [{k: v for k, v in offer("b", 1).items()
                                         if k != "similarity"}])
    bulk = SS.select_source({}, [offer("c", 1, moq=2), offer("d", 2, moq=100)])

    assert empty["status"] == low["status"] == missing_sim["status"] == "no_source"
    assert empty["issues"][0]["code"] == "similarity_below_threshold"
    assert low["issues"][0]["code"] == "similarity_below_threshold"
    assert bulk["status"] == "no_source"
    assert bulk["issues"][0]["code"] == "no_single_piece_moq"
    assert bulk["issues"][0]["message"] == "无单件可拿货源"


def test_select_source_skips_bulk_moq_top1_to_next_single_piece(monkeypatch):
    """Q13 user-decided：最便宜但起订>1 → 顺延下一个单件可拿 offer。"""
    snapshot = detail("next", [sku("sku-a", {}, 15)])
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", lambda url: snapshot)

    result = SS.select_source({}, [offer("bulk", 5, moq=10), offer("next", 15, moq=1)])

    assert result["status"] == "selected"
    assert result["offer_id"] == "next"


def test_select_source_price_wins_over_higher_similarity(monkeypatch):
    snapshot = detail("cheap", [sku("sku-a", {}, 10)])
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", lambda url: snapshot)

    result = SS.select_source({}, [offer("like", 30, sim=0.99), offer("cheap", 10, sim=0.70)])

    assert result["offer_id"] == "cheap"  # 0.70 边界达标，价格优先


def test_select_source_distinguishes_no_source_from_incomparable(monkeypatch):
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: (_ for _ in ()).throw(AssertionError("不应抓详情")))

    assert SS.select_source({"颜色": "红色"}, [])["status"] == "no_source"
    incomparable = SS.select_source({"颜色": "红色"}, [offer("b", "10~12")])

    assert incomparable["status"] == "need_confirm"
    assert incomparable["issues"][0]["code"] == "offer_not_comparable"


def test_select_source_selects_without_ozon_specs(monkeypatch):
    """规格闸已废除（user-decided 2026-11-16）：缺规格不阻塞，specs 仅留痕参考。"""
    snapshot = detail("winner", [sku("sku-a", {"颜色": "红色"}, 10)])
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", lambda url: snapshot)

    result = SS.select_source({}, [offer("winner", 10)])

    assert result["status"] == "selected"
    assert result["offer_id"] == "winner"
    assert result["selection_evidence"]["matched_specs"] == {}


def test_select_source_reports_no_source_before_fetch(monkeypatch):
    """无达标货源时先报 no_source，不抓详情。"""
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: (_ for _ in ()).throw(AssertionError("不应抓详情")))

    rejected = SS.select_source({}, [offer("a", 10, sim=0.5)])
    assert rejected["status"] == "no_source"
    assert rejected["issues"][0]["code"] == "similarity_below_threshold"

    empty = SS.select_source({}, [])
    assert empty["status"] == "no_source"
    assert empty["issues"][0]["code"] == "similarity_below_threshold"


@pytest.mark.parametrize("overrides", [
    {"price": "10~12"}, {"price": None}, {"price": 0},
    {"quantityBegin": None}, {"quantityBegin": 0}, {"quantityBegin": 1.5},
    {"url": "https://example.com/offer/bad.html"},
])
@pytest.mark.parametrize("valid_price", [1, 30])
def test_select_source_rejects_incomparable_eligible_offer(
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


def test_select_source_picks_cheapest_when_duplicate_sku_ids(monkeypatch):
    """SKU 冲突闸已拆：重复 sku_id 不再致命，确定性取最低价。"""
    specs = {"颜色": "红色"}
    snapshot = detail("winner", [
        sku("duplicate", specs, 12), sku("duplicate", specs, 10),
    ])
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", lambda url: snapshot)

    result = SS.select_source(specs, [offer("winner", 10)])

    assert result["status"] == "selected"
    assert result["sku_id"] == "duplicate"
    assert result["selection_evidence"]["sku_purchase_price_cny"] == 10


def test_select_source_skips_invalid_sku_price(monkeypatch):
    specs = {"颜色": "红色"}
    snapshot = detail("winner", [
        sku("valid", specs, 12), sku("unknown-price", specs, None),
    ])
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", lambda url: snapshot)

    result = SS.select_source(specs, [offer("winner", 10)])

    assert result["status"] == "selected"
    assert result["sku_id"] == "valid"
    assert result["selection_evidence"]["sku_purchase_price_cny"] == 12


def test_select_source_degrades_when_no_valid_sku_price(monkeypatch):
    """ok 快照但无有效 SKU 价：同样降级列表级锚点，不阻塞。"""
    snapshot = detail("winner", [sku("bad-price", {}, None)])
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", lambda url: snapshot)
    listed = {**offer("winner", 10), "sku_id": "sku-list"}

    result = SS.select_source({}, [listed])

    assert result["status"] == "selected"
    assert result["sku_id"] == "sku-list"
    assert result["selection_evidence"]["sku_purchase_price_cny"] == 10


def test_select_source_does_not_fallback_to_other_offer(monkeypatch):
    """规格不再筛选 SKU，但 offer 级不降级规则保留：只抓胜出 offer。"""
    snapshots = {
        "winner": detail("winner", [sku("extra", {"颜色": "红色", "尺码": "M"}, 10)]),
        "other": detail("other", [sku("matching", {"颜色": "红色"}, 20)]),
    }
    calls = []
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: calls.append(url) or snapshots[url.rsplit("/", 1)[-1][:-5]])

    result = SS.select_source({"颜色": "红色"}, [offer("other", 20), offer("winner", 10)])

    assert result["status"] == "selected"
    assert result["offer_id"] == "winner"
    assert result["sku_id"] == "extra"
    assert calls == [offer("winner", 10)["url"]]


def test_select_source_degrades_to_list_level_when_detail_not_ready(monkeypatch):
    """offer_detail 降为可选增强（user-decided 2026-11-16）：失败不阻塞，用图搜列表级锚点。"""
    snapshot = detail("winner", [], status="need_confirm")
    snapshot["issues"] = [{"code": "mixed_sale_conflict", "message": "混卖"}]
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", lambda url: snapshot)
    listed = {**offer("winner", 10), "sku_id": "sku-list"}

    result = SS.select_source({}, [listed])

    assert result["status"] == "selected"
    assert result["offer_id"] == "winner"
    assert result["sku_id"] == "sku-list"
    assert result["detail_snapshot"]["issues"][0]["code"] == "mixed_sale_conflict"
    assert result["selection_evidence"]["sku_purchase_price_cny"] == 10
    assert result["selection_evidence"]["matched_specs"] == {}


def test_select_source_passes_conflicting_specs_through_as_reference(monkeypatch):
    """规格仅留痕参考：冲突规格不再阻塞选源（规格闸已废除）。"""
    snapshot = detail("winner", [sku("sku-a", {"颜色": "红色"}, 10)])
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", lambda url: snapshot)

    result = SS.select_source({"Color": "red", "color": "blue"}, [offer("winner", 10)])

    assert result["status"] == "selected"
    assert result["selection_evidence"]["matched_specs"] == {"Color": "red", "color": "blue"}


@pytest.mark.parametrize("offers", [None, [None], "not-a-list"])
def test_select_source_rejects_invalid_offers_input(monkeypatch, offers):
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: (_ for _ in ()).throw(AssertionError("不应抓详情")))

    result = SS.select_source({"颜色": "红色"}, offers)

    assert result["status"] == "need_confirm"
    assert result["issues"][0]["code"] == "invalid_offers"


def test_select_source_ignores_sku_spec_conflicts(monkeypatch):
    """SKU 规格冲突不再致命：规格不校验，确定性取最低价。"""
    snapshot = detail("winner", [
        sku("conflict", {"Color": "red", "color": "blue"}, 1),
        sku("matching", {"color": "red"}, 10),
    ])
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", lambda url: snapshot)

    result = SS.select_source({"color": "red"}, [offer("winner", 10)])

    assert result["status"] == "selected"
    assert result["sku_id"] == "conflict"
    assert result["selection_evidence"]["sku_purchase_price_cny"] == 1
