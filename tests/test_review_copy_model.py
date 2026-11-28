"""图审页文案模型（suggest_listing_copy）：标签规范化、看图简介真实像素与边界校验、
失败不造假不泄漏、llm_spec 标签同次请求集成。全部用例拦截 urllib.request.urlopen，
零真实 HTTP、零实调模型。"""
import base64
import io
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent.parent))
import content_agent as CA

SUPPLIER = "外贸爆款感应皂液器自动泡沫洗手机 300ml"
CATEGORY = "Дом и сад/Дозаторы для мыла"
TITLE = "Дозатор для жидкого мыла"
INTRO = "Автоматический дозатор пены для кухни и ванной, 300 мл"


class Resp:
    def __init__(self, content):
        self._content = content

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return json.dumps({"choices": [{"message": {"content": self._content}}]}).encode()


def _intercept(monkeypatch, reply, fail=None):
    """拦截全部出站 HTTP：记录请求 payload，按 reply 回放模型输出。"""
    calls = []

    def fake_urlopen(req, timeout=None):
        calls.append({"url": req.full_url, "payload": json.loads(req.data)})
        if fail:
            raise fail
        return Resp(reply)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    return calls


def _png(path, size):
    Image.new("RGB", size, (200, 30, 30)).save(path, "PNG")
    return path


GOOD_DESC = ("Дозатор для жидкого мыла с автоматическим датчиком.\n"
             "- Объём 300 мл для кухни и ванной\n"
             "- Простая заправка баллона\n"
             "- Легко чистить")


# ---- 标签规范化 ----


def test_tags_single_call_sends_context(monkeypatch):
    reply = json.dumps({"hashtags_ru": ["#Для Кухни", "дозатор для мыла", "для_ванной",
                                        "хит", "для ванной", "для_дома", "sale2026", "300мл"]},
                       ensure_ascii=False)
    calls = _intercept(monkeypatch, reply)
    tags = CA.suggest_listing_copy("tags", category=CATEGORY, title=TITLE,
                                   introduction=INTRO, supplier_title=SUPPLIER)
    assert tags == ["#для_кухни", "#дозатор_для_мыла", "#для_ванной", "#для_дома"]
    assert len(calls) == 1
    assert calls[0]["url"].endswith("/chat/completions")
    assert calls[0]["payload"]["model"] == "qwen3.8-flash"
    assert calls[0]["payload"]["enable_thinking"] is False
    assert calls[0]["payload"]["response_format"] == {"type": "json_object"}
    user = calls[0]["payload"]["messages"][1]["content"]
    assert CATEGORY in user and TITLE in user and INTRO in user and SUPPLIER in user

@pytest.mark.parametrize('bad', [["хит", "скидка", "ozon"], "пена"])
def test_tags_insufficient_valid_raises_no_leak(monkeypatch, bad):
    _intercept(monkeypatch, json.dumps({"hashtags_ru": bad}))
    with pytest.raises(RuntimeError) as ei:
        CA.suggest_listing_copy("tags", category=CATEGORY, title=TITLE,
                                introduction=INTRO, supplier_title=SUPPLIER)
    assert SUPPLIER not in str(ei.value) and "хит" not in str(ei.value)


def test_tags_http_failure_wrapped_no_echo(monkeypatch):
    _intercept(monkeypatch, "", fail=urllib.error.URLError("upstream body leak"))
    with pytest.raises(RuntimeError) as ei:
        CA.suggest_listing_copy("tags", category=CATEGORY, title=TITLE,
                                introduction=INTRO, supplier_title=SUPPLIER)
    assert "upstream body leak" not in str(ei.value)


# ---- 看图简介 ----

def test_description_requires_image():
    with pytest.raises(ValueError):
        CA.suggest_listing_copy("description", category=CATEGORY, title=TITLE,
                                introduction=INTRO, supplier_title=SUPPLIER)


def test_description_missing_image_file(tmp_path):
    with pytest.raises(ValueError):
        CA.suggest_listing_copy("description", category=CATEGORY, title=TITLE,
                                introduction=INTRO, supplier_title=SUPPLIER,
                                image=tmp_path / "nope.jpg")


def test_description_real_pixels_and_context(monkeypatch, tmp_path):
    img_path = _png(tmp_path / "prod.png", (2048, 512))
    calls = _intercept(monkeypatch, GOOD_DESC)
    desc = CA.suggest_listing_copy("description", category=CATEGORY, title=TITLE,
                                   introduction=INTRO, supplier_title=SUPPLIER,
                                   image=img_path)
    assert desc == GOOD_DESC.replace("\n-", "\n\n-", 1) and len(desc) <= 1000
    assert len(calls) == 1
    payload = calls[0]["payload"]
    assert payload["model"] == "qwen3-vl-plus"
    content = payload["messages"][0]["content"]
    assert content[0]["type"] == "image_url"
    url = content[0]["image_url"]["url"]
    assert url.startswith("data:image/jpeg;base64,")
    opened = Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1])))
    assert opened.format == "JPEG" and max(opened.size) <= 1024
    assert opened.size == (1024, 256)  # 2048x512 等比缩到最长边 1024
    text = content[1]["text"]
    assert CATEGORY in text and INTRO in text and SUPPLIER in text


@pytest.mark.parametrize("bad,why", [
    ("自动感应皂液器，出泡沫细腻。\n- 适合厨房\n- 易清洗", "中文输出"),
    ("Дозатор пены.\n- Для кухни\n- Хит продаж в 2025 году", "营销词+编造年份"),
    ("Только список без абзаца.\n", "无要点列表"),
    ("Дозатор.\n- Один пункт", "要点不足"),
    ("Дозатор.\n- Easy to use\n- Great product", "非俄语要点"),
    ("слово " * 250, "超长"),
])
def test_description_rejects_bad_output(monkeypatch, tmp_path, bad, why):
    img_path = _png(tmp_path / "prod.png", (64, 64))
    _intercept(monkeypatch, bad)
    with pytest.raises(RuntimeError) as ei:
        CA.suggest_listing_copy("description", category=CATEGORY, title=TITLE,
                                introduction=INTRO, supplier_title=SUPPLIER,
                                image=img_path)
    assert SUPPLIER not in str(ei.value), why


def test_description_fabricated_number_rejected(monkeypatch, tmp_path):
    img_path = _png(tmp_path / "prod.png", (64, 64))
    body = "Дозатор для мыла.\n- Объём 500 мл\n- Для кухни\n- Легко чистить"
    _intercept(monkeypatch, body)  # 文料只有 300，500 属编造
    with pytest.raises(RuntimeError):
        CA.suggest_listing_copy("description", category=CATEGORY, title=TITLE,
                                introduction=INTRO, supplier_title=SUPPLIER,
                                image=img_path)


def test_description_http_failure_no_fake_copy(monkeypatch, tmp_path):
    img_path = _png(tmp_path / "prod.png", (64, 64))
    _intercept(monkeypatch, "", fail=urllib.error.URLError("boom"))
    with pytest.raises(RuntimeError):
        CA.suggest_listing_copy("description", category=CATEGORY, title=TITLE,
                                introduction=INTRO, supplier_title=SUPPLIER,
                                image=img_path)


def test_unknown_kind_rejected():
    with pytest.raises(ValueError):
        CA.suggest_listing_copy("banner", category=CATEGORY, title=TITLE,
                                introduction=INTRO, supplier_title=SUPPLIER)


# ---- llm_spec 标签集成（同次请求，不额外多打一次模型） ----

CAT = {"categoryId": "x", "pathRu": CATEGORY}


def _canned(**over):
    spec = {"analysis": {"positioning": "p", "selling_points": ["s"], "scenarios": ["c"],
                         "main_color": "#112233", "accent_color": "#445566"},
            "ozon_title": TITLE, "description_ru": "описание", "slots": []}
    spec.update(over)
    return spec


def test_llm_spec_hashtags_same_single_call(monkeypatch):
    calls = _intercept(monkeypatch, json.dumps(
        _canned(hashtags_ru=["#Для Кухни", "для мыла", "для кухни", "хит", "для ванной"]),
        ensure_ascii=False))
    spec = CA.llm_spec("дозатор", SUPPLIER, CAT)
    assert spec["hashtags_ru"] == ["#для_кухни", "#для_мыла", "#для_ванной"]
    assert len(calls) == 1  # 标签由同次响应带出，不额外多发模型请求


def test_llm_spec_without_hashtags_backward_compatible(monkeypatch):
    _intercept(monkeypatch, json.dumps(_canned(), ensure_ascii=False))
    spec = CA.llm_spec("дозатор", SUPPLIER, CAT)
    assert "hashtags_ru" not in spec
    assert spec["ozon_title"] == TITLE


def test_llm_spec_garbage_hashtags_removed(monkeypatch):
    _intercept(monkeypatch, json.dumps(
        _canned(hashtags_ru=["для мыла", "хит", ""]), ensure_ascii=False))
    spec = CA.llm_spec("дозатор", SUPPLIER, CAT)
    assert "hashtags_ru" not in spec


def test_rich_copy_uses_flash_and_only_product_text(monkeypatch):
    sections = [{"title": "Для кухни", "paragraphs": ["Дозатор для мыла, объём 300 мл."]},
                {"title": "Для ванной", "paragraphs": ["Автоматический дозатор пены."]}]
    calls = _intercept(monkeypatch, json.dumps({"sections": sections}))
    result = CA.suggest_listing_copy("rich_content", category=CATEGORY, title=TITLE,
                                    introduction=INTRO, supplier_title=SUPPLIER)
    assert result == sections
    payload = calls[0]["payload"]
    assert payload["model"] == "qwen3.8-flash" and payload["enable_thinking"] is False
    user = json.loads(payload["messages"][1]["content"])
    assert user["introduction"] == INTRO and user["category_path_ru"] == CATEGORY


@pytest.mark.parametrize("reply", [
    {"sections": []},
    {"sections": [{"title": "Для дома", "paragraphs": ["Объём 500 мл"]}] * 2},
    {"sections": [{"title": "Для дома", "paragraphs": "Не список"}] * 2},
])
def test_rich_copy_rejects_invalid_or_invented_information(monkeypatch, reply):
    _intercept(monkeypatch, json.dumps(reply))
    with pytest.raises(RuntimeError, match="富内容生成失败"):
        CA.suggest_listing_copy("rich_content", category=CATEGORY, title=TITLE,
                                introduction=INTRO, supplier_title=SUPPLIER)
