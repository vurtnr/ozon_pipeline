#!/usr/bin/env python3
"""Ozon Seller API 薄封装：审核台编辑器取类目上架属性与字典值。

只覆盖编辑器所需三个方法（其余见 docs/research/ozon-listing-api.md）：
- /v1/description-category/attribute        类目属性定义（is_required/is_aspect）
- /v1/description-category/attribute/values 与 /values/search（列表与文本搜索）
属性定义和颜色字典按类目磁盘缓存（data/attr-cache/），其他字典值按需实时拉取。
"""
import json
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import config
from category_tree import flatten

from runtime import ROOT
CACHE = ROOT / "data/attr-cache"
API = "https://api-seller.ozon.ru"

# 从 Ozon Seller 后台核验；这些类目对的完整字典须包含下列中俄词条。
_VERIFIED_COLOR_IDS = {(17039623, 91617): frozenset(range(61571, 61608)) | {
    61609, 61610, 61611, 258411643, 258411648, 258411654, 258411659, 258411664,
    369939085, 970628491, 970671251, 970671252, 970673967, 970693003,
    970726613, 970832145, 971001201, 971039568, 971039569,
}}


class OzonAPIError(RuntimeError):
    """可展示的 Seller API 诊断；不包含上游正文、请求头或凭据。"""


def _post(path: str, body: dict) -> dict:
    settings = config.pinned_values()
    if settings is None:
        settings = config.snapshot()
    client_id, api_key = settings["OZON_CLIENT_ID"], settings["OZON_API_KEY"]
    if not client_id or not api_key:
        raise OzonAPIError("请在「连接配置」中填写 Ozon 店铺的 Client ID 和 API Key。")
    req = urllib.request.Request(API + path, data=json.dumps(body).encode(),
                                 method="POST", headers={"Client-Id": client_id, "Api-Key": api_key,
                                                         "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read())
        except (ValueError, UnicodeError):
            payload = {}
        code = payload.get('code') if isinstance(payload, dict) else None
        detail = ('API 访问已停用；请在卖家后台核对 API 权限，并联系 Ozon 支持。'
                  if e.code == 403 and code == 7 else '请求未成功，请核对 Seller API 权限与接口配置。')
        suffix = f'，错误码 {code}' if type(code) is int else ''
        raise OzonAPIError(f'Ozon {path} → HTTP {e.code}{suffix}：{detail}') from None


def parse_category_ids(category_id_path: str) -> tuple[int, int]:
    """spec _meta.categoryId 下划线路径 → (description_category_id, type_id)。
    与 category_tree.py 的拼接规则一致：倒数第二段=description_category_id，末段=type_id。"""
    parts = category_id_path.split("_") if isinstance(category_id_path, str) else []
    if len(parts) < 2 or not all(p.isdigit() and int(p) > 0 for p in parts[-2:]):
        raise ValueError(f"categoryId 无法解析: {category_id_path!r}")
    return int(parts[-2]), int(parts[-1])


@config.operation()
def listing_category_leaves(language: str = 'RU') -> list[dict]:
    try:
        leaves = []
        flatten(_post("/v1/description-category/tree", {"language": language})["result"],
                [], [], leaves)
    except (OSError, KeyError, TypeError, ValueError, OzonAPIError):
        raise ValueError("无法读取当前 Ozon 类目树，请检查店铺连接后重试") from None
    return [leaf for leaf in leaves if leaf['typeId'] and not leaf['disabled']]


@config.operation()
def active_listing_category(category_id: str) -> dict:
    """发布类目必须是当前官方树中启用的类目与商品类型组合。"""
    try:
        desc, typ = parse_category_ids(category_id)
        if min(desc, typ) <= 0:
            raise ValueError
    except (AttributeError, TypeError, ValueError):
        raise ValueError("请选择有效的 Ozon 上架类目与商品类型") from None
    for leaf in listing_category_leaves():
        if leaf["categoryId"] == category_id:
            return leaf
    raise ValueError("Ozon 上架类目与商品类型已停用或不存在，请重新选择")


@config.operation()
def get_attributes(desc_id: int, type_id: int, refresh: bool = False) -> list[dict]:
    """类目定义缓存一天；过期后重新核对，不凭旧规则放行。"""
    CACHE.mkdir(parents=True, exist_ok=True)
    cache_file = CACHE / f"{desc_id}_{type_id}.json"
    if cache_file.is_file() and not refresh and time.time() - cache_file.stat().st_mtime < 86400:
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(cached, dict) and cached.get("version") == 2 and cached.get("attributes"):
                return cached["attributes"]
        except json.JSONDecodeError:
            pass  # 缓存不完整，重新读取 Ozon
    r = _post("/v1/description-category/attribute",
              {"description_category_id": desc_id, "type_id": type_id,
               "language": "RU"})
    rz = _post("/v1/description-category/attribute",
               {"description_category_id": desc_id, "type_id": type_id,
                "language": "ZH_HANS"})  # 中文名，仅用于审核台展示
    zh = {a["id"]: a.get("name", "") for a in rz.get("result", [])}
    attrs = []
    for a in r.get("result", []):
        attrs.append({
            "id": a["id"],
            "name": a.get("name", ""),
            "name_cn": zh.get(a["id"], ""),
            "type": a.get("type", ""),
            "is_required": bool(a.get("is_required")),
            "is_aspect": bool(a.get("is_aspect")),
            "is_collection": bool(a.get("is_collection")),
            "max_value_count": a.get("max_value_count", 0),
            "dictionary_id": a.get("dictionary_id", 0),
        })
    attrs.sort(key=lambda x: (not x["is_required"], not x["is_aspect"], x["id"]))
    if not attrs:
        raise ValueError("Ozon 未返回此类目的属性定义")
    cache_file.write_text(
        json.dumps({"version": 2, "attributes": attrs},
                   ensure_ascii=False, indent=1), encoding="utf-8")
    return attrs


def _list_attr_values_all(desc_id: int, type_id: int, attr_id: int,
                          language: str) -> dict[int, str]:
    """按语言分页拉全字典值；分页卡住时拒绝返回部分字典。"""
    values: dict[int, str] = {}
    last_id = 0
    while True:
        r = _post("/v1/description-category/attribute/values",
                  {"description_category_id": desc_id, "type_id": type_id,
                   "attribute_id": attr_id, "language": language,
                   "limit": 200, "last_value_id": last_id})
        page = r.get("result") or []
        for v in page:
            if name := (v.get("value") or "").strip():
                values[v["id"]] = name
        if r.get("has_next") is False:
            return values
        if r.get("has_next") is not True or not page or page[-1]["id"] <= last_id:
            raise RuntimeError("Ozon 颜色字典分页未完成")
        last_id = page[-1]["id"]


def _read_color_cache(path: Path, verified_ids: frozenset[int] | None) -> list[dict] | None:
    try:
        cached = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not (isinstance(cached, dict) and cached.get("version") == 1 and cached.get("complete") is True):
        return None
    values = cached.get("values")
    if not isinstance(values, list) or not values:
        return None
    ids = set()
    for v in values:
        if not (isinstance(v, dict) and type(v.get("id")) is int and v["id"] > 0
                and isinstance(v.get("value"), str) and v["value"].strip()
                and isinstance(v.get("value_cn"), str)):
            return None
        ids.add(v["id"])
    if len(ids) != len(values) or cached.get("count") != len(values):
        return None
    if verified_ids is not None and not verified_ids <= {v["id"] for v in values if v["value_cn"].strip()}:
        return None
    return values


@config.operation()
def get_attr_values(desc_id: int, type_id: int, attr_id: int,
                    query: str = "", limit: int = 50) -> list[dict]:
    """颜色（10096）优先读完整本地字典，缓存缺失时分页拉取 RU 与 ZH_HANS。
    词条按 ID 关联，俄文为规范值，缺中文留空，无俄文不进结果。
    本地过滤支持单个中文字与 RU 不分大小写。
    品牌等其他字典仍走原搜索逻辑，返回 {id, value} 不变。"""
    query = query.strip()
    if attr_id == 10096:
        verified_ids = _VERIFIED_COLOR_IDS.get((desc_id, type_id))
        cache_file = CACHE / f"values_{desc_id}_{type_id}_{attr_id}.json"
        merged = _read_color_cache(cache_file, verified_ids)
        if merged is None:
            ru = _list_attr_values_all(desc_id, type_id, attr_id, "RU")
            zh = _list_attr_values_all(desc_id, type_id, attr_id, "ZH_HANS")
            merged = [{"id": i, "value": n, "value_cn": zh.get(i, "") if zh.get(i) != n else ""}
                      for i, n in ru.items()]
            if verified_ids is not None and not verified_ids <= {v["id"] for v in merged if v["value_cn"]}:
                raise RuntimeError("Ozon 颜色字典缺少已核验的中俄词条")
            if merged:
                try:
                    CACHE.mkdir(parents=True, exist_ok=True)
                    with tempfile.NamedTemporaryFile(mode="w", dir=CACHE, prefix=".color-",
                                                     encoding="utf-8", delete=False) as file:
                        temporary = Path(file.name)
                        try:
                            json.dump({"version": 1, "complete": True,
                                       "count": len(merged), "values": merged}, file, ensure_ascii=False)
                            file.close()
                            temporary.replace(cache_file)
                        finally:
                            temporary.unlink(missing_ok=True)
                except OSError:
                    pass  # 磁盘缓存不可写时仍返回已获取的颜色。
        q = query.lower()
        return [v for v in merged
                if not q or q in v["value"].lower() or q in (v.get("value_cn") or "").lower()]
    path = "/v1/description-category/attribute/values"
    body = {"description_category_id": desc_id, "type_id": type_id,
            "attribute_id": attr_id, "limit": limit}
    if query:
        if len(query) < 2:
            raise ValueError("请至少输入两个字符搜索字典")
        path += "/search"
        body["value"] = query
    else:
        body["language"] = "RU"
    r = _post(path, body)
    return [{"id": v["id"], "value": v.get("value", "")}
            for v in r.get("result", [])]


@config.operation()
def dictionary_contains(desc_id: int, type_id: int, attr_id: int, values: list[dict]) -> bool:
    """按同一类目、类型和属性验证 ID。词条搜索只是分页前的快速路径。"""
    remaining = {v["dictionary_value_id"] for v in values}
    for label in {v.get("value", "").strip() for v in values if isinstance(v.get("value"), str)}:
        if len(label) >= 2:
            found = get_attr_values(desc_id, type_id, attr_id, label)
            remaining.difference_update(item["id"] for item in found)
    last_id = 0
    while remaining:
        reply = _post("/v1/description-category/attribute/values", {
            "description_category_id": desc_id, "type_id": type_id, "attribute_id": attr_id,
            "language": "RU", "limit": 200, "last_value_id": last_id,
        })
        page = reply["result"]
        remaining.difference_update(item["id"] for item in page)
        if reply.get("has_next") is False:
            break
        if not page or page[-1]["id"] <= last_id or reply.get("has_next") is not True:
            raise ValueError("Ozon 字典分页未完成，请重试")
        last_id = page[-1]["id"]
    return not remaining
