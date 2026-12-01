"""发布方运维工具：在停写的旧机器只读核验，在共享服务机器导入原预留。"""
import argparse
import hashlib
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import offer_ledger as old
from shared_offer_legacy_key import legacy_draft_id, original_product_key
from shared_offer_store import OfferStore


_FORMAT = 'ozon-legacy-reservations-v2'


def _offline_db(path):
    # immutable 保证 SQLite 连临时保护文件也不写，只能用于已经停写、结清日志的原库。
    if any(os.path.lexists(f'{path}{suffix}') for suffix in ('-journal', '-wal')):
        raise ValueError('旧库仍有事务日志，请在原机正常关闭所有写端后重新核验')
    db = sqlite3.connect(f'{path.as_uri()}?mode=ro&immutable=1', uri=True)
    db.row_factory = sqlite3.Row
    return closing(db)


def _shop(value):
    if not isinstance(value, str) or not value.isascii() or not value.isdecimal() or not value.lstrip('0'):
        raise ValueError('请指定有效的 Ozon 店铺 Client ID')
    return value.lstrip('0')


def _catalog_offers(db, shop, candidates):
    matched = {}
    blocked = set()
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    excluded_pids = set()
    if 'candidate_discards' in tables:
        excluded_pids.update(r[0] for r in db.execute("""SELECT p.id FROM products p JOIN candidate_discards d
            ON d.ozon_id=p.ozon_id AND d.run_id=json_extract(p.metrics_json, '$.run_id')"""))
    if 'events' in tables:
        excluded_pids.update(r[0] for r in db.execute("""SELECT DISTINCT product_id FROM events
            WHERE from_state IN ('listed','syncing','winning','videoing','video_pending','done')
               OR to_state IN ('listed','syncing','winning','videoing','video_pending','done')"""))
    rows = db.execute('SELECT * FROM products')
    for row in rows:
        metrics = json.loads(row['metrics_json'])
        record = metrics.get('listing', {})
        offer = record.get('offer_id')
        if row['offer_id'] and (not row['offer_shop'] or _shop(row['offer_shop']) == shop):
            blocked.add(row['offer_id'])
        for entry in metrics.get('offer_history', []):
            if not entry.get('offer_shop') or _shop(entry['offer_shop']) == shop:
                blocked.add(entry['offer_id'])
        if offer not in candidates:
            continue
        owner = record.get('offer_shop')
        if owner and _shop(owner) != shop:
            continue
        attempt = record.get('offer_attempt', 0)
        if (not owner or candidates[offer] != row['id'] or row['state'] != 'approved'
                or row['id'] in excluded_pids
                or row['offer_id'] is not None or row['offer_shop'] is not None
                or type(attempt) is not int or attempt != 0
                or record.get('stage') not in (None, 'failed', 'interrupted', 'validating', 'uploading', 'batch_queued')
                or metrics.get('ozon_product_id') is not None or metrics.get('submitted_card') is not None
                or any(record.get(k) is not None for k in ('task_id', 'product_id', 'readback', 'submitted_card',
                                                           'draft_id', 'claim_attempt_id', 'owned_attempt_id'))
                or any(record.get(k, False) is not False for k in ('ever_submitted', 'offer_conflict',
                                                                  'confirmed_rejection'))):
            blocked.add(offer)
        elif origin := original_product_key(row, metrics):
            matched[offer] = origin

    if 'listing_batches' in tables:
        by_pid = {candidates[offer]: offer for offer in matched}
        for row in db.execute('SELECT items_json, results_json FROM listing_batches'):
            results = json.loads(row['results_json'])
            for item in json.loads(row['items_json']):
                if item.get('offer_shop') and _shop(item['offer_shop']) != shop:
                    continue
                pid = item['pid']
                offer = item.get('offer_id') or by_pid.get(pid)
                result = results.get(str(pid), {})
                if (result.get('stage') not in ('interrupted', 'failed')
                        or result.get('task_id') is not None or result.get('product_id') is not None):
                    blocked.add(offer)
    return [{'offer_id': offer, 'origin_key': matched[offer]} for offer in sorted(matched.keys() - blocked)]


def _export(args, shop):
    ledger = args.ledger.resolve(strict=True)
    key = old._catalog_key(args.catalog.resolve(strict=True), shop, ledger)
    if args.manifest.resolve().parent in (ledger.parent, Path(key).parent):
        raise ValueError('请将交接清单写入旧库目录之外的独立目录')
    with _offline_db(ledger) as db, _offline_db(Path(key)) as catalog:
        _, expected = old._anchor(db, ledger)
        guard = old._guard_path(ledger)
        if guard.is_symlink() or not guard.is_file() or guard.read_bytes() != expected:
            raise ValueError('旧账本与最新保护锚不匹配')
        if not old._catalog_binding(key).is_file():
            raise ValueError('缺少原商品库的账本绑定文件')
        old._verify_binding(db, key)
        if not db.execute("SELECT 1 FROM registrations WHERE catalog_path=? AND ltrim(shop,'0')=?",
                          (key, shop)).fetchone():
            raise ValueError('旧账本没有该店铺和原商品库的授权登记')
        allocations = db.execute("""SELECT a.pid, a.offer_id, a.submit_attempt, a.submitted_at, a.retired_at
            FROM allocations a JOIN registrations USING(catalog_path, shop)
            WHERE catalog_path=? AND ltrim(shop,'0')=?""", (key, shop))
        candidates = {}
        examined = 0
        for row in allocations:
            examined += 1
            if row['submit_attempt'] == 0 and row['submitted_at'] is None and row['retired_at'] is None:
                legacy_draft_id(shop, row['offer_id'])
                candidates[row['offer_id']] = row['pid']
        offers = _catalog_offers(catalog, shop, candidates)
    content = (json.dumps({'format': _FORMAT, 'shop': shop, 'offers': offers}) + '\n').encode('ascii')
    with args.manifest.open('xb') as output:
        output.write(content)
    print(f'店铺 {shop} 核验 {examined}，导出 {len(offers)}，跳过 {examined - len(offers)}。'
          f'SHA-256 {hashlib.sha256(content).hexdigest()}')


def _import(args, shop):
    content = args.manifest.read_bytes()
    if hashlib.sha256(content).hexdigest() != args.sha256.lower():
        raise ValueError('清单与源机核验摘要不匹配')
    manifest = json.loads(content)
    if (not isinstance(manifest, dict) or set(manifest) != {'format', 'shop', 'offers'}
            or manifest['format'] != _FORMAT or manifest['shop'] != shop or not isinstance(manifest['offers'], list)):
        raise ValueError('交接清单的格式或目标店铺不匹配')
    offers = manifest['offers']
    added = OfferStore(args.db, args.guard).import_legacy_reservations(shop, offers)
    print(f'店铺 {shop} 源机核验导出 {len(offers)}，新增 {added}，已有 {len(offers) - added}（含补入原商品身份）。')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    export = commands.add_parser('export', help='在已停写的原机只读核验并生成最小清单')
    export.add_argument('--ledger', type=Path, required=True)
    export.add_argument('--catalog', type=Path, required=True)
    target = commands.add_parser('import', help='在共享服务机导入可信操作员交付的原预留')
    target.add_argument('--db', type=Path, required=True)
    target.add_argument('--guard', type=Path, required=True)
    target.add_argument('--sha256', required=True, help='原机操作员确认的交接清单摘要')
    for command in (export, target):
        command.add_argument('--shop', required=True)
        command.add_argument('--manifest', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        shop = _shop(args.shop)
        if args.command == 'export':
            _export(args, shop)
        else:
            _import(args, shop)
    except (OSError, sqlite3.Error, ValueError, TypeError, AttributeError, KeyError, RecursionError) as exc:
        parser.exit(1, f'旧预留切换失败：{exc}\n')


if __name__ == '__main__':
    main()
