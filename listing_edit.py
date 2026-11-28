#!/usr/bin/env python3
"""上架编辑持久化：审核台编辑器的唯一写入通道（Q1/Q2 决策）。

- 所有人工编辑写回 spec JSON 的 `listing_edits` 区块（slot7 先例：spec 是资产之源，
  sync_to_db 重跑不丢；DB metrics 只是镜像）；
- 编辑即人工确认：清除 need_confirm，落 event（信任分级 manual > LLM）；
- 仅待审商品可保存；入队前核对完整字段，保存后不允许陈旧图审页覆盖。
"""
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import config
import pipeline as P
import ozon_client as OC
import rich_content as RC
from image_worker import SIX_IMAGE_VERSION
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


def slot_images(metrics: dict) -> list[Path]:
    assets = metrics.get("assets_dir")
    if not assets:
        return []
    gen = (ROOT / "data/gen").resolve()
    current = set(metrics.get("images") or []) if metrics.get("image_set_version") == SIX_IMAGE_VERSION else None
    return sorted(p for p in (ROOT / assets).glob("slot[1-9].png")
                  if (current is None or p.name in current) and p.is_file()
                  and gen in p.resolve().parents and p.stat().st_size > 0)


def listing_image_url(pid: int, filename: str) -> str:
    """只构造后续 worker 的公网地址；图审与文案生成不上传图片。
    读当前生效配置：批量发布线程用 pin_operation 固定同一份 Bucket/Endpoint。"""
    bucket = config.current("OSS_BUCKET") or OSS_BUCKET
    endpoint = config.current("OSS_ENDPOINT") or OSS_ENDPOINT
    return f"https://{bucket}.{endpoint}/ozon-listing/{pid}/{filename}"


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


def save(pid: int, edits: dict, *, approve: bool = False) -> str | None:
    """保存当前编辑；只有通过商品和类目校验才可在同一事务内加入上架队列。"""
    err = validate(edits, complete=approve)
    if err:
        return err
    with P.conn() as c:
        row = c.execute("SELECT metrics_json, state FROM products WHERE id=?",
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
        if not slot_images(m):
            return "至少需要一张已生成的商品图片"
        try:
            import_attributes(category_attributes(spec), edits)
        except ValueError as exc:
            return str(exc)

    # 镜像回 DB + 编辑即人工确认（清 need_confirm）
    m["ozon_title"] = edits["ozon_title"].strip()
    m["description_ru"] = (edits.get("description_ru") or "").strip()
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
                 + "，need_confirm 已人工确认清除）")
        if approve:
            P.record_review(c, pid, "image", m["assets_dir"], "approve")
        spec = json.loads(spec_file.read_text(encoding="utf-8"))
        spec["listing_edits"] = edits
        tmp = spec_file.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(spec_file)
    return None
