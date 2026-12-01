"""共享发号端。SQLite 的跨库事务同时提交账本与独立保护记录。"""
import json
import os
import re
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

from offer_ledger import _sync_directory
from shared_offer_legacy_key import LEGACY_NAMESPACE, legacy_draft_id


class OfferStoreError(ValueError):
    """共享发号服务无法安全完成本次请求。"""


@contextmanager
def _storage_errors():
    try:
        yield
    except (sqlite3.Error, OSError, OverflowError, UnicodeError) as exc:
        raise OfferStoreError('共享账本无法安全访问，请核对部署路径、保护记录与恢复状态') from exc


def _new_file(path):
    missing = []
    for parent in path.parents:
        if parent.is_dir():
            break
        missing.append(parent)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    for parent in reversed(missing):
        _sync_directory(parent.parent)
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    _sync_directory(path.parent)


def _key(value):
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise OfferStoreError('店铺、草稿和尝试标识必须是有效字符串')
    return value


def _uri(path, mode):
    return f'{path.as_uri()}?mode={mode}'


def _sidecars(path):
    return tuple(Path(f'{path}{suffix}') for suffix in ('-journal', '-wal', '-shm'))


def _record_dict(row):
    record = dict(row)
    if record.get('origin_key') is None:
        record.pop('origin_key', None)
    if record['detail'] is not None:
        record['detail'] = json.loads(record['detail'])
    return record


class OfferStore:
    def __init__(self, db_path, guard_path=None):
        self.path = Path(db_path).resolve()
        self.guard_path = Path(guard_path or f'{self.path}.guard').resolve()
        if (self.path == self.guard_path or self.path in _sidecars(self.guard_path)
                or self.guard_path in _sidecars(self.path)):
            raise OfferStoreError('保护记录必须使用独立路径')

    @contextmanager
    def _guard(self):
        # 始终先锁独立保护库，恢复和普通请求都遵守同一加锁顺序。
        with _storage_errors(), closing(sqlite3.connect(
            _uri(self.guard_path, 'rw'), uri=True, isolation_level=None,
        )) as db, db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys = ON')
            db.execute('PRAGMA synchronous = EXTRA')
            if db.execute('PRAGMA journal_mode').fetchone()[0] != 'delete':
                raise OfferStoreError('共享账本保护记录需要回滚日志模式')
            db.execute('BEGIN IMMEDIATE')
            yield db

    def _attach(self, db):
        db.execute('ATTACH DATABASE ? AS ledger', (_uri(self.path, 'rw'),))
        if db.execute('PRAGMA ledger.journal_mode').fetchone()[0] != 'delete':
            raise OfferStoreError('共享账本需要回滚日志模式')

    def initialize(self):
        """仅用于全新部署；任一文件已存在都不允许重建。"""
        with _storage_errors():
            for ledger in (self.path, self.guard_path):
                if any(os.path.lexists(file) for file in (ledger, *_sidecars(ledger))):
                    raise OfferStoreError('共享账本、保护记录或事务日志已存在，无法重新初始化')
            _new_file(self.guard_path)
            _new_file(self.path)
            with self._guard() as db:
                self._attach(db)
                db.execute('CREATE TABLE main.guard (db_path TEXT, guard_path TEXT, '
                           'generation INTEGER NOT NULL, revision TEXT NOT NULL)')
                db.execute('CREATE TABLE ledger.version (generation INTEGER NOT NULL, revision TEXT NOT NULL)')
                db.execute('''CREATE TABLE ledger.shops (
                    shop TEXT PRIMARY KEY NOT NULL, prefix TEXT NOT NULL,
                    last_serial INTEGER NOT NULL DEFAULT 0 CHECK(last_serial BETWEEN 0 AND 999999999999)
                )''')
                db.execute('''CREATE TABLE ledger.records (
                    shop TEXT NOT NULL REFERENCES shops(shop), draft_id TEXT PRIMARY KEY NOT NULL,
                    offer_id TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'reserved', attempt_id TEXT,
                    task_id INTEGER, product_id INTEGER, detail TEXT, origin_key TEXT, UNIQUE(shop, offer_id)
                )''')
                db.execute('''CREATE TABLE ledger.rejections (
                    draft_id TEXT REFERENCES records(draft_id), attempt_id TEXT NOT NULL,
                    task_id INTEGER, detail TEXT NOT NULL, PRIMARY KEY(draft_id, attempt_id), UNIQUE(draft_id, task_id)
                )''')
                revision = uuid4().hex
                db.execute('INSERT INTO main.guard VALUES (?, ?, 0, ?)', (str(self.path), str(self.guard_path), revision))
                db.execute('INSERT INTO ledger.version VALUES (0, ?)', (revision,))

    def _guard_revision(self, db):
        row = db.execute('SELECT db_path, guard_path, generation, revision FROM main.guard').fetchone()
        if row is None or row['db_path'] != str(self.path) or row['guard_path'] != str(self.guard_path):
            raise OfferStoreError('共享账本的部署路径与保护记录不符')
        return row['generation'], row['revision']

    @contextmanager
    def _transaction(self):
        with self._guard() as db:
            revision = self._guard_revision(db)
            self._attach(db)
            row = db.execute('SELECT generation, revision FROM ledger.version').fetchone()
            if row is None or tuple(row) != revision:
                raise OfferStoreError('共享账本与独立保护记录不一致，已暂停发号')
            yield db
            if db.total_changes:
                next_revision = (revision[0] + 1, uuid4().hex)
                db.execute('UPDATE ledger.version SET generation = ?, revision = ?', next_revision)
                db.execute('UPDATE main.guard SET generation = ?, revision = ?', next_revision)

    def check(self):
        """启动检查。只打开已显式初始化且保护记录吻合的账本。"""
        with self._transaction():
            pass

    def shop_prefix(self, shop):
        with self._transaction() as db:
            row = db.execute('SELECT prefix FROM ledger.shops WHERE shop = ?', (_key(shop),)).fetchone()
            return row['prefix'] if row else None

    def activate(self, shop, prefix):
        _key(shop)
        if not isinstance(prefix, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,37}', prefix):
            raise OfferStoreError('无效的共享货号前缀')
        if any(prefix.lower().startswith(old) or old.startswith(prefix.lower()) for old in ('ozp1-', 'ozp-')):
            raise OfferStoreError('共享货号前缀与旧货号重叠')
        with self._transaction() as db:
            row = db.execute('SELECT prefix FROM ledger.shops WHERE shop = ?', (shop,)).fetchone()
            if row is None:
                db.execute('INSERT INTO ledger.shops (shop, prefix) VALUES (?, ?)', (shop, prefix))
            elif row['prefix'] != prefix:
                raise OfferStoreError('店铺已经登记了其他货号前缀')

    def reserve(self, shop, draft_id):
        _key(shop)
        _key(draft_id)
        if draft_id.startswith(LEGACY_NAMESPACE):
            raise OfferStoreError('旧预留只能由发布方核验导入')
        with self._transaction() as db:
            existing = db.execute('SELECT * FROM ledger.records WHERE draft_id = ?', (draft_id,)).fetchone()
            if existing:
                if existing['shop'] != shop:
                    raise OfferStoreError('本店无法使用此草稿')
                return _record_dict(existing)
            owner = db.execute('SELECT prefix, last_serial FROM ledger.shops WHERE shop = ?', (shop,)).fetchone()
            if owner is None:
                raise OfferStoreError('店铺尚未登记共享前缀')
            serial = owner['last_serial'] + 1
            offer_id = f"{owner['prefix']}{serial:012d}"
            db.execute('UPDATE ledger.shops SET last_serial = ? WHERE shop = ?', (serial, shop))
            db.execute('INSERT INTO ledger.records (shop, draft_id, offer_id) VALUES (?, ?, ?)',
                       (shop, draft_id, offer_id))
            return self._get(db, shop, draft_id)

    def import_legacy_reservations(self, shop, offers):
        """运维导入已核验的原号。返回本次新增数，重放保留现有提交状态。"""
        _key(shop)
        with self._transaction() as db:
            if not db.execute('SELECT 1 FROM ledger.shops WHERE shop = ?', (shop,)).fetchone():
                raise OfferStoreError('店铺尚未登记共享前缀')
            if 'origin_key' not in {row['name'] for row in db.execute('PRAGMA ledger.table_info(records)')}:
                db.execute('ALTER TABLE ledger.records ADD COLUMN origin_key TEXT')
            added = 0
            for entry in offers:
                if (not isinstance(entry, dict) or set(entry) != {'offer_id', 'origin_key'}
                        or not isinstance(entry['origin_key'], str) or not re.fullmatch(r'[0-9a-f]{64}', entry['origin_key'])):
                    raise OfferStoreError('旧货号清单缺少经核验的原商品身份')
                offer, origin = entry['offer_id'], entry['origin_key']
                try:
                    draft = legacy_draft_id(shop, offer)
                except ValueError as exc:
                    raise OfferStoreError(str(exc)) from exc
                existing = db.execute('SELECT shop, offer_id, origin_key, state, attempt_id FROM ledger.records '
                                      'WHERE draft_id = ?', (draft,)).fetchone()
                if existing is not None:
                    if (existing['shop'] != shop or existing['offer_id'] != offer
                            or existing['origin_key'] not in (None, origin)):
                        raise OfferStoreError('旧货号的原商品身份冲突，已取消导入')
                    if existing['origin_key'] is None and existing['state'] == 'reserved' and existing['attempt_id'] is None:
                        db.execute('UPDATE ledger.records SET origin_key = ? WHERE draft_id = ?', (origin, draft))
                    continue
                db.execute('INSERT INTO ledger.records (shop, draft_id, offer_id, origin_key) VALUES (?, ?, ?, ?)',
                           (shop, draft, offer, origin))
                added += 1
            return added

    @staticmethod
    def _get(db, shop, draft_id):
        row = db.execute('SELECT * FROM ledger.records WHERE shop = ? AND draft_id = ?',
                         (_key(shop), _key(draft_id))).fetchone()
        if row is None:
            raise OfferStoreError('本店无此发号记录')
        return _record_dict(row)

    @staticmethod
    def _check_origin(row, origin_key):
        if row['draft_id'].startswith(LEGACY_NAMESPACE) and (not origin_key or row.get('origin_key') != origin_key):
            raise OfferStoreError('旧货号归属尚未核实，请发布方核对原商品和交接清单')

    def get(self, shop, draft_id, *, origin_key=None):
        with self._transaction() as db:
            row = self._get(db, shop, draft_id)
            if origin_key is not None:
                self._check_origin(row, origin_key)
            return row

    def list_records(self, shop):
        with self._transaction() as db:
            return [_record_dict(row) for row in db.execute(
                'SELECT * FROM ledger.records WHERE shop = ? ORDER BY offer_id', (_key(shop),))]

    def claim(self, shop, draft_id, attempt_id, expected_failed_attempt_id=None, *,
              expected_failed_record=None, origin_key=None):
        _key(attempt_id)
        if expected_failed_attempt_id is not None:
            _key(expected_failed_attempt_id)
        with self._transaction() as db:
            row = self._get(db, shop, draft_id)
            self._check_origin(row, origin_key)
            if expected_failed_record is not None and row != expected_failed_record:
                return {**row, 'acquired': False}
            if row['state'] == 'failed' and expected_failed_attempt_id == row['attempt_id']:
                used = db.execute('SELECT 1 FROM ledger.rejections WHERE draft_id = ? AND attempt_id = ?',
                                  (draft_id, attempt_id)).fetchone()
                if attempt_id == row['attempt_id'] or used:
                    return {**row, 'acquired': False}
                db.execute('INSERT INTO ledger.rejections (draft_id, attempt_id, task_id, detail) '
                           'SELECT draft_id, attempt_id, task_id, detail FROM ledger.records WHERE draft_id = ?',
                           (draft_id,))
            elif row['state'] != 'reserved' or expected_failed_attempt_id is not None:
                return {**row, 'acquired': False}
            db.execute("UPDATE ledger.records SET state = 'submitting', attempt_id = ?, "
                       'task_id = NULL, product_id = NULL, detail = NULL '
                       'WHERE shop = ? AND draft_id = ? AND state = ? AND attempt_id IS ?',
                       (attempt_id, shop, draft_id, row['state'], expected_failed_attempt_id))
            return {**self._get(db, shop, draft_id), 'acquired': True}

    def record(self, shop, draft_id, attempt_id, state, task_id=None, product_id=None, detail=None):
        _key(attempt_id)
        if state not in ('uncertain', 'submitted', 'imported', 'failed'):
            raise OfferStoreError('无效的回执状态')
        for value in (task_id, product_id):
            if value is not None and (type(value) is not int or value <= 0):
                raise OfferStoreError('无效的平台任务号或商品 ID')
        if task_id is None and (state != 'uncertain' or product_id is not None):
            raise OfferStoreError('缺少原提交任务号')
        if state == 'imported' and product_id is None:
            raise OfferStoreError('导入成功回执缺少有效本店商品 ID')
        with self._transaction() as db:
            row = self._get(db, shop, draft_id)
            if row['attempt_id'] != attempt_id:
                raise OfferStoreError('回执与原提交尝试不匹配')
            if row['task_id'] is not None and row['task_id'] != task_id:
                raise OfferStoreError('回执与原提交任务号不匹配')
            if row['product_id'] is not None and product_id not in (None, row['product_id']):
                raise OfferStoreError('回执与原商品 ID 不匹配')
            old_detail = row['detail'] if isinstance(row['detail'], dict) else {}
            if isinstance(detail, dict) and detail.get('receipt_conflict') and (
                    row['state'] != 'failed' or old_detail.get('platform_verified') is not True):
                return row
            if state == 'failed' and (row['product_id'] is not None or product_id is not None or
                                      not isinstance(detail, dict) or detail.get('confirmed_rejection') is not True):
                raise OfferStoreError('只有明确拒收且未创建商品才可记录为失败')
            if state == 'failed' and old_detail.get('receipt_conflict') is True:
                return row
            if state in ('failed', 'imported') and row['task_id'] is None:
                raise OfferStoreError('请先登记原提交返回的任务号，再核对导入回执')
            if task_id is not None and row['task_id'] is None and db.execute(
                'SELECT 1 FROM ledger.rejections WHERE draft_id = ? AND task_id = ?', (draft_id, task_id)
            ).fetchone():
                raise OfferStoreError('任务号属于其他提交尝试')
            verified = isinstance(detail, dict) and detail.get('platform_verified') is True
            verified_now = verified and not old_detail.get('platform_verified')
            conflicting_failure = row['state'] == 'failed' and (
                state == 'uncertain' and (product_id is not None or verified and detail.get('receipt_conflict'))
                or state == 'imported' and verified)
            updated = {**row, 'state': state, 'task_id': task_id,
                       'product_id': product_id if product_id is not None else row['product_id'],
                       'detail': detail if detail is not None or conflicting_failure else row['detail']}
            if updated == row:
                return row
            if row['state'] in ('imported', 'failed') and not (conflicting_failure or verified_now):
                raise OfferStoreError('已有确认结果，无法覆盖')
            try:
                evidence = json.dumps(updated['detail'], ensure_ascii=False, allow_nan=False)
            except (TypeError, ValueError, RecursionError) as exc:
                raise OfferStoreError('回执详情必须是 JSON 数据') from exc
            db.execute('UPDATE ledger.records SET state = ?, task_id = ?, product_id = ?, detail = ? '
                       'WHERE shop = ? AND draft_id = ?', (state, task_id, updated['product_id'], evidence,
                                                          shop, draft_id))
            return updated

    def _snapshot_path(self, path):
        snapshot = Path(path).resolve()
        for live in (self.path, self.guard_path):
            if snapshot == live or (snapshot.exists() and live.exists() and snapshot.samefile(live)):
                raise OfferStoreError('备份不能与在线账本或保护记录共用文件')
            if snapshot in _sidecars(live) or live in _sidecars(snapshot):
                raise OfferStoreError('备份不能使用数据库日志路径')
        return snapshot

    @staticmethod
    def _copy(source, destination, revision, *, create):
        with closing(sqlite3.connect(_uri(source, 'ro'), uri=True)) as src, src:
            src.execute('BEGIN')
            row = src.execute('SELECT generation, revision FROM version').fetchone()
            if row != revision:
                raise OfferStoreError('备份版本与独立保护记录不符，已停止恢复')
            if src.execute('PRAGMA integrity_check').fetchall() != [('ok',)] or src.execute(
                'PRAGMA foreign_key_check'
            ).fetchone():
                raise OfferStoreError('共享账本快照无法通过完整性检查')
            if create:
                _new_file(destination)
            # SQLite 自身的备份事务可在中断时回滚，在校验过的同一读快照上完成复制。
            with closing(sqlite3.connect(_uri(destination, 'rw'), uri=True)) as dest:
                dest.execute('PRAGMA synchronous = EXTRA')
                src.backup(dest)
            _sync_directory(destination.parent)

    def backup(self, destination):
        """创建新的 SQLite 快照。独立保护记录须留存在原部署。"""
        with self._transaction() as db:
            snapshot = self._snapshot_path(destination)
            self._copy(self.path, snapshot, self._guard_revision(db), create=True)

    def _check_live_generation(self, revision):
        if not self.path.exists() or self.path.stat().st_size == 0:
            return
        try:
            with closing(sqlite3.connect(_uri(self.path, 'rw'), uri=True)) as live:
                row = live.execute('SELECT generation, revision FROM version').fetchone()
        except sqlite3.DatabaseError as exc:
            # 主库已损坏时，仍可使用完好的独立保护记录恢复其匹配快照。
            if exc.sqlite_errorcode & 0xff in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
                return
            raise
        if row and row != revision and row[0] >= revision[0]:
            raise OfferStoreError('在线账本存在保护记录未能证明的较新提交，已停止恢复')

    def restore(self, snapshot):
        """在原保护记录锁内，恢复能证明与最新提交一致的备份。"""
        with self._guard() as db:
            source = self._snapshot_path(snapshot)
            revision = self._guard_revision(db)
            self._check_live_generation(revision)
            if any(os.path.lexists(path) for path in _sidecars(self.path)):
                # 让 SQLite 自行回放热日志；不能把当前日志附到另一个 inode 上。
                self._copy(source, self.path, revision, create=not self.path.exists())
                return
            temporary = self.path.with_name(f'.{self.path.name}.{uuid4().hex}.restore')
            try:
                self._copy(source, temporary, revision, create=True)
                os.replace(temporary, self.path)
                _sync_directory(self.path.parent)
            finally:
                temporary.unlink(missing_ok=True)
