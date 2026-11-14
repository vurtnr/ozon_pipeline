#!/usr/bin/env python3
"""Seerfar 已购响应的只读分布统计。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import seerfar_response_stats as SRS


def test_summarize_records_reports_missing_quantiles_and_anomalies():
    summary = SRS.summarize_records([
        {"sku": 1, "sales": 100, "returnCancellationRate": None, "revenueRate": -5},
        {"sku": 2, "sales": 200, "returnCancellationRate": 5, "revenueRate": None},
        {"sku": 3, "sales": 300, "returnCancellationRate": None, "revenueRate": 10},
        {"sku": 3, "sales": 400, "returnCancellationRate": None, "revenueRate": "bad"},
    ], fields=["sales", "returnCancellationRate", "revenueRate"])

    assert summary["records"] == 4
    assert summary["unique_skus"] == 3
    assert summary["duplicate_records"] == 1
    assert summary["fields"]["sales"] == {
        "present": 4, "missing": 0, "missing_rate": 0.0,
        "numeric": 4, "non_numeric": 0, "negative": 0,
        "min": 100.0, "p25": 175.0, "p50": 250.0, "p75": 325.0,
        "p95": 385.0, "max": 400.0,
    }
    returned = summary["fields"]["returnCancellationRate"]
    assert returned["present"] == 1
    assert returned["missing"] == 3
    assert returned["missing_rate"] == 0.75
    assert returned["p50"] == 5.0
    growth = summary["fields"]["revenueRate"]
    assert growth["present"] == 3
    assert growth["non_numeric"] == 1
    assert growth["negative"] == 1
