"""桌面保存连接后的真实回环接口，外部服务只接收合成请求。"""
from pathlib import Path
from shutil import which
import http.client
import io
import json
from http.server import ThreadingHTTPServer
from threading import Event, Thread
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

import pytest

import legacy_history as history
import offer_ledger as legacy_ledger
import review_server as review


@pytest.fixture
def desktop(tmp_path, monkeypatch, shared_offer_store, offer_inventory):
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
    inventory, lookups = offer_inventory

    def upstream(request, timeout):
        path = urlsplit(request.full_url).path
        assert path.endswith('/chat/completions'), f'桌面配置触发了意外外呼 {path}'
        return io.BytesIO(b'{"choices":[{"message":{"content":"OK"}}]}')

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
    # 新版图审通过时即保存草稿标识。此处只验保存连接和发号入口。
    review.P.cmd_init()
    with review.P.conn() as db:
        db.execute("INSERT INTO products(query,state,metrics_json,created_at,updated_at)"
                   " VALUES('fixture','approved',?,?,?)",
                   (json.dumps({'listing': {'draft_id': uuid4().hex}}), review.P.now(), review.P.now()))


def test_saved_shop_can_prepare_its_first_offer(desktop, shared_offer_store):
    post, _, lookups = desktop
    status, setup = post(_SAVE, _SELLER)
    assert status == 200 and setup['offer_ledger']['enabled'] is True
    assert shared_offer_store.shop_prefix('123') == 'OZP2-'
    assert shared_offer_store.list_records('123') == []
    _approve_fixture()
    status, receipt = post('/api/listing-batches/prepare', {'confirm': 'prepare', 'pid': 1}, action='publish')
    assert status == 200, receipt['error'] if status != 200 else ''
    assert receipt['items'] == [{'pid': 1, 'offer_id': 'OZP2-000000000001'}]
    assert post(_SAVE)[1]['offer_ledger']['enabled'] is True
    assert lookups == ['ALL', 'ARCHIVED']
    assert post('/api/listing-batches/prepare', {'confirm': 'prepare', 'pid': 1}, action='publish') == (200, receipt)
    only, = shared_offer_store.list_records('123')
    assert (only['offer_id'], only['state']) == ('OZP2-000000000001', 'reserved')


def test_another_local_catalog_continues_the_original_sequence(desktop, tmp_path, monkeypatch):
    post, _, lookups = desktop
    assert post(_SAVE, _SELLER)[1]['offer_ledger']['enabled'] is True
    _approve_fixture()
    prepare = '/api/listing-batches/prepare'
    payload = {'confirm': 'prepare', 'pid': 1}
    assert post(prepare, payload, action='publish')[1]['items'][0]['offer_id'] == 'OZP2-000000000001'

    second = tmp_path / 'second-computer'
    second.mkdir()
    monkeypatch.setenv('HOME', str(second))
    monkeypatch.setenv('USERPROFILE', str(second))
    monkeypatch.setattr(review.SETUP, 'ROOT', second)
    monkeypatch.setattr(review.P, 'DB', second / 'data/pipeline.db')
    assert post(_SAVE, _SELLER)[1]['offer_ledger']['enabled'] is True
    _approve_fixture()
    assert post(prepare, payload, action='publish')[1]['items'][0]['offer_id'] == 'OZP2-000000000002'
    assert lookups == ['ALL', 'ARCHIVED']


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
def test_occupied_shared_prefix_keeps_settings_but_blocks_allocation(desktop, shared_offer_store, tmp_path, visibility):
    post, inventory, _ = desktop
    inventory[visibility] = [{'offer_id': 'OZP2-000000000017'}]
    status, result = post(_SAVE, _SELLER)
    assert status == 200 and result['integrations']['ozon'] is True
    assert result['offer_ledger']['enabled'] is False
    assert '前缀' in result['offer_ledger']['error']
    _approve_fixture()
    status, _ = post('/api/listing-batches/prepare', {'confirm': 'prepare', 'pid': 1}, action='publish')
    assert status == 409
    assert shared_offer_store.list_records('123') == []
    assert not (tmp_path / '.ozon-pipeline/offer-ledger.sqlite3').exists()


def test_lost_ledger_only_blocks_legacy_tasks_and_is_never_recreated(desktop, shared_offer_store, tmp_path):
    post, _, lookups = desktop
    # 旧版首次连接会留下本地账本和商品库绑定。用旧版格式构造丢失场景供 LEGACY 验收。
    legacy_ledger.activate(review.P.DB, '123', lambda _: {'result': {'items': [], 'total_items': 0}},
                           initialize=None)
    _approve_fixture()
    history.allocation(review.P.DB, history.SHOP, 1, history.RESERVED_SERIAL)
    history.bind(1, history.RESERVED_SERIAL)
    assert post(_SAVE, _SELLER)[1]['offer_ledger']['enabled'] is True
    ledger = tmp_path / '.ozon-pipeline/offer-ledger.sqlite3'
    ledger.rename(tmp_path / 'held.sqlite3')
    ledger.with_name('offer-ledger.sqlite3.guard').rename(tmp_path / 'held.sqlite3.guard')
    assert post(_SAVE)[1]['offer_ledger']['enabled'] is True
    prepare = '/api/listing-batches/prepare'
    status, result = post(prepare, {'confirm': 'prepare', 'pid': 1}, action='publish')
    assert status == 409 and '请发布方接续' in result['error']  # 未决旧商品不能被重新分新号
    status, result = post('/api/products/1/publish',
                          {'confirm': 'publish', 'offer_id': history.offer(history.RESERVED_SERIAL)},
                          action='publish')
    assert status == 409 and '账本缺失' in result['error']  # 依赖旧账本证据的入口被挡
    _approve_fixture()
    status, receipt = post(prepare, {'confirm': 'prepare', 'pid': 2}, action='publish')
    assert status == 200 and receipt['items'] == [{'pid': 2, 'offer_id': 'OZP2-000000000001'}]
    assert not ledger.exists() and not ledger.with_name('offer-ledger.sqlite3.guard').exists()
    assert lookups == ['ALL', 'ARCHIVED']


def test_failed_shop_lookup_can_retry_without_reentering_keys(desktop):
    post, inventory, _ = desktop
    inventory['ARCHIVED'] = None
    status, result = post(_SAVE, _SELLER)
    assert status == 200 and result['integrations']['ozon'] is True
    assert result['offer_ledger']['enabled'] is False
    inventory['ARCHIVED'] = []
    assert post(_SAVE)[1]['offer_ledger']['enabled'] is True


def test_unavailable_shared_store_blocks_new_offers_until_recovery(desktop, shared_offer_store, tmp_path):
    post, _, _ = desktop
    ledger = shared_offer_store.path
    held = ledger.rename(tmp_path / 'shared-offline.sqlite3')
    status, result = post(_SAVE, _SELLER)
    assert status == 200 and result['integrations']['ozon'] is True
    assert result['offer_ledger']['enabled'] is False
    _approve_fixture()
    prepare = '/api/listing-batches/prepare'
    payload = {'confirm': 'prepare', 'pid': 1}
    assert post(prepare, payload, action='publish')[0] == 409
    assert not (tmp_path / '.ozon-pipeline/offer-ledger.sqlite3').exists()

    held.rename(ledger)
    assert post(_SAVE)[1]['offer_ledger']['enabled'] is True
    assert shared_offer_store.list_records('123') == []
    status, receipt = post(prepare, payload, action='publish')
    assert status == 200 and receipt['items'] == [{'pid': 1, 'offer_id': 'OZP2-000000000001'}]


@pytest.fixture
def setup_page(tmp_path, monkeypatch):
    """桌面模式公开 /setup 页面：真实回环服务加合成临时环境，不外呼。"""
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('USERPROFILE', str(tmp_path))
    for key in review.SETUP.config.INTEGRATION_KEYS:
        monkeypatch.setenv(key, '')
    monkeypatch.setattr(review, 'DESKTOP', True)
    monkeypatch.setattr(review, 'DESKTOP_CONNECTED', Event())
    monkeypatch.setattr(review.SETUP, 'ROOT', tmp_path)
    monkeypatch.setattr(review.AUTH1688, 'legacy_ak_configured', lambda: False)
    with ThreadingHTTPServer(('127.0.0.1', 0), review.Handler) as server:
        worker = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
        worker.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}'
        finally:
            server.shutdown()
            worker.join()


def test_setup_page_shows_labeled_password_fields_for_both_integrations(setup_page):
    """取代旧 desktop/index.html 断言：配置页由 review_server 的 /setup 提供。"""
    pw = pytest.importorskip('playwright.sync_api')
    with pw.sync_playwright() as driver:
        chrome = next((str(path) for path in (driver.chromium.executable_path, which('chromium'),
                       which('google-chrome'), '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
                       if path and Path(path).is_file()), None)
        if not chrome:
            pytest.skip('本机未安装 Chromium')
        with driver.chromium.launch(executable_path=chrome) as browser:
            page = browser.new_page()
            page.set_default_timeout(5000)
            page.goto(setup_page + '/setup')
            for name, label in (('BAILIAN_API_KEY', '百炼 API Key'), ('SEERFAR_API_KEY', 'Seerfar API Key')):
                field = page.get_by_label(label, exact=True)
                pw.expect(field).to_be_visible()
                assert field.get_attribute('type') == 'password'
                assert field.get_attribute('name') == name
            assert page.locator('input[type=file]').count() == 0
