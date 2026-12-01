"""批量上架：公共 worker 接口 + 临时 DB/spec 克隆；OSS/Ozon 全部替身，不触网、不留后台线程。"""
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import pipeline as P
import listing_edit as LE
import listing_worker as LW
from test_listing_edit import env, _edits, _approval


@pytest.fixture(autouse=True)
def isolated_worker_memory(monkeypatch):
    monkeypatch.setattr(LW, '_IN_FLIGHT', set())
    monkeypatch.setattr(LW, '_ACTIVE_BATCH', None)


def _approved(env, n):
    """克隆 env 的 spec/图片到独立目录，建第 n 号商品并批准入队。"""
    assets = env.parent.parent / f"p{n}"
    assets.mkdir(parents=True)
    for image in env.parent.glob("slot*.png"):
        shutil.copy(image, assets / image.name)
    (assets / "spec.json").write_text(env.read_text(encoding="utf-8"), encoding="utf-8")
    with P.conn() as c:
        c.execute("INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at)"
                  " VALUES(?,?,?,?,?,?)",
                  (f"q{n}", str(n), "review_pending",
                   json.dumps({"spec_path": f"data/gen/p{n}/spec.json", "assets_dir": f"data/gen/p{n}",
                               "ozon_title": f"Old {n}", "need_confirm": True}), P.now(), P.now()))
    assert LE.save(n, {**_edits(), "ozon_title": f"Товар {n}"}, **_approval(assets / "spec.json")) is None
    return n


def _double(monkeypatch, calls, *, upload_error=(), pending=(), block_upload=None):
    offers = {}

    def upload(pid, metrics):
        calls.append(('upload', pid))
        if block_upload and pid in block_upload:
            block_upload[pid].wait()
        if pid in upload_error:
            raise OSError('private upstream detail')
        return LE.manifest_urls(pid, metrics['reviewed_listing'])

    def seller(path, body):
        if path == '/v3/product/list':
            return {'result': {'items': []}}
        if path == '/v3/product/import':
            item = body['items'][0]
            pid = int(re.search(r'/ozon-listing/(\d+)/', item['primary_image']).group(1))
            offers[pid] = item['offer_id']
            calls.append(('submit', pid))
            return {'result': {'task_id': 1000 + pid}}
        if path == '/v3/product/info/list':
            pid = int(body['product_id'][0])
            return {'items': [{'id': pid, 'offer_id': offers.get(pid),
                               'statuses': {'moderate_status': 'approved'},
                               'visibility_details': {'has_price': True, 'has_stock': True},
                               'availabilities': [{'availability': 'AVAILABLE'}]}]}
        pid = body['task_id'] - 1000
        calls.append(('info', pid))
        if pid in pending:
            return {'result': {'items': []}}
        return {'result': {'items': [{'offer_id': offers[pid], 'status': 'imported',
                                      'product_id': 7000000 + pid}]}}

    monkeypatch.setattr(LW, 'upload_images', upload)
    monkeypatch.setattr(LW.OC, '_post', seller)
    monkeypatch.setattr(LW.OC, 'active_listing_category', lambda cid: {'categoryId': cid})
    monkeypatch.setattr(LW.OC, 'dictionary_contains', lambda *a, **k: True)
    # 只替换 worker 看到的 time，不污染全局 time 模块（测试自身的 sleep 保持真实）。
    monkeypatch.setattr(LW, 'time', SimpleNamespace(sleep=lambda *_: None))


def _wait(fn, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if fn():
            return
        time.sleep(0.005)
    pytest.fail('等待超时')


def _done(bid):
    _wait(lambda: not LW.batch_status(bid)['batch']['active'])
    return LW.batch_status(bid)['batch']


class _StubThread:
    """start() 不执行 target：只落整批持久化预留，不产生后台线程。"""

    def __init__(self, *a, **k):
        pass

    def start(self):
        pass


def _start_without_worker(monkeypatch, pids):
    with monkeypatch.context() as m:
        m.setattr(LW, 'threading', SimpleNamespace(Thread=_StubThread))
        return LW.start_batch(pids)  # 返回后真实 Thread 已恢复


def _simulate_owner_exit(monkeypatch):
    monkeypatch.setattr(LW, '_IN_FLIGHT', set())
    monkeypatch.setattr(LW, '_ACTIVE_BATCH', None)


def _set_listing(pid, **fields):
    with P.conn() as c:
        m = json.loads(c.execute('SELECT metrics_json FROM products WHERE id=?', (pid,)).fetchone()[0])
        m['listing'] = {**(m.get('listing') or {}), **fields}
        c.execute('UPDATE products SET metrics_json=? WHERE id=?', (json.dumps(m), pid))


def _rows():
    with P.conn() as c:
        return c.execute('SELECT * FROM products').fetchall()


def _metrics(pid):
    with P.conn() as c:
        return json.loads(c.execute('SELECT metrics_json FROM products WHERE id=?', (pid,)).fetchone()[0])


def test_serial_order_progress_and_batch_association(env, monkeypatch):
    assert LE.save(1, _edits(), **_approval(env)) is None
    _approved(env, 2)
    _approved(env, 3)
    calls, gate = [], {1: Event()}
    _double(monkeypatch, calls, block_upload=gate)
    bid = LW.start_batch([1, 2, 3])['batch']['batch_id']
    try:
        assert re.fullmatch(r'[0-9a-f]{32}', bid)
        started = LW.batch_status(bid)['batch']
        assert started['active'] is True and started['total'] == 3 and started['completed'] == 0
        assert [it['pid'] for it in started['items']] == [1, 2, 3]
        assert started['items'][1]['title'] == 'Товар 2'
        for pid in (2, 3):
            record = _metrics(pid)['listing']
            assert record['stage'] == 'batch_queued' and record['batch_id'] == bid
        _wait(lambda: ('upload', 1) in calls)
        mid = LW.batch_status(bid)['batch']
        assert mid['items'][0]['stage'] in ('validating', 'uploading') and mid['items'][0]['active']
        assert [it['stage'] for it in mid['items'][1:]] == ['batch_queued', 'batch_queued']
        assert [it['active'] for it in mid['items'][1:]] == [True, True]
        assert [c for c in calls if c[0] == 'submit'] == []  # 首件阻塞时后续件不得上传/提交
        assert [c[1] for c in calls if c[0] == 'upload'] == [1]
    finally:
        gate[1].set()
    batch = _done(bid)
    assert [c[1] for c in calls if c[0] == 'upload'] == [1, 2, 3]
    assert [c[1] for c in calls if c[0] == 'submit'] == [1, 2, 3]
    assert (batch['completed'], batch['imported'], batch['failed'], batch['uncertain'], batch['interrupted']) == (3, 3, 0, 0, 0)
    assert [it['stage'] for it in batch['items']] == ['imported'] * 3
    assert [it['product_id'] for it in batch['items']] == [7000001, 7000002, 7000003]
    assert all(it['active'] is False for it in batch['items'])
    for pid in (1, 2, 3):
        m = _metrics(pid)
        assert m['listing']['batch_id'] == bid and m['listing']['stage'] == 'imported'
        assert m['ozon_product_id'] == 7000000 + pid
    assert LW.publishable_ids(_rows()) == set()


def test_conflicts_with_single_api_cli_and_second_batch(env, monkeypatch):
    assert LE.save(1, _edits(), **_approval(env)) is None
    _approved(env, 2)
    _approved(env, 3)
    calls, gate = [], {1: Event()}
    _double(monkeypatch, calls, block_upload=gate)
    bid = LW.start_batch([1, 2])['batch']['batch_id']
    try:
        _wait(lambda: ('upload', 1) in calls)
        with pytest.raises(LW.ListingConflict):
            LW.start_listing(1)
        with pytest.raises(LW.ListingConflict):
            LW.start_listing(2)  # 排队中也被预留
        with pytest.raises(LW.ListingConflict):
            LW.list_product(2)  # CLI 与 web 共用防重
        with pytest.raises(LW.ListingConflict):
            LW.start_batch([2, 3])
        with pytest.raises(LW.ListingConflict):
            LW.start_batch([3])  # 本进程同时只允许一个活跃批次
        assert LW.publishable_ids(_rows()) == {3}
        assert LW.publication_status(2)['can_publish'] is False
    finally:
        gate[1].set()
    _done(bid)
    with pytest.raises(LW.ListingConflict):
        LW.start_batch([1])  # 已导入不得再批量
    with pytest.raises(LW.ListingConflict):
        LW.start_listing(1)


def test_all_or_nothing_ineligible_or_missing(env, monkeypatch):
    assert LE.save(1, _edits(), **_approval(env)) is None
    before = _metrics(1)
    _approved(env, 2)
    _approved(env, 3)
    _set_listing(3, stage='uncertain', task_id=999)
    _double(monkeypatch, [])
    with pytest.raises(LW.ListingConflict):
        LW.start_batch([1, 3])
    with pytest.raises(LookupError):
        LW.start_batch([1, 999])
    assert LW.batch_status() == {'ok': True, 'batch': None}  # 整批拒绝，不留批次/预留
    assert LW.publication_status(1)['can_publish'] is True
    assert LW.publishable_ids(_rows()) == {1, 2}
    assert _metrics(1) == before


def test_continue_after_failure_and_uncertain(env, monkeypatch):
    assert LE.save(1, _edits(), **_approval(env)) is None
    _approved(env, 2)
    _approved(env, 3)
    calls = []
    _double(monkeypatch, calls, upload_error={1}, pending={2})
    bid = LW.start_batch([1, 2, 3])['batch']['batch_id']
    batch = _done(bid)
    assert [c[1] for c in calls if c[0] == 'upload'] == [1, 2, 3]  # 失败/待确认后继续
    assert (batch['completed'], batch['imported'], batch['failed'], batch['uncertain']) == (3, 1, 1, 1)
    assert [it['stage'] for it in batch['items']] == ['failed', 'uncertain', 'imported']
    first, second, third = batch['items']
    assert first['can_publish'] is True and first['error']
    assert second['task_id'] == 1002 and second['can_refresh'] is True and second['can_publish'] is False
    assert third['product_id'] == 7000003
    assert 'private upstream detail' not in json.dumps(batch, ensure_ascii=False)
    assert _metrics(1)['listing']['stage'] == 'failed'
    assert _metrics(2)['listing']['stage'] == 'uncertain'


def test_batch_oss_access_denied_preserves_diagnosis_and_offer(env, monkeypatch):
    assert LE.save(1, _edits(), **_approval(env)) is None
    read_ozon = LW.OC._post
    def seller(path, body):
        if path == '/v3/product/list':
            return {'result': {'items': []}}
        assert path != '/v3/product/import'
        return read_ozon(path, body)

    request_id = '0123456789ABCDEF01234567'
    def deny(key, data, headers):
        raise LW.oss2.exceptions.AccessDenied(403, {'x-oss-request-id': request_id}, b'',
            {'Code': 'AccessDenied', 'Message': 'private upstream detail', 'EC': '0003-00000101'})

    monkeypatch.setattr(LW.OC, '_post', seller)
    monkeypatch.setattr(LW.oss2, 'Bucket', lambda *args, **kwargs: SimpleNamespace(put_object=deny))
    failed = _done(LW.start_batch([1])['batch']['batch_id'])['items'][0]
    assert failed['stage'] == 'failed' and not failed['task_id'] and failed['can_publish']
    assert 'oss:PutObject' in failed['error'] and request_id in failed['error'], failed['error']
    assert '0003-00000101' in failed['error'] and 'private upstream detail' not in failed['error']
    assert LW.prepare_offers([1])['items'][0]['offer_id'] == failed['offer_id']


def test_history_frozen_after_product_retry(env, monkeypatch):
    assert LE.save(1, _edits(), **_approval(env)) is None
    calls = []
    _double(monkeypatch, calls, upload_error={1})
    bid = LW.start_batch([1])['batch']['batch_id']
    failed = _done(bid)['items'][0]
    assert failed['stage'] == 'failed'
    _double(monkeypatch, calls)  # 重试成功
    assert LW.list_product(1) == {'product_id': 7000001}
    batch = LW.batch_status(bid)['batch']
    assert batch['items'][0]['stage'] == 'failed' and batch['items'][0]['error'] == failed['error']
    assert (batch['completed'], batch['failed'], batch['imported']) == (1, 1, 0)
    assert batch['items'][0]['can_publish'] is False  # 资格按当前商品状态，历史不变
    assert LW.batch_status()['batch']['batch_id'] == bid


def test_status_readonly_and_absent_table(env, monkeypatch):
    assert LW.batch_status() == {'ok': True, 'batch': None}
    with pytest.raises(LookupError):
        LW.batch_status('0' * 32)
    with P.conn() as c:
        assert not c.execute("SELECT 1 FROM sqlite_master WHERE name='listing_batches'").fetchone()
    assert LE.save(1, _edits(), **_approval(env)) is None
    calls = []
    _double(monkeypatch, calls)
    bid = LW.start_batch([1])['batch']['batch_id']
    batch = _done(bid)
    before, n = _metrics(1), len(calls)
    assert LW.batch_status(bid)['batch'] == batch
    assert LW.batch_status()['batch'] == batch
    assert _metrics(1) == before and len(calls) == n  # 读状态不触发网络、不改商品记录


def test_restart_interrupts_queued_and_allows_reconfirm(env, monkeypatch):
    assert LE.save(1, _edits(), **_approval(env)) is None
    _approved(env, 2)
    _approved(env, 3)
    calls = []
    _double(monkeypatch, calls)
    bid = _start_without_worker(monkeypatch, [1, 2, 3])['batch']['batch_id']
    _set_listing(1, stage='uploading')  # 首件已开始上传但未提交；2/3 仍 batch_queued
    _simulate_owner_exit(monkeypatch)
    batch = LW.batch_status(bid)['batch']
    assert batch['active'] is False
    assert (batch['completed'], batch['interrupted']) == (3, 3)
    assert [it['stage'] for it in batch['items']] == ['interrupted'] * 3
    assert calls == []  # 绝不自动续传：无任何上传/提交
    for pid in (1, 2, 3):
        assert _metrics(pid)['listing']['stage'] == 'interrupted'
    assert LW.publishable_ids(_rows()) == {1, 2, 3}  # 仅经新的显式确认可再选
    assert LW.batch_status(bid)['batch'] == batch  # 重复读取幂等
    calls2 = []
    _double(monkeypatch, calls2)
    bid2 = LW.start_batch([2, 3])['batch']['batch_id']
    assert _done(bid2)['imported'] == 2
    assert LW.batch_status(bid)['batch']['interrupted'] == 3  # 旧批次历史不变


def test_restart_midsubmit_stays_blocked(env, monkeypatch):
    assert LE.save(1, _edits(), **_approval(env)) is None
    calls = []
    _double(monkeypatch, calls)
    bid = _start_without_worker(monkeypatch, [1])['batch']['batch_id']
    _set_listing(1, stage='submitted', task_id=1001)  # 已提交、结果未回
    _simulate_owner_exit(monkeypatch)
    batch = LW.batch_status(bid)['batch']
    assert batch['active'] is False and batch['completed'] == 1
    assert batch['items'][0]['stage'] == 'submitted' and batch['uncertain'] == 1
    assert batch['items'][0]['can_publish'] is False and batch['items'][0]['can_refresh'] is True
    assert _metrics(1)['listing']['stage'] == 'submitted'  # 原规则继续 blocking，不落 interrupted
    assert LW.publishable_ids(_rows()) == set()
    assert calls == []


def test_foreign_live_owner_blocks_release(env, monkeypatch):
    assert LE.save(1, _edits(), **_approval(env)) is None
    _approved(env, 2)
    calls = []
    _double(monkeypatch, calls)
    bid = _start_without_worker(monkeypatch, [1, 2])['batch']['batch_id']
    _set_listing(1, stage='uploading')
    _simulate_owner_exit(monkeypatch)
    with P.conn() as c:  # 另一存活进程持有该批次（CLI/web 共库）；非 root 下 kill(1,0) 走 PermissionError 保守分支
        c.execute('UPDATE listing_batches SET owner_pid=1 WHERE batch_id=?', (bid,))
    batch = LW.batch_status(bid)['batch']
    assert batch['active'] is True and batch['completed'] == 0
    assert [it['stage'] for it in batch['items']] == ['uploading', 'batch_queued']
    assert all(it['can_publish'] is False for it in batch['items'])
    with pytest.raises(LW.ListingConflict):
        LW.start_batch([2])
    with pytest.raises(LW.ListingConflict):
        LW.list_product(2)
    assert _metrics(2)['listing']['stage'] == 'batch_queued'  # 未探明 owner 退出前不得释放
    with P.conn() as c:
        assert c.execute('SELECT finished_at FROM listing_batches WHERE batch_id=?', (bid,)).fetchone()[0] is None
    assert calls == []


def test_foreign_dead_owner_settles(env, monkeypatch):
    assert LE.save(1, _edits(), **_approval(env)) is None
    _approved(env, 2)
    calls = []
    _double(monkeypatch, calls)
    bid = _start_without_worker(monkeypatch, [1, 2])['batch']['batch_id']
    _set_listing(1, stage='uploading')
    _simulate_owner_exit(monkeypatch)
    child = subprocess.Popen([sys.executable, '-c', 'pass'])
    child.wait()
    with P.conn() as c:
        c.execute('UPDATE listing_batches SET owner_pid=? WHERE batch_id=?', (child.pid, bid))
    batch = LW.batch_status(bid)['batch']
    assert batch['active'] is False and batch['interrupted'] == 2 and batch['completed'] == 2
    assert LW.batch_status(bid)['batch'] == batch  # 重复读取幂等
    assert LW.publishable_ids(_rows()) == {1, 2}
    calls2 = []
    _double(monkeypatch, calls2)
    assert _done(LW.start_batch([2])['batch']['batch_id'])['imported'] == 1
    assert LW.batch_status(bid)['batch']['interrupted'] == 2


@pytest.mark.parametrize('bad', [[], [0], [-1], [True], [1.0], ['1'], [None], None, 'x'])
def test_invalid_input_rejected(env, bad):
    with pytest.raises(ValueError):
        LW.start_batch(bad)
    assert LW.batch_status() == {'ok': True, 'batch': None}


def test_dedup_preserves_order(env, monkeypatch):
    assert LE.save(1, _edits(), **_approval(env)) is None
    _approved(env, 2)
    calls = []
    _double(monkeypatch, calls)
    batch = _done(LW.start_batch([2, 1, 2])['batch']['batch_id'])
    assert [it['pid'] for it in batch['items']] == [2, 1] and batch['total'] == 2
    assert [c[1] for c in calls if c[0] == 'upload'] == [2, 1]


def test_thread_start_failure_releases_and_recovers(env, monkeypatch):
    assert LE.save(1, _edits(), **_approval(env)) is None
    _approved(env, 2)
    calls = []
    _double(monkeypatch, calls)

    class BrokenThread:
        def __init__(self, *a, **k):
            pass

        def start(self):
            raise RuntimeError('boom')

    with monkeypatch.context() as m:
        m.setattr(LW, 'threading', SimpleNamespace(Thread=BrokenThread))
        with pytest.raises(RuntimeError, match='无法启动批量任务'):
            LW.start_batch([1, 2])
    assert LW._IN_FLIGHT == set() and LW._ACTIVE_BATCH is None
    assert calls == []  # 未上传/未提交
    batch = LW.batch_status()['batch']
    assert batch['active'] is False and batch['failed'] == 2 and batch['completed'] == 2
    assert all('boom' not in (it['error'] or '') for it in batch['items'])
    assert LW.publishable_ids(_rows()) == {1, 2}
    assert _done(LW.start_batch([1])['batch']['batch_id'])['imported'] == 1
