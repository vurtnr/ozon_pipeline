import contextlib
import io
import json
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from http.server import ThreadingHTTPServer
from threading import Thread
from pathlib import Path
from shutil import copytree, which

import pytest

import content_agent as CA
import listing_edit as LE
import listing_worker as LW
import pipeline as P
import review_server as RS
import rich_content as RC
from test_listing_edit import env


DEFS = [
    {'id': 4191, 'type': 'String'},
    {'id': 23171, 'type': 'String', 'dictionary_id': 0},
    {'id': 11254, 'type': 'String', 'dictionary_id': 0},
]
SECTIONS = [
    {'title': 'Для уборки', 'paragraphs': ['Ручная воздуходувка для удаления пыли.']},
    {'title': 'Для клавиатуры', 'paragraphs': ['Направленный поток воздуха.']},
]


@pytest.mark.parametrize('bad', ['{"version":"0.3","content":[]}',
    '{"version":0.3,"content":[{"widgetName":"raShowcase","type":"billboard","blocks":[{"img":{"src":"file:///tmp/slot.png","srcMobile":"http://127.0.0.1/slot.png"}}]}]}'])
def test_invalid_rich_content_never_persists(env, bad):
    before = env.read_bytes()
    edits = {'ozon_title': 'Воздуходувка', 'attributes': [
        {'id': 11254, 'values': [{'value': bad}]}]}
    assert '富内容' in LE.save(1, edits)
    assert env.read_bytes() == before


@pytest.mark.parametrize('attrs_unavailable', [False, True], ids=['normal', 'seller-api-denied'])
def test_rich_generation_edit_save_clear_and_queue(env, monkeypatch, capsys, attrs_unavailable):
    """实际页面、HTTP 路由、模型协议、spec 写回与 worker；无真实付费/外部写操作。"""
    pw = pytest.importorskip('playwright.sync_api')
    attrs_available = not attrs_unavailable
    def get_attributes(*_):
        if not attrs_available:
            raise LE.OC.OzonAPIError('Ozon 类目属性 → HTTP 401，错误码 16')
        if attrs_unavailable:
            return [DEFS[0], {**DEFS[1], 'is_collection': True}, DEFS[2]]
        return DEFS
    monkeypatch.setattr(LE.OC, 'get_attributes', get_attributes)
    monkeypatch.setattr(CA, 'lookup_category', lambda _: {'pathRu': 'Бытовая техника/Воздуходувка'})
    calls = []
    def upstream(req, timeout=None):
        body = json.loads(req.data)
        assert body['model'] == 'qwen3.8-flash' and body['enable_thinking'] is False
        user = json.loads(body['messages'][1]['content'])
        assert user['current_title_ru'] == 'Воздуходувка'
        assert user['introduction'] == 'Ручная воздуходувка для клавиатуры.'
        assert user['category_path_ru'] == 'Бытовая техника/Воздуходувка'
        calls.append(body)
        if len(calls) == 5:
            raise urllib.error.HTTPError(req.full_url, 429, 'private upstream details', {}, io.BytesIO(b'private body'))
        reply = ({'hashtags_ru': ['#воздуходувка', '#для_уборки', '#для_дома']}
                 if 'hashtags_ru' in body['messages'][0]['content'] else {'sections': SECTIONS})
        return contextlib.closing(io.BytesIO(json.dumps({'choices': [{'message': {
            'content': json.dumps(reply, ensure_ascii=False)}}]}).encode()))
    monkeypatch.setattr(CA.urllib.request, 'urlopen', upstream)
    console_errors = []
    with pw.sync_playwright() as api, ThreadingHTTPServer(('127.0.0.1', 0), RS.Handler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        chrome = next((str(path) for path in (api.chromium.executable_path, which('chromium'),
                       which('google-chrome'), '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
                       if path and Path(path).is_file()), None)
        if not chrome:
            pytest.skip('本机未安装 Chromium')
        browser = api.chromium.launch(executable_path=chrome)
        try:
            page = browser.new_page(viewport={'width': 1440, 'height': 980})
            if not attrs_unavailable:
                with P.conn() as conn:
                    # 从待审列表 #2、#1、#3 的中间开始图审。
                    for sibling, updated in ((2, '2000-01-01'), (3, '2099-01-01')):
                        assets = copytree(env.parent, env.parent.with_name(f'product-{sibling}'))
                        rel = assets.relative_to(RS.ROOT)
                        metrics = {'spec_path': str(rel / env.name), 'assets_dir': str(rel)}
                        conn.execute('INSERT INTO products(query,ozon_id,state,metrics_json,created_at,updated_at) '
                                     "VALUES(?,?,'review_pending',?,?,?)",
                                     (f'商品 {sibling}', str(sibling), json.dumps(metrics), updated, updated))
            page.on('pageerror', lambda error: console_errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{server.server_port}/review?pid=1')
            rich = page.locator('#rich-content')
            tags = page.locator('#hashtags')
            tools = page.locator('#rich_content-tools')
            pw.expect(rich).to_be_visible()
            assert not calls
            assert page.locator('#description-tools').count() == 0
            page.locator('[name=ozon_title]').fill('Воздуходувка')
            page.locator('[name=description_ru]').fill('Ручная воздуходувка для клавиатуры.')
            if attrs_unavailable:
                before = env.read_bytes()
                pw.expect(page.locator('#attr-note')).to_contain_text('HTTP 401')
                for kind in ('tags', 'rich_content'):
                    copy_tools = page.locator(f'#{kind}-tools')
                    pw.expect(copy_tools.locator('[data-generate]')).to_be_enabled(timeout=2000)
                    copy_tools.locator('[data-generate]').click()
                    pw.expect(copy_tools.locator('.copy-suggestion')).to_be_visible()
                    pw.expect(copy_tools.locator('[data-apply]')).to_be_disabled()
                pw.expect(page.locator('#tags-tools [data-preview]')).to_contain_text('#воздуходувка')
                pw.expect(tools.locator('[data-preview] img')).to_have_count(1)
                pw.expect(rich).to_have_value('')
                pw.expect(tags).to_have_value('')
                pw.expect(page.locator('#enqueue')).to_be_disabled()
                assert env.read_bytes() == before and len(calls) == 2

                attrs_available = True
                page.locator('#retry-attrs').click()
                page.locator('#tags-tools [data-apply]').click()
                pw.expect(tags).to_have_value('#воздуходувка\n#для_уборки\n#для_дома')
                tools.locator('[data-apply]').click()
                assert RC.parse(rich.input_value())['content']
                assert env.read_bytes() == before and len(calls) == 2 and not console_errors
                return
            page.locator('#tags-tools [data-generate]').click()
            pw.expect(page.locator('#tags-tools .copy-suggestion')).to_be_visible()
            page.locator('#tags-tools [data-apply]').click()
            pw.expect(tags).to_have_value('#воздуходувка #для_уборки #для_дома')
            tools.locator('[data-generate]').click()
            pw.expect(tools.locator('.copy-suggestion')).to_be_visible()
            pw.expect(rich).to_have_value('')
            assert 'listing_edits' not in json.loads(env.read_text())
            pw.expect(tools.locator('[data-preview] img')).to_have_count(1)
            pw.expect(tools.locator('[data-preview] h4')).to_have_text(['Для уборки', 'Для клавиатуры'])
            tools.locator('[data-dismiss]').click()
            pw.expect(rich).to_have_value('')
            tools.locator('[data-generate]').click()
            pw.expect(tools.locator('.copy-suggestion')).to_be_visible()
            rich.fill('手动'); rich.fill('')
            tools.locator('[data-apply]').click()
            pw.expect(rich).to_have_value('')
            pw.expect(tools.locator('.copy-suggestion')).to_be_hidden()
            tools.locator('[data-generate]').click()
            pw.expect(tools.locator('.copy-suggestion')).to_be_visible()
            tools.locator('[data-apply]').click()
            generated = RC.parse(rich.input_value())
            first_image = generated['content'][0]['blocks'][0]['img']
            url = LE.listing_image_url(1, 'slot1.png', LE.image_revision(env.parent / 'slot1.png'))
            assert first_image == {'src': url, 'srcMobile': url}
            generated['content'][0]['blocks'][0]['text']['content'] = ['Проверено вручную.']
            final = json.dumps(generated, ensure_ascii=False, indent=2)
            rich.fill(final)
            page.locator('#rich-current summary').click()
            pw.expect(page.locator('#rich-current-preview')).to_contain_text('Проверено вручную.')
            tools.locator('[data-generate]').click()
            pw.expect(tools.locator('[role=status]')).to_contain_text('模型调用受限')
            pw.expect(rich).to_have_value(final)
            assert 'private' not in tools.inner_text()
            def save():
                with page.expect_navigation():
                    page.get_by_role('button', name='仅保存修改').click()
            save()
            pw.expect(rich).to_have_value(final)
            rich.fill(''); tags.fill(''); save()
            pw.expect(rich).to_have_value(''); pw.expect(tags).to_have_value('')
            attrs = json.loads(env.read_text())['listing_edits']['attributes']
            assert not any(a['id'] in (11254, 23171) for a in attrs)
            rich.fill(final); tags.fill('#для_дома')
            def enqueue():
                for name, value in {'length': '20', 'width': '10', 'height': '5', 'weight_g': '300', 'price_cny': '50'}.items():
                    page.locator(f'[name={name}]').fill(value)
                assert page.locator('#review-gallery').get_by_role('checkbox').count() == 0
                page.locator('[name=checked_copy]').check()
                with page.expect_navigation():
                    page.get_by_role('button', name='保存并加入上架队列').click()
            enqueue()
            for next_pid in ('3', '2'):
                pw.expect(page.locator('#listing-form [name=pid]')).to_have_value(next_pid)
                enqueue()
            with P.conn() as conn:
                assert conn.execute("SELECT COUNT(*) FROM products WHERE state='approved' AND offer_id IS NULL").fetchone()[0] == 3
            assert urlsplit(page.url).path == '/review'
            pw.expect(page.get_by_text('待审队列为空。', exact=False)).to_be_visible()
            capsys.readouterr()
            LW.list_product(1, dry_run=True)
            item = json.loads(capsys.readouterr().out)
            assert item['offer_id'] is None
            by_id = {a['id']: a['values'] for a in item['attributes']}
            assert by_id[11254] == [{'value': final}]
            assert by_id[4191] == [{'value': 'Ручная воздуходувка для клавиатуры.'}]
            assert by_id[23171] == [{'value': '#для_дома'}]
            assert len(calls) == 5 and not console_errors
        finally:
            browser.close()
            server.shutdown()


@pytest.mark.parametrize('problem, expected', [('unsupported', '不支持'), ('missing_image', '商品图')])
def test_rich_prerequisite_failure_makes_no_model_call(env, monkeypatch, problem, expected):
    monkeypatch.setattr(CA, 'lookup_category', lambda _: {'pathRu': 'Бытовая техника/Воздуходувка'})
    monkeypatch.setattr(LE.OC, 'get_attributes', lambda *_: DEFS if problem != 'unsupported' else DEFS[:2])
    monkeypatch.setattr(CA, 'suggest_listing_copy', lambda *args, **kwargs: pytest.fail('缺前提时不能调用模型'))
    if problem == 'missing_image':
        (env.parent / 'slot1.png').unlink()
    before = env.read_bytes()
    response = RS.copy_suggestion({'pid': ['1'], 'kind': ['rich_content']})
    assert expected in response['error']
    assert env.read_bytes() == before
