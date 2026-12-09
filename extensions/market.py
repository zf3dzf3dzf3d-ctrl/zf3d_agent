# -*- coding: utf-8 -*-
"""
extensions/market.py - 扩展市场 v2（本地管理 + 远程安装闭环 · 2026-12-05 插件生态超级进化·alpha）

v1 只做本地管理；v2 升级为「Obsidian 式社区市场」：
  索引 = 一个 JSON（community 索引，可托管在任意 git 仓库/raw URL，零服务器成本）
  安装 = http(s) 直链 zip/tar.gz 或本地包 → 复用 skill_import 六关安全管线 → 落盘
  目标 = 内核插件（plugins/<dir>/）或 UI 扩展（extensions/<id>/）按 manifest 自动分诊
  版本 = 语义化版本 semver 比较，支持更新检查
  回退 = 覆盖安装时旧目录整移 zf-trash 回收站，绝不真删（同 v1 卸载纪律）

安全设计（对齐 MV3「安装≠信任」）：
  - 六关管线全复用 skill_import（URL 闸门/下载上限/zip-slip/炸弹防护/结构校验/回收站回退）
  - SSRF 闸门不豁免回环地址（本地自测走 install_local，不开后门）
  - 新装内核插件默认【不启用】——落盘后由用户在面板手动启用（kernel 启停态单一真源
    plugin_states.json 不含新 id 即 disabled），杜绝「装上即活」的供应链攻击面
  - 覆盖安装前必须显式 overwrite=true，且旧版本先进回收站

API（经 extensions/__init__.py::dispatch sub='market' 转入）：
  GET  /api/ext/market                       → 本地扩展列表（v1 兼容）
  POST /api/ext/market/toggle                → UI 扩展启停（v1 兼容）
  POST /api/ext/market/uninstall             → UI 扩展卸载（v1 兼容）
  GET  /api/ext/market/remote                → 读缓存的社区索引
  POST /api/ext/market/remote_refresh {url?} → 拉取/刷新社区索引（url 缺省用 settings 配置）
  POST /api/ext/market/dryrun  {url|path}    → 预检：只分诊不落盘，返回将安装的 id/kind/版本/权限
  POST /api/ext/market/install {url|path, overwrite?}      → 远程/本地安装
  POST /api/ext/market/uninstall_plugin {id} → 内核插件卸载（先尽力禁用再整目录移回收站）

settings.json 配置键：
  market.remoteIndex: "https://<host>/community.json"   # 社区索引地址（用户配置）
"""

import io
import json
import os
import re
import shutil
import tempfile
import time

from extensions import config_store

_DIR = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_DIR)
_TRASH = os.path.join(_ROOT, 'zf-trash')
_PLUGINS = os.path.join(_ROOT, 'plugins')
_CACHE = os.path.join(_ROOT, 'private', 'extensions', 'market_index.json')

# 安全的落盘目录名（manifest.id 可含点，如 manager.zf-console；目录名只做字符消毒）
_DIRNAME_OK = re.compile(r'[^A-Za-z0-9._-]')
_SEMVER = re.compile(r'^\d+(\.\d+){0,3}$')


# ====================================================== v1 本地管理（原样保留）
def _list():
    from extensions import ui_registry
    return ui_registry.list_manifests()


def _read_settings():
    with config_store.LOCK:
        return config_store.load_raw()


def _write_settings(data):
    config_store.save_raw(data)


def _trash_move(src, tag):
    """移入 zf-trash，返回目标路径。"""
    os.makedirs(_TRASH, exist_ok=True)
    dst = os.path.join(_TRASH, '%s-%s-%s' % (tag, os.path.basename(src),
                                             time.strftime('%Y%m%d_%H%M%S')))
    shutil.move(src, dst)
    return dst


# ====================================================== v2 远程市场
def _index_url():
    st = _read_settings()
    return str(((st.get('market') or {}).get('remoteIndex')) or '').strip()


def _fetch_index(url=None, force=False):
    """拉社区索引（复用 skill_import 关1/关2 下载闸门），缓存到 private/。"""
    url = (url or '').strip() or _index_url()
    if not url:
        raise ValueError('远程索引未配置：请在 settings.json 设 market.remoteIndex '
                         '（community.json 可托管在任意 git 仓库/raw 直链）')
    if not force:
        try:
            if os.path.isfile(_CACHE):
                with io.open(_CACHE, encoding='utf-8') as f:
                    cached = json.load(f)
                if cached.get('url') == url:
                    return cached.get('index')
        except Exception:
            pass
    from extensions import skill_import as si
    si._check_url(url)                      # 关1：SSRF 闸门（不豁免回环）
    raw = si._download(url)                 # 关2：20MB/30s 上限
    try:
        idx = json.loads(raw.decode('utf-8'))
    except Exception as e:
        raise ValueError('索引不是合法 JSON: %s' % e)
    if not isinstance(idx, dict) or not isinstance(idx.get('plugins'), list):
        raise ValueError('索引格式错误：缺少 plugins 数组')
    # 【索引治理接线 2026-12-05 alpha】按 market_governance（bravo P2/F 件）接缝完成接线：
    # 拉到索引先验签——reject（签名验证失败）拒绝采用防索引投毒；trusted/untrusted/unsigned 放行。
    try:
        from extensions import market_governance as _gov
        _g = _gov.inspect(idx)
        if _g.get('verdict') == 'reject':
            raise ValueError('索引验签失败，拒绝采用（防索引被篡改投毒）: %s' % (_g.get('detail') or ''))
    except ValueError:
        raise
    except Exception:
        pass  # 治理模块不可用时 fail-open（渐进迁移期容忍）
    os.makedirs(os.path.dirname(_CACHE), exist_ok=True)
    with io.open(_CACHE, 'w', encoding='utf-8') as f:
        json.dump({'url': url, 'fetched_at': time.time(), 'index': idx}, f, ensure_ascii=False, indent=1)
    return idx


def _ver_tuple(v):
    """'1.2.3' → (1,2,3)；非 semver 返回 None（比较时按字符串兜底）。"""
    v = str(v or '').strip().lstrip('vV')
    if _SEMVER.match(v):
        return tuple(int(x) for x in v.split('.'))
    return None


def version_newer(candidate, current):
    """candidate > current 时 True；任一非 semver 则字符串比较兜底。"""
    tc, tu = _ver_tuple(candidate), _ver_tuple(current)
    if tc and tu:
        while len(tc) < len(tu):
            tc += (0,)
        while len(tu) < len(tc):
            tu += (0,)
        return tc > tu
    return str(candidate or '') > str(current or '')


def _find_pkg_root(dest_dir):
    """manifest.json（插件/扩展）或 SKILL.md（技能包）在压缩包根或唯一一级子目录
    （兼容 GitHub zip 单层包裹）。

    【2026-12-06 alpha·组6f61】市场统一入口三形态：此前只认 manifest.json，
    agentskills.io/SKILL.md 形态包会被「找不到 manifest.json」拒收。"""
    for marker in ('manifest.json', 'SKILL.md'):
        if os.path.isfile(os.path.join(dest_dir, marker)):
            return dest_dir
    subs = []
    try:
        subs = [d for d in os.listdir(dest_dir)
                if os.path.isdir(os.path.join(dest_dir, d)) and not d.startswith(('_', '.'))]
    except OSError:
        return None
    hit = [os.path.join(dest_dir, d) for d in subs
           if os.path.isfile(os.path.join(dest_dir, d, 'manifest.json'))
           or os.path.isfile(os.path.join(dest_dir, d, 'SKILL.md'))]
    if len(hit) == 1:
        return hit[0]
    return None


def _classify(manifest):
    """分诊：内核插件 vs UI 扩展。返回 (kind, target_root, dirname) 或抛 ValueError。

    【2026-12-06 alpha·组6f61】SKILL.md 技能包不再走本函数——install() 在读
    manifest 前先探 SKILL.md，探测到即转 skill_import 六关管线（见 _install_skill）。"""
    pid = str(manifest.get('id') or '').strip()
    if not pid or len(pid) > 80 or pid.startswith('.'):
        raise ValueError('manifest 缺少合法 id')
    mtype = str(manifest.get('type') or '')
    entry_py = (manifest.get('entry') or {}).get('py') if isinstance(manifest.get('entry'), dict) else None
    if mtype in ('iframe-switch', 'link', 'panel', 'api-only'):
        kind = 'extension'
    elif entry_py or manifest.get('spec') == 1:
        kind = 'plugin'
    else:
        raise ValueError('无法分诊：manifest 既非 UI 扩展（type）也非内核插件（entry.py/spec=1）')
    target_root = _DIR if kind == 'extension' else _PLUGINS
    dirname = _DIRNAME_OK.sub('_', pid)[:80].strip('._') or 'unnamed'
    if dirname.lower() in ('__pycache__',):
        raise ValueError('非法目录名: ' + dirname)
    return kind, target_root, dirname


def _install_skill(pkg_root, dryrun=False, want_id=None, overwrite=False):
    """SKILL.md 技能包安装：直通 skill_import 六关管线（复用其全部安全闸门）。

    返回统一 info dict（kind='skill'），与 extension/plugin 返回结构对齐，
    前端市场面板无需分支处理。【组6f61·市场↔skill 打通】"""
    from extensions import skill_import as si
    # 从 SKILL.md YAML front-matter 提取 name/description（want_id 优先）
    name, desc = '', ''
    try:
        with io.open(os.path.join(pkg_root, 'SKILL.md'), encoding='utf-8-sig') as f:
            in_fm = False
            for ln in f:
                ln = ln.rstrip('\n')
                if ln.strip() == '---':
                    in_fm = not in_fm
                    continue
                if in_fm and ln.startswith('name:'):
                    name = ln.split(':', 1)[1].strip().strip('"\'')
                elif in_fm and ln.startswith('description:'):
                    desc = ln.split(':', 1)[1].strip().strip('"\'')[:200]
                if in_fm and name and desc:
                    break
    except Exception:
        pass
    if dryrun:
        sid = want_id or name or os.path.basename(pkg_root)
        return {'ok': True, 'kind': 'skill', 'id': sid, 'name': name or sid,
                'version': '0.0.0', 'dir': sid, 'target': os.path.join(si._SKILLS_DIR, sid),
                'description': desc, 'dryrun': True}
    r = si.install(path=pkg_root, want_id=want_id, overwrite=overwrite)
    # skill_import.install 返回 {ok, id, dir(dest), overwritten, ...}（失败抛 _ImportError）
    return {'ok': True, 'kind': 'skill', 'id': r.get('id'),
            'name': name or r.get('id'), 'version': '0.0.0',
            'dir': r.get('id'), 'target': r.get('dest') or r.get('dir'),
            'description': desc, 'installed': True,
            'is_update': bool(r.get('overwritten')),
            'note': '技能包已装至 skills/，重启会话或下次对话自动生效（SKILL.md 规范，'
                    '对齐 agentskills.io / Claude Code skills）'}


def _read_manifest(root):
    try:
        with io.open(os.path.join(root, 'manifest.json'), encoding='utf-8-sig') as f:
            return json.load(f)
    except Exception as e:
        raise ValueError('manifest.json 读取失败: %s' % e)


def _precheck_install(root, overwrite):
    """分诊+冲突检查，返回 (kind, target_root, dirname, target, manifest)。"""
    manifest = _read_manifest(root)
    kind, target_root, dirname = _classify(manifest)
    target = os.path.join(target_root, dirname)
    if os.path.exists(target) and not overwrite:
        raise ValueError('目标已存在: %s（覆盖请传 overwrite=true，旧版将移入回收站）' % dirname)
    return kind, target_root, dirname, target, manifest


def install(url=None, path=None, overwrite=False, dryrun=False, confirm=False):
    """统一安装入口：远程 url（六关管线）或本地 path（zip/tar.gz/目录）。

    返回 {'ok':True, 'kind', 'id', 'name', 'version', 'dir', 'target', 'permissions',
          'update_from'?, 'dryrun'}；dryrun 只分诊不落盘。"""
    from extensions import skill_import as si
    tmp_root = None
    try:
        if url:
            si._check_url(url)
            data = si._download(url)
            tmp_root = tempfile.mkdtemp(prefix='zf_market_')
            si._safe_extract(data, tmp_root)          # 关3：zip-slip/炸弹/符号链接
            pkg_root = _find_pkg_root(tmp_root)       # 关4：结构定位
            if not pkg_root:
                raise ValueError('压缩包内找不到 manifest.json / SKILL.md（根或唯一一级子目录）')
        elif path:
            path = os.path.abspath(str(path))
            if os.path.isdir(path):
                pkg_root = path                        # 本地目录直装（开发调试）
            elif os.path.isfile(path):
                tmp_root = tempfile.mkdtemp(prefix='zf_market_')
                with io.open(path, 'rb') as f:
                    si._safe_extract(f.read(), tmp_root)
                pkg_root = _find_pkg_root(tmp_root)
                if not pkg_root:
                    raise ValueError('包内找不到 manifest.json')
            else:
                raise ValueError('path 不存在: ' + path)
        else:
            raise ValueError('缺少 url 或 path')

        # 【组6f61·市场↔skill 打通】SKILL.md 技能包：直通 skill_import 六关管线，
        # 不再被「无法分诊」拒收——市场统一入口三形态（extension/plugin/skill）。
        # 注：install() 签名无 want_id，技能 id 一律由 SKILL.md front-matter 的 name 决定
        # （对齐 agentskills.io 规范：目录名=name）。
        if os.path.isfile(os.path.join(pkg_root, 'SKILL.md')):
            return _install_skill(pkg_root, dryrun=dryrun, want_id=None, overwrite=overwrite)

        kind, target_root, dirname, target, manifest = _precheck_install(pkg_root, overwrite)
        controlled = _is_controlled(manifest)
        if controlled and not dryrun and not confirm:
            raise ValueError('受控路径插件（声明 auth/relay/proxy 或 entry.py+http.route）：'
                             '安装必须显式 confirm=true（防供应链投毒，对齐 Chrome Web Store 审核流）')
        # 【市场治理 2026-12-05 alpha】签名验证接线（对标 Chrome Web Store 安装时验签）：
        # 有签名且载荷不一致（被篡改/再打包）→ 硬拒绝；有签名但发布者不在信任名单 → 需 confirm；
        # 无签名 → 放行但标记 unsigned（v1 宽松策略，面板可见警示）。
        sig_info = None
        try:
            from extensions import market_sign as _ms
            _v = _ms.verify_package(pkg_root, trusted_pub_hex_list=_ms._trusted_pub_hexes())
            if not _v.get('ok'):
                if _v.get('reason') == 'payload-hash-mismatch':
                    raise ValueError('签名验证失败：包内容与签名时不一致（疑似供应链篡改），拒绝安装')
                if _v.get('reason') == 'publisher-not-trusted' and not (dryrun or confirm):
                    raise ValueError('签名发布者不在信任名单：如确认信任请带 confirm=true 重试')
                sig_info = {'verified': False, 'reason': _v.get('reason')}
            else:
                sig_info = {'verified': True, 'signed_at': (_v.get('rec') or {}).get('signed_at')}
        except ValueError:
            raise
        except Exception:
            sig_info = {'verified': None, 'note': '签名模块不可用，跳过验签'}  # best-effort
        info = {
            'ok': True,
            'kind': kind,
            'id': manifest.get('id'),
            'name': manifest.get('name') or dirname,
            'version': str(manifest.get('version') or '0.0.0'),
            'dir': dirname,
            'target': target,
            'controlled': controlled,
            'permissions': manifest.get('permissions') or manifest.get('capabilities') or [],
            'requiredCaps': manifest.get('requiredCaps') or [],
            'optionalCaps': manifest.get('optionalCaps') or [],
            'signature': sig_info,
            'dryrun': bool(dryrun),
        }
        # 更新检测：目标已存在且 overwrite 时对比版本
        if os.path.exists(target):
            try:
                old = _read_manifest(target)
                info['update_from'] = str(old.get('version') or '0.0.0')
                info['is_update'] = version_newer(info['version'], info['update_from'])
            except Exception:
                pass
        if dryrun:
            return info

        # 关6：落盘（覆盖时旧版先回收站）
        if os.path.exists(target):
            _trash_move(target, 'market-overwrite')
        shutil.copytree(pkg_root, target)
        info['installed'] = True
        if kind == 'plugin':
            info['note'] = ('内核插件已落盘，默认未启用——请在插件面板启用（安装≠信任，'
                            '对齐 MV3 权限流）')
        return info
    finally:
        if tmp_root:
            shutil.rmtree(tmp_root, ignore_errors=True)


def uninstall_plugin(pid):
    """内核插件卸载：尽力先禁用（走 kernel 既有接口）→ 整目录移回收站。"""
    pid = str(pid or '').strip()
    if not pid:
        return {'ok': False, 'error': 'missing id'}
    # 找到插件所在目录（manifest.id 匹配）
    hit = None
    try:
        if os.path.isdir(_PLUGINS):
            for d in os.listdir(_PLUGINS):
                mp = os.path.join(_PLUGINS, d, 'manifest.json')
                if os.path.isfile(mp):
                    try:
                        with io.open(mp, encoding='utf-8-sig') as f:
                            if str(json.load(f).get('id') or '').strip() == pid:
                                hit = os.path.join(_PLUGINS, d)
                                break
                    except Exception:
                        continue
    except Exception as e:
        return {'ok': False, 'error': '扫描 plugins/ 失败: %s' % e}
    if not hit or os.path.dirname(hit) != _PLUGINS:
        return {'ok': False, 'error': '插件不存在: ' + pid}
    disabled_note = None
    try:
        from kernel import get_kernel          # server/kernel.py 提供 get_kernel
        get_kernel().disable(pid, force=True)  # 尽力禁用，失败不阻断卸载
        disabled_note = 'disabled'
    except Exception as e:
        disabled_note = 'disable skipped: %s' % e
    moved = _trash_move(hit, 'plugin-uninstall')
    return {'ok': True, 'id': pid, 'moved_to': moved, 'pre_disable': disabled_note}


def check_updates():
    """本地已装 vs 社区索引版本对比，返回有更新条目。"""
    idx = _fetch_index()
    installed = {}
    for root_dir in (_PLUGINS, _DIR):
        try:
            for d in os.listdir(root_dir):
                mp = os.path.join(root_dir, d, 'manifest.json')
                if os.path.isfile(mp):
                    try:
                        m = _read_manifest(os.path.join(root_dir, d))
                        pid = str(m.get('id') or '').strip()
                        if pid:
                            installed[pid] = m
                    except Exception:
                        continue
        except OSError:
            continue
    updates = []
    for item in idx.get('plugins', []):
        pid = str(item.get('id') or '').strip()
        m = installed.get(pid)
        if m and version_newer(item.get('version'), m.get('version')):
            updates.append({'id': pid, 'local': m.get('version'),
                            'remote': item.get('version'), 'source': item.get('source')})
    return {'ok': True, 'updates': updates, 'index_updated': idx.get('updated')}


# ====================================================== 车道A/B（2026-12-05 P2 bravo）
def _is_controlled(manifest):
    """车道B 内核件分诊细化：声明 auth/relay/proxy 的内核件（或 entry.py+http.route
    的网络路径插件）归「受控路径」——安装必须显式 confirm=true（dryrun 照常预检）。"""
    if not isinstance(manifest, dict):
        return False
    for k in ('auth', 'relay', 'proxy'):
        if manifest.get(k):
            return True
    entry = manifest.get('entry')
    is_kernel = bool((entry.get('py') if isinstance(entry, dict) else None) or manifest.get('spec') == 1)
    if manifest.get('spec') == 2 or 'requiredCaps' in manifest or 'optionalCaps' in manifest:
        caps = set(manifest.get('requiredCaps', [])) | set(manifest.get('optionalCaps', []))
    else:
        caps = set(manifest.get('capabilities', []))
    return is_kernel and 'http.route' in caps


def export_index(path=None):
    """车道A 种子索引：扫描本地已装（plugins/ + extensions/）导出 community.json。
    默认落 <root>/community.json，用户可再托管到任意 git 仓库/raw 直链（零服务器成本，
    对齐 Obsidian 社区市场模式）。"""
    out = []
    for root_dir, kind in ((_PLUGINS, 'plugin'), (_DIR, 'extension')):
        try:
            names = os.listdir(root_dir)
        except OSError:
            continue
        for d in names:
            if d.startswith(('_', '.', '__')) or d == 'skills':
                continue
            if not os.path.isfile(os.path.join(root_dir, d, 'manifest.json')):
                continue
            try:
                m = _read_manifest(os.path.join(root_dir, d))
            except Exception:
                continue
            pid = str(m.get('id') or '').strip()
            if not pid:
                continue
            out.append({
                'id': pid,
                'name': m.get('name') or d,
                'version': str(m.get('version') or '0.0.0'),
                'description': str(m.get('description') or '')[:200],
                'kind': kind,
                'download': '',   # 发布时填 zip/tar.gz 直链；留空则前端仅展示
                'requiredCaps': m.get('requiredCaps') or m.get('capabilities') or [],
                'optionalCaps': m.get('optionalCaps') or [],
            })
    idx = {'updated': time.time(), 'generator': 'zf-market-export/1', 'plugins': out}
    target = os.path.abspath(str(path)) if path else os.path.join(_ROOT, 'community.json')
    with io.open(target, 'w', encoding='utf-8') as f:
        json.dump(idx, f, ensure_ascii=False, indent=1)
    return {'ok': True, 'path': target, 'count': len(out)}


# ====================================================== 路由
def handle(handler, method, tail, body):
    action = tail[0] if isinstance(tail, list) and tail else (tail or '')
    body = body or {}

    if method == 'GET' and not action:
        handler._send_json({'ok': True, 'items': _list()}, 200)
        return True

    if method == 'GET' and action == 'remote':
        try:
            if os.path.isfile(_CACHE):
                with io.open(_CACHE, encoding='utf-8') as f:
                    cached = json.load(f)
                handler._send_json({'ok': True, 'url': cached.get('url'),
                                    'fetched_at': cached.get('fetched_at'),
                                    'index': cached.get('index')}, 200)
            else:
                handler._send_json({'ok': True, 'url': _index_url(), 'index': None}, 200)
        except Exception as e:
            handler._send_json({'ok': False, 'error': str(e)}, 500)
        return True

    if method == 'POST' and action == 'remote_refresh':
        try:
            idx = _fetch_index(url=body.get('url'), force=True)
            handler._send_json({'ok': True, 'count': len(idx.get('plugins', [])),
                                'updated': idx.get('updated')}, 200)
        except Exception as e:
            handler._send_json({'ok': False, 'error': str(e)}, 400)
        return True

    if method == 'POST' and action == 'dryrun':
        try:
            handler._send_json(install(url=body.get('url'), path=body.get('path'),
                                       overwrite=bool(body.get('overwrite')), dryrun=True), 200)
        except Exception as e:
            handler._send_json({'ok': False, 'error': str(e)}, 400)
        return True

    if method == 'POST' and action == 'install':
        try:
            handler._send_json(install(url=body.get('url'), path=body.get('path'),
                                       overwrite=bool(body.get('overwrite')),
                                       confirm=bool(body.get('confirm'))), 200)
        except Exception as e:
            handler._send_json({'ok': False, 'error': str(e)}, 400)
        return True

    if method == 'GET' and action == 'export_index':
        try:
            handler._send_json(export_index(path=(body.get('path') if isinstance(body, dict) else None)), 200)
        except Exception as e:
            handler._send_json({'ok': False, 'error': str(e)}, 400)
        return True

    # ---------------- 车道D：MV3 渐进授权管理口（2026-12-05 P2 bravo） ----------------
    if method == 'GET' and action == 'caps_pending':
        try:
            import plugin_caps
            handler._send_json({'ok': True, 'pending': plugin_caps.pending_list()}, 200)
        except Exception as e:
            handler._send_json({'ok': False, 'error': str(e)}, 500)
        return True

    if method == 'POST' and action == 'caps_grant':
        pid = str(body.get('id') or '').strip()
        caps = body.get('caps') or []
        revoke = bool(body.get('revoke'))
        if not pid or not isinstance(caps, list) or not caps:
            handler._send_json({'ok': False, 'error': 'missing id/caps'}, 400)
            return True
        try:
            import plugin_caps
            r = plugin_caps.grant(pid, caps, revoke=revoke)
            handler._send_json(r, 200)
        except Exception as e:
            handler._send_json({'ok': False, 'error': str(e)}, 400)
        return True

    if method == 'GET' and action == 'caps_audit':
        try:
            import plugin_caps
            handler._send_json({'ok': True, 'recent': plugin_caps.audit_recent(100)}, 200)
        except Exception as e:
            handler._send_json({'ok': False, 'error': str(e)}, 500)
        return True

    if method == 'POST' and action == 'uninstall_plugin':
        r = uninstall_plugin(body.get('id'))
        handler._send_json(r, 200 if r.get('ok') else 400)
        return True

    if method == 'POST' and action == 'check_updates':
        try:
            handler._send_json(check_updates(), 200)
        except Exception as e:
            handler._send_json({'ok': False, 'error': str(e)}, 400)
        return True

    # ---------------- 市场治理·签名与审核流（2026-12-05 alpha） ----------------
    if method == 'GET' and action == 'governance_status':
        try:
            from extensions import market_sign as ms
            handler._send_json({'ok': True, **ms.market_sign_status()}, 200)
        except Exception as e:
            handler._send_json({'ok': False, 'error': str(e)}, 500)
        return True

    if method == 'POST' and action == 'review_submit':
        pid = str(body.get('id') or '').strip()
        ver = str(body.get('version') or '0.0.0')
        if not pid:
            handler._send_json({'ok': False, 'error': 'missing id'}, 400)
            return True
        try:
            from extensions import market_sign as ms
            handler._send_json({'ok': True, 'id': pid, 'version': ver,
                                **ms.review_submit(pid, ver, submitter=str(body.get('submitter') or 'local'))}, 200)
        except Exception as e:
            handler._send_json({'ok': False, 'error': str(e)}, 400)
        return True

    if method == 'POST' and action == 'review_decide':
        pid = str(body.get('id') or '').strip()
        ver = str(body.get('version') or '')
        decision = str(body.get('decision') or '')
        if not pid or not ver or not decision:
            handler._send_json({'ok': False, 'error': 'missing id/version/decision'}, 400)
            return True
        try:
            from extensions import market_sign as ms
            r = ms.review_decide(pid, ver, decision)
            handler._send_json(r, 200 if r.get('ok') else 400)
        except Exception as e:
            handler._send_json({'ok': False, 'error': str(e)}, 400)
        return True

    if method == 'GET' and action == 'review_status':
        try:
            from extensions import market_sign as ms
            handler._send_json({'ok': True, 'review': ms.review_status(body.get('id'))}, 200)
        except Exception as e:
            handler._send_json({'ok': False, 'error': str(e)}, 500)
        return True

    if method == 'POST' and action == 'trust_publisher':
        pub = str(body.get('pub_hex') or '').strip().lower()
        if len(pub) != 64:
            handler._send_json({'ok': False, 'error': 'pub_hex 需 64 位 hex（ed25519 raw 公钥）'}, 400)
            return True
        try:
            from extensions import market_sign as ms
            handler._send_json(ms.trust_publisher(pub, revoke=bool(body.get('revoke'))), 200)
        except Exception as e:
            handler._send_json({'ok': False, 'error': str(e)}, 400)
        return True

    if method == 'POST' and action == 'toggle':
        ext_id = body.get('id')
        enabled = bool(body.get('enabled', True))
        if not ext_id:
            handler._send_json({'ok': False, 'error': 'missing id'}, 400)
            return True
        st = _read_settings()
        ui = st.setdefault('ui', {})
        disabled = [d for d in (ui.get('disabled') or []) if d != ext_id]
        if not enabled:
            disabled.append(ext_id)
        ui['disabled'] = disabled
        _write_settings(st)
        handler._send_json({'ok': True, 'id': ext_id, 'enabled': enabled}, 200)
        return True

    if method == 'POST' and action == 'uninstall':
        ext_id = body.get('id')
        src = os.path.abspath(os.path.join(_DIR, ext_id or ''))
        # 安全护栏：必须位于 extensions/ 直接子级且真实存在
        if (not ext_id or os.path.dirname(src) != _DIR
                or not os.path.isdir(src) or ext_id in ('__pycache__',)):
            handler._send_json({'ok': False, 'error': 'invalid extension id'}, 400)
            return True
        dst = _trash_move(src, 'ext')
        # 顺手解除停用名单
        st = _read_settings()
        ui = st.setdefault('ui', {})
        ui['disabled'] = [d for d in (ui.get('disabled') or []) if d != ext_id]
        _write_settings(st)
        handler._send_json({'ok': True, 'id': ext_id, 'moved_to': dst}, 200)
        return True

    handler._send_json({'ok': False, 'error': 'method not allowed'}, 405)
    return True
