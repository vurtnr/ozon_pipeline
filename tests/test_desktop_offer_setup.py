"""桌面保存连接后的真实回环接口，外部服务只接收合成请求。"""
import http.client
import io
import json
from http.server import ThreadingHTTPServer
from threading import Event, Thread
from urllib.parse import urlencode, urlsplit

import pytest

import review_server as review


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('USERPROFILE', str(tmp_path))
    monkeypatch.delenv('OZON_OFFER_LEDGER', raising=False)
    for key in review.SETUP.config.INTEGRATION_KEYS:
        monkeypatch.setenv(key, '')
    monkeypatch.setattr(review, 'DESKTOP', True)
    monkeypatch.setattr(review, 'DESKTOP_CONNECTED', Event())
    monkeypatch.setattr(review.SETUP, 'ROOT', tmp_path)
    monkeypatch.setattr(review.AUTH1688, 'legacy_ak_configured', lambda: False)
    monkeypatch.setattr(review.P, 'DB', tmp_path / 'data/pipeline.db')
    inventory = {'ALL': [], 'ARCHIVED': []}
    lookups = []

    def upstream(request, timeout):
        path = urlsplit(request.full_url).path
        if path.endswith('/chat/completions'):
            return io.BytesIO(b'{"choices":[{"message":{"content":"OK"}}]}')
        assert path == '/v3/product/list', '保存配置或准备货号时触发了意外外呼'
        visibility = json.loads(request.data)['filter']['visibility']
        lookups.append(visibility)
        items = inventory[visibility]
        if items is None:
            raise OSError('synthetic network failure')
        return io.BytesIO(json.dumps({'result': {'items': items, 'total_items': len(items)}}).encode())

    monkeypatch.setattr(review.OC.urllib.request, 'urlopen', upstream)
    with ThreadingHTTPServer(('127.0.0.1', 0), review.Handler) as server:
        worker = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
        worker.start()

        def post(path, data=None, action='configure-connections'):
            client = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=3)
            try:
                client.request('POST', path, urlencode(data or {}), {
                    'X-Review-Action': action, 'Content-Type': 'application/x-www-form-urlencoded',
                })
                response = client.getresponse()
                return response.status, json.loads(response.read())
            finally:
                client.close()

        try:
            yield post, inventory, lookups
        finally:
            server.shutdown()
            worker.join()


_SELLER = {'OZON_CLIENT_ID': '123', 'OZON_API_KEY': 'synthetic-seller'}
_SAVE = '/api/setup/connections/save'


def _approve_fixture():
    review.P.cmd_init()
    with review.P.conn() as db:
        db.execute("INSERT INTO products(query,state,created_at,updated_at) VALUES('fixture','approved',?,?)",
                   (review.P.now(), review.P.now()))


def test_saved_shop_can_prepare_its_first_offer(desktop):
    post, _, lookups = desktop
    assert post(_SAVE, _SELLER)[0] == 200
    _approve_fixture()
    status, receipt = post('/api/listing-batches/prepare', {'confirm': 'prepare', 'pid': 1}, action='publish')
    assert status == 200, receipt['error'] if status != 200 else ''
    assert receipt['items'] == [{'pid': 1, 'offer_id': 'OZP1-000000000001'}]
    assert post(_SAVE)[1]['offer_ledger']['enabled'] is True
    assert lookups == ['ALL', 'ARCHIVED']
    assert post('/api/listing-batches/prepare', {'confirm': 'prepare', 'pid': 1}, action='publish') == (200, receipt)


def test_another_local_catalog_continues_the_original_sequence(desktop, tmp_path, monkeypatch):
    post, _, lookups = desktop
    assert post(_SAVE, _SELLER)[1]['offer_ledger']['enabled'] is True
    _approve_fixture()
    prepare = '/api/listing-batches/prepare'
    payload = {'confirm': 'prepare', 'pid': 1}
    assert post(prepare, payload, action='publish')[1]['items'][0]['offer_id'] == 'OZP1-000000000001'

    monkeypatch.setattr(review.P, 'DB', tmp_path / 'data/another.db')
    assert post(_SAVE)[1]['offer_ledger']['enabled'] is True
    _approve_fixture()
    assert post(prepare, payload, action='publish')[1]['items'][0]['offer_id'] == 'OZP1-000000000002'
    assert lookups == ['ALL', 'ARCHIVED'] * 2


def test_preconfigured_shop_is_enabled_when_entering_desktop(desktop):
    post, _, lookups = desktop
    review.SETUP.save_integrations({**_SELLER, 'BAILIAN_API_KEY': 'synthetic-bailian',
                                  'SEERFAR_API_KEY': 'synthetic-seerfar',
                                  'OSS_ACCESS_KEY_ID': 'synthetic-id', 'OSS_ACCESS_KEY_SECRET': 'synthetic-secret',
                                  'OSS_BUCKET': 'synthetic-bucket', 'OSS_ENDPOINT': 'oss-cn-hangzhou.aliyuncs.com'})
    # 模拟用户已在原安装版完成授权。
    review.SETUP.save_integrations({'ALI_1688_AK': 'x' * 32 + 'fixture-id'})
    status, result = post('/api/setup/connections/enter')
    assert status == 200 and result['offer_ledger']['enabled'] is True
    assert lookups == ['ALL', 'ARCHIVED']


@pytest.mark.parametrize('visibility', ['ALL', 'ARCHIVED'])
def test_shop_with_unrecognized_offers_keeps_settings_but_cannot_start_a_ledger(desktop, tmp_path, visibility):
    post, inventory, _ = desktop
    inventory[visibility] = [{'offer_id': 'OZP1-000000000017'}]
    status, result = post(_SAVE, _SELLER)
    assert status == 200 and result['integrations']['ozon'] is True
    assert result['offer_ledger']['enabled'] is False
    assert '无法启用' in result['offer_ledger']['error']
    assert not (tmp_path / '.ozon-pipeline/offer-ledger.sqlite3').exists()


def test_lost_ledger_is_not_recreated_by_saving_connections(desktop, tmp_path):
    post, _, lookups = desktop
    assert post(_SAVE, _SELLER)[1]['offer_ledger']['enabled'] is True
    ledger = tmp_path / '.ozon-pipeline/offer-ledger.sqlite3'
    ledger.rename(tmp_path / 'held.sqlite3')
    ledger.with_name('offer-ledger.sqlite3.guard').rename(tmp_path / 'held.sqlite3.guard')
    status, result = post(_SAVE)
    assert status == 200 and result['offer_ledger']['enabled'] is False
    assert '恢复原账本' in result['offer_ledger']['error']
    assert not ledger.exists()
    assert lookups == ['ALL', 'ARCHIVED']


def test_failed_shop_lookup_can_retry_without_reentering_keys(desktop):
    post, inventory, _ = desktop
    inventory['ARCHIVED'] = None
    status, result = post(_SAVE, _SELLER)
    assert status == 200 and result['integrations']['ozon'] is True
    assert result['offer_ledger']['enabled'] is False
    inventory['ARCHIVED'] = []
    assert post(_SAVE)[1]['offer_ledger']['enabled'] is True
