#!/usr/bin/env python3
"""listing_worker：approved → listed，最小上架链路（ROADMAP V1 任务 7）。

    python3 listing_worker.py --pid 2 [--dry-run]

流程：读 spec + listing_edits → 组 /v3/product/import payload
（尺寸 cm→mm、显式主图、类目和属性校验）
→ 核对货号未占用 → 上传已审版本并匿名读回比对
→ import → 轮询 task → 收到有效成功回执才写入正式货号、本店商品 ID，并转为 listed。

新草稿先在本机保存标识，再由店铺共享端预留货号。同一份草稿可在多台电脑取回原号。
单品、批量和 CLI 在导入前认领提交权。收到明确拒收后，重试须确认原尝试的公开编号。
已有任务可用原店铺凭据核对。批次依次处理商品，重启后保留已登记的任务和回执。
"""
import argparse
import hashlib
import json
import os
import re
import sys
import threading
import time
import uuid
import urllib.parse
import urllib.request
from pathlib import Path

import oss2

sys.path.insert(0, str(Path(__file__).parent))
import config
import pipeline as P
import listing_edit as LE
import ozon_client as OC
import offer_ledger as OL
from shared_offer_client import OfferClient, OfferGatewayError, OfferTaskChanged, public_attempt_id, receipt_detail
from shared_offer_legacy_key import LEGACY_NAMESPACE, legacy_draft_id, original_product_key
from config import (OSS_ACCESS_KEY_ID, OSS_ACCESS_KEY_SECRET,
                    OSS_BUCKET, OSS_ENDPOINT)

from runtime import ROOT
_IN_FLIGHT: set[int] = set()
_FLIGHT_LOCK = threading.Lock()
_ACTIVE_BATCH: str | None = None  # 本进程执行中的批次；跨进程归属以 listing_batches.owner_pid 探活为准


class ListingConflict(ValueError):
    """商品正在发布、结果不明或已导入，不能再次提交。"""


class ListingTaskChanged(ListingConflict):
    """界面所选任务已被共享记录中的后继尝试取代。"""


def offer_details(product, metrics: dict) -> tuple[str | None, str | None]:
    record = metrics.get('listing') or {}
    offer = product['offer_id'] if 'offer_id' in product.keys() else None
    shop = product['offer_shop'] if 'offer_shop' in product.keys() else None
    return (offer or record.get('offer_id') or P.legacy_offer_id(product['id'], product['state'], metrics),
            shop or record.get('offer_shop'))


def _settings() -> dict:
    settings = config.pinned_values() or config.snapshot()
    if not settings['OZON_CLIENT_ID'] or not settings['OZON_API_KEY']:
        raise ListingConflict('请先在「连接配置」中填写 Ozon 店铺 API')
    return settings


def _ledger(action, *args, **kwargs):
    try:
        return action(P.DB, *args, **kwargs)
    except OL.LedgerUnavailable as exc:
        raise ListingConflict(str(exc)) from None


def _seller_result(path, body):
    reply = OC._post(path, body)
    result = reply.get('result') if isinstance(reply, dict) else None
    if not isinstance(result, dict) or any(
        obj.get('code', 0) != 0 or obj.get('error') or obj.get('errors') or obj.get('message')
        or obj.get('success', True) is not True for obj in (reply, result)
    ):
        raise ValueError('Ozon 未返回有效的业务结果，请核对平台记录')
    return result


def _shared(action: str, *args, **kwargs):
    settings = _settings()
    try:
        client = OfferClient(settings['OZON_CLIENT_ID'], settings['OZON_API_KEY'])
        return getattr(client, action)(*args, **kwargs)
    except OfferTaskChanged as exc:
        raise ListingTaskChanged(str(exc)) from None
    except OfferGatewayError:
        raise ListingConflict('共享发号服务未确认本次操作，请核对店铺配置与同店上架记录') from None


def _shop() -> str:
    return _settings()['OZON_CLIENT_ID'].lstrip('0')


@config.operation()
def activate_offer_ledger() -> None:
    """首次登记前缀或接回已验证店铺。"""
    _shared('activate')


def _ordered_ids(pids) -> list[int]:
    if (not isinstance(pids, (list, tuple)) or not pids
            or any(type(pid) is not int or not 0 < pid <= 9223372036854775807 for pid in pids)):
        raise ValueError('请选择有效的待上架商品')
    return list(dict.fromkeys(pids))


def _publication_row(c, pid: int):
    row = c.execute('SELECT * FROM products WHERE id=?', (pid,)).fetchone()
    if row is None:
        raise LookupError('商品不存在')
    return row, json.loads(row['metrics_json'] or '{}')


def _reassignable(state: str, metrics: dict, active: bool) -> bool:
    record = metrics.get('listing') or {}
    return (not record.get('draft_id') and not active and state == 'approved' and record.get('stage') == 'failed'
            and bool(record.get('offer_conflict')) and not metrics.get('ozon_product_id')
            and not any(record.get(key) for key in ('ever_submitted', 'task_id', 'product_id')))


def _checked_offer(row, metrics: dict, shop: str, expected: str | None = None) -> str:
    offer, owner = offer_details(row, metrics)
    if not offer or owner != shop or expected is not None and offer != expected:
        raise ListingConflict('货号或目标店铺已变化，请重新准备并核对上架清单')
    if (metrics.get('listing') or {}).get('draft_id'):
        return offer
    attempt = _ledger(OL.verify, shop, row['id'], offer)
    if attempt != (metrics.get('listing') or {}).get('offer_attempt', 0):
        raise ListingConflict('账本的提交记录已更新，请恢复原发布记录并对账')
    return offer


def _local_draft_id(row, metrics):
    draft = (metrics.get('listing') or {}).get('draft_id')
    if draft:
        return draft
    if row['state'] == 'approved' and not offer_details(row, metrics)[0]:
        if origin := original_product_key(row, metrics, namespace='ozon-upgrade-draft-v1'):
            return f'upgrade:{origin}'
    return None


def _require_draft_id(row, metrics):
    draft = _local_draft_id(row, metrics)
    if not draft:
        raise ListingConflict('旧草稿缺少可核验的原身份，请在权威副本核对资料并联系发布方接续')
    return draft


def _new_draft(c, row, metrics, shop, draft):
    record = metrics['listing'] = metrics.get('listing') or {}
    record['draft_id'] = draft
    record['offer_shop'] = shop
    c.execute('UPDATE products SET offer_id=NULL,offer_shop=NULL,metrics_json=?,updated_at=? WHERE id=?',
              (json.dumps(metrics, ensure_ascii=False), P.now(), row['id']))


def _unconfirmed_claim(record):
    return (record.get('stage') in ('submitting', 'uncertain') and record.get('claim_attempt_id')
            and not record.get('product_id') and
            (record.get('confirmed_rejection') and record.get('task_id') and record.get('retry_attempt_id')
             or not any(record.get(key) for key in ('owned_attempt_id', 'ever_submitted', 'task_id'))))


def _preparable(c, pid):
    row, metrics = _publication_row(c, pid)
    active = pid in _IN_FLIGHT or _batch_reserved(c, metrics.get('listing') or {})
    if not (_publish_flags(row['state'], metrics, active)[0] or
            not active and row['state'] == 'approved' and not metrics.get('ozon_product_id')
            and _unconfirmed_claim(metrics.get('listing') or {})):
        raise ListingConflict('所选商品有发布记录待确认或当前不可上架')
    return row, metrics


def _legacy_origin(row, metrics):
    origin = original_product_key(row, metrics)
    if not origin:
        raise ListingConflict('保留原预留货号，请发布方接续并在权威副本核对原商品')
    return {'origin_key': origin}


@config.operation()
def prepare_offers(pids: list[int]) -> dict:
    """确认前预留货号并记录目标店铺，不上传或提交。"""
    ordered = _ordered_ids(pids)
    shop = _shop()
    drafts = []
    with _FLIGHT_LOCK, P.conn() as c:
        c.execute('BEGIN IMMEDIATE')
        for pid in ordered:
            row, metrics = _preparable(c, pid)
            offer, owner = offer_details(row, metrics)
            if owner and owner != shop:
                raise ListingConflict('请切回原目标店铺，再处理该货号')
            record = metrics.get('listing') or {}
            if offer and not record.get('draft_id') and record.get('confirmed_rejection'):
                raise ListingConflict('旧货号已有明确拒收回执，保留原号与回执，请人工核对后再处理')
            if not offer and (not record.get('draft_id') or not owner):
                _new_draft(c, row, metrics, shop, _require_draft_id(row, metrics))
                record = metrics['listing']
            draft = record.get('draft_id')
            proof = {}
            if offer and (not draft or draft.startswith(LEGACY_NAMESPACE)):
                try:
                    original = legacy_draft_id(shop, offer)
                except ValueError:
                    raise ListingConflict('保留原预留货号，请发布方接续') from None
                if draft and draft != original:
                    raise ListingConflict('旧货号的共享绑定与原货号不匹配')
                draft, proof = original, _legacy_origin(row, metrics)
            drafts.append((pid, draft, offer, record.get('claim_attempt_id'), proof))

    # 新标识已持久化；共享端响应一律在本地写事务之外取得，绑定前再入事务核对。
    items = []
    for pid, draft, offer, claim_attempt, proof in drafts:
        retry_attempt = None
        if draft:
            try:
                remote = _shared('get' if offer else 'reserve', draft, **proof)
            except ListingConflict:
                if proof:
                    raise ListingConflict('保留原预留货号，请发布方接续并核验原商品归属') from None
                raise
            with _FLIGHT_LOCK, P.conn() as c:
                c.execute('BEGIN IMMEDIATE')
                row, metrics = _preparable(c, pid)
                record = metrics['listing'] = metrics.get('listing') or {}
                if proof and (remote['offer_id'] != offer or proof != _legacy_origin(row, metrics)):
                    raise ListingConflict('旧货号或原商品已变化，请重新准备并核对上架清单')
                if offer and not record.get('draft_id'):
                    # 写事务内重新核对原店、原号和原商品，才绑定共享草稿。
                    current, owner = offer_details(row, metrics)
                    if current != offer or owner != shop:
                        raise ListingConflict('旧货号或目标店铺已变化，请重新准备并核对上架清单')
                    record.update(draft_id=draft, offer_shop=shop)
                if _unconfirmed_claim(record):
                    if record['claim_attempt_id'] != claim_attempt:
                        raise ListingTaskChanged('原提交记录已变化，请重新加载记录后核对')
                    recheck_rejection = bool(record.get('confirmed_rejection') and record.get('task_id'))
                    original = (remote['state'] == 'failed' and not remote['product_id']
                                and remote['task_id'] == record.get('task_id')
                                and remote['attempt_id'] == record.get('retry_attempt_id')
                                and (remote.get('detail') or {}).get('confirmed_rejection') is True)
                    if not (original if recheck_rejection else remote['state'] == 'reserved'):
                        raise ListingConflict('共享端已有提交权记录，请在同店上架记录核对')
                    record.update(stage='failed' if recheck_rejection else 'interrupted',
                                  claim_attempt_id=None, query_error=None)
                    if not recheck_rejection:
                        record['error'] = None
                if (record.get('draft_id') != draft or record.get('offer_shop') != shop
                        or record.get('offer_id') not in (None, remote['offer_id'])):
                    raise ListingConflict('草稿绑定已变化，请重新准备')
                retry = (record.get('confirmed_rejection') and record.get('task_id') == remote['task_id']
                         and remote['state'] == 'failed')
                if remote['state'] != 'reserved' and not retry:
                    raise ListingConflict('此货号已有提交记录，请在同店上架记录查询原任务')
                if retry:
                    retry_attempt = remote['attempt_id']
                offer = remote['offer_id']
                record['offer_id'] = offer
                if proof:
                    record['origin_key'] = proof['origin_key']
                c.execute('UPDATE products SET metrics_json=?,updated_at=? WHERE id=?',
                          (json.dumps(metrics, ensure_ascii=False), P.now(), pid))
        item = {'pid': pid, 'offer_id': offer}
        if retry_attempt:
            item['retry_attempt_id'] = retry_attempt
        items.append(item)
    return {'items': items, 'shop': shop}


def _local_drafts(shop):
    if not P.DB.is_file():
        return {}
    with P.conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='products'").fetchone():
            return {}
        rows = c.execute("SELECT * FROM products WHERE CASE WHEN json_valid(metrics_json) THEN "
                         "state='approved' OR json_type(metrics_json,'$.listing.draft_id')='text' END")
        drafts = {}
        for row in rows:
            metrics = json.loads(row['metrics_json'])
            if not isinstance(metrics, dict):
                continue
            record = metrics.get('listing') or {}
            if not isinstance(record, dict) or offer_details(row, metrics)[1] not in (None, '', shop):
                continue
            if draft := _local_draft_id(row, metrics):
                if draft.startswith(LEGACY_NAMESPACE) and (not record.get('origin_key')
                        or record['origin_key'] != original_product_key(row, metrics)):
                    continue
                # 多份本地资料绑定同一草稿时，清单不能替用户选中其中一件。
                drafts[draft] = None if draft in drafts else (row['id'], record)
    return drafts


def _local_attempt(record):
    secret = record.get('owned_attempt_id')
    return record.get('attempt_id') or (public_attempt_id(secret) if secret else record.get('retry_attempt_id'))


def _same_attempt(remote, record):
    return (remote['shop'] == record.get('offer_shop') and remote['draft_id'] == record.get('draft_id')
            and remote['offer_id'] == record.get('offer_id') and remote['attempt_id'] == _local_attempt(record))


def _pending_task(remote, record):
    if (record.get('owned_attempt_id') and remote['task_id'] is None
            and remote['state'] in ('submitting', 'uncertain') and _same_attempt(remote, record)):
        return record.get('task_id')


def _report_pending_task(remote, record):
    """先补报同一次尝试持久化的商品证据，再读可能缺少该字段的回执。"""
    secret, task, product = (record.get(key) for key in ('owned_attempt_id', 'task_id', 'product_id'))
    if not secret or not task or not _same_attempt(remote, record):
        return
    if task == remote['task_id'] and product and remote['product_id'] not in (None, product):
        raise ListingConflict('共享回执中的商品 ID 与本机原任务不一致，请核对原记录')
    if _pending_task(remote, record) or (task == remote['task_id'] and product and not remote['product_id']):
        _shared('record', remote['draft_id'], secret, 'uncertain' if product else 'submitted',
                task_id=task, product_id=product)


def _attempt_history(record):
    keys = ('task_id', 'product_id', 'confirmed_rejection', 'error', 'error_codes', 'submitted_card')
    stage = 'failed' if record.get('confirmed_rejection') else record.get('stage')
    return [*(record.get('attempt_history') or []),
            {'attempt_id': _local_attempt(record), 'stage': stage, **{key: record[key] for key in keys if key in record}}]


def _sync_shared_receipt(pid, previous, remote, *, allow_batch=False):
    stage, task, product, attempt = (remote[key] for key in ('state', 'task_id', 'product_id', 'attempt_id'))
    old_task, old_attempt = previous.get('task_id'), _local_attempt(previous)
    successor = bool(old_attempt and attempt != old_attempt)
    old_product = previous.get('product_id')
    if successor and (old_product or previous.get('stage') == 'imported'):
        raise ListingConflict('共享提交已变化，本机保留原回执，请到卖家后台核对')
    if old_task and old_task != task and not successor:
        raise ListingTaskChanged('原任务已变化，请重新加载记录后核对')
    if old_product and product and old_product != product:
        raise ListingConflict('共享回执中的商品 ID 与本机原任务不一致，请核对原记录')
    product = product or old_product
    old_stage = previous.get('stage')
    if not successor and old_stage == 'imported' and stage != 'imported':
        return
    keep_failure = not successor and old_stage == 'failed' and stage in ('submitted', 'uncertain') and not product
    rejected = stage == 'failed' and not product and (remote.get('detail') or {}).get('confirmed_rejection') is True
    if stage == 'failed' and not rejected:
        stage = 'uncertain'
    if keep_failure:
        stage = 'failed'
    error = previous.get('error') if not successor and stage != 'imported' else None
    if rejected and (old_stage != 'failed' and not previous.get('error_codes') or not error):
        error = 'Ozon 已拒绝导入，请核对商品资料。'
    fields = {'attempt_id': attempt, 'task_id': task, 'product_id': product, 'ever_submitted': True,
              'confirmed_rejection': rejected, 'retry_attempt_id': attempt if rejected else None,
              'query_error': None, 'error': error}
    if rejected and previous.get('claim_attempt_id'):
        fields['claim_attempt_id'] = None
    if successor:
        fields.update(attempt_history=_attempt_history(previous), owned_attempt_id=None, claim_attempt_id=None,
                      submitted_card=None, error_codes=None, readback=None, readback_error=None)
    _listing_record(pid, stage, observed_listing=previous, allow_batch=allow_batch,
                    expected_draft=remote['draft_id'], draft_id=remote['draft_id'],
                    offer_id=remote['offer_id'], offer_shop=remote['shop'], **fields)


def _shop_record(remote, local):
    result = {key: remote[key] for key in ('shop', 'draft_id', 'offer_id', 'state', 'attempt_id', 'task_id', 'product_id')}
    result['detail'] = receipt_detail(remote.get('detail'))
    result['local_pid'] = local[0] if local and local[1].get('offer_id') in (None, remote['offer_id']) else None
    if local and not remote['task_id']:
        result['task_id'] = _pending_task(remote, local[1])
    return result


@config.operation()
def shop_offer_records() -> list[dict]:
    records = _shared('list_records')
    local = _local_drafts(_shop())
    return [_shop_record(row, local.get(row['draft_id'])) for row in records]


@config.operation()
def refresh_shop_offer_record(draft_id: str, *, expected_task_id=None, expected_attempt_id=None) -> dict:
    local = _local_drafts(_shop()).get(draft_id)
    remote = _shared('get', draft_id)
    displayed = _shop_record(remote, local)
    _check_selected_task(displayed, expected_task_id, expected_attempt_id)
    if not displayed['task_id']:
        raise ListingConflict('没有可核对的原导入任务号')
    if local:
        _report_pending_task(remote, local[1])
    remote = _shared('refresh', draft_id, expected_task_id=displayed['task_id'],
                     expected_attempt_id=remote['attempt_id'])
    result = _shop_record(remote, local)
    if result['local_pid'] is not None:
        pid, previous = local
        with _FLIGHT_LOCK:
            if pid not in _IN_FLIGHT:
                _sync_shared_receipt(pid, previous, remote)
    return result


def _check_selected_task(record, task_id, attempt_id):
    if (task_id is not None and record['task_id'] != task_id or
            attempt_id is not None and record['attempt_id'] != attempt_id):
        raise ListingTaskChanged('原任务已变化，请重新加载列表后核对')


@config.operation()
def shop_offer_product(draft_id: str, *, expected_task_id, expected_attempt_id=None) -> dict:
    """仅从同店已核实的导入记录读取实际平台商品。"""
    remote = _shared('get', draft_id)
    _check_selected_task(remote, expected_task_id, expected_attempt_id)
    product_id = remote['product_id']
    if remote['state'] != 'imported' or type(product_id) is not int or product_id <= 0:
        raise ListingConflict('缺少已核实的本店商品 ID，请先查询原任务')
    try:
        item = _matched_platform_product(product_id, remote['offer_id'])
        facts = _readback_facts(item, {})
    except ListingConflict:
        raise
    except Exception:
        raise ListingConflict('暂时无法读取 Ozon 商品资料，请检查店铺连接后重试') from None
    return {'name': item.get('name'), 'product_id': str(product_id), 'offer_id': remote['offer_id'],
            **{key: facts[key] for key in ('moderation', 'sale', 'price', 'currency_code', 'is_archived')}}


def reassign_offer(pid: int, *, expected_offer: str | None = None) -> dict:
    """明确确认作废一枚在上传前发现冲突、从未提交的货号。"""
    with _FLIGHT_LOCK, P.conn() as c:
        c.execute('BEGIN IMMEDIATE')
        row, metrics = _publication_row(c, pid)
        active = pid in _IN_FLIGHT or _batch_reserved(c, metrics.get('listing') or {})
        if not _reassignable(row['state'], metrics, active):
            raise ListingConflict('仅可更换已确认未提交且发生占用冲突的货号')
        offer, _ = offer_details(row, metrics)
        if expected_offer is not None and offer != expected_offer:
            raise ListingConflict('货号已变化，请刷新记录后重新确认')
        shop = _shop()
        _checked_offer(row, metrics, shop, offer)
        _ledger(OL.retire, shop, pid, offer)
        metrics.setdefault('offer_history', []).append({'offer_id': offer, 'offer_shop': shop, 'retired_at': P.now()})
        metrics.pop('listing', None)
        _new_draft(c, row, metrics, shop, uuid.uuid4().hex)
    return {'offer_id': prepare_offers([pid])['items'][0]['offer_id'], 'shop': shop}


def _publish_flags(state: str, metrics: dict, active: bool) -> tuple[bool, bool]:
    """(can_publish, can_refresh)：单品状态、列表勾选与批量条目共用同一资格规则。"""
    record = metrics.get('listing') or {}
    attempted = record.get('task_id') or record.get('ever_submitted')
    can_publish = (not active and state == 'approved' and not metrics.get('ozon_product_id')
                   and not record.get('product_id') and not record.get('offer_conflict')
                   and (not attempted or record.get('confirmed_rejection'))
                   and record.get('stage') in (None, 'failed', 'interrupted'))
    can_refresh = bool(not active and record.get('task_id') and
                       (record.get('stage') in ('submitted', 'uncertain') or
                        record.get('stage') == 'failed' and bool(record.get('draft_id')) or
                        not record.get('offer_shop') and record.get('stage') in ('failed', 'imported') or
                        record.get('stage') == 'imported' and (metrics.get('ozon_product_id') or record.get('product_id'))))
    return can_publish, can_refresh


def publication_status(pid: int) -> dict:
    """只读本地状态；页面轮询不触发 Seller API。"""
    with _FLIGHT_LOCK, P.conn() as c:
        row, metrics = _publication_row(c, pid)
        record = metrics.get('listing') or {}
        active = pid in _IN_FLIGHT or _batch_reserved(c, record)
    can_publish, can_refresh = _publish_flags(row['state'], metrics, active)
    offer, shop = offer_details(row, metrics)
    return {'ok': True, 'pid': pid, 'state': row['state'], 'stage': record.get('stage') or 'queued',
            'active': active, 'task_id': record.get('task_id'), 'product_id': metrics.get('ozon_product_id'),
            'error': record.get('query_error') or record.get('error'), 'can_publish': can_publish, 'can_refresh': can_refresh,
            'offer_id': offer, 'offer_shop': shop,
            'retry_attempt_id': record.get('retry_attempt_id') if record.get('confirmed_rejection') else None,
            'can_recover_claim': bool(not active and _unconfirmed_claim(record)),
            'needs_offer': not offer or not record.get('draft_id') or bool(
                record['draft_id'].startswith(LEGACY_NAMESPACE) and not record.get('origin_key')),
            'can_reassign': _reassignable(row['state'], metrics, active)}


def publishable_ids(rows) -> set[int]:
    """列表页可勾选批量上架的商品；与 publication_status.can_publish 完全一致。"""
    with _FLIGHT_LOCK, P.conn() as c:
        busy = set(_IN_FLIGHT)
        if c.execute("SELECT 1 FROM sqlite_master WHERE name='listing_batches'").fetchone():
            for batch in c.execute('SELECT * FROM listing_batches WHERE finished_at IS NULL'):
                if _batch_active(batch):
                    busy.update(it['pid'] for it in json.loads(batch['items_json']))
    return {r['id'] for r in rows
            if _publish_flags(r['state'], json.loads(r['metrics_json'] or '{}'), r['id'] in busy)[0]}


def _claim(pid: int, refresh: bool = False, *, expected: str | None = None, retry_attempt=None, expected_task_id=None):
    # ponytail: 每商品 SQLite CAS + 进程内执行集合；不自动接管重启中断的发布，避免重复导入。
    with _FLIGHT_LOCK, P.conn() as c:
        c.execute('BEGIN IMMEDIATE')
        row, metrics = _publication_row(c, pid)
        record = metrics.get('listing') or {}
        if pid in _IN_FLIGHT or _batch_reserved(c, record):
            raise ListingConflict('此商品正在执行，请等待结果，勿重复提交')
        if refresh:
            if expected_task_id is not None and record.get('task_id') != expected_task_id:
                raise ListingTaskChanged('原任务已变化，请重新加载商品记录后核对')
            if not _publish_flags(row['state'], metrics, False)[1]:
                raise ListingConflict('没有可查询的待确认导入任务')
            _, owner = offer_details(row, metrics)
            if owner and owner != _shop():
                raise ListingConflict('请切回原任务绑定的 Ozon 店铺再查询')
        else:
            if not _publish_flags(row['state'], metrics, False)[0]:
                raise ListingConflict('当前商品不能重复提交；已有任务请查询结果，已导入商品请在卖家后台处理')
            shop = _shop()
            offer = _checked_offer(row, metrics, shop, expected)
            metrics['listing'] = _attempt_record(record, offer, shop, 'validating', retry_attempt_id=retry_attempt)
            changed = c.execute("UPDATE products SET metrics_json=?,updated_at=? WHERE id=? AND state='approved' AND metrics_json IS ?",
                                (json.dumps(metrics, ensure_ascii=False), P.now(), pid, row['metrics_json']))
            if not changed.rowcount:
                raise ListingConflict('商品状态已变化，请刷新后查看')
        c.commit()  # 持久化成功后才标为本进程执行中；提交失败不能残留内存锁。
        _IN_FLIGHT.add(pid)
        return record.get('task_id') if refresh else None


def _attempt_record(previous: dict, offer: str, shop: str, stage: str, *, retry_attempt_id, **fields) -> dict:
    if previous.get('draft_id'):
        required = previous.get('retry_attempt_id') if previous.get('confirmed_rejection') else None
        if required != retry_attempt_id or previous.get('confirmed_rejection') and not required:
            raise ListingConflict('原拒收尝试已变化，请重新核对并明确确认本次重试')
    return {'stage': stage, 'started_at': P.now(), 'updated_at': P.now(),
            'offer_id': offer, 'offer_shop': shop, **fields,
            'retry_attempt_id': retry_attempt_id,
            **{key: previous[key] for key in ('draft_id', 'origin_key', 'task_id', 'attempt_id', 'owned_attempt_id',
                                              'attempt_history', 'submitted_card', 'error_codes', 'error') if key in previous},
            'offer_attempt': previous.get('offer_attempt', 0),
            'ever_submitted': bool(previous.get('ever_submitted') or previous.get('task_id')),
            'confirmed_rejection': bool(previous.get('confirmed_rejection'))}


def _release(pid: int) -> None:
    with _FLIGHT_LOCK:
        _IN_FLIGHT.discard(pid)


@config.operation()
def start_listing(pid: int, *, refresh: bool = False, expected_offer: str | None = None,
                  expected_retry_attempt_id: str | None = None, expected_task_id: int | None = None) -> dict:
    """显式操作后才启动；HTTP 与 CLI 共用发布防重检查。"""
    settings = _settings()
    if not refresh and expected_offer is None:
        expected_offer = prepare_offers([pid])['items'][0]['offer_id']
    task = _claim(pid, refresh, expected=expected_offer, retry_attempt=expected_retry_attempt_id,
                  expected_task_id=expected_task_id)

    def run():
        config.pin_operation(settings)
        try:
            if refresh:
                _check_import(pid, wait=False, expected_task_id=task)
                _query_note(pid, task, None)
            else:
                _publish(pid)
        except Exception as exc:
            if refresh:
                message = (str(exc) if isinstance(exc, ListingConflict) else
                           '原导入任务查询未完成，请检查店铺连接后重试。')
                _query_note(pid, task, message)
        finally:
            _release(pid)
    try:
        threading.Thread(target=run, name=f'listing-{pid}', daemon=True).start()
    except Exception:
        _release(pid)
        if not refresh:
            _listing_record(pid, 'failed', error='发布线程未能启动，未上传或提交；可重新确认。')
        raise RuntimeError('无法启动发布任务，请稍后重试') from None
    return {'ok': True, 'pid': pid, 'message': '已开始查询原导入任务' if refresh else '已确认，开始上传图片并提交 Ozon'}


def _query_note(pid, task, message):
    with P.conn() as c:
        _, metrics = _publication_row(c, pid)
    record = metrics.get('listing') or {}
    if record.get('task_id') == task and record.get('query_error') != message:
        _listing_record(pid, record['stage'], observed_listing=record, query_error=message)


_BATCH_TABLE = """
CREATE TABLE IF NOT EXISTS listing_batches (
    batch_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    owner_pid INTEGER NOT NULL,
    items_json TEXT NOT NULL,
    results_json TEXT NOT NULL DEFAULT '{}',
    finished_at TEXT
)
"""


def _batch_active(row) -> bool:
    """须持有 _FLIGHT_LOCK。owner 进程存活即视为活跃；PID 复用宁可阻止重提，不自动接管。"""
    if row['finished_at'] is not None:
        return False
    if row['owner_pid'] == os.getpid():
        return _ACTIVE_BATCH == row['batch_id']
    if sys.platform == 'win32':
        return True  # ponytail: Windows 无可靠 kill(0) 探活；保守视为存活
    try:
        os.kill(row['owner_pid'], 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True  # 存活或无权限（PermissionError）都保守视为存活


def _batch_reserved(c, record: dict) -> bool:
    batch_id = record.get('batch_id')
    if not batch_id:
        return False
    row = c.execute('SELECT * FROM listing_batches WHERE batch_id=?', (batch_id,)).fetchone()
    return bool(row and _batch_active(row))


def _interrupt_batch(c, batch) -> dict:
    """在同一写事务中结算已退出的 owner；不重提，也不覆盖后续批次的商品记录。"""
    results = json.loads(batch['results_json'])
    if batch['finished_at'] is not None:
        return results
    for it in json.loads(batch['items_json']):
        pid = it['pid']
        if str(pid) in results:
            continue
        row = c.execute('SELECT metrics_json FROM products WHERE id=?', (pid,)).fetchone()
        metrics = json.loads(row['metrics_json'] or '{}') if row else {}
        record = metrics.get('listing') or {}
        stage = record.get('stage')
        if record.get('batch_id') != batch['batch_id']:
            results[str(pid)] = {'stage': 'uncertain', 'task_id': None, 'product_id': None,
                                 'error': '商品记录已变化，请查看商品详情核对原批次结果。'}
        elif (stage in ('imported', 'failed', 'interrupted', 'submitting', 'submitted', 'uncertain')
                or record.get('task_id')):
            results[str(pid)] = {'stage': stage or 'uncertain', 'task_id': record.get('task_id'),
                                 'product_id': metrics.get('ozon_product_id'), 'error': record.get('error')}
        else:
            error = '批量发布已中断，未提交导入；可重新确认后上架。'
            results[str(pid)] = {'stage': 'interrupted', 'task_id': None, 'product_id': None, 'error': error}
            metrics['listing'] = {**record, 'stage': 'interrupted', 'error': error, 'updated_at': P.now()}
            c.execute('UPDATE products SET metrics_json=?,updated_at=? WHERE id=?',
                      (json.dumps(metrics, ensure_ascii=False), P.now(), pid))
    c.execute('UPDATE listing_batches SET results_json=?, finished_at=? WHERE batch_id=?',
              (json.dumps(results, ensure_ascii=False), P.now(), batch['batch_id']))
    return results


def _batch_result(batch_id: str, pid: int) -> None:
    """终态快照写入批次历史；商品此后重试/查询不改写本记录。"""
    with P.conn() as c:
        row = c.execute('SELECT metrics_json FROM products WHERE id=?', (pid,)).fetchone()
    metrics = json.loads(row['metrics_json'] or '{}')
    record = metrics.get('listing') or {}
    result = {'stage': record.get('stage') or 'failed', 'task_id': record.get('task_id'),
              'product_id': metrics.get('ozon_product_id'), 'error': record.get('error')}
    with P.conn() as c:
        c.execute('BEGIN IMMEDIATE')
        results = json.loads(c.execute('SELECT results_json FROM listing_batches WHERE batch_id=?',
                                       (batch_id,)).fetchone()['results_json'])
        results[str(pid)] = result
        c.execute('UPDATE listing_batches SET results_json=? WHERE batch_id=?',
                  (json.dumps(results, ensure_ascii=False), batch_id))


@config.operation()
def start_batch(pids: list[int], *, expected_offers=None, expected_retry_attempt_ids=None) -> dict:
    """核对整批确认清单，按顺序执行单品发布并保存各项结果。"""
    global _ACTIVE_BATCH
    ordered = _ordered_ids(pids)
    if expected_offers is None:
        expected_offers = [it['offer_id'] for it in prepare_offers(ordered)['items']]
    if len(expected_offers) != len(ordered) or not all(expected_offers):
        raise ListingConflict('请重新准备并核对批量上架清单')
    retries = [None] * len(ordered) if expected_retry_attempt_ids is None else expected_retry_attempt_ids
    if len(retries) != len(ordered):
        raise ListingConflict('请重新核对整批原拒收尝试')
    settings = _settings()
    shop = _shop()
    batch_id = uuid.uuid4().hex
    with _FLIGHT_LOCK:
        if _ACTIVE_BATCH is not None:
            raise ListingConflict('已有批量上架任务正在执行，请等待完成')
        items = []
        with P.conn() as c:
            c.execute('BEGIN IMMEDIATE')
            c.execute(_BATCH_TABLE)
            for stale in c.execute('SELECT * FROM listing_batches WHERE finished_at IS NULL').fetchall():
                if _batch_active(stale):
                    raise ListingConflict('已有批量上架任务正在执行，请等待完成')
                _interrupt_batch(c, stale)
            for pid, expected, retry in zip(ordered, expected_offers, retries):
                row, metrics = _publication_row(c, pid)
                if pid in _IN_FLIGHT:
                    raise ListingConflict('此商品正在执行，请等待结果，勿重复提交')
                if not _publish_flags(row['state'], metrics, False)[0]:
                    raise ListingConflict('当前商品不能重复提交；已有任务请查询结果，已导入商品请在卖家后台处理')
                offer = _checked_offer(row, metrics, shop, expected)
                metrics['listing'] = _attempt_record(metrics.get('listing') or {}, offer, shop,
                                                     'batch_queued', retry_attempt_id=retry, batch_id=batch_id)
                changed = c.execute("UPDATE products SET metrics_json=?,updated_at=? WHERE id=?"
                                    " AND state='approved' AND metrics_json IS ?",
                                    (json.dumps(metrics, ensure_ascii=False), P.now(), pid, row['metrics_json']))
                if not changed.rowcount:
                    raise ListingConflict('商品状态已变化，请刷新后查看')
                items.append({'pid': pid, 'offer_id': offer, 'offer_shop': shop,
                              'title': metrics.get('ozon_title') or metrics.get('queryCn') or row['query']})
            c.execute('INSERT INTO listing_batches(batch_id,created_at,owner_pid,items_json,results_json)'
                      ' VALUES(?,?,?,?,?)', (batch_id, P.now(), os.getpid(),
                                            json.dumps(items, ensure_ascii=False), '{}'))
        _IN_FLIGHT.update(ordered)
        _ACTIVE_BATCH = batch_id

    def run():
        global _ACTIVE_BATCH
        config.pin_operation(settings)
        try:
            for pid in ordered:
                _listing_record(pid, 'validating')
                try:
                    _publish(pid)
                except Exception:
                    pass  # 受控诊断已由执行函数持久化；失败/待确认继续下一件，不自动重试。
                _batch_result(batch_id, pid)
            with _FLIGHT_LOCK, P.conn() as c:
                c.execute('UPDATE listing_batches SET finished_at=? WHERE batch_id=? AND finished_at IS NULL',
                          (P.now(), batch_id))
                c.commit()
                _ACTIVE_BATCH = None
                _IN_FLIGHT.difference_update(ordered)
        except Exception:
            pass  # 本地持久化失败则停止队列；状态读取会结算未执行项，不以缺失回执冒充完成。
        finally:
            with _FLIGHT_LOCK:
                if _ACTIVE_BATCH == batch_id:
                    _ACTIVE_BATCH = None
                    _IN_FLIGHT.difference_update(ordered)

    try:
        threading.Thread(target=run, name=f'listing-batch-{batch_id}', daemon=True).start()
    except Exception:
        with _FLIGHT_LOCK:
            try:
                error = '批量发布线程未能启动，未上传或提交；可重新确认。'
                results = {}
                for pid in ordered:
                    _listing_record(pid, 'failed', error=error)
                    results[str(pid)] = {'stage': 'failed', 'task_id': None, 'product_id': None, 'error': error}
                with P.conn() as c:
                    c.execute('UPDATE listing_batches SET results_json=?, finished_at=? WHERE batch_id=?',
                              (json.dumps(results, ensure_ascii=False), P.now(), batch_id))
            finally:
                _ACTIVE_BATCH = None
                _IN_FLIGHT.difference_update(ordered)
        raise RuntimeError('无法启动批量任务，请稍后重试') from None
    return batch_status(batch_id)


def batch_status(batch_id: str | None = None) -> dict:
    """只读批次视图，不触发上传/导入/刷新。owner 已退出时把未提交项本地结算为 interrupted；表不存在返回 batch:null 且不改库。"""
    with _FLIGHT_LOCK, P.conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='listing_batches'").fetchone():
            if batch_id is not None:
                raise LookupError('批量任务不存在')
            return {'ok': True, 'batch': None}
        c.execute('BEGIN IMMEDIATE')
        row = (c.execute('SELECT * FROM listing_batches ORDER BY rowid DESC LIMIT 1').fetchone()
               if batch_id is None else
               c.execute('SELECT * FROM listing_batches WHERE batch_id=?', (batch_id,)).fetchone())
        if row is None:
            if batch_id is None:
                return {'ok': True, 'batch': None}
            raise LookupError('批量任务不存在')
        items_spec = json.loads(row['items_json'])
        results = json.loads(row['results_json'])
        active = _batch_active(row)
        if row['finished_at'] is None and not active:
            results = _interrupt_batch(c, row)
        busy = set(_IN_FLIGHT)
        if active:
            busy.update(it['pid'] for it in items_spec)
        prows = {r['id']: r for r in c.execute(
            f"SELECT id,state,metrics_json FROM products WHERE id IN ({','.join('?' * len(items_spec))})",
            [it['pid'] for it in items_spec])}
    items = []
    counts = {'imported': 0, 'failed': 0, 'uncertain': 0, 'interrupted': 0}
    for it in items_spec:
        pid = it['pid']
        prow = prows.get(pid)
        metrics = json.loads(prow['metrics_json'] or '{}') if prow else {}
        record = metrics.get('listing') or {}
        res = results.get(str(pid))
        if res is None:
            res = {'stage': record.get('stage') or 'batch_queued', 'task_id': record.get('task_id'),
                   'product_id': metrics.get('ozon_product_id'), 'error': record.get('error')}
        else:
            counts[res['stage'] if res['stage'] in ('imported', 'failed', 'interrupted') else 'uncertain'] += 1
        can_publish, can_refresh = _publish_flags(prow['state'], metrics, pid in busy) if prow else (False, False)
        items.append({'pid': pid, 'title': it['title'], 'stage': res['stage'],
                      'offer_id': it.get('offer_id') or P.legacy_offer_id(pid, '', {'listing': res}),
                      'offer_shop': it.get('offer_shop'),
                      'active': active and str(pid) not in results,
                      'task_id': res['task_id'], 'product_id': res['product_id'], 'error': res['error'],
                      'can_publish': can_publish, 'can_refresh': can_refresh,
                      'moderation': (record.get('readback') or {}).get('moderation'),
                      'sale': (record.get('readback') or {}).get('sale')})
    return {'ok': True, 'batch': {'batch_id': row['batch_id'], 'created_at': row['created_at'], 'active': active,
                                  'total': len(items_spec), 'completed': len(results), **counts, 'items': items}}


def build_item(offer_id: str | None, definitions: list[dict], spec: dict, edits: dict,
               image_urls: list[str]) -> dict:
    """组 import item（纯函数，便于测试）。缺必填直接 ValueError，不带病上架。"""
    if not image_urls:
        raise ValueError("无公网图片，不上架")
    error = LE.validate(edits, complete=True)
    if error:
        raise ValueError(error)
    dims, weight, pricing = edits["dimensions_cm"], edits["weight_g"], edits["pricing"]
    desc_id, type_id = OC.parse_category_ids(spec.get("_meta", {}).get("categoryId", ""))
    attrs = LE.import_attributes(definitions, edits)
    return {
        "offer_id": offer_id,
        "name": edits["ozon_title"],
        "description_category_id": desc_id,
        "type_id": type_id,
        "currency_code": "CNY",
        "vat": "0",
        "price": str(pricing["price_cny"]),
        **({"old_price": str(pricing["old_price_cny"])} if pricing.get("old_price_cny") else {}),
        "depth": round(dims["length"] * 10),
        "width": round(dims["width"] * 10),
        "height": round(dims["height"] * 10),
        "dimension_unit": "mm",
        "weight": round(weight),
        "weight_unit": "g",
        "attributes": attrs,
        "primary_image": image_urls[0],
        "images": image_urls[1:],
    }


def upload_images(pid: int, metrics: dict) -> list[str]:
    """上传冻结版本，逐张匿名读回同一内容后才能提交 Ozon。"""
    manifest = metrics.get("reviewed_listing") or {}
    versions = manifest.get("images") or []
    files = LE.slot_images(metrics)
    if not versions or [f.name for f in files] != [v["name"] for v in versions]:
        raise ValueError("套图已变化，请重新图审")
    auth = oss2.Auth(config.current("OSS_ACCESS_KEY_ID") or OSS_ACCESS_KEY_ID,
                     config.current("OSS_ACCESS_KEY_SECRET") or OSS_ACCESS_KEY_SECRET)
    bucket = oss2.Bucket(auth, f"https://{config.current('OSS_ENDPOINT') or OSS_ENDPOINT}",
                         config.current("OSS_BUCKET") or OSS_BUCKET)
    urls = LE.manifest_urls(pid, manifest)
    for path, version, url in zip(files, versions, urls, strict=True):
        data, mime = LE.image_bytes(path)
        digest = version["sha256"]
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"{path.name} 已变化，请重新图审")
        key = f"ozon-listing/{pid}/{digest}/{path.name}"
        bucket.put_object(key, data, headers={"Content-Type": mime})
        try:
            with urllib.request.urlopen(url, timeout=20) as response:
                public_bytes = response.read(len(data) + 1)
                if response.status != 200 or public_bytes != data:
                    raise ValueError
        except (OSError, ValueError):
            raise ValueError(f"{path.name} 的公网地址不可读取或图片内容已变化，请检查 OSS") from None
    return urls


def _listing_record(pid: int, stage: str, *, expected_task=None, confirmed_shop=None, observed_listing=None,
                    expected_draft=None, allow_batch=False, verify_rejection=False, **fields) -> None:
    """独立发布程序与工作台共用持久化记录；不保存凭据或上游响应体。"""
    with P.conn() as c:
        c.execute('BEGIN IMMEDIATE')
        row, metrics = _publication_row(c, pid)
        record = metrics.get('listing') or {}
        if observed_listing is not None and (record != observed_listing or not allow_batch and _batch_reserved(c, record)):
            return
        if expected_draft is not None and _local_draft_id(row, metrics) != expected_draft:
            raise ListingTaskChanged('本机原草稿已变化，请重新加载记录后核对')
        if expected_draft and expected_draft.startswith(LEGACY_NAMESPACE) and (
                not record.get('origin_key') or record['origin_key'] != original_product_key(row, metrics)):
            raise ListingTaskChanged('旧货号的原商品已变化，请重新核验归属')
        if expected_task is not None and record.get('task_id') != expected_task:
            raise ListingConflict('原任务已变化，忽略过期平台回复')
        if (expected_task is not None and record.get('draft_id') and record.get('stage') in ('imported', 'failed')
                and stage != record['stage']):
            raise ListingConflict('原任务已有确认结果，忽略过期平台回复')
        if confirmed_shop:
            offer, owner = offer_details(row, metrics)
            if owner and owner != confirmed_shop:
                raise ListingConflict('原任务店铺已变化，忽略过期平台回复')
            fields.update(offer_id=offer, offer_shop=confirmed_shop)
        if record.get('product_id') and fields.get('product_id') is None and expected_task is not None:
            fields.pop('product_id', None)
        metrics['listing'] = {**record, **fields, 'stage': stage, 'updated_at': P.now()}
        if stage == 'imported' and fields.get('product_id'):
            c.execute('UPDATE products SET offer_id=?,offer_shop=? WHERE id=?',
                      (fields['offer_id'], fields['offer_shop'], pid))
            metrics['ozon_product_id'] = fields['product_id']
            if row['state'] == 'approved':
                P._event(c, pid, 'approved', 'listed', f"Ozon 导入成功 product_id={fields['product_id']}（在售未核实）")
                c.execute("UPDATE products SET state='listed' WHERE id=? AND state='approved'", (pid,))
        c.execute('UPDATE products SET metrics_json=?,updated_at=? WHERE id=?',
                  (json.dumps(metrics, ensure_ascii=False), P.now(), pid))
    saved = metrics['listing']
    if observed_listing is not None or not saved.get('draft_id'):
        return
    if (saved.get('owned_attempt_id') and not saved.get('claim_attempt_id') and not verify_rejection
            and stage in ('submitted', 'uncertain')):
        _shared('record', saved['draft_id'], saved['owned_attempt_id'], stage,
                task_id=saved.get('task_id'), product_id=saved.get('product_id'))
    elif stage == 'imported' and record.get('stage') != 'imported' or verify_rejection:
        # 本机先落证据。终态由共享端按原任务独立查询后确认。
        remote = _shared('get', saved['draft_id'])
        _report_pending_task(remote, saved)
        remote = _shared('refresh', saved['draft_id'], expected_task_id=saved['task_id'],
                         expected_attempt_id=_local_attempt(saved))
        _sync_shared_receipt(pid, saved, remote, allow_batch=True)


@config.operation()
def list_product(pid: int, dry_run: bool = False, *, expected_retry_attempt_id=None) -> dict:
    if dry_run:
        return _publish(pid, dry_run=True)
    expected = prepare_offers([pid])['items'][0]['offer_id']
    _claim(pid, expected=expected, retry_attempt=expected_retry_attempt_id)
    try:
        return _publish(pid)
    finally:
        _release(pid)


def _readback_note(pid: int, task_id, shop: str, product_id: int, note: str) -> dict:
    """读回失败或对账不一致时保留已导入绑定，只记录受控说明；不改阶段、不重提。"""
    _listing_record(pid, 'imported', expected_task=task_id, confirmed_shop=shop,
                    product_id=product_id, readback_error=note)
    return {'product_id': product_id, 'readback': False}


def _matched_platform_product(product_id, offer):
    info = OC._post('/v3/product/info/list', {'product_id': [str(product_id)]})
    items = info.get('items')
    matches = ([it for it in items if isinstance(it, dict) and type(it.get('id')) is int and it['id'] == product_id]
               if isinstance(items, list) else [])
    if len(matches) != 1:
        raise ListingConflict('平台商品资料未返回唯一匹配的本店商品 ID，请到卖家后台核对。')
    if matches[0].get('offer_id') != offer:
        raise ListingConflict('平台商品资料中的货号与本地绑定不一致，请到卖家后台核对。')
    return matches[0]


def _readback_product(pid: int, product_id: int, offer: str, shop: str, task_id, metrics: dict,
                      receipt_errors=()) -> dict:
    """按本店商品 ID 读回官方商品资料，核对货号后保存审核与在售事实；只读，不写 Seller API。
    原任务严重错误优先判拒审，即使商品回读暂失败或未反映。"""
    receipt_errors = list(receipt_errors)
    receipt_serious = any(e['level'] != 'warning' for e in receipt_errors)
    facts, note = None, None
    try:
        facts = _readback_facts(_matched_platform_product(product_id, offer), metrics)
    except ListingConflict as exc:
        note = str(exc)
    except Exception as exc:
        note = f'{type(exc).__name__}：读取平台商品资料失败，保留上次读回结果。'
    if facts is None:
        if receipt_serious:
            facts = {'checked_at': P.now(), 'product_id': product_id, 'offer_id': offer,
                     'errors': receipt_errors, 'moderation': 'declined', 'sale': 'not_selling',
                     'moderate_status': None, 'images': [], 'primary_image': None,
                     'category_match': None, 'media_match': 'unknown', 'primary_match': 'unknown'}
            _listing_record(pid, 'imported', expected_task=task_id, confirmed_shop=shop,
                            product_id=product_id, readback=facts, readback_error=note, error=None)
        else:
            _listing_record(pid, 'imported', expected_task=task_id, confirmed_shop=shop,
                            product_id=product_id, readback_error=note)
        return {'product_id': product_id, 'readback': False}
    if receipt_errors:
        facts['errors'] = _merge_errors(facts.get('errors') or [], receipt_errors)
    if receipt_serious:
        facts['moderation'], facts['sale'] = 'declined', 'not_selling'
    _listing_record(pid, 'imported', expected_task=task_id, confirmed_shop=shop,
                    product_id=product_id, readback=facts, readback_error=None, error=None)
    return {'product_id': product_id, 'readback': True}


def _readback_errors(raw) -> list[dict]:
    out = []
    for e in raw or []:
        if not isinstance(e, dict):
            continue
        level = e.get('level')
        norm = ('warning' if level == 'ERROR_LEVEL_WARNING'
                else 'error' if level in ('ERROR_LEVEL_ERROR', 'ERROR_LEVEL_INTERNAL') else 'unknown')
        texts = e.get('texts') or {}
        message = texts.get('message') or texts.get('description') or texts.get('short_description') or ''
        code = str(e.get('code') or '')
        out.append({'code': code if re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', code) else '',
                    'level': norm, 'message': str(message)[:300], 'attribute_id': e.get('attribute_id')})
    return out


def _receipt_errors(raw) -> list[dict]:
    """原导入任务回执错误（level 为小写字符串）；非 warning 一律按严重处理。"""
    out = []
    for e in raw or []:
        if not isinstance(e, dict):
            out.append({'code': '', 'level': 'error', 'message': str(e)[:300], 'attribute_id': None})
            continue
        code = str(e.get('code') or '')
        message = e.get('message') or e.get('description') or ''
        out.append({'code': code if re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', code) else '',
                    'level': 'warning' if e.get('level') == 'warning' else 'error',
                    'message': str(message)[:300], 'attribute_id': e.get('attribute_id')})
    return out


def _merge_errors(*groups) -> list[dict]:
    seen, out = set(), []
    for e in [e for group in groups for e in group]:
        key = (e.get('code'), e.get('message'))
        if key not in seen:
            seen.add(key)
            out.append(e)
    return out


_OZON_CDN_SUFFIXES = ('.ozone.ru', '.ozon.ru')


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # 读回禁止重定向，避免被引向任意主机


_CDN_OPENER = urllib.request.build_opener(_NoRedirect)


def _content_sha(url) -> str | None:
    """复用 content-addressed 上传 URL 路径里的已审 SHA-256，不再下载提交图。"""
    if not isinstance(url, str):
        return None
    match = re.search(r'/([0-9a-f]{64})(?:/|$)', urllib.parse.urlsplit(url).path)
    return match.group(1) if match else None


def _cdn_identity(url) -> str | None:
    # ponytail: 每次显式读回按 CDN URL 各取一次字节；读回频繁时再按 revision 缓存。
    """仅匿名读取 HTTPS Ozon CDN 图片字节做 SHA-256；禁重定向、禁非 CDN 主机、禁凭据。"""
    if not isinstance(url, str):
        return None
    try:
        parts = urllib.parse.urlsplit(url)
        if (parts.scheme != 'https' or parts.username or parts.password or parts.port not in (None, 443)
                or not parts.hostname or not parts.hostname.endswith(_OZON_CDN_SUFFIXES)):
            return None
    except ValueError:
        return None
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'ozon-pipeline-readback'})
        with _CDN_OPENER.open(req, timeout=30) as resp:
            data = resp.read(20_000_001)
        return hashlib.sha256(data).hexdigest() if len(data) <= 20_000_000 else None
    except Exception:
        return None


def _compare_image(submitted, readback) -> str:
    if not submitted or not readback:
        return 'unknown'
    if submitted == readback:
        return 'matched'
    a, b = _content_sha(submitted), _cdn_identity(readback)
    if a and b:
        return 'matched' if a == b else 'mismatch'
    return 'unverifiable'


def _compare_images(submitted: list, readback: list) -> str:
    if not submitted and not readback:
        return 'unknown'
    if len(submitted) != len(readback):
        return 'mismatch'
    results = [_compare_image(s, r) for s, r in zip(submitted, readback)]
    if 'mismatch' in results:
        return 'mismatch'
    if all(r == 'matched' for r in results):
        return 'matched'
    return 'unverifiable'


def _readback_facts(item: dict, metrics: dict) -> dict:
    """从官方商品资料提取审核与在售事实；审核、在售、媒体核对各自独立，不互相冒充。"""
    statuses = item.get('statuses') or {}
    visibility = item.get('visibility_details') or {}
    images = [u for u in item.get('images') or [] if isinstance(u, str) and u]
    primary_list = [u for u in item.get('primary_image') or [] if isinstance(u, str) and u]
    primary = primary_list[0] if primary_list else (images[0] if images else None)
    if primary and (not images or images[0] != primary):
        images.insert(0, primary)
    errors = _readback_errors(item.get('errors'))
    serious = any(e['level'] != 'warning' for e in errors)
    moderate = statuses.get('moderate_status')
    if moderate == 'approved' and not serious:
        moderation = 'approved'
    elif moderate == 'declined' or serious:
        moderation = 'declined'
    elif moderate in ('pending', 'moderating'):
        moderation = 'pending'
    else:
        moderation = 'unknown'
    record = metrics.get('listing') or {}
    submitted = record.get('submitted_card') or metrics.get('submitted_card') or {}
    desc_id, type_id = item.get('description_category_id'), item.get('type_id')
    category_match, media_match, primary_match = None, 'unknown', 'unknown'
    if submitted:
        if desc_id and type_id:
            category_match = (submitted.get('description_category_id') == desc_id
                              and submitted.get('type_id') == type_id)
        sub_images = submitted.get('images') or []
        sub_primary = submitted.get('primary_image') or (sub_images[0] if sub_images else None)
        if sub_primary and (not sub_images or sub_images[0] != sub_primary):
            sub_images = [sub_primary, *sub_images]
        media_match = _compare_images(sub_images, images)
        primary_match = _compare_image(sub_primary, primary)
    # 有提交快照但类目/图序/主图不一致或无法核对：可显示平台原审核，但业务不计已确认在售。
    version_conflict = bool(submitted) and (category_match is not True
                                            or media_match != 'matched' or primary_match != 'matched')
    availabilities = [a for a in item.get('availabilities') or [] if isinstance(a, dict)]
    avail_states = [a['availability'] for a in availabilities
                    if a.get('availability') in ('AVAILABLE', 'HIDDEN', 'UNAVAILABLE')]
    available = 'AVAILABLE' in avail_states
    has_price, has_stock = visibility.get('has_price'), visibility.get('has_stock')
    archived = bool(item.get('is_archived') or item.get('is_autoarchived'))
    if moderation in ('declined', 'pending') or archived or statuses.get('is_created') is False:
        sale = 'not_selling'
    elif moderation != 'approved' or version_conflict:
        sale = 'unknown'
    elif has_price is True and has_stock is True and available and statuses.get('is_created') is True:
        sale = 'selling'
    elif has_price is False or has_stock is False or (avail_states and not available):
        sale = 'ready'
    else:
        sale = 'unknown'
    stock_rows = [s for s in (item.get('stocks') or {}).get('stocks') or [] if isinstance(s, dict)]
    sources = [s for s in item.get('sources') or [] if isinstance(s, dict)]
    return {
        'checked_at': P.now(), 'product_id': item.get('id'), 'offer_id': item.get('offer_id'),
        'description_category_id': desc_id, 'type_id': type_id,
        'images': images, 'primary_image': primary,
        'moderation': moderation, 'moderate_status': moderate,
        'validation_status': statuses.get('validation_status'), 'is_created': statuses.get('is_created'),
        'status_name': statuses.get('status_name'), 'status_updated_at': statuses.get('status_updated_at'),
        'errors': errors, 'sale': sale, 'has_price': has_price, 'has_stock': has_stock,
        'availabilities': avail_states, 'available': available,
        'stocks_present': sum(s.get('present') or 0 for s in stock_rows),
        'stocks_reserved': sum(s.get('reserved') or 0 for s in stock_rows),
        'price': item.get('price'), 'currency_code': item.get('currency_code'),
        'shipment_type': next((s.get('shipment_type') for s in sources if s.get('shipment_type')), None),
        'is_archived': archived,
        'category_match': category_match, 'media_match': media_match, 'primary_match': primary_match,
    }


def _check_import(pid: int, *, wait: bool, expected_task_id=None) -> dict:
    with P.conn() as c:
        row, metrics = _publication_row(c, pid)
    record = metrics.get('listing') or {}
    task_id = record['task_id']
    if expected_task_id is not None and task_id != expected_task_id:
        raise ListingTaskChanged('原任务已变化，请重新加载商品记录后核对')
    offer, owner = offer_details(row, metrics)
    shop = _shop()
    if not offer or (owner and owner != shop):
        raise ListingConflict('请切回原任务绑定的 Ozon 店铺再查询')
    if not wait and record.get('draft_id'):
        proof = _legacy_origin(row, metrics) if record['draft_id'].startswith(LEGACY_NAMESPACE) else {}
        remote = _shared('get', record['draft_id'], **proof)
        if (remote['offer_id'] != offer or (remote['task_id'] or _pending_task(remote, record)) != task_id
                or _local_attempt(record) and remote['attempt_id'] != _local_attempt(record)):
            raise ListingTaskChanged('原任务已变化，请重新加载同店上架记录后核对')
        _report_pending_task(remote, record)
        if (record.get('stage') == 'failed' or
                record.get('stage') == 'imported' and remote['state'] != 'imported'):
            remote = _shared('refresh', record['draft_id'], expected_task_id=task_id,
                             expected_attempt_id=remote['attempt_id'])
            _sync_shared_receipt(pid, record, remote)
            if record['stage'] == 'failed':
                return {'task_id': task_id}
    known_product = metrics.get('ozon_product_id') or record.get('product_id')
    readback = record.get('stage') == 'imported' and bool(known_product)
    try:
        for _ in range(24 if wait else 1):
            if wait:
                time.sleep(5)
            result = _seller_result('/v1/product/import/info', {'task_id': task_id})
            items = result.get('items')
            returned_task = result.get('task_id', task_id)
            if (type(returned_task) is not int or returned_task != task_id or not isinstance(items, list)
                    or type(result.get('total', len(items))) is not int or result.get('total', len(items)) != len(items)
                    or any(not isinstance(it, dict) or not isinstance(it.get('offer_id'), str) for it in items)):
                raise ValueError('平台未返回完整的原任务回执')
            matches = [it for it in items if it.get('offer_id') == offer]
            if len(matches) > 1:
                raise ValueError('原任务返回多个匹配货号，需人工核对')
            item = matches[0] if matches else None
            if not item:
                continue
            if known_product and item.get('product_id') != known_product and (readback or item.get('product_id')):
                if readback:
                    return _readback_note(pid, task_id, shop, known_product,
                                          '原任务返回的本店商品 ID 与已导入记录不一致；保留原绑定，请到卖家后台核对。')
                raise ListingConflict('原任务返回的本店商品 ID 不匹配')
            if readback:
                receipt_errors = _receipt_errors(item.get('errors'))
                serious = any(e['level'] != 'warning' for e in receipt_errors)
                if item.get('status') == 'imported' or serious:
                    return _readback_product(pid, known_product, offer, shop, task_id, metrics, receipt_errors)
                return _readback_note(pid, task_id, shop, known_product,
                                      f'原任务回执状态为 {item.get("status") or "未知"}，与已导入记录不一致；保留原绑定，请到卖家后台核对。')
            receipt_errors = item.get('errors', [])
            if not isinstance(receipt_errors, list):
                raise ValueError('平台回执的错误明细格式不完整')
            errors = [e for e in receipt_errors if not isinstance(e, dict) or e.get('level') != 'warning']
            product_id = item.get('product_id')
            if product_id is not None and (type(product_id) is not int or not 0 <= product_id < 2**63):
                raise ValueError('平台回执中的商品 ID 无效')
            if item.get('status') == 'failed' or errors:
                codes = [str(e.get('code', '')) for e in errors if isinstance(e, dict)]
                codes = [code for code in codes if re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', code)]
                rejected = item.get('status') == 'failed' and not known_product and not product_id
                draft = record.get('draft_id')
                stage = 'uncertain' if draft else 'failed'
                message = 'Ozon 已拒绝导入，请核对商品资料。' if rejected else 'Ozon 导入回执存在错误，请核对原任务。'
                if 'description_category_has_no_description_type' in codes:
                    message += '类目与商品类型不匹配；请核对货号是否已被旧商品占用。'
                message += '错误码：' + ', '.join(codes) if codes else ''
                fields = {'product_id': product_id} if product_id else {}
                _listing_record(pid, stage, expected_task=task_id, confirmed_shop=shop,
                                error=message, error_codes=codes, confirmed_rejection=rejected and not draft,
                                verify_rejection=bool(rejected and draft), **fields)
                if not wait:
                    return {'task_id': task_id}
                raise RuntimeError(message)
            if item.get('status') == 'imported':
                if type(product_id) is not int or product_id <= 0:
                    raise ValueError('导入成功回执缺少有效本店商品 ID')
                _listing_record(pid, 'imported', expected_task=task_id, confirmed_shop=shop,
                                product_id=product_id, error=None)
                try:  # 首次导入后尽力读回一遍；失败保留落账成功，可同店铺手动刷新重试。
                    with P.conn() as c:
                        _, fresh = _publication_row(c, pid)
                    _readback_product(pid, product_id, offer, shop, task_id, fresh)
                except Exception:
                    pass
                return {'product_id': product_id}
            if product_id and not known_product and record.get('draft_id'):
                known_product = product_id
                _listing_record(pid, 'uncertain', expected_task=task_id, confirmed_shop=shop,
                                product_id=product_id, error='原任务已有商品 ID，等待最终导入结果。')
        if wait:
            raise TimeoutError('平台尚未返回最终结果；可查询原导入任务，不要重复提交')
        return {'pending': True, 'task_id': task_id}
    except ListingConflict:
        raise
    except Exception as exc:
        if readback:
            return _readback_note(pid, task_id, shop, known_product,
                                  f'{type(exc).__name__}：查询原任务或平台资料失败，保留已导入绑定与上次读回结果。')
        with P.conn() as c:
            latest = c.execute('SELECT metrics_json FROM products WHERE id=?', (pid,)).fetchone()
        if (json.loads(latest['metrics_json'] or '{}').get('listing') or {}).get('stage') not in ('failed', 'uncertain', 'imported'):
            _listing_record(pid, 'uncertain', expected_task=task_id, error=f'{type(exc).__name__}：查询未取得最终结果，请查询原任务或在卖家后台核对。')
        raise


def _publish(pid: int, dry_run: bool = False) -> dict:
    phase = 'validating'
    try:
        with P.conn() as c:
            row, m = _publication_row(c, pid)
        if row['state'] not in ('approved', 'listed'):
            raise ValueError('需先保存并加入上架队列')
        offer, _ = offer_details(row, m)
        if not dry_run:
            record = m.get('listing') or {}
            if not record.get('offer_id'):
                raise ListingConflict('缺少本次确认的上架货号')
            offer = _checked_offer(row, m, _shop(), record['offer_id'])
            draft = record.get('draft_id')
            if not draft:
                raise ListingConflict('旧货号未接回共享发号服务，请重新准备上架后再提交')
            retry_attempt = record.get('retry_attempt_id') if record.get('confirmed_rejection') else None
            proof = _legacy_origin(row, m) if draft.startswith(LEGACY_NAMESPACE) else {}
            remote = _shared('get', draft, **proof)
            if remote['offer_id'] != offer:
                raise ListingConflict('共享草稿与本机货号不匹配，请核对原记录')
            if not (remote['state'] == 'reserved' and retry_attempt is None or
                    remote['state'] == 'failed' and retry_attempt == remote['attempt_id']):
                phase = 'failed'
                if record.get('task_id'):
                    _listing_record(pid, 'failed', attempt_id=_local_attempt(record),
                                    confirmed_rejection=False, retry_attempt_id=None)
                else:
                    _listing_record(pid, 'uncertain', owned_attempt_id=None, task_id=remote['task_id'],
                                    attempt_id=remote['attempt_id'], confirmed_rejection=False, ever_submitted=True,
                                    error='此货号已有其他提交，请查询原任务。')
                raise ListingConflict('此货号已有其他提交，请在同店上架记录核对')
        spec = json.loads((ROOT / m['spec_path']).read_text(encoding='utf-8'))
        edits = spec.get('listing_edits') or {}
        if not edits:
            raise ValueError('未保存上架资料，不能提交')
        manifest = m.get('reviewed_listing')
        if not manifest or LE.review_manifest(m, spec, edits) != manifest:
            raise ValueError('图文未审核或已变化，请重新图审')
        OC.active_listing_category(manifest['category_id'])
        definitions = LE.category_attributes(spec)
        image_urls = LE.manifest_urls(pid, manifest)
        LE.validate_rich_media(edits, image_urls)
        item = build_item(offer, definitions, spec, edits, image_urls)
        LE.validate_dictionary_values(spec, definitions, item['attributes'])
        if dry_run:
            print(json.dumps(item, ensure_ascii=False, indent=1))
            return {"dry_run": True}

        # 定向查货号不受可见性限制，也覆盖已归档商品。
        results = _seller_result('/v3/product/list', {'filter': {'offer_id': [offer], 'visibility': 'ALL'}, 'limit': 1})
        existing = results['items']
        if not isinstance(existing, list) or (not existing and (results.get('total_items') or results.get('total'))):
            raise ListingConflict('无法核对货号占用情况')
        if existing:
            if not any(p.get('offer_id') == offer for p in existing):
                raise ListingConflict('货号查询返回了不匹配的商品')
            message = f"货号 {item['offer_id']} 已在店铺中存在；本入口不会覆盖旧商品，请先核对并使用未占用的货号。"
            phase = 'failed'
            _listing_record(pid, phase, offer_conflict=True, error=message)
            raise ListingConflict(message)

        phase = 'uploading'
        _listing_record(pid, phase)
        if upload_images(pid, m) != image_urls:
            raise ValueError('上传图序与已审媒体版本不匹配，请重新图审')
        if LE.review_manifest(m, spec, edits) != manifest:
            raise ValueError('上传期间图片发生变化，请重新图审')
        secret = uuid.uuid4().hex
        phase = 'claiming'
        _listing_record(pid, 'submitting', claim_attempt_id=secret)
        claimed = _shared('claim', draft, secret, expected_failed_attempt_id=retry_attempt, **proof)
        if not claimed['acquired'] or claimed['offer_id'] != offer:
            raise ListingConflict('未取得本次提交权，请在同店上架记录核对原任务')
        attempt_fields = {'owned_attempt_id': secret, 'claim_attempt_id': None, 'attempt_id': public_attempt_id(secret)}
        phase = 'submitting'
        card = {key: item[key] for key in ('description_category_id', 'type_id', 'images', 'primary_image')}
        history = _attempt_history(record) if record.get('task_id') else record.get('attempt_history')
        _listing_record(pid, phase, ever_submitted=True, confirmed_rejection=False, retry_attempt_id=None,
                        task_id=None, product_id=None, submitted_card=card, attempt_history=history,
                        error=None, error_codes=None, query_error=None, **attempt_fields)
        task_id = _seller_result('/v3/product/import', {'items': [item]}).get('task_id')
        if type(task_id) is not int or not 0 < task_id < 2**63:
            raise ValueError('平台未返回有效的原导入任务号')
        phase = 'submitted'
        _listing_record(pid, phase, task_id=task_id)
        return _check_import(pid, wait=True)
    except Exception as exc:
        if not dry_run and phase not in ('failed', 'submitted'):
            uncertain = phase in ('claiming', 'submitting')
            message = ('发布中断，平台结果待核对；请勿直接重复提交。' if uncertain
                       else '发布未完成，尚未提交导入；请核对商品资料、图片和服务配置。')
            if phase == 'uploading' and isinstance(exc, oss2.exceptions.AccessDenied):
                message = ('阿里云 OSS 拒绝写入商品图，尚未提交 Ozon 导入。请核对当前 AccessKey '
                           '是否允许在目标 Bucket 的 ozon-listing/* 路径执行 oss:PutObject')
                if re.fullmatch(r'[0-9A-Fa-f]{4}-[0-9A-Fa-f]{8}', exc.ec or ''):
                    message += f'，EC {exc.ec}'
                if re.fullmatch(r'[0-9A-Fa-f]{16,64}', exc.request_id or ''):
                    message += f'，RequestId {exc.request_id}'
            elif isinstance(exc, (OC.OzonAPIError, ValueError)):
                message = f'{exc}；{message}'
            message = f'{type(exc).__name__}：{message}'
            if phase == 'claiming' and record.get('confirmed_rejection'):
                _listing_record(pid, 'uncertain', query_error=message)
            else:
                _listing_record(pid, 'uncertain' if uncertain else 'failed', error=message)
        raise


def reopen_review(pid: int) -> None:
    """只退回当前可提交的本地商品，保留货号、回执及防重记录。"""
    with _FLIGHT_LOCK, P.conn() as c:
        c.execute('BEGIN IMMEDIATE')
        row, metrics = _publication_row(c, pid)
        record = metrics.get('listing') or {}
        active = pid in _IN_FLIGHT or _batch_reserved(c, record)
        if not _publish_flags(row['state'], metrics, active)[0]:
            raise ListingConflict('仅可退回未导入且当前未在发布的商品')
        if not record.get('draft_id') and not offer_details(row, metrics)[0]:
            metrics['listing'] = {**record, 'draft_id': _require_draft_id(row, metrics)}
        metrics.pop('reviewed_listing', None)
        c.execute("UPDATE products SET state='review_pending',metrics_json=?,updated_at=? WHERE id=?",
                  (json.dumps(metrics, ensure_ascii=False), P.now(), pid))
        P._event(c, pid, 'approved', 'review_pending', '运营退回重新图审')


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    modes = ap.add_mutually_exclusive_group(required=True)
    modes.add_argument('--pid', type=int)
    modes.add_argument('--activate-offer-ledger', action='store_true', help='登记或接回本店的共享发号记录')
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument('--retry-attempt', help='明确重试时提供同店记录中原拒收尝试的提交编号')
    args = ap.parse_args()
    if args.retry_attempt and (args.dry_run or args.activate_offer_ledger):
        ap.error('--retry-attempt 仅用于确认重试原商品')
    if args.activate_offer_ledger:
        if args.dry_run:
            ap.error('--dry-run 仅可用于 --pid')
        try:
            activate_offer_ledger()
        except (ListingConflict, OC.OzonAPIError) as exc:
            ap.exit(1, f'{exc}\n')
        print('已接入本店的共享发号服务')
    else:
        if not args.dry_run and P.DB.is_file():
            with P.conn() as catalog:
                P._migrate(catalog)
        list_product(args.pid, args.dry_run, expected_retry_attempt_id=args.retry_attempt)
