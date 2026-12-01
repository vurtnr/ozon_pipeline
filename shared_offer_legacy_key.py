"""旧预留在同店共享账本中的稳定草稿标识。"""
import re


LEGACY_NAMESPACE = 'legacy:'


def legacy_draft_id(shop: str, offer_id: str) -> str:
    if not isinstance(shop, str) or not shop or shop != shop.strip():
        raise ValueError('旧货号缺少确定的店铺')
    if (not isinstance(offer_id, str) or not re.fullmatch(r'OZP1-[0-9]{12}', offer_id)
            or offer_id == 'OZP1-000000000000'):
        raise ValueError('旧货号必须是 OZP1- 加十二位有效流水号')
    return f'{LEGACY_NAMESPACE}{shop}:{offer_id}'
