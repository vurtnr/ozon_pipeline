"""通过回环 HTTP 核对同店上架记录接口，只使用合成店铺和任务。"""
import http.client
import json
from contextlib import closing
from http.server import ThreadingHTTPServer
from threading import Thread
from unittest.mock import Mock
from urllib.parse import urlencode

import pytest

import review_server as review
from shared_offer_client import OfferGatewayError


RECORDS = '/api/shop-offer-records'
REFRESH = RECORDS + '/refresh'
FORM = {'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8', 'X-Review-Action': 'publish'}
DRAFT = '草稿&one'
ORIGINAL_TASK = 2**53 + 42
ATTEMPT = 'sha256:' + 'a' * 64
TASK_FORM = urlencode({'draft_id': DRAFT, 'task_id': ORIGINAL_TASK, 'attempt_id': ATTEMPT})


@pytest.fixture
def desktop(monkeypatch):
    monkeypatch.setattr(review, 'DESKTOP', True)
    monkeypatch.setenv('OZON_CLIENT_ID', '123')
    monkeypatch.setenv('OZON_API_KEY', 'synthetic-seller-key')
    listing = Mock(return_value=[{'shop': '123', 'draft_id': DRAFT, 'state': 'submitted',
                                 'task_id': ORIGINAL_TASK, 'attempt_id': ATTEMPT, 'product_id': None}])
    refresh = Mock(return_value={'upstream': 'synthetic-private-response'})
    monkeypatch.setattr(review.LW, 'shop_offer_records', listing)
    monkeypatch.setattr(review.LW, 'refresh_shop_offer_record', refresh)
    with ThreadingHTTPServer(('127.0.0.1', 0), review.Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
        thread.start()

        def request(method, path, body=None, headers=None):
            with closing(http.client.HTTPConnection(*server.server_address, timeout=3)) as client:
                client.request(method, path, body=body, headers=headers or {})
                response = client.getresponse()
                assert response.getheader('Cache-Control') == 'no-store'
                return response.status, json.loads(response.read())

        try:
            yield request, server, listing, refresh
        finally:
            server.shutdown()
            thread.join()


def test_taskview_lists_then_queries_only_the_original_task(desktop):
    request, server, listing, refresh = desktop
    assert request('GET', RECORDS) == (200, {'records': [{**listing.return_value[0], 'task_id': str(ORIGINAL_TASK)}]})
    origin = f'http://127.0.0.1:{server.server_port}'
    assert request('POST', REFRESH, TASK_FORM, {**FORM, 'Origin': origin}) == (200, {'ok': True})
    listing.assert_called_once_with()
    refresh.assert_called_once_with(DRAFT, expected_task_id=ORIGINAL_TASK, expected_attempt_id=ATTEMPT)
    refresh.side_effect = review.LW.ListingTaskChanged('原任务已变化，请重新加载列表后核对')
    assert request('POST', REFRESH, TASK_FORM, FORM) == (
        409, {'ok': False, 'error': '原任务已变化，请重新加载列表后核对'})


@pytest.mark.parametrize(('method', 'path'), [('GET', RECORDS), ('POST', REFRESH)])
def test_routes_require_trusted_desktop_and_current_shop(desktop, monkeypatch, method, path):
    request, server, listing, refresh = desktop
    body = TASK_FORM if method == 'POST' else None
    host = f'127.0.0.1:{server.server_port}'
    for invalid in ({'Host': 'other.invalid'}, {'Origin': 'null'}, {'Origin': 'http://localhost:1'},
                    {'Host': host, 'host': 'other.invalid'}, {'Origin': 'http://' + host, 'origin': 'null'},
                    {'Sec-Fetch-Site': 'cross-site'}, {'Forwarded': 'for=192.0.2.2'},
                    {'X-Forwarded-For': '192.0.2.2'}):
        assert request(method, path, body, {**FORM, **invalid})[0] == 403
    assert request(method, path + '?shop=another', body, FORM)[0] == 400
    with monkeypatch.context() as m:
        m.setattr(review, 'DESKTOP', False)
        assert request(method, path, body, FORM)[0] == 403
    with monkeypatch.context() as m:
        accept = server.get_request
        m.setattr(server, 'get_request', lambda: (accept()[0], ('192.0.2.2', 12345)))
        assert request(method, path, body, FORM)[0] == 403
    monkeypatch.delenv('OZON_API_KEY')
    assert request(method, path, body, FORM)[0] == 409
    listing.assert_not_called()
    refresh.assert_not_called()


def test_refresh_accepts_only_one_form_draft_and_the_taskview_action(desktop):
    request, _, _, refresh = desktop
    for headers in ({'Content-Type': FORM['Content-Type']}, {**FORM, 'X-Review-Action': 'prepare'},
                    {**FORM, 'x-review-action': 'publish'}):
        assert request('POST', REFRESH, 'draft_id=one', headers)[0] == 403
    for body in ('', 'draft_id', 'draft_id=', 'draft_id=+one', 'draft_id=one&draft_id=two',
                 'draft_id=one&attempt_id=other', 'task_id=42', 'draft_id=one%00two',
                 'draft_id=%XX', 'draft_id=%ff', 'draft_id=' + 'x' * 16384, 'draft_id=one',
                 TASK_FORM + '&task_id=17', 'draft_id=one&task_id=0', 'draft_id=one&task_id=9223372036854775808'):
        assert request('POST', REFRESH, body, FORM)[0] == 400
    for invalid in ({'Content-Type': 'text/plain'}, {'Transfer-Encoding': 'chunked'},
                    {'Content-Length': '12', 'content-length': '12'}):
        assert request('POST', REFRESH, 'draft_id=one', {**FORM, **invalid})[0] == 400
    refresh.assert_not_called()


@pytest.mark.parametrize(('exception', 'code'), [(review.LW.ListingConflict, 409), (OfferGatewayError, 502),
                                                 (RuntimeError, 500)])
def test_shop_failures_do_not_disclose_upstream_responses(desktop, exception, code):
    request, _, listing, refresh = desktop
    listing.side_effect = refresh.side_effect = exception('synthetic-private-response')
    for result, payload in (request('GET', RECORDS), request('POST', REFRESH, TASK_FORM, FORM)):
        assert result == code
        assert payload['ok'] is False and payload['error']
        assert 'synthetic-private-response' not in json.dumps(payload)


def test_setup_activation_failure_keeps_credentials_and_upstream_text_private(desktop, monkeypatch):
    request, _, _, _ = desktop
    activate = Mock(side_effect=review.LW.ListingConflict('synthetic-private-response'))
    monkeypatch.setattr(review.LW, 'activate_offer_ledger', activate)
    monkeypatch.setattr(review.AUTH1688, 'legacy_ak_configured', lambda: False)
    monkeypatch.setattr(review.AUTH1688, 'status', lambda: {})
    status, payload = request('POST', review.CONNECTIONS_PATH + '/save', '',
                              {'X-Review-Action': 'configure-connections'})
    assert status == 200 and payload['integrations']['ozon']
    assert payload['offer_ledger']['enabled'] is False and payload['offer_ledger']['error']
    for private in ('synthetic-seller-key', 'synthetic-private-response'):
        assert private not in json.dumps(payload)
    activate.assert_called_once_with()


def test_publish_passes_only_retry_attempts_in_the_confirmation(desktop, monkeypatch):
    request, _, _, _ = desktop
    single, batch = Mock(return_value={'ok': True}), Mock(return_value={'ok': True})
    monkeypatch.setattr(review.LW, 'start_listing', single)
    monkeypatch.setattr(review.LW, 'start_batch', batch)
    single_path, batch_path = '/api/products/1/publish', '/api/listing-batches'
    one = [('confirm', 'publish'), ('offer_id', 'offer-one')]
    two = one + [('pid', 1), ('pid', 2), ('offer_id', 'offer-two')]
    retry = ('retry_attempt_id', 'original-rejected-attempt')
    # 延迟到达的首发表单仍然只表达首发意图。
    assert request('POST', single_path, urlencode(one), FORM)[0] == 202
    single.assert_called_once_with(1, expected_offer='offer-one')
    assert request('POST', batch_path, urlencode(two), FORM)[0] == 202
    batch.assert_called_once_with([1, 2], expected_offers=['offer-one', 'offer-two'])
    assert request('POST', single_path, urlencode(one + [retry]), FORM)[0] == 202
    single.assert_called_with(1, expected_offer='offer-one', expected_retry_attempt_id=retry[1])
    assert request('POST', batch_path, urlencode(two + [('retry_attempt_id', ''), retry]), FORM)[0] == 202
    batch.assert_called_with([1, 2], expected_offers=['offer-one', 'offer-two'],
                             expected_retry_attempt_ids=[None, retry[1]])
    assert request('POST', single_path, urlencode(one + [retry, retry]), FORM)[0] == 400
    assert request('POST', batch_path, urlencode(two + [retry]), FORM)[0] == 400
    assert single.call_count == batch.call_count == 2


def test_confirmation_pages_submit_the_displayed_rejected_attempt(desktop, monkeypatch):
    from pathlib import Path
    from shutil import which

    pw = pytest.importorskip('playwright.sync_api')
    _, server, _, _ = desktop
    retry = 'public-attempt-xyz'
    rows = [dict(id=n, state='approved', query=f'合成商品 {n}', offer_id=f'offer-{n}', offer_shop='123',
                 ozon_id=None, updated_at='', metrics_json='{}') for n in (1, 2)]
    status = dict(can_publish=True, can_refresh=False, active=False, offer_id='offer-2', offer_shop='123',
                  retry_attempt_id=retry)
    saved = review.LV.render_saved(rows[1], {}, {'listing_edits': {'ozon_title': '合成商品 2'}}, [], [], status)
    catalog = review.LV.render_products(rows, publishable={1, 2})
    monkeypatch.setattr(review, 'trace', lambda _: (saved + '<script>' + review.LV.JS + '</script>').encode())
    monkeypatch.setattr(review, 'products', lambda *_: (catalog + '<script>' + review.LV.CATALOG_JS + '</script>').encode())
    monkeypatch.setattr(review.LW, 'batch_status', lambda _: {'ok': True, 'batch': None})
    monkeypatch.setattr(review.LW, 'prepare_offers', lambda _: {'shop': '123', 'items': [
        {'pid': 1, 'offer_id': 'offer-1'}, {'pid': 2, 'offer_id': 'offer-2', 'retry_attempt_id': retry}]})
    single, batch = (Mock(side_effect=review.LW.ListingConflict('已记录合成请求')) for _ in range(2))
    monkeypatch.setattr(review.LW, 'start_listing', single)
    monkeypatch.setattr(review.LW, 'start_batch', batch)

    with pw.sync_playwright() as driver:
        chrome = next((str(p) for p in (driver.chromium.executable_path, which('chromium'), which('google-chrome'),
                       '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome') if p and Path(p).is_file()), None)
        if not chrome:
            pytest.skip('本机未安装 Chromium')
        with driver.chromium.launch(executable_path=chrome) as browser:
            page = browser.new_page()
            page.set_default_timeout(5000)
            url = f'http://127.0.0.1:{server.server_port}'
            page.goto(url + '/product/2')
            pw.expect(page.get_by_text(retry, exact=False)).to_be_visible()
            page.locator('#publish-consent').check()
            with page.expect_response(url + '/api/products/2/publish'):
                page.locator('#publish-product').click()
            single.assert_called_once_with(2, expected_offer='offer-2', expected_retry_attempt_id=retry)

            page.goto(url + '/products')
            page.locator('#batch-select-all').check()
            page.locator('#batch-review').click()
            retry_row = page.locator('#batch-confirm-list li').filter(has_text=retry)
            pw.expect(retry_row).to_contain_text('offer-2')
            page.locator('#batch-consent').check()
            with page.expect_response(url + '/api/listing-batches'):
                page.locator('#batch-submit').click()
            batch.assert_called_once_with([1, 2], expected_offers=['offer-1', 'offer-2'],
                                          expected_retry_attempt_ids=[None, retry])
