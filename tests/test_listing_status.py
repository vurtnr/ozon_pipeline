"""已入队商品必须有可达的资料与状态入口；只使用临时 SQLite 和 spec。"""
import http.client
import json
import re
import sqlite3
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
from threading import Thread
from urllib.parse import urlencode


import pytest
import legacy_history as history
import listing_edit as LE
import listing_worker as LW
import offer_ledger as legacy_ledger
import pipeline as P
import review_server as RS
from test_listing_edit import env, _edits, _approval


def test_offer_survives_catalog_rebuild(env, monkeypatch, tmp_path):
    monkeypatch.setattr(LW.OC, '_post', lambda path, body: {
        'result': {'items': [], 'last_id': '', 'total_items': 0}})
    monkeypatch.setattr(LW.OC, 'active_listing_category', lambda cid: {'categoryId': cid})
    monkeypatch.setattr(LW.OC, 'dictionary_contains', lambda *a, **k: True)
    assert LE.save(1, _edits(), **_approval(env)) is None
    first = LW.prepare_offers([1])['items'][0]['offer_id']
    assert first == 'OZP2-000000000001'
    assert LW.prepare_offers([1])['items'][0]['offer_id'] == first
    assert first in RS.products(first).decode()
    with ThreadPoolExecutor(max_workers=4) as pool:
        same = list(pool.map(lambda _: LW.prepare_offers([1])['items'][0]['offer_id'], range(8)))
    assert same == [first] * 8

    monkeypatch.setattr(P, 'DB', tmp_path / 'new-catalog.db')
    P.cmd_init()
    LW.activate_offer_ledger()
    with P.conn() as c:
        c.execute("INSERT INTO products(query,state,created_at,updated_at,metrics_json) VALUES('new','review_pending',?,?,?)",
                  (P.now(), P.now(), json.dumps({'spec_path': 'data/gen/demo/spec.json', 'assets_dir': 'data/gen/demo'})))
    assert LE.save(1, _edits(), **_approval(env)) is None
    assert LW.prepare_offers([1])['items'][0]['offer_id'] == 'OZP2-000000000002'


def test_older_ledger_snapshot_cannot_issue_again(env, shared_offer_store, tmp_path):
    path = tmp_path / 'offers.sqlite3'
    snapshot = tmp_path / 'snapshot.sqlite3'
    legacy_ledger.activate(P.DB, '123', lambda _: {'result': {'items': [], 'total_items': 0}}, initialize=True)
    with closing(sqlite3.connect(path)) as fresh, closing(sqlite3.connect(snapshot)) as old:
        fresh.backup(old)
    assert LE.save(1, _edits(), **_approval(env)) is None
    # 升级前已预留的货号仍由原账本和独立保护记录核对。
    serial = history.RESERVED_SERIAL
    offer = history.offer(serial)
    history.allocation(P.DB, history.SHOP, 1, serial)
    with P.conn() as c:
        metrics = json.loads(c.execute('SELECT metrics_json FROM products WHERE id=1').fetchone()[0])
        metrics['listing'] = {'offer_id': offer, 'offer_shop': history.SHOP}
        c.execute('UPDATE products SET offer_id=?,offer_shop=?,metrics_json=? WHERE id=1',
                  (offer, history.SHOP, json.dumps(metrics)))
    # 回退到预留前的旧快照：保护锚对不上，旧任务挂起而不是换号或接回共享端。
    with closing(sqlite3.connect(path)) as fresh, closing(sqlite3.connect(snapshot)) as old:
        old.backup(fresh)
    with pytest.raises(LW.ListingConflict):
        LW.prepare_offers([1])
    assert LW.publication_status(1)['offer_id'] == offer
    assert shared_offer_store.list_records('123') == []
    with pytest.raises(legacy_ledger.LedgerUnavailable, match='停止发号'):
        legacy_ledger.reserve(P.DB, '123', 1)


def test_shop_change_cannot_publish_prepared_offer(env, monkeypatch):
    assert LE.save(1, _edits(), **_approval(env)) is None
    offer = LW.prepare_offers([1])['items'][0]['offer_id']
    monkeypatch.setenv('OZON_CLIENT_ID', '456')
    monkeypatch.setenv('OZON_API_KEY', 'other-key')
    with pytest.raises(LW.ListingConflict, match='目标店铺'):
        LW.start_listing(1, expected_offer=offer)
    status = LW.publication_status(1)
    assert status['offer_id'] == offer and status['offer_shop'] == '123'


def test_upgrade_moves_unconfirmed_offer_to_publication_record(env):
    with P.conn() as c:
        c.execute('PRAGMA user_version = 0')
        failed = {'listing': {'stage': 'failed', 'task_id': 4321, 'confirmed_rejection': True}}
        c.execute("UPDATE products SET state='approved',offer_id='OZP1-000000000001',offer_shop='123',"
                  'metrics_json=? WHERE id=1', (json.dumps(failed),))
        c.execute("INSERT INTO products(query,state,offer_id,offer_shop,metrics_json,created_at,updated_at) "
                  "VALUES('imported','listed','OZP1-000000000002','123',?,?,?)",
                  (json.dumps({'ozon_product_id': 7654321}), P.now(), P.now()))
    P.cmd_init()
    with P.conn() as c:
        rows = c.execute('SELECT offer_id,offer_shop FROM products ORDER BY id').fetchall()
    assert [tuple(row) for row in rows] == [(None, None), ('OZP1-000000000002', '123')]
    status = LW.publication_status(1)
    assert (status['offer_id'], status['offer_shop'], status['task_id'], status['can_publish']) == (
        'OZP1-000000000001', '123', 4321, True)


@pytest.mark.parametrize('inline_constraint', [True, False])
def test_catalog_upgrade_keeps_shop_offer_uniqueness_and_existing_references(tmp_path, monkeypatch, inline_constraint):
    monkeypatch.setattr(P, 'DB', tmp_path / 'upgrade.db')
    with P.conn() as c:
        schema = re.sub(r'offer_id TEXT(?: UNIQUE)?', 'offer_id TEXT' + (' UNIQUE' if inline_constraint else ''), P.SCHEMA)
        c.executescript(schema)
        if not inline_constraint:
            c.execute('CREATE UNIQUE INDEX products_offer_id ON products(offer_id)')
        c.execute('PRAGMA user_version=1')
        c.execute("INSERT INTO products(id,query,offer_id,offer_shop,created_at,updated_at) "
                  "VALUES(9,'first','same','123','created','updated'),(12,'unknown','old',NULL,'created','updated'),"
                  "(20,'deleted',NULL,NULL,'created','updated')")
        c.execute("INSERT INTO reviews(product_id,kind,asset_path,created_at) VALUES(9,'image','archived','created')")
        c.execute('DELETE FROM products WHERE id=20')
    P.cmd_init()
    with P.conn() as c:
        c.execute('PRAGMA foreign_keys=ON')
        insert = ('INSERT INTO products(query,offer_id,offer_shop,created_at,updated_at) '
                  "VALUES(?,?,?,'created','updated')")
        assert c.execute(insert, ('second', 'same', '456')).lastrowid == 21
        for offer, shop in [('same', '456'), ('same', ''), ('old', '456'), ('old', None)]:
            with pytest.raises(sqlite3.IntegrityError):
                c.execute(insert, ('conflict', offer, shop))
        with pytest.raises(sqlite3.IntegrityError):
            c.execute("UPDATE products SET offer_shop=NULL WHERE id=21")
        assert c.execute('PRAGMA foreign_key_check').fetchall() == []
        assert tuple(c.execute('SELECT product_id,asset_path FROM reviews').fetchone()) == (9, 'archived')


def test_queued_product_keeps_reachable_saved_record(env):
    edits = _edits()
    form = {'pid': '1', 'intent': 'approve', 'ozon_title': 'Последняя версия',
            'description_ru': 'Описание после проверки.', 'length': '20', 'width': '15',
            'height': '8', 'weight_g': '500', 'pricing': json.dumps(edits['pricing']),
            'attributes': json.dumps(edits['attributes']), 'checked_copy': '1'}
    with ThreadingHTTPServer(('127.0.0.1', 0), RS.Handler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        client = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)
        try:
            client.request('POST', '/edit', body=urlencode(form, doseq=True),
                           headers={'Content-Type': 'application/x-www-form-urlencoded'})
            response = client.getresponse()
            result = json.loads(response.read())
            assert response.status == 200 and result == {'ok': True}, result
            client.request('GET', '/review?queued=1')
            response = client.getresponse()
            html = response.read().decode()
            assert response.status == 200
            assert '待审队列为空' in html and 'href="/product/1"' in html
            client.request('GET', '/products?state=approved')
            catalog = client.getresponse().read().decode()
            assert re.search(r'<th\b[^>]*>头图</th>', catalog), '待上架列表缺少头图列'
            image = re.search(r'<img\b[^>]*\bsrc="([^"]+)"', catalog)
            assert image, '待上架商品没有可加载的头图'
            client.request('GET', image[1])
            response = client.getresponse()
            assert response.status == 200 and response.read() == (env.parent / 'slot1.png').read_bytes()
            (env.parent / 'slot1.png').rename(env.parent / 'slot2.png')
            client.request('GET', '/products?state=approved')
            missing = client.getresponse().read().decode()
            assert '暂无头图' in missing and '/media/data/gen/demo/slot2.png' not in missing
            client.request('GET', '/product/1')
            response = client.getresponse()
            detail = response.read().decode()
            assert response.status == 200
            assert 'Последняя версия' in detail and 'Описание после проверки.' in detail
            assert '83.31' in detail and '待分配' in detail
            assert '尚未提交到 Ozon' in detail
        finally:
            client.close()
            server.shutdown()


def test_product_status_search_uses_local_offer_and_platform_identifiers(env):
    assert LE.save(1, _edits(), **_approval(env)) is None
    offer = LW.prepare_offers([1])['items'][0]['offer_id']
    for query in (offer, '#1', 'Новый титул'):
        html = RS.products(query, 'approved').decode()
        assert 'data-product-id="1"' in html and 'href="/product/1"' in html
    assert 'data-product-id="1"' not in RS.products('不存在', '').decode()
    assert 'data-product-id="1"' not in RS.products('', 'listed').decode()
    with P.conn() as c:
        row = c.execute('SELECT metrics_json FROM products WHERE id=1').fetchone()
        metrics = json.loads(row[0])
        metrics['ozon_product_id'] = 7654321
        c.execute("UPDATE products SET state='listed',metrics_json=? WHERE id=1", (json.dumps(metrics),))
    html = RS.products('7654321', 'listed').decode()
    assert 'data-product-id="1"' in html and '在售未核实' in html
    assert '平台在售状态' in RS.trace(1).decode()


@pytest.mark.parametrize('outcome', ['imported', 'failed', 'timeout', 'upload_failure', 'lost_submission'])
def test_worker_progress_survives_in_product_record(env, monkeypatch, outcome):
    assert LE.save(1, _edits(), **_approval(env)) is None
    offer = LW.prepare_offers([1])['items'][0]['offer_id']
    with P.conn() as c:
        assert tuple(c.execute('SELECT offer_id,offer_shop FROM products WHERE id=1').fetchone()) == (None, None)
    monkeypatch.setattr(LW.time, 'sleep', lambda _: None)
    def upload(pid, metrics):
        if outcome == 'upload_failure':
            raise OSError('private upstream detail')
        return LE.manifest_urls(pid, metrics['reviewed_listing'])
    def api(path, body):
        if path == '/v3/product/list':
            return {'result': {'items': []}}
        if path == '/v3/product/import':
            if outcome == 'lost_submission':
                raise TimeoutError('private upstream detail')
            return {'result': {'task_id': 123456}}
        if path == '/v3/product/info/list':
            return {'items': [{'id': 7654321, 'offer_id': offer,
                               'statuses': {'moderate_status': 'approved'},
                               'visibility_details': {'has_price': True, 'has_stock': True},
                               'availabilities': [{'availability': 'AVAILABLE'}]}]}
        assert path == '/v1/product/import/info'
        with P.conn() as c:
            assert tuple(c.execute('SELECT offer_id,offer_shop FROM products WHERE id=1').fetchone()) == (None, None)
        items = [] if outcome == 'timeout' else [{'offer_id': offer, 'status': outcome, 'product_id': 7654321,
            'errors': [{'code': 'attribute_invalid', 'message': 'private upstream detail'}] if outcome == 'failed' else []}]
        return {'result': {'items': items}}
    monkeypatch.setattr(LW, 'upload_images', upload)
    monkeypatch.setattr(LW.OC, '_post', api)
    monkeypatch.setattr(LW.OC, 'active_listing_category', lambda cid: {'categoryId': cid})
    monkeypatch.setattr(LW.OC, 'dictionary_contains', lambda *a, **k: True)
    if outcome == 'imported':
        assert LW.list_product(1) == {'product_id': 7654321}
    else:
        with pytest.raises((RuntimeError, TimeoutError, OSError)):
            LW.list_product(1)
    with P.conn() as c:
        stored = tuple(c.execute('SELECT offer_id,offer_shop FROM products WHERE id=1').fetchone())
    assert stored == ((offer, '123') if outcome == 'imported' else (None, None))
    assert LW.publication_status(1)['offer_id'] == offer
    page = RS.trace(1).decode()
    expected = {'imported': '已导入 · 审核通过', 'failed': '导入结果待确认',
                'timeout': '导入结果待确认', 'upload_failure': '导入失败', 'lost_submission': '导入结果待确认'}
    assert expected[outcome] in page
    assert 'private upstream detail' not in page
    if outcome not in ('upload_failure', 'lost_submission'):
        assert '123456' in page
    assert '83.31' in page and 'Новый титул' in page
