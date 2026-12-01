from functools import partial
from threading import Thread

import pytest


@pytest.fixture
def offer_inventory():
    """合成店铺的普通、归档商品，以及首次登记共享前缀的盘点顺序。"""
    return {'ALL': [], 'ARCHIVED': []}, []


@pytest.fixture
def shared_offer_store(tmp_path, monkeypatch, offer_inventory):
    """LW.OfferClient 指向测试专属回环网关。返回真实账本供第二个客户端及回执断言复用。"""
    import listing_worker as LW
    import shared_offer_auth as auth
    from shared_offer_client import OfferClient
    from shared_offer_gateway import create_server
    from shared_offer_store import OfferStore

    inventory, scans = offer_inventory
    keys = {'123': {'test-key', 'synthetic-seller', 'fixture-seller-key'}, '456': {'other-key', 'replacement-key'}}

    def product_page(shop, api_key, visibility, cursor, limit, scanned=0):
        if api_key not in keys.get(shop, ()):
            raise auth.OfferAuthError('店铺凭据无效')
        if limit > 1:
            scans.append(visibility)
        items = inventory[visibility]
        if items is None:
            raise auth.OfferAuthError('无法读取合成店铺商品列表')
        start = int(cursor or 0)
        end = start + limit
        return items[start:end], len(items), str(end) if end < len(items) else ''

    monkeypatch.setattr(auth, '_product_page', product_page)
    # 独立的网关核验读取同一份合成平台回执，避免触发真实 Seller API。
    receipts = {}
    seller_result = LW._seller_result

    def observed_result(path, body):
        result = seller_result(path, body)
        if path == '/v1/product/import/info':
            receipts[body['task_id']] = result
        return result

    def import_info(shop, api_key, task):
        if task not in receipts:
            raise auth.OfferAuthError('合成平台尚无该任务回执')
        return receipts[task]

    monkeypatch.setattr(LW, '_seller_result', observed_result)
    monkeypatch.setattr(auth, 'import_info', import_info)
    store = OfferStore(tmp_path / 'shared.sqlite3')
    store.initialize()
    with create_server(('127.0.0.1', 0), store, {'123': 'OZP2-', '456': 'OZP2-'}) as server:
        url = f'http://127.0.0.1:{server.server_port}'
        monkeypatch.setenv('OZON_SHARED_LEDGER_URL', url)
        monkeypatch.setattr(LW, 'OfferClient', partial(OfferClient, base_url=url))
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
        thread.start()
        try:
            yield store
        finally:
            server.shutdown()
            thread.join()
