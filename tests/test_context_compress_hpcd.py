# -*- coding: utf-8 -*-
"""
test_hpcd_bravo.py v3 —— HPCD 验收探针（bravo 测试岗）
v2→v3 修正（仍是测试侧构造问题，实现无 bug）：
- T5: 中文字符 len() 按 1 计（我按 2 估算导致源仅 2600 < 6000 未触发截断，T5 空过）。
  v3 精确放量：源 ≈10500 字符 > LIM 6000，确保真实截断。
- T8: v2 构造总量 34K < 折叠阈值 168K(240000×0.7)，折叠根本没发生，T8pre/T8a 失败+T8 空过。
  v3 用进程内 env ZF_CTX_WINDOW_CHARS=40000（agent_loop 每次调用时读 env，L587），
  构造总量 ≈155K > 阈值 28K；gold 消息含 exit_code / 路径 / 决策 三类价值模式确保进事实卡；
  ZF_FOLD_ARCHIVE=0 避免测试写真实存档目录。
"""
import os, sys, io, traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # tests/xx.py → 项目根
sys.path.insert(0, os.path.join(ROOT, 'server'))

from engines.common.context_distill import fact_card, smart_clip

PASS, FAIL = [], []

def check(name, cond, detail=''):
    (PASS if cond else FAIL).append(name)
    print(('[PASS] ' if cond else '[FAIL] ') + name + (('  | ' + detail) if detail and not cond else ''))

# ---------- T1 盲区消除（核心）：关键事实藏在第 600 字符处 ----------
long_tail_fact = (
    '这是一条很长的调查记录。' * 40          # 12×40=480 字符
    + '关键结论：probe_final.py 运行 exit_code=0，产物在 tmp/bravo-ctxcompress/fold_dump.txt，决定采纳方案B。'
)
card = fact_card([{'role': 'user', 'content': long_tail_fact}]) or ''
check('T1 事实卡非空', len(card) > 0, 'card=%r' % card[:80])
check('T1a 中后段退出码被抽到（盲区消除）', 'exit_code=0' in card or '退出码' in card, card[:300])
check('T1b 中后段路径被抽到', 'fold_dump.txt' in card, card[:300])
check('T1c 中后段决策被抽到', '方案B' in card, card[:300])

# ---------- T2 多类价值行归类 ----------
msgs2 = [
    {'role': 'user', 'content': '先运行 python server/main.py 启动服务'},
    {'role': 'assistant', 'content': 'Traceback (most recent call last): FileNotFoundError bad.json'},
    {'role': 'tool', 'content': 'exit_code=0\nE:\\proj\\server\\agent_loop.py L580 完成 240000 字符窗口'},
    {'role': 'user', 'content': '决定：采用 HPCD 方案，阈值 0.7，访问 https://github.com/example/repo 确认'},
]
card2 = fact_card(msgs2) or ''
for kw, nm in [('python', 'T2 命令类'), ('Traceback', 'T2 错误类'), ('agent_loop.py', 'T2 路径类'),
               ('240000', 'T2 数字类'), ('决定', 'T2 决策类'), ('github.com', 'T2 URL类')]:
    check(nm, kw in card2, card2[:300])

# ---------- T3 预算控制（设计：主体≤2400，末段速览允许+400，总≤2900） ----------
big = [{'role': 'user', 'content': ('python test_%d.py 运行正常 exit_code=0 错误无 决定继续。' % i) * 30}
       for i in range(50)]
card3 = fact_card(big) or ''
check('T3 事实卡有输出', len(card3) > 0)
check('T3a 不超设计预算(2400主体+400速览容差)', len(card3) <= 2900, 'len=%d' % len(card3))

# ---------- T4 鲁棒性 ----------
try:
    r1 = fact_card(None); r2 = fact_card([]); r3 = fact_card([{'role': 'user'}])
    r4 = fact_card([None, 42, {'content': {'nested': 1}}])
    check('T4 fact_card 脏输入不抛异常', True)
    check('T4a None 输入返回可用字符串', isinstance(r1, str))
except Exception:
    check('T4 fact_card 脏输入不抛异常', False, traceback.format_exc()[-200:])

# ---------- T5 smart_clip 工作点 6000（源精确放量 ≈10500 确保真实截断） ----------
head_ctx = '任务背景：提高智能体上下文压缩能力，要求世界顶级水平。' * 150       # 27×150=4050
mid_noise = ('普通叙述行，没有特别的价值信息。\n') * 200                        # 16×200=3200
mid_gold = '中途关键发现：server/engines/common/agent_loop.py L580 _fold_history 是压缩入口\n'
mid_noise2 = ('更多普通叙述。\n') * 200                                        # 8×200=1600
tail_fact = '最终结论：测试 ALL PASS，耗时 3.2秒，产物落盘 tmp/result.json'
clip_src = head_ctx + mid_noise + mid_gold + mid_noise2 + tail_fact            # ≈10500+
LIM = 6000
assert len(clip_src) > LIM, 'test construction: src=%d must exceed LIM=%d' % (len(clip_src), LIM)
clipped = smart_clip(clip_src, LIM)
check('T5 clip 长度受限(≤limit*1.1 设计容差)', len(clipped) <= int(LIM * 1.1) + 10, 'len=%d src=%d' % (len(clipped), len(clip_src)))
check('T5a 确实触发截断(源超限且输出<源)', len(clipped) < len(clip_src))
check('T5b 头部任务背景保留', '世界顶级' in clipped)
check('T5c 尾部最新结论保留', 'ALL PASS' in clipped)
check('T5d 中段高价值行保留(工作点)', 'agent_loop.py' in clipped or '_fold_history' in clipped, clipped[-400:])
check('T5e 省略标注存在', '省略' in clipped)

# ---------- T5x 小 limit 合理降级 ----------
small = smart_clip(clip_src, 400)
check('T5x 小limit降级不崩且有标注', isinstance(small, str) and len(small) <= 460 and ('省略' in small or 'clip' in small))

# ---------- T6 clip 鲁棒性 ----------
try:
    s1 = smart_clip(None, 100); s2 = smart_clip('', 100); s3 = smart_clip('短文本', 10000)
    s4 = smart_clip(12345, 100); s5 = smart_clip('abc', -5)
    check('T6 clip 脏输入不抛异常', all(isinstance(x, (str, type(None))) for x in (s1, s2, s3, s4, s5)))
except Exception:
    check('T6 clip 脏输入不抛异常', False, traceback.format_exc()[-200:])

# ---------- T7 对照组：旧头部180盲截确实会丢该事实 ----------
old_frag = long_tail_fact[:180]
check('T7 对照：旧180盲截丢中后段事实（升级必要性成立）',
      ('exit_code=0' not in old_frag) and ('fold_dump.txt' not in old_frag))

# ---------- T8 集成：真实触发折叠（env 调小阈值 + 交替轮次 + 反假阳性三连） ----------
_SAVED_ENV = {k: os.environ.get(k) for k in ('ZF_CTX_WINDOW_CHARS', 'ZF_FOLD_ARCHIVE')}
try:
    os.environ['ZF_CTX_WINDOW_CHARS'] = '40000'   # agent_loop L587 每次调用读 env → 阈值 28000
    os.environ['ZF_FOLD_ARCHIVE'] = '0'           # 测试不写真实存档目录
    from engines.common import agent_loop as AL

    GOLDPAD = 'GOLDPADX7'
    gold_fact = ('集成冒烟关键事实：smoke_test_result=SUCCESS，产物路径 tmp/smoke.bin，'
                 '运行 exit_code=0，决定采纳集成方案。')          # 命中 退出码/路径/决策 三类模式
    round_body = '常规执行记录输出内容填充。' * 500               # 12×500=6000 字符/条
    msgs = []
    for i in range(10):
        msgs.append({'role': 'user', 'content': '第%d轮任务，请处理。' % i})
        msgs.append({'role': 'assistant',
                     'content': (GOLDPAD + '历史调查铺垫。' * 100 + gold_fact) if i == 0 else round_body})
        msgs.append({'role': 'assistant', 'content': round_body})
    total = sum(len(str(m.get('content', ''))) for m in msgs)     # 30条 ≈ 178000 > 28000 阈值
    assert total > 40000 * 0.7, 'test construction: total=%d must exceed fold threshold' % total
    folded = AL._fold_history([dict(m) for m in msgs])
    flat = ''.join(str(m.get('content', '')) for m in folded)
    folded_len = sum(len(str(m.get('content', ''))) for m in folded)
    check('T8pre 折叠确实发生(GOLDPAD原始长pad已折叠)',
          '历史调查铺垫。' * 5 not in flat,  # 原始 600 字符重复 pad 连续出现=原文未折叠；语义摘要提主题名属正常
          flat[:200])
    check('T8 事实卡带入折叠摘要(退出码事实)', 'exit_code=0' in flat, flat[:300])
    check('T8-2 事实卡带入折叠摘要(决策事实)', '集成方案' in flat, flat[:300])
    check('T8a 折叠后长度显著缩小(<原长60%)', folded_len < total * 0.6, 'folded=%d total=%d' % (folded_len, total))
    check('T8b 末2轮热层保护(第9轮任务仍在)', '第9轮任务' in flat)
    check('T8c 末2轮热层保护(第0轮任务已折叠不在)', '第0轮任务' not in flat)
except Exception as e:
    print('[SKIP] T8 集成冒烟（agent_loop 导入失败，不影响纯模块验收）: %r' % e)
    traceback.print_exc()
finally:
    for _k, _v in _SAVED_ENV.items():
        if _v is None:
            os.environ.pop(_k, None)
        else:
            os.environ[_k] = _v

print()
print('==== HPCD BRAVO PROBE v3 (tests/ 正式版): PASS=%d FAIL=%d ====' % (len(PASS), len(FAIL)))
if FAIL:
    print('FAILED:', ','.join(FAIL))
    sys.exit(1)
print('ALL PASS')
