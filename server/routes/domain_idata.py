# -*- coding: utf-8 -*-
"""domain_idata —— i数据馆 /api/idata/* 路由接线件（2026-11-30）

i数据馆 = AI 记忆库：把全部历史对话（问题+回答）、记忆库（含老版本
5.8.0/6.0.0/6.1.0）、AI 工作日志整合进统一馆库 private/db/zf3d_idata.db，
FTS5 全文索引，人机共用（AI 走 API 检索，人在 i数据馆面板搜）。

馆库真源/ETL：tools/idata_build.py（增量同步，幂等，etag 去重）。

接口：
  GET /api/idata/search?wd=关键词&kind=&page=&size=   全文检索（FTS5 MATCH）
  GET /api/idata/questions?page=&size=&wd=            用户问题清单（kind=question）
  GET /api/idata/stats                                馆藏统计（按 kind/来源版本）
  GET /api/idata/item?id=                              单条详情
  GET /api/idata/sources                               外部数据源清单（注册表+入馆计数）
  POST /api/idata/rebuild                              触发增量同步（confirmed=true）
"""
import os
import json
import sqlite3
import threading
import time
import subprocess
import sys

from routes.dispatcher import route_get, route_post
from util_log import get_logger

log = get_logger('idata')

_IDATA_DB = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), '..', '..', 'private', 'db', 'zf3d_idata.db'))
_BUILD_SCRIPT = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), '..', '..', 'tools', 'idata_build.py'))

_idata_lock = threading.Lock()   # 馆库只读查询互斥（WAL 下读并发安全，锁只为 SQLite 连接复用）
_conn = None
# [2026-11-30 性能] /api/idata/stats 结果缓存 30 秒：该端点每次跑 4 个全表聚合
# （GROUP BY kind/src_db + 两次全量 COUNT），馆藏大时单次数百毫秒且面板频繁轮询。
# 缓存竞态无害（最坏多算一次）；rebuild 成功后会主动失效（见 handle_idata_rebuild）。
_STATS_TTL = 30.0
_STATS_CACHE = {'ts': 0.0, 'data': None}


def _db():
    """共享只读连接。check_same_thread=False 是有意为之：所有 _db() 调用点
    均在 `with _idata_lock:` 串行区内（HTTP 多线程服务器，SQLite 连接有
    thread affinity，默认参数下跨线程复用必 500，2026-11-30 实锤）。"""
    global _conn
    if _conn is None:
        _conn = sqlite3.connect('file:%s?mode=ro' % _IDATA_DB.replace('\\', '/'), uri=True,
                                timeout=10, check_same_thread=False)
        _conn.execute('pragma journal_mode=WAL')
    return _conn


def _qs(parsed, key, default=''):
    """查询参数兜底读取：parsed.query 可能是 dict-of-list / dict-of-str /
    原始查询串（不同上游传入形态不一），统一归一为 str，绝不抛异常
   （'str' object has no attribute 'get' 500 根因，2026-11-30 实锤）。"""
    try:
        q = getattr(parsed, 'query', None)
        if isinstance(q, dict):
            v = q.get(key)
            if isinstance(v, (list, tuple)):
                return (str(v[0]) if v else default) or default
            if isinstance(v, str):
                return v or default
            return default
        if isinstance(q, str) and q:
            from urllib.parse import parse_qs
            v = parse_qs(q).get(key)
            return (v[0] if v else default) or default
        return default
    except Exception:
        return default


def _int(v, d):
    try:
        return max(1, min(200, int(v)))
    except (TypeError, ValueError):
        return d


def _row_dict(r):
    if r is None:
        return None
    keys = ('id', 'kind', 'src_db', 'src_table', 'src_id', 'session_id', 'session_name',
            'role', 'title', 'content', 'model_id', 'created_at', 'created_str')
    d = dict(zip(keys, r))
    if d.get('content'):
        d['content'] = d['content'][:20000]
    return d


@route_get(('/api/idata/search', '/api/idata/questions', '/api/idata/stats', '/api/idata/item',
            '/api/idata/sources'))
def handle_idata_get(handler, path, parsed):
    try:
        if path == '/api/idata/sources':
            """外部数据源清单（注册表+入馆计数，供前端展示与物理隔离管理）。"""
            import subprocess
            _REG = os.path.normpath(os.path.join(
                os.path.dirname(os.path.abspath(__file__)), '..', '..', 'private', 'db', 'idata_sources.json'))
            srcs = []
            if os.path.isfile(_REG):
                try:
                    with open(_REG, 'r', encoding='utf-8') as f:
                        srcs = json.load(f)
                    if not isinstance(srcs, list):
                        srcs = []
                except Exception:
                    srcs = []
            with _idata_lock:
                con = _db()
                cnt = dict(con.execute(
                    "SELECT src_db, COUNT(*) FROM items WHERE src_db LIKE 'agent:%' GROUP BY src_db"))
                cntz = dict(con.execute(
                    "SELECT src_db, COUNT(*) FROM items WHERE src_db NOT LIKE 'agent:%' GROUP BY src_db"))
            for s in srcs:
                key = ('agent:' + str(s.get('name'))) if s.get('adapter') != 'zf3d' else str(s.get('name'))
                s['count'] = int(cnt.get(key, 0))
                s['exists'] = os.path.exists(os.path.expanduser(str(s.get('root') or '')))
            with _idata_lock:
                con = _db()
                by_agent_kind = con.execute(
                    "SELECT src_db, kind, COUNT(*) FROM items WHERE src_db LIKE 'agent:%' "
                    'GROUP BY src_db, kind').fetchall()
            per = {}
            for sd, kd, n in by_agent_kind:
                per.setdefault(sd, {})[kd] = n
            handler._send_json({'ok': True, 'sources': srcs, 'by_src': cntz,
                                'by_agent': per})
            return True

        if path == '/api/idata/stats':
            now = time.time()
            cached = _STATS_CACHE['data']
            if cached is not None and now - _STATS_CACHE['ts'] < _STATS_TTL:
                handler._send_json(cached)
                return True
            with _idata_lock:
                con = _db()
                by_kind = dict(con.execute(
                    'SELECT kind, COUNT(*) FROM items GROUP BY kind ORDER BY kind'))
                by_src = dict(con.execute(
                    'SELECT src_db, COUNT(*) FROM items GROUP BY src_db ORDER BY src_db'))
                total = con.execute('SELECT COUNT(*) FROM items').fetchone()[0]
                meta = dict(con.execute('SELECT key, value FROM meta'))
            payload = {'ok': True, 'total': total, 'by_kind': by_kind,
                       'by_src': by_src, 'meta': meta}
            _STATS_CACHE['ts'] = now
            _STATS_CACHE['data'] = payload
            handler._send_json(payload)
            return True

        wd = _qs(parsed, 'wd').strip()

        if path == '/api/idata/item':
            iid = _int(_qs(parsed, 'id'), 0)
            if iid <= 0:
                handler._send_json({'ok': False, 'err': 'need id'}, 400)
                return True
            with _idata_lock:
                r = _db().execute('SELECT id,kind,src_db,src_table,src_id,session_id,'
                                  'session_name,role,title,content,model_id,created_at,created_str '
                                  'FROM items WHERE id=?', (iid,)).fetchone()
            handler._send_json({'ok': True, 'item': _row_dict(r)})
            return True

        page = _int(_qs(parsed, 'page'), 1)
        size = _int(_qs(parsed, 'size'), 20)
        off = (page - 1) * size
        kind = _qs(parsed, 'kind').strip()

        if path == '/api/idata/questions':
            kind = 'question'

        where, args = [], []
        if kind:
            where.append('kind=?')
            args.append(kind)
        if wd:
            where.append('items.id IN (SELECT rowid FROM fts_items WHERE fts_items MATCH ?)')
            args.append(wd)
        wsql = (' WHERE ' + ' AND '.join(where)) if where else ''
        with _idata_lock:
            con = _db()
            total = con.execute('SELECT COUNT(*) FROM items' + wsql, args).fetchone()[0]
            rows = con.execute(
                'SELECT id,kind,src_db,src_table,src_id,session_id,session_name,role,'
                'title,content,model_id,created_at,created_str FROM items' + wsql +
                ' ORDER BY created_at DESC LIMIT ? OFFSET ?',
                args + [size, off]).fetchall()
        items = []
        for r in rows:
            d = _row_dict(r)
            if d:
                d['content'] = (d.get('content') or '')[:300]
            items.append(d)
        handler._send_json({'ok': True, 'total': total, 'page': page, 'size': size,
                            'items': items})
    except Exception as e:
        log.info('[idata GET] %s 500: %s' % (path, e))
        handler._send_json({'ok': False, 'err': str(e)}, 500)
    return True


@route_post('/api/idata/rebuild')
def handle_idata_rebuild(handler, path, parsed):
    """触发增量同步（子进程跑 tools/idata_build.py，读操作幂等）。"""
    try:
        raw = handler._read_body() if hasattr(handler, '_read_body') else b''
        try:
            body = json.loads((raw or b'').decode('utf-8') or '{}')
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        if str(body.get('confirmed', '')).lower() not in ('true', '1', 'yes'):
            handler._send_json({'ok': False, 'err': 'need confirmed=true'}, 400)
            return True
        # 撤出外部源（物理隔离另一半：合并可逆，只动馆库副本，源库零触碰）
        ps = str(body.get('purge_source') or '').strip()
        if ps:
            if not ps.startswith('agent:'):
                handler._send_json({'ok': False, 'err': 'purge_source 只支持 agent:<源名>'}, 400)
                return True
            p = subprocess.run([sys.executable, _BUILD_SCRIPT, '--purge-source', ps],
                               capture_output=True, timeout=600,
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0)
            tail = (p.stdout or b'').decode('utf-8', 'replace').strip().splitlines()[-8:]
            _STATS_CACHE['ts'] = 0.0
            _STATS_CACHE['data'] = None
            handler._send_json({'ok': p.returncode == 0, 'code': p.returncode,
                                'tail': tail,
                                'err': (p.stderr or b'').decode('utf-8', 'replace')[-500:]})
            return True
        py = sys.executable
        p = subprocess.run([py, _BUILD_SCRIPT], capture_output=True, timeout=600,
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0)
        if p.returncode == 0:
            # 重建成功即失效 stats 缓存，避免面板在 30 秒 TTL 内读到旧总数
            _STATS_CACHE['ts'] = 0.0
            _STATS_CACHE['data'] = None
        tail = (p.stdout or b'').decode('utf-8', 'replace').strip().splitlines()[-8:]
        handler._send_json({'ok': p.returncode == 0, 'code': p.returncode,
                            'tail': tail,
                            'err': (p.stderr or b'').decode('utf-8', 'replace')[-500:]})
    except Exception as e:
        log.info('[idata rebuild] 500: %s' % e)
        handler._send_json({'ok': False, 'err': str(e)}, 500)
    return True
