#!/usr/bin/env python3
"""Ozon/1688 规格的确定性归一化契约。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import spec_normalization as SN


def test_normalizes_known_color_and_dimension_units():
    ozon = SN.normalize_specs({"颜色": "Черный", "尺寸": "20 см x 50 см"})
    supplier = SN.normalize_specs({"颜色": "黑色", "尺寸": "20cm×50cm"})

    assert ozon == supplier == {"颜色": "黑色", "尺寸": "20cm×50cm"}


def test_normalizes_common_russian_color_spellings():
    assert SN.normalize_specs({"颜色": "Чёрный"}) == {"颜色": "黑色"}
    assert SN.normalize_specs({"颜色": "черные"}) == {"颜色": "黑色"}
    assert SN.normalize_specs({"颜色": "серая"}) == {"颜色": "灰色"}
    assert SN.normalize_specs({"颜色": "белые"}) == {"颜色": "白色"}


def test_normalizes_quantity_from_seerfar_and_supplier_pack_text():
    assert SN.normalize_specs({"Единиц в одном товаре": "2"}) == {"数量": "2"}
    assert SN.normalize_specs({"单位一种商品": 2}) == {"数量": "2"}
    assert SN.normalize_specs({"销售规格": "2个装"}) == {"数量": "2"}
    assert SN.normalize_specs({"销售规格": "单只装"}) == {"数量": "1"}


def test_unknown_values_are_not_translated_or_guessed():
    assert SN.normalize_specs({"未知属性": "  Нечто  "}) == {"未知属性": "нечто"}


def test_conflicting_normalized_keys_are_rejected():
    assert SN.normalize_specs({"Цвет": "Черный", "颜色": "红色"}) is None
