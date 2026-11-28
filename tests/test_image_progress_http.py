"""生图进度在进程重启和页面刷新后的HTTP恢复契约。"""
import json

import imaging_queue as IQ
import pipeline as P
import review_server as RS


def test_queue_and_product_progress_survive_missing_in_memory_batch(tmp_path, monkeypatch):
    monkeypatch.setattr(P, 'DB', tmp_path / 'pipeline.db')
    monkeypatch.setattr(RS, '_BATCH', {})
    monkeypatch.setattr(IQ, '_IN_FLIGHT', {2})
    with P.conn() as c:
        c.executescript(P.SCHEMA)
        for pid, state, metrics in [
            (1, 'review_pending', {'run_id': 'r1', 'images': [f'slot{i}.png' for i in range(1, 10)]}),
            (2, 'imaging', {'run_id': 'r1', 'imaging_progress': {
                'stage': 'images', 'completed': 3, 'total': 9, 'failed': 1}}),
        ]:
            c.execute('INSERT INTO products(id,query,ozon_id,state,metrics_json,created_at,updated_at)'
                      ' VALUES(?,?,?,?,?,?,?)', (pid, 'q', str(pid), state, json.dumps(metrics), P.now(), P.now()))
    def get(path):
        handler = object.__new__(RS.Handler)
        handler.path = path
        sent = {}
        handler._send = lambda data, ctype=None, code=200, **kw: sent.update(code=code, payload=json.loads(data))
        handler.do_GET()
        assert sent['code'] == 200
        return sent['payload']
    queue = get('/api/runs/r1/queue-status')
    assert {item['pid'] for item in queue['items']} == {1, 2}
    assert queue['review_pending_total'] == 1
    assert queue['progress']['completed_products'] == 1
    assert queue['progress']['completed_images'] == 12
    assert queue['progress']['failed_images'] == 1
    assert 0 < queue['progress']['percent'] < 100
    current = get('/api/products/2/stage')['progress']
    assert current['stage'] == 'images' and (current['completed'], current['total'], current['failed']) == (3, 9, 1)
