# -*- coding: utf-8 -*-
"""mixin_idwatch — i数据 · 钉住网站数据点（用户令 2026-12-03：工作台旧「i数据馆」不常用，
另立独立「i数据」App 专门钉网站抓数据，找起来方便）

接口（与 /api/idata/*（i数据馆·AI记忆库）完全无关，前缀故意区分防撞）：
  GET  /api/idwatch/list            -> 已钉网站清单（含最新值+与上次对比方向）
  GET  /api/idwatch/detail?id=xxx   -> 单站配置+历史快照（最近100条）
  POST /api/idwatch/save            -> 新建/更新（confirmed=true 必带）
  POST /api/idwatch/refresh         -> 抓取+按规则提取+落历史
  POST /api/idwatch/delete          -> 删除（confirmed=true 必带）

数据点：{name, regex}。regex 默认在「页面纯文本」上执行，捕获组1=值（无组用整匹配）；
        前缀 html: 表示在原始 HTML 上执行（抓结构化内容用）。
真源目录：private/idwatch/<id>/{site.json, history.json}（private 层 HTTP 404 + git 忽略双防线）。
抓取：复用 util_net_guard.guard_fetch（SSRF 拦截/证书校验/16MB 上限），
      require_https=False 兼容国内 http 站（URL 仍过 SSRF 私网拦截）。

【锁审计】_idwatch_lock 仅护 private/idwatch/ 下 JSON 读写；guard_fetch 在锁外调用
（先抓取后进锁落盘），无嵌套锁、无重入风险。
"""
import html as _html_mod
import json
import os
import re
import shutil
import threading
import time
from html.parser import HTMLParser
from urllib.parse import urlsplit, parse_qs

from routes._shared import *  # noqa: F401,F403  BASE_DIR 等公共符号
from routes.mixin_base import MixinBase
from util_net_guard import guard_fetch
from util_log import get_logger

log = get_logger('idwatch')

_IDWATCH_ROOT = os.path.normpath(os.path.join(BASE_DIR, 'private', 'idwatch'))
_idwatch_lock = threading.Lock()  # site/history JSON 读写互斥（per-process）

# id 仅允许 字母/数字/中文/下划线/连字符，长度<=40，禁一切路径符号（与 i偶像同规则）
_ID_RE = re.compile(r'^[0-9A-Za-z\u4e00-\u9fa5_\-]{1,40}$')
_HISTORY_MAX = 100       # 每站历史快照保留上限
_POINTS_MAX = 20         # 每站数据点上限
_VAL_MAX = 500           # 单值截断
_URL_RE = re.compile(r'^https?://[^\s]+$', re.I)


def _safe_id(raw):
    s = str(raw or '').strip()
    if not s or not _ID_RE.match(s):
        return None
    return s


def _site_dir(sid):
    return os.path.normpath(os.path.join(_IDWATCH_ROOT, sid))


def _read_json(path, default):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _decode_page(data, ctype):
    """按 content-type charset → utf-8 → gbk 依次尝试解码（国内站兼容）。"""
    m = re.search(r'charset=([\w\-]+)', ctype or '', re.I)
    chain = ([m.group(1)] if m else []) + ['utf-8', 'gbk', 'latin-1']
    for enc in chain:
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode('utf-8', 'replace')


class _PageTextParser(HTMLParser):
    """提取 <title> / meta description / 去标签纯文本（跳过 script/style）。"""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ''
        self.desc = ''
        self._in_title = False
        self._skip = 0
        self._buf = []

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self._skip += 1
        elif tag == 'title':
            self._in_title = True
        elif tag == 'meta':
            d = {}
            for k, v in (attrs or []):
                d[k.lower()] = v or ''
            if d.get('name', '').lower() == 'description':
                self.desc = d.get('content', '')

    def handle_startendtag(self, tag, attrs):
        if tag == 'meta':
            d = {}
            for k, v in (attrs or []):
                d[k.lower()] = v or ''
            if d.get('name', '').lower() == 'description':
                self.desc = d.get('content', '')

    def handle_endtag(self, tag):
        if tag in ('script', 'style') and self._skip:
            self._skip -= 1
        elif tag == 'title':
            self._in_title = False

    def handle_data(self, data):
        if self._skip:
            return
        if self._in_title:
            self.title += data
        else:
            self._buf.append(data)

    @property
    def text(self):
        return re.sub(r'\s+', ' ', ' '.join(self._buf)).strip()


def _extract_points(points, html_raw, text):
    """逐点提取。返回 (values, errs)。regex 坏的记 errs 不中断其余点。"""
    values = {}
    errs = {}
    for p in (points or [])[:_POINTS_MAX]:
        name = str(p.get('name') or '').strip()[:60]
        rx = str(p.get('regex') or '').strip()
        if not name or not rx:
            continue
        subject = html_raw if rx.startswith('html:') else text
        pattern = rx[5:].strip() if rx.startswith('html:') else rx
        try:
            m = re.search(pattern, subject)
            if m:
                val = m.group(1) if m.groups() else m.group(0)
                values[name] = val.strip()[:_VAL_MAX]
            else:
                errs[name] = '未匹配到（页面内容或规则不符）'
        except re.error as e:
            errs[name] = '正则错误: %s' % e
        except Exception as e:
            errs[name] = str(e)[:200]
    return values, errs


def _norm_points(raw_points):
    """清洗数据点列表：≤20 个，每点 name/regex 截断。"""
    out = []
    for p in (raw_points or [])[:_POINTS_MAX]:
        name = str((p or {}).get('name') or '').strip()[:60]
        rx = str((p or {}).get('regex') or '').strip()[:500]
        if name and rx:
            out.append({'name': name, 'regex': rx})
    return out


class MixinIdwatch(MixinBase):
    # ---------- GET /api/idwatch/list ----------
    def _handle_idwatch_list(self):
        try:
            out = []
            if os.path.isdir(_IDWATCH_ROOT):
                for sid in sorted(os.listdir(_IDWATCH_ROOT)):
                    d = _site_dir(sid)
                    sj = os.path.join(d, 'site.json')
                    if not os.path.isfile(sj):
                        continue
                    site = _read_json(sj, {})
                    hist = _read_json(os.path.join(d, 'history.json'), [])
                    last = hist[-1] if hist else None
                    prev = hist[-2] if len(hist) >= 2 else None
                    out.append({
                        'id': sid,
                        'name': site.get('name') or sid,
                        'url': site.get('url') or '',
                        'points': len(site.get('points') or []),
                        'last_ts': (last or {}).get('ts') or '',
                        'last_ok': (last or {}).get('ok') if last else None,
                        'last_values': (last or {}).get('values') or {},
                        'prev_values': (prev or {}).get('values') or {},
                    })
            self._send_json({'ok': True, 'total': len(out), 'list': out})
        except Exception as e:
            log.info('[GET /api/idwatch/list] 500: %s' % e)
            self._send_json({'ok': False, 'err': str(e)}, 500)

    # ---------- GET /api/idwatch/detail ----------
    def _handle_idwatch_detail(self, qs):
        try:
            sid = _safe_id((qs.get('id') or [''])[0])
            if not sid:
                self._send_json({'ok': False, 'err': 'need valid id'}, 400)
                return
            d = _site_dir(sid)
            site = _read_json(os.path.join(d, 'site.json'), None)
            if not site:
                self._send_json({'ok': False, 'err': 'not found'}, 404)
                return
            hist = _read_json(os.path.join(d, 'history.json'), [])
            self._send_json({'ok': True, 'site': site, 'history': hist[-50:]})
        except Exception as e:
            log.info('[GET /api/idwatch/detail] 500: %s' % e)
            self._send_json({'ok': False, 'err': str(e)}, 500)

    # ---------- POST /api/idwatch/save ----------
    def _handle_idwatch_save(self, body):
        try:
            body = body or {}
            if str(body.get('confirmed', '')).lower() != 'true':
                self._send_json({'ok': False, 'need_confirm': True,
                                 'err': '写操作需 confirmed=true（钉/改网站须用户确认）'}, 400)
                return
            sid = _safe_id(body.get('id'))
            if not sid:
                self._send_json({'ok': False, 'err': 'invalid id（字母数字中文-_，≤40字）'}, 400)
                return
            url = str(body.get('url') or '').strip()
            if not _URL_RE.match(url):
                self._send_json({'ok': False, 'err': 'invalid url（须 http/https）'}, 400)
                return
            name = str(body.get('name') or '').strip()[:80] or sid
            points = _norm_points(body.get('points'))
            now = time.strftime('%Y-%m-%d %H:%M:%S')
            with _idwatch_lock:
                d = _site_dir(sid)
                old = _read_json(os.path.join(d, 'site.json'), {})
                site = {
                    'id': sid, 'name': name, 'url': url, 'points': points,
                    'created': old.get('created') or now, 'updated': now,
                }
                _write_json(os.path.join(d, 'site.json'), site)
                if not os.path.exists(os.path.join(d, 'history.json')):
                    _write_json(os.path.join(d, 'history.json'), [])
            self._send_json({'ok': True, 'id': sid, 'points': len(points)})
        except Exception as e:
            log.info('[POST /api/idwatch/save] 500: %s' % e)
            self._send_json({'ok': False, 'err': str(e)}, 500)

    # ---------- POST /api/idwatch/refresh ----------
    def _handle_idwatch_refresh(self, body):
        try:
            body = body or {}
            sid = _safe_id(body.get('id'))
            if not sid:
                self._send_json({'ok': False, 'err': 'need valid id'}, 400)
                return
            d = _site_dir(sid)
            site = _read_json(os.path.join(d, 'site.json'), None)
            if not site:
                self._send_json({'ok': False, 'err': 'not found'}, 404)
                return
            t0 = time.time()
            err = None
            values = {}
            errs = {}
            title = ''
            desc = ''
            text_head = ''
            try:
                data, ctype = guard_fetch(site['url'], timeout=15,
                                          max_bytes=8 * 1024 * 1024,
                                          require_https=False)
                raw = _decode_page(data, ctype)
                parser = _PageTextParser()
                parser.feed(raw)
                title = parser.title.strip()[:200]
                desc = parser.desc.strip()[:300]
                text = parser.text
                text_head = text[:2000]
                values, errs = _extract_points(site.get('points'), raw, text)
            except Exception as e:
                err = str(e)[:300]
            ok = (err is None) and (not errs) and bool(values)
            snap = {
                'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
                'ok': bool(values) and err is None,
                'err': err,
                'point_errs': errs,
                'values': values,
                'title': title,
                'desc': desc,
                'ms': int((time.time() - t0) * 1000),
            }
            with _idwatch_lock:
                hist = _read_json(os.path.join(d, 'history.json'), [])
                hist.append(snap)
                hist = hist[-_HISTORY_MAX:]
                _write_json(os.path.join(d, 'history.json'), hist)
            snap['text_head'] = text_head  # 给前端/AI 写规则参考，不落历史
            self._send_json({'ok': True, 'snap': snap})
        except Exception as e:
            log.info('[POST /api/idwatch/refresh] 500: %s' % e)
            self._send_json({'ok': False, 'err': str(e)}, 500)

    # ---------- POST /api/idwatch/delete ----------
    def _handle_idwatch_delete(self, body):
        try:
            body = body or {}
            if str(body.get('confirmed', '')).lower() != 'true':
                self._send_json({'ok': False, 'need_confirm': True,
                                 'err': '删除需 confirmed=true'}, 400)
                return
            sid = _safe_id(body.get('id'))
            if not sid:
                self._send_json({'ok': False, 'err': 'need valid id'}, 400)
                return
            d = _site_dir(sid)
            with _idwatch_lock:
                if os.path.isdir(d):
                    shutil.rmtree(d, ignore_errors=True)
            self._send_json({'ok': True, 'id': sid})
        except Exception as e:
            log.info('[POST /api/idwatch/delete] 500: %s' % e)
            self._send_json({'ok': False, 'err': str(e)}, 500)
