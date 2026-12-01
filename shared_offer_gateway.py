"""共享发号服务。发布方与店方约定独占前缀后配置，首次启用时盘点。"""
import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import shared_offer_auth as auth
from shared_offer_client import receipt_detail
from shared_offer_store import OfferStore, OfferStoreError


# 路由只接收业务字段。店铺身份一律来自每次请求的 Ozon 鉴权结果。
_REQUIRED = {'activate': set(), 'list_records': set(), 'reserve': {'draft_id'}, 'get': {'draft_id'},
             'claim': {'draft_id', 'attempt_id'}, 'record': {'draft_id', 'attempt_id', 'state'}}
_OPTIONAL = {'claim': {'expected_failed_attempt_id'}, 'record': {'task_id', 'product_id', 'detail'}}


def create_server(address, store, exclusive_prefixes, *, authenticate=auth.authenticate, verify_prefix=auth.verify_prefix):
    store.check()
    reservations = {shop: (prefix, threading.Lock()) for shop, prefix in exclusive_prefixes.items()}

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
                if action == 'record':
                    fields['detail'] = receipt_detail(fields.get('detail'))
                if action != 'activate':
                    result = getattr(store, action)(shop, **fields)
            except auth.OfferAuthError as error:
                self.reply(403, {'error': str(error)})
            except OfferStoreError as error:
                self.reply(409, {'error': str(error)})
            except (ValueError, RecursionError):
                self.reply(400, {'error': '无效的共享发号请求字段'})
            else:
                self.reply(200, result)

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
