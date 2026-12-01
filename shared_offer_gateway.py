"""共享发号服务。发布方与店方约定独占前缀后配置，首次启用时盘点。"""
import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import UUID

import shared_offer_auth as auth
from shared_offer_client import OfferTaskChanged, public_attempt_id, receipt_detail
from shared_offer_store import OfferStore, OfferStoreError


# 路由只接收业务字段。店铺身份一律来自每次请求的 Ozon 鉴权结果。
_REQUIRED = {'activate': set(), 'list_records': set(), 'reserve': {'draft_id'}, 'get': {'draft_id'},
             'refresh': {'draft_id'},
             'claim': {'draft_id', 'attempt_id'}, 'record': {'draft_id', 'attempt_id', 'state'}}
_OPTIONAL = {'claim': {'expected_failed_attempt_id', 'origin_key'}, 'get': {'origin_key'},
             'record': {'task_id', 'product_id', 'detail'},
             'refresh': {'expected_task_id', 'expected_attempt_id'}}


def _verified(row):
    detail = row.get('detail')
    return isinstance(detail, dict) and detail.get('platform_verified') is True


def _unverified_terminal(row):
    return row.get('state') in ('failed', 'imported') and not _verified(row)


def _public_record(row):
    row = {key: value for key, value in row.items() if key != 'origin_key'}
    if _unverified_terminal(row):
        row = {**row, 'state': 'uncertain', 'detail': None}
    # 旧网关曾公开原标识。旧记录只能通过服务端核实，读接口也只返回摘要。
    if row.get('detail') is not None:
        row = {**row, 'detail': receipt_detail(row['detail'])}
    attempt = row.get('attempt_id')
    if attempt and not attempt.startswith('sha256:'):
        return {**row, 'attempt_id': public_attempt_id(attempt)}
    return row


def create_server(address, store, exclusive_prefixes, *, authenticate=auth.authenticate, verify_prefix=auth.verify_prefix):
    store.check()
    reservations = {shop: (prefix, threading.Lock()) for shop, prefix in exclusive_prefixes.items()}
    receipt_lock = threading.Lock()
    pending_receipts = {}

    def activate(shop, client_id, api_key):
        if (prefix := store.shop_prefix(shop)) is not None:
            return {'shop': shop, 'prefix': prefix}
        if shop not in reservations:
            raise OfferStoreError('请发布方与店方约定独占的货号前缀后配置服务')
        prefix, lock = reservations[shop]
        with lock:
            registered = store.shop_prefix(shop)
            if registered is None:
                verify_prefix(client_id, api_key, prefix)
                store.activate(shop, prefix)
                registered = prefix
        return {'shop': shop, 'prefix': registered}

    def receipt_update(row, result):
        items = result.get('items')
        if not isinstance(items, list):
            return None
        total = result.get('total', len(items))
        task = result.get('task_id', row['task_id'])
        if (type(task) is not int or task != row['task_id'] or type(total) is not int or total != len(items)
                or any(not isinstance(i, dict) or not isinstance(i.get('offer_id'), str) for i in items)):
            return None
        matches = [i for i in items if i['offer_id'] == row['offer_id']]
        if len(matches) != 1:
            return None
        item = matches[0]
        product = item.get('product_id')
        errors = item.get('errors', [])
        known_product = row['product_id']
        if type(product) is int and 0 < product < 2**63 and known_product in (None, product):
            if (item.get('status') == 'imported' and isinstance(errors, list) and
                    all(isinstance(e, dict) and e.get('level') == 'warning' for e in errors)):
                return {'state': 'imported', 'product_id': product, 'detail': {'platform_verified': True}}
            if known_product is None:
                # 原任务已出现商品 ID，即使稍后返回无商品的失败，也不能据此重发。
                return {'state': 'uncertain', 'product_id': product}
        if (item.get('status') == 'failed' and known_product is None and isinstance(errors, list) and
                (product is None or type(product) is int and product == 0)):
            return {'state': 'failed', 'detail': {'confirmed_rejection': True, 'platform_verified': True}}
        return None

    def reconcile(shop, api_key, draft_id, expected_task_id=None, expected_attempt_id=None, *, retry=None,
                  origin_key=None):
        def checked(row):
            if (expected_task_id is not None and expected_task_id != row['task_id'] or
                    expected_attempt_id is not None and expected_attempt_id != _public_record(row)['attempt_id']):
                raise OfferTaskChanged('原任务已变化，请重新加载记录后核对')
            return row

        if expected_task_id is not None and (type(expected_task_id) is not int or expected_task_id <= 0):
            raise ValueError
        key = (shop, draft_id)
        with receipt_lock:
            row = store.get(shop, draft_id, origin_key=origin_key)
            task = row['task_id']
            if retry is None:
                checked(row)
                if task is None or row['state'] not in ('submitted', 'uncertain', 'failed') and not _unverified_terminal(row):
                    return row
            elif (task is None or row['state'] != 'failed' or row['product_id'] is not None or not _verified(row)
                  or _public_record(row)['attempt_id'] != expected_attempt_id or pending_receipts.get(key)):
                return {**row, 'acquired': False}
            pending_receipts[key] = pending_receipts.get(key, 0) + 1
        try:
            update = receipt_update(row, auth.import_info(shop, api_key, task))
            if update is None:
                update = {'state': 'uncertain', 'detail': {'platform_verified': True, 'receipt_conflict': True}}
            try:
                store.record(shop, draft_id, row['attempt_id'], task_id=task, **update)
            except OfferStoreError:
                if store.get(shop, draft_id) == row:
                    raise
            if retry is not None:
                # 已开始核对原任务的请求先落证据，发放新提交权时再以原记录做条件更新。
                with receipt_lock:
                    if update['state'] == 'failed' and pending_receipts[key] == 1:
                        return store.claim(shop, draft_id, retry, row['attempt_id'],
                                           expected_failed_record=row, origin_key=origin_key)
                    return {**store.get(shop, draft_id), 'acquired': False}
            return checked(store.get(shop, draft_id))
        finally:
            with receipt_lock:
                pending_receipts[key] -= 1
                if not pending_receipts[key]:
                    del pending_receipts[key]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            # 请求路径也可能含误填的凭据，默认不写请求日志。
            pass

        def reply(self, status, value):
            data = json.dumps(value, ensure_ascii=True).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            action = self.path.removeprefix('/v1/offers/')
            if self.path != '/v1/offers/' + action or action not in _REQUIRED:
                self.reply(404, {'error': '未知的共享发号操作'})
                return
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if (not 0 < length <= 16384 or self.headers.get('Transfer-Encoding') is not None
                        or self.headers.get_content_type() != 'application/json'):
                    raise ValueError
                fields = json.loads(self.rfile.read(length))
                if (not isinstance(fields, dict) or _REQUIRED[action] - fields.keys()
                        or fields.keys() - _REQUIRED[action] - _OPTIONAL.get(action, set())):
                    raise ValueError
                client_id, api_key = self.headers.get('Client-Id', ''), self.headers.get('Api-Key', '')
                shop = authenticate(client_id, api_key)
                if action in ('activate', 'reserve'):
                    result = activate(shop, client_id, api_key)
                if action in ('claim', 'record'):
                    secret = fields['attempt_id']
                    if not isinstance(secret, str) or UUID(secret).version != 4:
                        raise ValueError
                    fields['attempt_id'] = public_attempt_id(secret)
                if action == 'claim' and fields.get('expected_failed_attempt_id') is not None:
                    result = reconcile(shop, api_key, fields['draft_id'],
                                       expected_attempt_id=fields['expected_failed_attempt_id'], retry=fields['attempt_id'],
                                       origin_key=fields.get('origin_key'))
                elif action == 'refresh':
                    result = reconcile(shop, api_key, **fields)
                elif action != 'activate':
                    if action == 'record':
                        if fields['state'] not in ('submitted', 'uncertain'):
                            raise OfferStoreError('终态须通过查询原平台任务核实')
                        fields.pop('detail', None)
                    result = getattr(store, action)(shop, **fields)
            except auth.OfferAuthError as error:
                self.reply(403, {'error': str(error)})
            except OfferTaskChanged as error:
                self.reply(409, {'error': str(error), 'code': 'task_changed'})
            except OfferStoreError as error:
                self.reply(409, {'error': str(error)})
            except (ValueError, RecursionError):
                self.reply(400, {'error': '无效的共享发号请求字段'})
            else:
                self.reply(200, [_public_record(row) for row in result] if action == 'list_records'
                           else _public_record(result))

    return ThreadingHTTPServer(address, Handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    paths = argparse.ArgumentParser(add_help=False)
    paths.add_argument('--db', required=True, help='在线 SQLite 账本路径')
    paths.add_argument('--guard', required=True, help='独立保留在原部署的保护记录路径')
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('init', parents=[paths], help='仅初始化全新部署')
    for action in ('backup', 'restore'):
        cmd = commands.add_parser(action, parents=[paths])
        cmd.add_argument('--snapshot', required=True, help='备份输出或恢复输入的 SQLite 快照路径')
    serve = commands.add_parser('serve', parents=[paths], help='在本机启动，由受信 HTTPS 反向代理对外提供服务')
    serve.add_argument('--port', type=int, default=8765)
    serve.add_argument('--exclusive-prefix', metavar='CLIENT_ID=PREFIX', action='append', default=[],
                       help='首次激活前双方已约定独占的前缀，每个新店铺一项，可重复指定')
    args = parser.parse_args()
    try:
        store = OfferStore(args.db, args.guard)
        if args.action == 'init':
            store.initialize()
        elif args.action == 'backup':
            store.backup(args.snapshot)
        elif args.action == 'restore':
            store.restore(args.snapshot)
        else:
            prefixes = {}
            for item in args.exclusive_prefix:
                raw_shop, _, prefix = item.partition('=')
                shop = raw_shop.lstrip('0')
                if not shop.isascii() or not shop.isdecimal() or not prefix or shop in prefixes:
                    parser.error('--exclusive-prefix 须按 CLIENT_ID=PREFIX 提供，每店只配置一项')
                prefixes[shop] = prefix
            with create_server(('127.0.0.1', args.port), store, prefixes) as server:
                print(f'http://127.0.0.1:{server.server_port}', flush=True)
                server.serve_forever()
    except (OfferStoreError, OSError, OverflowError) as error:
        parser.exit(1, f'{error}\n')
    except KeyboardInterrupt:
        return


if __name__ == '__main__':
    main()
