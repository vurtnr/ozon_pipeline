#!/usr/bin/env python3
"""ozon_client 属性拉取：与 Ozon 后台「特征」页对齐（含可选/多值属性）。"""
import os
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import ozon_client as OC


@pytest.fixture(autouse=True)
def isolated_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(OC, "CACHE", tmp_path)


FAKE = {"result": [
    {"id": 6383, "name": "Материал", "is_required": False,
     "is_aspect": False, "is_collection": True, "dictionary_id": 1503,
     "type": "String"},
    {"id": 85, "name": "Бренд", "is_required": True,
     "is_aspect": False, "is_collection": False, "dictionary_id": 1,
     "type": "String"},
    {"id": 10097, "name": "Название цвета", "is_required": False,
     "is_aspect": True, "is_collection": False, "dictionary_id": 0,
     "type": "String"},
]}


def test_get_attributes_includes_optional_and_collection(monkeypatch, tmp_path):
    """可选属性与多值属性都保留（后台展示），排序：必填→筛选→其他。"""
    monkeypatch.setattr(OC, "CACHE", tmp_path)
    monkeypatch.setattr(OC, "_post", lambda path, body: FAKE)
    attrs = OC.get_attributes(1, 2)
    assert [a["id"] for a in attrs] == [85, 10097, 6383]
    assert attrs[2]["is_collection"] is True
    # 二次调用走磁盘缓存（不再请求）
    monkeypatch.setattr(OC, "_post",
                        lambda *a: pytest.fail("不应再次请求"))
    assert OC.get_attributes(1, 2) == attrs


def test_expired_requirements_not_used_if_offline(tmp_path, monkeypatch):
    monkeypatch.setattr(OC, "CACHE", tmp_path)
    monkeypatch.setattr(OC, "_post", lambda *args: FAKE)
    OC.get_attributes(1, 2)
    os.utime(tmp_path / "1_2.json", (0, 0))
    def offline(*args):
        raise OSError("offline")
    monkeypatch.setattr(OC, "_post", offline)
    with pytest.raises(OSError, match="offline"):
        OC.get_attributes(1, 2)


def test_dictionary_search_and_list_use_distinct_requests(monkeypatch):
    calls = []
    def fetch(path, body):
        calls.append((path, body))
        return {"result": [{"id": 11, "value": "Бренд"}]}
    monkeypatch.setattr(OC, "_post", fetch)
    for query in ("", "Бр"):
        assert OC.get_attr_values(1, 2, 85, query) == [{"id": 11, "value": "Бренд"}]
    path = "/v1/description-category/attribute/values"
    common = {"attribute_id": 85, "description_category_id": 1, "type_id": 2, "limit": 50}
    assert calls == [(path, {**common, "language": "RU"}), (path + "/search", {**common, "value": "Бр"})]


# ---- 颜色字典（attr 10096）：RU/ZH_HANS 分页拉全、按 ID 关联 ----

RU_COLORS = [
    {"id": 1, "value": "белый"},
    {"id": 2, "value": "чёрный"},
    {"id": 3, "value": "красный"},
    {"id": 4, "value": "синий"},
]
ZH_COLORS = [  # 故意乱序、缺 id=3 的中文、多出无 RU 对应的 id=5
    {"id": 2, "value": "黑色"},
    {"id": 1, "value": "白色"},
    {"id": 4, "value": "蓝色"},
    {"id": 5, "value": "绿色"},
]


def _paged_post(ru, zh, page_size):
    """模拟列表端点：按 language/last_value_id 分页；必须是 200/页、不带 value 的列表请求。"""
    def fetch(path, body):
        assert path == "/v1/description-category/attribute/values"
        assert body["limit"] == 200 and "value" not in body
        src = {"RU": ru, "ZH_HANS": zh}[body["language"]]
        last = body.get("last_value_id", 0)
        start = 0
        while start < len(src) and src[start]["id"] <= last:
            start += 1
        page = src[start:start + page_size]
        return {"result": page, "has_next": start + page_size < len(src)}
    return fetch


def test_color_values_join_by_id_not_position(monkeypatch):
    """中俄按 ID 关联：ZH 乱序不错位、缺中文留空不伪译、无 RU 的 ZH 不进结果。"""
    monkeypatch.setattr(OC, "_post", _paged_post(RU_COLORS, ZH_COLORS, 3))
    assert OC.get_attr_values(1, 2, 10096) == [
        {"id": 1, "value": "белый", "value_cn": "白色"},
        {"id": 2, "value": "чёрный", "value_cn": "黑色"},
        {"id": 3, "value": "красный", "value_cn": ""},
        {"id": 4, "value": "синий", "value_cn": "蓝色"},
    ]


@pytest.mark.parametrize("page_size", [200, 17])
def test_color_values_pagination_keeps_tail_and_reuses_disk(monkeypatch, page_size):
    """单页或分页都保留第 56 个颜色，读取和搜索时复用磁盘字典。"""
    ru = [{"id": 9000 + i, "value": f"цвет-{i}"} for i in range(56)]
    zh = [{"id": 9000 + i, "value": f"颜色{i}"} for i in range(56)]
    monkeypatch.setattr(OC, "_post", _paged_post(ru, zh, page_size))
    got = OC.get_attr_values(1, 2, 10096)
    assert [v["id"] for v in got] == list(range(9000, 9056))
    tail = {"id": 9055, "value": "цвет-55", "value_cn": "颜色55"}
    assert got[-1] == tail

    def offline(*args):
        pytest.fail("已有颜色缓存时不应请求 Ozon")

    monkeypatch.setattr(OC, "_post", offline)
    assert OC.get_attr_values(1, 2, 10096) == got
    assert OC.get_attr_values(1, 2, 10096, "颜色55") == [tail]


def test_color_query_single_chinese_char(monkeypatch):
    """颜色搜索放宽到单个中文字，按中文命中。"""
    monkeypatch.setattr(OC, "_post", _paged_post(RU_COLORS, ZH_COLORS, 3))
    assert OC.get_attr_values(1, 2, 10096, "黑") == [
        {"id": 2, "value": "чёрный", "value_cn": "黑色"}]


def test_color_query_russian_case_insensitive(monkeypatch):
    monkeypatch.setattr(OC, "_post", _paged_post(RU_COLORS, ZH_COLORS, 3))
    assert OC.get_attr_values(1, 2, 10096, "ЧЁР") == [
        {"id": 2, "value": "чёрный", "value_cn": "黑色"}]


def test_color_values_stop_when_page_stuck(monkeypatch):
    """分页停滞即失败，不把已读部分当整表使用或缓存。"""
    calls = []
    def fetch(path, body):
        calls.append((body["language"], body.get("last_value_id", 0)))
        return {"result": [{"id": 1, "value": "белый"}], "has_next": True}
    monkeypatch.setattr(OC, "_post", fetch)
    with pytest.raises(RuntimeError, match="分页"):
        OC.get_attr_values(1, 2, 10096)
    assert calls == [("RU", 0), ("RU", 1)]


def test_color_values_reject_incomplete_disk_cache_when_api_disabled(monkeypatch, tmp_path):
    """接口被禁(403)时不能把旧的使用过值种子冒充整表缓存。"""
    monkeypatch.setattr(OC, "CACHE", tmp_path)
    def disabled(path, body):
        raise RuntimeError("Ozon /v1/description-category/attribute/values -> 403")
    monkeypatch.setattr(OC, "_post", disabled)
    with pytest.raises(RuntimeError):
        OC.get_attr_values(1, 2, 10096)
    (tmp_path / "values_1_2_10096.json").write_text(json.dumps([
        {"id": 1, "value": "белый", "value_cn": "白色"},
        {"id": 2, "value": "черный", "value_cn": ""}], ensure_ascii=False),
        encoding="utf-8")
    with pytest.raises(RuntimeError):
        OC.get_attr_values(1, 2, 10096)
    values = [{"id": 1, "value": "белый", "value_cn": "白色"},
              {"id": 2, "value": "черный", "value_cn": ""}]
    monkeypatch.setattr(OC, "_post", lambda _, body: {
        "result": [{"id": v["id"], "value": v["value" if body["language"] == "RU" else "value_cn"]}
                   for v in values], "has_next": False})
    assert OC.get_attr_values(1, 2, 10096) == values
    monkeypatch.setattr(OC, "_post", disabled)
    assert OC.get_attr_values(1, 2, 10096, "白") == values[:1]


@pytest.fixture
def verified_color_snapshot():
    names = {
        61571: ("белый", "白色"), 61574: ("черный", "黑色"),
        61606: ("шоколадный", "巧克力色"), 971039569: ("черный матовый", "哑光黑色"),
    }
    values = []
    for color_id in sorted(OC._VERIFIED_COLOR_IDS[17039623, 91617]):
        ru, zh = names.get(color_id, (f"цвет-{color_id}", f"颜色{color_id}"))
        values.append({"id": color_id, "value": ru, "value_cn": zh})
    return {"version": 1, "complete": True, "count": len(values), "values": values}


def test_verified_color_dictionary_rejects_truncation(monkeypatch, tmp_path, verified_color_snapshot):
    """目标类目的快照缺项时，不能用自报条数或 complete 标志放行。"""
    path = tmp_path / "values_17039623_91617_10096.json"
    snapshot = verified_color_snapshot

    def disabled(*args):
        raise RuntimeError("403 Api access disabled")

    monkeypatch.setattr(OC, "_post", disabled)
    for incomplete in (snapshot["values"][:2], snapshot["values"][:-1] + [
        {"id": 609, "value": "placeholder", "value_cn": "placeholder"}
    ]):
        path.write_text(json.dumps({**snapshot, "count": len(incomplete), "values": incomplete}),
                        encoding="utf-8")
        with pytest.raises(RuntimeError, match="403"):
            OC.get_attr_values(17039623, 91617, 10096)
    path.write_text(json.dumps(snapshot), encoding="utf-8")
    assert OC.get_attr_values(17039623, 91617, 10096, "巧克力") == [
        {"id": 61606, "value": "шоколадный", "value_cn": "巧克力色"}]
    with pytest.raises(RuntimeError, match="403"):
        OC.get_attr_values(17039627, 94981, 10096)


def test_verified_color_dictionary_keeps_new_colors_offline(monkeypatch, verified_color_snapshot):
    colors = verified_color_snapshot["values"] + [
        {"id": 9999999999, "value": "фиолетовый", "value_cn": "紫色"}]
    ru = [{"id": v["id"], "value": v["value"]} for v in colors]
    zh = [{"id": v["id"], "value": v["value_cn"]} for v in colors]
    monkeypatch.setattr(OC, "_post", _paged_post(ru, zh, 200))
    assert OC.get_attr_values(17039623, 91617, 10096) == colors

    def offline(*args):
        pytest.fail("已核验类目的完整字典也应保存到本地")

    monkeypatch.setattr(OC, "_post", offline)
    assert OC.get_attr_values(17039623, 91617, 10096, "紫色") == colors[-1:]
