"""qwen-v2 契约：动态构成/尺寸机械喂料/中文专用模板/竞品参考图/negative_prompt。"""
import json
import urllib.request
from pathlib import Path

import pytest
from PIL import Image

import content_agent as CA
import image_worker as IW

SOURCES = ["感应皂液器 300ml 自动泡沫洗手机", "Дом и сад/Дозаторы", "дозатор",
           "Вес: 300 г; Размеры: 120x80x200 мм"]
CAT = {"categoryId": "x", "pathRu": "Дом и сад/Аксессуары/Дозаторы"}


@pytest.mark.parametrize("text,expect", [
    ("220×120×90", [220, 120, 90]),
    ("220x120x90 мм", [220, 120, 90]),
    ("22x12x9cm", [220, 120, 90]),
    ("120x80", [120, 80]),
    ("36-60cm", None),
    ("36-60x25cm", None),
    ("", None),
    ("abc", None),
])
def test_parse_dims(text, expect):
    assert CA.parse_dims(text) == expect


def _dir(i, t, **kw):
    d = {"slot": f"slot{i}", "direction_type": t, "direction_cn": f"方向{i}",
         "scene_en": "scene", "title_ru": "Преимущество", "pose_override": False}
    if t == "scene":
        d["cards"] = [{"icon_en": "steam", "title_ru": "Быстро"}]
    else:
        d["bullets_ru"] = ["Коротко"]
    d.update(kw)
    return d


def _spec(n_scene=4, with_size=True):
    types = (["scene"] * n_scene + ["detail", "angle", "compare", "structure"])
    n = 7 if with_size else 8
    slots = [
        {"slot": "slot1", "category_word_ru": "ДОЗАТОР",
         "usage_phrase_ru": "Для ванной", "scene_en": "bathroom",
         "cards": [{"title_ru": "Автоподача", "sub_ru": "Без касаний",
                    "icon_en": "sensor"},
                   {"title_ru": "Экономия", "sub_ru": "Меньше", "icon_en": "drop"}],
         "badge": {"label_ru": "Вес", "value": "300 г"}, "icon_strip": []},
    ] + [_dir(i + 2, t) for i, t in enumerate(types[:n])]
    if with_size:
        slots.append({"slot": "slot9", "direction_type": "size",
                      "dims_mm": [120, 80, 200], "dim_source": "seerfar"})
    return {"_meta": {"prompt_version": "packy-v1"},
            "analysis": {"positioning": "p", "selling_points": ["s"],
                         "scenarios": ["c"], "main_color": "#1A2B3C",
                         "accent_color": "#FF6B00"},
            "ozon_title": "Дозатор для мыла", "description_ru": "Удобный дозатор.",
            "slots": slots}


def test_valid_dynamic_spec_passes():
    assert CA.validate(_spec(), SOURCES) == []


def test_no_size_slot_eight_directions_passes():
    assert CA.validate(_spec(with_size=False), SOURCES) == []


def test_scene_floor_three():
    problems = CA.validate(_spec(n_scene=2), SOURCES)
    assert any("场景" in p and "3" in p for p in problems)


def test_spec_type_retired():
    spec = _spec()
    spec["slots"][1]["direction_type"] = "spec"
    assert any("direction_type" in p for p in CA.validate(spec, SOURCES))


def test_llm_cannot_emit_size():
    spec = _spec(with_size=False)
    spec["slots"][1]["direction_type"] = "size"
    assert any("机械" in p for p in CA.validate(spec, SOURCES))


def test_scene_cards_one_to_two():
    spec = _spec()
    spec["slots"][1]["cards"] = [{"icon_en": "x", "title_ru": "Раз"}] * 3
    assert any("图标卡" in p for p in CA.validate(spec, SOURCES))


def test_ensure_intro_fallback(monkeypatch):
    import sourcing_agent as SA
    monkeypatch.setattr(SA, "vl_describe",
                        lambda img, tmp: {"ok": True, "description": "涡轮风扇，吹水除尘"})
    assert CA.ensure_intro("", "https://x/y.jpg") == "涡轮风扇，吹水除尘"
    assert CA.ensure_intro("已有", "https://x/y.jpg") == "已有"
    assert CA.ensure_intro("", "") == ""


def test_icon_number_traceable():
    spec = _spec()
    spec["slots"][0]["cards"][0]["icon_en"] = "stopwatch 30 seconds"
    assert any("数字无出处" in p for p in CA.validate(spec, SOURCES))


def test_number_substring_not_traceable():
    spec = _spec(with_size=False)
    spec["slots"][5]["bullets_ru"] = ["Работает 30 часов"]  # 30 不得借 300ml 子串
    assert any("数字无出处" in p for p in CA.validate(spec, SOURCES))


def test_size_numbers_traceable():
    spec = _spec()
    spec["slots"][-1]["dims_mm"] = [999, 80, 200]
    assert any("数字无出处" in p for p in CA.validate(spec, SOURCES))


def test_apply_mechanical_adds_size_slot():
    spec = _spec(with_size=False)
    spec["slots"] = spec["slots"][:8]  # 7 方向，留 slot9 给尺寸
    CA.apply_mechanical(spec, CAT, {"dimension": "120x80x200"},
                        dims=[120, 80, 200])
    s9 = next(s for s in spec["slots"] if s["slot"] == "slot9")
    assert s9["direction_type"] == "size" and s9["dims_mm"] == [120, 80, 200]


def test_apply_mechanical_no_dims_no_size_slot():
    spec = _spec(with_size=False)
    CA.apply_mechanical(spec, CAT, {})
    assert not any(s.get("direction_type") == "size" for s in spec["slots"])


def test_llm_spec_feeds_source_evidence(monkeypatch):
    captured = {}

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"choices": [{"message": {
                "content": json.dumps(_spec(), ensure_ascii=False)}}]}).encode()

    def fake_urlopen(req, timeout=None):
        captured["payload"] = json.loads(req.data)
        return Resp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    CA.llm_spec("дозатор", SOURCES[0], CAT, intro_cn="挂烫机，蒸汽功能")
    user = json.loads(captured["payload"]["messages"][1]["content"])
    assert user["intro_cn"] == "挂烫机，蒸汽功能"
    sys_prompt = captured["payload"]["messages"][0]["content"]
    assert "功能" in sys_prompt and "场景" in sys_prompt


ANALYSIS = {"main_color": "#1A2B3C", "accent_color": "#FF6B00"}


def test_scene_template_chinese_physics():
    p = IW.build_direction_prompt(_dir(2, "scene"), ANALYSIS)
    for token in ("接触阴影", "外形", "图标", "Преимущество", "Быстро", "#FF6B00",
                  "产品本体保持参考图原色"):
        assert token in p
    assert "never rotate" not in p
    assert "{{" not in p


def test_size_template_labels_once_no_russian_words():
    s = {"slot": "slot9", "direction_type": "size", "dims_mm": [220, 120, 90]}
    p = IW.build_direction_prompt(s, ANALYSIS)
    for label in ("220 мм", "120 мм", "90 мм"):
        assert p.count(label) == 1
    assert "标注线" in p and "实体比例尺" in p
    assert "产品本体保持参考图原色" in p
    assert "Ширина" not in p and "Высота" not in p
    assert "{{" not in p


def test_other_type_clauses():
    assert "微距" in IW.build_direction_prompt(_dir(2, "detail"), ANALYSIS)
    assert "视角" in IW.build_direction_prompt(_dir(2, "angle"), ANALYSIS)
    assert "无品牌" in IW.build_direction_prompt(_dir(2, "compare"), ANALYSIS)


def test_legacy_direction_keeps_english_lock():
    s = {"slot": "slot2", "direction_cn": "方向", "scene_en": "scene",
         "title_ru": "Преимущество", "bullets_ru": ["Коротко"]}
    assert "never rotate" in IW.build_direction_prompt(s)


def test_qwen_negative_prompt(monkeypatch, tmp_path):
    monkeypatch.setattr(IW, "BACKEND", "qwen")
    monkeypatch.setenv("BAILIAN_BASE_URL", "https://bailian.example/compatible-mode/v1")
    calls = []

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"data": [{"b64_json": ""}]}).encode()

    def fake_urlopen(req, timeout=None):
        calls.append(json.loads(req.data))
        return Resp()

    monkeypatch.setattr(IW.urllib.request, "urlopen", fake_urlopen)
    src = tmp_path / "ref.jpg"
    src.write_bytes(b"x")
    IW.call_api("p", str(src), tmp_path / "out.png")
    assert calls[0]["negative_prompt"]
    assert len(calls[0]["negative_prompt"]) <= 500


def test_large_ozon_variant():
    assert IW._large_ozon("https://ir.ozone.ru/s3/multimedia-1-v/wc300/x.jpg") == \
        "https://ir.ozone.ru/s3/multimedia-1-v/wc1000/x.jpg"
    assert IW._large_ozon("https://example.com/a.jpg") == "https://example.com/a.jpg"


def test_generate_slots_competitor_reference(tmp_path, monkeypatch):
    spec = _spec()
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps(spec, ensure_ascii=False))
    seen = {}

    def fake_api(prompt, source, out):
        seen[out.name] = source
        out.write_bytes(b"x")
        return {"cost_usd": 0.033}

    monkeypatch.setattr(IW, "call_api", fake_api)
    comp = "https://ir.ozone.ru/s3/multimedia-1-v/wc300/x.jpg"
    IW.generate_slots(str(spec_path), "1688.jpg", tmp_path / "gen",
                      competitor_image=comp)
    assert seen["slot1.png"] == "1688.jpg"
    assert seen["slot2.png"] == comp.replace("/wc300/", "/wc1000/")
    assert seen["slot9.png"] == comp.replace("/wc300/", "/wc1000/")


def test_verified_reference_is_shared_by_every_slot_and_regeneration(tmp_path, monkeypatch):
    monkeypatch.setattr(IW, 'ROOT', tmp_path)
    ref = tmp_path / 'data/gen/source-references/sku.jpg'
    ref.parent.mkdir(parents=True)
    Image.new('RGB', (64, 64), 'white').save(ref)
    spec = _spec()
    spec['_meta']['production_subject_reference'] = str(ref.relative_to(tmp_path))
    spec_path = tmp_path / 'spec.json'
    spec_path.write_text(json.dumps(spec, ensure_ascii=False))
    refs = {}

    def generate(_, source, out):
        refs[out.stem] = Path(source)
        return {'cost_usd': 0}

    monkeypatch.setattr(IW, 'call_api', generate)
    comp = 'https://ir.ozone.ru/s3/multimedia-1-v/wc300/other-product.jpg'
    records = IW.generate_slots(str(spec_path), 'old-supplier.jpg', tmp_path / 'gen', competitor_image=comp)
    assert len(records) == 9 and all(record['ok'] for record in records)
    assert set(refs.values()) == {ref}
    refs.clear()
    IW.generate_slots(str(spec_path), '', tmp_path / 'gen', only={'slot2'}, competitor_image=comp)
    assert refs == {'slot2': ref}


def test_authorized_photo_becomes_primary_without_a_model_call(tmp_path, monkeypatch):
    monkeypatch.setattr(IW, 'ROOT', tmp_path)
    ref = tmp_path / 'data/gen/source-references/sku.jpg'
    ref.parent.mkdir(parents=True)
    Image.new('RGB', (160, 80), (32, 96, 160)).save(ref)
    spec = {'_meta': {'prompt_version': IW.SIX_IMAGE_VERSION, 'primary_from_photo': True,
                      'production_subject_reference': str(ref.relative_to(tmp_path))},
            'slots': [{'slot': 'slot1'}]}
    spec_path = tmp_path / 'spec.json'
    spec_path.write_text(json.dumps(spec))
    monkeypatch.setattr(IW, 'call_api', lambda *_: pytest.fail('实物主图不能发给生图模型'))

    assert IW.generate_slots(str(spec_path), '', tmp_path / 'gen', only={'slot1'})[0]['ok']
    with Image.open(tmp_path / 'gen/slot1.png') as photo, Image.open(ref) as original:
        assert photo.size == (1536, 2048)
        assert photo.getpixel((768, 1024)) == original.getpixel((80, 40))
        assert photo.getpixel((0, 0)) == (255, 255, 255)


@pytest.mark.parametrize("dimension", ["120x80x200", ""])
def test_new_content_and_image_worker_generate_six_image_layout(tmp_path, monkeypatch, dimension):
    response = _spec(with_size=False)
    response["slots"] = response["slots"][:5]
    for i, scene in enumerate(response["slots"][1:], 3):
        scene["slot"] = f"slot{i}"
        scene["scene_en"] = f"Documented use case {chr(62 + i)}"
    category_id = CA.LEAVES[0]["categoryId"]
    spec_path = tmp_path / "spec.json"
    competitor = "https://ir.ozone.ru/wc300/fixture.jpg"
    monkeypatch.setattr(CA, "_bailian_chat", lambda payload: json.dumps(response))
    monkeypatch.setattr(CA.sys, "argv", ["content_agent.py", "--query", "дозатор",
        "--title1688", SOURCES[0], "--category-id", category_id, "--out", str(spec_path),
        "--intro-cn", "感应皂液器", "--competitor-image", competitor,
        "--seerfar", json.dumps({"dimension": dimension})])
    CA.main()
    assert json.loads(spec_path.read_text(encoding="utf-8"))["_meta"]["validation"] == "pass"

    calls = {}
    def fake_api(prompt, reference, out_path):
        calls[out_path.stem] = (prompt, reference)
        return {"cost_usd": 0}
    monkeypatch.setattr(IW, "call_api", fake_api)
    records = IW.generate_slots(str(spec_path), "supplier.jpg", tmp_path / "images")

    expected = ["slot1"] + (["slot2"] if dimension else []) + ["slot3", "slot4", "slot5", "slot6"]
    assert [r["slot"] for r in records if r["ok"]] == expected
    assert list(calls) == expected
    assert calls["slot1"][1] == "supplier.jpg"
    if dimension:
        assert "120 мм" in calls["slot2"][0]
    for name in expected[-4:]:
        prompt, ref = calls[name]
        assert ref == "https://ir.ozone.ru/wc1000/fixture.jpg"
        assert "操作动作" in prompt and "图标卡" in prompt
