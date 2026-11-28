"""Ozon 竞品和 1688 货源详情页的网址。"""
import re
from html import escape
from urllib.parse import urlsplit

_OZON_HOSTS = {"ozon.ru", "www.ozon.ru"}
_1688_HOSTS = {"detail.1688.com"}
_OZON_PATH = re.compile(r"/(?:product/(?:[^/]+-)?[0-9]+|context/detail/id/[0-9]+)/?")
_1688_PATH = re.compile(r"/offer/[A-Za-z0-9_-]+\.html/?")


def _market_url(value, hosts, path) -> str:
    if not isinstance(value, str) or any(ord(c) <= 32 or c in "\\\x7f" for c in value):
        return ""
    try:
        url = urlsplit(value)
    except ValueError:
        return ""
    if url.scheme in {"http", "https"} and url.netloc.lower() in hosts and path.fullmatch(url.path):
        return value
    return ""


def ozon_url(value, sku=None) -> str:
    url = _market_url(value, _OZON_HOSTS, _OZON_PATH)
    if url:
        return url
    return f"https://www.ozon.ru/product/{sku}/" if re.fullmatch(r"[1-9][0-9]*", str(sku)) else ""


def offer_url(value, offer_id=None) -> str:
    url = _market_url(value, _1688_HOSTS, _1688_PATH)
    if url:
        return url
    if re.fullmatch(r"[1-9][0-9]*", str(offer_id)):
        return f"https://detail.1688.com/offer/{offer_id}.html"
    return ""


def anchor(url: str, label: str) -> str:
    if not url:
        return ""
    return (f'<a href="{escape(url, quote=True)}" data-product-link '
            f'target="_blank" rel="noopener noreferrer">{escape(label)} ↗</a>')
