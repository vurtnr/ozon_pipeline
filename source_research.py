#!/usr/bin/env python3
"""用户确认后的单品图文重搜；失败不替换货源，成功后必须重新选源。"""
import json
import os
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlparse

import imaging_queue as IQ
import pipeline as P
import selection_runner as SR
import sourcing_agent as SA
import config

_LOCK = threading.RLock()
_ACTIVE: set[int] = set()


class SourceSearchConflict(ValueError):
    """商品正在处理或已进入下游，不允许重新找货。"""


def _atomic_write(path: Path, payload) -> None:
    temporary = path.with_suffix(path.suffix + '.tmp')
    try:
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _row(c, pid):
    row = c.execute('SELECT * FROM products WHERE id=?', (pid,)).fetchone()
    if row is None:
        raise LookupError('商品不存在')
    return row, json.loads(row['metrics_json'] or '{}')


def _running(pid, record):
    if record.get('state') != 'running':
        return False
    owner = record.get('owner_pid')
    if owner == os.getpid():
        return pid in _ACTIVE
    if type(owner) is not int or owner <= 0:
        return False
    try:
        os.kill(owner, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def search_message(record: dict) -> str:
    message = record.get('message', '')
    if message == '图片识别或图搜未完成，原货源保留；请稍后重新图搜。':
        return '上次重新图搜失败，当时未记录具体原因。'
    return message


def status(pid: int) -> dict:
    with _LOCK, P.conn() as c:
        c.execute('BEGIN IMMEDIATE')
        _, metrics = _row(c, pid)
        record = metrics.get('source_search') or {}
        active = _running(pid, record)
        if record.get('state') == 'running' and not active:
            record = {**record, 'state': 'interrupted', 'message': '图搜已中断，原货源保留；请重新图搜。',
                      'updated_at': P.now()}
            metrics['source_search'] = record
            c.execute('UPDATE products SET metrics_json=? WHERE id=?',
                      (json.dumps(metrics, ensure_ascii=False), pid))
        return {'ok': True, 'pid': pid, 'state': record.get('state', 'idle'),
                'active': active, 'message': search_message(record)}


def start(pid: int) -> dict:
    with _LOCK, IQ._FLIGHT_LOCK, P.conn() as c:
        c.execute('BEGIN IMMEDIATE')
        row, metrics = _row(c, pid)
        if P.candidate_discarded(c, metrics, row['ozon_id']):
            raise SourceSearchConflict('此候选已放弃，请在原选品任务恢复。')
        if row['state'] not in ('scored', 'sourced') or pid in IQ._IN_FLIGHT:
            raise SourceSearchConflict('仅尚未生图的商品可重新图搜；已开始处理的商品不能改源。')
        if pid in _ACTIVE or _running(pid, metrics.get('source_search') or {}):
            raise SourceSearchConflict('此商品正在重新图搜，请等待完成。')
        run_id = metrics.get('run_id')
        run_dir = SR._run_dir(run_id)
        if SR.active_selection() == run_id:
            raise SourceSearchConflict('该选品任务仍在找货，请完成后再重新图搜。')
        candidates = json.loads((run_dir / 'candidates.json').read_text(encoding='utf-8'))['candidates']
        candidate = next((it for it in candidates if str(it.get('ozonId')) == str(row['ozon_id'])), None)
        if candidate is None:
            raise ValueError('选品快照缺少此商品，无法核对原图。')
        if not str(row['ozon_id']).isdigit():
            raise ValueError('原商品编号无效，无法保存图搜轨迹。')
        image = (candidate.get('source_metrics') or {}).get('imageUrl') or candidate.get('imageUrl')
        if not isinstance(image, str) or urlparse(image).scheme not in ('http', 'https'):
            raise ValueError('没有有效的原商品图片，无法重新图搜。')
        metrics['source_search'] = {'state': 'running', 'owner_pid': os.getpid(),
                                    'message': '正在识别原商品图并重新搜索货源…',
                                    'started_at': P.now(), 'updated_at': P.now()}
        c.execute('UPDATE products SET metrics_json=?,updated_at=? WHERE id=?',
                  (json.dumps(metrics, ensure_ascii=False), P.now(), pid))
        c.commit()
        _ACTIVE.add(pid)
        try:
            threading.Thread(target=_search, args=(pid, run_dir, str(row['ozon_id']), candidate, image),
                             name=f'source-search-{pid}', daemon=True).start()
        except Exception:
            _ACTIVE.discard(pid)
            _fail(pid, '无法启动图搜，请重新尝试。')
            raise RuntimeError('无法启动图搜，请重新尝试。') from None
    return status(pid)


def _fail(pid, message):
    with _LOCK, P.conn() as c:
        c.execute('BEGIN IMMEDIATE')
        _, metrics = _row(c, pid)
        if (metrics.get('sourcing') or {}).get('url'):
            message = message.rstrip('。') + '。原货源保留。'
        metrics['source_search'] = {**metrics.get('source_search', {}), 'state': 'failed',
                                    'message': message, 'updated_at': P.now()}
        c.execute('UPDATE products SET metrics_json=?,updated_at=? WHERE id=?',
                  (json.dumps(metrics, ensure_ascii=False), P.now(), pid))


@config.operation()
def _search(pid, run_dir, ozon_id, candidate, image):
    try:
        with tempfile.TemporaryDirectory(prefix='source-search-') as tmp:
            result = SA.search_trace(image, Path(tmp))
        if not result.get('ok'):
            message = SR.sourcing_failure_message(str(result.get('error') or ''))
            _fail(pid, message)
            return
        entry = {'query': candidate.get('query') or candidate.get('title'), 'ozonId': ozon_id,
                 'ozonImage': image, **result}
        trace = entry.pop('trace', {})
        with _LOCK, P.conn() as c:
            c.execute('BEGIN IMMEDIATE')
            row, metrics = _row(c, pid)
            if row['state'] not in ('scored', 'sourced'):
                raise SourceSearchConflict('商品已开始后续处理，未替换货源。')
            trace_dir = run_dir / 'image-search-trace'
            trace_dir.mkdir(exist_ok=True)
            paths = (run_dir / 'sourcing.json', run_dir / 'source-selection.json', trace_dir / f'{ozon_id}.json')
            originals = {path: path.read_bytes() if path.exists() else None for path in paths}
            report = json.loads(originals[paths[0]] or b'[]')
            selections = json.loads(originals[paths[1]] or b'[]')
            report = [it for it in report if str(it.get('ozonId')) != ozon_id] + [entry]
            selections = [it for it in selections if str(it.get('ozonId')) != ozon_id] + [
                {'ozonId': ozon_id, 'status': 'awaiting_choice', 'issues': []}]
            # ponytail: 短 SQLite 写事务串行合并同一任务的快照；多商品重搜不覆盖彼此结果。
            try:
                metrics.pop('source_identity', None)
                _atomic_write(paths[0], report)
                _atomic_write(paths[1], selections)
                _atomic_write(paths[2], {'ozonId': ozon_id, **trace})
                metrics.pop('sourcing', None)
                metrics['source_search'] = {**metrics['source_search'], 'state': 'succeeded',
                                            'message': '图搜完成，请重新选择货源。', 'updated_at': P.now()}
                c.execute("UPDATE products SET state='scored',metrics_json=?,updated_at=? WHERE id=?",
                          (json.dumps(metrics, ensure_ascii=False), P.now(), pid))
                P._event(c, pid, row['state'], 'scored', '用户重新图搜完成，已清除旧选源，等待重新选择货源')
                c.commit()
            except Exception:
                for path, content in originals.items():
                    if content is None:
                        path.unlink(missing_ok=True)
                    else:
                        _atomic_write(path, json.loads(content))
                raise
    except Exception:
        _fail(pid, '重新图搜未完成，请检查网络和服务配置后重试。')
    finally:
        with _LOCK:
            _ACTIVE.discard(pid)
