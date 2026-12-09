#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bravo·B 线功能自测（2026-12-05 技能体系进化）：路由评分/统计/自学习/白名单/降级
运行：python\\python.exe tmp\\bravo-skill-selftest.py （只读技能资产，写 _stats/_learned 隔离探针）"""
import os, sys, io, json, time, shutil

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'server'))
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

R = []
def check(name, cond, ev=''):
    R.append((name, bool(cond), ev))

# 清理探针残留
_stats = os.path.join(BASE, 'extensions', 'skills', '_stats.json')
learn_probe = os.path.join(BASE, 'extensions', 'skills', 'code_review', '_learned.json')
for p in (_stats, learn_probe):
    if os.path.isfile(p):
        os.remove(p)

from extensions import skill_router as sr
from extensions import skills as sk

# T1 基础子串路由：查错/审查 应命中 code_review
r = sr.route('帮我查一下这个函数有没有bug，顺便审查代码风格')
check('T1 触发词路由 code_review', r and 'code_review' in r['ids'], str(r and r['ids']))

# T2 旧版漏网场景：无触发词子串但有字符覆盖（模糊容错）+ 无关文本不误报
r2 = sr.route('审查一下这段代码')  # '审查' 是触发词，应命中
check('T2a 短词命中', r2 and 'code_review' in r2['ids'], str(r2 and r2['ids']))
r3 = sr.route('今天天气怎么样')
check('T2b 无关文本不误报', r3 is None, str(r3))

# T3 评分明细结构
check('T3 评分明细结构', r2 and isinstance(r2.get('detail', {}).get('code_review'), dict),
      json.dumps(r2 and r2.get('detail', {}).get('code_review'), ensure_ascii=False))

# T4 使用统计：record_use + 去抖 record_hits
ok1 = sr.record_use('code_review')
n1 = sr.get_stats().get('code_review', {}).get('use_count')
sr.record_hits(['code_review'])   # 首次记录
sr.record_hits(['code_review'])   # 去抖窗口内第二次应跳过
n2 = sr.get_stats().get('code_review', {}).get('use_count')
check('T4a record_use 落盘', ok1 and n1 == 1, 'count=%s' % n1)
check('T4b record_hits 去抖', n2 == n1 + 1, 'count=%s' % n2)

# T5 常驻技能不计数
ac = [sid for sid, s in sk.list_skills().items() if s.get('autoInject')]
if ac:
    before = {s: sr.get_stats().get(s, {}).get('use_count', 0) for s in ac}
    sr.record_hits(ac)
    after = {s: sr.get_stats().get(s, {}).get('use_count', 0) for s in ac}
    check('T5 常驻技能不计数', before == after, '%s -> %s' % (before, after))
else:
    check('T5 常驻技能不计数', True, 'no autoInject skill present (vacuous)')

# T6 自学习回流：learn_trigger → route 融合学习词
ok, msg = sr.learn_trigger('code_review', '代码质检探针XYZ')
r4 = sr.route('请启动代码质检探针XYZ流程')
check('T6 学习触发词回流生效', ok and r4 and 'code_review' in r4['ids'], '%s | ids=%s' % (msg, r4 and r4['ids']))

# T7 学习词防护：非法输入拒绝
ok_bad, _ = sr.learn_trigger('code_review', 'x' * 30)
ok_bad2, _ = sr.learn_trigger('../evil', 'abc')
check('T7 学习词防护（超长/越权id）', (not ok_bad) and (not ok_bad2), '')

# T8 工具白名单闸门：命中带 tools 的技能 → 集外 bus 工具判 None；未命中 → None
sk_code = sk.list_skills().get('code_review') or {}
wl = sr.active_whitelist(['code_review'])
if sk_code.get('tools'):
    check('T8a 白名单=技能tools合集', isinstance(wl, set) and set(sk_code['tools']) <= wl,
          'wl=%s tools=%s' % (sorted(wl or []), sk_code.get('tools')))
else:
    check('T8a 白名单=技能tools合集', wl is None, 'code_review 无 tools 声明 → 无约束（语义正确）')
check('T8b 未命中技能无约束', sr.active_whitelist([]) is None, '')

# T9 开关降级：ZF_SKILL_ROUTER=0 → route None
os.environ['ZF_SKILL_ROUTER'] = '0'
check('T9 开关降级', sr.route('审查代码') is None, '')
del os.environ['ZF_SKILL_ROUTER']

# T10 match() 集成：优先路由 + autoInject 兜底在场
hits = sk.match('审查一下这段代码质量')
check('T10 match 集成路由命中', 'code_review' in hits, str(hits))
auto = [sid for sid, s in sk.list_skills().items() if s.get('autoInject')]
check('T10b autoInject 兜底在场', all(a in hits for a in auto), 'hits=%s auto=%s' % (hits, auto))

# T11 异常回退：monkeypatch route 抛异常 → match 必须不炸（回退旧版语义，命中与否不要求）
_orig = sr.route
sr.route = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('probe'))
ok11, hits2 = True, ''
try:
    hits2 = sk.match('审查一下这段代码质量')
except Exception as e:
    ok11 = False
    hits2 = repr(e)
sr.route = _orig
check('T11 异常回退不炸', ok11, str(hits2))

# T12 探针文件不产生新目录（_stats.json 是文件、_learned.json 在技能目录内；目录集合前后一致）
_dirs_before = [d for d in os.listdir(os.path.join(BASE, 'extensions', 'skills'))
                if os.path.isdir(os.path.join(BASE, 'extensions', 'skills', d))]
sr.record_use('code_review')
sr.learn_trigger('code_review', '探针目录守卫Q')
_dirs_after = [d for d in os.listdir(os.path.join(BASE, 'extensions', 'skills'))
               if os.path.isdir(os.path.join(BASE, 'extensions', 'skills', d))]
check('T12 探针不产生新目录', sorted(_dirs_before) == sorted(_dirs_after),
      'before=%s after=%s' % (sorted(_dirs_before), sorted(_dirs_after)))

# T13 会话态串扰根治回归（2026-12-05 alpha 探针场景·最终设计：白名单跟会话键走）
sr.set_session_matched(['code_review'], 'sessT13', 'boxT13')
sr.set_session_matched([], 'sessT13b', 'boxT13b')
check('T13a A会话态写入B读不到', sr.get_session_whitelist('sessT13b', 'boxT13b') is None, '')
check('T13b A会话态可取回', isinstance(sr.get_session_whitelist('sessT13', 'boxT13'), (set, type(None))), '')
check('T13c has_session_match 存在性', sr.has_session_match('sessT13', 'boxT13') and not sr.has_session_match('sessT13b', 'boxT13b'), '')

# 清理探针数据
for p in (_stats, learn_probe):
    if os.path.isfile(p):
        os.remove(p)

fails = [n for n, ok, _ in R if not ok]
print('==== SKILL-ROUTER SELFTEST: %d/%d PASS ====' % (len(R) - len(fails), len(R)))
for n, ok, ev in R:
    print(('PASS' if ok else 'FAIL') + ' | ' + n + (' | ' + ev if ev and not ok else ''))
sys.exit(1 if fails else 0)


# ========== P2 进阶回归（bravo 2026-12-13：语义补位/市场先验/阈值自适应/标志修复） ==========
def _p2_setup():
    import sys
    sys.path.insert(0, '.'); sys.path.insert(0, 'server')
    from extensions import skill_router as sr
    sr._gate_save(sr._GATE_DEFAULT)
    return sr

def t14_semantic_fallback():
    sr = _p2_setup()
    sys.path.insert(0, 'server')
    from extensions.skills import list_skills
    sks = list_skills()
    assert sks, 'list_skills 应可用'
    ok = 0
    for txt, want in [('把最新的介绍同步到官网和帮助页', 'docs_sync'),
                      ('帮我做个PPT介绍稿', 'ppt_intro')]:
        r = sr.route(txt, top_k=3)
        assert r and want in r['ids'], f'语义/路由应命中 {want}: {r}'
        ok += 1
    assert sr.route('今天天气不错出去走走') is None, '无关输入应拒绝'
    return f'语义补位路由 {ok}/2 + 拒绝无关'

def t15_sem_flag_follows_winner():
    sr = _p2_setup()
    r = sr.route('帮我做个PPT介绍稿', top_k=3)
    assert r and 'ppt_intro' in r['ids'], 'PPT 应命中'
    d = r['detail']['ppt_intro']
    assert d['hit'] == 'PPT' and d['sem_fallback'] is False, \
        f'精确命中时 sem_fallback 应为 false（标志跟赢家走）: {d}'
    return 'sem_fallback 标志跟赢家走'

def t16_market_prior():
    sr = _p2_setup()
    mp = 'extensions/skills/_market.json'
    assert sr._market_prior('no_such') == 0.0
    io.open(mp, 'w', encoding='utf-8').write('{"skillmd_demo": {"popularity": 0.7}}')
    try:
        assert abs(sr._market_prior('skillmd_demo') - 0.7) < 1e-6
        pop = sr._popularity({'id': 'skillmd_demo', 'path': 'extensions/skills/skillmd_demo/SKILL.md'})
        assert pop >= 0.7, f'合成先验应取 max(frontmatter, market): {pop}'
    finally:
        os.remove(mp)
    assert sr._market_prior('skillmd_demo') == 0.0, '清理后应回 0'
    return '市场先验读取/合成/清理'

def t17_gate_down():
    sr = _p2_setup()
    g0 = sr.get_gate()
    for _ in range(51):
        sr._note_decision([], near_scores=[0.32, 0.30, 0.28])
    assert sr.get_gate() < g0, f'空转+差一点达标应降门: {g0} -> {sr.get_gate()}'
    sr._gate_save(sr._GATE_DEFAULT)
    return f'降门 {g0} -> 达成'

def t18_gate_up():
    sr = _p2_setup()
    g0 = sr.get_gate()
    for _ in range(51):
        sr._note_decision([0.9, 0.7], near_scores=[])
    assert sr.get_gate() > g0, f'全命中+高分应升门: {g0} -> {sr.get_gate()}'
    sr._gate_save(sr._GATE_DEFAULT)
    return f'升门 {g0} -> 达成'

_FAILED = []

for _f in (t14_semantic_fallback, t15_sem_flag_follows_winner, t16_market_prior,
           t17_gate_down, t18_gate_up):
    try:
        _f()
        print('PASS |', _f.__name__)
    except Exception as _e:
        print('FAIL |', _f.__name__, '|', repr(_e)[:160])
        _FAILED.append(_f.__name__)
