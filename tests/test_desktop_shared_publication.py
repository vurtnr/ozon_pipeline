"""两份本地商品库使用真实共享服务，所有店铺与回执均为合成数据。"""
import sqlite3
from uuid import uuid4

import pytest

import listing_edit as LE
import listing_worker as LW
import pipeline as P
import shared_offer_auth as auth
from shared_offer_client import OfferClient, OfferGatewayError
from test_listing_edit import env, _edits, _approval


def catalog(path, monkeypatch):
    monkeypatch.setenv('OZON_CLIENT_ID', '123')
    monkeypatch.setenv('OZON_API_KEY', 'test-key')
    monkeypatch.setattr(P, 'DB', path)
    P.cmd_init()
    with P.conn() as db:
        db.execute("INSERT INTO products(query,ozon_id,state,created_at,updated_at,metrics_json) "
                   "VALUES ('测试','source-1','approved',?,?,json_object('listing',json_object('draft_id',?)))",
                   (P.now(), P.now(), uuid4().hex))


def test_lost_reservation_response_reuses_original_draft(shared_offer_store, tmp_path, monkeypatch):
    first = tmp_path / 'first.db'
    catalog(first, monkeypatch)
    reserve = OfferClient.reserve
    def lose_response(client, draft_id):
        reserve(client, draft_id)
        raise OfferGatewayError('模拟分配回复丢失')
    with monkeypatch.context() as loss:
        loss.setattr(OfferClient, 'reserve', lose_response)
        with pytest.raises(LW.ListingConflict, match='共享发号服务未确认'):
            LW.prepare_offers([1])
    assert len(shared_offer_store.list_records('123')) == 1
    copied = tmp_path / 'copied.db'
    with sqlite3.connect(first) as source, sqlite3.connect(copied) as dest:
        source.backup(dest)
    for local in (copied, first):
        monkeypatch.setattr(P, 'DB', local)
        assert LW.prepare_offers([1])['items'][0]['offer_id'] == 'OZP2-000000000001'
    catalog(tmp_path / 'independent.db', monkeypatch)
    assert LW.prepare_offers([1])['items'][0]['offer_id'] == 'OZP2-000000000002'
    assert len(shared_offer_store.list_records('123')) == 2


def test_new_machine_lists_original_draft_without_adopting_its_product(shared_offer_store, tmp_path, monkeypatch):
    catalog(tmp_path / 'original.db', monkeypatch)
    original = LW.prepare_offers([1])['items'][0]['offer_id']
    shared, = LW.shop_offer_records()
    assert shared['offer_id'] == original and shared['local_pid'] == 1
    catalog(tmp_path / 'other.db', monkeypatch)
    remote, = LW.shop_offer_records()
    assert remote['draft_id'] == shared['draft_id'] and remote['local_pid'] is None
    assert LW.publication_status(1)['offer_id'] is None
    assert set(remote) == {'draft_id', 'offer_id', 'shop', 'state', 'attempt_id',
                           'task_id', 'product_id', 'detail', 'local_pid'}


def test_winner_keeps_original_task_if_gateway_misses_report(env, shared_offer_store, monkeypatch, tmp_path):
    assert LE.save(1, _edits(), **_approval(env)) is None
    imports = []
    def seller(path, body):
        if path == '/v3/product/list':
            return {'result': {'items': []}}
        assert path == '/v3/product/import'
        imports.append(body['items'][0]['offer_id'])
        return {'result': {'task_id': 741}}
    monkeypatch.setattr(LW.OC, '_post', seller)
    monkeypatch.setattr(LW.OC, 'active_listing_category', lambda cid: {'categoryId': cid})
    monkeypatch.setattr(LW.OC, 'dictionary_contains', lambda *a, **k: True)
    monkeypatch.setattr(LW, 'upload_images', lambda pid, m: LE.manifest_urls(pid, m['reviewed_listing']))
    def offline(*args, **kwargs):
        raise OfferGatewayError('模拟回报断网')
    with monkeypatch.context() as loss:
        loss.setattr(OfferClient, 'record', offline)
        with pytest.raises(LW.ListingConflict, match='共享发号服务未确认'):
            LW.list_product(1)
    assert LW.publication_status(1)['task_id'] == 741
    assert imports == ['OZP2-000000000001']
    shared, = shared_offer_store.list_records('123')
    assert shared['state'] == 'submitting' and shared['task_id'] is None
    with pytest.raises(LW.ListingConflict):
        LW.list_product(1)
    assert len(imports) == 1
    own, = LW.shop_offer_records()
    assert own['task_id'] == 741
    queries = []
    def info(shop, key, task):
        queries.append((shop, task))
        return {'items': [{'offer_id': imports[0], 'status': 'pending'}]}
    monkeypatch.setattr(auth, 'import_info', info, raising=False)
    assert LW.refresh_shop_offer_record(own['draft_id'])['state'] == 'submitted'
    assert queries == [('123', 741)]
    monkeypatch.setattr(P, 'DB', tmp_path / 'blank.db')
    def accepted(shop, key, task):
        assert (shop, task) == ('123', 741)
        return {'items': [{'offer_id': imports[0], 'status': 'imported', 'product_id': 221}]}
    monkeypatch.setattr(auth, 'import_info', accepted)
    remote = LW.refresh_shop_offer_record(own['draft_id'])
    assert (remote['state'], remote['product_id'], remote['local_pid']) == ('imported', 221, None)
    assert shared_offer_store.get('123', own['draft_id'])['product_id'] == 221
    assert not P.DB.exists() and len(imports) == 1


@pytest.mark.parametrize('grant', ['other_owner', 'lost_reply', 'never_received'])
def test_reconfirm_only_if_shared_claim_never_arrived(env, shared_offer_store, monkeypatch, grant):
    assert LE.save(1, _edits(), **_approval(env)) is None
    claim = OfferClient.claim
    def competing_claim(client, draft, secret, **kwargs):
        if grant == 'never_received':
            raise OfferGatewayError('模拟请求尚未到达共享端')
        if grant == 'lost_reply':
            assert claim(client, draft, secret)['acquired']
            raise OfferGatewayError('模拟认领响应丢失')
        other = LW.OfferClient('123', 'test-key')
        assert claim(other, draft, uuid4().hex)['acquired']
        return claim(client, draft, secret, **kwargs)
    def seller(path, body):
        assert path == '/v3/product/list'
        return {'result': {'items': []}}
    monkeypatch.setattr(OfferClient, 'claim', competing_claim)
    monkeypatch.setattr(LW.OC, '_post', seller)
    monkeypatch.setattr(LW.OC, 'active_listing_category', lambda cid: {'categoryId': cid})
    monkeypatch.setattr(LW.OC, 'dictionary_contains', lambda *a, **k: True)
    monkeypatch.setattr(LW, 'upload_images', lambda pid, m: LE.manifest_urls(pid, m['reviewed_listing']))
    with pytest.raises(LW.ListingConflict):
        LW.list_product(1)
    winner, = shared_offer_store.list_records('123')
    assert not LW.publication_status(1)['can_publish']
    if grant == 'never_received':
        assert (winner['state'], winner['task_id']) == ('reserved', None)
        assert LW.publication_status(1)['can_recover_claim']
        assert LW.prepare_offers([1])['items'][0]['offer_id'] == winner['offer_id']
        assert LW.publication_status(1)['can_publish']
        assert shared_offer_store.get('123', winner['draft_id'])['state'] == 'reserved'
    else:
        assert (winner['state'], winner['task_id']) == ('submitting', None)
        with pytest.raises(LW.ListingConflict):
            LW.prepare_offers([1])
        assert not LW.publication_status(1)['can_publish']


def test_prior_product_evidence_prevents_rejection_retry(env, shared_offer_store, monkeypatch):
    assert LE.save(1, _edits(), **_approval(env)) is None
    receipt = {'status': 'pending', 'product_id': 805}
    def seller(path, body):
        if path == '/v3/product/list':
            return {'result': {'items': []}}
        if path == '/v3/product/import':
            return {'result': {'task_id': 471}}
        assert path == '/v1/product/import/info'
        return {'result': {'items': [{'offer_id': 'OZP2-000000000001', **receipt}]}}
    monkeypatch.setattr(LW.OC, '_post', seller)
    monkeypatch.setattr(LW.OC, 'active_listing_category', lambda cid: {'categoryId': cid})
    monkeypatch.setattr(LW.OC, 'dictionary_contains', lambda *a, **k: True)
    monkeypatch.setattr(LW, 'upload_images', lambda pid, m: LE.manifest_urls(pid, m['reviewed_listing']))
    monkeypatch.setattr(LW.time, 'sleep', lambda _: None)
    record = OfferClient.record

    def miss_product(client, *args, **fields):
        if fields.get('product_id'):
            raise OfferGatewayError('模拟商品证据补报断网')
        return record(client, *args, **fields)

    with monkeypatch.context() as loss:
        loss.setattr(OfferClient, 'record', miss_product)
        with pytest.raises(LW.ListingConflict):
            LW.list_product(1)
    row, = LW.shop_offer_records()
    assert (row['task_id'], row['product_id']) == (471, None)
    monkeypatch.setattr(auth, 'import_info', lambda shop, key, task: seller('/v1/product/import/info', {'task_id': task})['result'])
    receipt = {'status': 'pending'}
    after = LW.refresh_shop_offer_record(row['draft_id'], expected_task_id=471)
    assert (after['state'], after['product_id']) == ('uncertain', 805)
    receipt = {'status': 'failed', 'product_id': 0}
    after = LW.refresh_shop_offer_record(row['draft_id'], expected_task_id=471)
    assert (after['state'], after['product_id']) == ('uncertain', 805)
    assert not LW.publication_status(1)['can_publish']
