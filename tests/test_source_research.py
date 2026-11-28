"""单品重新图搜的用户边界：确认、隔离、失败保留、重新选源及并发保护。"""
import io
import json
from threading import Event
from time import sleep
from urllib.parse import urlencode

import pytest

import imaging_queue as IQ
import pipeline as P
import review_server as RS
import source_research as SEARCH


@pytest.fixture
def source_run(tmp_path, monkeypatch):
    monkeypatch.setattr(P, 'DB', tmp_path / 'pipeline.db')
    monkeypatch.setattr(RS.SR, 'DATA', tmp_path / 'data')
    monkeypatch.setattr(SEARCH, '_ACTIVE', set())
    monkeypatch.setattr(IQ, '_IN_FLIGHT', set())
    monkeypatch.setattr(RS.SR, '_ACTIVE_RUN_ID', None)
    run = tmp_path / 'data/runs/r1'
    run.mkdir(parents=True)
    monkeypatch.setattr(RS, '_BATCH', {})
    image = 'https://ir.ozone.ru/original-scale.jpg'
    old = {'url': 'https://detail.1688.com/offer/111.html', 'imageUrl': 'https://img/beer.jpg',
           'price': 6, 'similarity': 0.9, 'quantityBegin': 1, 'title': '啤酒杯'}
    candidates = [{'ozonId': '1', 'query': 'Весы', 'imageUrl': 'https://img/wrong-wrapper.jpg',
                   'source_metrics': {'imageUrl': image}}, {'ozonId': '2', 'imageUrl': image}]
    (run / 'candidates.json').write_text(json.dumps({'candidates': candidates}))
    (run / 'sourcing.json').write_text(json.dumps([
        {'ozonId': str(i), 'ok': True, 'suppliers': [old]} for i in (1, 2)]))
    (run / 'source-selection.json').write_text(json.dumps([
        {'ozonId': str(i), 'status': 'selected', 'offer_url': old['url']} for i in (1, 2)]))
    with P.conn() as c:
        c.executescript(P.SCHEMA)
        for pid in (1, 2):
            c.execute('INSERT INTO products(id,query,ozon_id,state,metrics_json,created_at,updated_at)'
                      ' VALUES(?,?,?,\'sourced\',?,?,?)',
                      (pid, 'Весы', str(pid), json.dumps({'run_id': 'r1', 'sourcing': old}), P.now(), P.now()))
    return run, image, old


def request(method, path, fields=None, authorized=True):
    handler = object.__new__(RS.Handler)
    handler.path = path
    body = urlencode(fields or {}).encode()
    handler.headers = {'Content-Length': str(len(body))}
    if authorized:
        handler.headers['X-Review-Action'] = 'source-search'
    handler.rfile = io.BytesIO(body)
    result = {}
    handler._send = lambda data, ctype=None, code=200, **kwargs: result.update(code=code, body=json.loads(data))
    getattr(handler, 'do_' + method)()
    return result


def test_confirmed_research_keeps_siblings_and_requires_new_source_choice(source_run, monkeypatch):
    run, image, old = source_run
    gate, called, finished = Event(), Event(), Event()
    new = {**old, 'url': 'https://detail.1688.com/offer/222.html', 'title': '电子厨房秤'}
    seen = []

    def search(original, tmp):
        seen.append(original)
        called.set()
        assert gate.wait(5)
        return {'ok': True, 'suppliers': [new], 'vl_description': '图片是电子厨房秤',
                'vl_keyword': '电子厨房秤', 'trace': {'request': {'image': original, 'query': '电子厨房秤'}}}

    real_search = SEARCH._search
    def worker(*args):
        try:
            real_search(*args)
        finally:
            finished.set()

    monkeypatch.setattr(SEARCH.SA, 'search_trace', search)
    monkeypatch.setattr(SEARCH, '_search', worker)
    endpoint = '/api/products/1/source-search'
    assert request('POST', endpoint, {'confirm': 'search'}, authorized=False)['code'] == 403
    assert request('POST', endpoint)['code'] == 400
    assert seen == []
    sibling_before = json.loads((run / 'sourcing.json').read_text())[1]
    try:
        assert request('POST', endpoint, {'confirm': 'search'})['code'] == 202
        assert called.wait(3)
        assert request('POST', endpoint, {'confirm': 'search'})['code'] == 409
        assert request('GET', endpoint)['body']['active'] is True
        assert request('POST', '/api/products/1/source-choice', {'offer_url': old['url']})['code'] == 409
        assert 'error' in IQ.imagine_product(1)
        assert request('POST', '/api/products/1/imagine')['code'] == 409
    finally:
        gate.set()
        assert finished.wait(5)
    assert seen == [image]
    assert request('GET', endpoint)['body']['state'] == 'succeeded'
    report = {it['ozonId']: it for it in json.loads((run / 'sourcing.json').read_text())}
    assert report['2'] == sibling_before
    assert report['1']['suppliers'] == [new]
    with P.conn() as c:
        row = c.execute('SELECT state,metrics_json FROM products WHERE id=1').fetchone()
    assert row['state'] == 'scored' and 'sourcing' not in json.loads(row['metrics_json'])
    assert request('POST', '/api/products/1/source-choice', {'offer_url': old['url']})['code'] == 400
    assert request('POST', '/api/products/1/source-choice', {'offer_url': new['url']})['code'] == 200
    with P.conn() as c:
        row = c.execute('SELECT state,metrics_json FROM products WHERE id=1').fetchone()
    assert row['state'] == 'sourced' and json.loads(row['metrics_json'])['sourcing']['url'] == new['url']


def test_failed_research_preserves_original_choices_and_reports_failure(source_run, monkeypatch):
    run, _, old = source_run
    finished = Event()
    before = {name: (run / name).read_bytes() for name in ('sourcing.json', 'source-selection.json')}
    monkeypatch.setattr(SEARCH.SA, 'search_trace', lambda *_: {'ok': False, 'error': 'private upstream secret'})
    real_search = SEARCH._search
    def worker(*args):
        try:
            real_search(*args)
        finally:
            finished.set()
    monkeypatch.setattr(SEARCH, '_search', worker)
    endpoint = '/api/products/1/source-search'
    assert request('POST', endpoint, {'confirm': 'search'})['code'] == 202
    assert finished.wait(5)
    state = request('GET', endpoint)['body']
    assert state['state'] == 'failed' and not state['active'] and 'private' not in state['message']
    for name, content in before.items():
        assert (run / name).read_bytes() == content
    with P.conn() as c:
        row = c.execute('SELECT state,metrics_json FROM products WHERE id=1').fetchone()
    assert row['state'] == 'sourced' and json.loads(row['metrics_json'])['sourcing'] == old


def test_research_reports_unusable_1688_authorization_before_vision(source_run, monkeypatch):
    run, _, old = source_run
    before = {name: (run / name).read_bytes() for name in ('sourcing.json', 'source-selection.json')}
    monkeypatch.setenv('ALI_1688_AK', 'invalid-test-value')
    monkeypatch.setattr(SEARCH.SA, 'vl_describe', lambda *_: {'ok': False, 'error': 'vision was called'})
    endpoint = '/api/products/1/source-search'
    assert request('POST', endpoint, {'confirm': 'search'})['code'] == 202
    for _ in range(250):
        state = request('GET', endpoint)['body']
        if state['state'] != 'running':
            break
        sleep(0.02)
    assert state['state'] == 'failed'
    assert state['message'] == '1688 找货授权未配置或不可用，请完成 1688 授权后重新图搜。原货源保留。'
    for name, content in before.items():
        assert (run / name).read_bytes() == content
    with P.conn() as c:
        row = c.execute('SELECT state,metrics_json FROM products WHERE id=1').fetchone()
        assert row['state'] == 'sourced' and json.loads(row['metrics_json'])['sourcing'] == old


def test_research_cannot_rewind_downstream_or_imaging_reserved_product(source_run):
    with P.conn() as c:
        c.execute("UPDATE products SET state='review_pending' WHERE id=1")
    assert request('POST', '/api/products/1/source-search', {'confirm': 'search'})['code'] == 409
    IQ._IN_FLIGHT.add(2)
    try:
        assert request('POST', '/api/products/2/source-search', {'confirm': 'search'})['code'] == 409
    finally:
        IQ._IN_FLIGHT.discard(2)
    from types import SimpleNamespace
    RS._BATCH['r1'] = {'thread': SimpleNamespace(is_alive=lambda: True), 'pids': [2], 'results': {}}
    assert request('POST', '/api/products/2/source-search', {'confirm': 'search'})['code'] == 409


def test_refresh_reports_interrupted_search_without_repeating_external_requests(source_run, monkeypatch):
    _, _, old = source_run
    with P.conn() as c:
        row = c.execute('SELECT metrics_json FROM products WHERE id=1').fetchone()
        metrics = json.loads(row['metrics_json'])
        metrics['source_search'] = {'state': 'running', 'owner_pid': -1}
        c.execute('UPDATE products SET metrics_json=? WHERE id=1', (json.dumps(metrics),))
    monkeypatch.setattr(SEARCH.SA, 'search_trace', lambda *_: pytest.fail('刷新不能再次请求图搜'))
    response = request('GET', '/api/products/1/source-search')
    assert response['body']['state'] == 'interrupted' and not response['body']['active']
    with P.conn() as c:
        metrics = json.loads(c.execute('SELECT metrics_json FROM products WHERE id=1').fetchone()[0])
    assert metrics['sourcing'] == old


@pytest.mark.parametrize('active', [False, True])
def test_completed_image_batch_does_not_hide_newly_reselected_product(source_run, active):
    from types import SimpleNamespace
    with P.conn() as c:
        c.execute('UPDATE products SET state=? WHERE id=1', ('imaging' if active else 'review_pending',))
    RS._BATCH['r1'] = {'thread': SimpleNamespace(is_alive=lambda: active),
                       'pids': [1], 'results': {} if active else {1: None}, 'active': 1 if active else None}
    response = request('GET', '/api/runs/r1/queue-status')['body']
    eligible = {it['pid'] for it in response['items']
                if it['state'] == 'sourced' and it['has_source'] and not it['source_search_active']}
    assert eligible == {2}, '旧批次完成后，新选定货源的商品仍需能加入下一批生图'
    assert next(it for it in response['items'] if it['pid'] == 2)['queued'] is False


def test_terminal_result_cannot_start_again_before_previous_worker_releases(source_run, monkeypatch):
    from types import SimpleNamespace
    with P.conn() as c:
        metrics = json.loads(c.execute('SELECT metrics_json FROM products WHERE id=1').fetchone()[0])
        metrics['source_search'] = {'state': 'failed'}
        c.execute('UPDATE products SET metrics_json=? WHERE id=1', (json.dumps(metrics),))
    SEARCH._ACTIVE.add(1)
    monkeypatch.setattr(SEARCH.threading, 'Thread', lambda **kwargs: SimpleNamespace(start=lambda: None))
    try:
        assert request('POST', '/api/products/1/source-search', {'confirm': 'search'})['code'] == 409
    finally:
        SEARCH._ACTIVE.discard(1)
