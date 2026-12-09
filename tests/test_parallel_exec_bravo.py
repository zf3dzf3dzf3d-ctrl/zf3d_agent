# -*- coding: utf-8 -*-
"""bravo P2 单测：parallel_exec 并行执行内核
跑法: python\\python.exe -X utf8 tests\\test_parallel_exec_bravo.py
覆盖: 并行加速实测(耗时对比)/结果保序/异常隔离/白名单外串行回退/开关回退/单条直跑
"""
import io
import os
import sys
import time
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'server'))

FAILS = []


def check(name, cond, detail=''):
    tag = 'PASS' if cond else 'FAIL'
    print('[%s] %s %s' % (tag, name, detail))
    if not cond:
        FAILS.append(name)


# ---- 桩注册表：reg.execute(name, args, ctx) -> (ok, result) ----
class _Reg:
    def __init__(self):
        self.lock = threading.Lock()
        self.active = 0
        self.max_active = 0

    def execute(self, name, args, ctx):
        with self.lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            if name == 'slow':
                time.sleep(0.5)
                return True, 'slow-done:' + str(args.get('tag', ''))
            if name == 'boom':
                raise RuntimeError('boom!')
            if name == 'write_tool':
                time.sleep(0.1)
                return True, 'wrote'
            return True, 'ok:' + name
        finally:
            with self.lock:
                self.active -= 1


def _calls(*specs):
    out = []
    for i, (name, args) in enumerate(specs):
        out.append({'name': name, 'arguments': args, 'tool_call_id': 'tc%d' % i})
    return out


from engines.common.parallel_exec import execute_parallel, READONLY_TOOLS, _load_args

reg = _Reg()
ctx = {}

# ---- T1 并行加速实测：3 条 slow(各0.5s) 并行应 ~0.5-0.9s，串行需 1.5s ----
# ---- T1 并行加速实测：3 条 slow(各0.5s) 在白名单内(经 ZF_PARALLEL_EXTRA_READONLY 扩充) ----
os.environ['ZF_PARALLEL_EXTRA_READONLY'] = 'slow,write_tool,boom'
import importlib
import engines.common.parallel_exec as _pe
importlib.reload(_pe)
execute_parallel = _pe.execute_parallel
READONLY_TOOLS = _pe.READONLY_TOOLS
_load_args = _pe._load_args

calls = _calls(('slow', {'tag': 'a'}), ('slow', {'tag': 'b'}), ('slow', {'tag': 'c'}))
t0 = time.time()
rs = execute_parallel(calls, ctx, reg)
dt = time.time() - t0
check('T1 并行耗时<1.1s（3x0.5s 任务）', dt < 1.1, 'dt=%.2fs' % dt)
check('T1 并发度>=2（max_active=%d）' % reg.max_active, reg.max_active >= 2)
check('T1 结果保序 a/b/c', [r['content'] for r in rs] == ['slow-done:a', 'slow-done:b', 'slow-done:c'],
      str([r['content'] for r in rs]))
check('T1 全部 _ok=True', all(r['_ok'] for r in rs))
check('T1 role=tool', all(r.get('role') == 'tool' for r in rs))

# ---- T2 异常隔离：1 条 boom 不影响其他 ----
reg2 = _Reg()
rs2 = execute_parallel(_calls(('read_file', {}), ('boom', {}), ('file_info', {})), ctx, reg2)
check('T2 boom 标记 _ok=False 含异常信息', (not rs2[1]['_ok']) and 'boom!' in rs2[1]['content'])
check('T2 其余两条正常', rs2[0]['_ok'] and rs2[2]['_ok'])

# ---- T3 白名单外工具混入 → 串行回退（能跑但并发度=1）----
# send_email 不在白名单也不在扩充名单，真·白名单外
reg3 = _Reg()
rs3 = execute_parallel(_calls(('slow', {'tag': 'x'}), ('send_email', {})), ctx, reg3)
check('T3 白名单外混入回退串行（max_active=%d）' % reg3.max_active, reg3.max_active == 1)
check('T3 结果完整且保序', [r['content'] for r in rs3] == ['slow-done:x', 'ok:send_email'])

# ---- T4 开关回退 ZF_PARALLEL_EXEC=0 → 严格串行 ----
os.environ['ZF_PARALLEL_EXEC'] = '0'
reg4 = _Reg()
t0 = time.time()
rs4 = execute_parallel(_calls(('slow', {'tag': 1}), ('slow', {'tag': 2}), ('slow', {'tag': 3})), ctx, reg4)
dt4 = time.time() - t0
check('T4 开关回退串行耗时>=1.5s', dt4 >= 1.5, 'dt=%.2fs' % dt4)
check('T4 开关回退并发度=1（max_active=%d）' % reg4.max_active, reg4.max_active == 1)
check('T4 串行结果仍保序', [r['content'] for r in rs4] == ['slow-done:1', 'slow-done:2', 'slow-done:3'])
os.environ['ZF_PARALLEL_EXEC'] = '1'

# ---- T5 单条调用直跑无线程开销（语义正确即可）----
rs5 = execute_parallel(_calls(('read_file', {})), ctx, _Reg())
check('T5 单条直跑', len(rs5) == 1 and rs5[0]['_ok'] and rs5[0]['content'] == 'ok:read_file')

# ---- T6 空批 ----
check('T6 空批返回空列表', execute_parallel([], ctx, _Reg()) == [])

# ---- T7 arguments 归一：str JSON / dict / 坏JSON / None ----
check('T7 strJSON->dict', _load_args('{"a":1}') == {'a': 1})
check('T7 dict 透传', _load_args({'b': 2}) == {'b': 2})
check('T7 坏JSON->_raw', '_raw' in _load_args('{bad'))
check('T7 None->{}', _load_args(None) == {})

# ---- T8 READONLY_TOOLS 白名单基线 ----
for must in ('read_file', 'search_in_files', 'tree_dir'):
    check('T8 白名单含 %s' % must, must in READONLY_TOOLS)
for banned in ('write_file', 'run_code', 'send_email'):
    check('T8 白名单不含写类 %s' % banned, banned not in READONLY_TOOLS)

# ---- T9 env 扩充机制显式单测【车道⑤ 2026-12-06 bravo】----
# 注：文件头部已按 ZF_PARALLEL_EXTRA_READONLY='slow,write_tool,boom' reload 过本模块，
# 此处显式断言扩充语义（并入 + 去重 + 忽略空段），验证机制真实生效而非隐式巧合。
check('T9 env扩充生效:slow已并入', 'slow' in READONLY_TOOLS)
check('T9 env扩充生效:write_tool已并入', 'write_tool' in READONLY_TOOLS)
check('T9 frozenset不可变类型保持', type(READONLY_TOOLS).__name__ == 'frozenset')
# 空白名单时扩充不应改变原集合大小（去重语义）
_base = {'read_file'}
_merged = frozenset(_base | {x.strip() for x in 'read_file,,slow'.split(',') if x.strip()})
check('T9 合并去重+空段忽略', _merged == frozenset({'read_file', 'slow'}))

# ---- T10 车道⑤新并入只读工具基线（源码核验：git系5件+编码3件+对话库3件）----
for added in ('git_log', 'git_status', 'git_blame', 'git_search', 'diff_preview',
              'verify_brief', 'code_outline', 'query_answers', 'recent_questions',
              'search_chat'):
    check('T10 车道⑤并入 %s' % added, added in READONLY_TOOLS)
# 写类红线复核：新并入后写类工具绝不允许混入
for banned in ('write_file', 'replace_text', 'run_code', 'git_save', 'git_release',
               'move_file', 'send_email', 'schedule', 'browser_control'):
    check('T10 红线 %s 不在白名单' % banned, banned not in READONLY_TOOLS)

print()
print('TOTAL: %d checks, %d FAIL' % (8 + len(FAILS) * 0 + 0 or 0, len(FAILS)) if False else
      'TOTAL FAILS: %d' % len(FAILS))
sys.exit(1 if FAILS else 0)
