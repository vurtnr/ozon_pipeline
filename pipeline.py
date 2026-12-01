#!/usr/bin/env python3
"""pipeline.db：选品→上架全流程状态机（SQLite，唯一事实源）。

状态流:
    discovered → scored → sourced → checked → profitable
             → imaging → review_pending → approved → listed
             → syncing → winning → videoing → video_pending → done
    任何阶段可 → dead（附 death_reason）

用法:
    python3 pipeline.py init                     # 建库
    python3 pipeline.py add <query> <ozon_id>    # 录候选
    python3 pipeline.py advance <id> <to_state> [note]
    python3 pipeline.py list [state]
    python3 pipeline.py kill <id> <reason>
"""
import json
import re
import sqlite3
import sys
from datetime import datetime
from runtime import ROOT

DB = ROOT / "data/pipeline.db"

# 合法状态流转（防手写状态出错）
TRANSITIONS = {
    "discovered": ["scored", "dead"],
    "scored": ["sourced", "dead"],
    "sourced": ["checked", "dead"],
    "checked": ["profitable", "dead"],
    "profitable": ["imaging", "dead"],
    "imaging": ["review_pending", "dead"],
    "review_pending": ["approved", "imaging", "dead"],  # 打回→imaging；毙品→dead
    "approved": ["listed", "dead"],
    "listed": ["syncing", "winning", "dead"],
    "syncing": ["winning", "dead"],
    "winning": ["videoing", "done", "dead"],
    "videoing": ["video_pending", "dead"],
    "video_pending": ["done", "videoing", "dead"],
    "done": [],
    "dead": [],
}

_CANDIDATE_DISCARDS = """CREATE TABLE IF NOT EXISTS candidate_discards (
    run_id TEXT NOT NULL,
    ozon_id TEXT NOT NULL,
    PRIMARY KEY(run_id, ozon_id)
);"""


SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    query TEXT NOT NULL,              -- 来源关键词
    ozon_id TEXT,                     -- Ozon 竞品/本店商品 ID
    source_1688_id TEXT,              -- 1688 货源商品 ID
    state TEXT NOT NULL DEFAULT 'discovered',
    death_reason TEXT,
    metrics_json TEXT DEFAULT '{}',   -- 各阶段指标快照（选品分/趋势/利润）
    prompt_version TEXT,              -- 生图/文案所用 prompt 版本（eval 追溯）
    created_at TEXT NOT NULL,
    offer_id TEXT,                     -- 成功导入后的本店商家货号
    offer_shop TEXT,                   -- 成功导入的 Ozon Client ID
    updated_at TEXT NOT NULL,
    UNIQUE(query, ozon_id)
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(id),
    from_state TEXT, to_state TEXT NOT NULL,
    note TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(id),
    kind TEXT NOT NULL,               -- image | video | category_mapping
    asset_path TEXT NOT NULL,
    decision TEXT,                    -- approve | regenerate | kill
    reason TEXT,                      -- 死因枚举（打回/毙品必填）
    decided_at TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS keywords (
    query TEXT PRIMARY KEY,           -- 俄语关键词
    query_cn TEXT,                    -- 中文（API 自带）
    category_seed TEXT,               -- 来源类目（categories-leaf 叶名）
    search_volume INTEGER,
    growth30d REAL,
    competing_products INTEGER,
    avg_price REAL,
    return_rate REAL,
    top_products TEXT DEFAULT '[]',   -- JSON: [{ozonId,sku,title,imageUrl}] top3
    consumed_at TEXT,                 -- 非空=已消费（一个词只上一次架）
    fetched_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS credit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    endpoint TEXT NOT NULL,
    credits INTEGER NOT NULL,         -- 估算值（Nexscope 不回传扣费明细）
    detail TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS harvested_seeds (
    seed TEXT PRIMARY KEY,            -- 已 harvest 的类目种子（轮换游标）
    harvested_at TEXT NOT NULL
);
"""
SCHEMA += _CANDIDATE_DISCARDS

# 审核死因枚举（打回/毙品必填，可统计，反哺阈值）
KILL_REASONS = ["图片质量", "商品形变", "功能虚构", "文案错误", "侵权风险", "利润不足", "其他"]


def conn() -> sqlite3.Connection:
    DB.parent.mkdir(exist_ok=True)
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c

def legacy_offer_id(pid: int, state: str, metrics: dict) -> str | None:
    record = metrics.get('listing') or {}
    if (metrics.get('ozon_product_id') or record.get('product_id') or record.get('task_id')
            or record.get('offer_conflict') or record.get('ever_submitted')
            or record.get('stage') in ('submitting', 'submitted', 'uncertain', 'imported')
            or state in ('listed', 'syncing', 'winning', 'videoing', 'video_pending', 'done')):
        return f'ozp-{pid}'
    return None


def _migrate_offer_indexes(c):
    # SQLite 不能删除列约束生成的自动索引。保留原表定义、行号及已用序列，仅移除旧的全局唯一约束。
    definition = c.execute("SELECT sql FROM sqlite_schema WHERE type='table' AND name='products'").fetchone()[0]
    revised, removed = re.subn(r'(\boffer_id\s+TEXT)\s+UNIQUE\b', r'\1', definition, flags=re.IGNORECASE)
    c.execute('DROP INDEX IF EXISTS products_offer_id')
    if removed:
        schema_objects = c.execute("SELECT sql FROM sqlite_schema WHERE tbl_name='products' "
                                   "AND type IN ('index','trigger') AND sql IS NOT NULL").fetchall()
        columns = ', '.join('"' + row['name'].replace('"', '""') + '"' for row in c.execute('PRAGMA table_info(products)'))
        sequence = c.execute("SELECT seq FROM sqlite_sequence WHERE name='products'").fetchone()
        c.execute(revised.replace('CREATE TABLE products', 'CREATE TABLE products_shop_scoped', 1))
        c.execute(f'INSERT INTO products_shop_scoped({columns}) SELECT {columns} FROM products')
        c.execute('DROP TABLE products')
        c.execute('ALTER TABLE products_shop_scoped RENAME TO products')
        if sequence:
            c.execute("UPDATE sqlite_sequence SET seq=max(seq,?) WHERE name='products'", (sequence[0],))
        for obj in schema_objects:
            c.execute(obj['sql'])
    c.execute('CREATE UNIQUE INDEX IF NOT EXISTS products_shop_offer_id ON products(offer_id,offer_shop)')
    for event, exclude_self in (('INSERT', ''), ('UPDATE OF offer_id,offer_shop', ' AND id<>OLD.id')):
        c.execute(f'''CREATE TRIGGER IF NOT EXISTS products_unknown_shop_{event.split()[0].lower()}
            BEFORE {event} ON products WHEN NEW.offer_id IS NOT NULL AND EXISTS (
                SELECT 1 FROM products WHERE offer_id=NEW.offer_id {exclude_self}
                    AND (coalesce(offer_shop,'')='' OR coalesce(NEW.offer_shop,'')='')
            ) BEGIN SELECT RAISE(ABORT, '旧货号的店铺未知，须先核对原店铺'); END''')


def _migrate(c: sqlite3.Connection) -> None:
    """已有库的增量迁移（新库走 SCHEMA 全量）"""
    pcols = {r['name'] for r in c.execute('PRAGMA table_info(products)')}
    offer_version = c.execute('PRAGMA user_version').fetchone()[0]
    if pcols and (not {'offer_id', 'offer_shop'} <= pcols or offer_version < 2) and not c.in_transaction:
        c.execute('BEGIN IMMEDIATE')
        pcols = {r['name'] for r in c.execute('PRAGMA table_info(products)')}
        offer_version = c.execute('PRAGMA user_version').fetchone()[0]
    legacy_offers = 'offer_id' not in pcols
    if pcols and legacy_offers:
        c.execute('ALTER TABLE products ADD COLUMN offer_id TEXT')
    if pcols and 'offer_shop' not in pcols:
        c.execute('ALTER TABLE products ADD COLUMN offer_shop TEXT')
    if pcols and offer_version < 2:
        _migrate_offer_indexes(c)
    if pcols and offer_version == 0:
        rows = c.execute('SELECT id,state,metrics_json,offer_id,offer_shop FROM products '
                         'WHERE offer_id IS NOT NULL OR offer_shop IS NOT NULL OR ?', (legacy_offers,)).fetchall()
        for row in rows:
            try:
                metrics = json.loads(row['metrics_json'] or '{}')
            except (ValueError, TypeError):
                continue
            if not isinstance(metrics, dict) or not isinstance(metrics.get('listing') or {}, dict):
                continue
            record = metrics.get('listing') or {}
            product_id = metrics.get('ozon_product_id')
            if type(product_id) is int and product_id > 0:
                if legacy_offers:
                    offer = record.get('offer_id') or legacy_offer_id(row['id'], row['state'], metrics)
                    c.execute('UPDATE products SET offer_id=?,offer_shop=? WHERE id=?',
                              (offer, record.get('offer_shop'), row['id']))
            elif row['offer_id'] or row['offer_shop']:
                metrics['listing'] = {**record, 'offer_id': row['offer_id'] or record.get('offer_id'),
                                      'offer_shop': row['offer_shop'] or record.get('offer_shop')}
                c.execute('UPDATE products SET offer_id=NULL,offer_shop=NULL,metrics_json=? WHERE id=?',
                          (json.dumps(metrics, ensure_ascii=False), row['id']))
    if pcols and offer_version < 2:
        c.execute('PRAGMA user_version = 2')
    cols = {r["name"] for r in c.execute("PRAGMA table_info(reviews)")}
    if cols and "reason" not in cols:
        c.execute("ALTER TABLE reviews ADD COLUMN reason TEXT")
    # keywords / credit_log 后加表，老库补建
    kcols = {r["name"] for r in c.execute("PRAGMA table_info(keywords)")}
    if kcols and "query_cn" not in kcols:
        c.execute("ALTER TABLE keywords ADD COLUMN query_cn TEXT")
    c.executescript(
        "CREATE TABLE IF NOT EXISTS keywords ("
        "query TEXT PRIMARY KEY, query_cn TEXT, category_seed TEXT, search_volume INTEGER,"
        "growth30d REAL, competing_products INTEGER, avg_price REAL,"
        "return_rate REAL, top_products TEXT DEFAULT '[]', consumed_at TEXT,"
        "fetched_at TEXT NOT NULL);"
        "CREATE TABLE IF NOT EXISTS credit_log ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, endpoint TEXT NOT NULL,"
        "credits INTEGER NOT NULL, detail TEXT, created_at TEXT NOT NULL);"
        "CREATE TABLE IF NOT EXISTS harvested_seeds ("
        "seed TEXT PRIMARY KEY, harvested_at TEXT NOT NULL);"
        "CREATE TABLE IF NOT EXISTS seerfar_cache ("
        "endpoint TEXT NOT NULL, body_hash TEXT NOT NULL, response_json TEXT NOT NULL,"
        "created_at TEXT NOT NULL, PRIMARY KEY(endpoint, body_hash));"
    )
    cl = {r["name"] for r in c.execute("PRAGMA table_info(credit_log)")}
    if cl and "run_id" not in cl:
        c.execute("ALTER TABLE credit_log ADD COLUMN run_id TEXT")
    c.execute(_CANDIDATE_DISCARDS)


def candidate_discarded(c, metrics: dict, ozon_id: str) -> bool:
    return c.execute('SELECT 1 FROM candidate_discards WHERE run_id=? AND ozon_id=?',
                     (metrics.get('run_id'), ozon_id)).fetchone() is not None


def can_discard_candidate(state: str, metrics: dict) -> bool:
    return (state in ('discovered', 'scored', 'sourced', 'dead')
            and not any(metrics.get(key) for key in ('imaging_progress', 'imaging_error', 'spec_path'))
            and (metrics.get('source_search') or {}).get('state') != 'running')


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def cmd_init() -> None:
    with conn() as c:
        c.executescript(SCHEMA)
        _migrate(c)
    print(f"已建库: {DB}")


def _event(c: sqlite3.Connection, pid: int, frm: str | None, to: str, note: str) -> None:
    c.execute("INSERT INTO events(product_id,from_state,to_state,note,created_at)"
              " VALUES(?,?,?,?,?)", (pid, frm, to, note, now()))


def cmd_add(query: str, ozon_id: str) -> None:
    with conn() as c:
        cur = c.execute(
            "INSERT OR IGNORE INTO products(query,ozon_id,created_at,updated_at)"
            " VALUES(?,?,?,?)", (query, ozon_id, now(), now()))
        if cur.rowcount:
            _event(c, cur.lastrowid, None, "discovered", "录入候选")
        print(f"id={cur.lastrowid}（已存在则忽略）")


def cmd_advance(pid: int, to: str, note: str = "") -> None:
    with conn() as c:
        row = c.execute("SELECT state FROM products WHERE id=?", (pid,)).fetchone()
        if not row:
            sys.exit(f"产品 {pid} 不存在")
        frm = row["state"]
        if to not in TRANSITIONS.get(frm, []):
            sys.exit(f"非法流转: {frm} → {to}（允许: {TRANSITIONS[frm]}）")
        c.execute("UPDATE products SET state=?, updated_at=? WHERE id=?",
                  (to, now(), pid))
        _event(c, pid, frm, to, note)
        print(f"{pid}: {frm} → {to}")


def cmd_kill(pid: int, reason: str) -> None:
    with conn() as c:
        row = c.execute("SELECT state FROM products WHERE id=?", (pid,)).fetchone()
        if not row:
            sys.exit(f"产品 {pid} 不存在")
        c.execute("UPDATE products SET state='dead', death_reason=?, updated_at=?"
                  " WHERE id=?", (reason, now(), pid))
        _event(c, pid, row["state"], "dead", reason)
        print(f"{pid}: dead（{reason}）")


def cmd_list(state: str | None = None) -> None:
    with conn() as c:
        sql = "SELECT id,query,ozon_id,state,death_reason,updated_at FROM products"
        rows = (c.execute(sql + " WHERE state=? ORDER BY updated_at DESC", (state,))
                if state else
                c.execute(sql + " ORDER BY updated_at DESC LIMIT 50")).fetchall()
    for r in rows:
        dead = f" ✗{r['death_reason']}" if r["death_reason"] else ""
        print(f"{r['id']:>4} [{r['state']:<14}] {r['query']:<40} {r['ozon_id'] or '-':<12}{dead}")


def record_review(c: sqlite3.Connection, pid: int, kind: str, asset: str,
                  decision: str, reason: str = "") -> None:
    """审核记录与状态变更在调用方的同一事务内；重复提交不能产生第二条审核。"""
    nxt = {"approve": "approved", "regenerate": "imaging", "kill": "dead"}.get(decision)
    if not nxt:
        raise ValueError("请选择审核操作")
    if decision != "approve" and not (reason in KILL_REASONS[:-1] or
                                      reason.startswith("其他: ") and reason[4:].strip()):
        raise ValueError("请选择原因；选择「其他」时请填写备注")
    changed = c.execute("UPDATE products SET state=?, updated_at=?, death_reason=?"
                        " WHERE id=? AND state='review_pending'",
                        (nxt, now(), reason if decision == "kill" else None, pid))
    if not changed.rowcount:
        raise ValueError("商品已不在待审队列，请刷新后查看")
    c.execute("INSERT INTO reviews(product_id,kind,asset_path,decision,reason,decided_at,created_at)"
              " VALUES(?,?,?,?,?,?,?)", (pid, kind, asset, decision, reason, now(), now()))
    _event(c, pid, "review_pending", nxt, f"审核{decision}" + (f"（{reason}）" if reason else ""))


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        sys.exit(__doc__)
    cmd, rest = args[0], args[1:]
    if cmd == "init":
        cmd_init()
    elif cmd == "add":
        cmd_add(rest[0], rest[1])
    elif cmd == "advance":
        cmd_advance(int(rest[0]), rest[1], rest[2] if len(rest) > 2 else "")
    elif cmd == "kill":
        cmd_kill(int(rest[0]), rest[1])
    elif cmd == "list":
        cmd_list(rest[0] if rest else None)
    else:
        sys.exit(f"未知命令 {cmd}")
