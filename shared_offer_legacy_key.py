"""旧预留和未占号草稿的跨机原始身份。"""
import hashlib
import json
import re
from pathlib import PurePosixPath
from uuid import UUID

from source_selection import source_key


LEGACY_NAMESPACE = 'legacy:'


def legacy_draft_id(shop: str, offer_id: str) -> str:
    if not isinstance(shop, str) or not shop or shop != shop.strip():
        raise ValueError('旧货号缺少确定的店铺')
    if (not isinstance(offer_id, str) or not re.fullmatch(r'OZP1-[0-9]{12}', offer_id)
            or offer_id == 'OZP1-000000000000'):
        raise ValueError('旧货号必须是 OZP1- 加十二位有效流水号')
    return f'{LEGACY_NAMESPACE}{shop}:{offer_id}'


def original_product_key(row, metrics, *, namespace='ozon-legacy-owner-v1'):
    """从原选源和归档证据识别同一份资料，缺少可区分的历史证据则停发。"""
    source = metrics.get('sourcing') or {}
    if not isinstance(source, dict):
        return None
    choice = source.get('choice_token')
    try:
        choice = UUID(choice).hex if isinstance(choice, str) else None
    except ValueError:
        choice = None
    run = metrics.get('run_id')
    if not choice and not (isinstance(run, str) and re.fullmatch(r'run-\d{8}-\d{6}-\d{6}', run)):
        return None
    source_id = source_key(metrics)
    created, competitor = row['created_at'], row['ozon_id']
    assets, spec = metrics.get('assets_dir'), metrics.get('spec_path')
    if isinstance(assets, str) and assets:
        archive = PurePosixPath(assets.replace('\\', '/'))
    elif isinstance(spec, str) and spec:
        archive = PurePosixPath(spec.replace('\\', '/')).parent
    else:
        return None
    if (not source_id or not created or not competitor or len(archive.parts) < 3
            or archive.parts[:2] != ('data', 'gen') or '..' in archive.parts):
        return None
    parts = (namespace, source_id, created, competitor, archive.as_posix(), None if choice else run)
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()
