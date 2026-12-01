"""空本地商品库上的桌面同店记录，只使用合成的共享服务响应。"""
from http.server import ThreadingHTTPServer
from pathlib import Path
from shutil import which
from threading import Thread
from urllib.parse import parse_qs, urlsplit

import pytest

import pipeline as P
import review_server as RS


def test_empty_catalog_opens_shared_records_without_publishing(tmp_path, monkeypatch):
    pw = pytest.importorskip('playwright.sync_api')
    monkeypatch.setattr(P, 'DB', tmp_path / 'empty.sqlite3')
    monkeypatch.setattr(RS, 'DESKTOP', True)
    P.cmd_init()
    receipt_text = '<b>平台回执</b>'
    records = [dict(shop='测试店铺', offer_id='OZP2-000000000001', draft_id='draft&one',
                    state='submitted', attempt_id='attempt-1', task_id=7123, product_id=None, detail=None),
               dict(shop='测试店铺', offer_id='OZP2-000000000002', draft_id='draft-two',
                    state='uncertain', attempt_id='attempt-2', task_id=None, product_id=None,
                    detail={'reason': receipt_text})]
    calls = []

    def api(route):
        path = urlsplit(route.request.url).path
        if path == '/api/listing-batches/latest' and route.request.method == 'GET':
            return route.fulfill(json={'ok': True, 'batch': None})
        calls.append((route.request.method, path))
        if calls[-1] == ('GET', '/api/shop-offer-records'):
            return route.fulfill(json={'records': records})
        if calls[-1] == ('POST', '/api/shop-offer-records/refresh'):
            assert route.request.headers['x-review-action'] == 'publish'
            assert parse_qs(route.request.post_data) == {
                'draft_id': ['draft&one'], 'task_id': ['7123'], 'attempt_id': ['attempt-1'],
            }
            records[0].update(state='imported', product_id=8904)
            return route.fulfill(json={'ok': True})
        route.fulfill(status=405, json={'error': '未授权的操作'})

    with pw.sync_playwright() as driver, ThreadingHTTPServer(('127.0.0.1', 0), RS.Handler) as server:
        chrome = next((str(p) for p in (driver.chromium.executable_path, which('chromium'),
                       which('google-chrome'), '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
                       if p and Path(p).is_file()), None)
        if not chrome:
            pytest.skip('本机未安装 Chromium')
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            with driver.chromium.launch(executable_path=chrome) as browser:
                page = browser.new_page()
                page.route('**/api/**', api)
                page.goto(f'http://127.0.0.1:{server.server_port}/products')
                pw.expect(page.get_by_text('找到 0 个商品', exact=False)).to_be_visible()
                page.get_by_role('link', name='同店上架记录').click(timeout=3000)
                pw.expect(page.get_by_role('heading', name='同店上架记录')).to_be_visible()
                known = page.get_by_role('row').filter(has_text='OZP2-000000000001')
                pending = page.get_by_role('row').filter(has_text='OZP2-000000000002')
                pw.expect(known).to_contain_text('draft&one')
                pw.expect(known).to_contain_text('7123')
                pw.expect(known).to_contain_text('测试店铺')
                pw.expect(pending).to_contain_text('待核对')
                pending.get_by_text('记录详情', exact=True).click()
                pw.expect(pending.get_by_text(receipt_text, exact=False)).to_be_visible()
                pw.expect(pending).to_contain_text('attempt-2')
                assert not pending.locator('b', has_text='平台回执').count()
                assert not pending.get_by_role('button').count()
                assert calls == [('GET', '/api/shop-offer-records')]
                known.get_by_role('button', name='查询原任务').click(timeout=3000)
                pw.expect(known).to_contain_text('已导入 Ozon')
                pw.expect(known).to_contain_text('8904')
                assert calls == [('GET', '/api/shop-offer-records'), ('POST', '/api/shop-offer-records/refresh'),
                                 ('GET', '/api/shop-offer-records')]
        finally:
            server.shutdown()
