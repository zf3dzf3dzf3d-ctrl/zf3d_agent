# -*- coding: utf-8 -*-
"""engine_x4 -- 四期动作包（浏览器攻坚四期 bravo 席，2026-12-06）

一/二/三期（engine_x/x2/x3：81 动作基线）零改动；本文件零侵入挂载：
卸载 = 删 __init__.py 里 import engine_x4 一行。

四件能力（四期蓝图定稿，对标 browser-use / playwright-mcp / stagehand 短板清单）：
  1. shadow_deep：closed shadow DOM 穿透（CDP DOM.getDocument depth=-1 pierce=True——
     本机 Chrome/158 实证 captureSnapshot 全参数 Invalid 后换道，见 tmp/bravo_p01_matrix.py）。
     mode=tree 行式穿透树 / mode=html 回查 outerHTML / mode=node outerHTML+视口坐标+闭影直击。
  2. net_capture：network 响应体全量落盘（监听先挂幂等、body 落 private/browser_net/<session>/，
     index 清单可查、大小封顶防爆盘；net_dump 环形缓冲之上的 body 级全量）。
  3. tab_group：标签组批量管理（list 按域名聚合分组 / close / reload / close_others，
     Playwright BrowserContext.pages 全局视图——tabs 动作单页视角之上的组视角）。
  4. vclick：视觉定位兜底（第 7 级自愈：截图→模板匹配→质心坐标→人性行为轨迹点击。
     cv2.matchTemplate 优先，无 opencv 自动降级 PIL+numpy 金字塔 NCC——本机无 cv2 实测走 PIL 路径）。
     mode=save 支持从当前截图裁剪存模板库（private/browser_vtpl/<session>/），模板自给自足。
"""
from . import engine
from .engine import register, PlaywrightError
import os
import io
import re
import time
import json
import random

# ============ 公共：路径与安全 ============

_PRIVATE = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                        '..', '..', 'private'))


def _session_tag(s):
    """会话名（落盘目录用）：sid/name 兜底 default。"""
    tag = getattr(s, 'sid', None) or getattr(s, 'name', None) or 'default'
    return re.sub(r'[^0-9A-Za-z_-]+', '_', str(tag))[:60] or 'default'


def _safe_name(txt, maxlen=48):
    txt = re.sub(r'[^0-9A-Za-z._-]+', '_', str(txt or ''))
    return (txt[:maxlen] or 'item')


# ============ 1. shadow_deep：closed shadow DOM 穿透（CDP DOM 域） ============
# 注：DOMSnapshot.captureSnapshot 在本机 Chrome/158 全参数组合均 Invalid parameters
#（bravo 复现矩阵 2026-12-06 钉死），换道 DOM.getDocument(depth=-1, pierce=True)——
# 同样穿透全部 shadow root（含 closed），且拿到的 backendNodeId 可喂
# DOM.resolveNode/getBoxModel/scrollIntoViewIfNeeded：查 HTML、取视口坐标、直击闭影元素。

def _fmt_attrs(attrs):
    """attributes 平铺数组 [k1,v1,k2,v2..] → 短文本（id/class/data-zfref/type/name 优先）。"""
    if not attrs:
        return ''
    pairs = [(str(attrs[i]), str(attrs[i + 1])) for i in range(0, len(attrs) - 1, 2)]
    keep = [p for p in pairs if p[0] in ('id', 'class', 'data-zfref', 'type', 'name')]
    return ' ' + ' '.join('%s=%s' % (k, v[:30]) for k, v in keep[:3])


def _dom_tree_lines(node, depth, lines, max_lines):
    if len(lines) >= max_lines:
        return
    name = (node.get('nodeName') or '?').strip()
    val = str(node.get('nodeValue') or '').replace('\n', ' ').strip()
    tagtxt = name + _fmt_attrs(node.get('attributes'))
    srs = node.get('shadowRoots') or []
    if srs:
        tagtxt += ' [shadow×%d]' % len(srs)
    line = '%s%s%s' % ('  ' * min(depth, 14), tagtxt,
                       (' | ' + val[:100]) if val else '')
    lines.append('backendNodeId=%s %s' % (node.get('backendNodeId'), line))
    for sr in srs:
        if len(lines) >= max_lines:
            return
        lines.append('  ' * min(depth + 1, 14) + '#shadow-root(%s)' %
                     (sr.get('shadowRootType') or 'open'))
        for ch in (sr.get('children') or []):
            _dom_tree_lines(ch, depth + 2, lines, max_lines)
    for ch in (node.get('children') or []):
        _dom_tree_lines(ch, depth + 1, lines, max_lines)


def _dom_find(node, text=None, tag=None, acc=None):
    """pierce 树（含 shadowRoots）深度优先找节点：text 匹配 nodeValue/attributes，tag 匹配 nodeName。"""
    acc = [] if acc is None else acc

    def _walk(n):
        if text:
            blob = json.dumps({'v': n.get('nodeValue') or '', 'a': n.get('attributes') or []},
                              ensure_ascii=False)
            if text in blob or text in (n.get('nodeName') or ''):
                acc.append(n)
        elif tag:
            if (n.get('nodeName') or '').lower() == tag.lower():
                acc.append(n)
        for ch in (n.get('children') or []):
            _walk(ch)
        for sr in (n.get('shadowRoots') or []):
            _walk(sr)

    _walk(node)
    return acc


@register('shadow_deep')
def _act_shadow_deep(engine_s, params):
    """closed shadow DOM 穿透（CDP DOM.getDocument depth=-1 pierce=True，连 closed 一起抓）。
    mode=tree(默认): 输出行式树（backendNodeId= 前缀），max_lines 限行；text= 只回命中节点。
    mode=html: backend_node_id= → resolveNode+callFunctionOn 回查节点 outerHTML。
    mode=node: backend_node_id=（或 text= 按文本搜）→ outerHTML + 视口坐标(x,y,w,h)；
               click=true 且拿到坐标 → 人性行为轨迹点击（闭影内元素唯一正规点击路径）。
    注：闭影内元素也可走 vclick 视觉兜底。
    """
    s = engine_s
    mode = str(params.get('mode') or 'tree').lower()
    max_lines = max(50, min(int(params.get('max_lines') or 400), 2000))

    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        session = ctx.new_cdp_session(page)
        try:
            if mode in ('html', 'node'):
                bid = params.get('backend_node_id')
                if not bid:
                    if mode == 'node' and params.get('text'):
                        doc = session.send('DOM.getDocument', {'depth': -1, 'pierce': True})
                        hits = _dom_find(doc.get('root') or {}, text=str(params.get('text')))
                        if not hits:
                            return {'ok': False, 'error': 'text=%s 在穿透树（含closed shadow）未命中节点' % params.get('text')}
                        # 文本节点无 outerHTML：优先元素节点（带 attributes 的命中项）
                        elem_hits = [n for n in hits if n.get('attributes') is not None]
                        bid = (elem_hits or hits)[0].get('backendNodeId')
                    else:
                        return {'ok': False, 'error': 'mode=%s 需 backend_node_id=（先 mode=tree 拿 backendNodeId）' % mode}
                bid = int(bid)
                try:
                    ro = session.send('DOM.resolveNode', {'backendNodeId': bid})
                    oid = (ro or {}).get('object', {}).get('objectId')
                    if not oid:
                        return {'ok': False, 'error': 'resolveNode 失败（backend_node_id=%s 节点可能已随导航销毁，重跑 tree）' % bid}
                    r2 = session.send('Runtime.callFunctionOn', {
                        'objectId': oid,
                        'functionDeclaration':
                            'function(){ var el = this.nodeType === 3 ? '
                            'this.parentElement : this; return el ? el.outerHTML : ""; }',
                        'returnByValue': True})
                    html = str((r2 or {}).get('result', {}).get('value', ''))[:20000]
                except PlaywrightError as e:
                    return {'ok': False, 'error': 'CDP 回查失败: %s' % str(e)[:200]}
                out = {'ok': True, 'mode': mode, 'backend_node_id': bid, 'html': html}
                if mode == 'html':
                    return out
                # node 模式：回查视口坐标（先滚动进视口再取盒模型）
                try:
                    session.send('DOM.scrollIntoViewIfNeeded', {'backendNodeId': bid})
                except PlaywrightError:
                    pass  # 已在视口内或不可滚，用当前坐标
                bm = session.send('DOM.getBoxModel', {'backendNodeId': bid})
                content = (bm.get('model') or {}).get('content') or []
                if len(content) >= 8:
                    xs, ys = content[0::2], content[1::2]
                    x, y = min(xs), min(ys)
                    w, h = max(xs) - x, max(ys) - y
                    out.update({'x': round(x, 1), 'y': round(y, 1),
                                'w': round(w, 1), 'h': round(h, 1)})
                    if params.get('click'):
                        ccx, ccy = x + w / 2.0, y + h / 2.0
                        try:
                            _human_vmove(page, ccx, ccy)
                            page.mouse.down()
                            time.sleep(random.uniform(0.03, 0.09))
                            page.mouse.up()
                            out['clicked'] = True
                        except PlaywrightError as e:
                            out['clicked'] = False
                            out['click_err'] = str(e)[:150]
                    else:
                        out['clicked'] = False
                else:
                    out['coords_err'] = 'getBoxModel 无 content（可能 display:none）'
                return out
            # ---- tree 模式 ----
            try:
                doc = session.send('DOM.getDocument', {'depth': -1, 'pierce': True})
            except PlaywrightError as e:
                return {'ok': False, 'error': 'DOM.getDocument 失败: %s' % str(e)[:200]}
            root = doc.get('root') or {}
            lines = []
            text = params.get('text')
            if text:
                hits = _dom_find(root, text=str(text))
                for n in hits[:max_lines]:
                    lines.append('backendNodeId=%s %s | %s' % (
                        n.get('backendNodeId'), n.get('nodeName'),
                        str(n.get('nodeValue') or '')[:100]))
                return {'ok': True, 'mode': 'tree', 'url': page.url,
                        'text': str(text), 'matches': len(hits),
                        'lines': lines, 'total_lines': len(lines),
                        'tip': 'mode=node&backend_node_id= 回查 HTML+坐标，click=true 直击'}
            _dom_tree_lines(root, 0, lines, max_lines)
            n_shadow = sum(1 for ln in lines if '#shadow-root' in ln or '[shadow' in ln)
            return {'ok': True, 'mode': 'tree', 'url': page.url,
                    'lines': lines, 'total_lines': len(lines),
                    'shadow_nodes': n_shadow,
                    'truncated': len(lines) >= max_lines,
                    'tip': 'backendNodeId=后端节点id；mode=html|node&backend_node_id= 回查 HTML/坐标/点击；'
                           '闭影内元素也可走 vclick 视觉兜底'}
        finally:
            try:
                session.detach()
            except PlaywrightError:
                pass
    return engine._act_run(s, params, _do)


# ============ 2. net_capture：network 响应体全量落盘 ============

_NETCAP_BODY_MAX_DEFAULT = 5 * 1024 * 1024  # 单响应体默认封顶 5MB


@register('net_capture')
def _act_net_capture(engine_s, params):
    """network 响应体全量落盘（先 mode=on 挂监听，之后所有页面流量自动落盘）。
    mode=on/off/status/list/clear。
    落盘：private/browser_net/<session>/NNN_url.meta.json + NNN_url.body（原始字节）。
    单体超 max_body_mb（默认5）截断存头部，meta.truncated=true。
    """
    s = engine_s
    mode = str(params.get('mode') or 'status').lower()

    def _dir_of():
        d = os.path.join(_PRIVATE, 'browser_net', _session_tag(s))
        os.makedirs(d, exist_ok=True)
        return d

    def _on_resp(cap, resp):
        """响应监听：body 落盘。异常吞掉计数（监听器不能抛）。"""
        try:
            if not cap.get('on'):
                return
            cap['seen'] = cap.get('seen', 0) + 1
            url = resp.url or ''
            # 过滤（keyword 包含匹配，未配不过滤）
            kw = cap.get('keyword')
            if kw and kw not in url:
                return
            maxb = cap.get('max_body', _NETCAP_BODY_MAX_DEFAULT)
            body = b''
            truncated = False
            try:
                body = resp.body() or b''
                if len(body) > maxb:
                    body = body[:maxb]
                    truncated = True
            except PlaywrightError:
                truncated = None  # body 不可取（流式/缓存失效），meta 照记
            except Exception:
                truncated = None
            cap['idx'] = cap.get('idx', 0) + 1
            seq = cap['idx']
            base = '%03d_%s' % (seq, _safe_name(re.sub(r'^https?://', '', url)))
            d = cap['dir']
            meta = {'seq': seq, 'url': url[:2000], 'status': resp.status,
                    'ok': getattr(resp, 'ok', None),
                    'content_type': (resp.headers or {}).get('content-type', ''),
                    'bytes': len(body), 'truncated': truncated,
                    'ts': time.time()}
            if truncated is None:
                meta['body_err'] = 'body 不可取（响应已消费/流式）'
            with io.open(os.path.join(d, base + '.meta.json'), 'w',
                         encoding='utf-8') as f:
                json.dump(meta, f, ensure_ascii=False, indent=1)
            if body:
                with io.open(os.path.join(d, base + '.body'), 'wb') as f:
                    f.write(body)
                cap.setdefault('items', []).append(meta)
        except Exception:
            try:
                cap['err'] = cap.get('err', 0) + 1
            except Exception:
                pass

    def _attach(ctx, cap):
        """ctx 全部现有页 + 新页挂监听（幂等：页集合去重）。"""
        if 'pages' not in cap:
            cap['pages'] = set()

        def _bind(p):
            if p in cap['pages']:
                return
            p.on('response', lambda r: _on_resp(cap, r))
            cap['pages'].add(p)

        for p in ctx.pages:
            _bind(p)

        def _on_page(p):
            if cap.get('on'):
                _bind(p)
        if 'ctx_hook' not in cap:
            ctx.on('page', _on_page)
            cap['ctx_hook'] = True

    def _do():
        ctx, page = s._ensure()
        cap = getattr(s, '_net_cap', None)
        if cap is None:
            cap = {'on': False, 'idx': 0, 'seen': 0}
            s._net_cap = cap
        if mode == 'on':
            cap['on'] = True
            cap['dir'] = _dir_of()
            cap['keyword'] = params.get('keyword') or None
            try:
                cap['max_body'] = max(64 * 1024, int(float(params.get('max_body_mb') or 5) * 1024 * 1024))
            except (TypeError, ValueError):
                cap['max_body'] = _NETCAP_BODY_MAX_DEFAULT
            _attach(ctx, cap)
            return {'ok': True, 'mode': 'on', 'dir': cap['dir'],
                    'keyword': cap['keyword'],
                    'max_body_mb': round(cap['max_body'] / 1048576.0, 2),
                    'pages_watched': len(cap.get('pages', [])),
                    'note': '监听已挂（现有页+新页）；off 停止；list 看清单'}
        if mode == 'off':
            cap['on'] = False
            return {'ok': True, 'mode': 'off', 'captured': cap.get('idx', 0)}
        if mode == 'list':
            d = cap.get('dir') or _dir_of()
            rows = []
            for fn in sorted(os.listdir(d))[-200:]:
                if fn.endswith('.meta.json'):
                    try:
                        with io.open(os.path.join(d, fn), encoding='utf-8') as f:
                            rows.append(json.load(f))
                    except (OSError, ValueError):
                        pass
            return {'ok': True, 'mode': 'list', 'dir': d, 'count': len(rows),
                    'items': rows[-100:]}
        if mode == 'clear':
            d = _dir_of()
            n = 0
            for fn in os.listdir(d):
                try:
                    os.remove(os.path.join(d, fn))
                    n += 1
                except OSError:
                    pass
            cap['idx'] = 0
            cap['items'] = []
            return {'ok': True, 'mode': 'clear', 'removed': n}
        return {'ok': True, 'mode': 'status', 'on': cap.get('on', False),
                'captured': cap.get('idx', 0), 'seen': cap.get('seen', 0),
                'listener_err': cap.get('err', 0),
                'dir': cap.get('dir'),
                'pages_watched': len(cap.get('pages', []))}
    return engine._act_run(s, params, _do)


# ============ 3. tab_group：标签组批量管理 ============

def _page_title(p):
    try:
        return (p.title() or '')[:120]
    except PlaywrightError:
        return ''


@register('tab_group')
def _act_tab_group(engine_s, params):
    """标签组批量管理（BrowserContext.pages 组视角）。
    mode=list(默认): 按域名聚合分组 + 全页清单。
    mode=close:   url 匹配（contains）的页批量关闭（include_active=false 默认保护活动页）。
    mode=reload:  url 匹配页批量 reload。
    mode=close_others: 只保留 url 匹配页，其余全关。
    """
    s = engine_s
    mode = str(params.get('mode') or 'list').lower()
    pat = params.get('url')

    def _match(p):
        if not pat:
            return True
        try:
            return str(pat) in (p.url or '')
        except PlaywrightError:
            return False

    def _do():
        ctx, page = s._ensure()
        pages = list(ctx.pages)
        if mode == 'list':
            rows = []
            for i, p in enumerate(pages):
                try:
                    u = p.url or ''
                except PlaywrightError:
                    u = ''
                rows.append({'index': i, 'url': u[:300], 'title': _page_title(p),
                             'active': p is page})
            groups = {}
            for r in rows:
                m = re.match(r'^[a-z]+://([^/?#]+)', r['url'])
                dom = (m.group(1) if m else '(other)').lower()
                groups.setdefault(dom, []).append(r['index'])
            return {'ok': True, 'mode': 'list', 'total': len(rows),
                    'pages': rows, 'groups': groups,
                    'note': 'groups=域名->[页index]；close/reload 传 url=子串匹配'}
        hit = [p for p in pages if _match(p)]
        if mode == 'close':
            closed = []
            for p in hit:
                if p is page and not params.get('include_active'):
                    continue
                try:
                    u = p.url
                    p.close()
                    closed.append(u[:200])
                except PlaywrightError:
                    pass
            return {'ok': True, 'mode': 'close', 'matched': len(hit),
                    'closed': len(closed), 'closed_urls': closed,
                    'kept_active': bool(pat) and (page in hit)}
        if mode == 'reload':
            done = []
            for p in hit:
                try:
                    p.reload(timeout=30000)
                    done.append((p.url or '')[:200])
                except PlaywrightError as e:
                    done.append('ERR %s' % str(e)[:80])
            return {'ok': True, 'mode': 'reload', 'matched': len(hit),
                    'reloaded': done}
        if mode == 'close_others':
            if not pat:
                return {'ok': False, 'error': 'close_others 必须带 url=（拒绝无条件全关）'}
            keep = set(id(p) for p in hit)
            if not keep:
                return {'ok': False, 'error': '匹配页为空：关闭全部会杀掉活动页，已拒绝（防自杀保护）',
                        'hint': 'url=子串需至少命中 1 页（含活动页）'}
            closed = []
            for p in pages:
                if id(p) in keep:
                    continue
                try:
                    u = p.url
                    p.close()
                    closed.append(u[:200])
                except PlaywrightError:
                    pass
            return {'ok': True, 'mode': 'close_others', 'kept': len(keep),
                    'closed': len(closed), 'closed_urls': closed}
        return {'ok': False, 'error': '未知 mode: %s（list/close/reload/close_others）' % mode}
    return engine._act_run(s, params, _do)


# ============ 4. vclick：视觉定位兜底（第 7 级自愈） ============

_VTPL_DIR = os.path.join(_PRIVATE, 'browser_vtpl')


# ---- 六期第8组-B3（2026-12-06 bravo）：语义层 + 模板失效检测 ----
# 对标 SoM(Set-of-Mark)/Anthropic Computer-Use「先结构候选、后视觉确认」路线：
#   semantic=auto(默认)：可交互元素候选区匹配 → 未过阈值自动落回全屏（旧行为兜底）
#   semantic=on：只走候选区匹配，失败不落全屏（防全屏误命中），返回 top5 候选清单
#   semantic=off：纯全屏匹配（完全兼容旧路径）
# 模板台账 _meta.json：miss_streak 连续 miss>=3 标 stale（页面改版/DPI变化/动态渲染探测）


def _vtpl_meta_load(vdir):
    p = os.path.join(vdir, '_meta.json')
    try:
        with io.open(p, 'r', encoding='utf-8') as f:
            d = json.load(f)
            return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _vtpl_meta_save(vdir, meta):
    p = os.path.join(vdir, '_meta.json')
    try:
        with io.open(p, 'w', encoding='utf-8') as f:
            json.dump(meta, f, ensure_ascii=False)
    except Exception:
        pass  # 台账损坏不影响主流程


def _scale_ladder(save_dpr, cur_dpr):
    """多尺度档：1.0 + cur/save 及其互倒数（DPI 补偿双向覆盖）+ 0.8/1.25 兜底档。
    模板保存于 save_dpr、截图为 cur_dpr：模板需缩放 cur/save 倍才能对齐物理像素。"""
    lad = [1.0]
    try:
        r = float(cur_dpr or 1.0) / float(save_dpr or 1.0)
        for cand in (r, (1.0 / r) if r else 0.0):
            if cand and abs(cand - 1.0) > 0.06 and 0.3 < cand < 3.0 and not any(abs(cand - s) < 0.02 for s in lad):
                lad.append(round(cand, 4))
    except Exception:
        pass
    for s in (0.8, 1.25):
        if not any(abs(s - x) < 0.02 for x in lad):
            lad.append(s)
    return lad


_SEM_CAND_JS = r"""() => {
  const out = []; const seen = new Set();
  const vw = window.innerWidth, vh = window.innerHeight;
  const ROLE_RE = /^(button|link|tab|menuitem|switch|checkbox|radio|option|treeitem)$/;
  const want = (el) => {
    const tag = el.tagName.toLowerCase();
    if (tag === 'button' || tag === 'a' || tag === 'input' || tag === 'select'
        || tag === 'textarea' || tag === 'summary' || tag === 'label') return true;
    const role = el.getAttribute && el.getAttribute('role');
    if (role && ROLE_RE.test(role)) return true;
    if (el.onclick) return true;
    return false;
  };
  const grab = (el) => {
    let r; try { r = el.getBoundingClientRect(); } catch (e) { return; }
    const w = r.width, h = r.height;
    if (w < 2 || h < 2) return;
    if (r.bottom < -4 || r.top > vh + 4 || r.right < -4 || r.left > vw + 4) return;
    let txt = '';
    try {
      txt = (el.getAttribute('aria-label') || el.innerText || el.value || el.title
             || el.getAttribute('placeholder') || '').trim().replace(/\s+/g, ' ').slice(0, 40);
    } catch (e) {}
    const key = Math.round(r.left) + ',' + Math.round(r.top) + ',' + Math.round(w) + ',' + Math.round(h) + '|' + txt;
    if (seen.has(key)) return;
    seen.add(key);
    out.push({ tag: el.tagName.toLowerCase(), role: (el.getAttribute && el.getAttribute('role')) || '',
               aria: ((el.getAttribute && el.getAttribute('aria-label')) || '').slice(0, 40),
               id: (el.id || '').slice(0, 40), text: txt,
               bbox: [Math.max(0, Math.round(r.left)), Math.max(0, Math.round(r.top)),
                      Math.round(w), Math.round(h)] });
  };
  const walk = (root) => {
    let els; try { els = root.querySelectorAll('*'); } catch (e) { return; }
    for (const el of els) {
      if (out.length >= 240) return;
      if (want(el)) grab(el);
    }
  };
  walk(document);
  try {
    for (const el of document.querySelectorAll('*')) {
      if (el.shadowRoot) walk(el.shadowRoot);
      if (out.length >= 240) break;
    }
  } catch (e) {}
  return out;
}"""


def _semantic_candidates(page, max_n=240):
    """收集视口内可交互元素候选（tag/role/aria/text/bbox）。
    DOM 直查路线（零新依赖）；open shadowRoot 递归穿透，closed 交给 shadow_deep 动作兜底。
    注：OCR 在本机不可用（无 tesseract/paddle），语义锚点以 DOM 结构替代——同属
    「语义先行」范式且信息量更高（bbox+角色+文本 vs 纯文字框）。"""
    raw = page.evaluate(_SEM_CAND_JS) or []
    out = []
    for c in raw[:max_n]:
        try:
            bb = c.get('bbox') or [0, 0, 0, 0]
            if len(bb) == 4 and all(isinstance(v, (int, float)) for v in bb):
                out.append(c)
        except Exception:
            continue
    return out


def _match_in_region(np_, img, tpl, bbox, pad=6, scales=(1.0,)):
    """候选区匹配：bbox 外扩 pad 裁剪窗口，模板多尺度滑窗匹配（复用 _match_visual）。
    返回 (cx, cy, score, method, tpl_std) 绝对视口坐标（物理像素）；无可匹配尺度返回 None。"""
    try:
        x, y, w, h = [int(v) for v in bbox]
    except Exception:
        return None
    W, H = img.size
    x0, y0 = max(0, x - pad), max(0, y - pad)
    x1, y1 = min(W, x + w + pad), min(H, y + h + pad)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    region = img.crop((x0, y0, x1, y1))
    best = None
    for sc in scales:
        try:
            if abs(sc - 1.0) < 1e-3:
                t2 = tpl
            else:
                t2 = tpl.resize((max(4, int(tpl.size[0] * sc)), max(4, int(tpl.size[1] * sc))),
                                Image.LANCZOS if hasattr(Image, 'LANCZOS') else Image.BICUBIC)
        except Exception:
            continue
        rw, rh = region.size
        tw2, th2 = t2.size
        if rw < tw2 or rh < th2:
            # 窗口装不下缩放后模板（如 DPI 放大/外部大模板）：按缺口自动扩窗重裁一次
            need_x = (tw2 - rw) // 2 + 8
            need_y = (th2 - rh) // 2 + 8
            x0b, y0b = max(0, x0 - need_x), max(0, y0 - need_y)
            x1b, y1b = min(W, x1 + need_x), min(H, y1 + need_y)
            region = img.crop((x0b, y0b, x1b, y1b))
            x0, y0, x1, y1 = x0b, y0b, x1b, y1b
            rw, rh = region.size
            if rw < tw2 or rh < th2:
                continue
        gx, gy, score, tpl_std, eng = _match_visual(np_, region, t2)
        if gx < 0:
            continue
        if best is None or score > best[2]:
            best = (x0 + gx + tw2 / 2.0, y0 + gy + th2 / 2.0, score,
                    'sem:%s@%.2fx' % (eng, sc), tpl_std)
    return best


def _gray(np_, pil_img):
    return np_.asarray(pil_img.convert('L'), dtype=np_.float32)


def _match_cv2(np_, img_g, tpl_g):
    import cv2  # 有 opencv 走官方 matchTemplate
    r = cv2.matchTemplate(img_g, tpl_g, cv2.TM_CCOEFF_NORMED)
    _, score, _, loc = cv2.minMaxLoc(r)
    return int(loc[0]), int(loc[1]), float(score)


def _match_pil(np_, img_g, tpl_g):
    """全窗 NCC：FFT 互关联动积分图（O(N log N)，内存 MB 级）。
    注：sliding_window_view 物化版在真实视口会分配 (H',W',th,tw) 大张量
    （1280x800+160x52 模板≈26GiB）直接 OOM，已废弃（bravo 实证 2026-12-06）。
    零方差位置（纯色）NCC 分母→0 记 -1 分，交由低方差 RGB 均值兜底接管。"""
    ih, iw = img_g.shape
    th, tw = tpl_g.shape
    if ih < th or iw < tw:
        return -1, -1, 0.0
    img = img_g.astype(np_.float64)
    tpl = tpl_g.astype(np_.float64)
    n = float(th * tw)
    # 窗口和/平方和（积分图 O(1)/窗）
    ii = np_.zeros((ih + 1, iw + 1))
    ii[1:, 1:] = np_.cumsum(np_.cumsum(img, axis=0), axis=1)
    ii2 = np_.zeros((ih + 1, iw + 1))
    ii2[1:, 1:] = np_.cumsum(np_.cumsum(img * img, axis=0), axis=1)
    s1 = ii[th:, tw:] - ii[:-th, tw:] - ii[th:, :-tw] + ii[:-th, :-tw]
    s2 = ii2[th:, tw:] - ii2[:-th, tw:] - ii2[th:, :-tw] + ii2[:-th, :-tw]
    # FFT 交叉互相关（共轭法，零填充下无卷绕）：corr[i,j] = Σ img[i+u, j+v]·tpl[u,v]，
    # 有效输出区恰为 [0:H-th+1, 0:W-tw+1]（bravo 探针5 实证：共轭不裁剪=ground truth；
    # 共轭+[th-1:tw-1:] 裁剪是错的，那才是翻转法/相关法两种约定混淆的根源）
    F1 = np_.fft.rfft2(img, (ih, iw))
    F2 = np_.conj(np_.fft.rfft2(tpl, (ih, iw)))
    corr = np_.fft.irfft2(F1 * F2, (ih, iw))[:ih - th + 1, :iw - tw + 1]
    t_mean = float(tpl.mean())
    t_denom = float(np_.sqrt(((tpl - t_mean) ** 2).sum()))
    num = corr - s1 * t_mean
    var_w = np_.maximum(s2 - s1 * s1 / n, 0.0)
    den = np_.sqrt(var_w) * t_denom
    if corr.shape != s1.shape:  # 形状硬保证（防御未来 numpy 行为变化）
        oh, ow = s1.shape
        corr = corr[:oh, :ow]
        num = num[:oh, :ow]
        den = den[:oh, :ow]
    ncc = np_.where(den > 1e-6, num / np_.maximum(den, 1e-12), -1.0)
    ncc = np_.clip(ncc, -1.0, 1.0)
    iy, ix = np_.unravel_index(int(np_.argmax(ncc)), ncc.shape)
    return int(ix), int(iy), float(ncc[iy, ix])


def _match_visual(np_, img, tpl):
    """统一视觉匹配入口：NCC（cv2 优先/pil 兜底）+ 低方差模板 RGB 均值兜底（取优）。
    低方差（纯色/近纯色按钮）下 NCC 分母→0 恒 0 分是数学本性，非实现 bug
    （bravo 数值复现 2026-12-06：纹理模板 score=1.0 精确命中，纯色模板恒 0）。
    返回 (gx, gy, score, tpl_std, method)；gx=-1 表示模板大于视口。"""
    tg = _gray(np_, img)
    tpl_g = _gray(np_, tpl)
    tpl_std = float(tpl_g.std())
    method = 'pil-ncc'
    try:
        import cv2  # noqa
        method = 'cv2'
        gx, gy, score = _match_cv2(np_, tg, tpl_g)
    except ImportError:
        try:
            gx, gy, score = _match_pil(np_, tg, tpl_g)
        except Exception as e:  # NCC 数值异常（内存/形状）→ RGB 均值兜底独立路径接管
            m2 = _match_mean_rgb(np_, img, tpl)
            if m2 is None:
                return -1, -1, 0.0, tpl_std, 'rgb-mean(ncc-err:%s)' % str(e)[:30]
            gx, gy, score = m2
            return gx, gy, score, tpl_std, 'pil-rgb-mean(ncc-fallback)'
    except Exception as e:  # cv2 在但调用失败（尺寸/类型）→ PIL 路径
        gx, gy, score = _match_pil(np_, tg, tpl_g)
        method = 'pil-ncc(fb:%s)' % str(e)[:30]
    if tpl_std < 8.0 and gx >= 0:
        m2 = _match_mean_rgb(np_, img, tpl)
        if m2 is not None and m2[2] > score:
            gx, gy, score = m2
            method = 'pil-rgb-mean'
    return gx, gy, score, tpl_std, method


def _match_mean_rgb(np_, img_rgb, tpl_rgb):
    """低方差模板兜底：RGB 三通道窗口均值差（积分图 O(1)/窗，秒级）。
    score = 1 - mean(|win_mean - tpl_mean|)/255，1=完全一致。"""
    ir = np_.asarray(img_rgb.convert('RGB'), dtype=np_.float32)
    tr = np_.asarray(tpl_rgb.convert('RGB'), dtype=np_.float32)
    ih, iw, _ = ir.shape
    th, tw, _ = tr.shape
    if ih < th or iw < tw:
        return None
    diffs = []
    for c in range(3):
        ch = ir[:, :, c]
        ii = np_.zeros((ih + 1, iw + 1), dtype=np_.float64)
        ii[1:, 1:] = np_.cumsum(np_.cumsum(ch, axis=0), axis=1)
        tpl_mean = float(tr[:, :, c].mean())
        s1 = ii[th:, tw:] - ii[:-th, tw:] - ii[th:, :-tw] + ii[:-th, :-tw]
        diffs.append(np_.abs(s1 / (th * tw) - tpl_mean))
    score_map = 1.0 - (diffs[0] + diffs[1] + diffs[2]) / (3.0 * 255.0)
    iy, ix = np_.unravel_index(int(np_.argmax(score_map)), score_map.shape)
    return int(ix), int(iy), float(score_map[iy, ix])


def _human_vmove(page, tx, ty):
    """轻量人性行为轨迹：二次贝塞尔 + 步进微抖 + 落点微偏（对标 x2 human_click）。"""
    sx = random.uniform(40, 160)
    sy = random.uniform(40, 160)
    cx = sx + (tx - sx) * 0.5 + random.uniform(-60, 60)
    cy = sy + (ty - sy) * 0.5 + random.uniform(-60, 60)
    steps = max(12, min(40, int(abs(tx - sx) / 25) + 12))
    for i in range(steps + 1):
        t = i / float(steps)
        x = (1 - t) ** 2 * sx + 2 * (1 - t) * t * cx + t * t * tx
        y = (1 - t) ** 2 * sy + 2 * (1 - t) * t * cy + t * t * ty
        x += random.uniform(-1.2, 1.2)
        y += random.uniform(-1.2, 1.2)
        try:
            page.mouse.move(x, y)
        except PlaywrightError:
            return
        time.sleep(random.uniform(0.004, 0.016))
    page.mouse.move(tx + random.uniform(-2, 2), ty + random.uniform(-2, 2))


@register('vclick')
def _act_vclick(engine_s, params):
    """视觉定位兜底点击（智能链 ref/selector/text 全败后的第 7 级）：
    mode=save: rect=[x,y,w,h] 从当前页截图裁剪存模板库（template=名字，png 落 private/browser_vtpl/<session>/）。
    mode=match(默认): template=库名 或 image=模板图绝对路径 → 截图匹配 → 命中则人性行为轨迹点击质心。
    threshold 默认 0.82；click=false 只报坐标不点；engine 返回实际匹配引擎（cv2/pil）。
    """
    s = engine_s
    mode = str(params.get('mode') or 'match').lower()

    def _do():
        import numpy as np_
        from PIL import Image
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        vdir = os.path.join(_VTPL_DIR, _session_tag(s))
        os.makedirs(vdir, exist_ok=True)

        try:
            shot = page.screenshot()
        except PlaywrightError as e:
            return {'ok': False, 'error': '截图失败: %s' % str(e)[:200]}
        from io import BytesIO
        img = Image.open(BytesIO(shot))  # 保留 RGB（_match_visual 内部自转灰度/RGB）

        if mode == 'save':
            rect = params.get('rect')
            if not params.get('template'):
                return {'ok': False, 'error': "mode=save 必须显式传 template=名字（拒绝静默默认名，四期验收 X12 对齐）"}
            if not (isinstance(rect, (list, tuple)) and len(rect) == 4):
                return {'ok': False, 'error': 'mode=save 需 rect=[x,y,w,h]（视口坐标，从当前截图裁剪存模板）'}
            name = _safe_name(params.get('template'), 40)
            x, y, w, h = [int(v) for v in rect]
            W, H = img.size
            x, y = max(0, min(x, W - 2)), max(0, min(y, H - 2))
            w, h = max(4, min(w, W - x)), max(4, min(h, H - y))
            tpl_path = os.path.join(vdir, name + '.png')
            img.crop((x, y, x + w, y + h)).save(tpl_path)
            # B3 台账：记录保存时 DPR/viewport，供匹配期多尺度档推导与 stale 探测
            try:
                _dpr = float(page.evaluate('window.devicePixelRatio') or 1.0)
            except Exception:
                _dpr = 1.0
            _meta = _vtpl_meta_load(vdir)
            _meta[name] = {'created_ts': time.time(), 'dpr': _dpr, 'viewport': [W, H],
                           'miss_streak': 0, 'hit_count': 0}
            _vtpl_meta_save(vdir, _meta)
            return {'ok': True, 'mode': 'save', 'template': name,
                    'path': tpl_path, 'rect': [x, y, w, h], 'size': [w, h], 'dpr': _dpr,
                    'tip': '后续 vclick 传 template=%s 即可同位匹配（semantic=auto 语义候选优先）' % name}

        # ---- match ----（六期 B3：semantic=auto/on/off 三档 + stale 台账）
        tpl_name = params.get('template')
        tpl_path = params.get('image')
        if tpl_name:
            tpl_path = os.path.join(vdir, _safe_name(tpl_name, 40) + '.png')
        if not tpl_path or not os.path.isfile(tpl_path):
            return {'ok': False, 'error': '缺模板：template=库名（先 mode=save 存）或 image=绝对路径',
                    'lib_dir': vdir}
        tpl = Image.open(tpl_path)
        th = float(params.get('threshold') or 0.82)
        sem_mode = str(params.get('semantic') or 'auto').lower()
        if sem_mode not in ('auto', 'on', 'off'):
            sem_mode = 'auto'
        try:
            cur_dpr = float(page.evaluate('window.devicePixelRatio') or 1.0)
        except Exception:
            cur_dpr = 1.0
        meta = _vtpl_meta_load(vdir)
        mkey = _safe_name(tpl_name, 40) if tpl_name else None
        mrec = (meta.get(mkey) or {}) if mkey else {}
        ladder = _scale_ladder(mrec.get('dpr'), cur_dpr)

        matched = None    # (cx, cy, score, method, tpl_std, elem|None) 达阈值的最优命中
        best_any = None   # 全尝试最高分（未达阈值也留档，失败输出给出差多少）
        cands_top = []
        if sem_mode in ('auto', 'on'):
            try:
                cands = _semantic_candidates(page)
            except Exception as e:
                cands = []
                if sem_mode == 'on':
                    return {'ok': False, 'mode': 'match', 'semantic': sem_mode,
                            'error': '语义候选收集失败（semantic=on 不落全屏）: %s' % str(e)[:120],
                            'lib_dir': vdir}
            _pad_px = max(6, int(6 * cur_dpr))
            for c in cands:
                _bb = list(c.get('bbox') or [0, 0, 0, 0])
                try:
                    _bb = [_bb[0] * cur_dpr, _bb[1] * cur_dpr, _bb[2] * cur_dpr, _bb[3] * cur_dpr]
                except Exception:
                    pass
                r = _match_in_region(np_, img, tpl, _bb, pad=_pad_px, scales=ladder)
                if r is None:
                    continue
                cands_top.append({'score': round(r[2], 4), 'bbox': c.get('bbox'),
                                  'text': (c.get('text') or '')[:40],
                                  'tag': c.get('tag'), 'role': c.get('role')})
                cand6 = (r[0], r[1], r[2], r[3], r[4], c)
                if best_any is None or r[2] > best_any[2]:
                    best_any = cand6
                if r[2] >= th and (matched is None or r[2] > matched[2]):
                    matched = cand6
            cands_top.sort(key=lambda d: -d['score'])
            cands_top = cands_top[:5]
        if matched is None and sem_mode in ('auto', 'off'):
            # 全屏兜底：多尺度档（meta 有保存时 DPR 时含 DPI 补偿档）
            g_best = None
            for sc in ladder:
                try:
                    if abs(sc - 1.0) < 1e-3:
                        t2 = tpl
                    else:
                        t2 = tpl.resize((max(4, int(tpl.size[0] * sc)), max(4, int(tpl.size[1] * sc))),
                                        Image.LANCZOS if hasattr(Image, 'LANCZOS') else Image.BICUBIC)
                except Exception:
                    continue
                gx, gy, score, tpl_std, eng_used = _match_visual(np_, img, t2)
                if gx < 0:
                    continue
                fb6 = (gx + t2.size[0] / 2.0, gy + t2.size[1] / 2.0, score,
                       '%s@%.2fx' % (eng_used, sc), tpl_std, None)
                if g_best is None or score > g_best[2]:
                    g_best = fb6
            if g_best is None:
                g_best = (-1, -1, 0.0, 'fullscreen-ncc', 0.0, None)
            if best_any is None or g_best[2] > best_any[2]:
                best_any = g_best
            if g_best[2] >= th:
                matched = g_best

        # stale 台账：命中清零 / miss 累计，>=3 标 stale（不改判 ok，只提示）
        stale = False
        if mkey:
            rec = dict(mrec)
            if matched is not None:
                rec['miss_streak'] = 0
                rec['hit_count'] = int(rec.get('hit_count') or 0) + 1
                rec['last_hit_ts'] = time.time()
            else:
                rec['miss_streak'] = int(rec.get('miss_streak') or 0) + 1
                rec['last_miss_ts'] = time.time()
            if int(rec.get('miss_streak') or 0) >= 3:
                stale = True
            if json.dumps(rec, sort_keys=True) != json.dumps(mrec, sort_keys=True):
                meta[mkey] = rec
                _vtpl_meta_save(vdir, meta)

        tw_, th_ = tpl.size
        if matched is None:
            _sc = round((best_any or (0, 0, 0.0))[2], 4)
            _me = (best_any or (0, 0, 0.0, 'none', 0.0, None))[3]
            out = {'ok': False, 'mode': 'match', 'semantic': sem_mode,
                   'engine': _me, 'score': _sc, 'threshold': th,
                   'template_wh': [tw_, th_], 'viewport': list(img.size),
                   'dpr': cur_dpr, 'candidates': cands_top, 'stale': stale}
            if best_any is not None and best_any[2] > 0:
                out['error'] = ('视觉匹配未达阈值（最高 score=%.3f < %.2f，method=%s）'
                                % (best_any[2], th, best_any[3]))
            elif sem_mode == 'on':
                out['error'] = '语义候选区未命中（semantic=on 不落全屏防误命中）；可 semantic=auto 放行全屏兜底'
            else:
                out['error'] = '视觉匹配未命中'
            if stale:
                out['stale_hint'] = ('模板 %s 已连续 %d 次未命中（疑似页面改版/DPI变化/动态渲染）——'
                                     '建议重截 mode=save 换新模板，或改用 semantic=on+候选清单走语义直达'
                                     % (mkey, int((meta.get(mkey) or {}).get('miss_streak') or 0)))
            if cands_top and not best_any:
                out['hint'] = '语义候选 top%d 已在 candidates 字段——可改用 smart_click/aria_snapshot 走语义直达' % len(cands_top)
            return out
        _px, _py, score, method_label, tpl_std, elem = matched
        cx, cy = _px / cur_dpr, _py / cur_dpr  # 物理→CSS：mouse/点击口径统一，dpr=1 时不变
        out = {'ok': True, 'mode': 'match', 'semantic': sem_mode, 'engine': method_label,
               'x': int(cx), 'y': int(cy), 'score': round(score, 4),
               'threshold': th, 'template_wh': [tw_, th_],
               'template_std': round(tpl_std, 2),
               'viewport': list(img.size), 'dpr': cur_dpr,
               'candidates': cands_top, 'stale': False}
        if elem:
            out['matched_element'] = {k: elem.get(k) for k in ('tag', 'role', 'aria', 'id', 'text', 'bbox')}
        if params.get('click') is False:
            out['clicked'] = False
            return out
        try:
            _human_vmove(page, cx, cy)
            page.mouse.down()
            time.sleep(random.uniform(0.03, 0.09))
            page.mouse.up()
            out['clicked'] = True
        except PlaywrightError as e:
            out['ok'] = False
            out['error'] = '坐标点击失败: %s' % str(e)[:150]
        return out
    return engine._act_run(s, params, _do)
