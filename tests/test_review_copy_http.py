from http.server import ThreadingHTTPServer
from threading import Thread
import urllib.error
import urllib.parse
import urllib.request

import pytest

import content_agent as CA
import listing_edit as LE
import review_server as RS
from test_listing_edit import env


@pytest.mark.parametrize('kind', ['tags', 'description', 'rich_content'])
def test_copy_provider_error_is_actionable_without_leaking(env, monkeypatch, kind):
    """真实 HTTP 路由须区别上游故障与运营输入，不泄漏凭据或响应体。"""
    import io
    monkeypatch.setattr(CA, 'lookup_category', lambda _: {'pathRu': 'Бытовая техника/Воздуходувка'})
    monkeypatch.setattr(LE.OC, 'get_attributes', lambda *_: [
        {'id': 23171, 'type': 'String', 'dictionary_id': 0},
        {'id': 11254, 'type': 'String', 'dictionary_id': 0}])
    def upstream(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 401, 'secret upstream text', {},
                                     io.BytesIO(b'private upstream response'))
    monkeypatch.setattr(CA.urllib.request, 'urlopen', upstream)
    # 客户端独立 opener，不经过上游模型替身。
    opener = urllib.request.build_opener()
    with ThreadingHTTPServer(('127.0.0.1', 0), RS.Handler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            req = urllib.request.Request(f'http://127.0.0.1:{server.server_port}/api/copy-suggestion',
                data=urllib.parse.urlencode({'pid': 1, 'kind': kind, 'ozon_title': 'Воздуходувка',
                                            'description_ru': 'Для уборки.'}).encode(),
                headers={'X-Review-Action': 'suggest'})
            with pytest.raises(urllib.error.HTTPError) as error:
                opener.open(req)
            response = error.value.read().decode()
            assert error.value.code == 502, response
            assert '鉴权' in response, response
            assert 'private' not in response and 'secret' not in response
        finally:
            server.shutdown()
