"""独立的 Ozon 货号账本。保护锚与 SQLite 账本需分别保留。"""

import json
import os
import sqlite3
import tempfile
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

_PREFIX = "OZP1-"
_MAX_SERIAL = 999999999999
_PAGE_SIZE = 1000
_ALREADY_INITIALIZED = "货号账本或保护锚已存在，无法初始化"
_SCAN_INCOMPLETE = "Ozon 店铺商品列表分页未能完整核对，无法启用货号账本"

_SCHEMA = f"""
CREATE TABLE ledger_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    uuid TEXT NOT NULL,
    ledger_path TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision >= 0)
);
CREATE TABLE registrations (
    catalog_path TEXT NOT NULL,
    shop TEXT NOT NULL,
    registered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (catalog_path, shop)
);
CREATE TABLE allocations (
    serial INTEGER PRIMARY KEY CHECK (serial BETWEEN 1 AND {_MAX_SERIAL}),
    offer_id TEXT NOT NULL UNIQUE CHECK (offer_id = printf('{_PREFIX}%012d', serial)),
    catalog_path TEXT NOT NULL,
    shop TEXT NOT NULL,
    pid INTEGER NOT NULL CHECK (pid > 0),
    allocated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    submit_attempt INTEGER NOT NULL DEFAULT 0
        CHECK (typeof(submit_attempt) = 'integer' AND submit_attempt >= 0),
    submitted_at TEXT,
    retired_at TEXT,
    CHECK ((submit_attempt = 0) = (submitted_at IS NULL)),
    CHECK (retired_at IS NULL OR submit_attempt = 0),
    FOREIGN KEY (catalog_path, shop) REFERENCES registrations (catalog_path, shop)
);
"""


class LedgerUnavailable(ValueError):
    """可以直接显示给用户的货号账本错误。"""


def path() -> Path:
    """返回权威账本的规范路径。"""
    override = os.environ.get("OZON_OFFER_LEDGER")
    if override == "":
        raise LedgerUnavailable("货号账本路径不能为空")
    try:
        configured = Path(override).expanduser() if override is not None else (
            Path.home() / ".ozon-pipeline" / "offer-ledger.sqlite3"
        )
        return configured.resolve()
    except (OSError, RuntimeError, ValueError):
        raise LedgerUnavailable("无法解析货号账本路径") from None


def _guard_path(ledger: Path) -> Path:
    return ledger.parent / f"{ledger.name}.guard"


def _catalog_key(catalog: Path, shop: str, ledger: Path) -> str:
    if not isinstance(shop, str) or not shop.strip():
        raise LedgerUnavailable("请先指定目标店铺")
    try:
        actual = Path(catalog).resolve()
    except (OSError, RuntimeError, TypeError, ValueError):
        raise LedgerUnavailable("无法解析商品库路径") from None
    if actual in (ledger, _guard_path(ledger)):
        raise LedgerUnavailable("商品库与货号账本需要独立存放")
    return str(actual)


def _catalog_binding(key: str) -> Path:
    return Path(f"{key}.offer-ledger")


def _verify_binding(db: sqlite3.Connection, key: str, *, remember: bool = False) -> None:
    binding = _catalog_binding(key)
    if not remember and not os.path.lexists(binding):
        return
    ledger_id = db.execute("SELECT uuid FROM ledger_state WHERE id = 1").fetchone()[0]
    expected = f"{ledger_id}\n{key}\n".encode("utf-8")
    if remember:
        binding.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(binding, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, "wb") as stream:
                stream.write(expected)
                stream.flush()
                os.fsync(stream.fileno())
            _sync_directory(binding.parent)
            return
    if binding.is_symlink() or not binding.is_file():
        raise LedgerUnavailable("货号账本绑定记录无效，请恢复原账本和商品库")
    with binding.open("rb") as stream:
        if stream.read(len(expected) + 1) != expected:
            raise LedgerUnavailable("商品库曾绑定其他货号账本或路径，请恢复原账本和商品库")


def _has_offer_history(key: str) -> bool:
    catalog = Path(key)
    if not os.path.lexists(catalog):
        return False
    try:
        with closing(sqlite3.connect(f"{catalog.as_uri()}?mode=ro", uri=True)) as db:
            columns = {row[1] for row in db.execute("PRAGMA table_info(products)")}
            # Covers formal offers and JSON snapshots of reserved or retired numbers.
            return any(db.execute(f"SELECT 1 FROM products WHERE instr({column}, ?) > 0 LIMIT 1", (prefix,)).fetchone()
                       for column, prefix in (("offer_id", _PREFIX), ("metrics_json", f'"{_PREFIX}')) if column in columns)
    except (OSError, sqlite3.Error):
        raise LedgerUnavailable("无法核对本地货号记录，已暂停启用货号账本") from None


def _require_new(ledger: Path) -> None:
    if os.path.lexists(ledger) or os.path.lexists(_guard_path(ledger)):
        raise LedgerUnavailable(_ALREADY_INITIALIZED)


def _sync_directory(directory: Path) -> None:
    if os.name == 'nt':
        return  # Windows 使用 MoveFileExW 的 WRITE_THROUGH 落盘保护锚。
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _create_database(ledger: Path) -> None:
    _require_new(ledger)
    missing = []
    for parent in ledger.parents:
        if parent.is_dir():
            break
        missing.append(parent)
    ledger.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    for parent in missing:
        _sync_directory(parent.parent)
    try:
        fd = os.open(ledger, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise LedgerUnavailable(_ALREADY_INITIALIZED) from None
    os.close(fd)


def _anchor(db: sqlite3.Connection, ledger: Path) -> tuple[int, bytes]:
    row = db.execute("""
        SELECT uuid, ledger_path, revision,
               (SELECT COALESCE(MAX(serial), 0) FROM allocations)
        FROM ledger_state WHERE id = 1
    """).fetchone()
    if row is None or row[1] != str(ledger) or not isinstance(row[0], str):
        raise LedgerUnavailable("货号账本身份或路径不匹配")
    uuid, ledger_path, revision, high_water = row
    contents = {"uuid": uuid, "path": ledger_path, "high_water": high_water, "revision": revision}
    return high_water, (json.dumps(contents) + "\n").encode("ascii")


def _write_guard(guard: Path, contents: bytes) -> None:
    fd, temporary = tempfile.mkstemp(dir=guard.parent, prefix=".offer-ledger-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())
        if os.name == 'nt':
            from ctypes import WinDLL, WinError

            move_file = WinDLL('kernel32', use_last_error=True).MoveFileExW
            replace_existing, write_through = 1, 8
            if not move_file(temporary, str(guard), replace_existing | write_through):
                raise WinError()
        else:
            os.replace(temporary, guard)
    finally:
        Path(temporary).unlink(missing_ok=True)
    _sync_directory(guard.parent)


@contextmanager
def _transaction(ledger: Path, *, initialize: bool = False) -> Iterator[tuple[sqlite3.Connection, int]]:
    guard = _guard_path(ledger)
    try:
        if initialize:
            _create_database(ledger)
        if not ledger.is_file():
            raise LedgerUnavailable("货号账本缺失，请核对部署配置和恢复状态")
        with closing(sqlite3.connect(f"{ledger.as_uri()}?mode=rw", uri=True, isolation_level=None)) as db, db:
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("PRAGMA synchronous = EXTRA")
            # 写保护锚前取得提交所需的锁，避免读锁在锚落盘后阻止 SQLite 提交。
            if initialize:
                db.executescript("BEGIN EXCLUSIVE;\n" + _SCHEMA)
                db.execute("INSERT INTO ledger_state VALUES (1, ?, ?, 0)", (uuid4().hex, str(ledger)))
                high_water = 0
            else:
                db.execute("BEGIN EXCLUSIVE")
                high_water, expected = _anchor(db, ledger)
                if guard.is_symlink() or not guard.is_file():
                    raise LedgerUnavailable("货号账本保护锚缺失或无效，已暂停使用")
                with guard.open("rb") as stream:
                    if stream.read(len(expected) + 1) != expected:
                        raise LedgerUnavailable("货号账本与保护锚不一致，已暂停使用")
            yield db, high_water
            if db.total_changes:
                db.execute("UPDATE ledger_state SET revision = revision + 1 WHERE id = 1")
                # 账本回滚到旧快照时，即使流水相同也能查出作废等状态变更。
                _, contents = _anchor(db, ledger)
                _write_guard(guard, contents)
    except (OSError, sqlite3.Error, OverflowError, UnicodeError):
        raise LedgerUnavailable("货号账本无法安全访问，请核对部署配置和恢复状态") from None


def _scan(db: sqlite3.Connection | None, shop: str, list_products: Callable[[dict], dict]) -> None:
    for visibility in ("ALL", "ARCHIVED"):
        last_id = ""
        cursors: set[str] = set()
        offers: set[str] = set()
        total = None
        while True:
            request = {"filter": {"visibility": visibility}, "last_id": last_id, "limit": _PAGE_SIZE}
            try:
                response = list_products(request)
            except Exception:
                raise LedgerUnavailable("Ozon 店铺商品列表查询失败，无法启用货号账本") from None
            result = response.get("result") if isinstance(response, dict) else None
            if not isinstance(result, dict):
                raise LedgerUnavailable(_SCAN_INCOMPLETE)
            page = result.get('items')
            cursor = result.get('last_id', '')
            count = result.get('total_items', result.get('total'))
            if (not isinstance(page, list) or not isinstance(cursor, str) or type(count) is not int
                    or (total is not None and count != total) or len(page) > _PAGE_SIZE
                    or len(offers) + len(page) > count):
                raise LedgerUnavailable(_SCAN_INCOMPLETE)
            total = count
            for item in page:
                offer = item.get("offer_id") if isinstance(item, dict) else None
                if not isinstance(offer, str) or not offer or offer in offers:
                    raise LedgerUnavailable(_SCAN_INCOMPLETE)
                offers.add(offer)
                if offer.strip().upper().startswith(_PREFIX) and (db is None or db.execute(
                    "SELECT 1 FROM allocations WHERE offer_id = ? AND shop = ?", (offer, shop)
                ).fetchone() is None):
                    raise LedgerUnavailable("店铺存在货号账本未分配给本店的 OZP1- 货号，无法启用")
            if len(offers) == total:
                break
            if not page or not cursor or cursor in cursors:
                raise LedgerUnavailable(_SCAN_INCOMPLETE)
            cursors.add(cursor)
            last_id = cursor


def activate(catalog: Path, shop: str, list_products: Callable[[dict], dict], *, initialize: bool | None = False) -> None:
    """盘点并登记。`initialize=None` 用于桌面配置，首次启用后记住账本身份。"""
    ledger = path()
    key = _catalog_key(catalog, shop, ledger)
    automatic = initialize is None
    binding_exists = os.path.lexists(_catalog_binding(key))
    if automatic:
        # An explicit path denotes an existing deployment, including when its disk is offline.
        initialize = ("OZON_OFFER_LEDGER" not in os.environ
                      and not os.path.lexists(ledger) and not os.path.lexists(_guard_path(ledger)))
    if initialize:
        _require_new(ledger)
        if binding_exists or _has_offer_history(key):
            raise LedgerUnavailable("本地有货号账本使用记录，请恢复原账本和保护锚")
        _scan(None, shop, list_products)
    with _transaction(ledger, initialize=initialize) as (db, _):
        _verify_binding(db, key)
        registered = {row[0] for row in db.execute("SELECT shop FROM registrations WHERE catalog_path = ?", (key,))}
        if not automatic or shop not in registered:
            if not initialize:
                if automatic and not registered and (binding_exists or _has_offer_history(key)):
                    raise LedgerUnavailable("当前商品库含历史货号，请恢复原账本登记后再启用")
                _scan(db, shop, list_products)
            db.execute("""
                INSERT INTO registrations (catalog_path, shop) VALUES (?, ?)
                ON CONFLICT (catalog_path, shop) DO NOTHING
            """, (key, shop))
        if automatic and not binding_exists:
            _verify_binding(db, key, remember=True)


@contextmanager
def _authorized(catalog: Path, shop: str, pid: int) -> Iterator[tuple[sqlite3.Connection, str, int]]:
    if type(pid) is not int or pid <= 0:
        raise LedgerUnavailable("商品编号无效")
    ledger = path()
    key = _catalog_key(catalog, shop, ledger)
    with _transaction(ledger) as (db, high_water):
        _verify_binding(db, key)
        if db.execute("SELECT 1 FROM registrations WHERE catalog_path = ? AND shop = ?", (key, shop)).fetchone() is None:
            raise LedgerUnavailable("当前商品库和店铺尚未启用货号账本")
        yield db, key, high_water


def reserve(catalog: Path, shop: str, pid: int) -> str:
    """为已授权商品永久占用下一流水。"""
    with _authorized(catalog, shop, pid) as (db, key, high_water):
        serial = high_water + 1
        if serial > _MAX_SERIAL:
            raise LedgerUnavailable("OZP1- 货号已全部分配，已停止发号")
        offer_id = f"{_PREFIX}{serial:012d}"
        db.execute("INSERT INTO allocations (serial, offer_id, catalog_path, shop, pid) VALUES (?, ?, ?, ?, ?)",
                   (serial, offer_id, key, shop, pid))
    return offer_id


def _owned(db: sqlite3.Connection, key: str, shop: str, pid: int, offer_id: str) -> tuple[int, str | None, int]:
    if not isinstance(offer_id, str):
        raise LedgerUnavailable("货号格式无效")
    row = db.execute("""
        SELECT serial, retired_at, submit_attempt FROM allocations
        WHERE offer_id = ? AND catalog_path = ? AND shop = ? AND pid = ?
    """, (offer_id, key, shop, pid)).fetchone()
    if row is None:
        raise LedgerUnavailable("该货号未分配给当前商品和店铺")
    return row


def verify(catalog: Path, shop: str, pid: int, offer_id: str) -> int:
    """核验货号的归属及有效性，返回当前提交序号。"""
    with _authorized(catalog, shop, pid) as (db, key, _):
        _, retired_at, attempt = _owned(db, key, shop, pid, offer_id)
        if retired_at is not None:
            raise LedgerUnavailable("该货号已作废")
        return attempt


def mark_submitting(catalog: Path, shop: str, pid: int, offer_id: str, *, expected_attempt: int) -> int:
    """按预期序号记录本次提交并返回新的提交序号。"""
    if type(expected_attempt) is not int or expected_attempt < 0:
        raise LedgerUnavailable("货号提交序号无效")
    with _authorized(catalog, shop, pid) as (db, key, _):
        serial, retired_at, attempt = _owned(db, key, shop, pid, offer_id)
        if retired_at is not None:
            raise LedgerUnavailable("该货号已作废")
        if attempt != expected_attempt:
            raise LedgerUnavailable("该货号的提交记录已变更，请先对账")
        next_attempt = attempt + 1
        db.execute("UPDATE allocations SET submit_attempt = ?, submitted_at = CURRENT_TIMESTAMP WHERE serial = ?",
                   (next_attempt, serial))
    return next_attempt


def retire(catalog: Path, shop: str, pid: int, offer_id: str) -> None:
    """永久作废当前商品持有的货号。"""
    with _authorized(catalog, shop, pid) as (db, key, _):
        serial, retired_at, attempt = _owned(db, key, shop, pid, offer_id)
        if attempt:
            raise LedgerUnavailable("已标记提交的货号无法作废，请先对账")
        if retired_at is None:
            db.execute("UPDATE allocations SET retired_at = CURRENT_TIMESTAMP WHERE serial = ?", (serial,))
