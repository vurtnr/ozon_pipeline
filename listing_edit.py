#!/usr/bin/env python3
"""上架编辑持久化：审核台编辑器的唯一写入通道（Q1/Q2 决策）。

- 所有人工编辑写回 spec JSON 的 `listing_edits` 区块（slot7 先例：spec 是资产之源，
  sync_to_db 重跑不丢；DB metrics 只是镜像）；
- 编辑即人工确认：清除 need_confirm，落 event（信任分级 manual > LLM）；
- 仅待审商品可保存；入队前核对完整字段，保存后不允许陈旧图审页覆盖。
"""
import hashlib
import io
import json
import math
import sys
import uuid
from collections.abc import Iterable
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).parent))
import config
import pipeline as P
import ozon_client as OC
import rich_content as RC
import source_selection as SS
from image_worker import SET_IMAGE_COUNT, SIX_IMAGE_VERSION
from config import OSS_BUCKET, OSS_ENDPOINT
from runtime import ROOT

MAPPED_ATTRS = {8229, 4191}  # 类型来自 type_id；简介来自唯一的详情输入框


def validate(edits: dict, complete: bool = False) -> str | None:
    title = (edits.get("ozon_title") or "").strip()
    if not title:
        return "商品标题不能为空"
    if len(title) > 200:
        return f"标题超长（{len(title)}>200 字符）"
    desc = (edits.get("description_ru") or "").strip()
    if len(desc) > 1000:
        return f"详情超长（{len(desc)}>1000 字符）"
    dims = edits.get("dimensions_cm", {})
    price = edits.get("pricing", {})
    if not isinstance(dims, dict) or not isinstance(price, dict):
        return "包装或价格数据格式无效"
    fields = [(dims.get(k), f"包装{label}（厘米）", 10) for k, label in
              (("length", "长"), ("width", "宽"), ("height", "高"))]
    fields += [(edits.get("weight_g"), "含包装重量（克）", 1),
               (price.get("price_cny"), "售价（元）", 100)]
    old = price.get("old_price_cny")
    if old is not None:
        fields.append((old, "划线价（元）", 100))
    for value, label, scale in fields:
        if value is None and not complete:
            continue
        if (type(value) not in (float, int) or not math.isfinite(value)
                or value < 1 / scale):
            return f"请填写有效的{label}，最小值为 {1 / scale:g}"
        if not math.isclose(value * scale, round(value * scale), rel_tol=0, abs_tol=1e-7):
            return f"{label}须按 {1 / scale:g} 递增"
    if old is not None and old <= (price.get("price_cny") or 0):
        return "划线价应高于售价；没有划线价可留空"
    return None


def slot_images(metrics: dict, *, primary_only: bool = False) -> list[Path]:
    assets = metrics.get("assets_dir")
    if not assets:
        return []
    gen = (ROOT / "data/gen").resolve()
    current = set(metrics.get("images") or []) if metrics.get("image_set_version") == SIX_IMAGE_VERSION else None
    directory = ROOT / assets
    paths = (directory / 'slot1.png',) if primary_only else directory.glob('slot[1-9].png')
    return sorted(p for p in paths if (current is None or p.name in current) and p.is_file()
                  and gen in p.resolve().parents and p.stat().st_size > 0)


def _media_origin() -> str:
    bucket = config.current("OSS_BUCKET") or OSS_BUCKET
    endpoint = config.current("OSS_ENDPOINT") or OSS_ENDPOINT
    return f"https://{bucket}.{endpoint}"


def listing_image_url(pid: int, filename: str, revision: str, *, origin: str | None = None) -> str:
    """构造已审版本的公网 URL；图审与文案生成不上传图片。"""
    return f"{origin or _media_origin()}/ozon-listing/{pid}/{revision}/{filename}"


def image_revision(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def image_set_revision(images: Iterable[tuple[str, str]]) -> str:
    revisions = "\n".join(f"{name}:{revision}" for name, revision in images)
    return hashlib.sha256(revisions.encode()).hexdigest()


def image_bytes(path: Path) -> tuple[bytes, str]:
    data = path.read_bytes()
    try:
        with Image.open(io.BytesIO(data), formats=["PNG", "JPEG"]) as image:
            if getattr(image, 'is_animated', False):
                raise ValueError
            image.load()
            return data, Image.MIME[image.format]
    except (OSError, ValueError, Image.DecompressionBombError):
        raise ValueError(f"{path.name} 无法解码为静态 JPG 或 PNG，请重新生成后图审") from None


def review_manifest(metrics: dict, spec: dict, edits: dict, *, decode: bool = False) -> dict:
    """锁定图序、主图、类目、当前 SKU 与整份上架资料。"""
    meta = spec.get("_meta") or {}
    files = slot_images(metrics)
    if not files or files[0].name != "slot1.png":
        raise ValueError("缺少主图，请补齐第 1 张商品图")
    if meta.get("primary_from_photo"):
        if [p.name for p in files] != [f"slot{i}.png" for i in range(1, SET_IMAGE_COUNT + 1)]:
            raise ValueError("请补齐六张商品图，包括实测尺寸图")
        size = next((item for item in spec.get("slots", []) if item.get("slot") == "slot2"), {})
        if not size.get("dims_mm") or size.get("dim_source") != "manual":
            raise ValueError("尺寸图须按实测尺寸补录后重新生成")
        checked = SS.identity(metrics)
        if (checked.get("decision") != "same" or checked.get("photo_authorized") is not True
                or checked.get("image_path") != meta.get("production_subject_reference")
                or checked.get("category_id") != meta.get("categoryId")
                or checked.get("source_key") != meta.get("source_key")):
            raise ValueError("货源、类目或实物照片已变化，请重新核验并制作套图")
    images = [{"name": p.name, "sha256": (hashlib.sha256(image_bytes(p)[0]).hexdigest()
                                         if decode else image_revision(p))} for p in files]
    content = json.dumps(edits, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()
    return {"images": images, "primary": "slot1.png", "edits_sha256": hashlib.sha256(content).hexdigest(),
            "category_id": meta.get("categoryId"), "source_key": SS.source_key(metrics),
            "media_origin": _media_origin()}


def manifest_urls(pid: int, manifest: dict) -> list[str]:
    return [listing_image_url(pid, image["name"], image["sha256"], origin=manifest["media_origin"])
            for image in manifest["images"]]


def validate_rich_media(edits: dict, image_urls: list[str]) -> None:
    for item in edits.get("attributes") or []:
        if item["id"] != RC.ATTRIBUTE_ID:
            continue
        expected = set(image_urls)
        document = RC.parse(item["values"][0]["value"])
        pending = [document]
        while pending:
            node = pending.pop()
            if isinstance(node, list):
                pending.extend(node)
            elif isinstance(node, dict):
                for key, value in node.items():
                    if key in {"src", "srcMobile"} and (not isinstance(value, str) or value not in expected):
                        raise ValueError("富内容引用了未通过本次图审的图片，请重新采用当前图集")
                    if isinstance(value, (dict, list)):
                        pending.append(value)


class CategoryAttributesUnavailable(ValueError):
    """类目映射有效，但暂时无法读取 Ozon 属性定义。"""


def category_attributes(spec: dict) -> list[dict]:
    try:
        desc, typ = OC.parse_category_ids((spec.get("_meta") or {}).get("categoryId") or "")
        if min(desc, typ) <= 0:
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError("缺少有效的 Ozon 上架类目和商品类型，请先核对商品的类目映射") from None
    try:
        attrs = OC.get_attributes(desc, typ)
    except OC.OzonAPIError as exc:
        raise CategoryAttributesUnavailable(f'{exc}；无法核对本类目上架要求，暂不能加入上架队列。') from None
    except (OSError, ValueError, RuntimeError, KeyError):
        attrs = None
    if not attrs:
        raise CategoryAttributesUnavailable("未能读取 Ozon 类目属性，请重试；暂不能加入上架队列")
    return attrs


def import_attributes(defs: list[dict], edits: dict) -> list[dict]:
    """按类目定义组装最终 attributes；审核与发布共用，不额外推测品牌或型号。"""
    fields = {a["id"]: a for a in defs}
    attrs = [a for a in edits.get("attributes") or [] if a["id"] not in MAPPED_ATTRS]
    description = (edits.get("description_ru") or "").strip()
    if 4191 in fields and description:
        attrs.append({"id": 4191, "complex_id": 0, "values": [{"value": description}]})
    by_id = {a["id"]: a["values"] for a in attrs}
    if len(by_id) != len(attrs) or by_id.keys() - fields.keys():
        raise ValueError("属性与当前上架类目不匹配，请刷新类目属性后再提交")
    for ident, field in fields.items():
        if ident == 8229:  # 已核实类目 ID 对，不需要运营再次搜索「类型」
            continue
        name = field.get("name_cn") or field.get("name") or str(ident)
        values = by_id.get(ident, [])
        if field.get("is_required") and not values:
            raise ValueError(f"请填写类目必填属性：{name}")
        if len(values) > 1 and not field.get("is_collection"):
            raise ValueError(f"「{name}」只能填写一个值")
        limit = field.get("max_value_count") or 0
        if limit and len(values) > limit:
            raise ValueError(f"「{name}」最多可填 {limit} 个值")
        for v in values:
            if field.get("dictionary_id"):
                if type(v.get("dictionary_value_id")) is not int or v["dictionary_value_id"] <= 0:
                    raise ValueError(f"请从 Ozon 字典中选择「{name}」，不能只填搜索词")
            elif not isinstance(v.get("value"), str) or not v["value"].strip():
                raise ValueError(f"请填写「{name}」的值")
            if ident == RC.ATTRIBUTE_ID:
                RC.parse(v["value"])
    return attrs


def validate_dictionary_values(spec: dict, defs: list[dict], attributes: list[dict]) -> None:
    desc, typ = OC.parse_category_ids(spec["_meta"]["categoryId"])
    dictionaries = {f["id"]: f.get("name_cn") or f.get("name") or f["id"]
                    for f in defs if f.get("dictionary_id")}
    for attr in attributes:
        ident = attr["id"]
        if ident in dictionaries and attr["values"]:
            try:
                valid = OC.dictionary_contains(desc, typ, ident, attr["values"])
            except (ValueError, RuntimeError, OSError, KeyError, TypeError):
                raise ValueError(f"未能核对「{dictionaries[ident]}」的 Ozon 字典，请重试") from None
            if not valid:
                raise ValueError(f"所选词条不属于当前类目的「{dictionaries[ident]}」，请重新选择")


@config.operation()
def save(pid: int, edits: dict, *, approve: bool = False,
         checked_copy: bool = False, media_revision: str | None = None) -> str | None:
    """保存当前编辑；只有通过商品和类目校验才可在同一事务内加入上架队列。"""
    err = validate(edits, complete=approve)
    if err:
        return err
    with P.conn() as c:
        row = c.execute("SELECT metrics_json, state, offer_id FROM products WHERE id=?",
                        (pid,)).fetchone()
    if not row:
        return "产品不存在"
    if row["state"] != "review_pending":
        return "商品已不在待审队列，请刷新后查看"
    m = json.loads(row["metrics_json"] or "{}")
    sp = m.get("spec_path")
    if not sp or not (ROOT / sp).is_file():
        return "缺 spec 文件，无法保存"
    spec_file = ROOT / sp
    spec = json.loads(spec_file.read_text(encoding="utf-8"))

    edits = {**edits, "edited_at": P.now(), "source": "manual"}
    if approve and "attributes" not in edits:
        return "请先读取并核对当前类目的上架属性"
    edits.setdefault("attributes", (spec.get("listing_edits") or {}).get("attributes") or [])
    if not isinstance(edits["attributes"], list) or not all(
            isinstance(a, dict) and type(a.get("id")) is int and isinstance(a.get("values"), list)
            and all(isinstance(v, dict) for v in a["values"]) for a in edits["attributes"]):
        return "类目属性格式无效，请重新选择"
    edits["attributes"] = [a for a in edits["attributes"] if a["id"] not in MAPPED_ATTRS]
    for attr in edits["attributes"]:
        if attr["id"] == RC.ATTRIBUTE_ID:
            if len(attr["values"]) != 1:
                return "富内容须为一个完整 JSON 文档"
            try:
                RC.parse(attr["values"][0].get("value"))
            except ValueError as exc:
                return str(exc)
    if approve:
        if checked_copy is not True:
            return "请对照商品证据确认最终标题、简介、卖点和属性"
        try:
            manifest = review_manifest(m, spec, edits, decode=True)
            if media_revision is not None and media_revision != image_set_revision(
                    (item["name"], item["sha256"]) for item in manifest["images"]):
                return "商品图已更新，请刷新后再保存并加入上架队列"
            OC.active_listing_category(manifest["category_id"])
            definitions = category_attributes(spec)
            attributes = import_attributes(definitions, edits)
            validate_dictionary_values(spec, definitions, attributes)
            validate_rich_media(edits, manifest_urls(pid, manifest))
            m["reviewed_listing"] = manifest
            record = m.get('listing') or {}
            if not (record.get('draft_id') or row['offer_id'] or record.get('offer_id')
                    or P.legacy_offer_id(pid, row['state'], m)):
                m['listing'] = {**record, 'draft_id': uuid.uuid4().hex}
        except ValueError as exc:
            return str(exc)

    # 仅保存草稿时保留待核对标记，确认后才清除。
    m["ozon_title"] = edits["ozon_title"].strip()
    m["description_ru"] = (edits.get("description_ru") or "").strip()
    if approve:
        m["need_confirm"] = False
        m["content_need_confirm"] = False
    m["listing_edited"] = True
    with P.conn() as c:
        changed = c.execute("UPDATE products SET metrics_json=?, updated_at=?"
                            " WHERE id=? AND state='review_pending' AND metrics_json IS ?",
                            (json.dumps(m, ensure_ascii=False), P.now(), pid, row["metrics_json"]))
        if not changed.rowcount:
            return "商品在编辑期间已更新，请刷新后再提交"
        n_attr = len(edits.get("attributes") or [])
        price = (edits.get("pricing") or {}).get("price_cny")
        P._event(c, pid, None, row["state"],
                 f"上架编辑已保存（属性 {n_attr} 项"
                 + (f"，售价 ¥{price}" if price else "")
                 + ("，图文与属性已确认）" if approve else "，草稿）"))
        if approve:
            P.record_review(c, pid, "image", m["assets_dir"], "approve")
        spec = json.loads(spec_file.read_text(encoding="utf-8"))
        spec["listing_edits"] = edits
        tmp = spec_file.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(spec_file)
    return None
