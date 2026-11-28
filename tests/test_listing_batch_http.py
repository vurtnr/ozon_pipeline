"""批量发布 HTTP：明确确认、原子拒绝与只读进度，全部使用临时商品。"""
import http.client
import json
from http.server import ThreadingHTTPServer
from threading import Event, Thread
from urllib.parse import urlencode

import listing_edit as LE
import listing_worker as LW
import review_server as RS
from test_listing_edit import env, _edits, _approval


def test_batch_http_guards_and_progress_do_not_duplicate_import(env, monkeypatch):
    assert LE.save(1, _edits(), **_approval(env)) is None
    uploading, release = Event(), Event()
    calls = []

    def upload(pid, metrics):
        calls.append(('upload', pid))
        uploading.set()
        assert release.wait(10)
        return LE.manifest_urls(pid, metrics['reviewed_listing'])

    def seller(path, body):
        if path == '/v3/product/list':
            return {'result': {'items': []}}
        calls.append((path, body))
        if path == '/v3/product/import':
            return {'result': {'task_id': 123456}}
        if path == '/v3/product/info/list':
            return {'items': [{'id': 7654321, 'offer_id': 'OZP1-000000000001',
                               'statuses': {'moderate_status': 'approved'},
                               'visibility_details': {'has_price': True, 'has_stock': True},
                               'availabilities': [{'availability': 'AVAILABLE'}]}]}
        assert path == '/v1/product/import/info'
        return {'result': {'items': [{'offer_id': 'OZP1-000000000001', 'status': 'imported', 'product_id': 7654321}]}}

    monkeypatch.setattr(LW, 'upload_images', upload)
    monkeypatch.setattr(LW.OC, '_post', seller)
    monkeypatch.setattr(LW.OC, 'active_listing_category', lambda cid: {'categoryId': cid})
    monkeypatch.setattr(LW.OC, 'dictionary_contains', lambda *a, **k: True)
    monkeypatch.setattr(LW.time, 'sleep', lambda _: None)
    with ThreadingHTTPServer(('127.0.0.1', 0), RS.Handler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        client = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)

        def request(method, path, fields=(), action=None):
            headers = {'Content-Type': 'application/x-www-form-urlencoded'}
            if action:
                headers['X-Review-Action'] = action
            client.request(method, path, body=urlencode(fields), headers=headers)
            response = client.getresponse()
            return response.status, json.loads(response.read())

        try:
            assert request('GET', '/api/listing-batches/latest') == (200, {'ok': True, 'batch': None})
            fields = [('confirm', 'publish'), ('pid', '1')]
            assert request('POST', '/api/listing-batches', fields)[0] == 403
            assert request('POST', '/api/listing-batches', [('pid', '1')], 'publish')[0] == 400
            for invalid in ('0', '-1', 'invalid'):
                assert request('POST', '/api/listing-batches', [('confirm', 'publish'), ('pid', invalid)], 'publish')[0] == 400
            assert request('POST', '/api/listing-batches', [('confirm', 'publish')], 'publish')[0] == 400
            prepare = [('confirm', 'prepare'), ('pid', '1')]
            assert request('POST', '/api/listing-batches/prepare', prepare + [('pid', '999')], 'publish')[0] == 404
            code, prepared = request('POST', '/api/listing-batches/prepare', prepare, 'publish')
            assert code == 200 and prepared['items'] == [{'pid': 1, 'offer_id': 'OZP1-000000000001'}]
            fields.append(('offer_id', prepared['items'][0]['offer_id']))
            assert LW.publication_status(1)['can_publish'] and not calls
            code, started = request('POST', '/api/listing-batches', fields + [('pid', '1')], 'publish')
            assert code == 202 and uploading.wait(5)
            batch_id = started['batch']['batch_id']
            path = '/api/listing-batches/' + batch_id
            code, current = request('GET', path)
            assert code == 200 and current['batch']['active']
            assert current['batch']['total'] == 1 and current['batch']['completed'] == 0
            assert request('POST', '/api/listing-batches', fields, 'publish')[0] == 409
            assert calls == [('upload', 1)]
            release.set()
            for _ in range(100):
                code, final = request('GET', path)
                if not final['batch']['active']:
                    break
                Event().wait(.02)
            batch = final['batch']
            assert code == 200 and not batch['active']
            assert batch['completed'] == batch['imported'] == 1
            assert batch['failed'] == batch['uncertain'] == batch['interrupted'] == 0
            assert batch['items'][0]['product_id'] == 7654321
            assert batch['items'][0]['offer_id'] == 'OZP1-000000000001'
            assert sum(path == '/v3/product/import' for path, _ in calls) == 1
            assert request('GET', '/api/listing-batches/latest')[1]['batch']['batch_id'] == batch_id
            assert request('GET', '/api/listing-batches/' + 'f' * 32)[0] == 404
        finally:
            release.set()
            client.close()
            server.shutdown()
