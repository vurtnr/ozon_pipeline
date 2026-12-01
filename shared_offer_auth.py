"""共享发号端的店铺鉴权。登记前，运维须与同店 ERP、表格及手工发号方约定专用前缀。"""
import http.client
import json
from contextlib import closing


class OfferAuthError(RuntimeError):
    """可展示的鉴权或盘点错误，不包含凭据和上游正文。"""


def _shop(client_id: str, api_key: str) -> str:
    if (not isinstance(client_id, str) or not client_id.isascii() or not client_id.isdecimal()
            or not (shop := client_id.lstrip("0")) or not isinstance(api_key, str) or not api_key
            or not api_key.isascii() or not api_key.isprintable() or api_key != api_key.strip()):
        raise OfferAuthError("请提供有效的 Ozon Client ID 和 API Key")
    return shop


def _seller_result(shop, api_key, path, body, operation):
    headers = {"Client-Id": shop, "Api-Key": api_key, "Content-Type": "application/json"}
    # 直连固定 TLS 主机。HTTPSConnection 不会跟随重定向，也不会从环境加载代理或凭据。
    try:
        with closing(http.client.HTTPSConnection("api-seller.ozon.ru", timeout=30)) as conn:
            conn.debuglevel = 0
            conn.request("POST", path, json.dumps(body).encode(), headers)
            with conn.getresponse() as response:
                if response.status != 200:
                    raise OfferAuthError(f"Ozon {operation}请求失败（HTTP {response.status}）")
                payload = json.load(response)
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        payload = None
    result = payload.get("result") if isinstance(payload, dict) else None
    if not isinstance(result, dict):
        raise OfferAuthError(f"无法读取有效的 Ozon {operation}响应")
    for envelope in (payload, result):
        if (envelope.get("code", 0) != 0 or envelope.get("error") or envelope.get("errors")
                or envelope.get("success", True) is not True or envelope.get("message")):
            raise OfferAuthError(f"Ozon {operation}返回业务错误")
    return result


def import_info(client_id, api_key, task_id):
    """使用本次请求的店铺凭据查询已登记的原任务。"""
    return _seller_result(_shop(client_id, api_key), api_key, '/v1/product/import/info',
                          {'task_id': task_id}, '导入任务')


def _product_page(shop: str, api_key: str, visibility: str, cursor: str,
                  limit: int, scanned: int = 0) -> tuple[list, int, str]:
    body = {"filter": {"visibility": visibility}, "last_id": cursor, "limit": limit}
    result = _seller_result(shop, api_key, '/v3/product/list', body, '商品列表')
    items = result.get("items")
    total = result.get("total_items", result.get("total"))
    legacy_total = result.get("total", total)
    next_cursor = result.get("last_id", "")
    if (not isinstance(items, list) or len(items) > limit or type(total) is not int
            or type(legacy_total) is not int or legacy_total != total or scanned + len(items) > total
            or not isinstance(next_cursor, str) or next_cursor != next_cursor.strip()
            or (not items and next_cursor) or (scanned + len(items) < total and (not items or not next_cursor))):
        raise OfferAuthError("Ozon 商品列表分页不完整")
    return items, total, next_cursor


def _product_identity(item: dict, visibility: str) -> tuple[str, int | None]:
    offer = item.get("offer_id") if isinstance(item, dict) else None
    if not isinstance(offer, str) or not offer.strip():
        raise OfferAuthError("Ozon 商品列表缺少有效货号")
    product_id = item.get("product_id")
    if "product_id" in item and (type(product_id) is not int or product_id <= 0):
        raise OfferAuthError("Ozon 商品列表返回无效商品 ID")
    if "archived" in item and item["archived"] is not (visibility == "ARCHIVED"):
        raise OfferAuthError("Ozon 商品归档状态与盘点范围不符")
    return offer, product_id


def authenticate(client_id: str, api_key: str) -> str:
    """由 Ozon 使用两项认证头核验对店内商品列表的访问权，每次请求重新核验。"""
    shop = _shop(client_id, api_key)
    items, _, _ = _product_page(shop, api_key, "ALL", "", 1)
    if items:
        _product_identity(items[0], "ALL")
    return shop


def verify_prefix(client_id: str, api_key: str, prefix: str) -> None:
    """登记前检查普通及归档货号。只读盘点无法替代与店内其他发号方的专用前缀约定。"""
    shop = _shop(client_id, api_key)
    if not isinstance(prefix, str) or not prefix.strip():
        raise OfferAuthError("未提供待盘点的货号前缀")
    prefix = prefix.strip().upper()
    offers = set()
    product_ids = set()
    for visibility in ("ALL", "ARCHIVED"):
        cursor = ""
        scanned = 0
        cursors = set()
        expected_total = None
        while True:
            items, total, cursor = _product_page(shop, api_key, visibility, cursor, 1000, scanned)
            if (expected_total is not None and expected_total != total) or (cursor and cursor in cursors):
                raise OfferAuthError("Ozon 商品分页总数发生变化或游标重复，请重新盘点")
            expected_total = total
            cursors.add(cursor)
            for item in items:
                offer, product_id = _product_identity(item, visibility)
                if offer in offers or product_id in product_ids:
                    raise OfferAuthError("Ozon 商品列表存在重复记录，请重新盘点")
                offers.add(offer)
                if product_id is not None:
                    product_ids.add(product_id)
                if offer.strip().upper().startswith(prefix):
                    raise OfferAuthError("店内已有货号占用此前缀")
            scanned += len(items)
            if scanned == total:
                break
