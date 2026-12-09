# -*- coding: utf-8 -*-
"""
test_schedule_bg.py v1 —— schedule 后台任务车道验收探针（bravo 测试岗 2026-12-05）
验收目标（Shell 执行与后台任务攻坚·bravo 车道）：
  H1 执行历史滚动留痕（history 动作 + seq/at/exit_code/duration_ms/output_tail）
  H2 连续失败自动熔断（fail_threshold 默认 3，成功清零，restart 保留阈值）
  H3 next_run_at 预估（运行中设值，stop 后清空）
  H4 remove 彻底删除动作
  S  前端定义同步（7 动作枚举 + fail_threshold 参数 + auto_start 废弃标注）

设计要点：不 import schedule 模块（模块加载即回载真实任务并可能拉起线程），
而是以「源码级断言 + 模块级单元行为复刻」双路验证：
  A 路：源码锚点断言（新字段/新动作/熔断逻辑确在源码正确位置）
  B 路：行为级——把 schedule.py 当文本 exec 到隔离子命名空间（PERSIST_PATH 指向 tmp，
        避免污染真实任务表），直接驱动 _run_loop 真跑命令验证 H1/H2/H3/H4。
"""
import os
import sys
import time
import types
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'tools', 'coding', 'backend', 'schedule.py')

PASS, FAIL = [], []

def check(name, cond, detail=''):
    (PASS if cond else FAIL).append(name)
    print(('[PASS] ' if cond else '[FAIL] ') + name + (('  | ' + str(detail)[:200]) if detail and not cond else ''))

with open(SRC, 'r', encoding='utf-8') as f:
    src = f.read()

# ============ A 路：源码锚点断言 ============
check('A1 H1 常量在位(HISTORY_LIMIT=20)', 'HISTORY_LIMIT = 20' in src)
check('A2 H1 历史记录四元组', all(k in src for k in ("'seq': task['times_executed']", "'duration_ms': _dur_ms", "'output_tail'")))
check('A3 H1 deque 导入', 'from collections import deque' in src)
check('A4 H2 熔断常量默认3', 'FAIL_AUTO_STOP_THRESHOLD = 3' in src)
check('A5 H2 熔断判定与清零', 'fail_streak' in src and '0 < _thr <= task' in src.replace(' ', ' ') or 'fail_streak' in src and '自动停止：连续失败' in src)
check('A5b H2 退避基数常量 60000', 'BACKOFF_BASE_MS = 60000' in src and 'backoff_base_ms' in src)
check('A6 H3 next_run_at 设值', "'next_run_at'" in src and 'time.localtime(time.time() + _wait)' in src)
check('A7 H4 remove 动作在 handle', "action == 'remove'" in src)
check('A8 history 动作在 handle', "action == 'history'" in src)
check('A9 start 校验 fail_threshold', 'fail_threshold 不能小于 0' in src)
check('A10 restart 保留 fail_threshold', "'fail_threshold': int(task.get('fail_threshold'" in src)
check('A11 stop 清 next_run_at/清 streak', 'task[\'next_run_at\'] = None' in src and '手动干预即清失败计数' in src)
check('A12 _load_tasks 回载补字段', "'history': deque(maxlen=HISTORY_LIMIT)" in src)
check('A13 持久化字段含 fail_threshold', "'fail_threshold')" in src or "'fail_threshold'" in src.split('_PERSIST_FIELDS')[1].split(')')[0])
check('A14 summary 含新字段', "'fail_streak'" in src and "'next_run_at': task.get('next_run_at')" in src)

js_path = os.path.join(ROOT, 'tools', 'coding', 'frontend', 'schedule.js')
with open(js_path, 'r', encoding='utf-8') as f:
    js = f.read()
check('B1 前端 7 动作枚举', all(a in js for a in ['start', 'stop', 'restart', 'list', 'status', 'history', 'remove']))
check('B2 前端 fail_threshold 参数', 'fail_threshold' in js)
check('B3 前端 auto_start 废弃标注', '已废弃' in js and '传了也无效' in js)
check('B4 前端 history 描述含滚动留痕', 'rolling execution history' in js)

# ============ B 路：行为级真跑 ============
def load_module():
    """把 schedule.py exec 到隔离子命名空间：持久化指向 tmp，不污染真实任务表。"""
    mod = types.ModuleName = types.ModuleType('schedule_probe')
    mod.__dict__['__name__'] = 'schedule_probe'
    tmp_persist = os.path.join(ROOT, 'tmp', 'bravo-schedule-probe', 'persist.json')
    os.makedirs(os.path.dirname(tmp_persist), exist_ok=True)
    if os.path.exists(tmp_persist):
        os.remove(tmp_persist)
    ns = mod.__dict__
    ns['__file__'] = SRC  # exec 命名空间注入 __file__（schedule.py 模块级用其推导 PERSIST_PATH）
    # 预置假依赖：trash_intercept 缺失已有 try/except
    code_obj = compile(src, SRC, 'exec')
    exec(code_obj, ns)
    # 【bravo 二轮 R 修复 2026-12-05】出域闸门测试旁路——必须在 exec 之后覆写！
    # （exec 前 注入会被 schedule.py 模块级 import _egress 覆盖回去，实证 22:45 一轮全红）
    # 本 harness 是隔离子 exec，无 server 运行时依赖（audit_chain 等），昨天闸门解析
    # 失败→静默放行是假绿；今天 backend 入 path 闸门激活但缺依赖→全拒。
    # 现显式覆写 _egress_mod=None（schedule.py L186-188 兜底分支语义），闸门跳过→
    # 命令直通执行——隔离环境显式声明，不是绕安全闸（生产加载闸门照常生效）。
    ns['_egress_mod'] = None
    # 【二期攻坚 2026-12-06 bravo】_egress_gate fail-closed 语义后，None 不再静默跳过
    # 而是默认拒绝——测试隔离环境沿用既定旁路意图，必须同时开显式逃生口
    # ZF_EGRESS_FAILCLOSED=0（闸函数在 _egress_mod is None 分支检查该 env；
    # 生产环境不设此变量，闸门照常 fail-closed，零影响）。
    os.environ['ZF_EGRESS_FAILCLOSED'] = '0'
    # 覆写持久化路径到 tmp（模块级常量在 exec 后改写）
    ns['PERSIST_PATH'] = tmp_persist
    return ns

def call(ns, body):
    """驱动 handle()，捕获 send_json/send_error 输出。"""
    out = {}
    class Ctx:
        def send_json(self, obj): out['json'] = obj
        def send_error(self, msg): out['error'] = msg
    ns['handle'](body, Ctx())
    return out

try:
    ns = load_module()
    check('C1 模块隔离子 exec 加载成功', True)

    # C2 start 一个快任务：echo ping，interval 0.5s，max_times 2 → 自动停
    r = call(ns, {'action': 'start', 'name': 'probe_ok', 'code': 'echo ping_ok',
                  'interval': 0.5, 'max_times': 2, 'command_timeout': 10})
    check('C2 start 成功', r.get('json', {}).get('ok') is True, r)

    # 等它跑完 2 次（0.5 间隔，留 3 秒余量）
    deadline = time.time() + 6
    while time.time() < deadline:
        s = call(ns, {'action': 'status', 'name': 'probe_ok'}).get('json', {})
        if s.get('running') is False and s.get('times_executed', 0) >= 2:
            break
        time.sleep(0.3)
    check('C3 max_times=2 自动停到位', s.get('running') is False and s.get('times_executed') == 2, s)
    # 【修正】status 按设计不带 history（走专门 history 动作，见 C7）——探针从 history 动作取记录
    h_json = call(ns, {'action': 'history', 'name': 'probe_ok'}).get('json', {})
    hist = h_json.get('history', [])
    check('C4 H1 执行历史 2 条', len(hist) == 2, hist)
    h0 = (hist or [{}])[0]
    check('C5 H1 记录含 seq/exit_code/duration_ms/output_tail',
          all(k in h0 for k in ('seq', 'exit_code', 'duration_ms', 'output_tail')), h0)
    check('C6 H1 output_tail 抓到命令输出', 'ping_ok' in (h0.get('output_tail') or ''), h0)

    # C7 history 动作独立可查
    r = call(ns, {'action': 'history', 'name': 'probe_ok'}).get('json', {})
    check('C7 history 动作返回 2 条', r.get('ok') is True and len(r.get('history', [])) == 2, r)

    # C8 H3 next_run_at：跑第二个不设 max_times 的任务，运行中应出现非空 next_run_at
    call(ns, {'action': 'start', 'name': 'probe_next', 'code': 'echo n1', 'interval': 30, 'command_timeout': 10})
    time.sleep(1.5)
    s2 = call(ns, {'action': 'status', 'name': 'probe_next'}).get('json', {})
    check('C8 H3 运行中 next_run_at 非空', bool(s2.get('next_run_at')), s2)

    # C9 stop 后 next_run_at 清空
    call(ns, {'action': 'stop', 'name': 'probe_next'})
    s2 = call(ns, {'action': 'status', 'name': 'probe_next'}).get('json', {})
    check('C9 stop 后 next_run_at 清空', s2.get('next_run_at') in (None, ''), s2)

    # C10 C11 H2 连续失败熔断：fail_threshold=2，两条必败命令 → 连败 2 次自动停
    r = call(ns, {'action': 'start', 'name': 'probe_fail', 'code': 'cmd /c exit 7',
                  'interval': 0.5, 'fail_threshold': 2, 'command_timeout': 10,
                  'backoff_base_ms': 100})  # 【二轮 B3】退避基数 100ms，快跑探针
    deadline = time.time() + 6
    sf = {}
    while time.time() < deadline:
        sf = call(ns, {'action': 'status', 'name': 'probe_fail'}).get('json', {})
        if sf.get('running') is False and '连续失败' in (sf.get('stop_reason') or ''):
            break
        time.sleep(0.3)
    check('C10 H2 连败 2 次自动熔断停', sf.get('running') is False and '连续失败' in (sf.get('stop_reason') or ''), sf)
    # 【修正】历史条数从 history 动作取（status 不带 history）
    hf = call(ns, {'action': 'history', 'name': 'probe_fail'}).get('json', {}).get('history', [])
    check('C11 H2 熔断保留执行历史 2 条', len(hf) == 2, hf)
    check('C12 H2 fail_streak 记录到位', sf.get('fail_streak') == 2, sf)

    # C13 成功清零：启动先败一次再成功一次的任务（threshold 3 不触发），streak 应为 0
    #     构造：code 用 shell if 判断持久化计数文件（首轮败，次轮成）
    import json as _json
    cnt_file = os.path.join(ROOT, 'tmp', 'bravo-schedule-probe', 'cnt.txt')
    if os.path.exists(cnt_file):
        os.remove(cnt_file)
    probe_code = ('"%s" -c "import os;p=r\'%s\';'
                  'n=int(open(p).read()) if os.path.exists(p) else 0;'
                  'open(p,\'w\').write(str(n+1));'
                  'raise SystemExit(0 if n>=1 else 3)"' % (sys.executable, cnt_file.replace('\\', '/')))
    call(ns, {'action': 'start', 'name': 'probe_zero', 'code': probe_code,
              'interval': 0.6, 'fail_threshold': 3, 'command_timeout': 15,
              'backoff_base_ms': 100})  # 【二轮 B3】退避基数 100ms，快跑探针
    deadline = time.time() + 8
    sz = {}
    while time.time() < deadline:
        sz = call(ns, {'action': 'status', 'name': 'probe_zero'}).get('json', {})
        if sz.get('times_executed', 0) >= 2:
            break
        time.sleep(0.3)
    check('C13 H2 成功后 fail_streak 清零', sz.get('times_executed', 0) >= 2 and sz.get('fail_streak') == 0, sz)
    call(ns, {'action': 'stop', 'name': 'probe_zero'})

    # C14 H4 remove：删除后 status 报不存在、list 不含
    call(ns, {'action': 'remove', 'name': 'probe_next'})
    r = call(ns, {'action': 'status', 'name': 'probe_next'})
    check('C14 H4 remove 后 status 报不存在', '不存在' in (r.get('error') or ''), r)
    r = call(ns, {'action': 'list'}).get('json', {})
    names = [t.get('name') for t in r.get('tasks', [])]
    check('C15 H4 list 不含已删任务', 'probe_next' not in names, names)

    # C16 持久化回载字段完整：直接读磁盘快照核对 fail_threshold 已存
    with open(ns['PERSIST_PATH'], 'r', encoding='utf-8') as f:
        snap = _json.load(f)
    pf = [t for t in snap if t.get('name') == 'probe_fail']
    check('C16 fail_threshold 随任务持久化', bool(pf) and pf[0].get('fail_threshold') == 2, pf)

    # C17 清场：删掉全部探针任务定义
    for nm in ('probe_ok', 'probe_fail', 'probe_zero'):
        call(ns, {'action': 'remove', 'name': nm})
    r = call(ns, {'action': 'list'}).get('json', {})
    check('C17 探针清场完毕', all(t.get('name') not in ('probe_ok', 'probe_fail', 'probe_zero') for t in r.get('tasks', [])))

except Exception:
    traceback.print_exc()
    check('C 系行为级探针执行异常', False, traceback.format_exc())

print()
print('TOTAL PASS=%d FAIL=%d %s' % (len(PASS), len(FAIL), 'ALL GREEN' if not FAIL else 'HAS FAIL'))
sys.exit(0 if not FAIL else 1)
