"""两个独立客户端经真实回环 HTTP 接入共享账本；店铺凭据与平台盘点均为合成数据。"""
import http.client
import json
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import pytest

from shared_offer_auth import OfferAuthError
from shared_offer_client import OfferClient, OfferGatewayError
from shared_offer_gateway import create_server
from shared_offer_store import OfferStore


@pytest.fixture
def gateway(tmp_path):
    store = OfferStore(tmp_path / 'ledger.sqlite', tmp_path / 'guard.sqlite')
    store.initialize()
    keys = {'11': {'old-key', 'rotated-key'}, '22': {'other-key'}, '33': {'new-key'}}
    scanned = []

    def authenticate(client_id, api_key):
        shop = client_id.lstrip('0')
        if api_key not in keys.get(shop, ()):
            raise OfferAuthError('店铺凭据无效')
        return shop

    def verify_prefix(client_id, api_key, prefix):
        scanned.append((authenticate(client_id, api_key), prefix))

    with create_server(('127.0.0.1', 0), store, {'11': 'OZP2-', '22': 'SHOP-'},
                       authenticate=authenticate, verify_prefix=verify_prefix) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}', scanned
        finally:
            server.shutdown()
            thread.join()


def test_two_clients_activate_once_and_recover_reservations(gateway, monkeypatch):
    url, scanned = gateway
    monkeypatch.setenv('OZON_SHARED_LEDGER_URL', url)
    first = OfferClient('011', 'old-key')
    second = OfferClient('11', 'rotated-key')
    with ThreadPoolExecutor(2) as workers:
        left, right = workers.map(lambda client: client.reserve('blue'), (first, second))
    assert left == right == second.get('blue')
    assert left['offer_id'] == 'OZP2-000000000001'
    assert second.reserve('red')['offer_id'] == 'OZP2-000000000002'
    assert first.activate() == {'shop': '11', 'prefix': 'OZP2-'}
    assert [record['draft_id'] for record in second.list_records()] == ['blue', 'red']
    assert scanned == [('11', 'OZP2-')]
    with pytest.raises(OfferGatewayError):
        OfferClient('33', 'new-key').reserve('unapproved')
    with pytest.raises(OfferGatewayError):
        OfferClient('11', 'wrong-key').list_records()


def post(url, action, fields, shop, key):
    with closing(http.client.HTTPConnection(urlsplit(url).netloc, timeout=2)) as conn:
        conn.request('POST', '/v1/offers/' + action, json.dumps(fields),
                     {'Content-Type': 'application/json', 'Client-Id': shop, 'Api-Key': key})
        with conn.getresponse() as response:
            return response.status, json.load(response)


def test_only_matching_shop_attempt_and_task_can_record_sanitized_receipts(gateway):
    url, _ = gateway
    first = OfferClient('11', 'old-key', base_url=url)
    second = OfferClient('11', 'rotated-key', base_url=url)
    other = OfferClient('22', 'other-key', base_url=url)
    first.reserve('blue')
    with ThreadPoolExecutor(2) as workers:
        clients = (first, second)
        claims = list(workers.map(lambda c, a: c.claim('blue', a), clients, ('left', 'right')))
    assert sorted(row['acquired'] for row in claims) == [False, True]
    owner = next(row['attempt_id'] for row in claims if row['acquired'])
    assert not first.claim('blue', owner)['acquired']
    assert other.list_records() == []
    for action in (other.get, other.reserve, lambda d: other.claim(d, owner),
                   lambda d: other.record(d, owner, 'submitted', task_id=17)):
        with pytest.raises(OfferGatewayError):
            action('blue')
    assert post(url, 'get', {'draft_id': 'blue', 'shop': '11'}, '22', 'other-key')[0] == 400
    with pytest.raises(OfferGatewayError):
        first.record('blue', 'not-the-owner', 'submitted', task_id=17)
    first.record('blue', owner, 'submitted', task_id=17)
    with pytest.raises(OfferGatewayError):
        second.record('blue', owner, 'imported', task_id=18, product_id=55)
    status, receipt = post(url, 'record', {
        'draft_id': 'blue', 'attempt_id': owner, 'state': 'failed', 'task_id': 17,
        'detail': {'confirmed_rejection': True, 'Api-Key': 'old-key', 'result': {'items': ['private']}},
    }, '11', 'rotated-key')
    assert status == 200
    assert second.get('blue')['detail'] == receipt['detail'] == {'confirmed_rejection': True}
    assert not first.claim('blue', 'retry')['acquired']
    assert second.claim('blue', 'retry', expected_failed_attempt_id=owner)['acquired']
    with pytest.raises(OfferGatewayError):
        first.record('blue', owner, 'failed', task_id=17, detail={'confirmed_rejection': True})
    second.record('blue', 'retry', 'uncertain', detail={'raw_response': 'private'})
    assert first.get('blue')['detail'] is None
    assert not first.claim('blue', 'blind-retry')['acquired']


def test_cli_serves_only_initialized_store_and_restores_verified_snapshot(tmp_path):
    ledger = tmp_path / 'live.sqlite'
    guard = tmp_path / 'independent' / 'guard.sqlite'
    snapshot = tmp_path / 'backup.sqlite'

    def command(action, *extra):
        return [sys.executable, '-m', 'shared_offer_gateway', action, '--db', str(ledger),
                '--guard', str(guard), *extra]

    def run(action, *extra, check=True):
        return subprocess.run(command(action, *extra), capture_output=True, text=True, timeout=5, check=check)

    assert run('serve', '--port', '0', check=False).returncode != 0
    assert not ledger.exists() and not guard.exists()
    run('init')
    run('backup', '--snapshot', str(snapshot))
    ledger.unlink()
    run('restore', '--snapshot', str(snapshot))
    assert ledger.is_file()
    with subprocess.Popen(command('serve', '--port', '0', '--exclusive-prefix', '11=OZP2-'),
                          stdout=subprocess.PIPE, text=True) as process:
        try:
            url = process.stdout.readline().strip()
            assert url.startswith('http://127.0.0.1:')
            # 畸形请求在鉴权前就应返回 400；绝不触发真实店铺调用。
            assert post(url, 'activate', {'shop': '11'}, '11', 'synthetic')[0] == 400
        finally:
            process.terminate()
            process.wait(timeout=5)


def test_saved_local_settings_cannot_redirect_shop_credentials(tmp_path, monkeypatch):
    (tmp_path / '.env').write_text('OZON_SHARED_LEDGER_URL=http://127.0.0.1:19999\n', encoding='utf-8')
    monkeypatch.delenv('OZON_SHARED_LEDGER_URL', raising=False)
    env = {**os.environ, 'OZON_RUNTIME_ROOT': str(tmp_path)}
    script = '''
import config
from shared_offer_client import OfferClient, OfferGatewayError
try:
    OfferClient('11', 'synthetic')
except OfferGatewayError:
    pass
else:
    raise AssertionError('客户运行目录中的 .env 不能指定店铺凭据接收方')
'''
    result = subprocess.run([sys.executable, '-c', script], env=env, capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stderr
    for url in ('http://192.0.2.1', 'file:///tmp/ledger', 'https://user@publisher.invalid',
                'https://publisher.invalid/?key=credential', 'https://publisher.invalid/#where'):
        with pytest.raises(OfferGatewayError):
            OfferClient('11', 'synthetic', base_url=url)
    OfferClient('11', 'synthetic', base_url='https://publisher.invalid/ledger')


def test_client_rejects_redirects_and_unrelated_success_receipts():
    paths = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            paths.append(self.path)
            fields = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            if self.path.endswith('/activate'):
                self.send_response(307)
                self.send_header('Location', '/redirected')
                self.end_headers()
            else:
                self.send_response(200)
                self.end_headers()
                unrelated = dict(fields, shop='11', attempt_id='somebody-else', offer_id='OZP2-000000000001')
                self.wfile.write(json.dumps(unrelated).encode())

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
        thread.start()
        try:
            client = OfferClient('11', 'synthetic', base_url=f'http://127.0.0.1:{server.server_port}')
            with pytest.raises(OfferGatewayError):
                client.activate()
            with pytest.raises(OfferGatewayError):
                client.record('blue', 'owner', 'submitted', task_id=17)
            assert paths == ['/v1/offers/activate', '/v1/offers/record']
        finally:
            server.shutdown()
            thread.join()
