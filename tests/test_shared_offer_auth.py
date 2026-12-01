"""只用合成凭据和模拟的 Ozon HTTPS 连接。"""
import http.client
import io
import json
import socket

import pytest

import shared_offer_auth as auth


@pytest.fixture
def seller_api(monkeypatch):
    def offline(*args, **kwargs):
        pytest.fail("测试不得访问网络")

    monkeypatch.setattr(socket, "create_connection", offline)

    def serve(handler):
        class Connection:
            def __init__(self, host, *, timeout):
                assert host == "api-seller.ozon.ru"
                assert timeout > 0

            def request(self, method, path, body, headers):
                assert (method, path) == ("POST", "/v3/product/list")
                assert headers["Content-Type"] == "application/json"
                status, payload = handler(headers["Client-Id"], headers["Api-Key"], json.loads(body))
                self.response = io.BytesIO(json.dumps(payload).encode())
                self.response.status = status

            def getresponse(self):
                return self.response

            def close(self):
                pass

        monkeypatch.setattr(http.client, "HTTPSConnection", Connection)

    return serve


def page(items, total, cursor=""):
    return {"result": {"items": items, "total_items": total, "last_id": cursor}}


def test_only_current_authorized_pair_recovers_the_shop_after_rotation(seller_api, monkeypatch):
    monkeypatch.setenv("OZON_API_BASE", "http://elsewhere.invalid")
    authorized = {("123", "old-key"), ("456", "other-shop-key")}

    def platform(client_id, key, request):
        assert request == {"filter": {"visibility": "ALL"}, "limit": 1, "last_id": ""}
        if (client_id, key) in authorized:
            return 200, page([], 0)
        return 403, {"code": 7, "message": key}

    seller_api(platform)
    assert auth.authenticate("123", "old-key") == "123"
    authorized.remove(("123", "old-key"))
    authorized.add(("123", "new-key"))
    assert auth.authenticate("000123", "new-key") == "123"
    assert auth.authenticate("456", "other-shop-key") == "456"
    for key in ("old-key", "other-shop-key"):
        with pytest.raises(auth.OfferAuthError) as caught:
            auth.authenticate("123", key)
        assert key not in str(caught.value)


@pytest.mark.parametrize("payload", [
    {"code": 7, "message": "sensitive", **page([], 0)},
    {"error": "sensitive", **page([], 0)},
    {"result": {"errors": ["sensitive"], "items": [], "total_items": 0}},
    {"success": False, **page([], 0)},
    {"result": {}}, page([], True), page([], 1, "next"),
    page([{"offer_id": "old"}], 2),
])
def test_ambiguous_platform_reply_cannot_authenticate(seller_api, payload):
    seller_api(lambda *_: (200, payload))
    with pytest.raises(auth.OfferAuthError) as caught:
        auth.authenticate("123", "sensitive")
    assert "sensitive" not in str(caught.value)


@pytest.mark.parametrize("last_archive_offer,occupied", [("regular-4", False), (" ozp2-4", True)])
def test_registration_scans_every_visibility_with_its_own_cursor(seller_api, last_archive_offer, occupied):
    pages = {
        ("ALL", ""): page([{"offer_id": "OZP1-1", "product_id": 1}], 2, "next"),
        ("ALL", "next"): page([{"offer_id": "regular-2", "product_id": 2}], 2, "end"),
        ("ARCHIVED", ""): page([{"offer_id": "regular-3", "product_id": 3}], 2, "next"),
        ("ARCHIVED", "next"): page([{"offer_id": last_archive_offer, "product_id": 4}], 2),
    }

    def platform(client_id, key, request):
        assert (client_id, key) == ("123", "current-key")
        assert 0 < request["limit"] <= 1000
        return 200, pages.pop((request["filter"]["visibility"], request["last_id"]))

    seller_api(platform)
    if occupied:
        with pytest.raises(auth.OfferAuthError, match="占用"):
            auth.verify_prefix("123", "current-key", "OZP2-")
    else:
        assert auth.verify_prefix("123", "current-key", "OZP2-") is None
    assert not pages


A = {"offer_id": "legacy-a", "product_id": 1}
B = {"offer_id": "legacy-b", "product_id": 2}


@pytest.mark.parametrize("active,archived", [
    pytest.param([page([A, A], 2)], [], id="duplicate-on-page"),
    pytest.param([page([A], 2, "next"), page([A], 2)], [], id="duplicate-across-pages"),
    pytest.param([page([A], 1)], [page([A], 1)], id="duplicate-across-visibilities"),
    pytest.param([page([A, {**B, "product_id": 1}], 2)], [], id="duplicate-product-id"),
    pytest.param([page([A], 3, "next"), page([B], 2)], [], id="total-changed"),
    pytest.param([page([A], 2, "next"), page([B], 2, "next")], [], id="cursor-repeated"),
    pytest.param([page([A], 2, "next"), page([], 2, "another")], [], id="empty-nonterminal"),
    pytest.param([page([], 0, "next")], [], id="cursor-without-items"),
    pytest.param([{"result": {"items": [], "total_items": 0, "total": 1}}], [], id="counts-disagree"),
    pytest.param([page([{**A, "archived": True}], 1)], [], id="wrong-visibility"),
    pytest.param([page([{**A, "product_id": True}], 1)], [], id="invalid-product-id"),
    pytest.param([page([{"offer_id": " "}], 1)], [], id="missing-offer-id"),
    pytest.param([page([], 0)], [{"code": 7, **page([], 0)}], id="archive-business-error"),
])
def test_uncertain_inventory_blocks_prefix_registration(seller_api, active, archived):
    pages = {"ALL": iter(active), "ARCHIVED": iter(archived or [page([], 0)])}
    seller_api(lambda _shop, _key, request: (200, next(pages[request["filter"]["visibility"]])))
    with pytest.raises(auth.OfferAuthError):
        auth.verify_prefix("123", "key", "OZP2-")


def test_unauthenticated_catalog_shape_is_not_a_shop_proof(seller_api):
    seller_api(lambda *_: (200, page([{"unrelated": True}], 1)))
    with pytest.raises(auth.OfferAuthError):
        auth.authenticate("123", "key")


@pytest.mark.parametrize("operation", [auth.authenticate, auth.verify_prefix])
def test_redirect_never_forwards_or_logs_credentials(operation, monkeypatch, capsys):
    hosts = []
    requests = []
    key = "synthetic-redirect-secret"

    class Wire:
        def sendall(self, data):
            requests.append(data)

        def makefile(self, mode):
            return io.BytesIO(b"HTTP/1.1 307 Temporary Redirect\r\n"
                              b"Location: https://elsewhere.invalid/collect\r\nContent-Length: 0\r\n\r\n")

        def close(self):
            pass

    def connect(conn):
        hosts.append((conn.host, conn.port))
        conn.sock = Wire()

    monkeypatch.setattr(http.client.HTTPSConnection, "connect", connect)
    monkeypatch.setattr(http.client.HTTPConnection, "debuglevel", 1)
    monkeypatch.setenv("HTTPS_PROXY", "http://elsewhere.invalid")
    args = ("123", key) if operation is auth.authenticate else ("123", key, "OZP2-")
    with pytest.raises(auth.OfferAuthError) as caught:
        operation(*args)
    assert hosts == [("api-seller.ozon.ru", 443)]
    assert b"Api-Key: synthetic-redirect-secret\r\n" in b"".join(requests)
    stdout, stderr = capsys.readouterr()
    assert key not in stdout + stderr + str(caught.value)


def test_transport_exceptions_do_not_expose_raw_diagnostics(seller_api):
    def disconnected(_client_id, key, _request):
        raise ConnectionResetError(key)

    seller_api(disconnected)
    with pytest.raises(auth.OfferAuthError) as caught:
        auth.authenticate("123", "synthetic-transport-secret")
    assert "synthetic-transport-secret" not in str(caught.value)
    assert caught.value.__context__ is None
