"""导入后审核/在售读回：原任务 + 官方商品资料对账，独立显示导入、审核、在售；只读不重提。

全部使用临时 SQLite 与替身 Seller API/CDN，不触网、不写真实店铺。覆盖：imported 后拒审、
审核通过零库存、店铺/货号/商品 ID 不一致、刷新绝不重提、可售证据与版本冲突、回执严重错误优先判拒。
"""
import hashlib
import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import listing_view as LV
import listing_worker as LW
import ozon_client as OC
import pipeline as P
from test_listing_edit import env  # noqa: F401  (临时 DB/spec/店铺配置夹具)


OFFER = 'OZP1-000000000003'
PID = 7154790564
TASK = 6146484879
SHOP = '123'


def _seed(pid=1, *, stage='imported', product_id=PID, offer=OFFER, shop=SHOP, task_id=TASK,
          submitted=None, known=True):
    """直接在临时库落一条发布记录，绕过媒体验收夹具，专注读回契约。"""
    with P.conn() as c:
        m = json.loads(c.execute('SELECT metrics_json FROM products WHERE id=?', (pid,)).fetchone()[0])
        listing = {'stage': stage, 'task_id': task_id, 'offer_id': offer, 'offer_shop': shop,
                   'offer_attempt': 1, 'ever_submitted': True}
        if known:
            listing['product_id'] = product_id
            m['ozon_product_id'] = product_id
        if submitted is not None:
            listing['submitted_card'] = submitted
        m['listing'] = listing
        state = 'listed' if stage == 'imported' else 'approved'
        c.execute('UPDATE products SET state=?,offer_id=?,offer_shop=?,metrics_json=? WHERE id=?',
                  (state, offer, shop, json.dumps(m, ensure_ascii=False), pid))


def _record(pid=1):
    with P.conn() as c:
        row = c.execute('SELECT * FROM products WHERE id=?', (pid,)).fetchone()
    return row, json.loads(row['metrics_json'] or '{}')


def _details(product_id=PID, offer=OFFER, **over):
    item = {'id': product_id, 'offer_id': offer, 'description_category_id': 17039638, 'type_id': 970692078,
            'images': ['https://ir.ozone.ru/s3/multimedia-1-l/wc1000/a.jpg'], 'primary_image': [],
            'statuses': {'moderate_status': 'approved', 'validation_status': 'success', 'is_created': True,
                         'status_name': 'В продаже', 'status_updated_at': '2026-11-28T09:16:29Z'},
            'errors': [], 'visibility_details': {'has_price': True, 'has_stock': True},
            'availabilities': [{'availability': 'AVAILABLE'}],
            'stocks': {'has_stock': True, 'stocks': [{'present': 5, 'reserved': 0, 'sku': 1, 'source': 'rfbs'}]},
            'price': '83.31', 'currency_code': 'CNY',
            'sources': [{'shipment_type': 'SHIPMENT_TYPE_REAL_FBS'}], 'is_archived': False}
    item.update(over)
    return item


def _receipt(status='imported', product_id=PID, offer=OFFER, errors=()):
    return {'offer_id': offer, 'status': status, 'product_id': product_id, 'errors': list(errors)}


def _mock(monkeypatch, receipt, details, calls):
    def post(path, body):
        calls.append(path)
        if path == '/v1/product/import/info':
            return {'result': {'items': [receipt] if receipt else []}}
        if path == '/v3/product/info/list':
            if isinstance(details, Exception):
                raise details
            return {'items': details}
        raise AssertionError(f'读回不应调用写入口或未知接口：{path}')
    monkeypatch.setattr(LW.OC, '_post', post)


def _wait_idle(pid=1, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not LW.publication_status(pid)['active']:
            return
        time.sleep(0.005)
    pytest.fail('读回线程未在超时内结束')


def test_imported_then_declined_keeps_binding_and_never_reimports(env, monkeypatch):
    _seed()
    calls = []
    decline = [{'code': 'DESCRIPTION_DECLINE', 'level': 'error', 'attribute_id': 8229}]
    _mock(monkeypatch, _receipt(errors=decline),
          [_details(statuses={'moderate_status': 'declined', 'validation_status': 'success',
                              'is_created': False, 'status_name': 'Не продаётся'},
                    errors=[{'code': 'DESCRIPTION_DECLINE', 'level': 'ERROR_LEVEL_ERROR',
                             'texts': {'message': '商品照片与其类型不符'}}],
                    visibility_details={'has_price': True, 'has_stock': False})], calls)
    status = LW.publication_status(1)
    assert status['can_refresh'] is True and status['can_publish'] is False
    assert LW._check_import(1, wait=False)['product_id'] == PID
    row, m = _record()
    assert row['state'] == 'listed' and row['offer_id'] == OFFER and row['offer_shop'] == SHOP
    assert m['ozon_product_id'] == PID and m['listing']['stage'] == 'imported'
    assert m['listing']['task_id'] == TASK
    rb = m['listing']['readback']
    assert rb['moderation'] == 'declined' and rb['sale'] == 'not_selling'
    assert any(e['code'] == 'DESCRIPTION_DECLINE' for e in rb['errors'])
    assert calls == ['/v1/product/import/info', '/v3/product/info/list']  # 绝不重提
    label, note = LV.status(row, m)[1:]
    assert '审核拒绝' in label and 'DESCRIPTION_DECLINE' in note


def test_approved_zero_stock_is_not_selling(env, monkeypatch):
    _seed()
    calls = []
    _mock(monkeypatch, _receipt(),
          [_details(visibility_details={'has_price': True, 'has_stock': False},
                    availabilities=[], stocks={'stocks': [{'present': 0, 'reserved': 0}]})], calls)
    LW._check_import(1, wait=False)
    rb = _record()[1]['listing']['readback']
    assert rb['moderation'] == 'approved' and rb['sale'] == 'ready'
    label, note = LV.status(*_record())[1:]
    assert '审核通过' in label and '未在售' in label


def test_selling_needs_positive_availability_evidence(env, monkeypatch):
    _seed()
    # 有 AVAILABLE + 价格 + 库存 → 在售
    _mock(monkeypatch, _receipt(), [_details()], [])
    LW._check_import(1, wait=False)
    assert _record()[1]['listing']['readback']['sale'] == 'selling'
    # 缺 availabilities（无权威可售证据）→ 未核实，不能仅凭价格库存认定在售
    _seed()
    _mock(monkeypatch, _receipt(), [_details(availabilities=[])], [])
    LW._check_import(1, wait=False)
    assert _record()[1]['listing']['readback']['sale'] == 'unknown'
    # 明确 HIDDEN → 审核通过但未在售
    _seed()
    _mock(monkeypatch, _receipt(), [_details(availabilities=[{'availability': 'HIDDEN'}])], [])
    LW._check_import(1, wait=False)
    assert _record()[1]['listing']['readback']['sale'] == 'ready'


def test_offer_mismatch_preserves_binding(env, monkeypatch):
    _seed()
    calls = []
    _mock(monkeypatch, _receipt(), [_details(offer='OZP1-000000000099')], calls)
    result = LW._check_import(1, wait=False)
    assert result['readback'] is False
    row, m = _record()
    assert row['offer_id'] == OFFER and m['ozon_product_id'] == PID
    assert m['listing']['stage'] == 'imported'
    assert '货号与本地绑定不一致' in m['listing']['readback_error']
    assert 'readback' not in m['listing'] or not m['listing'].get('readback', {}).get('moderation') == 'approved'


def test_product_id_mismatch_preserves_binding(env, monkeypatch):
    _seed()
    _mock(monkeypatch, _receipt(), [_details(product_id=9999999)], [])
    result = LW._check_import(1, wait=False)
    assert result['readback'] is False
    row, m = _record()
    assert m['ozon_product_id'] == PID and row['offer_id'] == OFFER
    assert '本店商品 ID' in m['listing']['readback_error']


def test_receipt_product_id_mismatch_preserves_binding(env, monkeypatch):
    _seed()
    _mock(monkeypatch, _receipt(product_id=8888888), [_details()], [])
    result = LW._check_import(1, wait=False)
    assert result['readback'] is False
    assert _record()[1]['ozon_product_id'] == PID
    assert '本店商品 ID 与已导入记录不一致' in _record()[1]['listing']['readback_error']


def test_shop_mismatch_blocks_refresh(env, monkeypatch):
    _seed(shop='999')
    _mock(monkeypatch, _receipt(), [_details()], [])
    with pytest.raises(LW.ListingConflict):
        LW._check_import(1, wait=False)
    assert _record()[1]['ozon_product_id'] == PID  # 绑定不被覆盖


def test_receipt_serious_errors_decline_even_if_details_fail(env, monkeypatch):
    _seed()
    calls = []
    decline = [{'code': 'DESCRIPTION_DECLINE', 'level': 'error'}]
    _mock(monkeypatch, _receipt(errors=decline), OC.OzonAPIError('offline'), calls)
    result = LW._check_import(1, wait=False)
    assert result['readback'] is False
    row, m = _record()
    assert row['state'] == 'listed' and m['ozon_product_id'] == PID
    rb = m['listing']['readback']
    assert rb['moderation'] == 'declined' and rb['sale'] == 'not_selling'
    assert any(e['code'] == 'DESCRIPTION_DECLINE' for e in rb['errors'])
    assert m['listing']['readback_error']
    assert '/v3/product/import' not in calls


def test_version_conflict_blocks_confirmed_selling(env, monkeypatch):
    sha = hashlib.sha256(b'reviewed-bytes').hexdigest()
    submitted = {'description_category_id': 17039638, 'type_id': 970692078,
                 'images': [f'https://bucket.oss.example/ozon-listing/1/{sha}/slot1.png'],
                 'primary_image': f'https://bucket.oss.example/ozon-listing/1/{sha}/slot1.png'}
    _seed(submitted=submitted)
    monkeypatch.setattr(LW, '_cdn_identity', lambda url: hashlib.sha256(b'different-bytes').hexdigest())
    # 平台审核通过且可售，但媒体与已审版本不一致 → 显示平台原审核，业务不计已确认在售
    _mock(monkeypatch, _receipt(), [_details()], [])
    LW._check_import(1, wait=False)
    rb = _record()[1]['listing']['readback']
    assert rb['moderation'] == 'approved' and rb['media_match'] == 'mismatch'
    assert rb['sale'] == 'unknown'
    # 类目不一致同样阻断已确认在售
    _seed(submitted=submitted)
    _mock(monkeypatch, _receipt(), [_details(description_category_id=17028714)], [])
    LW._check_import(1, wait=False)
    rb = _record()[1]['listing']['readback']
    assert rb['category_match'] is False and rb['sale'] == 'unknown'


def test_explicit_primary_is_combined_with_ordered_secondary_images(env, monkeypatch):
    main = 'https://ir.ozone.ru/s3/main.png'
    gallery = ['https://ir.ozone.ru/s3/side.png', 'https://ir.ozone.ru/s3/back.png']
    _seed(submitted={'description_category_id': 17039638, 'type_id': 970692078,
                     'primary_image': main, 'images': gallery})
    _mock(monkeypatch, _receipt(), [_details(primary_image=[main], images=gallery)], [])
    LW._check_import(1, wait=False)
    facts = _record()[1]['listing']['readback']
    assert facts['primary_match'] == 'matched' and facts['media_match'] == 'matched'
    assert facts['images'] == [main, *gallery] and facts['sale'] == 'selling'


def test_legacy_without_snapshot_reports_platform_sale(env, monkeypatch):
    _seed(submitted=None)
    _mock(monkeypatch, _receipt(), [_details()], [])
    LW._check_import(1, wait=False)
    rb = _record()[1]['listing']['readback']
    assert rb['sale'] == 'selling' and rb['media_match'] == 'unknown'
    assert rb['category_match'] is None


def test_first_import_immediate_readback_keeps_product_id_contract(env, monkeypatch):
    _seed(stage='submitted', known=False)  # 首次导入前：尚无本店商品 ID
    calls = []
    _mock(monkeypatch, _receipt(), [_details()], calls)
    assert LW._check_import(1, wait=False) == {'product_id': PID}
    row, m = _record()
    assert row['state'] == 'listed' and m['ozon_product_id'] == PID
    assert m['listing']['stage'] == 'imported'
    assert m['listing']['readback']['moderation'] == 'approved'  # 立即尽力读回
    assert '/v3/product/import' not in calls


def test_first_import_readback_failure_keeps_success(env, monkeypatch):
    _seed(stage='submitted', known=False)
    _mock(monkeypatch, _receipt(), OC.OzonAPIError('offline'), [])
    assert LW._check_import(1, wait=False) == {'product_id': PID}  # 落账成功不受读回失败影响
    row, m = _record()
    assert row['state'] == 'listed' and m['ozon_product_id'] == PID
    assert m['listing']['stage'] == 'imported' and m['listing']['readback_error']


def test_refresh_via_start_listing_never_reimports(env, monkeypatch):
    _seed()
    calls = []
    _mock(monkeypatch, _receipt(), [_details()], calls)
    for _ in range(2):
        assert LW.start_listing(1, refresh=True, expected_task_id=TASK)['ok'] is True
        _wait_idle()
    assert '/v3/product/import' not in calls
    assert calls.count('/v1/product/import/info') == 2
    row, m = _record()
    assert (row['offer_id'], row['offer_shop']) == (OFFER, SHOP)
    assert m['ozon_product_id'] == PID
    assert m['listing']['readback']['sale'] == 'selling'


def test_media_reuses_content_sha_and_restricts_cdn(env, monkeypatch):
    data = b'image-bytes'
    sha = hashlib.sha256(data).hexdigest()

    class _Resp:
        def read(self, n):
            return data[:n]

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class _Opener:
        def __init__(self):
            self.calls = []

        def open(self, req, timeout=None):
            self.calls.append(req.full_url)
            return _Resp()

    opener = _Opener()
    monkeypatch.setattr(LW, '_CDN_OPENER', opener)
    assert LW._content_sha(f'https://bucket.oss.example/ozon-listing/1/{sha}/slot1.png') == sha
    assert LW._cdn_identity('https://ir.ozone.ru/s3/x.jpg') == sha
    assert opener.calls == ['https://ir.ozone.ru/s3/x.jpg']
    # 非 Ozon CDN / 非 HTTPS 一律拒绝，且不发起请求
    assert LW._cdn_identity('https://evil.example/x.jpg') is None
    assert LW._cdn_identity('http://ir.ozone.ru/x.jpg') is None
    assert opener.calls == ['https://ir.ozone.ru/s3/x.jpg']
    # 提交 URL 含已审 SHA，CDN 字节一致 → matched（不下载提交图）
    assert LW._compare_image(f'https://bucket.oss.example/ozon-listing/1/{sha}/slot1.png',
                             'https://ir.ozone.ru/s3/x.jpg') == 'matched'


def test_chinese_interface_distinguishes_moderation_and_sale(env, monkeypatch):
    _seed()
    _mock(monkeypatch, _receipt(),
          [_details(statuses={'moderate_status': 'declined', 'validation_status': 'success',
                              'is_created': False, 'status_name': 'Не продаётся'},
                    errors=[{'code': 'DESCRIPTION_DECLINE', 'level': 'ERROR_LEVEL_ERROR',
                             'texts': {'message': '照片不符'}}])], [])
    LW._check_import(1, wait=False)
    row, m = _record()
    publication = LW.publication_status(1)
    spec = json.loads((LW.ROOT / m['spec_path']).read_text(encoding='utf-8'))
    page = LV.render_saved(row, m, spec, [], [], publication)
    assert '审核拒绝' in page and 'DESCRIPTION_DECLINE' in page
    assert '平台审核与在售状态' in page and '读回审核与在售状态' in page
    assert publication['can_refresh'] is True and publication['can_publish'] is False
