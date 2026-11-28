#!/usr/bin/env python3
"""image_search --query 真实 vendor 边界回归：CLI 参数 → service 组包 → 网关请求体。"""
import base64
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import sourcing_agent as SA


def _run_cli(monkeypatch, tmp_path, extra_args):
    monkeypatch.syspath_prepend(str(SA.SKILL.parent / "scripts"))
    from capabilities.image_search import cmd, service

    captured = {}
    # 只截真实 HTTP 出口；CLI 解析、图片预处理、service 组包全部走真代码
    monkeypatch.setattr(service, "search_products",
                        lambda body: captured.update(body) or [])
    monkeypatch.setattr(cmd, "get_ak_from_env", lambda: ("test-ak", "test-secret"))
    img = tmp_path / "seerfar.jpg"
    img.write_bytes(b"seerfar-original-image")
    monkeypatch.setattr(sys, "argv",
                        ["cli.py image_search", "-i", str(img), *extra_args])
    cmd.main()
    return captured, img


def test_query_and_original_image_reach_gateway_body(tmp_path, monkeypatch):
    body, img = _run_cli(monkeypatch, tmp_path, ["-q", "电子秤 厨房称重计数"])

    assert body["query"] == "电子秤 厨房称重计数"
    assert body["imgBase64"] == base64.b64encode(img.read_bytes()).decode()
    assert body["imageUrl"] is None


def test_without_query_body_keeps_legacy_shape(tmp_path, monkeypatch):
    body, _ = _run_cli(monkeypatch, tmp_path, [])

    assert "query" not in body
