# -*- coding: utf-8 -*-
"""P2 进阶回归：语义补位/市场先验/阈值自适应/标志跟赢家（bravo 2026-12-13）
独立文件运行：python tests/test_skill_router_p2.py；exit_code=全绿"""
import io, os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'server'))

from extensions import skill_router as sr   # noqa: E402

FAILED = []


def _check(name, fn):
    try:
        msg = fn()
        print('PASS |', name, '|', msg or '')
    except Exception as e:
        print('FAIL |', name, '|', repr(e)[:180])
        FAILED.append(name)


def t14_semantic_fallback():
    sr._gate_save(sr._GATE_DEFAULT)
    from extensions.skills import list_skills
    assert list_skills(), 'list_skills 应可用'
    for txt, want in [('把最新的介绍同步到官网和帮助页', 'docs_sync'),
                      ('帮我做个PPT介绍稿', 'ppt_intro')]:
        r = sr.route(txt, top_k=3)
        assert r and want in r['ids'], f'应命中 {want}: {r}'
    assert sr.route('今天天气不错出去走走') is None, '无关输入应拒绝'
    return '语义补位路由 2/2 + 拒绝无关'


def t15_sem_flag_follows_winner():
    r = sr.route('帮我做个PPT介绍稿', top_k=3)
    d = r['detail']['ppt_intro']
    assert d['hit'] == 'PPT' and d['sem_fallback'] is False, \
        f'精确命中时 sem_fallback 应 false（标志跟赢家走）: {d}'
    return 'sem_fallback 标志跟赢家走'


def t16_market_prior():
    mp = os.path.join(sr._SKILLS_DIR, '_market.json')
    assert sr._market_prior('no_such') == 0.0
    io.open(mp, 'w', encoding='utf-8').write('{"skillmd_demo": {"popularity": 0.7}}')
    try:
        assert abs(sr._market_prior('skillmd_demo') - 0.7) < 1e-6
        pop = sr._popularity({'id': 'skillmd_demo',
                              'path': os.path.join(sr._SKILLS_DIR, 'skillmd_demo', 'SKILL.md')})
        assert pop >= 0.7, f'合成先验应取 max(frontmatter, market): {pop}'
    finally:
        os.remove(mp)
    assert sr._market_prior('skillmd_demo') == 0.0, '清理后应回 0'
    return '市场先验读取/合成/清理闭环'


def t17_gate_down():
    sr._gate_save(sr._GATE_DEFAULT)
    g0 = sr.get_gate()
    for _ in range(51):
        sr._note_decision([], near_scores=[0.32, 0.30, 0.28])
    g1 = sr.get_gate()
    assert g1 < g0, f'空转+差一点达标应降门: {g0}->{g1}'
    sr._gate_save(sr._GATE_DEFAULT)
    return f'{g0} -> {g1} -> 重置{sr.get_gate()}'


def t18_gate_up():
    sr._gate_save(sr._GATE_DEFAULT)
    g0 = sr.get_gate()
    for _ in range(51):
        sr._note_decision([0.9, 0.7], near_scores=[])
    g1 = sr.get_gate()
    assert g1 > g0, f'全命中+高分应升门: {g0}->{g1}'
    sr._gate_save(sr._GATE_DEFAULT)
    return f'{g0} -> {g1} -> 重置{sr.get_gate()}'


if __name__ == '__main__':
    _check('T14 语义补位路由', t14_semantic_fallback)
    _check('T15 标志跟赢家走', t15_sem_flag_follows_winner)
    _check('T16 市场先验闭环', t16_market_prior)
    _check('T17 阈值自适应降门', t17_gate_down)
    _check('T18 阈值自适应升门', t18_gate_up)
    print('SUMMARY:', 5 - len(FAILED), '/ 5 PASS')
    sys.exit(1 if FAILED else 0)
