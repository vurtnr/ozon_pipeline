"""packy gpt-image-2 edits 客户端契约：multipart/参数/双形态返回/重试/姿态锁/报告。"""
import base64
import io
import json
import runpy
import urllib.error

import pytest

import image_worker as IW

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


@pytest.fixture(autouse=True)
def _pin_packy(monkeypatch):
    """契约测试锁 packy 轨：.env 的 IMAGE_BACKEND 不得让套件随环境漂移。"""
    monkeypatch.setattr(IW, "BACKEND", "packy")
    monkeypatch.setattr(IW, "PRICE_PER_IMAGE", 0.5)
    monkeypatch.setattr(IW, "PACKY_IMAGE_API_KEY", "test-packy")
    monkeypatch.setattr(IW, "PACKY_BASE_URL", "https://packy.example")


class Resp:
    def __init__(self, body):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self._body


def _url_resp(url="https://cdn.example/x.png"):
    return Resp(json.dumps({"data": [{"url": url}]}).encode())


def _b64_resp():
    return Resp(json.dumps({"data": [{"b64_json": base64.b64encode(PNG).decode()}]}).encode())


@pytest.fixture
def src(tmp_path):
    p = tmp_path / "ref.jpg"
    p.write_bytes(PNG)
    return str(p)


def _capture(monkeypatch, responses):
    calls = []

    def fake_urlopen(req, timeout=None):
        req.timeout = timeout
        calls.append(req)
        r = responses[len(calls) - 1]
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(IW.urllib.request, "urlopen", fake_urlopen)
    return calls


def test_edits_multipart_payload(monkeypatch, src, tmp_path):
    calls = _capture(monkeypatch, [_url_resp(), Resp(PNG)])
    IW.call_api("prompt text", src, tmp_path / "out.png")
    req = calls[0]
    assert req.full_url.endswith("/v1/images/edits")
    assert req.get_header("Authorization").startswith("Bearer ")
    ctype = req.get_header("Content-type")
    assert ctype.startswith("multipart/form-data; boundary=")
    body = req.data
    for field in (b'name="model"', b"gpt-image-2", b'name="size"', b"1536x2048",
                  b'name="quality"', b"high", b'name="output_format"', b"png",
                  b'name="image"'):
        assert field in body
    assert b"input_fidelity" not in body
    assert b"negative_prompt" not in body
    assert req.timeout == 600
    assert (tmp_path / "out.png").read_bytes() == PNG


def test_seedream_json_payload(monkeypatch, src, tmp_path):
    monkeypatch.setattr(IW, "BACKEND", "seedream")
    monkeypatch.setattr(IW, "SEEDREAM_API_KEY", "test-seedream")
    monkeypatch.setattr(IW, "SEEDREAM_BASE_URL", "https://seedream.example/api/v3/images/generations")
    calls = _capture(monkeypatch, [_url_resp(), Resp(PNG)])
    IW.call_api("prompt text", src, tmp_path / "out.png")
    req = calls[0]
    assert req.full_url == IW.SEEDREAM_BASE_URL
    assert req.get_header("Content-type") == "application/json"
    body = json.loads(req.data)
    assert body["model"] == "doubao-seedream-5-0-pro-260628"
    assert body["size"] == "1536x2048"
    assert body["watermark"] is False
    assert body["response_format"] == "url"
    assert body["image"].startswith("data:image/jpeg;base64,")
    assert "n" not in body and "input_fidelity" not in body
    assert (tmp_path / "out.png").read_bytes() == PNG


def test_default_worker_uses_qwen_json_payload(monkeypatch, src, tmp_path):
    monkeypatch.delenv("IMAGE_BACKEND", raising=False)
    monkeypatch.setattr("config.BAILIAN_API_KEY", "test-bailian")
    monkeypatch.setattr("config.BAILIAN_BASE_URL", "https://bailian.example/compatible-mode/v1")
    monkeypatch.setattr("config.PACKY_IMAGE_API_KEY", "")
    worker = runpy.run_path(IW.__file__)
    calls = _capture(monkeypatch, [_url_resp(), Resp(PNG)])
    worker["call_api"]("prompt text", src, tmp_path / "out.png")
    req = calls[0]
    assert req.full_url == "https://bailian.example/compatible-mode/v1/images/generations"
    body = json.loads(req.data)
    assert body["model"] == "qwen-image-3.0"
    assert body["size"] == "1536x2048"
    assert body["prompt_extend"] is False
    assert body["image"].startswith("data:image/jpeg;base64,")
    assert body["negative_prompt"]  # qwen-v2 启用 negative_prompt（3.0 系列官方支持）
    assert (tmp_path / "out.png").read_bytes() == PNG


def test_qwen_uses_native_api_on_dashscope_host(monkeypatch, src, tmp_path):
    monkeypatch.setattr(IW, "BACKEND", "qwen")
    monkeypatch.setattr(IW, "BAILIAN_API_KEY", "test-bailian")
    monkeypatch.setattr(IW, "BAILIAN_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
    url = "https://cdn.example/x.png"
    native = {"output": {"choices": [{"message": {"content": [{"image": url}]}}]}}
    calls = _capture(monkeypatch, [Resp(json.dumps(native).encode()), Resp(PNG)])
    out = tmp_path / "out.png"

    IW.call_api("prompt text", src, out)

    req = calls[0]
    assert req.full_url == "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"
    body = json.loads(req.data)
    assert body["model"] == "qwen-image-3.0"
    message, = body["input"]["messages"]
    assert message["role"] == "user"
    image, text = message["content"]
    assert image["image"].startswith("data:image/jpeg;base64,") and text == {"text": "prompt text"}
    assert body["parameters"]["size"] == "1536*2048"
    assert body["parameters"]["prompt_extend"] is False and body["parameters"]["negative_prompt"]
    assert calls[1].full_url == url and out.read_bytes() == PNG


def test_b64_response_decoded(monkeypatch, src, tmp_path):
    _capture(monkeypatch, [_b64_resp()])
    IW.call_api("p", src, tmp_path / "out.png")
    assert (tmp_path / "out.png").read_bytes() == PNG


def test_transient_retry_once(monkeypatch, src, tmp_path):
    monkeypatch.setattr(IW.time, "sleep", lambda *_: None)
    calls = _capture(monkeypatch, [urllib.error.URLError("timeout"),
                                   _url_resp(), Resp(PNG)])
    IW.call_api("p", src, tmp_path / "out.png")
    assert len(calls) == 3  # 失败1 + 成功1 + 下载1
    assert (tmp_path / "out.png").exists()


def test_permanent_4xx_no_retry(monkeypatch, src, tmp_path):
    err = urllib.error.HTTPError("u", 400, "bad", {}, None)
    calls = _capture(monkeypatch, [err])
    with pytest.raises(urllib.error.HTTPError):
        IW.call_api("p", src, tmp_path / "out.png")
    assert len(calls) == 1


def test_4xx_error_carries_response_body(monkeypatch, src, tmp_path):
    """4xx 响应体含真实死因（如上游 Cloudflare 拦截），不得只留状态行。"""
    err = urllib.error.HTTPError("u", 403, "Forbidden", {},
                                 io.BytesIO(b'{"error":"upstream blocked"}'))
    _capture(monkeypatch, [err])
    with pytest.raises(urllib.error.HTTPError) as ei:
        IW.call_api("p", src, tmp_path / "out.png")
    assert "upstream blocked" in str(ei.value)


def _spec():
    return {
        "_meta": {"prompt_version": "packy-v1"},
        "analysis": {"main_color": "#1A2B3C", "accent_color": "#FF6B00"},
        "slots": [
            {"slot": "slot1", "category_word_ru": "ДОЗАТОР",
             "usage_phrase_ru": "Для ванной", "scene_en": "bathroom",
             "cards": [{"title_ru": "Автоподача", "sub_ru": "Без касаний",
                        "icon_en": "sensor"},
                       {"title_ru": "Экономия", "sub_ru": "Меньше",
                        "icon_en": "drop"}],
             "badge": {"label_ru": "Вес", "value": "300 г"}, "icon_strip": []},
        ] + [
            {"slot": f"slot{i}", "direction_cn": "方向", "scene_en": "scene",
             "title_ru": "Преимущество", "bullets_ru": ["Коротко"],
             "pose_override": False}
            for i in range(2, 10)
        ],
    }


def test_main_prompt_fills_template():
    s = _spec()
    prompt = IW.build_main_prompt(s["slots"][0], s["analysis"])
    for token in ("ДОЗАТОР", "#1A2B3C", "#FF6B00", "Для ванной",
                  "Автоподача", "Без касаний", "300 г"):
        assert token in prompt
    assert "{{" not in prompt
    assert "斜置" in prompt  # 主图模板显式姿态


def test_direction_pose_lock_and_override():
    s = _spec()["slots"][1]
    locked = IW.build_direction_prompt(s)
    assert "never rotate" in locked
    assert "Преимущество" in locked
    free = IW.build_direction_prompt({**s, "pose_override": True})
    assert "MAY place" in free


def test_generate_slots_partial_failure(tmp_path, src, monkeypatch):
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps(_spec(), ensure_ascii=False))
    real = IW.call_api

    def flaky(prompt, source, out):
        if "方向" in prompt and "slot3" in str(out):
            raise RuntimeError("boom")
        out.write_bytes(PNG)
        return {"cost_usd": IW.PRICE_PER_IMAGE}

    monkeypatch.setattr(IW, "call_api", flaky)
    records = IW.generate_slots(str(spec_path), src, tmp_path / "gen")
    assert len(records) == 9
    assert sum(r["ok"] for r in records) == 8
    assert not next(r for r in records if r["slot"] == "slot3")["ok"]
    report = json.loads((tmp_path / "gen/slots-report.json").read_text())
    assert len(report["slots"]) == 9
    assert (tmp_path / "gen/slot1.png").exists()


def test_only_merges_report(tmp_path, src, monkeypatch):
    gen = tmp_path / "gen"
    gen.mkdir()
    (gen / "slots-report.json").write_text(json.dumps(
        {"slots": [{"slot": "slot1", "ok": True}]}))
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps(_spec(), ensure_ascii=False))
    monkeypatch.setattr(IW, "call_api",
                        lambda p, s, o: (o.write_bytes(PNG), {"cost_usd": 0.5})[1])
    IW.generate_slots(str(spec_path), src, gen, only={"slot2"})
    report = json.loads((gen / "slots-report.json").read_text())
    assert {r["slot"] for r in report["slots"]} == {"slot1", "slot2"}


def test_extra_prompt_appended(tmp_path, src, monkeypatch):
    spec = _spec()
    spec["slots"][1]["extra_prompt"] = "make it brighter"
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps(spec, ensure_ascii=False))
    seen = []
    monkeypatch.setattr(IW, "call_api",
                        lambda p, s, o: (seen.append(p), o.write_bytes(PNG),
                                         {"cost_usd": 0.5})[2])
    IW.generate_slots(str(spec_path), src, tmp_path / "gen", only={"slot2"})
    assert "make it brighter" in seen[0]


def test_rejects_legacy_spec(tmp_path, src):
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps({"_meta": {"prompt_version": "9card-v1"}}))
    with pytest.raises(RuntimeError):
        IW.generate_slots(str(spec_path), src, tmp_path / "gen")
