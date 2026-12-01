"""同店共享发号端的公开事务、回执和恢复契约。"""
import shutil
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from shared_offer_store import OfferStore, OfferStoreError


def test_provisioning_is_explicit_and_loss_does_not_recreate(tmp_path):
    path = tmp_path / 'live.sqlite'
    guard = tmp_path / 'independent' / 'guard.sqlite'
    store = OfferStore(path, guard_path=guard)
    with pytest.raises(OfferStoreError):
        store.check()
    assert not path.exists() and not guard.exists()
    store.initialize()
    store.check()
    with pytest.raises(OfferStoreError):
        store.initialize()
    path.unlink()
    with pytest.raises(OfferStoreError):
        OfferStore(path, guard_path=guard).check()
    with pytest.raises(OfferStoreError):
        store.initialize()
    assert guard.is_file() and not path.exists()


def test_concurrent_reservations_survive_reconnect_and_stay_in_their_shop(tmp_path):
    path = tmp_path / 'live.sqlite'
    store = OfferStore(path)
    store.initialize()
    assert store.shop_prefix('a') is None
    with pytest.raises(OfferStoreError):
        store.reserve('a', 'blue')
    for shop in ('a', 'b'):
        store.activate(shop, 'OZP2-')
        store.activate(shop, 'OZP2-')
        assert store.shop_prefix(shop) == 'OZP2-'
    with pytest.raises(OfferStoreError):
        store.activate('a', 'OZP3-')

    drafts = ['blue', 'blue', 'red', 'green']
    start = Barrier(len(drafts))

    def prepare(draft):
        start.wait()
        return OfferStore(path).reserve('a', draft)

    with ThreadPoolExecutor(len(drafts)) as clients:
        blue, replay, red, green = clients.map(prepare, drafts)
    assert blue == replay == OfferStore(path).get('a', 'blue')
    assert blue == dict(shop='a', draft_id='blue', offer_id=blue['offer_id'], state='reserved',
                        attempt_id=None, task_id=None, product_id=None, detail=None)
    assert {row['offer_id'] for row in (blue, red, green)} == {
        'OZP2-000000000001', 'OZP2-000000000002', 'OZP2-000000000003',
    }
    assert {row['draft_id'] for row in OfferStore(path).list_records('a')} == {'blue', 'red', 'green'}
    assert store.list_records('b') == []
    with pytest.raises(OfferStoreError):
        store.get('b', 'blue')
    with pytest.raises(OfferStoreError):
        store.reserve('b', 'blue')
    assert store.reserve('b', 'another')['offer_id'] == 'OZP2-000000000001'


@pytest.fixture
def allocated(tmp_path):
    store = OfferStore(tmp_path / 'live.sqlite')
    store.initialize()
    store.activate('a', 'OZP2-')
    store.activate('b', 'OZP2-')
    store.reserve('a', 'blue')
    return store


def test_claim_returns_permission_exactly_once_including_same_attempt_replay(allocated):
    start = Barrier(3)

    def claim(attempt_id):
        start.wait()
        return OfferStore(allocated.path).claim('a', 'blue', attempt_id)

    with ThreadPoolExecutor(3) as clients:
        results = list(clients.map(claim, ('client1', 'client1', 'client2')))
    assert sum(row['acquired'] for row in results) == 1
    winner = next(row['attempt_id'] for row in results if row['acquired'])
    assert all(row['attempt_id'] == winner and row['state'] == 'submitting' for row in results)
    assert allocated.claim('a', 'blue', winner)['acquired'] is False
    with pytest.raises(OfferStoreError):
        allocated.claim('b', 'blue', winner)
    assert 'acquired' not in allocated.get('a', 'blue')


def test_late_original_task_reconciles_after_uncertainty_and_preserves_receipt(allocated):
    store = allocated
    with pytest.raises(OfferStoreError):
        store.record('a', 'blue', 'owner', 'submitted', task_id=42)
    store.claim('a', 'blue', 'owner')
    uncertain = store.record('a', 'blue', 'owner', 'uncertain', detail={'reason': '响应丢失'})
    assert uncertain['state'] == 'uncertain' and uncertain['task_id'] is None
    assert store.claim('a', 'blue', 'next')['acquired'] is False
    for shop, attempt in [('b', 'owner'), ('a', 'next')]:
        with pytest.raises(OfferStoreError):
            store.record(shop, 'blue', attempt, 'submitted', task_id=42)
    assert store.record('a', 'blue', 'owner', 'submitted', task_id=42)['state'] == 'submitted'
    # 任务仍在排队，或查询暂时失败：原任务号保留，仍然不能重发。
    assert store.record('a', 'blue', 'owner', 'uncertain', task_id=42)['task_id'] == 42
    for task, product in [(41, 99), (None, 99), (42, None), (42, False)]:
        with pytest.raises(OfferStoreError):
            store.record('a', 'blue', 'owner', 'imported', task_id=task, product_id=product)
    receipt = {'status': 'imported', 'errors': []}
    final = store.record('a', 'blue', 'owner', 'imported', task_id=42, product_id=99, detail=receipt)
    assert final['task_id'] == 42 and final['product_id'] == 99 and final['detail'] == receipt
    assert store.record('a', 'blue', 'owner', 'imported', task_id=42, product_id=99, detail=receipt) == final
    for state, product, detail in [('uncertain', None, None), ('submitted', None, None),
                                   ('imported', 98, receipt), ('imported', 99, {'different': True})]:
        with pytest.raises(OfferStoreError):
            store.record('a', 'blue', 'owner', state, task_id=42, product_id=product, detail=detail)
    assert OfferStore(store.path).list_records('a') == [final]
    assert store.claim('a', 'blue', 'next')['acquired'] is False


def test_retry_requires_confirmed_rejection_and_fresh_attempt_bound_to_that_rejection(allocated):
    store = allocated
    initial = store.claim('a', 'blue', 'first')
    store.record('a', 'blue', 'first', 'submitted', task_id=21)
    with pytest.raises(OfferStoreError):
        store.record('a', 'blue', 'first', 'failed', task_id=21, detail={'errors': ['serious']})
    rejected = {'confirmed_rejection': True, 'code': 'invalid'}
    with pytest.raises(OfferStoreError):
        store.record('a', 'blue', 'first', 'failed', task_id=21, product_id=17, detail=rejected)
    store.record('a', 'blue', 'first', 'failed', task_id=21, detail=rejected)
    assert not store.claim('a', 'blue', 'late-on-first-confirmation')['acquired']
    assert not store.claim('a', 'blue', 'first', expected_failed_attempt_id='first')['acquired']
    assert not store.claim('a', 'blue', 'retry', expected_failed_attempt_id='another')['acquired']
    retry = store.claim('a', 'blue', 'retry', expected_failed_attempt_id='first')
    assert retry['acquired'] and retry['offer_id'] == initial['offer_id']
    assert retry['task_id'] is None and retry['detail'] is None
    with pytest.raises(OfferStoreError):
        store.record('a', 'blue', 'first', 'submitted', task_id=21)
    with pytest.raises(OfferStoreError):
        store.record('a', 'blue', 'retry', 'submitted', task_id=21)
    with pytest.raises(OfferStoreError):
        store.record('a', 'blue', 'retry', 'failed', detail=rejected)
    store.record('a', 'blue', 'retry', 'submitted', task_id=22)
    store.record('a', 'blue', 'retry', 'failed', task_id=22, detail=rejected)
    assert not store.claim('a', 'blue', 'first', expected_failed_attempt_id='retry')['acquired']
    assert store.claim('a', 'blue', 'third', expected_failed_attempt_id='retry')['acquired']
    store.record('a', 'blue', 'third', 'uncertain', task_id=23, product_id=77, detail={'errors': ['serious']})
    with pytest.raises(OfferStoreError):
        store.record('a', 'blue', 'third', 'failed', task_id=23, detail=rejected)
    assert not store.claim('a', 'blue', 'fourth', expected_failed_attempt_id='third')['acquired']


def test_restore_accepts_only_snapshot_matching_independent_latest_guard(allocated, tmp_path):
    store = allocated
    old = tmp_path / 'before-claim.sqlite'
    current = tmp_path / 'after-claim.sqlite'
    store.backup(old)
    store.claim('a', 'blue', 'owner')
    receipt = store.record('a', 'blue', 'owner', 'submitted', task_id=42)
    store.backup(current)
    with pytest.raises(OfferStoreError):
        store.restore(old)
    assert store.get('a', 'blue') == receipt

    # 两份备份的流水相同。若把旧快照直接放回线上，迟到的提交权也必须被冻结。
    shutil.copyfile(old, store.path)
    with pytest.raises(OfferStoreError):
        OfferStore(store.path).check()
    with pytest.raises(OfferStoreError):
        store.reserve('a', 'red')
    store.restore(current)
    assert store.get('a', 'blue') == receipt
    store.path.unlink()
    with pytest.raises(OfferStoreError):
        store.restore(old)
    assert not store.path.exists()
    store.restore(current)
    assert store.claim('a', 'blue', 'next')['acquired'] is False
    assert store.reserve('a', 'red')['offer_id'] == 'OZP2-000000000002'
    with pytest.raises(OfferStoreError):
        store.restore(current)
    store.guard_path.unlink()
    with pytest.raises(OfferStoreError):
        store.restore(current)
    with pytest.raises(OfferStoreError):
        store.initialize()
    assert not store.guard_path.exists()


def test_bad_snapshot_or_alias_cannot_overwrite_good_state(allocated, tmp_path):
    store = allocated
    snapshot = tmp_path / 'snapshot.sqlite'
    store.backup(snapshot)
    for destination in [store.path, store.guard_path, snapshot]:
        with pytest.raises(OfferStoreError):
            store.backup(destination)
    alias = tmp_path / 'alias.sqlite'
    alias.hardlink_to(store.path)
    with pytest.raises(OfferStoreError):
        store.restore(alias)
    invalid = tmp_path / 'broken.sqlite'
    invalid.write_bytes(snapshot.read_bytes()[:512])
    with pytest.raises(OfferStoreError):
        store.restore(invalid)
    expected = store.get('a', 'blue')
    store.path.write_bytes(b'irrecoverably corrupt SQLite header')
    with pytest.raises(OfferStoreError):
        store.check()
    store.restore(snapshot)
    assert store.get('a', 'blue') == expected


def test_guard_rollback_and_copy_cannot_authorize_a_second_writer(allocated, tmp_path):
    store = allocated
    old_guard = store.guard_path.read_bytes()
    store.claim('a', 'blue', 'owner')
    snapshot = tmp_path / 'current.sqlite'
    store.backup(snapshot)
    duplicate = OfferStore(tmp_path / 'copy.sqlite')
    shutil.copyfile(snapshot, duplicate.path)
    shutil.copyfile(store.guard_path, duplicate.guard_path)
    with pytest.raises(OfferStoreError):
        duplicate.claim('a', 'blue', 'owner')
    store.guard_path.write_bytes(old_guard)
    with pytest.raises(OfferStoreError):
        store.restore(snapshot)
    with pytest.raises(OfferStoreError):
        store.reserve('a', 'red')


@pytest.mark.parametrize('suffix', ['-journal', '-wal', '-shm'])
def test_guard_cannot_overlap_an_sqlite_sidecar(tmp_path, suffix):
    path = tmp_path / 'live.sqlite'
    with pytest.raises(OfferStoreError):
        OfferStore(path, guard_path=f'{path}{suffix}')


def test_incomplete_database_files_prevent_fresh_provisioning(tmp_path):
    path = tmp_path / 'live.sqlite'
    journal = tmp_path / 'live.sqlite-journal'
    journal.write_bytes(b'previous deployment')
    store = OfferStore(path)
    with pytest.raises(OfferStoreError):
        store.initialize()
    assert not path.exists() and not store.guard_path.exists()
    assert journal.read_bytes() == b'previous deployment'


def test_old_guard_and_old_backup_cannot_overwrite_demonstrably_newer_live_state(allocated, tmp_path):
    store = allocated
    old = tmp_path / 'old.sqlite'
    store.backup(old)
    old_guard = store.guard_path.read_bytes()
    store.claim('a', 'blue', 'owner')
    current_guard = store.guard_path.read_bytes()
    store.guard_path.write_bytes(old_guard)
    with pytest.raises(OfferStoreError):
        store.restore(old)
    store.guard_path.write_bytes(current_guard)
    assert store.get('a', 'blue')['state'] == 'submitting'
