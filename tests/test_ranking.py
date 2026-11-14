#!/usr/bin/env python3
"""免费确定性评分：固定输入得到可解释、可追溯的稳定排序。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import ranking as R


def candidate(sku=1, **kw):
    base = {
        "ozonId": str(sku), "title": f"商品{sku}", "sales": 1000,
        "revenue": 10000, "salesRate": 10, "revenueRate": 12,
        "price": 1000, "returnCancellationRate": 10, "reviewRating": 4.8,
        "variants": 10, "sellerType": 1, "categoryPath": "测试 > 类目",
    }
    base.update(kw)
    return base


def test_rank_candidates_single_candidate_worked_example():
    out = R.rank_candidates([candidate()])

    assert len(out) == 1
    scored = out[0]
    # 单候选批内指标均为中性 0.5；价格/类目中位数=1，所以 E=0.5。
    # 类目 TOP3 集中度=1、本土卖家占比=0、variants 中性，故 C=0.55。
    # S=100×(.25×.5+.20×.5+.20×.5+.15×.45+.10×.5+.10×.5)=49.25。
    assert scored["score_total"] == 49.25
    assert scored["score_components"] == {
        "growth": 0.5, "demand": 0.5, "price_headroom": 0.5,
        "competition_health": 0.45, "return_health": 0.5, "review_quality": 0.5,
    }
    assert scored["rank_version"] == "seerfar-free-v1"
    assert scored["evidence_fields"]["salesRate"] == 10
    assert scored["evidence_fields"]["category_price_median"] == 1000
    assert "growth_semantics_unverified" in scored["flags"]
    assert "price_headroom_proxy" in scored["flags"]
    assert "seller_type_semantics_unverified" in scored["flags"]


def test_rank_candidates_missing_growth_and_return_are_neutral_and_flagged():
    scored = R.rank_candidates([candidate(salesRate=None, revenueRate=None,
                                          returnCancellationRate=None)])[0]

    assert scored["score_components"]["growth"] == 0.5
    assert scored["score_components"]["return_health"] == 0.5
    assert "growth_missing" in scored["flags"]
    assert "return_missing" in scored["flags"]


def test_rank_candidates_stable_order_and_tie_break():
    weak = candidate(1, sales=100, revenue=4000, salesRate=-10, price=500,
                     returnCancellationRate=50, reviewRating=4.6,
                     variants=100, sellerType=0)
    strong = candidate(2, sales=10000, revenue=6000, salesRate=100, price=1500,
                       returnCancellationRate=5, reviewRating=4.9,
                       variants=10, sellerType=1)

    first = R.rank_candidates([weak, strong])
    second = R.rank_candidates([strong, weak])
    assert [c["ozonId"] for c in first] == ["2", "1"]
    assert [c["ozonId"] for c in second] == ["2", "1"]
    assert first == second


def test_rank_candidates_derives_category_competition_evidence():
    rows = [
        candidate(1, revenue=40, sellerType=0),
        candidate(2, revenue=30, sellerType=0),
        candidate(3, revenue=20, sellerType=1),
        candidate(4, revenue=10, sellerType=None),
    ]

    scored = R.rank_candidates(rows)
    evidence = scored[0]["evidence_fields"]
    assert evidence["category_candidate_count"] == 4
    assert evidence["category_top3_revenue_share"] == 0.9
    assert round(evidence["category_local_seller_share"], 6) == round(2 / 3, 6)
    assert "seller_type_missing" in next(c for c in scored if c["ozonId"] == "4")["flags"]
