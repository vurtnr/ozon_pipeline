"""网页显式发布：复用真实 worker，只拦截 OSS/Ozon；临时数据，不碰真实店铺。"""
import http.client
import json
from http.server import ThreadingHTTPServer
from threading import Event, Thread
from urllib.parse import urlencode

import pytest

import listing_edit as LE
import listing_worker as LW
import pipeline as P
import review_server as RS
from test_listing_edit import env, _edits, _approval


def test_confirmed_publish_uploads_once_and_exposes_task_result(env, monkeypatch):
    assert LE.save(1, _edits(), **_approval(env)) is None
    uploading, release, imported = Event(), Event(), Event()
    calls, uploaded = [], []
    def upload(pid, metrics):
        calls.append(('upload', pid))
        uploading.set()
        assert release.wait(8)
        uploaded.append(LE.manifest_urls(pid, metrics['reviewed_listing']))
        return uploaded[-1]
    def seller(path, body):
        if path == '/v3/product/list':
            return {'result': {'items': []}}
        calls.append((path, body))
        if path == '/v3/product/import':
            item = body['items'][0]
            assert item['offer_id'] == offer_id and item['name'] == 'Новый титул'
            assert item['price'] == '83.31' and item['weight'] == 500
            assert item['primary_image'] == uploaded[0][0]
            assert item['images'] == uploaded[0][1:]
            return {'result': {'task_id': 123456}}
        if path == '/v3/product/info/list':
            return {'items': [{'id': 7654321, 'offer_id': offer_id,
                               'statuses': {'moderate_status': 'approved'},
                               'visibility_details': {'has_price': True, 'has_stock': True},
                               'availabilities': [{'availability': 'AVAILABLE'}]}]}
        assert path == '/v1/product/import/info' and body == {'task_id': 123456}
        imported.set()
        return {'result': {'items': [{'offer_id': offer_id, 'status': 'imported', 'product_id': 7654321}]}}
    monkeypatch.setattr(LW, 'upload_images', upload)
    monkeypatch.setattr(LW.OC, '_post', seller)
    monkeypatch.setattr(LW.OC, 'active_listing_category', lambda cid: {'categoryId': cid})
    monkeypatch.setattr(LW.OC, 'dictionary_contains', lambda *a, **k: True)
    monkeypatch.setattr(LW.time, 'sleep', lambda _: None)
    with ThreadingHTTPServer(('127.0.0.1', 0), RS.Handler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        client = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)
        def request(method, path, fields=None, action=None):
            headers = {'Content-Type': 'application/x-www-form-urlencoded'}
            if action: headers['X-Review-Action'] = action
            client.request(method, path, body=urlencode(fields or {}), headers=headers)
            response = client.getresponse()
            raw = response.read()
            return response.status, raw
        try:
            code, html = request('GET', '/product/1')
            assert code == 200 and '确认并提交 Ozon' in html.decode()
            assert not calls, '浏览详情不能自动上传或导入'
            code, _ = request('POST', '/api/products/1/publish', {'confirm': 'publish'})
            assert code == 403 and not calls
            code, _ = request('POST', '/api/products/1/publish', {}, 'publish')
            assert code == 400 and not calls
            code, response = request('POST', '/api/products/1/listing-prepare', {'confirm': 'prepare'}, 'publish')
            assert code == 200 and not calls
            offer_id = json.loads(response)['items'][0]['offer_id']
            assert offer_id == 'OZP2-000000000001'
            fields = {'confirm': 'publish', 'offer_id': offer_id}
            assert request('POST', '/api/products/1/publish', {**fields, 'offer_id': 'OZP2-000000000002'}, 'publish')[0] == 409
            assert not calls
            code, response = request('POST', '/api/products/1/publish', fields, 'publish')
            assert code == 202, response.decode()
            assert uploading.wait(5)
            code, _ = request('POST', '/api/products/1/publish', fields, 'publish')
            assert code == 409 and calls == [('upload', 1)]
            code, response = request('GET', '/api/products/1/listing')
            status = json.loads(response)
            assert code == 200 and status['active'] and status['stage'] == 'uploading'
            release.set()
            assert imported.wait(5)
            # HTTP 状态查询等到工作线程完成本地成功回执，不能按远端请求已到达就算通过。
            for _ in range(30):
                code, response = request('GET', '/api/products/1/listing')
                status = json.loads(response)
                if not status['active']: break
                Event().wait(.02)
            assert code == 200 and status['stage'] == 'imported' and status['product_id'] == 7654321
            assert status['task_id'] == 123456 and not status['can_publish']
            code, _ = request('POST', '/api/products/1/publish', fields, 'publish')
            assert code == 409
            assert sum(path == '/v3/product/import' for path, _ in calls) == 1
            with P.conn() as conn:
                assert conn.execute('SELECT state FROM products WHERE id=1').fetchone()[0] == 'listed'
        finally:
            release.set()
            client.close()
            server.shutdown()


@pytest.mark.parametrize('matched', [True, False])
def test_uncertain_task_can_only_be_queried_not_resubmitted(env, monkeypatch, matched):
    assert LE.save(1, _edits(), **_approval(env)) is None
    with P.conn() as conn:
        metrics = json.loads(conn.execute('SELECT metrics_json FROM products WHERE id=1').fetchone()[0])
        metrics['listing'] = {'stage': 'uncertain', 'task_id': 123456}
        conn.execute('UPDATE products SET metrics_json=? WHERE id=1', (json.dumps(metrics),))
    calls = []
    query_started, release = Event(), Event()
    def seller(path, body):
        calls.append((path, body))
        if path == '/v3/product/info/list':
            return {'items': [{'id': 7654321, 'offer_id': 'ozp-1',
                               'statuses': {'moderate_status': 'approved'},
                               'visibility_details': {'has_price': True, 'has_stock': True},
                               'availabilities': [{'availability': 'AVAILABLE'}]}]}
        assert path == '/v1/product/import/info' and body == {'task_id': 123456}
        query_started.set()
        assert release.wait(5)
        return {'result': {'items': [{'offer_id': 'ozp-1' if matched else 'ozp-2', 'status': 'imported', 'product_id': 7654321}]}}
    monkeypatch.setattr(LW.OC, '_post', seller)
    with ThreadingHTTPServer(('127.0.0.1', 0), RS.Handler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        client = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)
        try:
            client.request('POST', '/api/products/1/publish', body='confirm=publish&offer_id=ozp-1',
                           headers={'X-Review-Action': 'publish'})
            response = client.getresponse(); response.read()
            assert response.status == 409 and not calls
            assert LW.publication_status(1)['can_refresh']
            client.request('POST', '/api/products/1/listing-refresh', body='task_id=123455',
                           headers={'X-Review-Action': 'publish'})
            response = client.getresponse(); response.read()
            assert response.status == 409 and not calls
            client.request('POST', '/api/products/1/listing-refresh', body='task_id=123456',
                           headers={'X-Review-Action': 'publish'})
            response = client.getresponse(); response.read()
            assert response.status == 202 and query_started.wait(5)
            release.set()
            for _ in range(50):
                status = LW.publication_status(1)
                if not status['active']: break
                Event().wait(.02)
            if matched:
                assert status['stage'] == 'imported' and status['product_id'] == 7654321
                assert status['offer_id'] == 'ozp-1' and status['offer_shop'] == '123'
            else:
                assert status['stage'] == 'uncertain' and status['product_id'] is None
                assert status['can_refresh'] and not status['can_publish']
            assert calls[0] == ('/v1/product/import/info', {'task_id': 123456})
            assert not any(path == '/v3/product/import' for path, _ in calls)
        finally:
            release.set()
            client.close()
            server.shutdown()
