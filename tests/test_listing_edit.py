#!/usr/bin/env python3
"""上架编辑持久化测试：spec 回写 + need_confirm 清除 + event（临时 DB，不碰真库）。"""
import io
import json
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent.parent))
import pipeline as P
import listing_edit as LE
import listing_worker as LW
import review_server as RS
from test_ozon_client import verified_color_snapshot


DEFS = [{"id": 85, "name": "品牌", "is_required": True, "dictionary_id": 5},
        {"id": 8229, "is_required": True, "dictionary_id": 6},
        {"id": 4191, "name": "简介"},
        {"id": 99001, "name": "测试类目特征", "is_required": True, "is_collection": True}]


@pytest.fixture
def env(tmp_path, monkeypatch):
    """DB、spec、图片、类目定义均为夹具；dry-run 禁用外部写入。"""
    monkeypatch.setattr(P, "DB", tmp_path / "test.db")
    monkeypatch.setattr(LE, "ROOT", tmp_path)
    monkeypatch.setattr(LW, "ROOT", tmp_path)
    monkeypatch.setattr(RS, "ROOT", tmp_path)
    monkeypatch.setattr(RS, "GEN", tmp_path / "data/gen")
    monkeypatch.setattr(LE.OC, "get_attributes", lambda desc, typ: DEFS)
    def read_ozon(path, body):
        if path == '/v1/description-category/tree':
            return {'result': [{'description_category_id': 100, 'category_name': 'A', 'children': [
                {'description_category_id': 200, 'category_name': 'B', 'children': [
                    {'type_id': 300, 'type_name': 'C'}]}]}]}
        if path == '/v1/description-category/attribute/values/search' and body['attribute_id'] == 85:
            return {'result': [{'id': 10, 'value': 'Бренд'}]}
        if path == '/v1/description-category/attribute/values' and body['attribute_id'] == 85:
            return {'result': [{'id': 10, 'value': 'Бренд'}], 'has_next': False}
        pytest.fail(f'意外的 Seller API 请求 {path}')
    monkeypatch.setattr(LE.OC, '_post', read_ozon)
    monkeypatch.setattr(LW.oss2, 'Bucket', lambda *args: pytest.fail('禁止上传图片'))
    assets = tmp_path / "data/gen/demo"
    assets.mkdir(parents=True)
    Image.new("RGB", (8, 6), "white").save(assets / "slot1.png")
    spec = assets / "spec.json"
    spec.write_text(json.dumps({
        "slots": [], "_meta": {"query": "q", "categoryId": "100_200_300"},
        "ozon_title": "Generated title", "description_ru": "Generated text", "need_confirm": True,
    }), encoding="utf-8")
    P.cmd_init()
    monkeypatch.setenv('OZON_CLIENT_ID', '123')
    monkeypatch.setenv('OZON_API_KEY', 'test-key')
    monkeypatch.setenv('OZON_OFFER_LEDGER', str(tmp_path / 'offers.sqlite3'))
    with monkeypatch.context() as seller:
        seller.setattr(LW.OC, '_post', lambda path, body: {
            'result': {'items': [], 'last_id': '', 'total_items': 0}})
        LW.activate_offer_ledger(initialize=True)
    with P.conn() as c:
        c.execute("INSERT INTO products(query,ozon_id,state,metrics_json,"
                  "created_at,updated_at) VALUES('q','1','review_pending',?,?,?)",
                  (json.dumps({"spec_path": "data/gen/demo/spec.json", "need_confirm": True,
                               "assets_dir": "data/gen/demo", "ozon_title": "Old title"}),
                   P.now(), P.now()))
    return spec


def _edits():
    return {"ozon_title": "Новый титул", "description_ru": "Описание",
            "dimensions_cm": {"length": 20.0, "width": 15.0, "height": 8.0},
            "weight_g": 500.0,
            "attributes": [{"id": 85, "values": [{"dictionary_value_id": 10, "value": "Бренд"}]},
                           {"id": 99001, "values": [{"value": "А"}, {"value": "Б"}]}],
            "pricing": {"price_cny": 83.31, "currency": "CNY"}}


def _approval(spec_path):
    revisions = ((p.name, LE.image_revision(p)) for p in sorted(spec_path.parent.glob('slot*.png')))
    return {'approve': True, 'checked_copy': True, 'media_revision': LE.image_set_revision(revisions)}


def test_save_draft_keeps_need_confirm(env):
    assert LE.save(1, _edits()) is None
    spec = json.loads(env.read_text(encoding="utf-8"))
    le = spec["listing_edits"]
    assert le["ozon_title"] == "Новый титул"
    assert le["source"] == "manual"
    assert le["weight_g"] == 500.0
    assert le["pricing"]["price_cny"] == 83.31
    with P.conn() as c:
        row = c.execute("SELECT metrics_json FROM products WHERE id=1").fetchone()
        m = json.loads(row["metrics_json"])
        assert m["need_confirm"] is True
        assert m["ozon_title"] == "Новый титул"
        assert m["listing_edited"] is True
        ev = c.execute("SELECT note FROM events WHERE product_id=1"
                       " ORDER BY id DESC").fetchone()
        assert "上架编辑已保存" in ev["note"]


def test_title_required(env):
    e = _edits()
    e["ozon_title"] = "  "
    assert "标题" in LE.save(1, e)


def test_title_too_long(env):
    e = _edits()
    e["ozon_title"] = "x" * 201
    assert "超长" in LE.save(1, e)


def test_negative_weight_rejected(env):
    e = _edits()
    e["weight_g"] = -5
    assert "重量" in LE.save(1, e)


def test_last_edit_is_queued_once_and_consumed_by_worker(env, capsys):
    edits = _edits()
    draft = {**edits, "description_ru": "", "pricing": {}, "dimensions_cm": {}}
    assert LE.save(1, draft) is None
    with P.conn() as c:
        assert c.execute("SELECT state FROM products").fetchone()[0] == "review_pending"
        assert c.execute("SELECT count(*) FROM reviews").fetchone()[0] == 0
    page = RS.review(1).decode()
    assert "Generated text" not in page and 'value="Новый титул"' in page
    assert [a["id"] for a in RS.editor_data(1)["attributes"]] == [85, 99001]
    # 类目暂不可读时的草稿请求不带 attributes，不能抹掉已选择的字典与多值。
    draft.pop("attributes")
    assert LE.save(1, draft) is None
    assert json.loads(env.read_text())["listing_edits"]["attributes"] == edits["attributes"]

    final = {**edits, "ozon_title": "Последняя версия", "pricing": {"price_cny": 87.65}}
    assert LE.save(1, final, **_approval(env)) is None
    assert LE.save(1, edits, approve=True) and LE.save(1, draft)
    with P.conn() as c:
        assert c.execute("SELECT state FROM products").fetchone()[0] == "approved"
        assert [r[0] for r in c.execute("SELECT decision FROM reviews")] == ["approve"]
        assert c.execute("SELECT count(*) FROM events WHERE to_state='approved'").fetchone()[0] == 1
    capsys.readouterr()
    LW.list_product(1, dry_run=True)
    item = json.loads(capsys.readouterr().out)
    assert (item['name'], item['price'], item['offer_id']) == ('Последняя версия', '87.65', None)
    assert next(a["values"] for a in item["attributes"] if a["id"] == 99001) == [{"value":"А"}, {"value":"Б"}]
    assert not item['images']
    assert item['primary_image'].endswith('/' + LE.image_revision(env.parent / 'slot1.png') + '/slot1.png')


@pytest.mark.parametrize("field,value", [("pricing", []), ("pricing", False), ("dimensions_cm", None)])
def test_malformed_draft_not_saved(env, field, value):
    assert LE.save(1, {**_edits(), field: value})
    assert "listing_edits" not in json.loads(env.read_text())


@pytest.mark.parametrize("problem,message", [("image", "主图"), ("mapping", "类目"),
    ("offline", "读取"), ("extra_required", "测试类目特征"), ("annotation", "简介"),
    ("dictionary", "字典"), ("wrong_dictionary", "不属于"), ("corrupt", "无法解码")])
def test_incomplete_approval_leaves_no_partial_write(env, monkeypatch, problem, message):
    edits = _edits()
    if problem == "image":
        (env.parent / "slot1.png").unlink()
    elif problem == "mapping":
        env.write_text(json.dumps({"_meta": {"categoryId": [100, 200, 300]}}))
    elif problem == "offline":
        def offline(*args):
            raise OSError("offline")
        monkeypatch.setattr(LE.OC, "get_attributes", offline)
    elif problem == "extra_required":
        edits["attributes"].pop()
    elif problem == "annotation":
        edits["description_ru"] = ""
        monkeypatch.setattr(LE.OC, "get_attributes", lambda *args: [
            {**a, "is_required": True} if a["id"] == 4191 else a for a in DEFS])
    elif problem == 'wrong_dictionary':
        edits['attributes'][0]['values'][0]['dictionary_value_id'] = 555
    elif problem == 'corrupt':
        (env.parent / 'slot1.png').write_bytes(b'not a PNG')
    else:
        edits["attributes"][0]["values"] = [{"value": "搜索词"}]
    assert message in LE.save(1, edits, **_approval(env))
    assert "listing_edits" not in json.loads(env.read_text())
    with P.conn() as c:
        assert c.execute("SELECT state FROM products").fetchone()[0] == "review_pending"
        assert c.execute("SELECT count(*) FROM reviews").fetchone()[0] == 0


def test_spec_replace_failure_rolls_back_approval(env, monkeypatch):
    before = env.read_bytes()
    def fail_replace(*args):
        raise OSError("只读目录")
    monkeypatch.setattr(Path, "replace", fail_replace)
    with pytest.raises(OSError):
        LE.save(1, _edits(), **_approval(env))
    assert env.read_bytes() == before
    with P.conn() as c:
        state, metrics = c.execute("SELECT state,metrics_json FROM products").fetchone()
        assert state == "review_pending" and json.loads(metrics)["need_confirm"]
        assert c.execute("SELECT count(*) FROM reviews").fetchone()[0] == 0
        assert c.execute("SELECT count(*) FROM events").fetchone()[0] == 0


def test_replaced_image_rejects_stale_review_and_publish(env):
    original = _approval(env)
    Image.new('RGB', (8, 6), 'red').save(env.parent / 'slot1.png')
    assert '商品图已更新' in LE.save(1, _edits(), **original)
    assert LE.save(1, _edits(), **_approval(env)) is None
    Image.new('RGB', (8, 6), 'blue').save(env.parent / 'slot1.png')
    with pytest.raises(ValueError, match='重新图审'):
        LW.list_product(1, dry_run=True)


def test_upload_requires_public_bytes_from_reviewed_version(env, monkeypatch):
    assert LE.save(1, _edits(), **_approval(env)) is None
    with P.conn() as c:
        metrics = json.loads(c.execute('SELECT metrics_json FROM products').fetchone()[0])
    uploads = {}
    from types import SimpleNamespace

    def upload(key, data, headers):
        assert headers['Content-Type'] == 'image/png'
        uploads[key] = data

    def get(url, **kwargs):
        response = io.BytesIO(uploads[url.split('/', 3)[-1]])
        response.status = 200
        return response

    monkeypatch.setattr(LW.oss2, 'Bucket', lambda *args: SimpleNamespace(put_object=upload))
    monkeypatch.setattr(LW.urllib.request, 'urlopen', get)
    urls = LW.upload_images(1, metrics)
    assert len(urls) == 1 and next(iter(uploads.values())) == (env.parent / 'slot1.png').read_bytes()

    def wrong_bytes(*args, **kwargs):
        response = io.BytesIO(b'old bytes')
        response.status = 200
        return response

    monkeypatch.setattr(LW.urllib.request, 'urlopen', wrong_bytes)
    with pytest.raises(ValueError, match='公网地址不可读取或图片内容已变化'):
        LW.upload_images(1, metrics)


def test_color_dropdown_shows_chinese_and_saves_official_value(env, monkeypatch, verified_color_snapshot):
    """无需请求 Seller API 即可用完整颜色快照选择、保存、重开和组导入属性。"""
    from http.server import ThreadingHTTPServer
    from threading import Thread
    from shutil import which
    pw = pytest.importorskip('playwright.sync_api')
    definitions = [
        {'id': 10096, 'name_cn': '商品颜色', 'dictionary_id': 1494, 'is_collection': True}]
    monkeypatch.setattr(LE.OC, 'get_attributes', lambda *_: definitions)
    spec = json.loads(env.read_text(encoding='utf-8'))
    spec['_meta']['categoryId'] = '17027486_17039623_91617'
    env.write_text(json.dumps(spec), encoding='utf-8')

    monkeypatch.setattr(LE.OC, 'CACHE', env.parent)
    (env.parent / 'values_17039623_91617_10096.json').write_text(
        json.dumps(verified_color_snapshot, ensure_ascii=False), encoding='utf-8')

    def offline(*args):
        pytest.fail('颜色快照已存在，打开颜色框不应请求 Seller API')

    monkeypatch.setattr(LE.OC, '_post', offline)
    with pw.sync_playwright() as browser_api, ThreadingHTTPServer(('127.0.0.1', 0), RS.Handler) as server:
        chrome = next((str(p) for p in [browser_api.chromium.executable_path, which('chromium'),
                       which('google-chrome'), '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome']
                       if p and Path(p).is_file()), None)
        if not chrome:
            pytest.skip('本机未安装 Chromium')
        browser = browser_api.chromium.launch(executable_path=chrome)
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            page = browser.new_page()
            url = f'http://127.0.0.1:{server.server_port}'
            page.goto(f'{url}/review?pid=1')
            page.locator('#more-attrs summary').click()
            color = page.get_by_label('商品颜色', exact=True)
            color.focus()
            options = page.locator('[data-attr="10096"] option')
            pw.expect(options).to_have_count(56)
            assert '白色 · белый' in options.all_text_contents()
            assert '黑色 · черный' in options.all_text_contents()
            for query, expected_id in [('白色', 61571), ('черный', 61574)]:
                res = page.request.get(f'{url}/api/attr-values',
                                       params={'pid': 1, 'attr': 10096, 'q': query})
                assert expected_id in {v['id'] for v in res.json()['values']}
            color.fill('白色')
            pw.expect(options).to_have_text(['白色 · белый'])
            color.fill('ЧЕРНЫЙ')
            pw.expect(options).to_have_text(['黑色 · черный', '哑光黑色 · черный матовый'])
            color.fill('')
            pw.expect(options).to_have_count(56)
            color.fill('白色 · белый')
            page.locator('[data-attr="10096"]').get_by_role('button', name='添加一个值').click()
            other = page.get_by_label('商品颜色 · 2', exact=True)
            other.fill('黑')
            assert '黑色 · черный' in options.all_text_contents()
            other.fill('黑色 · черный')
            page.get_by_role('button', name='仅保存修改').click()
            page.wait_for_url('**/review?pid=1&edited=1')
            edits = json.loads(env.read_text(encoding='utf-8'))['listing_edits']
            expected = [{'dictionary_value_id': 61571, 'value': 'белый'},
                        {'dictionary_value_id': 61574, 'value': 'черный'}]
            assert edits['attributes'][0]['values'] == expected
            assert LE.import_attributes(definitions, edits)[0]['values'] == expected
            page.reload()
            page.locator('#more-attrs summary').click()
            pw.expect(color).to_have_value('白色 · белый')
            pw.expect(other).to_have_value('黑色 · черный')
        finally:
            browser.close()
            server.shutdown()


def test_brand_defaults_from_dictionary_and_preserves_manual_selection(env, monkeypatch):
    """默认值有官方 ID；保存重开保留品牌；慢字典响应不得覆盖手改。"""
    from http.server import ThreadingHTTPServer
    from threading import Event, Thread
    from shutil import which
    from urllib.parse import parse_qs, urlparse
    pw = pytest.importorskip('playwright.sync_api')
    monkeypatch.setattr(LE.OC, 'get_attributes', lambda *_: [
        {'id': 85, 'name_cn': '品牌', 'dictionary_id': 5, 'is_required': True}])
    start, release = Event(), Event()
    slow = False
    requests = []
    def dictionary(path, body):
        assert body['attribute_id'] == 85
        requests.append(body.get('value'))
        if body.get('value') == 'Нет бренда':
            if slow:
                start.set()
                assert release.wait(5)
            return {'result': [{'id': 126745801, 'value': 'Нет бренда'}]}
        return {'result': [{'id': 5060050, 'value': 'Samsung'}]}
    monkeypatch.setattr(LE.OC, '_post', dictionary)
    with pw.sync_playwright() as api, ThreadingHTTPServer(('127.0.0.1', 0), RS.Handler) as server:
        chrome = next((str(p) for p in [api.chromium.executable_path, which('chromium'),
                       which('google-chrome'), '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome']
                       if p and Path(p).is_file()), None)
        if not chrome:
            pytest.skip('本机未安装 Chromium')
        Thread(target=server.serve_forever, daemon=True).start()
        browser = api.chromium.launch(executable_path=chrome)
        try:
            page = browser.new_page()
            page.goto(f'http://127.0.0.1:{server.server_port}/review?pid=1')
            brand = page.get_by_label('品牌', exact=True)
            pw.expect(brand).to_have_value('Нет бренда')
            with page.expect_navigation():
                page.get_by_role('button', name='仅保存修改').click()
            selected = json.loads(env.read_text())['listing_edits']['attributes'][0]
            assert selected['values'] == [{'dictionary_value_id': 126745801, 'value': 'Нет бренда'}]
            brand.fill('Samsung')
            pw.expect(page.locator('[data-attr="85"] option[value="Samsung"]')).to_be_attached()
            with page.expect_navigation():
                page.get_by_role('button', name='仅保存修改').click()
            pw.expect(brand).to_have_value('Samsung')
            assert requests.count('Нет бренда') == 1
            selected = json.loads(env.read_text())['listing_edits']['attributes'][0]
            assert selected['values'] == [{'dictionary_value_id': 5060050, 'value': 'Samsung'}]
            spec = json.loads(env.read_text())
            del spec['listing_edits']
            env.write_text(json.dumps(spec))
            slow = True
            page.reload()
            assert start.wait(5)
            brand.fill('Samsung')
            with page.expect_response(lambda r: '/api/attr-values?' in r.url and parse_qs(urlparse(r.url).query).get('q') == ['Нет бренда']):
                release.set()
            pw.expect(brand).to_have_value('Samsung')
        finally:
            release.set()
            browser.close()
            server.shutdown()


def test_package_autofill_1688_priority_seerfar_fallback_manual_wins(env, monkeypatch, tmp_path):
    """包装重量/尺寸自动取值：1688 优先、Seerfar 回退、手动编辑不被覆盖。"""
    import listing_form as LF
    import selection_runner as SR
    m = {"run_id": "r", "sourcing": {"sku_id": "s1"},
         "selection": {"ozonId": "9",
                       "source_metrics": {"weight": 333.0, "dimension": "159×105×77"}}}
    monkeypatch.setattr(SR, "_run_dir", lambda rid: tmp_path)
    pkg = RS._package_defaults(m)  # 无 1688 快照 → Seerfar
    assert pkg["weight_g"] == 333.0 and pkg["source"] == "Seerfar 竞品参考"
    assert pkg["dimensions_cm"] == {"length": 15.9, "width": 10.5, "height": 7.7}
    html = LF.render(1, m, {}, "类目", pkg)
    assert 'name="weight_g" step="1" min="1" value="333.0"' in html
    assert "自动填入" in html and html.count('name="weight_g"') == 1
    manual = {"listing_edits": {"weight_g": 200,
                                "dimensions_cm": {"length": 10, "width": 10, "height": 10}}}
    h2 = LF.render(1, m, manual, "类目", pkg)
    assert 'value="200"' in h2 and "自动填入" not in h2
    (tmp_path / "source-selection.json").write_text(json.dumps([
        {"ozonId": "9", "detail_snapshot": {"skus": [
            {"sku_id": "s1", "package_weight_g": 500,
             "package_dimensions_mm": [200, 150, 80]}]}}]), encoding="utf-8")
    p1688 = RS._package_defaults(m)
    assert p1688["weight_g"] == 500 and p1688["source"] == "1688 供应商包装"
    assert p1688["dimensions_cm"] == {"length": 20.0, "width": 15.0, "height": 8.0}


def test_form_keeps_description_tags_rich_fields(env):
    """简介/标签/富内容字段必须存在于表单；缺简介元素会使 loadAttrs 中断、其余块隐藏。"""
    import listing_form as LF
    spec = json.loads(env.read_text(encoding="utf-8"))
    html = LF.render(1, {}, spec, "类目")
    assert 'name="description_ru"' in html and 'id="description-label"' in html
    assert 'id="tag-field"' in html and 'id="rich-field"' in html
    assert "Generated text" in html
