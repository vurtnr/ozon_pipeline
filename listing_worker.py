#!/usr/bin/env python3
"""listing_worker：approved → listed，最小上架链路（ROADMAP V1 任务 7）。

    python3 listing_worker.py --pid 2 [--dry-run]

流程：读 spec + listing_edits → 组 /v3/product/import payload
（尺寸 cm→mm、首图=主图、按类目映射属性）
→ 只读核对货号未占用 → 本地 slot 图传阿里云 OSS（公网 URL，Ozon 主动来拉）
→ import → 轮询 task → 收到有效成功回执才写入正式货号、本店商品 ID，并转为 listed。

新货号由独立账本分配。网页确认与 CLI 共用防重：仅 approved 首次/明确失败后可提交；
结果未知先查原任务，货号已存在则拒绝覆盖，已导入商品不在此入口再次更新。不设置库存，不把导入成功当在售。
批量上架 start_batch：整批原子预留后按选择顺序串行复用同一发布链路；批次历史落 listing_batches（含 owner_pid），失败/待确认继续下一件，重启不自动续传。
"""
import argparse
import json
import os
import re
import sys
import threading
import time
import uuid
from pathlib import Path

import oss2

sys.path.insert(0, str(Path(__file__).parent))
import config
import pipeline as P
import listing_edit as LE
import ozon_client as OC
import offer_ledger as OL
from config import (OSS_ACCESS_KEY_ID, OSS_ACCESS_KEY_SECRET,
                    OSS_BUCKET, OSS_ENDPOINT)

from runtime import ROOT
_IN_FLIGHT: set[int] = set()
_FLIGHT_LOCK = threading.Lock()
_ACTIVE_BATCH: str | None = None  # 本进程执行中的批次；跨进程归属以 listing_batches.owner_pid 探活为准


class ListingConflict(ValueError):
    """商品正在发布、结果不明或已导入，不能再次提交。"""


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


def _list_products(body: dict) -> dict:
    return OC._post('/v3/product/list', body)


@config.operation()
def activate_offer_ledger(*, initialize: bool = False) -> None:
    """部署时显式为当前商品库和店铺核对前缀并启用发号。"""
    shop = _settings()['OZON_CLIENT_ID']
    _ledger(OL.activate, shop, _list_products, initialize=initialize)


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
    return (not active and state == 'approved' and record.get('stage') == 'failed'
            and bool(record.get('offer_conflict')) and not metrics.get('ozon_product_id')
            and not any(record.get(key) for key in ('ever_submitted', 'task_id', 'product_id')))


def _checked_offer(row, metrics: dict, shop: str, expected: str | None = None) -> str:
    offer, owner = offer_details(row, metrics)
    if not offer or owner != shop or expected is not None and offer != expected:
        raise ListingConflict('货号或目标店铺已变化，请重新准备并核对上架清单')
    attempt = _ledger(OL.verify, shop, row['id'], offer)
    if attempt != (metrics.get('listing') or {}).get('offer_attempt', 0):
        raise ListingConflict('账本的提交记录已更新，请恢复原发布记录并对账')
    return offer


def _bind_offer(c, row, metrics: dict, shop: str, *, replace: bool = False) -> str:
    pid = row['id']
    old, owner = offer_details(row, metrics)
    record = metrics.get('listing') or {}
    legacy_declined = old and old.startswith('ozp-') and record.get('confirmed_rejection')
    if old and not (replace or legacy_declined):
        return _checked_offer(row, metrics, shop)
    if old:
        if owner and owner != shop:
            raise ListingConflict('请切回原目标店铺，再处理该货号')
        if not old.startswith('ozp-'):
            _ledger(OL.retire, shop, pid, old)
        history = metrics.setdefault('offer_history', [])
        history.append({'offer_id': old, 'offer_shop': owner, 'task_id': record.get('task_id'),
                        'retired_at': P.now()})
        metrics.pop('listing', None)
    offer = _ledger(OL.reserve, shop, pid)
    metrics['listing'] = {**(metrics.get('listing') or {}), 'offer_id': offer, 'offer_shop': shop}
    c.execute('UPDATE products SET offer_id=NULL,offer_shop=NULL,metrics_json=?,updated_at=? WHERE id=?',
              (json.dumps(metrics, ensure_ascii=False), P.now(), pid))
    return offer


def prepare_offers(pids: list[int]) -> dict:
    """确认前预留货号并记录目标店铺，不上传或提交。"""
    ordered = _ordered_ids(pids)
    with _FLIGHT_LOCK, P.conn() as c:
        c.execute('BEGIN IMMEDIATE')
        products = [_publication_row(c, pid) for pid in ordered]
        for row, metrics in products:
            active = row['id'] in _IN_FLIGHT or _batch_reserved(c, metrics.get('listing') or {})
            if not _publish_flags(row['state'], metrics, active)[0]:
                raise ListingConflict('所选商品有发布记录待确认或当前不可上架')
        shop = _settings()['OZON_CLIENT_ID']
        items = [{'pid': row['id'], 'offer_id': _bind_offer(c, row, metrics, shop)}
                 for row, metrics in products]
    return {'items': items, 'shop': shop}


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
        shop = _settings()['OZON_CLIENT_ID']
        offer = _bind_offer(c, row, metrics, shop, replace=True)
    return {'offer_id': offer, 'shop': shop}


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
                        not record.get('offer_shop') and record.get('stage') in ('failed', 'imported')))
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
            'error': record.get('error'), 'can_publish': can_publish, 'can_refresh': can_refresh,
            'offer_id': offer, 'offer_shop': shop,
            'needs_offer': not offer or bool(offer.startswith('ozp-') and record.get('confirmed_rejection')),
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


def _claim(pid: int, refresh: bool = False, *, expected: str | None = None) -> None:
    # ponytail: 每商品 SQLite CAS + 进程内执行集合；不自动接管重启中断的发布，避免重复导入。
    with _FLIGHT_LOCK, P.conn() as c:
        c.execute('BEGIN IMMEDIATE')
        row, metrics = _publication_row(c, pid)
        record = metrics.get('listing') or {}
        if pid in _IN_FLIGHT or _batch_reserved(c, record):
            raise ListingConflict('此商品正在执行，请等待结果，勿重复提交')
        if refresh:
            if not _publish_flags(row['state'], metrics, False)[1]:
                raise ListingConflict('没有可查询的待确认导入任务')
            _, owner = offer_details(row, metrics)
            if owner and owner != _settings()['OZON_CLIENT_ID']:
                raise ListingConflict('请切回原任务绑定的 Ozon 店铺再查询')
        else:
            if not _publish_flags(row['state'], metrics, False)[0]:
                raise ListingConflict('当前商品不能重复提交；已有任务请查询结果，已导入商品请在卖家后台处理')
            shop = _settings()['OZON_CLIENT_ID']
            offer = _checked_offer(row, metrics, shop, expected)
            metrics['listing'] = _attempt_record(record, offer, shop, 'validating')
            changed = c.execute("UPDATE products SET metrics_json=?,updated_at=? WHERE id=? AND state='approved' AND metrics_json IS ?",
                                (json.dumps(metrics, ensure_ascii=False), P.now(), pid, row['metrics_json']))
            if not changed.rowcount:
                raise ListingConflict('商品状态已变化，请刷新后查看')
        c.commit()  # 持久化成功后才标为本进程执行中；提交失败不能残留内存锁。
        _IN_FLIGHT.add(pid)


def _attempt_record(previous: dict, offer: str, shop: str, stage: str, **fields) -> dict:
    return {'stage': stage, 'started_at': P.now(), 'updated_at': P.now(),
            'offer_id': offer, 'offer_shop': shop, **fields,
            'offer_attempt': previous.get('offer_attempt', 0),
            'ever_submitted': bool(previous.get('ever_submitted') or previous.get('task_id')),
            'confirmed_rejection': bool(previous.get('confirmed_rejection'))}


def _release(pid: int) -> None:
    with _FLIGHT_LOCK:
        _IN_FLIGHT.discard(pid)


@config.operation()
def start_listing(pid: int, *, refresh: bool = False, expected_offer: str | None = None) -> dict:
    """显式操作后才启动；HTTP 与 CLI 共用发布防重检查。"""
    settings = _settings()
    if not refresh and expected_offer is None:
        expected_offer = prepare_offers([pid])['items'][0]['offer_id']
    _claim(pid, refresh, expected=expected_offer)

    def run():
        config.pin_operation(settings)
        try:
            if refresh:
                _check_import(pid, wait=False)
            else:
                _publish(pid)
        except Exception:
            pass  # 受控诊断已由执行函数持久化，不把凭据或上游响应写入日志。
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
def start_batch(pids: list[int], *, expected_offers=None) -> dict:
    """显式确认后批量上架：整批原子预留 → 按选择顺序串行复用单品发布链路；失败/待确认继续下一件，不自动重试。"""
    global _ACTIVE_BATCH
    ordered = _ordered_ids(pids)
    if expected_offers is None:
        expected_offers = [it['offer_id'] for it in prepare_offers(ordered)['items']]
    if len(expected_offers) != len(ordered) or not all(expected_offers):
        raise ListingConflict('请重新准备并核对批量上架清单')
    settings = _settings()
    shop = settings['OZON_CLIENT_ID']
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
            for pid, expected in zip(ordered, expected_offers):
                row, metrics = _publication_row(c, pid)
                if pid in _IN_FLIGHT:
                    raise ListingConflict('此商品正在执行，请等待结果，勿重复提交')
                if not _publish_flags(row['state'], metrics, False)[0]:
                    raise ListingConflict('当前商品不能重复提交；已有任务请查询结果，已导入商品请在卖家后台处理')
                offer = _checked_offer(row, metrics, shop, expected)
                metrics['listing'] = _attempt_record(metrics.get('listing') or {}, offer, shop,
                                                     'batch_queued', batch_id=batch_id)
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
                      'can_publish': can_publish, 'can_refresh': can_refresh})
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
        "images": image_urls,  # slot1 在首位 = 主图（官方：未指定 primary_image 时首图为主）
    }


def upload_images(pid: int, metrics: dict) -> list[str]:
    """本地 slot 图 → OSS，返回按 slot 序号排序的公网 URL。"""
    assets = metrics.get("assets_dir")
    if not assets:
        raise ValueError("无 assets_dir，套图未生成")
    files = LE.slot_images(metrics)
    if not files:
        raise ValueError(f"{assets} 下无 slot 图")
    auth = oss2.Auth(config.current("OSS_ACCESS_KEY_ID") or OSS_ACCESS_KEY_ID,
                     config.current("OSS_ACCESS_KEY_SECRET") or OSS_ACCESS_KEY_SECRET)
    bucket = oss2.Bucket(auth, f"https://{config.current('OSS_ENDPOINT') or OSS_ENDPOINT}",
                         config.current("OSS_BUCKET") or OSS_BUCKET)
    urls = []
    for f in files:
        key = f"ozon-listing/{pid}/{f.name}"
        bucket.put_object_from_file(key, str(f))
        urls.append(LE.listing_image_url(pid, f.name))
    return urls


def _listing_record(pid: int, stage: str, *, expected_task=None, confirmed_shop=None, **fields) -> None:
    """独立发布程序与工作台共用持久化记录；不保存凭据或上游响应体。"""
    with P.conn() as c:
        c.execute('BEGIN IMMEDIATE')
        row, metrics = _publication_row(c, pid)
        record = metrics.get('listing') or {}
        if expected_task is not None and record.get('task_id') != expected_task:
            raise ListingConflict('原任务已变化，忽略过期平台回复')
        if confirmed_shop:
            offer, owner = offer_details(row, metrics)
            if owner and owner != confirmed_shop:
                raise ListingConflict('原任务店铺已变化，忽略过期平台回复')
            fields.update(offer_id=offer, offer_shop=confirmed_shop)
        metrics['listing'] = {**record, **fields, 'stage': stage, 'updated_at': P.now()}
        if stage == 'imported':
            c.execute('UPDATE products SET offer_id=?,offer_shop=? WHERE id=?',
                      (fields['offer_id'], fields['offer_shop'], pid))
            metrics['ozon_product_id'] = fields['product_id']
            if row['state'] == 'approved':
                P._event(c, pid, 'approved', 'listed', f"Ozon 导入成功 product_id={fields['product_id']}（在售未核实）")
                c.execute("UPDATE products SET state='listed' WHERE id=? AND state='approved'", (pid,))
        c.execute('UPDATE products SET metrics_json=?,updated_at=? WHERE id=?',
                  (json.dumps(metrics, ensure_ascii=False), P.now(), pid))


@config.operation()
def list_product(pid: int, dry_run: bool = False) -> dict:
    if dry_run:
        return _publish(pid, dry_run=True)
    expected = prepare_offers([pid])['items'][0]['offer_id']
    _claim(pid, expected=expected)
    try:
        return _publish(pid)
    finally:
        _release(pid)


def _check_import(pid: int, *, wait: bool) -> dict:
    with P.conn() as c:
        row, metrics = _publication_row(c, pid)
    record = metrics.get('listing') or {}
    task_id = record['task_id']
    offer, owner = offer_details(row, metrics)
    shop = _settings()['OZON_CLIENT_ID']
    if not offer or (owner and owner != shop):
        raise ListingConflict('请切回原任务绑定的 Ozon 店铺再查询')
    try:
        for _ in range(24 if wait else 1):
            if wait:
                time.sleep(5)
            info = OC._post('/v1/product/import/info', {'task_id': task_id})
            items = info['result']['items']
            matches = [it for it in items if it.get('offer_id') == offer]
            if len(matches) > 1:
                raise ValueError('原任务返回多个匹配货号，需人工核对')
            item = matches[0] if matches else None
            if not item:
                continue
            known_product = metrics.get('ozon_product_id') or record.get('product_id')
            if known_product and item.get('product_id') != known_product:
                raise ListingConflict('原任务返回的本店商品 ID 不匹配')
            errors = [e for e in item.get('errors') or []
                      if not isinstance(e, dict) or e.get('level') != 'warning']
            if item.get('status') == 'failed' or errors:
                codes = [str(e.get('code', '')) for e in errors if isinstance(e, dict)]
                codes = [code for code in codes if re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', code)]
                message = ('Ozon 拒绝导入：类目与商品类型不匹配；请核对货号是否已被旧商品占用。'
                           if 'description_category_has_no_description_type' in codes else
                           'Ozon 已拒绝导入，请核对商品资料。')
                message += '错误码：' + ', '.join(codes) if codes else ''
                product_id = item.get('product_id')
                fields = {'product_id': product_id} if type(product_id) is int and product_id > 0 else {}
                _listing_record(pid, 'failed', expected_task=task_id, confirmed_shop=shop,
                                error=message, error_codes=codes,
                                confirmed_rejection=item.get('status') == 'failed' and product_id in (None, 0),
                                **fields)
                raise RuntimeError(message)
            if item.get('status') == 'imported':
                product_id = item.get('product_id')
                if type(product_id) is not int or product_id <= 0:
                    raise ValueError('导入成功回执缺少有效本店商品 ID')
                _listing_record(pid, 'imported', expected_task=task_id, confirmed_shop=shop,
                                product_id=product_id, error=None)
                return {'product_id': product_id}
        if wait:
            raise TimeoutError('平台尚未返回最终结果；可查询原导入任务，不要重复提交')
        return {'pending': True, 'task_id': task_id}
    except ListingConflict:
        raise
    except Exception as exc:
        with P.conn() as c:
            latest = c.execute('SELECT metrics_json FROM products WHERE id=?', (pid,)).fetchone()
        if (json.loads(latest['metrics_json'] or '{}').get('listing') or {}).get('stage') != 'failed':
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
            offer = _checked_offer(row, m, _settings()['OZON_CLIENT_ID'], record['offer_id'])
        spec = json.loads((ROOT / m['spec_path']).read_text(encoding='utf-8'))
        edits = spec.get('listing_edits') or {}
        if not edits:
            raise ValueError('未保存上架资料，不能提交')
        definitions = LE.category_attributes(spec)
        files = LE.slot_images(m)
        if not files:
            raise ValueError("无已生成的商品图片，不上架")
        item = build_item(offer, definitions, spec, edits, [p.resolve().as_uri() for p in files])
        if dry_run:
            print(json.dumps(item, ensure_ascii=False, indent=1))
            return {"dry_run": True}

        # 定向查货号不受可见性限制，也覆盖已归档商品。
        results = _list_products({'filter': {'offer_id': [offer], 'visibility': 'ALL'}, 'limit': 1})['result']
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
        item['images'] = upload_images(pid, m)
        attempt = _ledger(OL.mark_submitting, _settings()['OZON_CLIENT_ID'], pid, offer,
                          expected_attempt=record.get('offer_attempt', 0))
        phase = 'submitting'
        _listing_record(pid, phase, ever_submitted=True, confirmed_rejection=False, offer_attempt=attempt)
        r = OC._post('/v3/product/import', {'items': [item]})
        task_id = r['result']['task_id']
        phase = 'submitted'
        _listing_record(pid, phase, task_id=task_id)
        return _check_import(pid, wait=True)
    except Exception as exc:
        if not dry_run and phase not in ('failed', 'submitted'):
            uncertain = phase in ('submitting', 'submitted')
            message = ('发布中断，平台结果待核对；请勿直接重复提交。' if uncertain
                       else '发布未完成，尚未提交导入；请核对商品资料、图片和服务配置。')
            if isinstance(exc, (OC.OzonAPIError, ListingConflict)):
                message = f'{exc}；{message}'
            _listing_record(pid, 'uncertain' if uncertain else 'failed', error=f'{type(exc).__name__}：{message}')
        raise


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    modes = ap.add_mutually_exclusive_group(required=True)
    modes.add_argument('--pid', type=int)
    modes.add_argument('--activate-offer-ledger', action='store_true', help='盘点并为当前商品库及店铺启用货号账本')
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument('--initialize', action='store_true', help='只用于首次创建权威货号账本')
    args = ap.parse_args()
    if args.activate_offer_ledger:
        if args.dry_run:
            ap.error('--dry-run 仅可用于 --pid')
        try:
            activate_offer_ledger(initialize=args.initialize)
        except (ListingConflict, OC.OzonAPIError) as exc:
            ap.exit(1, f'{exc}\n')
        print(f'发号账本已为当前商品库和店铺启用：{OL.path()}')
    else:
        if args.initialize:
            ap.error('--initialize 仅可用于 --activate-offer-ledger')
        list_product(args.pid, args.dry_run)
