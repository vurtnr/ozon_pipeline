"""停写旧账本到共享发号端的运维切换，全部使用合成店铺和临时库。"""
import hashlib
import http.client
import json
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from threading import Thread
from uuid import uuid4

import pytest

import legacy_history as history
import offer_ledger as old
from pipeline import SCHEMA
from shared_offer_store import OfferStore, OfferStoreError


SHOP = '123'
FIRST = 'OZP1-000000000001'
SECOND = 'OZP1-000000000002'
ENTRIES = [{'offer_id': FIRST, 'origin_key': 'a' * 64}, {'offer_id': SECOND, 'origin_key': 'b' * 64}]


def test_atomic_import_requires_activation_and_never_reopens_a_claim(tmp_path):
    from shared_offer_legacy_key import legacy_draft_id

    store = OfferStore(tmp_path / 'service' / 'shared.sqlite3')
    store.initialize()
    draft = legacy_draft_id(SHOP, FIRST)
    assert draft == 'legacy:123:OZP1-000000000001'
    with pytest.raises(OfferStoreError):
        store.import_legacy_reservations(SHOP, ENTRIES[:1])
    store.activate(SHOP, 'OZP2-')
    with pytest.raises(OfferStoreError):
        store.reserve(SHOP, draft)
    with pytest.raises(OfferStoreError):
        store.import_legacy_reservations(SHOP, [ENTRIES[0], {**ENTRIES[1], 'offer_id': 'OZP1-00000000000９'}])
    assert store.list_records(SHOP) == []
    assert store.import_legacy_reservations(SHOP, [ENTRIES[0], *ENTRIES]) == 2
    assert store.get(SHOP, draft)['offer_id'] == FIRST
    with pytest.raises(OfferStoreError):
        store.reserve(SHOP, draft)
    assert store.claim(SHOP, draft, 'original', origin_key=ENTRIES[0]['origin_key'])['acquired']
    assert store.import_legacy_reservations(SHOP, ENTRIES[:1]) == 0
    assert not store.claim(SHOP, draft, 'replay', origin_key=ENTRIES[0]['origin_key'])['acquired']
    assert store.reserve(SHOP, 'new')['offer_id'] == 'OZP2-000000000001'
    store.activate('456', 'OZP2-')
    assert store.import_legacy_reservations('456', ENTRIES[:1]) == 1
    with pytest.raises(OfferStoreError):
        store.get('456', draft)


def test_pre_cutover_draft_collision_rolls_back_the_entire_manifest(tmp_path):
    store = OfferStore(tmp_path / 'shared.sqlite3')
    store.initialize()
    store.activate(SHOP, 'OZP2-')
    wrong = store.reserve(SHOP, 'old-freeform-draft')
    # 升级前普通 reserve 曾接受任意字符串，构造旧版本能留下的记录。
    draft = 'legacy:123:OZP1-000000000002'
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute('UPDATE records SET draft_id=? WHERE draft_id=?', (draft, wrong['draft_id']))
    with pytest.raises(OfferStoreError):
        store.import_legacy_reservations(SHOP, ENTRIES)
    assert [row['offer_id'] for row in store.list_records(SHOP)] == [wrong['offer_id']]


def test_public_gateway_can_only_retrieve_an_operator_imported_number(tmp_path):
    from shared_offer_client import OfferClient, OfferGatewayError
    from shared_offer_gateway import create_server

    store = OfferStore(tmp_path / 'shared.sqlite3')
    store.initialize()
    store.activate(SHOP, 'OZP2-')
    draft = 'legacy:123:OZP1-000000000001'
    with create_server(('127.0.0.1', 0), store, {}, authenticate=lambda client, key: SHOP) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
        thread.start()
        try:
            client = OfferClient(SHOP, 'synthetic', base_url=f'http://127.0.0.1:{server.server_port}')
            with pytest.raises(OfferGatewayError):
                client.reserve(draft)
            with closing(http.client.HTTPConnection('127.0.0.1', server.server_port)) as conn:
                conn.request('POST', '/v1/offers/import_legacy_reservations', json.dumps({'offers': [FIRST]}),
                             {'Content-Type': 'application/json', 'Client-Id': SHOP, 'Api-Key': 'synthetic'})
                assert conn.getresponse().status == 404
            assert client.list_records() == []
            store.import_legacy_reservations(SHOP, ENTRIES[:1])
            assert client.get(draft)['offer_id'] == FIRST
            assert 'origin_key' not in client.get(draft)
            with pytest.raises(OfferGatewayError):
                client.claim(draft, uuid4().hex, origin_key=ENTRIES[1]['origin_key'])
            assert client.claim(draft, uuid4().hex, origin_key=ENTRIES[0]['origin_key'])['acquired']
            with pytest.raises(OfferGatewayError):
                client.reserve(draft)
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture
def source(tmp_path, monkeypatch):
    folder = tmp_path / 'old'
    folder.mkdir()
    ledger, catalog = folder / 'ledger.sqlite3', folder / 'catalog.sqlite3'
    with closing(sqlite3.connect(catalog)) as db:
        db.executescript(SCHEMA)
    monkeypatch.setenv('OZON_OFFER_LEDGER', str(ledger))
    empty_shop = lambda request: {'result': {'items': [], 'total': 0}}
    old.activate(catalog, SHOP, empty_shop, initialize=True)
    old.activate(catalog, SHOP, empty_shop, initialize=None)
    old.activate(catalog, '456', empty_shop)
    return ledger, catalog


def legacy_allocation(catalog, shop, pid, *, attempt=0, retired=None):
    """LEGACY 停止旧流水发号后，按旧程序事务格式直接落历史分配（保护锚同步）。"""
    with old._transaction(old.path()) as (db, _):
        serial = db.execute('SELECT COALESCE(MAX(serial), 0) + 1 FROM allocations').fetchone()[0]
        offer = history.offer(serial)
        db.execute('INSERT INTO allocations (serial, offer_id, catalog_path, shop, pid, '
                   'submit_attempt, submitted_at, retired_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                   (serial, offer, str(Path(catalog).resolve()), shop, pid, attempt,
                    history.SUBMITTED_AT if attempt else None, retired))
    return offer


def add_product(catalog, pid, *, owner=SHOP, listing=None, state='approved', formal=None,
                metrics=None, attempt=0, retired=None):
    offer = legacy_allocation(catalog, owner, pid, attempt=attempt, retired=retired)
    record = {'offer_id': offer, 'offer_shop': owner, **(listing or {})}
    with closing(sqlite3.connect(catalog)) as db, db:
        db.execute('INSERT INTO products (id, query, ozon_id, state, metrics_json, offer_id, created_at, updated_at) '
                   "VALUES (?, 'synthetic', ?, ?, ?, ?, '2026', '2026')",
                   (pid, f'competitor-{pid}', state, json.dumps({
                       'listing': record, 'assets_dir': f'data/gen/source/six-{pid}',
                       'sourcing': {'offer_id': 'source', 'url': 'https://detail.1688.com/offer/1.html',
                                    'sku_id': str(pid), 'choice_token': uuid4().hex}, **(metrics or {})}), formal))
    return offer


def export_args(source, manifest):
    ledger, catalog = source
    return ['export', '--shop', SHOP, '--ledger', str(ledger), '--catalog', str(catalog),
            '--manifest', str(manifest)]


def test_offline_cutover_only_transfers_matched_unsubmitted_reservations(source, tmp_path, capsys):
    from shared_offer_legacy_import import main

    ledger, catalog = source
    assert add_product(catalog, 1) == FIRST
    add_product(catalog, 2, owner='456')
    old.retire(catalog, SHOP, 3, add_product(catalog, 3))
    add_product(catalog, 4, attempt=1)
    add_product(catalog, 5, listing={'stage': 'uncertain'})
    add_product(catalog, 6, listing={'task_id': 9})
    add_product(catalog, 7, listing={'ever_submitted': True})
    add_product(catalog, 8, metrics={'ozon_product_id': 101})
    add_product(catalog, 9, formal='ozp-9')
    add_product(catalog, 10, listing={'offer_shop': '456'})
    legacy_allocation(catalog, SHOP, 11)
    add_product(catalog, 12, listing={'offer_id': 'OZP1-000000000011'})
    add_product(catalog, 13, state='listed')
    add_product(catalog, 14, metrics={'offer_history': [{'offer_id': 'OZP1-000000000014'}]})
    add_product(catalog, 15, listing={'offer_conflict': True})
    add_product(catalog, 16, listing={'offer_attempt': 1})
    add_product(catalog, 17, listing={'stage': 'interrupted', 'offer_attempt': 0})
    waiting = add_product(catalog, 18)
    add_product(catalog, 19, metrics={'run_id': 'discarded-run'})
    add_product(catalog, 20)
    with closing(sqlite3.connect(catalog)) as db, db:
        db.execute("UPDATE products SET ozon_id='source-sku' WHERE id=19")
        db.execute("INSERT INTO candidate_discards VALUES ('discarded-run', 'source-sku')")
        db.execute("INSERT INTO events(product_id, from_state, to_state, created_at) "
                   "VALUES (20, 'approved', 'listed', '2026')")
        db.execute('CREATE TABLE listing_batches (items_json TEXT, results_json TEXT)')
        db.execute('INSERT INTO listing_batches VALUES (?, ?)', (
            json.dumps([{'pid': 18, 'offer_id': waiting, 'offer_shop': SHOP}]),
            json.dumps({'18': {'stage': 'uncertain'}})))

    before = {f: f.read_bytes() for f in ledger.parent.iterdir()}
    manifest = tmp_path / 'export.json'
    main(export_args(source, manifest))
    assert {f: f.read_bytes() for f in ledger.parent.iterdir()} == before
    digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
    assert digest in capsys.readouterr().out
    payload = json.loads(manifest.read_bytes())
    assert [entry['offer_id'] for entry in payload['offers']] == [FIRST, 'OZP1-000000000017']
    assert len({entry['origin_key'] for entry in payload['offers']}) == 2
    assert set(payload) == {'format', 'shop', 'offers'}

    store = OfferStore(tmp_path / 'service' / 'shared.sqlite3')
    store.initialize()
    store.activate(SHOP, 'OZP2-')
    transfer = store.path.parent / 'received.json'
    shutil.copyfile(manifest, transfer)
    shutil.rmtree(ledger.parent)
    args = ['import', '--shop', SHOP, '--db', str(store.path), '--guard', str(store.guard_path),
            '--manifest', str(transfer), '--sha256', digest]
    main(args)
    assert '新增 2' in capsys.readouterr().out
    main(args)
    assert '新增 0' in capsys.readouterr().out
    assert [(row['offer_id'], row['origin_key']) for row in store.list_records(SHOP)] == [
        (entry['offer_id'], entry['origin_key']) for entry in payload['offers']]
    transfer.write_bytes(transfer.read_bytes().replace(b'000000000017', b'000000000019'))
    with pytest.raises(SystemExit):
        main(args)
    assert len(store.list_records(SHOP)) == 2


@pytest.mark.parametrize('attempt', [None, 'unverified-past-attempt'])
def test_unattested_old_reservation_is_frozen_until_verified_import(source, tmp_path, attempt):
    from shared_offer_legacy_import import main
    from shared_offer_legacy_key import legacy_draft_id

    _, catalog = source
    assert add_product(catalog, 1) == FIRST
    store = OfferStore(tmp_path / 'shared.sqlite3')
    store.initialize()
    store.activate(SHOP, 'OZP2-')
    draft = legacy_draft_id(SHOP, FIRST)
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute('ALTER TABLE records DROP COLUMN origin_key')
        db.execute('INSERT INTO records (shop,draft_id,offer_id,state,attempt_id) VALUES (?,?,?,?,?)',
                   (SHOP, draft, FIRST, 'uncertain' if attempt else 'reserved', attempt))
    with pytest.raises(OfferStoreError, match='归属'):
        store.claim(SHOP, draft, 'old-client')
    manifest = tmp_path / 'proof.json'
    main(export_args(source, manifest))
    digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
    main(['import', '--shop', SHOP, '--db', str(store.path), '--guard', str(store.guard_path),
          '--manifest', str(manifest), '--sha256', digest])
    [entry] = json.loads(manifest.read_bytes())['offers']
    if attempt:
        assert store.get(SHOP, draft)['attempt_id'] == attempt
        assert 'origin_key' not in store.get(SHOP, draft)
        with pytest.raises(OfferStoreError, match='归属'):
            store.claim(SHOP, draft, 'verified', origin_key=entry['origin_key'])
    else:
        with pytest.raises(OfferStoreError, match='身份冲突'):
            store.import_legacy_reservations(SHOP, [{**entry, 'origin_key': 'c' * 64}])
        assert store.claim(SHOP, draft, 'verified', origin_key=entry['origin_key'])['acquired']


@pytest.mark.parametrize('damage', ['guard', 'binding', 'missing_binding', 'old_ledger', 'moved_catalog',
                                    'moved_ledger', 'other_shop'])
def test_missing_or_stale_authority_never_exports(source, tmp_path, damage):
    from shared_offer_legacy_import import main

    ledger, catalog = source
    add_product(catalog, 1)
    manifest = tmp_path / 'manifest.json'
    args = export_args(source, manifest)
    if damage == 'guard':
        Path(f'{ledger}.guard').write_bytes(b'old')
    elif damage == 'binding':
        Path(f'{catalog}.offer-ledger').write_bytes(b'other ledger')
    elif damage == 'missing_binding':
        Path(f'{catalog}.offer-ledger').unlink()
    elif damage == 'old_ledger':
        previous = ledger.read_bytes()
        with old._transaction(ledger) as (db, _):
            db.execute('UPDATE allocations SET submit_attempt=1, submitted_at=? WHERE serial=1',
                       (history.SUBMITTED_AT,))
        ledger.write_bytes(previous)
    elif damage in ('moved_ledger', 'moved_catalog'):
        path = ledger if damage == 'moved_ledger' else catalog
        suffix = '.guard' if path == ledger else '.offer-ledger'
        moved = path.with_name('restored.sqlite3')
        shutil.copyfile(path, moved)
        shutil.copyfile(f'{path}{suffix}', f'{moved}{suffix}')
        args[args.index(str(path))] = str(moved)
    else:
        args[2] = '789'
    with pytest.raises(SystemExit):
        main(args)
    assert not manifest.exists()
