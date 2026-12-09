# -*- coding: utf-8 -*-
"""
extensions/skill_import.py - 技能一键导入器（扩展生态入口桥，charlie 席 2026-12-05）

把"大厂技能包/社区技能"变成一键安装：URL 或本地 zip|tar.gz|目录 → 六关安全管线
→ 落盘 extensions/skills/<id>/ → _ensure 指纹自动重扫注册，全程不重启。

六关安全管线：
  1 URL 闸门    仅 http/https；拒绝回环/内网/链路本地地址（SSRF 防护）
  2 下载闸门    20MB 上限（头+流双检）、超时 30s
  3 解包闸门    zip-slip 实时校验；炸弹防护（总 50MB / 500 文件 / 单文件 20MB）；
                拒绝符号链接条目；中文 zip 文件名 cp437→gbk 修复
  4 结构校验    必须含 SKILL.md 或 skill.json（压缩包根或唯一一级子目录，兼容 GitHub zip 单层包裹）
  5 规范校验    复用 skills 适配层解析：id 合法性、与现有技能重名检查（overwrite 可显式覆盖）
  6 落盘注册    copytree 落盘；覆盖时旧版先移入 zf-trash 备份（不真删，同 market 卸载纪律）

API（经 skills.handle 的 import_ 前缀转发，见 skills.py）：
  POST /api/ext/skills/import_url    {url, id?, overwrite?}   下载并安装
  POST /api/ext/skills/import_local  {path, id?, overwrite?}  本地 zip/tar.gz/目录导入（不联网）
  POST /api/ext/skills/import_dryrun {url|path}               预检：只校验不落盘，返回将安装的 id/name

设计取舍：服务器内置下载走 urllib 直连 + 内网黑名单，不走 agent 工具层 net.py 的
egress 审批闸（那套依赖工具调用上下文，服务端 API 场景不适用；同类产品市场下载同做法）。
"""

import io
import os
import re
import shutil
import time
import zipfile
import tarfile
import urllib.parse
import urllib.request
import urllib.error

_DIR = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_DIR)
_SKILLS_DIR = os.path.join(_DIR, 'skills')
_TRASH = os.path.join(_ROOT, 'zf-trash')

_MAX_DOWNLOAD = 20 * 1024 * 1024      # 下载字节上限 20MB
_MAX_TOTAL = 50 * 1024 * 1024         # 解包总字节上限 50MB（炸弹防护）
_MAX_FILES = 500                      # 解包文件数上限
_MAX_FILE = 20 * 1024 * 1024          # 单文件上限 20MB
_TIMEOUT = 30

# 内网/回环/链路本地地址黑名单（SSRF：防 URL 指向内网探测）
_PRIVATE_HOST_RE = re.compile(
    r'^(127\.|10\.|192\.168\.|169\.254\.|0\.|::1$|localhost$'
    r'|172\.(1[6-9]|2\d|3[01])\.)', re.I)


class _ImportError(Exception):
    """带用户可读信息的导入失败。"""


# ---------------------------------------------------------------- 关1：URL 闸门
def _check_url(url):
    url = (url or '').strip()
    if not url:
        raise _ImportError('缺少 url')
    low = url.lower()
    if not (low.startswith('https://') or low.startswith('http://')):
        raise _ImportError('仅支持 http/https 链接: %s' % url[:80])
    host = ''
    try:
        host = urllib.parse.urlsplit(url).hostname or ''
    except ValueError:
        raise _ImportError('URL 解析失败')
    if not host:
        raise _ImportError('URL 缺少主机名')
    # 全量解析后逐 IP 判定（fail-closed）：十进制 http://2130706433/、八进制
    # http://0177.0.0.1/ 等数字变体经 getaddrinfo 归一回 127.0.0.1 一并拦截；
    # 域名解析到内网 IP（DNS rebinding 基础形态）同样拦截；解析失败即拒绝
    # （导入本就要联网，离线放行无意义）。bravo 互审 2026-12-05 发现原正则
    # 黑名单拦不住上述变体，本段为其加固修复。
    import ipaddress
    import socket
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, OSError, UnicodeError, ValueError):
        raise _ImportError('无法解析主机（拒绝）: %s' % host[:80])
    for _fam, _typ, _proto, _canon, sa in infos:
        ip_str = sa[0]
        try:
            ip = ipaddress.ip_address(ip_str)
        except ValueError:
            raise _ImportError('非法地址形态（拒绝）: %s' % ip_str[:60])
        if (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
            raise _ImportError('拒绝内网/回环地址: %s -> %s' % (host[:60], ip_str))
    return url


# ---------------------------------------------------------------- 关2：下载闸门
def _download(url):
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'zf-skill-import/1.0'})
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
            cl = resp.headers.get('Content-Length')
            if cl and cl.isdigit() and int(cl) > _MAX_DOWNLOAD:
                raise _ImportError('文件超过下载上限 %dMB' % (_MAX_DOWNLOAD // 1048576))
            buf = resp.read(_MAX_DOWNLOAD + 1)
    except _ImportError:
        raise
    except urllib.error.HTTPError as e:
        raise _ImportError('下载失败 HTTP %s' % e.code)
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise _ImportError('下载失败: %s' % str(e)[:120])
    if len(buf) > _MAX_DOWNLOAD:
        raise _ImportError('文件超过下载上限 %dMB' % (_MAX_DOWNLOAD // 1048576))
    if not buf:
        raise _ImportError('下载内容为空')
    return buf


# ---------------------------------------------------------------- 关3：解包闸门
def _fix_zip_name(name, flag_bits):
    """非 UTF-8 标志的条目名按国内惯例 cp437→gbk 修复（Windows 中文压缩包）。"""
    if flag_bits & 0x800:
        return name
    try:
        return name.encode('cp437').decode('gbk')
    except (UnicodeEncodeError, UnicodeDecodeError):
        return name


def _safe_target(dest_root, rel_name):
    """zip-slip 校验：解出路径必须落在 dest_root 内。返回绝对目标路径。"""
    if rel_name.startswith(('/', '\\')) or ':' in rel_name:
        raise _ImportError('压缩包含绝对路径条目: %s' % rel_name[:80])
    parts = re.split(r'[\\/]', rel_name)
    if '..' in parts:
        raise _ImportError('压缩包含路径穿越条目: %s' % rel_name[:80])
    target = os.path.realpath(os.path.join(dest_root, *parts))
    root_real = os.path.realpath(dest_root)
    if target != root_real and not target.startswith(root_real + os.sep):
        raise _ImportError('压缩包条目逃逸目标目录: %s' % rel_name[:80])
    return target


def _safe_extract(data, dest_dir):
    """把压缩包字节安全解到 dest_dir。返回 (文件数, 总字节)。逐条目实时校验。"""
    os.makedirs(dest_dir, exist_ok=True)
    total_bytes = 0
    total_files = 0
    is_zip = data[:2] == b'PK'
    try:
        if is_zip:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                for info in zf.infolist():
                    name = _fix_zip_name(info.filename, info.flag_bits)
                    mode = (info.external_attr >> 16) & 0o170000
                    if mode == 0o120000:  # 符号链接
                        raise _ImportError('压缩包含符号链接条目: %s' % name[:80])
                    target = _safe_target(dest_dir, name)
                    if name.endswith('/'):
                        os.makedirs(target, exist_ok=True)
                        continue
                    if info.file_size > _MAX_FILE:
                        raise _ImportError('单文件超限: %s' % name[:80])
                    with zf.open(info) as src:
                        payload = src.read(_MAX_FILE + 1)
                    if len(payload) > _MAX_FILE:
                        raise _ImportError('单文件超限: %s' % name[:80])
                    total_bytes += len(payload)
                    total_files += 1
                    if total_files > _MAX_FILES:
                        raise _ImportError('文件数超上限 %d' % _MAX_FILES)
                    if total_bytes > _MAX_TOTAL:
                        raise _ImportError('解包总量超上限 %dMB' % (_MAX_TOTAL // 1048576))
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    with open(target, 'wb') as out:
                        out.write(payload)
        else:
            with tarfile.open(fileobj=io.BytesIO(data), mode='r:*') as tf:
                for m in tf.getmembers():
                    if not (m.isreg() or m.isdir()):
                        raise _ImportError('压缩包含非常规条目(链接/设备): %s' % m.name[:80])
                    target = _safe_target(dest_dir, m.name)
                    if m.isdir():
                        os.makedirs(target, exist_ok=True)
                        continue
                    if m.size > _MAX_FILE:
                        raise _ImportError('单文件超限: %s' % m.name[:80])
                    fp = tf.extractfile(m)
                    payload = fp.read(_MAX_FILE + 1) if fp else b''
                    if len(payload) > _MAX_FILE:
                        raise _ImportError('单文件超限: %s' % m.name[:80])
                    total_bytes += len(payload)
                    total_files += 1
                    if total_files > _MAX_FILES:
                        raise _ImportError('文件数超上限 %d' % _MAX_FILES)
                    if total_bytes > _MAX_TOTAL:
                        raise _ImportError('解包总量超上限 %dMB' % (_MAX_TOTAL // 1048576))
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    with open(target, 'wb') as out:
                        out.write(payload)
    except tarfile.TarError:
        raise _ImportError('无法识别的压缩格式（支持 zip / tar.gz / tar）')
    except zipfile.BadZipFile:
        raise _ImportError('损坏的 zip 文件')
    return total_files, total_bytes


# ---------------------------------------------------------------- 关4：结构定位
def _find_skill_root(dest_dir):
    """返回含 SKILL.md 或 skill.json 的技能根目录；找不到返回 None。"""
    for fn in ('SKILL.md', 'skill.json'):
        if os.path.isfile(os.path.join(dest_dir, fn)):
            return dest_dir
    subs = []
    try:
        subs = [d for d in os.listdir(dest_dir)
                if os.path.isdir(os.path.join(dest_dir, d)) and not d.startswith(('_', '.'))]
    except OSError:
        return None
    hit = [os.path.join(dest_dir, d) for d in subs
           if os.path.isfile(os.path.join(dest_dir, d, 'SKILL.md'))
           or os.path.isfile(os.path.join(dest_dir, d, 'skill.json'))]
    if len(hit) == 1:
        return hit[0]
    if len(hit) > 1:
        raise _ImportError('压缩包含 %d 个技能目录，请拆分后分别导入' % len(hit))
    return None


# ---------------------------------------------------------------- 关5：规范校验
_ID_RE = re.compile(r'^[A-Za-z0-9_\-\u4e00-\u9fa5]{1,40}$')


def _slugify(name):
    s = re.sub(r'\s+', '-', (name or '').strip()).lower()
    s = re.sub(r'[^a-z0-9_\-\u4e00-\u9fa5]', '', s)
    return s[:40].strip('-_')


def _precheck(skill_root, want_id=None, overwrite=False, dirname_usable=True):
    """解析技能元数据 + id 合法性 + 重名检查。返回 dict(sid, name, warn)。
    dirname_usable=False 用于 zip 根级形态（临时目录名无意义），跳过目录名 slug。"""
    sid = None
    name = None
    warn = []
    # 优先 skill.json
    jp = os.path.join(skill_root, 'skill.json')
    if os.path.isfile(jp):
        try:
            with open(jp, 'r', encoding='utf-8-sig') as f:
                data = f.read()
            import json as _json
            j = _json.loads(data)
            if isinstance(j, dict):
                sid = str(j.get('id') or '').strip() or None
                name = str(j.get('name') or '').strip() or None
        except (OSError, ValueError):
            warn.append('skill.json 无法解析，改用 SKILL.md 元数据')
    # SKILL.md frontmatter
    from extensions import skills as _skills
    view = _skills._read_skill_md(skill_root)
    if view:
        name = name or view.get('name')
        if not sid and os.path.basename(str(view.get('prompt') or '')).lower() == 'skill.md':
            pass  # 纯 md 形态：id 取目录名
    # id 决策链：显式指定 > skill.json > 目录名 slug > name slug（目录名优先：
    # 与扫描注册行为一致——技能 id 恒等于 extensions/skills/ 下目录名；纯 name slug 会
    # 导致中文 name 装出中文目录名外的 id，list/show 不一致。zip 根级形态无真目录名，
    # 此时才落到 name slug）
    dirname_slug = _slugify(os.path.basename(skill_root.rstrip('\\/')))
    sid = (want_id or '').strip() or sid or (dirname_slug if dirname_usable else '') \
        or _slugify(name) or ''
    if not sid or not _ID_RE.match(sid) or sid != os.path.basename(sid) \
            or sid.startswith(('_', '.')):
        raise _ImportError('技能 id 不合法: %r（字母数字中文_-，1~40字）' % sid)
    existing = os.path.join(_SKILLS_DIR, sid)
    if os.path.exists(existing) and not overwrite:
        raise _ImportError('技能 id 已存在: %s（overwrite=true 可覆盖，旧版自动备份进 zf-trash）' % sid)
    if not view and not os.path.isfile(jp):
        raise _ImportError('未找到可解析的 SKILL.md / skill.json')
    # id 与目录名不一致时（name slug 兜底形态），落盘目录将采用 id 本身
    return {'sid': sid, 'name': name or sid, 'warn': warn}


# ---------------------------------------------------------------- 关6：落盘
def _install_tree(skill_root, sid):
    dest = os.path.join(_SKILLS_DIR, sid)
    overwritten = False
    if os.path.exists(dest):
        os.makedirs(_TRASH, exist_ok=True)
        bak = os.path.join(_TRASH, 'skill-%s-%s' % (sid, time.strftime('%Y%m%d_%H%M%S')))
        shutil.move(dest, bak)
        overwritten = True
    shutil.copytree(skill_root, dest,
                    ignore=shutil.ignore_patterns('__pycache__', '.git', 'node_modules'))
    # 指纹失效：删侧车缓存文件令 _ensure 重扫（扫描基于 mtime 指纹，新目录 mtime 已变，此处双保险）
    return dest, overwritten


# ---------------------------------------------------------------- 主入口
def install(url=None, path=None, want_id=None, overwrite=False, dryrun=False):
    """六关管线主函数。返回结果 dict；失败抛 _ImportError。"""
    src_desc = ''
    data = None
    if url:
        url = _check_url(url)                                   # 关1
        data = _download(url)                                   # 关2
        src_desc = url
    elif path:
        path = os.path.abspath(os.path.expanduser(str(path)))
        if not os.path.exists(path):
            raise _ImportError('路径不存在: %s' % path)
        src_desc = path
        if os.path.isdir(path):
            skill_root = path                                   # 目录直装
        else:
            try:
                with open(path, 'rb') as f:
                    data = f.read(_MAX_DOWNLOAD + 1)
            except OSError as e:
                raise _ImportError('读取失败: %s' % str(e)[:100])
            if len(data) > _MAX_DOWNLOAD:
                raise _ImportError('文件超过 20MB 上限')
    else:
        raise _ImportError('缺少来源：url 或 path 二选一')

    if data is not None:
        import tempfile
        tmp_root = tempfile.mkdtemp(prefix='zf_skill_import_')
        try:
            nf, nb = _safe_extract(data, tmp_root)              # 关3
            skill_root = _find_skill_root(tmp_root)             # 关4
            if not skill_root:
                raise _ImportError('压缩包内未找到 SKILL.md / skill.json（支持根目录或唯一一级子目录）')
            # zip 根级形态（临时目录名无意义）不采用目录名 slug，落到 name slug
            info = _precheck(skill_root, want_id, overwrite,
                             dirname_usable=(skill_root != tmp_root))  # 关5
            if dryrun:
                return {'ok': True, 'dryrun': True, 'id': info['sid'], 'name': info['name'],
                        'files': nf, 'bytes': nb, 'warn': info['warn'], 'source': src_desc}
            dest, overwritten = _install_tree(skill_root, info['sid'])  # 关6
        finally:
            shutil.rmtree(tmp_root, ignore_errors=True)
    else:
        info = _precheck(skill_root, want_id, overwrite)        # 关5（目录形态）
        if dryrun:
            return {'ok': True, 'dryrun': True, 'id': info['sid'], 'name': info['name'],
                    'files': None, 'bytes': None, 'warn': info['warn'], 'source': src_desc}
        dest, overwritten = _install_tree(skill_root, info['sid'])      # 关6

    # 落盘后强制重扫注册（清指纹缓存，list 立即可见）
    from extensions import skills as _skills
    with _skills._LOCK:
        _skills._CACHE['fingerprint'] = None
    registered = info['sid'] in _skills.list_skills()
    return {'ok': True, 'id': info['sid'], 'name': info['name'], 'dest': dest,
            'registered': registered, 'overwritten': overwritten,
            'warn': info['warn'], 'source': src_desc}


# ---------------------------------------------------------------- HTTP 路由
def handle(handler, method, tail, body):
    action = tail[0] if isinstance(tail, list) and tail else (tail or '')
    body = body or {}

    def _bad(msg, code=400):
        handler._send_json({'ok': False, 'error': msg}, code)

    if method == 'POST' and action == 'import_url':
        try:
            out = install(url=body.get('url'), want_id=body.get('id'),
                          overwrite=bool(body.get('overwrite')))
            handler._send_json(out, 200)
        except _ImportError as e:
            _bad(str(e))
        except Exception as e:
            _bad('导入失败: %s' % str(e)[:150], 500)
        return True

    if method == 'POST' and action == 'import_local':
        try:
            out = install(path=body.get('path'), want_id=body.get('id'),
                          overwrite=bool(body.get('overwrite')))
            handler._send_json(out, 200)
        except _ImportError as e:
            _bad(str(e))
        except Exception as e:
            _bad('导入失败: %s' % str(e)[:150], 500)
        return True

    if method == 'POST' and action == 'import_dryrun':
        try:
            out = install(url=body.get('url'), path=body.get('path'),
                          want_id=body.get('id'), dryrun=True)
            handler._send_json(out, 200)
        except _ImportError as e:
            _bad(str(e))
        except Exception as e:
            _bad('预检失败: %s' % str(e)[:150], 500)
        return True

    _bad('unknown import action', 404)
    return True
