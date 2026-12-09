# -*- coding: utf-8 -*-
"""Mixin: 联网搜索 API（联网获取能力增强 2026-12-05 charlie/攻坚组）

接口：
  GET /api/web/search?q=关键词&engine=auto&max=10  -> 结构化搜索结果 {ok,engine_used,results:[{title,url,snippet}]}

引擎：auto=Bing HTML→Bing RSS→百度（alpha 2026-12-05 本机实测定序；DDG 本机不通移出 auto）。
底层：tools/coding/backend/web_search.py（完整复用 net.py 安全骨架：SSRF fail-closed + egress 出域闸门 + 退避重试）。
"""

import os
import sys
import importlib.util

from routes._shared import *  # noqa: F401,F403
from routes.mixin_base import MixinBase
from util_log import get_logger

log = get_logger('webapi')

_WS_MOD = None


def _load_web_search():
    """按文件路径加载 web_search 模块（幂等）；依赖经模块内 fallback 自解析。"""
    global _WS_MOD
    if _WS_MOD is not None:
        return _WS_MOD
    path = os.path.normpath(os.path.join(BASE_DIR, 'tools', 'coding', 'backend', 'web_search.py'))
    d = os.path.dirname(path)
    if d not in sys.path:
        sys.path.insert(0, d)
    try:
        spec = importlib.util.spec_from_file_location('web_search', path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _WS_MOD = mod
    except Exception as e:
        log.info('[web/search] load web_search failed: %s' % e)
    return _WS_MOD


class _ToolCtx(object):
    """web_search.handle 的 ctx 适配器：捕获 payload 而非直发。"""

    def __init__(self):
        self.payload = None

    def send_json(self, p):
        self.payload = p


class MixinWeb(MixinBase):

    def _handle_web_search(self, qs):
        try:
            q = (qs.get('q', [''])[0] or '').strip()
            if not q:
                self._send_json({'ok': False, 'error': 'q required'}, 400)
                return
            engine = qs.get('engine', ['auto'])[0]
            try:
                maxr = max(1, min(int(qs.get('max', ['10'])[0]), 20))
            except Exception:
                maxr = 10
            mod = _load_web_search()
            if mod is None:
                self._send_json({'ok': False, 'error': 'web_search module load failed'}, 500)
                return
            ctx = _ToolCtx()
            mod.handle({'query': q, 'engine': engine, 'max_results': maxr, 'timeout': 15}, ctx)
            self._send_json(ctx.payload if ctx.payload is not None
                            else {'ok': False, 'error': 'no payload'})
        except Exception as e:
            log.info('[GET /api/web/search] 500: %s' % e)
            self._send_json({'ok': False, 'error': 'internal error'}, 500)

    def _handle_web_read(self, qs):
        """GET /api/web/read?url=...&max_len=&links_limit=&include_links=&http_downgrade=
        （2026-12-06 bravo/web读取搜索攻坚）与 /api/web/search 对称：复用 web_read.py 后端
        （块级密度正文提取 + SSRF 三层闸门 + egress 出域闸门），类属性缓存模块。"""
        try:
            url = (qs.get('url', [''])[0] or '').strip()
            if not url:
                self._send_json({'ok': False, 'error': 'url required'}, 400)
                return

            def _int(name, dft, lo, hi):
                try:
                    return max(lo, min(int(qs.get(name, [str(dft)])[0]), hi))
                except Exception:
                    return dft

            mod = getattr(MixinWeb, '_WR_MOD', None)
            if mod is None:
                path = os.path.normpath(os.path.join(
                    BASE_DIR, 'tools', 'coding', 'backend', 'web_read.py'))
                d = os.path.dirname(path)
                if d not in sys.path:
                    sys.path.insert(0, d)
                try:
                    spec = importlib.util.spec_from_file_location('web_read', path)
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    MixinWeb._WR_MOD = mod
                except Exception as e:
                    log.info('[web/read] load web_read failed: %s' % e)
                    self._send_json({'ok': False, 'error': 'web_read module load failed'}, 500)
                    return
            ctx = _ToolCtx()
            mod.handle({
                'url': url,
                'max_len': _int('max_len', 20000, 500, 50000),
                'links_limit': _int('links_limit', 60, 0, 200),
                'include_links': qs.get('include_links', ['1'])[0] not in ('0', 'false'),
                'http_downgrade': qs.get('http_downgrade', ['0'])[0] in ('1', 'true'),
            }, ctx)
            self._send_json(ctx.payload if ctx.payload is not None
                            else {'ok': False, 'error': 'no payload'})
        except Exception as e:
            log.info('[GET /api/web/read] 500: %s' % e)
            self._send_json({'ok': False, 'error': 'internal error'}, 500)
