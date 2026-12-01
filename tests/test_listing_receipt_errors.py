"""Ozon 导入回执中的错误、警告及明确拒收。"""
import io
import json
from types import SimpleNamespace
import urllib.error

import pytest

import listing_edit as LE
import listing_worker as LW
import pipeline as P
from ozon_client import _post as seller_post
from test_listing_edit import env, _edits, _approval
from test_listing_batch import _approved, _done


def test_batch_imported_with_error_is_not_a_third_success(env, monkeypatch):
    assert LE.save(1, _edits(), **_approval(env)) is None
    _approved(env, 2)
    _approved(env, 3)
    calls = []
    offers = []

    def seller(path, body):
        calls.append(path)
        if path == '/v3/product/import':
            offers.append(body['items'][0]['offer_id'])
            return {'result': {'task_id': 1000 + len(offers)}}
        if path == '/v3/product/info/list':
            pid = int(body['product_id'][0]) - 7000000
            return {'items': [{'id': 7000000 + pid, 'offer_id': offers[pid - 1],
                               'statuses': {'moderate_status': 'approved'},
                               'visibility_details': {'has_price': True, 'has_stock': True},
                               'availabilities': [{'availability': 'AVAILABLE'}]}]}
        assert path == '/v1/product/import/info'
        pid = body['task_id'] - 1000
        errors = [{'code': 'description_category_has_no_description_type', 'level': 'error',
                   'message': 'private upstream detail'}] if pid == 2 else []
        return {'result': {'items': [{'offer_id': offers[pid - 1], 'status': 'imported',
                                      'product_id': 7000000 + pid, 'errors': errors}]}}

    monkeypatch.setattr(LW.OC, '_post', seller)
    monkeypatch.setattr(LW.OC, 'active_listing_category', lambda cid: {'categoryId': cid})
    monkeypatch.setattr(LW.OC, 'dictionary_contains', lambda *a, **k: True)
    monkeypatch.setattr(LW, 'time', SimpleNamespace(sleep=lambda _: None))
    monkeypatch.setattr(LW, 'upload_images', lambda pid, m: LE.manifest_urls(pid, m['reviewed_listing']))
    batch = _done(LW.start_batch([1, 2, 3])['batch']['batch_id'])
    assert (batch['completed'], batch['imported'], batch['uncertain'], batch['failed']) == (3, 2, 1, 0), \
        '带 error 的 imported 回执不能把缺失商品计为第 3 件成功'
    item = batch['items'][1]
    assert item['stage'] == 'uncertain' and item['task_id'] == 1002
    assert item['product_id'] is None and not item['can_publish']
    assert 'description_category_has_no_description_type' in item['error']
    assert 'private upstream detail' not in json.dumps(batch)
    with P.conn() as c:
        row = c.execute('SELECT state,metrics_json FROM products WHERE id=2').fetchone()
    metrics = json.loads(row['metrics_json'])
    assert row['state'] == 'approved' and not metrics.get('ozon_product_id')
    assert metrics['listing']['product_id'] == 7000002  # 原回执 ID 留作排错，不冒充新商品成功证据。
    assert item['offer_id'] == offers[1]
    assert calls.count('/v3/product/import') == 3


@pytest.mark.parametrize('level', ['warning', None])
def test_only_explicit_warnings_can_accompany_success(env, monkeypatch, level):
    assert LE.save(1, _edits(), **_approval(env)) is None
    offer_id = None

    def seller(path, body):
        nonlocal offer_id
        if path == '/v3/product/import':
            offer_id = body['items'][0]['offer_id']
            return {'result': {'task_id': 123456}}
        if path == '/v3/product/info/list':
            return {'items': []}
        assert path == '/v1/product/import/info' and body['task_id'] == 123456
        return {'result': {'items': [{'offer_id': offer_id, 'status': 'imported', 'product_id': 7000001,
                                      'errors': [{'code': 'image_notice', 'level': level}]}]}}

    monkeypatch.setattr(LW.OC, '_post', seller)
    monkeypatch.setattr(LW.OC, 'active_listing_category', lambda cid: {'categoryId': cid})
    monkeypatch.setattr(LW.OC, 'dictionary_contains', lambda *a, **k: True)
    monkeypatch.setattr(LW, 'time', SimpleNamespace(sleep=lambda _: None))
    monkeypatch.setattr(LW, 'upload_images', lambda pid, m: LE.manifest_urls(pid, m['reviewed_listing']))
    if level == 'warning':
        assert LW.list_product(1) == {'product_id': 7000001}
    else:
        with pytest.raises(RuntimeError):
            LW.list_product(1)
        status = LW.publication_status(1)
        assert status['stage'] == 'uncertain' and status['can_refresh'] and not status['can_publish']


def test_confirmed_rejection_can_retry_with_a_new_offer(env, monkeypatch):
    assert LE.save(1, _edits(), **_approval(env)) is None
    submissions = []

    def seller(path, body):
        if path == '/v3/product/import':
            submissions.append(body['items'][0]['offer_id'])
            return {'result': {'task_id': len(submissions)}}
        if path == '/v3/product/info/list':
            return {'items': []}
        assert path == '/v1/product/import/info'
        first = body['task_id'] == 1
        return {'result': {'items': [{'offer_id': submissions[-1], 'status': 'failed' if first else 'imported',
                                      'product_id': 0 if first else 7000001}]}}

    monkeypatch.setattr(LW.OC, '_post', seller)
    monkeypatch.setattr(LW.OC, 'active_listing_category', lambda cid: {'categoryId': cid})
    monkeypatch.setattr(LW.OC, 'dictionary_contains', lambda *a, **k: True)
    monkeypatch.setattr(LW, 'time', SimpleNamespace(sleep=lambda _: None))
    monkeypatch.setattr(LW, 'upload_images', lambda pid, m: LE.manifest_urls(pid, m['reviewed_listing']))
    with pytest.raises(RuntimeError, match='拒绝导入'):
        LW.list_product(1)
    with P.conn() as c:
        assert tuple(c.execute('SELECT offer_id,offer_shop FROM products WHERE id=1').fetchone()) == (None, None)
    status = LW.publication_status(1)
    assert status['offer_id'] == submissions[0]
    assert status['stage'] == 'failed' and status['can_publish']
    assert len(submissions) == 1
    assert LW.list_product(1) == {'product_id': 7000001}
    assert len(submissions) == 2 and submissions[0] != submissions[1]
    assert LW.publication_status(1)['offer_id'] == submissions[1]


@pytest.mark.parametrize('status,body,diagnosis', [
    (403, b'{"code":7,"message":"private upstream detail"}', 'API 访问已停用'),
    (502, b'<html>private upstream detail</html>', 'HTTP 502'),
])
def test_batch_reports_seller_submission_failure_for_manual_verification(env, monkeypatch, status, body, diagnosis):
    assert LE.save(1, _edits(), **_approval(env)) is None
    calls = []

    def denied(req, **kwargs):
        calls.append(req.full_url)
        raise urllib.error.HTTPError(req.full_url, status, 'private reason', {}, io.BytesIO(body))

    def upload(pid, metrics):
        calls.append('upload')
        return LE.manifest_urls(pid, metrics['reviewed_listing'])

    monkeypatch.setattr(LW.OC, '_post', seller_post)
    monkeypatch.setattr(LW.OC.urllib.request, 'urlopen', denied)
    monkeypatch.setattr(LW, 'upload_images', upload)
    monkeypatch.setattr(LW.OC, 'active_listing_category', lambda cid: {'categoryId': cid})
    monkeypatch.setattr(LW.OC, 'dictionary_contains', lambda *a, **k: True)
    batch = _done(LW.start_batch([1])['batch']['batch_id'])
    assert (batch['imported'], batch['uncertain']) == (0, 1)
    item = batch['items'][0]
    assert diagnosis in item['error']
    assert f'HTTP {status}' in item['error']
    assert item['task_id'] is None and item['offer_id'] and not item['can_publish']
    assert 'private' not in json.dumps(batch)
    assert calls == ['upload', LW.OC.API + '/v3/product/import']
