# -*- coding: utf-8 -*-
"""
domain_loop_resume.py - 崩溃续命快照 API（C6 HTTP 接线，bravo 2026-12-05）
组 collab_1796475853784_f0c0 · 计划 lp-20261205-205952 步骤2

标准路由注册表接线（routes/dispatcher.py 装饰器姿势，签名 fn(handler, path, parsed)）：
  GET  /api/loop/snapshots        枚举快照（新→旧，含 resume_ready/state）
  GET  /api/loop/resume/status    续跑台账尾部 + 看门狗状态
  POST /api/loop/resume           手动续跑 {snapshot, async, session_id, box_id}

零侵入：不触碰 agent_loop.py；消费者逻辑全部在 server/loop_resume.py。
模块被 import 时即完成注册（dispatcher.ensure_loaded 的自动发现清单里，
或由 api_dispatch_get 的 try-import 兜底触发）。
"""
import json
import os
import threading

from routes.dispatcher import route_get, route_post
from util_log import get_logger

log = get_logger('domain_loop_resume')

# 同步续跑单飞闸：同一快照同一时刻只允许一个同步 resume（防并发双跑）
_resume_inflight_lock = threading.Lock()
_resume_inflight = set()


def _send(handler, obj, code=200):
    body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
    handler.send_response(code)
    handler.send_header('Content-Type', 'application/json; charset=utf-8')
    handler.send_header('Content-Length', str(len(body)))
    handler.send_header('Cache-Control', 'no-store')
    handler.end_headers()
    handler.wfile.write(body)


def _query(parsed):
    """从 parsed 拿 query dict（键小写）。parsed 可能是 ParseResult 或 dict。"""
    try:
        from urllib.parse import parse_qs
        qs = getattr(parsed, 'query', '') or (parsed or {}).get('query', '')
        out = {}
        for k, v in (parse_qs(qs) or {}).items():
            out[k] = v[0] if v else ''
        return out
    except Exception:
        return {}


# ===== GET /api/loop/snapshots =====
@route_get('/api/loop/snapshots')
def _snapshots(handler, path, parsed):
    from loop_resume import enumerate_snapshots
    q = _query(parsed)
    try:
        limit = int(q.get('limit') or 50)
    except (TypeError, ValueError):
        limit = 50
    limit = max(1, min(200, limit))
    snaps = enumerate_snapshots(limit=limit)
    pending = sum(1 for s in snaps if s.get('state') == 'pending' and s.get('resume_ready'))
    _send(handler, {'ok': True, 'total': len(snaps), 'pending': pending, 'snapshots': snaps})


# ===== GET /api/loop/resume/status =====
@route_get('/api/loop/resume/status')
def _resume_status(handler, path, parsed):
    from loop_resume import _LEDGER
    tail = []
    try:
        if os.path.isfile(_LEDGER):
            with open(_LEDGER, 'r', encoding='utf-8', errors='replace') as f:
                lines = f.readlines()
            for ln in lines[-20:]:
                try:
                    tail.append(json.loads(ln))
                except ValueError:
                    continue
    except Exception:
        pass
    wd_alive = False
    try:
        import loop_resume as _lr
        t = getattr(_lr, '_wd_thread', None)
        wd_alive = bool(t is not None and t.is_alive())
    except Exception:
        pass
    # 【L2 2026-12-06 alpha·组 g02】快照子系统健康画像：B5 心跳自愈 + 运维面板共用
    snap_health = {}
    try:
        from loop_resume import snapshot_health
        snap_health = snapshot_health()
    except Exception as _e:
        snap_health = {'ok': False, 'error': str(_e)[:120]}
    _send(handler, {'ok': True, 'ledger_tail': tail, 'watchdog_alive': wd_alive,
                    'auto_env': os.environ.get('ZF_LOOP_RESUME_AUTO', '0'),
                    'snapshot_health': snap_health})


# ===== POST /api/loop/resume =====
@route_post('/api/loop/resume')
def _resume(handler, path, parsed):
    from loop_resume import resume_snapshot, find_snapshot
    body = {}
    try:
        body = handler._read_body() or {}
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}
    snap = str(body.get('snapshot') or '').strip()
    if not snap:
        _send(handler, {'ok': False, 'error': 'snapshot required (文件名或前缀)'}, 400)
        return
    run_async = body.get('async', True) is not False

    if not find_snapshot(snap):
        _send(handler, {'ok': False, 'error': 'snapshot not found', 'snapshot': snap}, 404)
        return

    ctx_extra = {}
    if body.get('session_id'):
        ctx_extra['_session_id'] = str(body.get('session_id'))
    if body.get('box_id'):
        ctx_extra['_box_id'] = str(body.get('box_id'))

    if not run_async:
        with _resume_inflight_lock:
            if snap in _resume_inflight:
                _send(handler, {'ok': False, 'error': 'resume already in flight',
                                'snapshot': snap}, 409)
                return
            _resume_inflight.add(snap)
        try:
            r = resume_snapshot(snap, ctx_extra=ctx_extra)
            _send(handler, r, 200 if r.get('ok') else 500)
        finally:
            with _resume_inflight_lock:
                _resume_inflight.discard(snap)
        return

    # 异步模式（默认）：后台线程跑，立即返回 dispatched
    def _work():
        try:
            r = resume_snapshot(snap, ctx_extra=ctx_extra)
            log.info('[resume async] %s -> %s' % (snap, 'ok' if r.get('ok') else r.get('error')))
        except Exception as ee:
            log.error('[resume async] %s crashed: %r' % (snap, ee))

    threading.Thread(target=_work, name='loop-resume-manual', daemon=True).start()
    _send(handler, {'ok': True, 'dispatched': True, 'snapshot': snap, 'mode': 'async'})
