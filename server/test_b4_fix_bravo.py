# -*- coding: utf-8 -*-
"""B4 三缺陷修复回归测试 v2（bravo 2026-12-07；v1 的 6 个 FAIL 均为测试逻辑错误已修正）。"""
import os, sys, subprocess
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'server', 'browser_plugin'))
import stealth_profiles as sp

PASS, FAIL = [], []
def ok(name, cond, detail=''):
    (PASS if cond else FAIL).append('%s %s %s' % ('PASS' if cond else 'FAIL', name, detail))

# ---- 缺陷④：CDP 门 strict-only ----
ok('D4-1 balanced 放行 net_capture', sp.cdp_blocked('net_capture', 2) is False)
ok('D4-2 balanced 放行 cdp/har/shadow/route_mock',
   all(not sp.cdp_blocked(a, 2) for a in ('cdp', 'har_record', 'shadow_deep', 'route_mock')))
ok('D4-3 strict 拦截全部深度动作',
   all(sp.cdp_blocked(a, 3) for a in ('cdp', 'har_record', 'net_capture', 'shadow_deep', 'route_mock')))
ok('D4-4 light/off 放行', not sp.cdp_blocked('net_capture', 1) and not sp.cdp_blocked('net_capture', 0))
ok('D4-5 常量值=3', sp._CDP_DEGRADE_AT == 3)

# ---- 缺陷②③：区域语言占位符回填（v1 断言布尔恒假已修） ----
for region, want in (('US', ['en-US', 'en']), ('JP', ['ja', 'en']), (None, ['zh-CN', 'zh', 'en'])):
    js = sp.stealth_init_script(2, region)
    ok('D23-%s 无占位符残留' % region, '%LANGS_JSON%' not in js)
    ok('D23-%s 语言池已注入模板' % region, all(l in js for l in want))
    ok('D23-%s 独立IIFE已删' % region, "(() => { try { _def(navigator, 'languages'" not in js)

# init script 在 node 里真实执行且语言生效（v1 的 global.navigator 覆盖失败已修：
# Node21+ 真 navigator 是不可写 getter，须 Object.defineProperty 覆盖）
js = sp.stealth_init_script(2, 'US')
node_code = (
    "const nav={languages:['zh-CN','zh','en'],plugins:[],permissions:{query:()=>Promise.resolve({state:'denied'})}};"
    "Object.defineProperty(globalThis,'navigator',{value:nav,writable:true,configurable:true});"
    "global.Notification={permission:'default'};"
    "global.AnalyserNode=function(){}; AnalyserNode.prototype.getFloatFrequencyData=function(){};"
    "global.HTMLCanvasElement=function(){}; HTMLCanvasElement.prototype.getContext=function(){return null};"
    "try{\n" + js + "\n}catch(e){console.log('JS_ERR:'+e.message)};"
    "console.log('navcheck='+(navigator===nav));"
    "console.log('langs='+JSON.stringify(navigator.languages));"
)
r = subprocess.run(['node', '-e', node_code], capture_output=True, text=True, timeout=15, encoding='utf-8', errors='replace')
out = (r.stdout or '') + (r.stderr or '')
ok('NODE-navcheck覆盖成功', 'navcheck=true' in out, out.strip()[:120])
ok('NODE-langs=en-US', 'langs=["en-US","en"]' in out, out.strip()[:160])
ok('NODE-no-JS_ERR', 'JS_ERR' not in out)

# ---- 缺陷①：探针线程模型（v1 断言写错已修：调度 Thread 保留是设计，inner 只能经 run 引用） ----
eng_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'server', 'browser_plugin', 'engine.py')
src = open(eng_path, encoding='utf-8').read()
ok('D1-探针壳经run投递', 'self.run(self._captcha_probe_inner' in src)
ok('D1-inner仅def+run两处引用', src.count('_captcha_probe_inner') == 2)
ok('D1-调度Thread目标是壳', 'threading.Thread(target=self._captcha_probe,' in src
   and 'threading.Thread(target=self._captcha_probe_inner' not in src)
ok('D1-壳无page直触', 'page.content' not in src.split('def _captcha_probe(self)')[1].split('def ')[0])

# py_compile 双文件
for f in ('stealth_profiles.py', 'engine.py'):
    p = os.path.join(os.path.dirname(eng_path), f)
    rr = subprocess.run([sys.executable, '-m', 'py_compile', p], capture_output=True, text=True, timeout=30, encoding='utf-8', errors='replace')
    ok('py_compile:' + f, rr.returncode == 0, rr.stderr[:200])

print('\n'.join(PASS))
if FAIL:
    print('\n'.join(FAIL))
    print('RESULT: %d PASS / %d FAIL' % (len(PASS), len(FAIL)))
    sys.exit(1)
print('RESULT: ALL %d PASS' % len(PASS))
