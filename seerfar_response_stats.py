#!/usr/bin/env python3
"""只读统计 Seerfar 已购响应，为评分校准提供缺失率与分位数。"""
import json
import math
import sqlite3
import sys
from pathlib import Path

from ranking import _quantile

ROOT = Path(__file__).parent
DEFAULT_DB = ROOT / "data/pipeline-backup-20261114-114608.db"
DEFAULT_FIELDS = [
    "sales", "revenue", "salesRate", "revenueRate", "reviewRating", "reviewCount",
    "returnCancellationRate", "sellerType", "variants", "discount",
    "promoRevenueShare", "drr", "sessionCount", "sessionCountSearch",
    "convViewToOrder", "orderConversionRate", "missedRevenue", "grossMargin",
    "volume", "weight",
]


def _field_stats(records: list[dict], field: str) -> dict:
    present_values = [r[field] for r in records if r.get(field) is not None]
    numeric = [float(v) for v in present_values
               if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)]
    numeric.sort()
    out = {
        "present": len(present_values),
        "missing": len(records) - len(present_values),
        "missing_rate": round((len(records) - len(present_values)) / len(records), 6)
        if records else 0.0,
        "numeric": len(numeric),
        "non_numeric": len(present_values) - len(numeric),
        "negative": sum(v < 0 for v in numeric),
    }
    for name, q in (("p25", 0.25), ("p50", 0.50), ("p75", 0.75), ("p95", 0.95)):
        out[name] = _quantile(numeric, q) if numeric else None
    out["min"] = numeric[0] if numeric else None
    out["max"] = numeric[-1] if numeric else None
    return {k: out[k] for k in (
        "present", "missing", "missing_rate", "numeric", "non_numeric", "negative",
        "min", "p25", "p50", "p75", "p95", "max")}


def summarize_records(records: list[dict], fields: list[str] | None = None) -> dict:
    """统计记录集合；None 计缺失，非数值保留在 present/non_numeric 中。"""
    skus = [str(r["sku"]) for r in records if r.get("sku") is not None]
    return {
        "records": len(records),
        "unique_skus": len(set(skus)),
        "duplicate_records": len(records) - len(set(skus)),
        "fields": {field: _field_stats(records, field) for field in (fields or DEFAULT_FIELDS)},
    }


def read_backup_records(db_path: Path) -> list[dict]:
    """以 SQLite 只读模式读取备份中的热销响应，绝不写业务库。"""
    con = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        rows = con.execute(
            "SELECT response_json FROM seerfar_cache WHERE endpoint LIKE '%productReport%'"
        ).fetchall()
    finally:
        con.close()
    records = []
    for (raw,) in rows:
        data = (json.loads(raw).get("data") or {})
        records.extend(data.get("records") or [])
    return records


if __name__ == "__main__":
    db = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_DB
    result = summarize_records(read_backup_records(db))
    result["database"] = str(db)
    result["read_only"] = True
    print(json.dumps(result, ensure_ascii=False, indent=2))
