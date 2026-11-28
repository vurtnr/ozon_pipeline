"""估价实际 HTTP 请求回归：划线折扣留空不报错、不写入商品。"""
import http.client
import json
from http.server import ThreadingHTTPServer
from threading import Thread
from urllib.parse import urlencode

import pytest

import review_server as RS
from test_listing_edit import env


@pytest.mark.parametrize('discount', ['', '0', '50'])
def test_price_with_optional_discount_over_http(env, discount):
    before = env.read_bytes()
    form = {'pid': 1, 'cost': '100', 'weight': '2500', 'rate': '10',
            'length': '40', 'width': '30', 'height': '30',
            'profit': '20', 'oldrate': discount, 'ad': '0', 'other': '1',
            'tier': '3', 'ship': 'GUOO|express', 'price_cny': '100'}
    with ThreadingHTTPServer(('127.0.0.1', 0), RS.Handler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        client = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)
        try:
            client.request('POST', '/api/price', body=urlencode(form),
                           headers={'Content-Type': 'application/x-www-form-urlencoded'})
            response = client.getresponse()
            result = json.loads(response.read())
            assert response.status == 200 and 'error' not in result, result
            assert result['price_cny'] == 298.4 and result['commission_pct'] == 15
            assert result['logistics'] == {'name': '大件', 'billable_weight_g': 3000, 'fee': 84.02}
            if discount in ('', '0'):
                assert result['old_price_cny'] <= result['price_cny']
            else:
                assert result['old_price_cny'] == pytest.approx(result['price_cny'] * 2, abs=0.02)
            assert env.read_bytes() == before
        finally:
            client.close()
            server.shutdown()
