"""用合成记录复现旧版货号账本与商品库的分配和发布状态。"""
import json
import sqlite3
from pathlib import Path

import offer_ledger as legacy_ledger
import pipeline as P

SHOP = '123'
BATCH = '000000000000000000000000000000a1'
SUBMITTED_AT = '2040-01-02 03:04:05'
RETIRED_AT = '2040-01-03 04:05:06'

# 三个已导入的货号分别对应本地商品、发布任务和店铺商品。
FORMAL = {101: (106, 91001, 92001), 102: (105, 91002, 92002), 103: (104, 91003, 92003)}
# 本批还有已提交但缺回执的货号。
UNCERTAIN_SERIAL = 104
UNCERTAIN_TASK = 91004
# 四个预留号中，只有第一条对应的商品仍在历史商品库中。
RESERVED_SERIAL = 109
RESERVED = {106: 104, 107: 103, 108: 102, RESERVED_SERIAL: 101}


def install(catalog, shop=SHOP):
    """按旧版首次保存连接的顺序启用空账本，返回账本路径。"""
    legacy_ledger.activate(Path(catalog), shop, lambda _: {'result': {'items': [], 'total_items': 0}},
                           initialize=True)
    return legacy_ledger.path()


def allocation(catalog, shop, pid, serial, *, attempt=0, retired=None):
    """以旧版事务格式写入一条历史分配，保护锚随同一事务同步。"""
    with legacy_ledger._transaction(legacy_ledger.path()) as (db, _):
        db.execute('INSERT INTO allocations (serial, offer_id, catalog_path, shop, pid, '
                   'submit_attempt, submitted_at, retired_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                   (serial, offer(serial), str(Path(catalog).resolve()), shop, pid,
                    attempt, SUBMITTED_AT if attempt else None, retired))


def offer(serial: int) -> str:
    return f'OZP1-{serial:012d}'


def allocations():
    """读取旧账本当前分配状态，供断言作废留痕与占用不变。"""
    ledger = legacy_ledger.path()
    with sqlite3.connect(f'{ledger.as_uri()}?mode=ro', uri=True) as db:
        return {serial: (pid, attempt, retired) for serial, pid, attempt, retired in db.execute(
            'SELECT serial, pid, submit_attempt, retired_at FROM allocations')}


def formal_products(shop=SHOP):
    """按旧版批次格式写入三件已导入商品及其正式货号。"""
    import listing_worker as LW
    with P.conn() as c:
        c.execute(LW._BATCH_TABLE)
    for serial, (pid, task, product) in FORMAL.items():
        with P.conn() as c:
            c.execute('INSERT INTO products(id,query,ozon_id,state,offer_id,offer_shop,metrics_json,'
                      'created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)',
                      (pid, '收纳盒', str(93000 + pid), 'listed', offer(serial), shop,
                       json.dumps({'ozon_product_id': product, 'listing': {
                           'stage': 'imported', 'started_at': '2040-01-02T03:04:05',
                           'updated_at': '2040-01-02T03:05:06', 'offer_id': offer(serial),
                           'offer_shop': shop, 'batch_id': BATCH, 'offer_attempt': 1,
                           'ever_submitted': True, 'confirmed_rejection': False,
                           'task_id': task, 'product_id': product, 'error': None}},
                           ensure_ascii=False), P.now(), P.now()))


def bind(pid, serial, shop=SHOP, *, state='approved', stage=None, attempt=0, task_id=None,
         product_id=None, ever_submitted=False, confirmed_rejection=False):
    """把商品绑定到旧号并落一条旧版发布记录；默认为已预留未提交。"""
    listing = {'stage': stage, 'offer_id': offer(serial), 'offer_shop': shop, 'offer_attempt': attempt,
               'ever_submitted': ever_submitted, 'confirmed_rejection': confirmed_rejection}
    if task_id is not None:
        listing['task_id'] = task_id
    if product_id is not None:
        listing['product_id'] = product_id
    with P.conn() as c:
        metrics = json.loads(c.execute('SELECT metrics_json FROM products WHERE id=?', (pid,)).fetchone()[0] or '{}')
        metrics['listing'] = listing
        c.execute('UPDATE products SET state=?,offer_id=?,offer_shop=?,metrics_json=? WHERE id=?',
                  (state, offer(serial), shop, json.dumps(metrics, ensure_ascii=False), pid))
