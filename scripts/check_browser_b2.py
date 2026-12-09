# -*- coding: utf-8 -*-
"""check_browser_b2 —— 第9组 B2 退化守护闸（bravo 车道交付）。

一条命令验证浏览器引擎拆包不退化。失败立即退出，适合 CI/pre-commit。
用法: python scripts/check_browser_b2.py
断言:
  [1] config 单一真源：engine.py 无内联默认配置字面量，_DEFAULT_CONFIG is config_core.DEFAULT_CONFIG
  [2] 注册表防漂移：引擎动作集合 == actions_snapshot.json（漂移即红，须人工 regen snapshot）
  [3] 域拆包完整：actions_{7域}.py 存在，57 动作归属域模块，snapshot/solve_captcha 留主干语义保持
  [4] 编译健康：全部引擎模块 py_compile 通过
"""
import ast, io, json, os, py_compile, sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
PKG = os.path.join(ROOT, 'server', 'browser_plugin')
sys.path.insert(0, os.path.join(ROOT, 'server'))
DOMAINS = ['capture', 'content', 'data', 'dom', 'misc', 'nav', 'sessions']
FAILS = []

def ok(cond, label, extra=''):
    print('[PASS] %s %s' % (label, extra) if cond else '[FAIL] %s %s' % (label, extra))
    if not cond:
        FAILS.append(label)

# ---- [1] config 单一真源 ----
eng_src = io.open(os.path.join(PKG, 'engine.py'), encoding='utf-8').read()
ok('_DEFAULT_CONFIG = {' not in eng_src, 'A1 engine.py 无内联默认配置')
ok("from .config_core import DEFAULT_CONFIG as _DEFAULT_CONFIG" in eng_src, 'A2 engine 引用 config_core')

from browser_plugin import engine, config_core
ok(engine._DEFAULT_CONFIG is config_core.DEFAULT_CONFIG, 'A3 _DEFAULT_CONFIG is config_core.DEFAULT_CONFIG')
be_ok = True
try:
    import importlib
    be = importlib.import_module('browser_engine')
    be_ok = (be.DEFAULT_CONFIG is config_core.DEFAULT_CONFIG)
except Exception as e:
    be_ok = False
    print('   browser_engine import 异常:', e)
ok(be_ok, 'A4 残骨架 browser_engine 兼容层可导入且同源')

# ---- [2] 注册表防漂移（工件=public/js/_generated/browser-actions.json，inj-alpha-1015 约定单一工件双消费）----
art_path = os.path.join(ROOT, 'public', 'js', '_generated', 'browser-actions.json')
artifact = json.load(open(art_path, encoding='utf-8'))
now = sorted(engine.list_actions())
ok(now == sorted(artifact['actions']), 'B1 注册表==生成工件（%d 个，漂移即红）' % len(now),
   '' if now == sorted(artifact['actions']) else '漂移: +%s -%s（跑 python server/browser_plugin/schema_gen.py --write 刷新）'
   % (set(now) - set(artifact['actions']), set(artifact['actions']) - set(now)))

# ---- [3] 域拆包完整 ----
missing = [d for d in DOMAINS if not os.path.exists(os.path.join(PKG, 'actions_%s.py' % d))]
ok(not missing, 'C1 7 个域文件在位', str(missing))
goto_mod = getattr(engine._ACTIONS['goto'], '__module__', '')
ok(goto_mod == 'browser_plugin.actions_nav', 'C2 搬出动作归属域模块（goto 示例）', goto_mod)
ok(engine._ACTIONS['snapshot'].__module__ == 'browser_plugin.engine_x3', 'C3 snapshot 增强版仍由 x3 最后注册生效')
ok(engine._ACTIONS['solve_captcha'].__module__ == 'browser_plugin.engine', 'C4 solve_captcha 留主干')
moved = [a for a in engine.list_actions()
         if getattr(engine._ACTIONS[a], '__module__', '').startswith('browser_plugin.actions_')]
ok(len(moved) == 57, 'C5 搬出动作数 == 57', '实际 %d' % len(moved))

# ---- [4] 编译健康 ----
try:
    for f in ['engine.py'] + ['actions_%s.py' % d for d in DOMAINS] + \
             ['engine_x.py', 'engine_x2.py', 'engine_x3.py', 'engine_x4.py', 'config_core.py', '__init__.py']:
        py_compile.compile(os.path.join(PKG, f), doraise=True)
    ok(True, 'D1 引擎全家 py_compile 通过')
except Exception as e:
    ok(False, 'D1 引擎全家 py_compile 通过', str(e))

print('-' * 60)
print('TOTAL: %d PASS, %d FAIL' % (10 - len(FAILS), len(FAILS)))
sys.exit(1 if FAILS else 0)
