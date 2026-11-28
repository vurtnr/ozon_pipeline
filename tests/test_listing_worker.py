#!/usr/bin/env python3
"""listing_worker 组装 import payload 的纯函数测试（不调 Ozon/OSS）。"""
import sys
import json
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import listing_worker as LW

DEFS = [{"id": 8229, "is_required": True}, {"id": 4191}, {"id": 85, "dictionary_id": 3},
        {"id": 9048, "name": "型号", "is_required": True}]
SPEC = {"_meta": {"categoryId": "17000000_17028714_594158428"}}
EDITS = {
    "ozon_title": "Органайзер раздвижной",
    "description_ru": "Описание",
    "dimensions_cm": {"length": 35.0, "width": 25.0, "height": 6.0},
    "weight_g": 300.0,
    "attributes": [
        {"id": 9048, "complex_id": 0, "values": [{"value": "Модель X"}]},
    ],
    "pricing": {"price_cny": 31.54, "old_price_cny": 63.09},
}
IMAGES = ["https://oss.example/slot1.png", "https://oss.example/slot2.png"]
OFFER = "OZP1-000000000042"


def test_build_item_core_fields():
    item = LW.build_item(OFFER, DEFS, SPEC, EDITS, IMAGES)
    assert item["offer_id"] == OFFER
    assert item["name"] == "Органайзер раздвижной"
    assert "description" not in item
    assert item["attributes"] == [*EDITS["attributes"],
                                  {"id": 4191, "complex_id": 0, "values": [{"value": "Описание"}]}]
    assert item["description_category_id"] == 17028714
    assert item["type_id"] == 594158428
    assert item["currency_code"] == "CNY"
    assert item["vat"] == "0"
    assert item["price"] == "31.54"
    assert item["old_price"] == "63.09"


def test_dimensions_cm_to_mm_and_weight():
    item = LW.build_item(OFFER, DEFS, SPEC, EDITS, IMAGES)
    assert item["depth"] == 350 and item["width"] == 250 and item["height"] == 60
    assert item["dimension_unit"] == "mm"
    assert item["weight"] == 300 and item["weight_unit"] == "g"


def test_required_brand_never_invented():
    defs = [{**a, "is_required": True, "name": "品牌"} if a["id"] == 85 else a for a in DEFS]
    with pytest.raises(ValueError, match="品牌"):
        LW.build_item(OFFER, defs, SPEC, EDITS, IMAGES)


def test_existing_brand_not_overwritten():
    edits = {**EDITS, "attributes": EDITS["attributes"] + [
        {"id": 85, "complex_id": 0,
         "values": [{"dictionary_value_id": 5058867, "value": "LEGO"}]}]}
    item = LW.build_item(OFFER, DEFS, SPEC, edits, IMAGES)
    brands = [a for a in item["attributes"] if a["id"] == 85]
    assert len(brands) == 1
    assert brands[0]["values"][0]["value"] == "LEGO"


def test_first_image_is_primary():
    item = LW.build_item(OFFER, DEFS, SPEC, EDITS, IMAGES)
    assert item['primary_image'] == IMAGES[0]
    assert item['images'] == IMAGES[1:]


def test_missing_required_raises():
    with pytest.raises(ValueError):
        LW.build_item(OFFER, DEFS, SPEC, {**EDITS, "weight_g": None}, IMAGES)
    with pytest.raises(ValueError):
        LW.build_item(OFFER, DEFS, SPEC, EDITS, [])  # 无图不上架


@pytest.mark.parametrize("defs,description", [(DEFS, ""), ([a for a in DEFS if a["id"] != 4191], "本地文案")])
def test_no_stale_projected_attributes_or_strikethrough(defs, description):
    legacy = [{"id": i, "values": [{"value": "旧值"}]} for i in (8229, 4191)]
    edits = {**EDITS, "description_ru": description, "attributes": EDITS["attributes"] + legacy,
             "pricing": {"price_cny": 31.54}}
    item = LW.build_item(OFFER, defs, SPEC, edits, IMAGES)
    assert item["attributes"] == EDITS["attributes"]
    assert "old_price" not in item and "description" not in item


def test_rich_json_is_one_attribute_and_keeps_introduction():
    import rich_content as RC
    rich = RC.build([{"title": "Для дома", "paragraphs": ["Описание товара."]}], IMAGES)
    value = json.dumps(rich, ensure_ascii=False)
    defs = [*DEFS, {"id": 11254, "type": "String", "dictionary_id": 0}]
    edits = {**EDITS, "attributes": [*EDITS["attributes"],
             {"id": 11254, "complex_id": 0, "values": [{"value": value}]}]}
    item = LW.build_item(OFFER, defs, SPEC, edits, IMAGES)
    attrs = {a["id"]: a["values"] for a in item["attributes"]}
    assert attrs[11254] == [{"value": value}]
    assert attrs[4191] == [{"value": EDITS["description_ru"]}]
    assert json.loads(attrs[11254][0]["value"])["content"][0]["blocks"][0]["img"] == {
        "src": IMAGES[0], "srcMobile": IMAGES[0]}
    with pytest.raises(ValueError, match="类目"):
        LW.build_item(OFFER, DEFS, SPEC, edits, IMAGES)
    edits["attributes"][-1]["values"][0]["value"] = '{"version":"0.3","content":[]}'
    with pytest.raises(ValueError, match="富内容"):
        LW.build_item(OFFER, defs, SPEC, edits, IMAGES)
