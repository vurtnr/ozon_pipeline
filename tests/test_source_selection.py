#!/usr/bin/env python3
"""确定性选源（roadmap 2026-11-28）：比价前先筛同款；目标变体规格须在 SKU 上
有正面证据，冲突即排除；仅已核实单件价参与比价；任何未决候选 → 最低价未决。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import source_selection as SS

TITLE = "Термометр"
FULL_TITLE = ("Термометр уличный электронный с выносным датчиком, "
              "двухэкранный, измеряет температуру и влажность")
GTIN = "4006381333931"  # 有效 EAN-13


def offer(offer_id, price, moq=1, sim=0.95, title="电子温度计", sku_title=""):
    return {
        "title": title, "price": price, "quantityBegin": moq,
        "similarity": sim, "sku_title": sku_title,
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


def snapshots_for(*offers_and_skus):
    return {oid: detail(oid, skus) for oid, skus in offers_and_skus}


def fetch_by_url(snapshots, calls=None):
    def load(url):
        if calls is not None:
            calls.append(url)
        return snapshots[url.rsplit("/", 1)[-1].removesuffix(".html")]
    return load


def test_select_source_respects_target_specs_and_picks_cheapest_matching_sku(monkeypatch):
    """目标红色/尺码 M：更便宜的蓝色 SKU 明确冲突被排除，不得按最低价误选。"""
    offers = [
        offer("top1", 30, moq=1, sim=0.99),
        offer("winner", 10, moq=1, sim=0.85),
        offer("low-sim", 1, moq=1, sim=0.5),
        offer("bulk", 2, moq=100, sim=0.99),
    ]
    snapshots = snapshots_for(
        ("top1", [sku("sku-top", {"颜色": "红色", "尺码": "M"}, 30)]),
        ("winner", [
            sku("sku-expensive", {"颜色": "红色", "尺码": "M"}, 12),
            sku("sku-mid", {"颜色": "红色", "尺码": "M"}, 10),
            sku("sku-cheapest", {"颜色": "蓝色", "尺码": "M"}, 1),
        ]))
    calls = []
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        fetch_by_url(snapshots, calls))

    result = SS.select_source({"颜色": "红色", "尺码": "M"}, offers, ozon_title=TITLE)

    assert result["status"] == "selected"
    assert result["offer_id"] == "winner"
    assert result["sku_id"] == "sku-mid"
    assert result["offer_url"] == offers[1]["url"]
    assert result["detail_snapshot"] == snapshots["winner"]
    assert result["issues"] == []
    evidence = result["selection_evidence"]
    assert evidence["offer_unit_price_cny"] == 10
    assert evidence["quantity_begin"] == 1
    assert evidence["matched_specs"] == {"颜色": "红色", "尺码": "M"}
    assert evidence["selection_rule"] == SS.SELECTION_RULE
    assert evidence["sku_purchase_price_cny"] == 10
    assert evidence["minimum_unresolved"] is False
    blue = next(a for a in evidence["sku_assessments"] if a["sku_id"] == "sku-cheapest")
    assert blue["verdict"] == "different"
    assert blue["reasons"][0]["code"] == "spec_conflict:color"
    # 低相似与批量起订不抓详情；合格 offer 按 (价格, offer_id) 顺序全部核验
    assert calls == [offers[1]["url"], offers[0]["url"]]


def test_select_source_failure_codes_separate_sim_from_moq(monkeypatch):
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: (_ for _ in ()).throw(AssertionError("不应抓详情")))

    empty = SS.select_source({}, [], ozon_title=TITLE)
    low = SS.select_source({}, [offer("a", 1, sim=0.69)], ozon_title=TITLE)
    missing_sim = SS.select_source({}, [{k: v for k, v in offer("b", 1).items()
                                         if k != "similarity"}], ozon_title=TITLE)
    bulk = SS.select_source({}, [offer("c", 1, moq=2), offer("d", 2, moq=100)],
                            ozon_title=TITLE)

    assert empty["status"] == low["status"] == missing_sim["status"] == "no_source"
    assert empty["issues"][0]["code"] == "similarity_below_threshold"
    assert low["issues"][0]["code"] == "similarity_below_threshold"
    assert bulk["status"] == "no_source"
    assert bulk["issues"][0]["code"] == "no_single_piece_moq"
    assert bulk["issues"][0]["message"] == "无单件可拿货源"


def test_select_source_skips_bulk_moq_top1_to_next_single_piece(monkeypatch):
    """最便宜但起订>1 → 顺延下一个单件可拿 offer。"""
    snapshots = snapshots_for(("next", [sku("sku-a", {"颜色": "红色"}, 15)]))
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", fetch_by_url(snapshots))

    result = SS.select_source({}, [offer("bulk", 5, moq=10), offer("next", 15, moq=1)],
                              ozon_title=TITLE)

    assert result["status"] == "selected"
    assert result["offer_id"] == "next"


def test_select_source_price_wins_over_higher_similarity(monkeypatch):
    snapshots = snapshots_for(
        ("like", [sku("sku-a", {"颜色": "红色"}, 30)]),
        ("cheap", [sku("sku-a", {"颜色": "红色"}, 10)]))
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", fetch_by_url(snapshots))

    result = SS.select_source({}, [offer("like", 30, sim=0.99), offer("cheap", 10, sim=0.70)],
                              ozon_title=TITLE)

    assert result["offer_id"] == "cheap"  # 0.70 边界达标，同款中价格优先


def test_select_source_distinguishes_no_source_from_incomparable(monkeypatch):
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: (_ for _ in ()).throw(AssertionError("不应抓详情")))

    assert SS.select_source({"颜色": "红色"}, [], ozon_title=TITLE)["status"] == "no_source"
    incomparable = SS.select_source({"颜色": "红色"}, [offer("b", "10~12")], ozon_title=TITLE)

    assert incomparable["status"] == "need_confirm"
    assert incomparable["issues"][0]["code"] == "offer_not_comparable"


def test_select_source_selects_without_ozon_specs(monkeypatch):
    """缺目标规格不阻塞：specs 留痕，同款判断靠类别/SKU 证据。"""
    snapshots = snapshots_for(("winner", [sku("sku-a", {"颜色": "红色"}, 10)]))
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", fetch_by_url(snapshots))

    result = SS.select_source({}, [offer("winner", 10)], ozon_title=TITLE)

    assert result["status"] == "selected"
    assert result["offer_id"] == "winner"
    assert result["selection_evidence"]["matched_specs"] == {}


def test_select_source_reports_no_source_before_fetch(monkeypatch):
    """无达标货源时先报 no_source，不抓详情。"""
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: (_ for _ in ()).throw(AssertionError("不应抓详情")))

    rejected = SS.select_source({}, [offer("a", 10, sim=0.5)], ozon_title=TITLE)
    assert rejected["status"] == "no_source"
    assert rejected["issues"][0]["code"] == "similarity_below_threshold"

    empty = SS.select_source({}, [], ozon_title=TITLE)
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

    result = SS.select_source({"颜色": "红色"}, [offer("valid", valid_price), invalid],
                              ozon_title=TITLE)

    assert result["status"] == "need_confirm"
    assert result["issues"][0]["code"] == "offer_not_comparable"


def test_select_source_breaks_offer_and_sku_ties_by_id(monkeypatch):
    specs = {"颜色": "红色"}
    snapshots = {
        offer_id: detail(offer_id, [sku("sku-b", specs, 10), sku("sku-a", specs, 10)])
        for offer_id in ("offer-a", "offer-b")
    }
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", fetch_by_url(snapshots))

    forward = SS.select_source(specs, [offer("offer-b", 10), offer("offer-a", 10)],
                               ozon_title=TITLE)
    reverse = SS.select_source(specs, [offer("offer-a", 10), offer("offer-b", 10)],
                               ozon_title=TITLE)

    assert forward == reverse
    assert forward["offer_id"] == "offer-a"
    assert forward["sku_id"] == "sku-a"


def test_price_conflict_for_same_sku_requires_review(monkeypatch):
    specs = {"颜色": "红色"}
    snapshots = snapshots_for(("winner", [
        sku("duplicate", specs, 12), sku("duplicate", specs, 10),
    ]))
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", fetch_by_url(snapshots))

    result = SS.select_source(specs, [offer("winner", 10)], ozon_title=TITLE)

    assert result['status'] == 'need_confirm'
    assert 'sku_id' not in result
    matching = result['selection_evidence']['sku_assessments'][0]
    assert matching['reasons'][0]['code'] == 'conflicting_sku_rows'


def test_source_excludes_same_skus_that_cannot_be_bought_one_at_a_time(monkeypatch):
    specs = {'颜色': '红色'}
    snapshots = snapshots_for(('same', [
        {**sku('out-of-stock', specs, 2), 'stock': 0},
        {**sku('bulk', specs, 3), 'quantity_begin': 5},
        {**sku('single', specs, 8), 'stock': 2, 'quantity_begin': 1},
    ]))
    monkeypatch.setattr(SS.offer_detail, 'load_offer_detail', fetch_by_url(snapshots))
    result = SS.select_source(specs, [offer('same', 2)], ozon_title=TITLE)
    assert result['status'] == 'selected' and result['sku_id'] == 'single'
    assert result['selection_evidence']['sku_purchase_price_cny'] == 8


def test_select_source_unverified_sku_price_keeps_minimum_unresolved(monkeypatch):
    """SKU 价未核实 → 未决；不得用展示价推断其价格下界后放行。"""
    snapshots = snapshots_for(("winner", [
        sku("valid", {"颜色": "红色"}, 12), sku("unknown-price", {"颜色": "红色"}, None),
    ]))
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", fetch_by_url(snapshots))

    result = SS.select_source({"颜色": "红色"}, [offer("winner", 12)], ozon_title=TITLE)

    assert result["status"] == "need_confirm"
    assert result["issues"][0]["code"] == "minimum_unresolved"
    assert result["selection_evidence"]["minimum_unresolved"] is True
    assert result["selection_evidence"]["provisional_same"]["sku_id"] == "valid"


def test_select_source_detail_not_ready_keeps_need_confirm(monkeypatch):
    """详情失败不再用图搜列表级锚点放行（roadmap 2026-11-28）。"""
    snapshot = detail("winner", [], status="need_confirm")
    snapshot["issues"] = [{"code": "mixed_sale_conflict", "message": "混卖"}]
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", lambda url: snapshot)
    listed = {**offer("winner", 10), "sku_id": "sku-list"}

    result = SS.select_source({}, [listed], ozon_title=TITLE)

    assert result["status"] == "need_confirm"
    assert result["selection_evidence"]["minimum_unresolved"] is True
    codes = [r["code"] for r in result["selection_evidence"]["sku_assessments"][0]["reasons"]]
    assert "detail_unavailable" in codes


def test_select_source_empty_sku_evidence_is_not_same(monkeypatch):
    """空 specs 且无 sku_title：只有商品级标题，不能判 same。"""
    snapshots = snapshots_for(("winner", [sku("sku-a", {}, 10)]))
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", fetch_by_url(snapshots))

    result = SS.select_source({}, [offer("winner", 10)], ozon_title=TITLE)

    assert result["status"] == "need_confirm"
    assert result["selection_evidence"]["sku_assessments"][0]["reasons"][0]["code"] == \
        "missing_sku_evidence"


def test_select_source_target_spec_missing_on_sku_goes_manual(monkeypatch):
    snapshots = snapshots_for(("winner", [sku("sku-a", {"尺码": "M"}, 10)]))
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", fetch_by_url(snapshots))

    result = SS.select_source({"颜色": "红色"}, [offer("winner", 10)], ozon_title=TITLE)

    assert result["status"] == "need_confirm"
    assert result["selection_evidence"]["sku_assessments"][0]["reasons"][0]["code"] == \
        "unconfirmed_spec:color"


def test_select_source_matches_color_across_languages_and_column_names(monkeypatch):
    snapshots = snapshots_for(("winner", [sku("sku-a", {"颜色分类": "红色"}, 10)]))
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", fetch_by_url(snapshots))

    result = SS.select_source({"颜色": "красный"}, [offer("winner", 10)], ozon_title=TITLE)

    assert result["status"] == "selected"


@pytest.mark.parametrize("offers", [None, [None], "not-a-list"])
def test_select_source_rejects_invalid_offers_input(monkeypatch, offers):
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: (_ for _ in ()).throw(AssertionError("不应抓详情")))

    result = SS.select_source({"颜色": "红色"}, offers, ozon_title=TITLE)

    assert result["status"] == "need_confirm"
    assert result["issues"][0]["code"] == "invalid_offers"


def test_select_source_excludes_cheaper_incompatible_and_selects_proven_match(monkeypatch):
    """更便宜的配件/温控器被排除，证据充分的同款 SKU 自动选中。"""
    offers = [
        offer("handle", 2.69, title="窗户把手50型铝合金窗户执手平开窗把手",
              sku_title="左执手,黑色"),
        offer("control", 19, title="机械式采暖温控器RTC70地暖温控器电采暖温控器含探头16A",
              sku_title="RTC70.26 电暖16A"),
        offer("match", 16.8, title="室内室外电子温湿度计 双屏 外置探头",
              sku_title="室外双屏外置探头款"),
    ]
    snapshots = snapshots_for(("match", [
        sku("sku-match", {"规格": "室外双屏外置探头款"}, 16.8),
    ]))
    calls = []
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        fetch_by_url(snapshots, calls))

    result = SS.select_source({}, offers, ozon_title=FULL_TITLE)

    assert result["status"] == "selected"
    assert result["offer_id"] == "match"
    assert result["sku_id"] == "sku-match"
    assert result["selection_evidence"]["sku_purchase_price_cny"] == 16.8
    assert calls == [offers[2]["url"]]  # 类别冲突的低价 offer 不抓详情
    raw = result["selection_evidence"]["raw_display_minimum"]
    assert raw["offer_id"] == "handle"
    assert raw["verdict"] == "different"
    assert raw["price_delta_cny"] == pytest.approx(14.11)
    verdicts = {a["offer_id"]: a["verdict"]
                for a in result["selection_evidence"]["sku_assessments"]}
    assert verdicts == {"handle": "different", "control": "different", "match": "same"}


def test_select_source_any_unresolved_blocks_auto_selection(monkeypatch):
    """未决候选即使展示价更高，也不得用展示价排除 → 最低价未决，人工复核。"""
    offers = [
        offer("unresolved", 100, title="电子温湿度计 带探头"),
        offer("match", 16.8, title="室内室外电子温湿度计 双屏 外置探头"),
    ]
    snapshots = snapshots_for(
        ("unresolved", [sku("sku-u", {"颜色": "红色"}, 100)]),
        ("match", [sku("sku-match", {"规格": "室外双屏外置探头款"}, 16.8)]))
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", fetch_by_url(snapshots))

    result = SS.select_source({}, offers, ozon_title=FULL_TITLE)

    assert result["status"] == "need_confirm"
    assert result["issues"][0]["code"] == "minimum_unresolved"
    evidence = result["selection_evidence"]
    assert evidence["minimum_unresolved"] is True
    assert evidence["provisional_same"] == {
        "offer_id": "match", "sku_id": "sku-match", "unit_price_cny": 16.8}


def test_select_source_all_different_keeps_manual_review(monkeypatch):
    """全明确不同款不再自动 dead：need_confirm 保留人工复核/重新找货入口。"""
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: (_ for _ in ()).throw(AssertionError("不应抓详情")))
    offers = [offer("a", 19, sim=0.99,
                    title="机械式采暖温控器RTC70地暖温控器电采暖温控器含探头16A")]

    result = SS.select_source({}, offers, ozon_title=TITLE)

    assert result["status"] == "need_confirm"
    assert result["issues"][0]["code"] == "all_different"
    assessment = result["selection_evidence"]["sku_assessments"][0]
    assert assessment["verdict"] == "different"
    assert assessment["reasons"][0]["code"] == "function_conflict"


def test_select_source_absent_conflict_is_not_same(monkeypatch):
    """目标要求室外/双屏/外置探头，候选只有商品级泛称 → 证据不足，不是同款。"""
    snapshots = snapshots_for(("a", [sku("sku-a", {"颜色": "红色"}, 10)]))
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", fetch_by_url(snapshots))

    result = SS.select_source({}, [offer("a", 10, title="电子温湿度计 带探头")],
                              ozon_title=FULL_TITLE)

    assert result["status"] == "need_confirm"
    codes = {r["code"]
             for r in result["selection_evidence"]["sku_assessments"][0]["reasons"]}
    assert codes == {"unconfirmed:dual_screen", "unconfirmed:outdoor"}


def test_select_source_ambiguous_wireless_title_is_not_positive(monkeypatch):
    snapshots = snapshots_for(("a", [sku("sku-a", {"颜色": "红色"}, 10)]))
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", fetch_by_url(snapshots))
    wireless_title = "Термометр беспроводной"

    ambiguous = SS.select_source(
        {}, [offer("a", 10, title="数显温湿度计 无线/带线", sku_title="TA218B")],
        ozon_title=wireless_title)
    assert ambiguous["status"] == "need_confirm"
    assert ambiguous["selection_evidence"]["sku_assessments"][0]["reasons"][0]["code"] == \
        "unconfirmed:wireless"

    resolved = SS.select_source(
        {}, [{**offer("a", 10, title="数显温湿度计 无线/带线", sku_title="无线款"),
              "sku_id": "sku-a"}],
        ozon_title=wireless_title)
    assert resolved["status"] == "selected"


def test_select_source_sku_negative_overrides_offer_positive(monkeypatch):
    snapshots = snapshots_for(("a", [sku("sku-a", {"探头": "内置探头"}, 10)]))
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", fetch_by_url(snapshots))

    result = SS.select_source({}, [offer("a", 10, title="带探头温湿度计")],
                              ozon_title="Термометр с выносным датчиком")

    assert result["status"] == "need_confirm"
    assert result["issues"][0]["code"] == "all_different"
    assessment = result["selection_evidence"]["sku_assessments"][0]
    assert assessment["verdict"] == "different"
    assert assessment["reasons"][0]["code"] == "attribute_conflict:external_probe"


def test_select_source_unknown_target_class_without_strong_evidence(monkeypatch):
    snapshots = snapshots_for(("a", [sku("sku-a", {"颜色": "红色"}, 10)]))
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", fetch_by_url(snapshots))

    result = SS.select_source({}, [offer("a", 10)], ozon_title="")

    assert result["status"] == "need_confirm"
    assert result["selection_evidence"]["sku_assessments"][0]["reasons"][0]["code"] == \
        "target_class_unknown"
    assert result["selection_evidence"]["minimum_unresolved"] is True


def test_select_source_valid_gtin_proves_identity_across_class(monkeypatch):
    """目标类别词缺失时，同一有效 GTIN 是跨品类强证据。"""
    snapshots = snapshots_for(("a", [sku("sku-a", {"条形码": GTIN}, 10)]))
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", fetch_by_url(snapshots))

    result = SS.select_source({"GTIN": GTIN},
                              [offer("a", 10, title="智能温控器面板")],
                              ozon_title="Умный гаджет для дома")

    assert result["status"] == "selected"
    assert result["selection_evidence"]["sku_assessments"][0]["strong_identity"] == "gtin"


def test_select_source_invalid_gtin_is_not_strong_evidence(monkeypatch):
    bad = GTIN[:-1] + "2"  # 校验位错误
    snapshots = snapshots_for(("a", [sku("sku-a", {"条形码": bad}, 10)]))
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", fetch_by_url(snapshots))

    result = SS.select_source({"GTIN": bad}, [offer("a", 10)],
                              ozon_title="Умный гаджет для дома")

    assert result["status"] == "need_confirm"
    assert result["selection_evidence"]["sku_assessments"][0]["reasons"][0]["code"] == \
        "target_class_unknown"


def test_select_source_brand_model_requires_all_variant_fields(monkeypatch):
    snapshots = snapshots_for(("a", [
        sku("sku-full", {"brand": "acme", "model": "x100", "颜色分类": "红色"}, 10),
        sku("sku-nocolor", {"brand": "acme", "model": "x100"}, 8),
    ]))
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail", fetch_by_url(snapshots))
    specs = {"品牌": "Acme", "型号": "X100", "颜色": "红色"}

    result = SS.select_source(specs, [offer("a", 10)], ozon_title="Умный гаджет для дома")

    # 更便宜但缺颜色证据的 SKU 未决 → 不得自动选中，保留人工复核
    assert result["status"] == "need_confirm"
    assert result["issues"][0]["code"] == "minimum_unresolved"
    assert result["selection_evidence"]["provisional_same"]["sku_id"] == "sku-full"
    assessment = next(a for a in result["selection_evidence"]["sku_assessments"]
                      if a["sku_id"] == "sku-nocolor")
    assert assessment["verdict"] == "insufficient"
    assert assessment["reasons"][0]["code"] == "unconfirmed_spec:color"


def test_select_source_class_conflict_defense_beats_gtin(monkeypatch):
    """温控/测温防线保留：即使 GTIN 相同，核心功能冲突仍排除。"""
    monkeypatch.setattr(SS.offer_detail, "load_offer_detail",
                        lambda url: (_ for _ in ()).throw(AssertionError("不应抓详情")))

    result = SS.select_source(
        {"GTIN": GTIN},
        [offer("a", 19, title="机械式采暖温控器RTC70电暖16A", sku_title="RTC70.26")],
        ozon_title=TITLE)

    assert result["status"] == "need_confirm"
    assert result["issues"][0]["code"] == "all_different"
    assert result["selection_evidence"]["sku_assessments"][0]["reasons"][0]["code"] == \
        "function_conflict"