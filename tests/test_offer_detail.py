#!/usr/bin/env python3
"""1688 详情 Module：本地快照、全部 SKU 与包装证据契约。"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import offer_detail as OD

FIXTURES = Path(__file__).parent / "fixtures"
OFFER_URL = "https://detail.1688.com/offer/12345.html"


def mock_moli(monkeypatch, fixture="1688_offer_detail.md", replacements=None):
    markdown = (FIXTURES / fixture).read_text(encoding="utf-8")
    for old, new in (replacements or {}).items():
        markdown = markdown.replace(old, new)

    def fetch(cmd, **kwargs):
        assert cmd[:2] == ["moli", "fetch"]
        assert "--dump" in cmd and "markdown" in cmd
        assert OFFER_URL in cmd
        assert "--cookie-file" not in cmd and "--profile-dir" not in cmd
        return subprocess.CompletedProcess(cmd, 0, stdout=markdown, stderr="")

    monkeypatch.setattr(OD.subprocess, "run", fetch)
    return markdown


def test_load_offer_detail_returns_all_skus_with_normalized_evidence(monkeypatch):
    raw = mock_moli(monkeypatch)

    snapshot = OD.load_offer_detail(OFFER_URL)

    assert snapshot["offer_id"] == "12345"
    assert snapshot["offer_url"] == OFFER_URL
    assert snapshot["fetched_at"]
    assert snapshot["parser_version"] == "1688-markdown-v1"
    assert snapshot["raw_content"] == raw
    assert snapshot["status"] == "ok"
    assert snapshot["issues"] == []
    assert [sku["sku_id"] for sku in snapshot["skus"]] == ["sku-red-m", "sku-blue-l"]
    first = snapshot["skus"][0]
    assert first["sku_specs"] == {"颜色": "红色", "尺码": "M", "销售规格": "单只装"}
    assert first["purchase_price"] == 12.5
    assert first['stock'] == 100
    assert first["package_weight_g"] == 250
    assert first["package_dimensions_mm"] == {"length": 300, "width": 200, "height": 100}
    assert first["evidence"]["purchase_price"] == {
        "raw_text": "¥12.50", "raw_unit": "CNY", "source_section": "SKU 信息",
    }
    assert first["evidence"]["package_weight_g"] == {
        "raw_text": "0.25kg", "raw_unit": "kg",
        "source_section": "包装信息 → 商品件重尺",
    }
    assert first["evidence"]["package_dimensions_mm"] == {
        "raw_text": "30×20×10cm", "raw_unit": "cm",
        "source_section": "包装信息 → 商品件重尺",
    }
    assert json.loads(json.dumps(snapshot, ensure_ascii=False)) == snapshot


def test_sku_price_range_is_not_a_verified_unit_price(monkeypatch):
    mock_moli(monkeypatch, replacements={'¥12.50': '¥9.90–12.50'})
    result = OD.load_offer_detail(OFFER_URL)
    assert result['skus'][0]['purchase_price'] is None
    assert result['skus'][1]['purchase_price'] == 13


def test_load_offer_detail_marks_missing_fields_without_dropping_skus(monkeypatch):
    mock_moli(monkeypatch, "1688_offer_detail_missing.md")

    snapshot = OD.load_offer_detail(OFFER_URL)

    assert snapshot["status"] == "need_confirm"
    assert len(snapshot["skus"]) == 2
    assert snapshot["skus"][0]["purchase_price"] is None
    assert snapshot["skus"][0]["package_weight_g"] == 250
    assert snapshot["skus"][0]["package_dimensions_mm"] is None
    codes = {(issue["code"], issue.get("sku_id")) for issue in snapshot["issues"]}
    assert ("missing_purchase_price", "sku-red") in codes
    assert ("missing_package_dimensions", "sku-red") in codes
    assert ("missing_package_dimensions", "sku-blue") in codes


@pytest.mark.parametrize(("weight", "dimensions", "code"), [
    ("1g", "30×20×10cm", "placeholder_package_weight"),
    ("0g", "30×20×10cm", "invalid_package_weight"),
    ("abc", "30×20×10cm", "invalid_package_weight"),
    ("250g", "1×20×10cm", "placeholder_package_dimensions"),
    ("250g", "0×20×10cm", "invalid_package_dimensions"),
    ("250g", "未知", "invalid_package_dimensions"),
])
def test_load_offer_detail_rejects_placeholder_and_invalid_package(
        monkeypatch, weight, dimensions, code):
    mock_moli(monkeypatch, replacements={"0.25kg": weight, "30×20×10cm": dimensions})

    snapshot = OD.load_offer_detail(OFFER_URL)

    assert snapshot["status"] == "need_confirm"
    assert code in {issue["code"] for issue in snapshot["issues"]}
    field = "package_weight_g" if "weight" in code else "package_dimensions_mm"
    assert snapshot["skus"][0][field] is None
    assert snapshot["skus"][0]["evidence"][field]["raw_text"] in (weight, dimensions)


def test_load_offer_detail_ignores_lookalike_package_section_outside_packaging(monkeypatch):
    mock_moli(monkeypatch, replacements={"## 包装信息": "## 其他信息"})

    snapshot = OD.load_offer_detail(OFFER_URL)

    assert snapshot["status"] == "need_confirm"
    assert snapshot["skus"][0]["package_weight_g"] is None
    assert snapshot["skus"][0]["package_dimensions_mm"] is None
    assert snapshot["skus"][0]["evidence"]["package_weight_g"] is None
    assert snapshot["skus"][0]["evidence"]["package_dimensions_mm"] is None


def test_load_offer_detail_combines_all_sku_tables(monkeypatch):
    mock_moli(monkeypatch, "1688_offer_detail_multi_table.md")

    snapshot = OD.load_offer_detail(OFFER_URL)

    assert snapshot["status"] == "ok"
    assert [sku["sku_id"] for sku in snapshot["skus"]] == ["sku-red-m", "sku-blue-l"]
    assert snapshot["skus"][1]["sku_specs"]["颜色"] == "蓝色"
    assert snapshot["skus"][1]["evidence"]["purchase_price"]["source_section"] == "其他规格"


def test_load_offer_detail_marks_mixed_sale_conflict_and_preserves_skus(monkeypatch):
    mock_moli(monkeypatch, "1688_offer_detail_mixed.md")

    snapshot = OD.load_offer_detail(OFFER_URL)

    assert snapshot["status"] == "need_confirm"
    assert "mixed_sale_conflict" in {issue["code"] for issue in snapshot["issues"]}
    assert [sku["sku_id"] for sku in snapshot["skus"]] == ["sku-single", "sku-pack"]
    assert snapshot["skus"][0]["purchase_price"] == 12.5
    assert snapshot["skus"][0]["package_weight_g"] == 250


def test_load_offer_detail_marks_login_wall_and_preserves_raw_content(monkeypatch):
    raw = mock_moli(monkeypatch, "1688_offer_detail_login.md")

    snapshot = OD.load_offer_detail(OFFER_URL)

    assert snapshot["status"] == "need_confirm"
    assert snapshot["raw_content"] == raw
    assert snapshot["skus"] == []
    assert snapshot["issues"] == [{
        "code": "access_confirmation_required",
        "message": "页面要求登录或验证码，未绕过访问限制",
    }]


def test_load_offer_detail_returns_query_failed_with_fetch_diagnostics(monkeypatch):
    def fetch(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1, stdout="partial", stderr="HTTP 503")

    monkeypatch.setattr(OD.subprocess, "run", fetch)

    snapshot = OD.load_offer_detail(OFFER_URL)

    assert snapshot["status"] == "query_failed"
    assert snapshot["raw_content"] == "partial"
    assert snapshot["issues"][0]["code"] == "fetch_failed"
    assert "HTTP 503" in snapshot["issues"][0]["message"]


def test_load_offer_detail_returns_query_failed_on_fetch_timeout(monkeypatch):
    def fetch(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, 45)

    monkeypatch.setattr(OD.subprocess, "run", fetch)

    snapshot = OD.load_offer_detail(OFFER_URL)

    assert snapshot["status"] == "query_failed"
    assert snapshot["issues"][0]["code"] == "fetch_timeout"


def test_load_offer_detail_returns_query_failed_when_moli_is_unavailable(monkeypatch):
    def fetch(cmd, **kwargs):
        raise FileNotFoundError("moli not found")

    monkeypatch.setattr(OD.subprocess, "run", fetch)

    snapshot = OD.load_offer_detail(OFFER_URL)

    assert snapshot["status"] == "query_failed"
    assert snapshot["issues"][0]["code"] == "fetch_unavailable"
    assert "moli not found" in snapshot["issues"][0]["message"]


def test_load_offer_detail_marks_unparseable_sku_list(monkeypatch):
    mock_moli(monkeypatch, "1688_offer_detail_no_skus.md")

    snapshot = OD.load_offer_detail(OFFER_URL)

    assert snapshot["status"] == "need_confirm"
    assert snapshot["skus"] == []
    assert snapshot["issues"] == [{"code": "no_skus", "message": "未解析到 SKU 表格"}]


def test_load_offer_detail_marks_missing_sku_specs(monkeypatch):
    mock_moli(monkeypatch, "1688_offer_detail_missing.md",
              replacements={"| sku-red | 红色 |": "| sku-red |  |"})

    snapshot = OD.load_offer_detail(OFFER_URL)

    assert snapshot["skus"][0]["sku_specs"] == {}
    assert ("missing_sku_specs", "sku-red") in {
        (issue["code"], issue.get("sku_id")) for issue in snapshot["issues"]
    }


@pytest.mark.parametrize("url", [
    "https://example.com/offer/12345.html",
    "https://detail.1688.com.evil.test/offer/12345.html",
    "file:///tmp/12345.html",
])
def test_load_offer_detail_rejects_non_1688_offer_urls(monkeypatch, url):
    monkeypatch.setattr(OD.subprocess, "run",
                        lambda *a, **k: pytest.fail("非法 URL 不得触发外部抓取"))

    snapshot = OD.load_offer_detail(url)

    assert snapshot["offer_id"] == ""
    assert snapshot["status"] == "query_failed"
    assert snapshot["issues"][0]["code"] == "invalid_offer_url"
