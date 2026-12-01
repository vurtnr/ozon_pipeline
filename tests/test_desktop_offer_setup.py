"""通过桌面回环接口检验连接配置。"""
from pathlib import Path
from shutil import which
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
    monkeypatch.setenv('USERPROFILE', str(tmp_path))
    for key in review.SETUP.config.INTEGRATION_KEYS:
        monkeypatch.setenv(key, '')
    monkeypatch.setattr(review, 'DESKTOP', True)
    monkeypatch.setattr(review, 'DESKTOP_CONNECTED', Event())
    monkeypatch.setattr(review.SETUP, 'ROOT', tmp_path)
    monkeypatch.setattr(review.AUTH1688, 'legacy_ak_configured', lambda: False)
    monkeypatch.setattr(review.P, 'DB', tmp_path / 'data/pipeline.db')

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
            yield post
        finally:
            server.shutdown()
            worker.join()


_SELLER = {'OZON_CLIENT_ID': '123', 'OZON_API_KEY': 'synthetic-seller'}
_SAVE = '/api/setup/connections/save'


def test_saved_shop_is_available_without_platform_lookup(desktop):
    status, result = desktop(_SAVE, _SELLER)
    assert status == 200 and result['integrations']['ozon'] is True
    assert desktop(_SAVE)[1]['integrations']['ozon'] is True


def test_preconfigured_shop_can_enter_desktop(desktop):
    review.SETUP.save_integrations({**_SELLER, 'BAILIAN_API_KEY': 'synthetic-bailian',
                                  'SEERFAR_API_KEY': 'synthetic-seerfar',
                                  'OSS_ACCESS_KEY_ID': 'synthetic-id', 'OSS_ACCESS_KEY_SECRET': 'synthetic-secret',
                                  'OSS_BUCKET': 'synthetic-bucket', 'OSS_ENDPOINT': 'oss-cn-hangzhou.aliyuncs.com',
                                  'ALI_1688_AK': 'x' * 32 + 'fixture-id'})
    status, result = desktop('/api/setup/connections/enter')
    assert status == 200 and result['ready'] is True and result['ok'] is True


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
