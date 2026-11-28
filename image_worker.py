#!/usr/bin/env python3
"""AI 生图 worker：商品参考图 → 百炼 qwen-image-3.0 → Ozon 套图。

新套图 6 张：slot1 信息图主图、slot2 尺寸图、slot3–6 场景使用图。
已有九图规格仍可按原图位生图。俄语由模型直渲，图审核对实际出图。
显式选用 Packy 时，gpt-image-2 走 Images API edits，兼容 URL 和 base64 返回。

用法:
    python3 image_worker.py --spec data/specs/soap.json --image <1688图url> \
        --out-dir data/gen/soap            # 按 spec 出整套
    python3 image_worker.py --spec ... --image ... --out-dir ... --only slot3
                                             # 只重生指定 slot（不打乱其他已审图）
输出:
    <out-dir>/slot*.png  +  slots-report.json（每 slot 成本/失败原因）
"""
import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).parent))
import config
from config import (BAILIAN_API_KEY, BAILIAN_BASE_URL,
                    PACKY_IMAGE_API_KEY, PACKY_BASE_URL,
                    SEEDREAM_API_KEY, SEEDREAM_BASE_URL)

from runtime import ROOT, ASSET_ROOT
GEN = ROOT / "data/gen"
SIX_IMAGE_VERSION = "six-image-v1"
SET_IMAGE_COUNT = 6
BACKEND = os.environ.get("IMAGE_BACKEND", "qwen")  # packy / seedream 供显式对比
MODEL = "gpt-image-2"
SEEDREAM_MODEL = "doubao-seedream-5-0-pro-260628"
QWEN_MODEL = "qwen-image-3.0"
SIZE = "1536x2048"  # 精确 3:4，Ozon 全类目竖版；服装类 ≥900×1200 下限满足
PRICE_PER_IMAGE = {"packy": 0.5, "seedream": 0.0, "qwen": 0.033}[BACKEND]  # seedream 待核实；qwen 旧轨价
TIMEOUT = 600  # 高清单张 1–3 分钟，代理 60s 掐长连接风险
RETRY_DELAY = 5

# 姿态锁（[user-decided]）：外形/颜色/结构/材质不变，姿态跟随参考图
IDENTITY_LOCK = (
    "The product comes from the reference photo: its shape, color, structure, "
    "materials and quantity stay exactly as in the reference. Its orientation, "
    "tilt and pose also stay exactly as in the reference photo — never rotate "
    "it, stand it upright, lay it down or re-pose it; the scene adapts to the "
    "product, not the product to the scene.")
# 主图豁免姿态项（模板显式斜置/使用中），外形仍不得篡改
POSE_FREE = (
    "The product comes from the reference photo: its shape, color, structure, "
    "materials and quantity stay exactly as in the reference. You MAY place it "
    "at a dynamic angle or show it in use (diagonal / in-use pose), but never "
    "alter its design.")
# 文字直渲：只渲染给定的精确俄语文案，参考图上的中文营销字/水印一律清除
TEXT_RULES = (
    "\nRender ONLY the exact Russian text given in this prompt, letter-perfect, "
    "in a bold condensed sans-serif style. No other text, letters, numbers, "
    "watermarks, logos or trademarks anywhere. Remove any text visible in the "
    "reference photo (packaging, labels, props, watermarks); never carry it over.")

# qwen-v2 中文硬约束（新专用模板用；主图路径保留上面英文常量，一字不动）
APPEARANCE_LOCK_CN = ("产品来自参考图：形状、颜色、结构、材质、数量、按钮/喷口位置"
                      "与参考图完全一致，绝对不得修改产品外形与设计，"
                      "不得添加参考图没有的部件或功能效果。")
POSE_LOCK_CN = "姿态跟随参考图，不得旋转/立起/放倒/重摆。"
POSE_FREE_CN = "允许斜置或使用中姿态，但设计不得改。"
TEXT_RULES_CN = ("\n只渲染本提示词给定的精确俄语文案，逐字母正确，粗窄无衬线；"
                 "图中不得有其他文字/字母/数字/水印/商标；清除参考图上的一切文字。")
NEG_QWEN = ("坐标纸背景，实体比例尺，扭曲刻度，多余数字，拼贴，分屏，"
            "白色抠图光晕，贴图感，悬空产品，乱码字母，水印，商标，"
            "多余按钮/喷口/手柄/支架")


def production_reference(image_path: str, root: Path) -> Path:
    """读取旧版同款核验保存的本地参考图。"""
    if not isinstance(image_path, str) or not image_path or Path(image_path).is_absolute():
        raise RuntimeError("核验参考图路径无效")
    root = root.resolve()
    path = (root / image_path).resolve()
    if not path.is_relative_to(root / 'data/gen/source-references') or path.suffix != '.jpg' or not path.is_file():
        raise RuntimeError("核验参考图不存在")
    return path



def _photo_primary(reference: str, out: Path) -> dict:
    from PIL import Image, ImageOps
    from io import BytesIO

    width, height = map(int, SIZE.split("x"))
    data = _image_bytes(reference) if reference.startswith(("http://", "https://")) else reference
    with Image.open(BytesIO(data) if isinstance(data, bytes) else data) as photo:
        canvas = ImageOps.pad(ImageOps.exif_transpose(photo).convert("RGB"),
                              (width, height), color="white")
    temp = out.with_name(f".{out.name}.{uuid.uuid4().hex}")
    try:
        canvas.save(temp, format="PNG")
        temp.replace(out)
    finally:
        temp.unlink(missing_ok=True)
    return {"cost_usd": 0}

def _image_bytes(src: str) -> bytes:
    if src.startswith(("http://", "https://")):
        req = urllib.request.Request(src, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.read()
    return Path(src).read_bytes()


def _multipart(fields: dict, image_data: bytes) -> tuple[bytes, str]:
    b = uuid.uuid4().hex
    parts = []
    for k, v in fields.items():
        parts.append(f"--{b}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n"
                     f"\r\n{v}\r\n".encode())
    parts.append(f"--{b}\r\nContent-Disposition: form-data; name=\"image\"; "
                 f"filename=\"reference.jpg\"\r\nContent-Type: image/jpeg\r\n"
                 f"\r\n".encode())
    parts.append(image_data + b"\r\n")
    parts.append(f"--{b}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={b}"


def _post_with_retry(build_req) -> dict:
    """transient（网络/5xx/429）重试 1 次；4xx 永久失败直接抛。"""
    last = None
    for _ in range(2):
        try:
            with urllib.request.urlopen(build_req(), timeout=TIMEOUT) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as exc:
            if exc.code >= 500 or exc.code == 429:
                last = exc
                time.sleep(RETRY_DELAY)
                continue
            # 4xx 响应体含真实死因（如上游拦截），只留状态行会丢诊断信息
            detail = exc.read().decode("utf-8", "replace")[:150] if exc.fp else ""
            raise urllib.error.HTTPError(exc.url, exc.code,
                                         f"{exc.reason} | {detail}",
                                         exc.headers, exc.fp) from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            last = exc
            time.sleep(RETRY_DELAY)
            continue
    raise last


def _save_result(result: dict, out_path: Path) -> dict:
    item = result["data"][0]
    if item.get("url"):  # 临时 URL，必须立即下载
        req = urllib.request.Request(item["url"],
                                     headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read()
    else:  # 个别线路直接返回 base64
        raw = base64.b64decode(item["b64_json"])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(raw)
    return {"cost_usd": PRICE_PER_IMAGE}


def _call_packy(prompt: str, source_image: str, out_path: Path) -> dict:
    """packy gpt-image-2 edits（multipart）。"""
    if not PACKY_IMAGE_API_KEY.strip() or not PACKY_BASE_URL.strip():
        raise RuntimeError("未配置 PACKY_IMAGE_API_KEY 或 PACKY_BASE_URL，暂不能使用 Packy 生图；请补齐配置并重启服务")
    body, ctype = _multipart(
        {"model": MODEL, "prompt": prompt, "size": SIZE,
         "quality": "high", "output_format": "png"},
        _image_bytes(source_image))

    def req():
        return urllib.request.Request(
            f"{PACKY_BASE_URL}/v1/images/edits", data=body, method="POST",
            headers={"Authorization": f"Bearer {PACKY_IMAGE_API_KEY}",
                     "Content-Type": ctype})

    return _save_result(_post_with_retry(req), out_path)


def _call_seedream(prompt: str, source_image: str, out_path: Path) -> dict:
    """火山方舟 seedream 5.0 pro（JSON，I2I 参考图）。watermark=False（Ozon 禁水印）。"""
    src = (source_image if source_image.startswith(("http://", "https://"))
           else "data:image/jpeg;base64,"
           + base64.b64encode(_image_bytes(source_image)).decode())
    payload = json.dumps({
        "model": SEEDREAM_MODEL, "prompt": prompt, "image": src,
        "size": SIZE, "response_format": "url", "output_format": "png",
        "watermark": False, "stream": False,
    }).encode()

    def req():
        # SEEDREAM_BASE_URL 已是完整端点（.../api/v3/images/generations）
        return urllib.request.Request(
            SEEDREAM_BASE_URL, data=payload, method="POST",
            headers={"Authorization": f"Bearer {SEEDREAM_API_KEY}",
                     "Content-Type": "application/json"})

    return _save_result(_post_with_retry(req), out_path)


def _call_qwen(prompt: str, source_image: str, out_path: Path) -> dict:
    """百炼 Qwen 图生图。公共 DashScope 域名使用原生接口。
    读当前生效凭据：进程内单图重生走此路径，保存设置后新请求立即生效。"""
    api_key = config.current("BAILIAN_API_KEY") or BAILIAN_API_KEY
    base_url = config.current("BAILIAN_BASE_URL") or BAILIAN_BASE_URL
    src = (source_image if source_image.startswith(("http://", "https://"))
           else "data:image/jpeg;base64,"
           + base64.b64encode(_image_bytes(source_image)).decode())
    base = urlsplit(base_url)
    native = base.hostname in {"dashscope.aliyuncs.com", "dashscope-intl.aliyuncs.com",
                               "dashscope-us.aliyuncs.com"}
    parameters = {"size": SIZE, "prompt_extend": False, "negative_prompt": NEG_QWEN}
    if native:
        endpoint = f"{base.scheme}://{base.netloc}/api/v1/services/aigc/multimodal-generation/generation"
        parameters["size"] = SIZE.replace("x", "*")
        message = {"role": "user", "content": [{"image": src}, {"text": prompt}]}
        payload = {"model": QWEN_MODEL, "input": {"messages": [message]}, "parameters": parameters}
    else:
        endpoint = f"{base_url.rstrip('/')}/images/generations"
        payload = {"model": QWEN_MODEL, "prompt": prompt, "image": src, **parameters}
    body = json.dumps(payload).encode()

    def req():
        return urllib.request.Request(
            endpoint, data=body, method="POST",
            headers={"Authorization": f"Bearer {api_key}",
                     "Content-Type": "application/json"})

    result = _post_with_retry(req)
    if native:
        choices = (result.get("output") or {}).get("choices") or []
        url = next((item["image"] for choice in choices
                    for item in choice["message"]["content"] if item.get("image")), None)
        if not url:
            raise RuntimeError("百炼生图未返回图片")
        result = {"data": [{"url": url}]}
    return _save_result(result, out_path)


def call_api(prompt: str, source_image: str, out_path: Path) -> dict:
    if BACKEND == "seedream":
        return _call_seedream(prompt, source_image, out_path)
    if BACKEND == "qwen":
        return _call_qwen(prompt, source_image, out_path)
    return _call_packy(prompt, source_image, out_path)


def _fill(template: str, mapping: dict) -> str:
    for k, v in mapping.items():
        template = template.replace("{{" + k + "}}", v)
    leftover = re.findall(r"\{\{(\w+)\}\}", template)
    if leftover:
        raise ValueError(f"模板占位符未填充: {leftover}")
    return template


def build_main_prompt(s1: dict, analysis: dict) -> str:
    """slot1 信息图主图：用户给定模板 + 分析喂料 + 精确俄语文案清单。"""
    cards = s1.get("cards") or []
    cards_block = "\n".join(
        f"左侧卖点卡片{i}：圆形icon（{c.get('icon_en', '')}）+半透明圆角底卡"
        f"+加粗短句「{c.get('title_ru', '')}」+小字「{c.get('sub_ru', '')}」"
        for i, c in enumerate(cards, 1))
    badge = s1.get("badge")
    badge_block = (f"右下角圆形徽章：「{badge['label_ru']} {badge['value']}」"
                   f"（核心数字参数）。" if badge else "无数字徽章（省略）。")
    strip = s1.get("icon_strip") or []
    strip_block = (f"底部一行使用场景线性icon条：{', '.join(strip)}。"
                   if strip else "底部icon条省略。")
    tpl = (ASSET_ROOT / "prompts/main_cover_packy_v1.txt").read_text("utf-8")
    body = _fill(tpl, {
        "SCENE": s1.get("scene_en", ""),
        "MAIN_COLOR": analysis.get("main_color", ""),
        "ACCENT_COLOR": analysis.get("accent_color", ""),
        "CATEGORY_WORD": s1.get("category_word_ru", ""),
        "USAGE_PHRASE": s1.get("usage_phrase_ru", ""),
        "CARDS_BLOCK": cards_block,
        "BADGE_BLOCK": badge_block,
        "ICON_STRIP_BLOCK": strip_block,
    })
    exact = [f"品类词: «{s1.get('category_word_ru', '')}»",
             f"用途: «{s1.get('usage_phrase_ru', '')}»"]
    for c in cards:
        exact.append(f"卡片: «{c.get('title_ru', '')}» / «{c.get('sub_ru', '')}»")
    if badge:
        exact.append(f"徽章: «{badge['label_ru']} {badge['value']}»")
    return (body + "\n" + POSE_FREE + TEXT_RULES
            + "\nExact Russian text (letter-perfect):\n" + "\n".join(exact))


def _large_ozon(url: str) -> str:
    """竞品主图缩略参数（wc300）→大尺寸变体；非 Ozon CDN 不动。"""
    if "ozone.ru" in url:
        return re.sub(r"/wc\d+/", "/wc1000/", url)
    return url


def build_direction_prompt(s: dict, analysis: dict | None = None) -> str:
    """按方向类型分派专用模板；旧 spec（无 type）走英文通用模板。"""
    t = s.get("direction_type")
    if not t:
        lock = POSE_FREE if s.get("pose_override") else IDENTITY_LOCK
        p = (lock + "\nVertical 3:4 photorealistic Russian e-commerce photo. "
             f"Scene: {s.get('scene_en', '')}."
             f"\nInternal direction: {s.get('direction_cn', '')}"
             f"\nLarge bold Russian headline: «{s.get('title_ru', '')}»")
        for b in s.get("bullets_ru") or []:
            p += f"\nSmall clean Russian caption: «{b}»"
        return p + TEXT_RULES
    a = analysis or {}
    colors = {"MAIN_COLOR": a.get("main_color", ""),
              "ACCENT_COLOR": a.get("accent_color", "")}
    if t == "size":
        dims = s.get("dims_mm") or []
        geometry = {"height": "产品右侧一条垂直线测高", "width": "上方一条水平线测宽",
                    "length": "底部一条斜偏移线测量长度"}
        axes = s.get("dim_axes") or ("height", "width", "depth")
        block = "；".join(f"{geometry.get(axis, '底部一条斜偏移线测深')}，线旁标签{dim} мм"
                         for axis, dim in zip(axes, dims))
        return _fill((ASSET_ROOT / "prompts/slot_size_qwen_v1.txt").read_text("utf-8"), {
            **colors, "APPEARANCE_LOCK": APPEARANCE_LOCK_CN,
            "POSE_LOCK": POSE_LOCK_CN, "DIM_COUNT": str(len(dims)),
            "DIMS_BLOCK": block, "TEXT_RULES": TEXT_RULES_CN})
    if t == "scene":
        cards = s.get("cards") or []
        return _fill((ASSET_ROOT / "prompts/slot_scene_qwen_v1.txt").read_text("utf-8"), {
            **colors, "SCENE": s.get("scene_en", ""),
            "APPEARANCE_LOCK": APPEARANCE_LOCK_CN, "POSE_FREE": POSE_FREE_CN,
            "TITLE_RU": s.get("title_ru", ""),
            "CARDS_BLOCK": "；".join(
                f"卡{i}：线性图标（{c.get('icon_en', '')}）+{a.get('accent_color', '')}"
                f"圆角底卡+加粗短句{c.get('title_ru', '')}"
                for i, c in enumerate(cards, 1)),
            "TEXT_RULES": TEXT_RULES_CN})
    clause = {"detail": "微距特写：所示部件属于参考图同一产品，单张连续微距照片。",
              "structure": "微距特写：所示部件属于参考图同一产品，单张连续微距照片。",
              "angle": f"仅换视角（{s.get('scene_en', '')}），所有可见细节与参考图完全一致。",
              "compare": "同一张连续照片的同一场景内并置两个物体（如桌面并排），禁止画面分割线/双联画；第二物体为通用无品牌家居用品，不得出现品牌/标识。"}.get(t, "")
    bullets = s.get("bullets_ru") or []
    return _fill((ASSET_ROOT / "prompts/slot_other_qwen_v1.txt").read_text("utf-8"), {
        **colors, "TYPE_CLAUSE": clause, "SCENE": s.get("scene_en", ""),
        "APPEARANCE_LOCK": APPEARANCE_LOCK_CN,
        "POSE_CLAUSE": "视角可换，设计不得改。" if t == "angle" else POSE_LOCK_CN,
        "TITLE_RU": s.get("title_ru", ""),
        "BULLETS_BLOCK": "；".join(f"第{i}条小字{b}"
                                   for i, b in enumerate(bullets, 1)) or "（不渲染小字）",
        "TEXT_RULES": TEXT_RULES_CN})


def planned_slots(spec: dict) -> list[str]:
    if (spec.get("_meta") or {}).get("prompt_version") != SIX_IMAGE_VERSION:
        return [f"slot{i}" for i in range(1, 10)]
    size = next((s for s in spec.get("slots", []) if s.get("slot") == "slot2"), {})
    return [f"slot{i}" for i in range(1, SET_IMAGE_COUNT + 1) if i != 2 or size.get("dims_mm")]


def generate_slots(spec_path: str, source_image: str, out_dir: Path,
                   only: set | None = None,
                   competitor_image: str | None = None,
                   on_progress=None) -> list[dict]:
    spec = json.load(open(spec_path, encoding="utf-8"))
    meta = spec.get("_meta") or {}
    if "production_subject_reference" in meta:
        source_image = str(production_reference(meta["production_subject_reference"], ROOT))
        comp = ""
    else:
        comp = competitor_image or meta.get("competitor_image") or ""
        comp = _large_ozon(comp) if comp else ""
    version = meta.get("prompt_version")
    if version not in (SIX_IMAGE_VERSION, "packy-v1"):
        raise RuntimeError("仅支持六图和 packy-v1 生图规格")
    out_dir.mkdir(parents=True, exist_ok=True)
    analysis = spec.get("analysis") or {}
    records = []
    names = [name for name in planned_slots(spec) if not only or name in only]
    for name in names:
        s = next((x for x in spec.get("slots", []) if x.get("slot") == name), None)
        final = out_dir / f"{name}.png"
        try:
            if not s:
                raise RuntimeError("spec 未编排该 slot")
            if version == SIX_IMAGE_VERSION and name != "slot1":
                expected = "size" if name == "slot2" else "scene"
                if s.get("direction_type") != expected:
                    raise RuntimeError("规格中的图位类型不符")
            if name == "slot1" and meta.get("primary_from_photo") is True:
                if not meta.get("production_subject_reference"):
                    raise RuntimeError("缺获准商用的实物主图")
                rec = _photo_primary(source_image, final)
            else:
                prompt = (build_main_prompt(s, analysis) if name == "slot1"
                          else build_direction_prompt(s, analysis))
                if s.get("extra_prompt"):
                    prompt += "\nAdditional operator instruction: " + s["extra_prompt"]
                ref = source_image if name == "slot1" else (comp or source_image)
                rec = call_api(prompt, ref, final)
            records.append({"slot": name, "ok": True, "out": str(final), **rec})
            print(f"[ok] {name}", file=sys.stderr)
        except Exception as exc:
            records.append({"slot": name, "ok": False, "error": str(exc)[:200]})
            print(f"[fail] {name}: {exc}", file=sys.stderr)
        if on_progress:  # 回调在 try 外：进度写入异常不得被记成生图失败（避免误重生收费）
            on_progress(len(records), len(names),
                        sum(1 for r in records if not r.get("ok")))

    report = out_dir / "slots-report.json"
    if only:  # 局部重生保留其余图位的记录
        old = (json.load(open(report, encoding="utf-8"))
               if report.exists() else {"spec": spec_path, "source_image": source_image[:120], "slots": []})
        by_slot = {r["slot"]: r for r in old.get("slots", [])}
        by_slot.update({r["slot"]: r for r in records})
        old["slots"] = [by_slot[k] for k in sorted(by_slot)]
        old["generated_at"] = datetime.now().isoformat(timespec="seconds")
        json.dump(old, open(report, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
    else:
        json.dump({"spec": spec_path, "source_image": source_image[:120],
                   "generated_at": datetime.now().isoformat(timespec="seconds"),
                   "slots": records},
                  open(report, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    ok = sum(1 for r in records if r.get("ok"))
    cost = sum(r.get("cost_usd", 0) for r in records if r.get("ok"))
    print(f"套图 {ok}/{len(records)} 张，成本 ${cost:.2f} -> {out_dir}")
    return records


def main() -> None:
    args = sys.argv[1:]
    if "--spec" in args:
        get = lambda k: args[args.index(k) + 1]
        only = (set(get("--only").split(",")) if "--only" in args else None)
        generate_slots(get("--spec"), get("--image"),
                       Path(get("--out-dir")) if "--out-dir" in args
                       else GEN / "unnamed", only=only)
        return
    sys.exit(__doc__)


if __name__ == "__main__":
    main()
