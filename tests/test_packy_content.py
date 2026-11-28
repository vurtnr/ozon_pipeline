"""packy-v1 内容契约：分析链结构、禁词、数字溯源、机械填充（品类词/徽章）。"""
import json
import urllib.request

import pytest

import content_agent as CA

SOURCES = ["感应皂液器 300ml 自动泡沫洗手机", "Дом и сад/Дозаторы", "дозатор",
           "Вес: 300 г; Размеры: 120x80x200 мм"]


def _spec(**over):
    base = {
        "_meta": {"prompt_version": "packy-v1", "title1688": SOURCES[0],
                  "query": "дозатор", "seerfar_specs": SOURCES[3]},
        "analysis": {"positioning": "浴室便利定位", "selling_points": ["自动感应"],
                     "scenarios": ["浴室"], "main_color": "#1A2B3C",
                     "accent_color": "#FF6B00"},
        "ozon_title": "Дозатор для мыла автоматический",
        "description_ru": "Удобный дозатор. Быстрая установка.",
        "slots": [
            {"slot": "slot1", "category_word_ru": "ДОЗАТОР",
             "usage_phrase_ru": "Для ванной и кухни", "scene_en": "modern bathroom",
             "cards": [{"title_ru": "Автоподача", "sub_ru": "Без касаний",
                        "icon_en": "sensor"},
                       {"title_ru": "Экономия", "sub_ru": "Меньше расхода",
                        "icon_en": "drop"}],
             "badge": {"label_ru": "Вес", "value": "300 г"}, "icon_strip": []},
        ] + [
            {"slot": f"slot{i}", "direction_type": t, "direction_cn": f"方向{i}",
             "scene_en": "scene", "title_ru": "Преимущество",
             **({"cards": [{"icon_en": "drop", "title_ru": "Коротко"}]}
                if t == "scene" else {"bullets_ru": ["Коротко и ясно"]}),
             "pose_override": False}
            for i, t in zip(range(2, 10),
                            ["scene"] * 4 + ["detail", "angle", "compare", "structure"])
        ],
    }
    base.update(over)
    return base


def test_valid_spec_passes():
    assert CA.validate(_spec(), SOURCES) == []


@pytest.mark.parametrize("text,field", [
    ("Топ дозатор", "ozon_title"),
    ("Дозатор №1", "ozon_title"),
    ("Пишите в WhatsApp", "description_ru"),
    ("Продано 100 штук", "description_ru"),
    ("Лучший дозатор", "description_ru"),
])
def test_banned_words(text, field):
    problems = CA.validate(_spec(**{field: text}), SOURCES)
    assert any("禁忌词" in p for p in problems)


def test_badge_number_must_be_traceable():
    spec = _spec()
    spec["slots"][0]["badge"] = {"label_ru": "Объем", "value": "500 мл"}
    problems = CA.validate(spec, SOURCES)
    assert any("数字无出处" in p for p in problems)


def test_direction_number_must_be_traceable():
    spec = _spec()
    spec["slots"][5]["bullets_ru"] = ["Работает 999 часов"]  # slot6=detail
    problems = CA.validate(spec, SOURCES)
    assert any("数字无出处" in p for p in problems)


def test_requires_eight_directions():
    spec = _spec()
    spec["slots"] = spec["slots"][:8]  # slot1..slot8，缺 slot9
    problems = CA.validate(spec, SOURCES)
    assert any("slot9" in p for p in problems)


@pytest.mark.parametrize("n", [1, 5])
def test_main_cards_two_to_four(n):
    spec = _spec()
    spec["slots"][0]["cards"] = spec["slots"][0]["cards"][:1] * n
    problems = CA.validate(spec, SOURCES)
    assert any("卖点卡片" in p for p in problems)


def test_colors_must_be_hex():
    spec = _spec()
    spec["analysis"]["main_color"] = "blue"
    problems = CA.validate(spec, SOURCES)
    assert any("main_color" in p or "颜色" in p for p in problems)


def test_description_length_cap():
    problems = CA.validate(_spec(description_ru="слово " * 200), SOURCES)
    assert any("过长" in p for p in problems)


CAT = {"categoryId": "x", "pathRu": "Дом и сад/Аксессуары/Дозаторы"}


def test_apply_mechanical_fills_category_word_and_badge():
    spec = _spec()
    del spec["slots"][0]["category_word_ru"]
    del spec["slots"][0]["badge"]
    CA.apply_mechanical(spec, CAT, {"weight": 300})
    s1 = spec["slots"][0]
    assert s1["category_word_ru"] == "ДОЗАТОРЫ"  # 官方类目末级名大写，不经 LLM
    assert s1["badge"] == {"label_ru": "Вес", "value": "300 г"}
    assert spec["_meta"]["seerfar_specs"] == "Вес: 300 г"


def test_apply_mechanical_dimension_fallback():
    spec = _spec()
    CA.apply_mechanical(spec, CAT, {"dimension": "120x80x200"})
    assert spec["slots"][0]["badge"]["value"] == "120x80x200 мм"


def test_apply_mechanical_no_data_omits_badge():
    spec = _spec()
    CA.apply_mechanical(spec, CAT, {})
    assert spec["slots"][0]["badge"] is None


def test_llm_spec_single_call_structured(monkeypatch):
    captured = {}
    canned = _spec()

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"choices": [{"message": {
                "content": json.dumps(canned, ensure_ascii=False)}}]}).encode()

    def fake_urlopen(req, timeout=None):
        captured["url"] = req.full_url
        captured["payload"] = json.loads(req.data)
        return Resp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    out = CA.llm_spec("дозатор", SOURCES[0], CAT, seerfar={"weight": 300})
    assert out["analysis"]["positioning"]
    assert captured["payload"]["model"] == "qwen-plus"
    assert captured["payload"]["response_format"] == {"type": "json_object"}
    sys_prompt = captured["payload"]["messages"][0]["content"]
    for stage in ("定位", "卖点", "场景", "方向"):
        assert stage in sys_prompt
    assert len(captured["payload"]["messages"]) == 2  # 一次调用，非四步串行
