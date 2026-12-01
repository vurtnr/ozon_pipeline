"""受信发行配置或运维环境指定的同店共享发号服务。"""
import hashlib
import http.client
import ipaddress
import json
import os
from contextlib import closing
from urllib.parse import urlsplit


class OfferGatewayError(RuntimeError):
    """共享发号请求未取得有效结果。"""


class OfferTaskChanged(OfferGatewayError):
    """查询期间共享记录切换了提交尝试。"""


def public_attempt_id(secret: str) -> str:
    """由本机持久化的提交随机数计算同店可见的尝试标识。"""
    return 'sha256:' + hashlib.sha256(secret.encode('utf-8')).hexdigest()


def receipt_detail(detail):
    """共享详情只接收明确拒收的布尔证据，平台正文和凭据留在共享记录之外。"""
    if isinstance(detail, dict) and type(detail.get('confirmed_rejection')) is bool:
        return {'confirmed_rejection': detail['confirmed_rejection']}
    return None


class OfferClient:
    def __init__(self, client_id, api_key, *, base_url=None):
        url = os.environ.get('OZON_SHARED_LEDGER_URL', '') if base_url is None else base_url
        if not url:
            raise OfferGatewayError('尚未配置共享发号服务地址，请联系发布方')
        try:
            endpoint = urlsplit(url)
            host, port = endpoint.hostname, endpoint.port
            if (not host or endpoint.username is not None or endpoint.password is not None
                    or any(char in url for char in ('?', '#', '\\'))
                    or not url.isascii() or any(ord(char) <= 32 or ord(char) == 127 for char in url)):
                raise ValueError
            if endpoint.scheme == 'https':
                self._connection = http.client.HTTPSConnection
            elif endpoint.scheme == 'http' and (host == 'localhost' or ipaddress.ip_address(host).is_loopback):
                host = '127.0.0.1' if host == 'localhost' else host
                self._connection = http.client.HTTPConnection
            else:
                raise ValueError
        except (AttributeError, TypeError, ValueError):
            raise OfferGatewayError('共享发号地址须为 HTTPS，开发回环地址可用 HTTP') from None
        if not isinstance(client_id, str) or not isinstance(api_key, str):
            raise OfferGatewayError('缺少有效店铺凭据')
        self._host, self._port = host, port
        self._path = endpoint.path.rstrip('/') + '/v1/offers/'
        self._headers = {'Content-Type': 'application/json', 'Client-Id': client_id, 'Api-Key': api_key}
        self._shop = client_id.lstrip('0')

    def _request(self, action, **fields):
        try:
            with closing(self._connection(self._host, self._port, timeout=60)) as conn:
                conn.debuglevel = 0
                conn.request('POST', self._path + action, json.dumps(fields).encode(), self._headers)
                with conn.getresponse() as response:
                    if response.status != 200:
                        if response.status in (400, 403, 409):
                            error = json.loads(response.read(4096))
                            if response.status == 409 and isinstance(error, dict) and error.get('code') == 'task_changed':
                                raise OfferTaskChanged('原任务已变化，请重新加载记录后核对')
                            if isinstance(error, dict) and isinstance(error.get('error'), str):
                                raise OfferGatewayError(error['error'])
                        raise OfferGatewayError(f'共享发号服务请求失败（HTTP {response.status}）')
                    result = json.load(response)
        except (OSError, http.client.HTTPException, ValueError, TypeError, RecursionError):
            raise OfferGatewayError('无法取得共享发号服务的有效响应，请核对原记录') from None
        records = result if action == 'list_records' else [result]
        if not isinstance(records, list) or any(
                not isinstance(row, dict) or row.get('shop') != self._shop
                or ('draft_id' in fields and row.get('draft_id') != fields['draft_id']) for row in records):
            raise OfferGatewayError('共享发号服务返回的店铺或记录不匹配')
        return result

    def activate(self):
        return self._request('activate')

    def reserve(self, draft_id):
        return self._request('reserve', draft_id=draft_id)

    def get(self, draft_id, *, origin_key=None):
        return self._request('get', draft_id=draft_id, **({'origin_key': origin_key} if origin_key else {}))

    def list_records(self):
        return self._request('list_records')

    def refresh(self, draft_id, *, expected_task_id=None, expected_attempt_id=None):
        return self._request('refresh', draft_id=draft_id, expected_task_id=expected_task_id,
                             expected_attempt_id=expected_attempt_id)

    def claim(self, draft_id, attempt_id, expected_failed_attempt_id=None, *, origin_key=None):
        if isinstance(expected_failed_attempt_id, str) and not expected_failed_attempt_id.startswith('sha256:'):
            expected_failed_attempt_id = public_attempt_id(expected_failed_attempt_id)
        result = self._request('claim', draft_id=draft_id, attempt_id=attempt_id,
                               expected_failed_attempt_id=expected_failed_attempt_id,
                               **({'origin_key': origin_key} if origin_key else {}))
        if type(result.get('acquired')) is not bool or (result['acquired'] and
                (result.get('attempt_id') != public_attempt_id(attempt_id) or result.get('state') != 'submitting')):
            raise OfferGatewayError('共享发号服务未确认本次提交权')
        if result['acquired']:
            result['attempt_id'] = attempt_id
        return result

    def record(self, draft_id, attempt_id, state, task_id=None, product_id=None, detail=None):
        result = self._request('record', draft_id=draft_id, attempt_id=attempt_id, state=state,
                               task_id=task_id, product_id=product_id, detail=receipt_detail(detail))
        if (result.get('attempt_id') != public_attempt_id(attempt_id) or result.get('state') != state
                or result.get('task_id') != task_id or (product_id is not None and result.get('product_id') != product_id)):
            raise OfferGatewayError('共享发号服务未确认原提交尝试或回执')
        result['attempt_id'] = attempt_id
        return result
