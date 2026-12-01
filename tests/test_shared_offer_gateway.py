"""两个独立客户端经真实回环 HTTP 接入共享账本；店铺凭据与平台盘点均为合成数据。"""
import http.client
import io
import json
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from uuid import uuid4

import pytest

from shared_offer_auth import OfferAuthError
from shared_offer_client import OfferClient, OfferGatewayError, OfferTaskChanged, public_attempt_id
from shared_offer_gateway import create_server
from shared_offer_store import OfferStore


@pytest.fixture
def ledger(tmp_path):
    store = OfferStore(tmp_path / 'ledger.sqlite', tmp_path / 'guard.sqlite')
    store.initialize()
    return store


@pytest.fixture
def gateway(ledger):
    keys = {'11': {'old-key', 'rotated-key'}, '22': {'other-key'}, '33': {'new-key'}}
    scanned = []

    def authenticate(client_id, api_key):
        shop = client_id.lstrip('0')
        if api_key not in keys.get(shop, ()):
            raise OfferAuthError('店铺凭据无效')
        return shop

    def verify_prefix(client_id, api_key, prefix):
        scanned.append((authenticate(client_id, api_key), prefix))

    with create_server(('127.0.0.1', 0), ledger, {'11': 'OZP2-', '22': 'SHOP-'},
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


@pytest.fixture
def seller_receipts(monkeypatch):
    calls, replies = [], []

    class SellerConnection:
        def __init__(self, host, *, timeout):
            assert host == 'api-seller.ozon.ru' and timeout > 0

        def request(self, method, path, body, headers):
            calls.append((method, path, headers['Client-Id'], headers['Api-Key'], json.loads(body)))
            status, payload = replies.pop(0)
            if callable(payload):
                payload = payload()
            self.response = io.BytesIO(json.dumps(payload).encode())
            self.response.status = status

        def getresponse(self):
            return self.response

        def close(self):
            pass

    monkeypatch.setattr(http.client, 'HTTPSConnection', SellerConnection)
    return calls, replies


def test_refresh_uses_original_shop_task_and_matching_offer(gateway, seller_receipts):
    url, _ = gateway
    calls, replies = seller_receipts
    owner = OfferClient('11', 'old-key', base_url=url)
    reader = OfferClient('011', 'rotated-key', base_url=url)
    other = OfferClient('22', 'other-key', base_url=url)
    offer = owner.reserve('blue')['offer_id']
    secret = uuid4().hex
    assert owner.claim('blue', secret)['acquired']
    assert reader.refresh('blue') == reader.get('blue')
    owner.record('blue', secret, 'submitted', task_id=17)
    with pytest.raises(OfferGatewayError):
        other.refresh('blue')
    assert post(url, 'refresh', {'draft_id': 'blue', 'task_id': 91}, '11', 'rotated-key')[0] == 400
    assert not calls
    replies.append((200, {'result': {'items': [
        {'offer_id': 'other-offer', 'product_id': 77, 'status': 'imported'},
        {'offer_id': offer, 'product_id': 88, 'status': 'imported', 'errors': [{'level': 'warning'}]},
    ]}}))
    confirmed = reader.refresh('blue')
    assert (confirmed['state'], confirmed['task_id'], confirmed['product_id']) == ('imported', 17, 88)
    assert confirmed['attempt_id'] == reader.get('blue')['attempt_id'] != secret
    assert owner.refresh('blue') == confirmed
    assert calls == [('POST', '/v1/product/import/info', '11', 'rotated-key', {'task_id': 17})]


@pytest.fixture
def submitted(gateway):
    url, _ = gateway
    owner = OfferClient('11', 'old-key', base_url=url)
    reader = OfferClient('11', 'rotated-key', base_url=url)
    secret = uuid4().hex
    offer = owner.reserve('blue')['offer_id']
    assert owner.claim('blue', secret)['acquired']
    owner.record('blue', secret, 'submitted', task_id=17)
    return owner, reader, secret, offer


@pytest.mark.parametrize('result', [
    {'items': []}, {'items': [{'offer_id': 'other', 'status': 'failed'}]},
    {'items': [{'status': 'pending'}]}, {'items': [{'status': 'skipped'}]},
    {'items': [{'status': 'unexpected'}]}, {'items': [{'status': 'imported'}]},
    {'items': [{'status': 'failed', 'product_id': False}]},
    {'items': [{'status': 'failed', 'product_id': '0'}]},
    {'items': [{'status': 'failed'}, {'status': 'imported', 'product_id': 88}]},
    {'items': [{'status': 'failed'}], 'task_id': 18},
    {'items': [{'status': 'failed'}], 'total': 2},
])
def test_ambiguous_receipt_keeps_original_submission(submitted, seller_receipts, result):
    _, reader, _, offer = submitted
    _, replies = seller_receipts
    before = reader.get('blue')
    items = [{'offer_id': offer, **item} for item in result['items']]
    replies.append((200, {'result': {**result, 'items': items}}))
    assert reader.refresh('blue') == before
    assert not reader.claim('blue', uuid4().hex, expected_failed_attempt_id=before['attempt_id'])['acquired']


def test_product_evidence_survives_conflicting_late_receipts(submitted, seller_receipts):
    _, reader, _, offer = submitted
    _, replies = seller_receipts
    for status, product in [('failed', 88), ('failed', 0), ('imported', 99)]:
        replies.append((200, {'result': {'items': [{'offer_id': offer, 'status': status, 'product_id': product}]}}))
        row = reader.refresh('blue')
        assert row['state'] in ('submitted', 'uncertain') and row['product_id'] == 88
        assert not reader.claim('blue', uuid4().hex, expected_failed_attempt_id=row['attempt_id'])['acquired']
    replies.append((200, {'result': {'items': [{'offer_id': offer, 'status': 'imported', 'product_id': 88}]}}))
    assert reader.refresh('blue')['state'] == 'imported'


def test_submission_owner_cannot_assert_platform_terminal_state(gateway):
    url, _ = gateway
    owner = OfferClient('11', 'old-key', base_url=url)
    owner.reserve('blue')
    secret = uuid4().hex
    assert owner.claim('blue', secret)['acquired']
    with pytest.raises(OfferGatewayError):
        owner.record('blue', secret, 'failed', detail={'confirmed_rejection': True})
    assert owner.get('blue')['state'] == 'submitting'
    owner.record('blue', secret, 'submitted', task_id=17)
    for state, product_id in [('failed', None), ('imported', 88)]:
        with pytest.raises(OfferGatewayError):
            owner.record('blue', secret, state, task_id=17, product_id=product_id,
                         detail={'confirmed_rejection': True})
    assert owner.get('blue')['state'] == 'submitted'
    assert not owner.claim('blue', uuid4().hex, expected_failed_attempt_id=public_attempt_id(secret))['acquired']


def test_explicit_rejection_without_product_allows_one_confirmed_retry(submitted, seller_receipts):
    owner, reader, secret, offer = submitted
    _, replies = seller_receipts
    receipt = (200, {'result': {'items': [{'offer_id': offer, 'status': 'failed', 'product_id': 0,
                                          'errors': [{'message': 'private platform detail'}]}]}})
    replies.extend([receipt, receipt, receipt])
    failed = reader.refresh('blue')
    assert failed['state'] == 'failed' and failed['product_id'] is None
    assert failed['detail'] == {'confirmed_rejection': True}
    assert owner.refresh('blue') == failed
    retry = uuid4().hex
    assert not reader.claim('blue', retry)['acquired']
    assert reader.claim('blue', retry, expected_failed_attempt_id=failed['attempt_id'])['acquired']
    with pytest.raises(OfferGatewayError):
        owner.record('blue', secret, 'imported', task_id=17, product_id=88)
    assert reader.get('blue')['task_id'] is None


@pytest.mark.parametrize(('status', 'product', 'expected'), [
    ('imported', 88, 'imported'), ('pending', 88, 'uncertain'), ('pending', None, 'uncertain'),
])
def test_in_flight_original_evidence_blocks_retry(submitted, seller_receipts, status, product, expected):
    owner, reader, secret, offer = submitted
    _, replies = seller_receipts

    def finish_old_task_after_failure():
        replies.append((200, {'result': {'items': [{'offer_id': offer, 'status': 'failed'}]}}))
        failed = owner.refresh('blue')
        assert failed['state'] == 'failed'
        assert not reader.claim('blue', uuid4().hex, expected_failed_attempt_id=failed['attempt_id'])['acquired']
        return {'result': {'items': [{'offer_id': offer, 'status': status, 'product_id': product}]}}

    replies.append((200, finish_old_task_after_failure))
    result = reader.refresh('blue', expected_task_id=17, expected_attempt_id=public_attempt_id(secret))
    assert (result['state'], result['task_id'], result['product_id']) == (expected, 17, product)
    assert not owner.claim('blue', uuid4().hex, expected_failed_attempt_id=result['attempt_id'])['acquired']
    if product is None:
        replies.append((200, {'result': {'items': [{'offer_id': offer, 'status': 'failed'}]}}))
        assert reader.refresh('blue')['state'] == 'uncertain'


def test_retry_rechecks_the_original_failed_task_for_success(submitted, seller_receipts):
    owner, reader, _, offer = submitted
    calls, replies = seller_receipts
    replies.append((200, {'result': {'items': [{'offer_id': offer, 'status': 'failed'}]}}))
    failed = reader.refresh('blue')
    replies.append((200, {'result': {'items': [{'offer_id': offer, 'status': 'imported', 'product_id': 88}]}}))
    result = owner.claim('blue', uuid4().hex, expected_failed_attempt_id=failed['attempt_id'])
    assert (result['acquired'], result['state'], result['task_id'], result['product_id']) == (False, 'imported', 17, 88)
    assert [call[-1] for call in calls] == [{'task_id': 17}, {'task_id': 17}]


@pytest.mark.parametrize('status', [200, 307, 500])
def test_platform_error_does_not_disclose_body_or_change_submission(submitted, seller_receipts, status, capsys):
    _, reader, _, offer = submitted
    calls, replies = seller_receipts
    before = reader.get('blue')
    replies.append((status, {'message': 'private rotated-key',
                             'result': {'items': [{'offer_id': offer, 'status': 'failed'}]}}))
    with pytest.raises(OfferGatewayError) as error:
        reader.refresh('blue')
    output = capsys.readouterr()
    assert 'rotated-key' not in str(error.value) + output.out + output.err
    assert reader.get('blue') == before and len(calls) == 1


def test_legacy_public_identifier_only_allows_platform_reconciliation(ledger, gateway, seller_receipts):
    url, _ = gateway
    _, replies = seller_receipts
    client = OfferClient('11', 'old-key', base_url=url)
    offer = client.reserve('old')['offer_id']
    old_id = uuid4().hex
    ledger.claim('11', 'old', old_id)
    ledger.record('11', 'old', old_id, 'submitted', task_id=17, detail={'private': 'old-key'})
    shared = client.get('old')
    assert shared['attempt_id'] != old_id and shared['detail'] is None
    with pytest.raises(OfferGatewayError):
        client.record('old', old_id, 'failed', task_id=17, detail={'confirmed_rejection': True})
    replies.append((200, {'result': {'items': [{'offer_id': offer, 'status': 'failed'}]}}))
    failed = client.refresh('old')
    replies.append((200, {'result': {'items': [{'offer_id': offer, 'status': 'failed'}]}}))
    assert failed['state'] == 'failed'
    assert client.claim('old', uuid4().hex, expected_failed_attempt_id=failed['attempt_id'])['acquired']


def test_only_matching_shop_attempt_and_task_can_record_sanitized_receipts(gateway, seller_receipts):
    url, _ = gateway
    first = OfferClient('11', 'old-key', base_url=url)
    second = OfferClient('11', 'rotated-key', base_url=url)
    other = OfferClient('22', 'other-key', base_url=url)
    offer = first.reserve('blue')['offer_id']
    with ThreadPoolExecutor(2) as workers:
        clients = (first, second)
        attempts = [uuid4().hex, uuid4().hex]
        claims = list(workers.map(lambda c, a: c.claim('blue', a), clients, attempts))
    assert sorted(row['acquired'] for row in claims) == [False, True]
    owner = next(attempt for attempt, row in zip(attempts, claims) if row['acquired'])
    public = second.get('blue')['attempt_id']
    assert public == public_attempt_id(owner) != owner
    assert next(row for row in claims if row['acquired'])['attempt_id'] == owner
    assert second.reserve('blue')['attempt_id'] == second.list_records()[0]['attempt_id'] == public
    assert next(row for row in claims if not row['acquired'])['attempt_id'] == public
    with pytest.raises(OfferGatewayError):
        second.record('blue', public, 'submitted', task_id=17)
    assert not first.claim('blue', owner)['acquired']
    assert other.list_records() == []
    for action in (other.get, other.reserve, lambda d: other.claim(d, owner),
                   lambda d: other.record(d, owner, 'submitted', task_id=17)):
        with pytest.raises(OfferGatewayError):
            action('blue')
    assert post(url, 'get', {'draft_id': 'blue', 'shop': '11'}, '22', 'other-key')[0] == 400
    with pytest.raises(OfferGatewayError):
        first.record('blue', uuid4().hex, 'submitted', task_id=17)
    first.record('blue', owner, 'submitted', task_id=17)
    with pytest.raises(OfferGatewayError):
        second.record('blue', public, 'failed', task_id=17, detail={'confirmed_rejection': True})
    assert second.get('blue')['state'] == 'submitted'
    with pytest.raises(OfferGatewayError):
        second.record('blue', owner, 'imported', task_id=18, product_id=55)
    status, receipt = post(url, 'record', {
        'draft_id': 'blue', 'attempt_id': owner, 'state': 'submitted', 'task_id': 17,
        'detail': {'confirmed_rejection': True, 'Api-Key': 'old-key', 'result': {'items': ['private']}},
    }, '11', 'rotated-key')
    assert status == 200
    assert receipt['attempt_id'] == public
    assert receipt['detail'] is None
    _, replies = seller_receipts
    replies.append((200, {'result': {'items': [{'offer_id': offer, 'status': 'failed'}]}}))
    receipt = second.refresh('blue')
    assert second.get('blue')['detail'] == receipt['detail'] == {'confirmed_rejection': True}
    retry = uuid4().hex
    assert not first.claim('blue', retry)['acquired']
    replies.append((200, {'result': {'items': [{'offer_id': offer, 'status': 'failed'}]}}))
    assert second.claim('blue', retry, expected_failed_attempt_id=public)['acquired']
    with pytest.raises(OfferGatewayError):
        first.record('blue', owner, 'submitted', task_id=17)
    second.record('blue', retry, 'uncertain', detail={'raw_response': 'private'})
    assert first.get('blue')['detail'] is None
    assert not first.claim('blue', uuid4().hex)['acquired']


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
