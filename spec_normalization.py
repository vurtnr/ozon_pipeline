#!/usr/bin/env python3
"""Ozon 与 1688 规格的确定性归一化；未知词不翻译、不猜测。"""
import re

ATTRIBUTE_NAMES = {
    "цвет": "颜色", "color": "颜色", "颜色": "颜色",
    "размер": "尺寸", "size": "尺寸", "尺寸": "尺寸", "尺码": "尺寸",
    "модель": "型号", "model": "型号", "型号": "型号",
    "единиц в одном товаре": "数量", "单位一种商品": "数量",
    "每包数量": "数量", "数量": "数量", "quantity": "数量",
}
COLORS = {
    "черный": "黑色", "черная": "黑色", "черное": "黑色", "черные": "黑色",
    "black": "黑色", "黑色": "黑色",
    "белый": "白色", "белая": "白色", "белое": "白色", "белые": "白色",
    "white": "白色", "白色": "白色",
    "серый": "灰色", "серая": "灰色", "серое": "灰色", "серые": "灰色",
    "gray": "灰色", "grey": "灰色", "灰色": "灰色",
    "красный": "红色", "red": "红色", "红色": "红色",
    "синий": "蓝色", "blue": "蓝色", "蓝色": "蓝色",
    "голубой": "浅蓝色", "浅蓝色": "浅蓝色",
    "зеленый": "绿色", "green": "绿色", "绿色": "绿色",
    "желтый": "黄色", "yellow": "黄色", "黄色": "黄色",
    "оранжевый": "橙色", "orange": "橙色", "橙色": "橙色",
    "фиолетовый": "紫色", "purple": "紫色", "紫色": "紫色",
    "розовый": "粉色", "pink": "粉色", "粉色": "粉色",
    "коричневый": "棕色", "brown": "棕色", "棕色": "棕色",
    "серебристый": "银色", "silver": "银色", "银色": "银色",
    "золотой": "金色", "gold": "金色", "金色": "金色",
    "прозрачный": "透明", "transparent": "透明", "透明": "透明",
}
PACK_QUANTITY = re.compile(r"^(\d+)\s*(?:个|件|只|条|卷|片|шт\.?|pcs?)(?:装)?$", re.I)


def _pack_quantity(value: str):
    if value in {"单只装", "单个装", "一件装", "一个装"}:
        return "1"
    match = PACK_QUANTITY.fullmatch(value)
    return match.group(1) if match else None


def normalize_value(value) -> str:
    text = " ".join(str(value).strip().casefold().split()).replace("ё", "е")
    if text in COLORS:
        return COLORS[text]
    quantity = _pack_quantity(text)
    if quantity is not None:
        return quantity
    if re.fullmatch(r"\d+[.,]0+", text):
        text = re.split(r"[.,]", text)[0]
    text = re.sub(r"(?<=\d)\s*(?:мм|mm)\b", "mm", text)
    text = re.sub(r"(?<=\d)\s*(?:см|cm)\b", "cm", text)
    text = re.sub(r"(?<=\d)\s*(?:м|m)\b", "m", text)
    text = re.sub(r"(?<=\d)\s*[x×*х]\s*(?=\d)", "×", text)
    text = re.sub(r"\s+[x×*х]\s+", "×", text)
    return text


def normalize_specs(specs: dict):
    """返回归一化字典；同名属性归一化后冲突时返回 None。"""
    normalized = {}
    for key, value in specs.items():
        raw_key = str(key).strip().casefold()
        normalized_key = ATTRIBUTE_NAMES.get(raw_key, str(key).strip())
        normalized_value = normalize_value(value)
        if normalized_key == "销售规格":
            quantity = _pack_quantity(str(value).strip().casefold())
            if quantity is not None:
                normalized_key, normalized_value = "数量", quantity
        if normalized_key in normalized and normalized[normalized_key] != normalized_value:
            return None
        normalized[normalized_key] = normalized_value
    return normalized
