#!/usr/bin/env python3
"""ACCEPT 验收：合成店铺、临时目录与真实回环 HTTP 的双客户端正常用户路径。

只补现有端到端测试未覆盖的场景：跨机同一草稿的发布、不重提与刷新收敛及密钥轮换接回；
托管写端停机时草稿保留、不另起流水、恢复后在途任务不重发；旧账本缺失后的停发、
验证恢复、旧快照拒绝与新前缀重开。全程合成数据，不触发真实运营调用。
"""
import http.client
import json
import os
import sqlite3
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
from urllib.parse import urlencode

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent.parent))
import listing_edit as LE
import listing_worker as LW
import pipeline as P
import review_server as RS
import shared_offer_auth as auth
from shared_offer_client import OfferClient, OfferGatewayError
from shared_offer_gateway import create_server
from shared_offer_store import OfferStore
from test_listing_edit import DEFS, _edits, _approval

SHOP = '123'
PREFIX = 'OZP2-'


@pytest.fixture
def synthetic_shop(monkeypatch):
    """合成 Ozon：凭据、普通/归档盘点、导入受理与任务回执，全部可随测试演化。"""
    keys = {SHOP: {'mac-key', 'win-key'}}
    inventory = {'ALL': [{'offer_id': 'OZP1-000000000001', 'product_id': 111},
                         {'offer_id': 'MANUAL-88', 'product_id': 112}],
                 'ARCHIVED': [{'offer_id': 'OZP1-000000000002', 'product_id': 113, 'archived': True}]}
    scans, imports, receipts, products = [], [], {}, {}
    tasks = iter(range(101, 1000))

    def product_page(shop_id, api_key, visibility, cursor, limit, scanned=0):
        if api_key not in keys.get(shop_id, ()):
            raise auth.OfferAuthError('店铺凭据无效')
        if limit > 1:
            scans.append(visibility)
        items = inventory[visibility]
        start = int(cursor or 0)
        end = start + limit
        return items[start:end], len(items), str(end) if end < len(items) else ''

    monkeypatch.setattr(auth, '_product_page', product_page)

    def import_info(client_id, api_key, task_id):
        if api_key not in keys.get(client_id.lstrip('0'), ()):
            raise auth.OfferAuthError('店铺凭据无效')
        return receipts[task_id]

    monkeypatch.setattr(auth, 'import_info', import_info)

    def seller(path, body):
        if path == '/v3/product/list':
            wanted = set(body['filter']['offer_id'])
            found = [item for item in inventory['ALL'] + inventory['ARCHIVED'] if item['offer_id'] in wanted]
            return {'result': {'items': found[:body['limit']]}}
        if path == '/v3/product/import':
            task = next(tasks)
            offer = body['items'][0]['offer_id']
            imports.append(offer)
            receipts[task] = {'items': [{'offer_id': offer, 'status': 'pending'}], 'total': 1, 'task_id': task}
            return {'result': {'task_id': task}}
        if path == '/v1/product/import/info':
            return {'result': dict(receipts[body['task_id']], task_id=body['task_id'])}
        if path == '/v3/product/info/list':
            wanted = {int(value) for value in body['product_id']}
            return {'items': [{'id': pid, 'offer_id': offer, 'name': '合成 Ozon 商品', 'price': '100',
                               'currency_code': 'CNY'} for pid, offer in products.items() if pid in wanted]}
        if path == '/v1/description-category/attribute/values/search' and body['attribute_id'] == 85:
            return {'result': [{'id': 10, 'value': 'Бренд'}]}
        if path == '/v1/description-category/attribute/values' and body['attribute_id'] == 85:
            return {'result': [{'id': 10, 'value': 'Бренд'}], 'has_next': False}
        pytest.fail(f'意外的 Seller API 请求 {path}')

    def finish(task, product_id):
        item = receipts[task]['items'][0]
        item['status'] = 'imported'
        item['product_id'] = product_id
        products[product_id] = item['offer_id']

    return SimpleNamespace(keys=keys, inventory=inventory, scans=scans, imports=imports,
                           receipts=receipts, finish=finish, seller=seller)


@pytest.fixture
def shop(synthetic_shop, tmp_path, monkeypatch):
    """真实回环网关 + 走桌面入口的双客户端，每台机器一个独立本地商品库。"""
    monkeypatch.setattr(LW.OC, '_post', synthetic_shop.seller)
    monkeypatch.setattr(LE.OC, 'get_attributes', lambda desc, typ: DEFS)
    monkeypatch.setattr(LW.OC, 'active_listing_category', lambda cid: {'categoryId': cid})
    monkeypatch.setattr(LW.OC, 'dictionary_contains', lambda *args, **kwargs: True)
    monkeypatch.setattr(LW, 'upload_images', lambda pid, m: LE.manifest_urls(pid, m['reviewed_listing']))
    monkeypatch.setattr(LW.time, 'sleep', lambda seconds: None)
    monkeypatch.setattr(LE, 'ROOT', tmp_path)
    monkeypatch.setattr(RS, 'ROOT', tmp_path)
    monkeypatch.setattr(LW, 'ROOT', tmp_path)
    monkeypatch.setenv('OZON_OFFER_LEDGER', str(tmp_path / 'legacy-offers.sqlite3'))

    assets = tmp_path / 'data/gen/demo'
    assets.mkdir(parents=True)
    Image.new('RGB', (8, 6), 'white').save(assets / 'slot1.png')
    spec = assets / 'spec.json'
    spec.write_text(json.dumps({
        'slots': [], '_meta': {'query': 'q', 'categoryId': '100_200_300'},
        'ozon_title': 'Generated title', 'description_ru': 'Generated text', 'need_confirm': True,
    }, ensure_ascii=False), encoding='utf-8')

    store = OfferStore(tmp_path / 'shared.sqlite3')
    store.initialize()
    service = {}

    def start():
        server = create_server(('127.0.0.1', 0), store, {SHOP: PREFIX})
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
        thread.start()
        service.update(server=server, thread=thread)
        url = f'http://127.0.0.1:{server.server_port}'
        monkeypatch.setenv('OZON_SHARED_LEDGER_URL', url)
        monkeypatch.setattr(LW, 'OfferClient', partial(OfferClient, base_url=url))
        return url

    def stop():
        if service:
            service['server'].shutdown()
            service['thread'].join()
            service.clear()

    start()

    def machine(db, key, *, count=0):
        """切换到一台机器（独立商品库与凭据）；count>0 时新建商品库并插入待审商品。"""
        monkeypatch.setattr(P, 'DB', tmp_path / db)
        monkeypatch.setenv('OZON_CLIENT_ID', SHOP)
        monkeypatch.setenv('OZON_API_KEY', key)
        if count:
            P.cmd_init()
            with P.conn() as c:
                for pid in range(1, count + 1):
                    c.execute("INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at) "
                              "VALUES('q',?,'review_pending',?,?,?)",
                              (f'ozon-{pid}',
                               json.dumps({'spec_path': 'data/gen/demo/spec.json', 'need_confirm': True,
                                           'assets_dir': 'data/gen/demo', 'ozon_title': 'Old title'}),
                               P.now(), P.now()))
        LW.activate_offer_ledger()
        return tmp_path / db
    yield SimpleNamespace(**vars(synthetic_shop), store=store, start=start, stop=stop,
                          machine=machine, spec=spec)
    stop()


@pytest.mark.parametrize('pre_upgrade', [False, True])
def test_cross_machine_same_draft_publishes_once_and_converges(shop, tmp_path, monkeypatch, pre_upgrade):
    shop.machine('mac.db', 'mac-key', count=1)
    if pre_upgrade:
        with P.conn() as c:
            source = {'offer_id': 'listed-source', 'url': 'https://detail.1688.com/offer/listed-source.html',
                      'sku_id': 'blue', 'choice_token': uuid4().hex}
            c.execute("UPDATE products SET metrics_json=json_set(metrics_json,'$.sourcing',json(?)) WHERE id=1",
                      (json.dumps(source),))
    assert LE.save(1, _edits()) is None
    assert LE.save(1, _edits(), **_approval(shop.spec)) is None
    if pre_upgrade:
        with P.conn() as c:
            c.execute("UPDATE products SET metrics_json=json_remove(metrics_json,'$.listing') WHERE id=1")

    # 在任一电脑占号之前交接同一份已图审的商品库和素材。
    with sqlite3.connect(tmp_path / 'mac.db') as source, sqlite3.connect(tmp_path / 'windows.db') as dest:
        source.backup(dest)
    with sqlite3.connect(tmp_path / 'mac.db') as source, sqlite3.connect(tmp_path / 'takeover.db') as dest:
        source.backup(dest)
    if pre_upgrade:
        with sqlite3.connect(tmp_path / 'windows.db') as dest:
            dest.execute("UPDATE products SET updated_at='different',"
                         "metrics_json=json_set(metrics_json,'$.ozon_title','edited title','$.description_ru','edited text')")

    def prepare(machine):
        db, key = machine
        script = ('import json, sys; from pathlib import Path; import pipeline as P, listing_worker as LW; '
                  'P.DB = Path(sys.argv[1]); print(json.dumps(LW.prepare_offers([1])))')
        result = subprocess.run([sys.executable, '-c', script, str(tmp_path / db)], capture_output=True,
                                env={**os.environ, 'OZON_RUNTIME_ROOT': str(tmp_path), 'OZON_CLIENT_ID': SHOP,
                                     'OZON_API_KEY': key}, check=True, timeout=15)
        return json.loads(result.stdout)['items'][0]['offer_id']

    with ThreadPoolExecutor(2) as machines:
        offers = list(machines.map(prepare, [('mac.db', 'mac-key'), ('windows.db', 'win-key')]))
    assert offers == ['OZP2-000000000001'] * 2
    draft = LW.shop_offer_records()[0]['draft_id']
    shop.machine('takeover.db', 'win-key')
    [ready] = LW.shop_offer_records()
    assert (ready['draft_id'], ready['local_pid']) == (draft, 1)
    assert LW.prepare_offers([1])['items'][0]['offer_id'] == offers[0]
    shop.machine('windows.db', 'win-key')
    assert [(r['offer_id'], r['local_pid'], r['state']) for r in LW.shop_offer_records()] == \
           [('OZP2-000000000001', 1, 'reserved')]
    if pre_upgrade:
        with sqlite3.connect(tmp_path / 'takeover.db') as unrelated:
            unrelated.execute("UPDATE products SET metrics_json=json_set(json_remove(metrics_json,'$.listing'),"
                              "'$.sourcing.sku_id','red') WHERE id=1")
        shop.machine('takeover.db', 'win-key')
        assert LW.prepare_offers([1])['items'][0]['offer_id'] == 'OZP2-000000000002'

    # 原机器确认提交：取得提交权并向 Ozon 导入，回执仍在排队（在途待核对）。
    shop.machine('mac.db', 'mac-key')
    with pytest.raises(TimeoutError):
        LW.list_product(1)
    status = LW.publication_status(1)
    assert (status['stage'], status['task_id'], status['can_publish'], status['can_refresh']) == \
           ('uncertain', 101, False, True)
    assert shop.imports == ['OZP2-000000000001']
    assert shop.store.get(SHOP, draft)['state'] == 'uncertain'

    # 接手电脑不能重提：CLI 入口在准备阶段即被拒绝。
    shop.machine('windows.db', 'win-key')
    with pytest.raises(LW.ListingConflict, match='已有提交记录'):
        LW.list_product(1)
    # 桌面确认入口同样拿不到提交权：本地冻结为待核对，且没有第二次导入。
    LW.start_listing(1, expected_offer='OZP2-000000000001')
    worker = next(t for t in threading.enumerate() if t.name == 'listing-1')
    worker.join(timeout=10)
    assert not worker.is_alive()
    assert shop.imports == ['OZP2-000000000001']
    blocked = LW.publication_status(1)
    assert blocked['stage'] == 'uncertain' and blocked['can_publish'] is False

    # 换电脑查询原任务：平台已导入，共享记录与本机状态一并收敛。
    shop.finish(101, 88)
    converged = LW.refresh_shop_offer_record(draft)
    assert (converged['state'], converged['task_id'], converged['product_id']) == ('imported', 101, 88)
    assert LW.publication_status(1)['product_id'] == 88

    # 原机器按原任务核对，同样收敛，不产生第二次导入。
    shop.machine('mac.db', 'mac-key')
    LW.start_listing(1, refresh=True)
    worker = next(t for t in threading.enumerate() if t.name == 'listing-1')
    worker.join(timeout=10)
    assert not worker.is_alive()
    assert LW.publication_status(1)['product_id'] == 88
    assert shop.imports == ['OZP2-000000000001']
    assert shop.store.get(SHOP, draft)['product_id'] == 88

    # 店铺轮换密钥：旧凭据立即失效，保存新凭据后找回原绑定。
    shop.keys[SHOP] = {'win-key-2'}
    with pytest.raises(LW.ListingConflict):
        LW.shop_offer_records()
    shop.machine('windows.db', 'win-key-2')
    recovered = LW.shop_offer_records()
    assert (recovered[0]['offer_id'], recovered[0]['state'], recovered[0]['product_id']) == \
           ('OZP2-000000000001', 'imported', 88)

    # 空库新机通过桌面接口读回已核实的本店平台商品。
    empty = shop.machine('blank.db', 'win-key-2')
    record = next(item for item in LW.shop_offer_records() if item['draft_id'] == draft)
    assert record['local_pid'] is None
    monkeypatch.setattr(RS, 'DESKTOP', True)
    with ThreadingHTTPServer(('127.0.0.1', 0), RS.Handler) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
        thread.start()
        try:
            with closing(http.client.HTTPConnection(*server.server_address, timeout=3)) as client:
                client.request('POST', '/api/shop-offer-records/product',
                               urlencode({key: record[key] for key in ('draft_id', 'task_id', 'attempt_id')}),
                               {'X-Review-Action': 'publish', 'Content-Type': 'application/x-www-form-urlencoded'})
                response = client.getresponse()
                payload = json.load(response)
                assert response.status == 200
                assert (payload['product']['product_id'], payload['product']['name'], payload['product']['offer_id']) == (
                    '88', '合成 Ozon 商品', record['offer_id'])
        finally:
            server.shutdown()
            thread.join()
    assert not empty.exists()

    # 前缀只在首次登记时盘点一次，归档商品一并核对。
    assert shop.scans == ['ALL', 'ARCHIVED']


def test_pre_upgrade_draft_without_origin_stops_for_authoritative_handoff(shop):
    shop.machine('legacy.db', 'mac-key', count=1)
    assert LE.save(1, _edits(), **_approval(shop.spec)) is None
    with P.conn() as c:
        c.execute("UPDATE products SET metrics_json=json_remove(metrics_json,'$.listing') WHERE id=1")
    with pytest.raises(LW.ListingConflict, match='权威副本'):
        LW.prepare_offers([1])
    assert LW.shop_offer_records() == []


def test_one_catalog_records_the_same_offer_from_two_shops(shop, monkeypatch):
    shop.machine('catalog.db', 'mac-key', count=2)
    for pid in (1, 2):
        assert LE.save(pid, _edits(), **_approval(shop.spec)) is None

    def seller(path, body):
        reply = shop.seller(path, body)
        if path == '/v3/product/import':
            task = reply['result']['task_id']
            shop.finish(task, task + 700)
        return reply

    monkeypatch.setattr(LW.OC, '_post', seller)
    assert LW.list_product(1) == {'product_id': 801}
    shop.keys['456'] = {'second-shop-key'}
    shop.store.activate('456', PREFIX)
    monkeypatch.setenv('OZON_CLIENT_ID', '456')
    monkeypatch.setenv('OZON_API_KEY', 'second-shop-key')
    assert LW.list_product(2) == {'product_id': 802}
    assert [LW.publication_status(pid)['offer_shop'] for pid in (1, 2)] == [SHOP, '456']
    assert shop.imports == ['OZP2-000000000001'] * 2


def test_gateway_outage_keeps_drafts_and_in_flight_submission(shop, tmp_path):
    shop.machine('mac.db', 'mac-key', count=2)
    for pid in (1, 2):
        assert LE.save(pid, _edits()) is None
        assert LE.save(pid, _edits(), **_approval(shop.spec)) is None
    assert LW.prepare_offers([1])['items'][0]['offer_id'] == 'OZP2-000000000001'
    with pytest.raises(TimeoutError):
        LW.list_product(1)
    task = LW.publication_status(1)['task_id']

    shop.stop()  # 托管写端停机
    LW.start_listing(1, refresh=True, expected_task_id=task)
    for thread in threading.enumerate():
        if thread.name == 'listing-1':
            thread.join(timeout=10)
    assert '共享发号服务未确认' in LW.publication_status(1)['error']
    assert '共享发号服务未确认' in RS.trace(1).decode()
    assert LW.publication_status(1)['stage'] == 'uncertain'

    with pytest.raises(LW.ListingConflict):
        LW.prepare_offers([2])  # 断线草稿保留在本地，不分配货号
    with P.conn() as c:
        metrics = json.loads(c.execute('SELECT metrics_json FROM products WHERE id=2').fetchone()[0])
    assert metrics['listing']['draft_id'] and not metrics['listing'].get('offer_id')
    assert not (tmp_path / 'legacy-offers.sqlite3').exists()  # 不回退单机流水
    with pytest.raises(LW.ListingConflict):
        LW.list_product(1)  # 在途商品不能借停机重提

    shop.start()  # 写端恢复：草稿取回原任务，新草稿拿到下一号
    assert LW.prepare_offers([2])['items'][0]['offer_id'] == 'OZP2-000000000002'
    in_flight = next(r for r in LW.shop_offer_records() if r['task_id'] == task)
    assert in_flight['state'] == 'uncertain' and in_flight['local_pid'] == 1
    shop.finish(task, 221)
    assert LW.refresh_shop_offer_record(in_flight['draft_id'])['state'] == 'imported'
    assert shop.imports == ['OZP2-000000000001']


def test_colleague_retry_syncs_new_receipt_and_keeps_original_history(shop, tmp_path, monkeypatch):
    db = shop.machine('mac.db', 'mac-key', count=1)
    assert LE.save(1, _edits(), **_approval(shop.spec)) is None

    def seller(path, body):
        result = shop.seller(path, body)
        if path == '/v3/product/import':
            task = result['result']['task_id']
            if task == 101:
                shop.receipts[task]['items'][0]['status'] = 'failed'
            else:
                shop.finish(task, 88)
        return result

    monkeypatch.setattr(LW.OC, '_post', seller)
    with pytest.raises(RuntimeError, match='Ozon 已拒绝导入'):
        LW.list_product(1)
    old, = LW.shop_offer_records()
    assert old['state'] == 'failed' and old['task_id'] == 101
    with sqlite3.connect(db) as source, sqlite3.connect(tmp_path / 'windows.db') as dest:
        source.backup(dest)
    assert LW.list_product(1, expected_retry_attempt_id=old['attempt_id']) == {'product_id': 88}

    shop.machine('windows.db', 'win-key')
    with pytest.raises(LW.ListingTaskChanged, match='重新加载'):
        LW.refresh_shop_offer_record(old['draft_id'], expected_task_id=101, expected_attempt_id=old['attempt_id'])
    assert LW.publication_status(1)['task_id'] == 101
    current, = LW.shop_offer_records()
    LW.refresh_shop_offer_record(current['draft_id'], expected_task_id=102, expected_attempt_id=current['attempt_id'])
    status = LW.publication_status(1)
    assert (status['stage'], status['task_id'], status['product_id'], status['can_publish']) == ('imported', 102, 88, False)
    detail = RS.trace(1).decode()
    assert '历史导入尝试' in detail and '任务 101' in detail
    assert shop.imports == [old['offer_id']] * 2


@pytest.mark.parametrize('reaches_gateway', [False, True])
def test_interrupted_retry_keeps_original_rejection(shop, monkeypatch, reaches_gateway):
    shop.machine('mac.db', 'mac-key', count=1)
    assert LE.save(1, _edits(), **_approval(shop.spec)) is None

    def seller(path, body):
        reply = shop.seller(path, body)
        if path == '/v3/product/import':
            task = reply['result']['task_id']
            shop.receipts[task]['items'][0]['status'] = 'failed'
        return reply

    monkeypatch.setattr(LW.OC, '_post', seller)
    with pytest.raises(RuntimeError, match='Ozon 已拒绝导入'):
        LW.list_product(1)
    original, = LW.shop_offer_records()
    original_error = LW.publication_status(1)['error']
    original_claim = OfferClient.claim

    def lose_retry(self, draft_id, attempt_id, expected_failed_attempt_id=None):
        if reaches_gateway:
            assert original_claim(self, draft_id, attempt_id, expected_failed_attempt_id)['acquired']
        raise OfferGatewayError('合成的响应丢失')

    with monkeypatch.context() as lost:
        lost.setattr(OfferClient, 'claim', lose_retry)
        with pytest.raises(LW.ListingConflict):
            LW.list_product(1, expected_retry_attempt_id=original['attempt_id'])
    status = LW.publication_status(1)
    assert (status['stage'], status['task_id'], status['can_publish']) == ('uncertain', 101, False)
    assert shop.imports == [original['offer_id']]
    if reaches_gateway:
        with pytest.raises(LW.ListingConflict, match='已有提交权记录'):
            LW.prepare_offers([1])
        assert LW.publication_status(1)['task_id'] == 101
    else:
        prepared, = LW.prepare_offers([1])['items']
        assert prepared == {'pid': 1, 'offer_id': original['offer_id'], 'retry_attempt_id': original['attempt_id']}
        restored = LW.publication_status(1)
        assert (restored['stage'], restored['task_id'], restored['error'], restored['can_publish']) == (
            'failed', 101, original_error, True)
    assert shop.imports == [original['offer_id']]


def cli(*args):
    return subprocess.run([sys.executable, '-m', 'shared_offer_gateway', *args],
                          capture_output=True, text=True, timeout=15)


def test_lost_ledger_serves_only_after_verified_restore_then_new_prefix(synthetic_shop, tmp_path):
    ledger, guard = tmp_path / 'live.sqlite', tmp_path / 'independent' / 'guard.sqlite'
    older, latest = tmp_path / 'older.sqlite', tmp_path / 'latest.sqlite'
    assert cli('init', '--db', str(ledger), '--guard', str(guard)).returncode == 0

    store = OfferStore(ledger, guard)
    store.activate(SHOP, PREFIX)
    store.reserve(SHOP, 'draft-in-flight')
    store.reserve(SHOP, 'draft-imported')
    secret = uuid4().hex
    store.claim(SHOP, 'draft-in-flight', secret)
    store.record(SHOP, 'draft-in-flight', secret, 'submitted', task_id=17)
    owner = uuid4().hex
    store.claim(SHOP, 'draft-imported', owner)
    store.record(SHOP, 'draft-imported', owner, 'submitted', task_id=18)
    imported = store.record(SHOP, 'draft-imported', owner, 'imported', task_id=18, product_id=221)
    synthetic_shop.inventory['ALL'].append({'offer_id': imported['offer_id'], 'product_id': 221})
    assert cli('backup', '--db', str(ledger), '--guard', str(guard), '--snapshot', str(older)).returncode == 0
    store.reserve(SHOP, 'draft-latest')  # 更新的提交让旧快照落后于保护记录
    assert cli('backup', '--db', str(ledger), '--guard', str(guard), '--snapshot', str(latest)).returncode == 0

    ledger.unlink()  # 旧账本缺失：正常启动失败，旧快照被拒且不留半状态
    assert cli('serve', '--db', str(ledger), '--guard', str(guard), '--port', '0').returncode != 0
    assert cli('restore', '--db', str(ledger), '--guard', str(guard), '--snapshot', str(older)).returncode != 0
    assert not ledger.exists()
    assert cli('restore', '--db', str(ledger), '--guard', str(guard), '--snapshot', str(latest)).returncode == 0
    assert store.get(SHOP, 'draft-in-flight')['task_id'] == 17  # 在途任务与已导入记录完整回来
    assert len(store.list_records(SHOP)) == 3
    with subprocess.Popen([sys.executable, '-m', 'shared_offer_gateway', 'serve', '--db', str(ledger),
                           '--guard', str(guard), '--port', '0', '--exclusive-prefix', f'{SHOP}={PREFIX}'],
                          stdout=subprocess.PIPE, text=True) as process:
        assert process.stdout.readline().strip().startswith('http://127.0.0.1:')
        process.terminate()
        process.wait(timeout=15)

    # 全损（账本、保护记录与备份一起丢失）：原前缀已被平台占用，换新前缀重开。
    for path in (ledger, guard, older, latest):
        path.unlink()
    assert cli('init', '--db', str(ledger), '--guard', str(guard)).returncode == 0
    fresh = OfferStore(ledger, guard)

    with create_server(('127.0.0.1', 0), fresh, {SHOP: PREFIX}) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
        thread.start()
        try:
            client = OfferClient(SHOP, 'mac-key', base_url=f'http://127.0.0.1:{server.server_port}')
            with pytest.raises(OfferGatewayError, match='前缀'):
                client.activate()
        finally:
            server.shutdown()
            thread.join()
    with create_server(('127.0.0.1', 0), fresh, {SHOP: 'OZP3-'}) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
        thread.start()
        try:
            client = OfferClient(SHOP, 'mac-key', base_url=f'http://127.0.0.1:{server.server_port}')
            assert client.activate() == {'shop': SHOP, 'prefix': 'OZP3-'}
            assert client.reserve('fresh-draft')['offer_id'] == 'OZP3-000000000001'
            assert [row['draft_id'] for row in client.list_records()] == ['fresh-draft']
        finally:
            server.shutdown()
            thread.join()
