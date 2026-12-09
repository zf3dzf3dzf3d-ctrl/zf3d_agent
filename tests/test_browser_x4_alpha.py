# -*- coding: utf-8 -*-
"""x4_test.py -- 四期验收断言 v3（alpha 验收岗，2026-12-06）

对齐 engine_x4.py 终版 API（bravo 修复后 663 行版）：
  shadow_deep: mode=tree/html/node(+text 搜索, click=true 人性点击)
  net_capture: mode=on/off/status/list/clear + keyword/max_body_mb
  tab_group:   mode=list/close/reload/close_others + url/include_active
  vclick:      mode=save+rect / template+threshold(+image) / click=false 只定位

门禁：四动作各>=3 断言 + actions_doc total>=85（零侵入）。
"""
import os
import sys
import json
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'server'))
_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))

import browser_plugin.engine as eng  # noqa: E402

FIX_SHADOW = 'file:///' + os.path.join(_ROOT, 'tests', 'fixtures_browser_x4', 'x4_fixture_shadow_closed.html').replace('\\', '/')
FIX_VCLICK = 'file:///' + os.path.join(_ROOT, 'tests', 'fixtures_browser_x4', 'x4_fixture_vclick.html').replace('\\', '/')

_RES = []


def check(name, ok, note=''):
    _RES.append((name, bool(ok), note))
    print(('PASS' if ok else 'FAIL'), name, note or '')


def jd(o):
    try:
        return json.dumps(o, ensure_ascii=False)
    except Exception:
        return str(o)


def main():
    ses = 'x4t'
    # ===== X0 挂载与注册表 =====
    r = eng.dispatch('actions_doc', {'session': ses})
    check('X0 actions_doc>=85 零侵入', r.get('ok') and r.get('total', 0) >= 85, 'total=%s' % r.get('total'))
    for a in ('shadow_deep', 'net_capture', 'tab_group', 'vclick'):
        check('X0.1 doc 含 %s' % a, a in (r.get('docs') or {}), '')

    # ===== 1. shadow_deep：closed shadow 真样例页 =====
    r = eng.dispatch('goto', {'session': ses, 'url': FIX_SHADOW})
    check('X1 goto 夹具', r.get('ok'), str(r.get('error'))[:80])

    probe = eng.dispatch('evaluate', {'session': ses, 'expr':
        "(() => { const h=document.getElementById('host');"
        " return JSON.stringify({hasShadowRoot: !!h.shadowRoot,"
        " closedClicked: !!window.__CLOSED_CLICKED}); })()"})
    check('X2 closed root 不可达(前置证明)', probe.get('ok') and '"hasShadowRoot":false' in str(probe.get('result')),
          str(probe.get('result'))[:80])

    r = eng.dispatch('shadow_deep', {'session': ses, 'mode': 'tree', 'max_lines': 60})
    tree_s = jd(r)
    check('X3 shadow_deep tree ok', r.get('ok'), str(r.get('error'))[:80])
    check('X4 tree 含 ClosedSecret', 'ClosedSecret' in tree_s, 'lines=%s' % r.get('lines'))
    check('X5 tree 含 backendNodeId', 'backendNodeId' in tree_s, '')
    check('X5.1 tree 含 #shadow-root', '#shadow-root' in tree_s, '')

    # mode=node + text= 文本搜穿透树 + click=true 人性点击闭影按钮
    r3 = eng.dispatch('shadow_deep', {'session': ses, 'mode': 'node', 'text': 'ClosedSecret'})
    n3 = jd(r3)
    check('X6 node+text 命中闭影节点', r3.get('ok') and 'ClosedSecret' in n3, n3[:120])
    r4 = eng.dispatch('shadow_deep', {'session': ses, 'mode': 'node', 'text': 'ClosedSecret', 'click': True})
    check('X7 node+click 点闭影按钮', r4.get('ok'), jd(r4)[:120])
    t1 = eng.dispatch('evaluate', {'session': ses, 'expr': 'document.title'})
    check('X8 闭影点击生效=CLOSED-CLICKED', t1.get('result') == 'CLOSED-CLICKED', str(t1.get('result'))[:40])

    # ===== 3. tab_group：开 3 页分组管理 =====
    for i in (1, 2, 3):
        eng.dispatch('newtab', {'session': ses, 'url': FIX_VCLICK})
    time.sleep(1.5)
    r = eng.dispatch('tab_group', {'session': ses, 'mode': 'list'})
    pages = r.get('pages') or []
    check('X9 tab_group list>=4页', r.get('ok') and len(pages) >= 4, 'pages=%s' % len(pages))
    check('X10 聚合结构合法', r.get('ok') and isinstance(r.get('groups'), dict)
          and all(isinstance(v, list) for v in r.get('groups').values()), '')
    r = eng.dispatch('tab_group', {'session': ses, 'mode': 'reload', 'url': 'x4_fixture_vclick'})
    check('X11 reload 组', r.get('ok'), str(r.get('error'))[:80])
    r = eng.dispatch('tab_group', {'session': ses, 'mode': 'close', 'url': 'x4_fixture_vclick'})
    check('X12 close 组', r.get('ok'), str(r.get('error'))[:80])
    r = eng.dispatch('tabs', {'session': ses})
    check('X13 收敛后 tabs>=1', r.get('ok') and len(r.get('tabs') or []) >= 1, 'n=%s' % len(r.get('tabs') or []))

    # ===== 4. vclick：模板匹配点击 =====
    eng.dispatch('goto', {'session': ses, 'url': FIX_VCLICK})
    time.sleep(0.8)
    # mode=save 缺 template：期望报错（参数校验）
    r = eng.dispatch('vclick', {'session': ses, 'mode': 'save', 'rect': [10, 10, 100, 40]})
    check('X14 save 缺模板名报错', r.get('ok') is False and str(r.get('error')) != '', str(r.get('error'))[:80])
    # 真模板：bbox 裁剪 TARGET-BTN
    bx = eng.dispatch('evaluate', {'session': ses, 'expr':
        "JSON.stringify((b=>{const r=b.getBoundingClientRect(); return [r.x,r.y,r.width,r.height]})(document.getElementById('t')))"})
    rect = json.loads(bx.get('result') or '[0,0,0,0]')
    r = eng.dispatch('vclick', {'session': ses, 'mode': 'save', 'template': 'x4target', 'rect': rect})
    check('X15 save 落模板库', r.get('ok'), str(r.get('error'))[:80])
    check('X16 模板文件落盘', r.get('ok') and r.get('path') and os.path.isfile(r.get('path')), str(r.get('path')))

    # 匹配+点击
    r = eng.dispatch('vclick', {'session': ses, 'template': 'x4target', 'threshold': 0.8, 'click': True})
    check('X17 vclick 匹配命中', r.get('ok'), 'score=%s' % r.get('score'))
    t2 = eng.dispatch('evaluate', {'session': ses, 'expr': 'document.title'})
    check('X18 点击生效=VCLICK-OK', t2.get('result') == 'VCLICK-OK', str(t2.get('result'))[:40])
    # 只定位不点
    r = eng.dispatch('vclick', {'session': ses, 'template': 'x4target', 'threshold': 0.8, 'click': False})
    check('X19 click=false 只定位', r.get('ok') and 'x' in jd(r) and 'y' in jd(r), jd(r)[:100])
    # 稀有模板匹配不到 → ok=False 或 found=false（合理语义）
    r = eng.dispatch('vclick', {'session': ses, 'template': 'no_such_tpl_zz'})
    check('X20 不存在模板合理报错', (r.get('ok') is False) or (r.get('found') is False), jd(r)[:100])

    # ===== 2. net_capture：拦截落盘 =====
    r = eng.dispatch('net_capture', {'session': ses, 'mode': 'on', 'max_body_mb': 2})
    check('X21 net_capture on', r.get('ok'), str(r.get('error'))[:80])
    eng.dispatch('goto', {'session': ses, 'url': 'https://example.com/'})
    time.sleep(2.5)
    r = eng.dispatch('net_capture', {'session': ses, 'mode': 'list'})
    check('X22 list 有记录', r.get('ok') and r.get('count', 0) >= 1, 'count=%s' % r.get('count'))
    check('X23 index 含 example.com', 'example.com' in jd(r), '')
    r = eng.dispatch('net_capture', {'session': ses, 'mode': 'status'})
    check('X24 status ok', r.get('ok'), jd(r)[:80])
    r = eng.dispatch('net_capture', {'session': ses, 'mode': 'off'})
    check('X25 net_capture off', r.get('ok'), str(r.get('error'))[:80])

    # 清场
    eng.dispatch('tab_group', {'session': ses, 'mode': 'close', 'url': 'x4_fixture'})
    eng.dispatch('close', {'session': ses, 'close_session': True})
    print('=' * 50)
    p = sum(1 for _, ok, _ in _RES if ok)
    f = len(_RES) - p
    print('PASS=%d FAIL=%d -> %s' % (p, f, 'ALL GREEN' if f == 0 else 'HAS FAIL'))
    return 0 if f == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
