# -*- coding: utf-8 -*-
"""
【永久回归】15组 L10/L11：loop_s 内核重试抖动 + 系统干预消息轮转出窗（2026-12-06 bravo）
- L10：_call_with_retry 网络重试退避加等比例抖动 0.7~1.3x（防多 run 同刻重试惊群；
  对齐前端 20261123 决策拒绝 full jitter），开关 ZF_LOOP_S_JITTER=0 回退固定退避。
- L11：五处系统干预 user 消息打 _zf_sys 内存标记，每轮 _zf_sys_rotate 只留最新 1 条、
  旧的出窗（防 50 轮长跑累积上下文永久污染）；tool 角色协议配对永不删除；
  外发前剥 _ 前缀字段 + 思维链三钥匙（reasoning_content/reasoning/thought），原地 msgs 不改。
用法：python tests/test_g15_loop_jitter_zfsys.py （退出码 0 = PASS）
"""
import io, re, sys, os, json, random, textwrap
import urllib.error
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOOP = os.path.join(BASE, 'server', 'loop_s.py')

ok_c = fail_c = 0
def chk(name, cond, detail=''):
    global ok_c, fail_c
    if cond:
        ok_c += 1
        print('PASS', name)
    else:
        fail_c += 1
        print('FAIL', name, ('| ' + detail) if detail else '')

src = io.open(LOOP, encoding='utf-8').read()

# ========== L10：提取 jitter 块行为级 ==========
fstart = src.find('def _call_with_retry')
chk('L10 [锚] _call_with_retry 存在', fstart >= 0)
blk = re.search(r'(\s+_d = float\(2 \*\* i\)\s*\n[\s\S]*?time\.sleep\(_d\))', src)
chk('L10 [锚] jitter 块在位且以 time.sleep(_d) 结尾', blk is not None)
if blk:
    snippet = blk.group(1)
    chk('L10 [锚] jitter 块位于 _call_with_retry 内',
        fstart < src.find('_d = float(2 ** i)') < fstart + 4000)
    sleeps = []
    class _T:
        sleep = staticmethod(lambda s: sleeps.append(s))
    ns = {'time': _T, 'random': random, 'os': os}
    os.environ.pop('ZF_LOOP_S_JITTER', None)
    random.seed(42)
    exec('for i in (0, 1):\n' + snippet.replace('\n', '\n    ') + '\n', ns)
    chk('L10 [行为] 两次退避被记录', len(sleeps) == 2, str(sleeps))
    if len(sleeps) == 2:
        chk('L10 [行为] i=0 落在 [0.7,1.3]', 0.7 <= sleeps[0] <= 1.3, str(sleeps[0]))
        chk('L10 [行为] i=1 落在 [1.4,2.6]', 1.4 <= sleeps[1] <= 2.6, str(sleeps[1]))
    sleeps.clear()
    random.seed()
    exec('for i in (0,) * 20:\n' + snippet.replace('\n', '\n    ') + '\n', ns)
    chk('L10 [行为] 20 次采样出现多个不同延迟（真随机）',
        len(set(round(x, 6) for x in sleeps)) >= 5)
    sleeps.clear()
    os.environ['ZF_LOOP_S_JITTER'] = '0'
    exec('for i in (0, 1):\n' + snippet.replace('\n', '\n    ') + '\n', ns)
    chk('L10 [行为] 开关关闭=固定退避 1/2（2^i 原样）', sleeps == [1, 2], str(sleeps))
    os.environ.pop('ZF_LOOP_S_JITTER', None)

# ========== L11：_zf_sys_rotate 行为级（真 import loop_s） ==========
sys.path.insert(0, os.path.join(BASE, 'server'))
import loop_s
rotate_fn = loop_s._zf_sys_rotate
chk('L11 [锚] _zf_sys_rotate 可导入', callable(rotate_fn))

def mk(c, s=False):
    return ({'role': 'user', 'content': c, '_zf_sys': True} if s else {'role': 'user', 'content': c})

base = [mk('sys1', True), {'role': 'assistant', 'content': 'a1'}, {'role': 'tool', 'tool_call_id': 't1', 'content': 'r1'},
        mk('sys2', True), {'role': 'assistant', 'content': 'a2'}, {'role': 'tool', 'tool_call_id': 't2', 'content': 'r2'},
        mk('正常用户消息')]
out, dropped = rotate_fn(list(base), 1)
chk('L11 旧干预出窗/最新保留/tool 配对完整', dropped == 1 and len(out) == 6
    and any(isinstance(m, dict) and m.get('content') == 'sys2' for m in out)
    and sum(1 for m in out if isinstance(m, dict) and m.get('role') == 'tool') == 2)
o0, d0 = rotate_fn([mk('正常'), {'role': 'assistant', 'content': 'x'}], 1)
chk('L11 无标记消息零变化', d0 == 0 and len(o0) == 2)
ow, dw = rotate_fn([mk('s', True), {'role': 'tool', 'tool_call_id': 't', 'content': 'r', '_zf_sys': True}], 0)
chk('L11 tool 角色带标记也不删（协议配对保护）', dw == 0 and len(ow) == 2)
ok1, dk1 = rotate_fn(list(base), 2)
chk('L11 keep=2 全保留', dk1 == 0 and len(ok1) == 7)
try:
    rotate_fn(None, 1)
    rotate_fn(['x', 123, {'role': 'user'}], 1)
    chk('L11 异常输入零抛出', True)
except Exception as e:
    chk('L11 异常输入零抛出', False, str(e)[:60])

# ========== L11：wire 剥离静态锚 ==========
chk('L11 [静态] wire 剥离在重试循环前',
    0 <= src.find("startswith('_')") < src.find('for i in range(3):'))
chk('L11 [静态] 思维链三钥匙剥离在位', "'reasoning_content', 'reasoning', 'thought'" in src)
chk('L11 [静态] 五处干预全带 _zf_sys 标记', src.count("'_zf_sys': True") == 5,
    'count=%d' % src.count("'_zf_sys': True"))
chk('L11 [静态] rotate 调用在 hpcd 压缩调用前',
    0 <= src.find('_zf_sys_rotate(msgs)') < src.find('msgs, _hpcd_info = _hpcd_compress(msgs, run)'))

# ========== E2E：_call_with_retry 闭包整体执行（mock 网络故障链） ==========
m = re.search(r'(\n(    )def _call_with_retry\(ms\):[\s\S]*?)(?=\n    (?! )\S)', src)
chk('E2E [锚] 闭包精确提取（52 行左右）', m is not None and len(m.group(1).splitlines()) < 120)
if m:
    fn_src = textwrap.dedent(m.group(1))
    attempts = {'n': 0}
    seen_wires = []
    sleeps2 = []

    def fake_model_call(ms, ctx=None, **kw):
        attempts['n'] += 1
        seen_wires.append(json.loads(json.dumps(ms)))
        if attempts['n'] <= 2:
            raise ConnectionError('simulated')
        return {'ok': True, 'choices': [{'message': {'role': 'assistant', 'content': 'done'}}]}

    class _T2:
        sleep = staticmethod(lambda s: sleeps2.append(s))

    ns2 = {'model_call': fake_model_call, 'time': _T2, 'random': random, 'os': os, 'json': json,
           'urllib': __import__('urllib'), 'ctx': {}}
    exec(fn_src, ns2)
    call_retry = ns2['_call_with_retry']

    msgs = [
        {'role': 'system', 'content': 'sys prompt'},
        {'role': 'user', 'content': '旧干预', '_zf_sys': True},
        {'role': 'assistant', 'content': 'a', 'reasoning_content': 'secret-chain'},
        {'role': 'user', 'content': '新干预', '_zf_sys': True},
    ]
    os.environ.pop('ZF_LOOP_S_JITTER', None)
    random.seed(7)
    call_retry(msgs)
    w = seen_wires[-1]
    str_leaks = [k for m2 in w if isinstance(m2, dict) for k in m2 if isinstance(k, str) and k.startswith('_')]
    rc_leaks = [m2['reasoning_content'] for m2 in w if isinstance(m2, dict) and 'reasoning_content' in m2]
    chk('E2E 重试后成功（3 次尝试）', attempts['n'] == 3)
    chk('E2E 抖动退避 2 次且错开', len(sleeps2) == 2 and sleeps2[0] != sleeps2[1])
    chk('E2E wire 无 _ 前缀泄漏', not str_leaks)
    chk('E2E wire 无 reasoning_content 泄漏', not rc_leaks)
    chk('E2E 原地 msgs 不被改动（只剥副本）', msgs[1].get('_zf_sys') is True and msgs[3].get('_zf_sys') is True)
    chk('E2E wire 4 条齐全', len(w) == 4)

    sleeps2.clear(); attempts['n'] = 0
    os.environ['ZF_LOOP_S_JITTER'] = '0'
    call_retry(msgs)
    chk('E2E 开关关闭=固定退避 [1,2]', sleeps2 == [1, 2])
    os.environ.pop('ZF_LOOP_S_JITTER', None)

    # 402 终局
    def fake_402(ms, ctx=None, **kw):
        raise urllib.error.HTTPError('url', 402, 'payment required', None, None)
    ns3 = {'model_call': fake_402, 'time': _T2, 'random': random, 'os': os, 'json': json,
           'urllib': __import__('urllib'), 'ctx': {}}
    exec(fn_src, ns3)
    try:
        ns3['_call_with_retry'](msgs)
        chk('E2E 402 终局', False)
    except RuntimeError:
        chk('E2E 402 余额耗尽直接终局', True)
    except Exception:
        chk('E2E 402 终局', False)

print('\n==== RESULT: %d pass, %d fail ====' % (ok_c, fail_c))
sys.exit(1 if fail_c else 0)
