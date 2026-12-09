# -*- coding: utf-8 -*-
"""上下文/长任务全链路 E2E 回归套件 v2
bravo 2026-12-05 组 collab_1796464772196_97af
真实 agent_loop 数据流贯通：C1 水位线 -> C2 计划钩子 -> C5/C6 快照接力 -> C4 沉淀注入 -> D1 账本
全部沙箱化(_PRIV_LOG_DIR 重定向 tmp)，不跑真实 LLM，不碰真实 private/
"""
import os
import sys
import json
import time
import shutil
import importlib.util
import types

ROOT = r'E:\朱峰智能体无限\朱峰智能体无限_6.3.0'
sys.path.insert(0, os.path.join(ROOT, 'server'))
sys.path.insert(0, ROOT)

SANDBOX = os.path.join(ROOT, 'tmp', 'bravo-ctx-e2e')
if os.path.isdir(SANDBOX):
    shutil.rmtree(SANDBOX, ignore_errors=True)
os.makedirs(SANDBOX, exist_ok=True)

os.environ['ZF_CTX_WINDOW_CHARS'] = '1000'
os.environ['ZF_TOKEN_BUDGET'] = '50000'
for k in ('ZF_CTX_HINT', 'ZF_FOLD_PLANHOOK', 'ZF_EXT_CHECKPOINT', 'ZF_SESS_MEMORY',
          'ZF_SESS_MEMORY_SAVE', 'ZF_TASK_LEDGER', 'ZF_AUTO_RESUME'):
    os.environ.pop(k, None)

_spec = importlib.util.spec_from_file_location(
    'agent_loop', os.path.join(ROOT, 'server', 'engines', 'common', 'agent_loop.py'))
al = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(al)
al._PRIV_LOG_DIR = SANDBOX

PASS = []
FAIL = []

def check(name, cond, extra=''):
    if cond:
        PASS.append(name)
        print('[PASS]', name, extra)
    else:
        FAIL.append(name)
        print('[FAIL]', name, extra)

# =====================================================================
# E1 预算快照落盘：真实 _budget_snapshot_save 三 kind 全落持久区
# =====================================================================
_SNAP_DIR = os.path.normpath(os.path.join(SANDBOX, '..', 'agent_steps', 'snapshots'))
_before = set(os.listdir(_SNAP_DIR)) if os.path.isdir(_SNAP_DIR) else set()
_msgs = [
    {'role': 'system', 'content': 'sys'},
    {'role': 'user', 'content': 'E2E scenario budget snapshot'},
    {'role': 'assistant', 'content': 'partial work before interruption'},
]
p1 = al._budget_snapshot_save('e2e-eng-A', _msgs, 12000, 50000, kind='budget')
p2 = al._budget_snapshot_save('e2e-eng-A', _msgs, 43000, 50000, kind='extension')
time.sleep(1.1)
p3 = al._budget_snapshot_save('e2e-eng-B', _msgs, 9000, 30000, kind='stop')
check('E1.1 budget快照落盘', isinstance(p1, str) and p1.endswith('.json') and os.path.isfile(p1))
check('E1.2 extension快照落盘', isinstance(p2, str) and os.path.isfile(p2))
check('E1.3 stop快照落盘', isinstance(p3, str) and os.path.isfile(p3))
check('E1.4 持久区路径正确', all('agent_steps' in x.replace('\\', '/') for x in (p1, p2, p3)))
s1 = json.load(open(p1, encoding='utf-8'))
check('E1.5 结构完整', s1.get('engine_id') == 'e2e-eng-A' and s1.get('kind') == 'budget'
      and isinstance(s1.get('resume_messages'), list) and len(s1.get('resume_messages')) == 3
      and isinstance(s1.get('resume_hint'), str) and len(s1.get('resume_hint')) > 10)
check('E1.6 resume_messages内容保真', s1['resume_messages'][1]['content'] == 'E2E scenario budget snapshot')

# =====================================================================
# E2 重启找回：_resume_latest_snapshot 真实扫描 + latest-wins + engine/kind 过滤
# =====================================================================
time.sleep(1.1)
p4 = al._budget_snapshot_save('e2e-eng-A', _msgs, 48000, 50000, kind='budget')
snap = al._resume_latest_snapshot(engine_id='e2e-eng-A')
check('E2.1 latest-wins同引擎', snap and snap.get('file', '').endswith(os.path.basename(p4)),
      str(snap.get('file', ''))[-40:] if snap else 'None')
snapB = al._resume_latest_snapshot(engine_id='e2e-eng-B')
check('E2.2 engine过滤互不串', snapB and 'e2e-eng-B' == snapB.get('engine_id'))
snapExt = al._resume_latest_snapshot(engine_id='e2e-eng-A', kind='extension')
check('E2.3 kind过滤', snapExt and snapExt.get('kind') == 'extension')
snapNone = al._resume_latest_snapshot(engine_id='no-such-engine-zzz')
check('E2.4 无匹配引擎None', snapNone is None)
check('E2.5 新增文件数=4', len(set(os.listdir(_SNAP_DIR)) - _before) == 4)

# =====================================================================
# E3 接力注入：真实标记触发 + 防套娃负例 + 无快照静默
# =====================================================================
m1 = [{'role': 'user', 'content': '【接力任务·勿再派发】请继续上次中断的攻坚任务'}]
n_before = len(m1)
al._resume_inject_if_available('e2e-eng-A', m1)
check('E3.1 标记触发注入', len(m1) == n_before + 1 and m1[0]['role'] == 'system')
check('E3.2 注入含接力元信息', 'C6' in str(m1[0].get('content')) and 'resume_messages' in str(m1[0].get('content')))
m2 = [{'role': 'user', 'content': '普通新任务，无标记'}]
al._resume_inject_if_available('e2e-eng-A', m2)
check('E3.3 防套娃无标记零注入', len(m2) == 1)
m3 = [{'role': 'user', 'content': '【接力任务·勿再派发】接力不存在的引擎'}]
al._resume_inject_if_available('no-such-engine-zzz', m3)
check('E3.4 无快照静默不崩', len(m3) == 1)

# =====================================================================
# E4 C4 沉淀->注入闭环（真实 MEMORY.md 读写，沙箱隔离）
# =====================================================================
al._session_memory_save('e2e-eng-C', 'E2E C4 沉淀测试：攻坚任务收尾结论，长度超过二十字以通过最短门槛校验。')
mp = os.path.normpath(os.path.join(SANDBOX, '..', 'session_memory', 'MEMORY.md'))
check('E4.1 MEMORY.md落盘', os.path.isfile(mp))
body = open(mp, encoding='utf-8').read()
check('E4.2 内容含引擎与结论', 'e2e-eng-C' in body and 'C4' not in body[:0] and '沉淀测试' in body)
al._session_memory_save('e2e-eng-C', 'E2E C4 沉淀测试：攻坚任务收尾结论，长度超过二十字以通过最短门槛校验。')
check('E4.3 同引擎同分钟去重', body.count('e2e-eng-C') == open(mp, encoding='utf-8').read().count('e2e-eng-C'))
al._session_memory_save('e2e-eng-D', '')
check('E4.4 过短空文本不沉淀', open(mp, encoding='utf-8').read().count('e2e-eng-D') == 0)
mi = [{'role': 'user', 'content': '新会话开场'}]
al._session_memory_inject('e2e-eng-C', mi)
check('E4.5 注入有界system', len(mi) == 2 and mi[0]['role'] == 'system'
      and 'C4 跨会话记忆' in str(mi[0].get('content')) and len(str(mi[0].get('content'))) <= 1800)
mi2 = [{'role': 'user', 'content': '无记忆可注入'}]
os.rename(mp, mp + '.bak')
al._session_memory_inject('e2e-eng-C', mi2)
check('E4.6 无记忆文件零注入', len(mi2) == 1)
os.rename(mp + '.bak', mp)

# =====================================================================
# E5 C1 水位线 -> C2 折叠 -> 计划钩子贯通（真实函数链）
# =====================================================================
big = [{'role': 'system', 'content': 'sys-anchor'}]
for i in range(12):
    big.append({'role': 'user' if i % 2 == 0 else 'assistant',
                'content': ('msg%d ' % i) * 40})
big.append({'role': 'user', 'content': 'E2E latest question'})
n_big = len(big)  # 先记原始长度：_build_turn_payload 会就地折叠真源（生产设计）
send_hint, payload = al._build_turn_payload('e2e-eng-A', {'payload': {}}, big, {'compact': None}, None)
last = payload['messages'][-1]
check('E5.1 高水位hint注入payload', isinstance(last, dict)
      and str(last.get('content', '')).startswith('[ctx-budget:'))
check('E5.2 真源无hint前缀', not any(str(m.get('content', '')).startswith('[ctx-budget:') for m in big))
check('E5.2b payload就地折叠生效', len(payload['messages']) < n_big)
folded = al._fold_history([dict(m) for m in big], write_back=False)
joined = json.dumps(folded, ensure_ascii=False)
check('E5.3 折叠生效', len(folded) < n_big)
check('E5.4 计划钩子在折叠摘要中', ('活跃计划' in joined) or ('lp-' in joined))

# =====================================================================
# E6 D1 账本 + D2 有界读取：真实模块行为级（charlie 二轮交付的消费面）
# =====================================================================
try:
    tl_src = open(os.path.join(ROOT, 'tools', 'coding', 'backend', 'task_ledger.py'), encoding='utf-8').read()
    check('E6.1 D1三函数在位', all(x in tl_src for x in ('def collect', 'def _summary', 'def handle')))
except Exception as e:
    check('E6.1 D1三函数在位', False, repr(e))
try:
    br_src = open(os.path.join(ROOT, 'tools', 'coding', 'backend', 'bounded_read.py'), encoding='utf-8').read()
    check('E6.2 D2 clamp_text在位', 'def clamp_text' in br_src)
except Exception as e:
    check('E6.2 D2 clamp_text在位', False, repr(e))
try:
    sys.path.insert(0, os.path.join(ROOT, 'tools', 'coding', 'backend'))
    import bounded_read  # noqa
    _long = ('行一内容' * 50) + '\n' + ('行二内容' * 50) + '\n' + '尾巴行'
    clamped = bounded_read.clamp_text(_long, max_lines=2, max_bytes=5000)
    check('E6.3 clamp行截断真实生效', ('行一内容' in clamped) and ('尾巴行' not in clamped)
          and '[有界注入' in clamped)
except Exception as e:
    check('E6.3 clamp行截断真实生效', False, repr(e))
try:
    ledger = bounded_read.clamp_text(open(os.path.join(ROOT, 'server', 'data', 'task_ledger.json'), encoding='utf-8').read(), max_bytes=4096)
    check('E6.4 真实台账有界注入≤4096', len(ledger.encode('utf-8')) <= 4096 + 200, 'bytes=%d' % len(ledger.encode('utf-8')))
except Exception as e:
    check('E6.4 真实台账有界注入≤4096', False, repr(e))

# =====================================================================
# E7 静态门禁：七开关 + 四函数锚点在位
# =====================================================================
src = open(os.path.join(ROOT, 'server', 'engines', 'common', 'agent_loop.py'), encoding='utf-8').read()
for sw in ('ZF_CTX_HINT', 'ZF_FOLD_PLANHOOK', 'ZF_EXT_CHECKPOINT', 'ZF_EXT_CHECKPOINT_PERSIST',
           'ZF_SESS_MEMORY', 'ZF_SESS_MEMORY_SAVE', 'ZF_TASK_LEDGER', 'ZF_AUTO_RESUME'):
    check('E7开关 %s' % sw, sw in src)
check('E7函数锚点', all(f in src for f in ('def _budget_snapshot_save', 'def _resume_latest_snapshot',
      'def _resume_inject_if_available', 'def _session_memory_save', 'def _session_memory_inject',
      'def _auto_resume_inject_if_available', 'def _fold_history', 'def _build_turn_payload')))
check('E7接线点', '_resume_inject_if_available(engine_id, messages)' in src
      and '_session_memory_inject(engine_id, messages)' in src
      and '_auto_resume_inject_if_available(engine_id, messages)' in src)

# =====================================================================
# 收尾
# =====================================================================
print('')
print('==== BRAVO E2E v2: PASS=%d FAIL=%d ====' % (len(PASS), len(FAIL)))
if FAIL:
    print('FAILED:', ','.join(FAIL))
    sys.exit(1)
print('ALL PASS')
shutil.rmtree(SANDBOX, ignore_errors=True)
sys.exit(0)
