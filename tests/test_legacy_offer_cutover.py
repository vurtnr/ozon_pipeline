"""旧货号切换回归：兼容正式号、预留号、在途任务和旧账本归档。

新号一律走共享端；旧号只保留，绝不作废或换号。旧预留经发布方核验导入共享绑定后
以原号走共享认领提交；未导入则保留原号等发布方接续。同一预留跨机只导入一次。
"""

import hashlib
import http.client
import json
import shutil
import sqlite3
from contextlib import closing
from http.server import ThreadingHTTPServer
from threading import Event, Thread
from urllib.parse import urlencode
from uuid import uuid4

import pytest
from shared_offer_legacy_import import main as legacy_import
from shared_offer_legacy_key import legacy_draft_id, original_product_key
from shared_offer_store import OfferStoreError

import legacy_history as H
import listing_edit as LE
import listing_worker as LW
import offer_ledger as legacy_ledger
import pipeline as P
import review_server as RS
from test_listing_edit import env, _edits, _approval


def _approved():
    with P.conn() as c:
        c.execute("INSERT INTO products(query,state,created_at,updated_at,metrics_json) "
                  "VALUES('新增','approved',?,?,json_object('listing',json_object('draft_id',?)))",
                  (P.now(), P.now(), uuid4().hex))


def _publish_mocks(monkeypatch, imports):
    def seller(path, body):
        if path == '/v3/product/list':
            return {'result': {'items': []}}
        if path == '/v3/product/import':
            imports.append(body['items'][0]['offer_id'])
            return {'result': {'task_id': 741}}
        if path == '/v3/product/info/list':
            return {'items': [{'id': 221, 'offer_id': imports[0],
                               'statuses': {'moderate_status': 'approved'},
                               'visibility_details': {'has_price': True, 'has_stock': True},
                               'availabilities': [{'availability': 'AVAILABLE'}]}]}
        assert path == '/v1/product/import/info' and body == {'task_id': 741}
        return {'result': {'items': [{'offer_id': imports[0], 'status': 'imported', 'product_id': 221}]}}
    monkeypatch.setattr(LW.OC, '_post', seller)
    monkeypatch.setattr(LW.OC, 'active_listing_category', lambda cid: {'categoryId': cid})
    monkeypatch.setattr(LW.OC, 'dictionary_contains', lambda *a, **k: True)
    monkeypatch.setattr(LW, 'upload_images', lambda pid, m: LE.manifest_urls(pid, m['reviewed_listing']))


def _wait_not_active(pid):
    for _ in range(100):
        status = LW.publication_status(pid)
        if not status['active']:
            return status
        Event().wait(.01)
    raise AssertionError('发布线程未结束')


def _record(pid):
    with P.conn() as c:
        row = c.execute('SELECT metrics_json FROM products WHERE id=?', (pid,)).fetchone()
    return json.loads(row[0] or '{}')


def _original_source():
    with P.conn() as c:
        c.execute("UPDATE products SET metrics_json=json_set(metrics_json,'$.sourcing',json(?)) WHERE id=1", (
            json.dumps({'offer_id': 'source', 'sku_id': 'blue', 'choice_token': uuid4().hex,
                        'url': 'https://detail.1688.com/offer/1.html'}),))


def _verified_entries():
    with P.conn() as c:
        row = c.execute('SELECT * FROM products WHERE id=1').fetchone()
    return [{'offer_id': H.offer(H.RESERVED_SERIAL), 'origin_key': original_product_key(row, json.loads(row['metrics_json']))}]


def test_formal_history_keeps_original_number_and_blocks_republication(env, shared_offer_store, monkeypatch):
    H.install(P.DB)
    for serial, (pid, _, _) in H.FORMAL.items():
        H.allocation(P.DB, H.SHOP, pid, serial, attempt=1)
    H.formal_products()
    serial = max(H.FORMAL)
    pid, task, _ = H.FORMAL[serial]
    status = LW.publication_status(pid)
    assert (status['offer_id'], status['offer_shop'], status['task_id']) == (H.offer(serial), H.SHOP, task)
    assert status['can_publish'] is False and status['can_refresh'] is True
    with pytest.raises(LW.ListingConflict):
        LW.prepare_offers([pid])
    calls = []

    def receipt(path, body):
        calls.append((path, body))
        return {'result': {'items': [{'offer_id': H.offer(serial), 'status': 'pending'}]}}

    monkeypatch.setattr(LW.OC, '_post', receipt)
    assert LW.start_listing(pid, refresh=True)['ok'] is True
    assert _wait_not_active(pid)['stage'] == 'imported'
    assert calls == [('/v1/product/import/info', {'task_id': task})]
    assert H.allocations()[serial] == (pid, 1, None)
    assert shared_offer_store.list_records(H.SHOP) == []


def test_unimported_reservation_keeps_original_number_and_waits_for_publisher(env, shared_offer_store):
    assert LE.save(1, _edits(), **_approval(env)) is None
    H.install(P.DB)
    H.allocation(P.DB, H.SHOP, 1, H.RESERVED_SERIAL)
    H.bind(1, H.RESERVED_SERIAL)
    with pytest.raises(LW.ListingConflict, match='保留原预留货号，请发布方接续'):
        LW.prepare_offers([1])
    # 准备绝不作废或换号：绑定、账本占用与共享端都保持原状。
    assert LW.publication_status(1)['offer_id'] == H.offer(H.RESERVED_SERIAL)
    assert _record(1).get('listing') == {'stage': None, 'offer_id': H.offer(H.RESERVED_SERIAL), 'offer_shop': H.SHOP,
                                         'offer_attempt': 0, 'ever_submitted': False,
                                         'confirmed_rejection': False}
    assert 'offer_history' not in _record(1)
    assert H.allocations()[H.RESERVED_SERIAL] == (1, 0, None)
    assert shared_offer_store.list_records(H.SHOP) == []


def test_imported_reservation_continues_original_number_exactly_once(env, shared_offer_store, tmp_path, monkeypatch):
    _original_source()
    assert LE.save(1, _edits(), **_approval(env)) is None
    ledger = H.install(P.DB)
    legacy_ledger.activate(P.DB, H.SHOP, lambda _: {'result': {'items': [], 'total': 0}}, initialize=None)
    H.allocation(P.DB, H.SHOP, 1, H.RESERVED_SERIAL)
    H.bind(1, H.RESERVED_SERIAL)
    original = P.DB
    with P.conn() as c:
        c.execute('UPDATE products SET offer_id=NULL,offer_shop=NULL WHERE id=1')
    manifest = tmp_path / 'handoff' / 'reservations.json'
    manifest.parent.mkdir()
    legacy_import(['export', '--shop', H.SHOP, '--ledger', str(ledger), '--catalog', str(original),
                   '--manifest', str(manifest)])
    digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
    arguments = ['import', '--shop', H.SHOP, '--db', str(shared_offer_store.path), '--guard', str(shared_offer_store.guard_path),
                 '--manifest', str(manifest), '--sha256', digest]
    legacy_import(arguments)
    legacy_import(arguments)
    copied = tmp_path / 'copied.db'
    with sqlite3.connect(original) as source, sqlite3.connect(copied) as dest:
        source.backup(dest)
    # 另一套独立旧账本记录了同店同号，原选源与 SKU 已不同。
    impostor = tmp_path / 'unrelated.db'
    with sqlite3.connect(original) as source, sqlite3.connect(impostor) as dest:
        source.backup(dest)
        dest.execute("UPDATE products SET metrics_json=json_remove(metrics_json,'$.listing') WHERE id=1")
    with monkeypatch.context() as other:
        other.setattr(P, 'DB', impostor)
        other.setenv('OZON_OFFER_LEDGER', str(tmp_path / 'unrelated-ledger.sqlite3'))
        H.install(impostor)
        H.allocation(impostor, H.SHOP, 1, H.RESERVED_SERIAL)
        H.bind(1, H.RESERVED_SERIAL)
        _original_source()
        with P.conn() as c:
            c.execute("UPDATE products SET metrics_json=json_set(metrics_json,'$.sourcing.sku_id','red') WHERE id=1")
        with pytest.raises(LW.ListingConflict, match='核验原商品归属'):
            LW.prepare_offers([1])
        assert LW.publication_status(1)['offer_id'] == H.offer(H.RESERVED_SERIAL)
        assert 'draft_id' not in _record(1)['listing']

    # 单品页明确先准备，回环 HTTP 接回原货号后才出现提交入口。
    with ThreadingHTTPServer(('127.0.0.1', 0), RS.Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
        thread.start()
        try:
            with closing(http.client.HTTPConnection(*server.server_address, timeout=5)) as client:
                client.request('GET', '/product/1')
                page = client.getresponse().read().decode()
                assert 'id="prepare-listing">准备上架' in page and 'id="publish-product" disabled hidden' in page
                client.request('POST', '/api/products/1/listing-prepare', urlencode({'confirm': 'prepare'}),
                               {'X-Review-Action': 'publish', 'Content-Type': 'application/x-www-form-urlencoded'})
                response = client.getresponse()
                assert response.status == 200
                assert json.load(response)['items'] == [{'pid': 1, 'offer_id': H.offer(H.RESERVED_SERIAL)}]
                client.request('GET', '/product/1')
                page = client.getresponse().read().decode()
                assert 'id="prepare-listing" hidden' in page and 'id="publish-product" disabled>' in page
        finally:
            server.shutdown()
            thread.join()
    assert LW.prepare_offers([1])['items'][0]['offer_id'] == H.offer(H.RESERVED_SERIAL)
    assert _record(1)['listing']['draft_id'] == legacy_draft_id(H.SHOP, H.offer(H.RESERVED_SERIAL))
    assert H.allocations()[H.RESERVED_SERIAL] == (1, 0, None)
    # 未绑定时复制的商品库同样只能接回已有的共享绑定。
    monkeypatch.setattr(P, 'DB', copied)
    assert LW.prepare_offers([1])['items'][0]['offer_id'] == H.offer(H.RESERVED_SERIAL)
    assert _record(1)['listing']['draft_id'] == legacy_draft_id(H.SHOP, H.offer(H.RESERVED_SERIAL))
    monkeypatch.setattr(P, 'DB', original)
    imports = []
    _publish_mocks(monkeypatch, imports)
    assert LW.list_product(1)['product_id'] == 221
    monkeypatch.setattr(P, 'DB', copied)
    with pytest.raises(LW.ListingConflict):
        LW.list_product(1)
    assert imports == [H.offer(H.RESERVED_SERIAL)]  # 同一历史预留跨机只导入一次，提交的一直是原号。
    record, = shared_offer_store.list_records(H.SHOP)
    assert (record['offer_id'], record['state'], record['task_id'], record['product_id']) == (
        H.offer(H.RESERVED_SERIAL), 'imported', 741, 221)
    assert H.allocations()[H.RESERVED_SERIAL] == (1, 0, None)  # 旧账本占用不回收、绝不作废。


def test_uncertain_history_is_suspended_and_rejected_number_freezes(env, shared_offer_store, monkeypatch):
    assert LE.save(1, _edits(), **_approval(env)) is None
    H.install(P.DB)
    H.allocation(P.DB, H.SHOP, 1, H.UNCERTAIN_SERIAL, attempt=1)
    H.bind(1, H.UNCERTAIN_SERIAL, stage='submitted', attempt=1, task_id=H.UNCERTAIN_TASK, ever_submitted=True)
    status = LW.publication_status(1)
    assert status['can_publish'] is False and status['can_refresh'] is True
    with pytest.raises(LW.ListingConflict):
        LW.start_listing(1)
    with pytest.raises(LW.ListingConflict):
        LW.prepare_offers([1])
    receipts = iter([{'offer_id': H.offer(H.UNCERTAIN_SERIAL), 'status': 'pending'},
                     {'offer_id': H.offer(H.UNCERTAIN_SERIAL), 'status': 'failed', 'product_id': 0}])
    monkeypatch.setattr(LW.OC, '_post', lambda path, body: {'result': {'items': [next(receipts)]}})
    assert LW.start_listing(1, refresh=True)['ok'] is True
    suspended = _wait_not_active(1)
    assert suspended['stage'] == 'submitted' and suspended['can_publish'] is False
    assert LW.start_listing(1, refresh=True)['ok'] is True
    rejected = _wait_not_active(1)
    assert rejected['stage'] == 'failed' and rejected['can_publish'] is True
    # 明确拒收的旧号不能在普通准备中换号：冻结保留原号与回执。
    with pytest.raises(LW.ListingConflict, match='明确拒收'):
        LW.prepare_offers([1])
    assert LW.publication_status(1)['offer_id'] == H.offer(H.UNCERTAIN_SERIAL)
    assert H.allocations()[H.UNCERTAIN_SERIAL] == (1, 1, None)
    assert shared_offer_store.list_records(H.SHOP) == []


def test_missing_ledger_blocks_only_ledger_verified_paths(env, shared_offer_store, tmp_path):
    _original_source()
    assert LE.save(1, _edits(), **_approval(env)) is None
    ledger = H.install(P.DB)
    H.allocation(P.DB, H.SHOP, 1, H.RESERVED_SERIAL)
    H.bind(1, H.RESERVED_SERIAL)
    _approved()
    shared_offer_store.import_legacy_reservations(H.SHOP, _verified_entries())
    ledger.rename(tmp_path / 'held.sqlite3')
    ledger.with_name(ledger.name + '.guard').rename(tmp_path / 'held.sqlite3.guard')
    # 缺旧账本只挡依赖账本证据的旧入口；共享接回不需要本地账本。
    with pytest.raises(LW.ListingConflict, match='货号账本缺失'):
        LW.start_listing(1, expected_offer=H.offer(H.RESERVED_SERIAL))
    assert LW.prepare_offers([1])['items'] == [{'pid': 1, 'offer_id': H.offer(H.RESERVED_SERIAL)}]
    assert LW.prepare_offers([2])['items'] == [{'pid': 2, 'offer_id': 'OZP2-000000000001'}]
    assert not ledger.exists() and not ledger.with_name(ledger.name + '.guard').exists()
    assert len(shared_offer_store.list_records(H.SHOP)) == 2


def test_copied_ledger_cannot_issue_or_unlock_legacy(env, shared_offer_store, tmp_path, monkeypatch):
    _original_source()
    assert LE.save(1, _edits(), **_approval(env)) is None
    ledger = H.install(P.DB)
    H.allocation(P.DB, H.SHOP, 1, H.RESERVED_SERIAL)
    H.bind(1, H.RESERVED_SERIAL)
    second = tmp_path / 'second-computer'
    second.mkdir()
    names = (P.DB.name, f'{P.DB.name}.offer-ledger', ledger.name, f'{ledger.name}.guard')
    for name in filter(lambda n: (tmp_path / n).exists(), names):
        shutil.copy(tmp_path / name, second / name)
    monkeypatch.setattr(P, 'DB', second / P.DB.name)
    monkeypatch.setenv('OZON_OFFER_LEDGER', str(second / ledger.name))
    with pytest.raises(LW.ListingConflict, match='请发布方接续'):
        LW.prepare_offers([1])
    with pytest.raises(legacy_ledger.LedgerUnavailable, match='停止发号'):
        legacy_ledger.reserve(P.DB, H.SHOP, 2)
    with pytest.raises(OfferStoreError, match='旧预留只能由发布方核验导入'):
        shared_offer_store.reserve(H.SHOP, legacy_draft_id(H.SHOP, H.offer(H.RESERVED_SERIAL)))
    _approved()
    assert LW.prepare_offers([2])['items'][0]['offer_id'] == 'OZP2-000000000001'
    shared_offer_store.import_legacy_reservations(H.SHOP, _verified_entries())
    monkeypatch.setattr(P, 'DB', tmp_path / P.DB.name)
    monkeypatch.setenv('OZON_OFFER_LEDGER', str(ledger))
    assert LW.prepare_offers([1])['items'][0]['offer_id'] == H.offer(H.RESERVED_SERIAL)


def test_cross_shop_cannot_claim_legacy_number(env, shared_offer_store, monkeypatch):
    _original_source()
    assert LE.save(1, _edits(), **_approval(env)) is None
    H.install(P.DB)
    H.allocation(P.DB, H.SHOP, 1, H.RESERVED_SERIAL)
    H.bind(1, H.RESERVED_SERIAL)
    shared_offer_store.import_legacy_reservations(H.SHOP, _verified_entries())
    monkeypatch.setenv('OZON_CLIENT_ID', '456')
    monkeypatch.setenv('OZON_API_KEY', 'other-key')
    with pytest.raises(LW.ListingConflict, match='切回原目标店铺'):
        LW.prepare_offers([1])
    with pytest.raises(OfferStoreError):
        shared_offer_store.get('456', legacy_draft_id(H.SHOP, H.offer(H.RESERVED_SERIAL)))
    assert [record['offer_id'] for record in shared_offer_store.list_records(H.SHOP)] == [H.offer(H.RESERVED_SERIAL)]


def test_retired_and_unbound_legacy_numbers_stay_occupied(env, shared_offer_store):
    H.install(P.DB)
    retired_serial = min(H.RESERVED)
    pid = H.RESERVED[retired_serial]
    orphan_pid = H.RESERVED[H.RESERVED_SERIAL]
    H.allocation(P.DB, H.SHOP, pid, retired_serial, retired=H.RETIRED_AT)
    H.allocation(P.DB, H.SHOP, orphan_pid, H.RESERVED_SERIAL)
    with P.conn() as c:
        c.execute("INSERT INTO products(id,query,state,created_at,updated_at) "
                  "VALUES(?,'收纳盒','approved',?,?)", (pid, P.now(), P.now()))
    H.bind(pid, retired_serial)
    with pytest.raises(LW.ListingConflict, match='请发布方接续'):
        LW.prepare_offers([pid])
    with pytest.raises(legacy_ledger.LedgerUnavailable, match='未分配给当前商品'):
        legacy_ledger.verify(P.DB, H.SHOP, pid, H.offer(H.RESERVED_SERIAL))
    with pytest.raises(legacy_ledger.LedgerUnavailable, match='停止发号'):
        legacy_ledger.reserve(P.DB, H.SHOP, pid)
    assert H.allocations() == {retired_serial: (pid, 0, H.RETIRED_AT),
                               H.RESERVED_SERIAL: (orphan_pid, 0, None)}
    assert shared_offer_store.list_records(H.SHOP) == []


def test_pre_ledger_rejected_number_freezes_without_swap(env, shared_offer_store):
    assert LE.save(1, _edits(), **_approval(env)) is None
    with P.conn() as c:
        c.execute("UPDATE products SET state='approved',offer_id='ozp-1',offer_shop=? WHERE id=1", (H.SHOP,))
        metrics = json.loads(c.execute('SELECT metrics_json FROM products WHERE id=1').fetchone()[0])
        metrics['listing'] = {'stage': 'failed', 'offer_id': 'ozp-1', 'offer_shop': H.SHOP,
                              'task_id': 4321, 'offer_attempt': 0, 'ever_submitted': True,
                              'confirmed_rejection': True}
        c.execute('UPDATE products SET metrics_json=? WHERE id=1', (json.dumps(metrics),))
    with pytest.raises(LW.ListingConflict, match='明确拒收'):
        LW.prepare_offers([1])
    assert LW.publication_status(1)['offer_id'] == 'ozp-1'
    assert 'offer_history' not in _record(1)
    assert shared_offer_store.list_records(H.SHOP) == []


@pytest.mark.parametrize('registered', [False, True])
def test_legacy_occupation_keeps_the_original_number(env, shared_offer_store, registered):
    _original_source()
    assert LE.save(1, _edits(), **_approval(env)) is None
    H.install(P.DB)
    H.allocation(P.DB, H.SHOP, 1, H.RESERVED_SERIAL)
    H.bind(1, H.RESERVED_SERIAL, stage='failed')
    if registered:
        shared_offer_store.import_legacy_reservations(H.SHOP, _verified_entries())
    with P.conn() as c:
        metrics = json.loads(c.execute('SELECT metrics_json FROM products WHERE id=1').fetchone()[0])
        metrics['listing']['offer_conflict'] = True
        c.execute('UPDATE products SET metrics_json=? WHERE id=1', (json.dumps(metrics),))
    old = H.offer(H.RESERVED_SERIAL)
    with pytest.raises(LW.ListingConflict, match='保留原货号'):
        LW.reassign_offer(1, expected_offer=old)
    assert not LW.publication_status(1)['can_reassign']
    assert LW.publication_status(1)['offer_id'] == old
    assert H.allocations()[H.RESERVED_SERIAL] == (1, 0, None)
    assert 'offer_history' not in _record(1)
    assert [row['offer_id'] for row in shared_offer_store.list_records(H.SHOP)] == ([old] if registered else [])
