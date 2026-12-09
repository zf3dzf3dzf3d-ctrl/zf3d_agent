# -*- coding: utf-8 -*-
"""bravo 独立断言套件 v1：C1 budget_hint / C2 plan_hook / C3 claim 原子认领
独立编写（未读 charlie 自测源码），按方案文档契约逐条断言。"""
import os, sys, json, time, tempfile, shutil, importlib.util

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'server'))

PASS = FAIL = 0
def check(name, cond):
    global PASS, FAIL
    if cond: PASS += 1; print('[PASS]', name)
    else: FAIL += 1; print('[FAIL]', name)

from engines.common.context_distill import budget_hint, plan_hook

os.environ['ZF_BUDGET_HINT'] = '1'
check('B1 低于阈值零打扰', budget_hint(10000, 100000, 0.6) == '')
check('B2 60-75档精简建议', budget_hint(70000, 100000).startswith('[ctx-budget:70%]') and '精简' in budget_hint(70000, 100000))
check('B3 75-90档固化建议', budget_hint(80000, 100000).startswith('[ctx-budget:80%]') and '固化' in budget_hint(80000, 100000))
check('B4 90+档持久层建议', budget_hint(95000, 100000).startswith('[ctx-budget:95%]') and '持久层' in budget_hint(95000, 100000))
check('B5 pct封顶99', budget_hint(500000, 100000).startswith('[ctx-budget:99%]'))
check('B6 None安全', budget_hint(None, None) == '')
check('B7 字符串输入安全', budget_hint('abc', 'def') == '')
check('B8 win<=0兜底6万', budget_hint(50000, 0).startswith('[ctx-budget:83%]'))
os.environ['ZF_BUDGET_HINT'] = '0'
check('B9 开关关断', budget_hint(99000, 100000) == '')
os.environ['ZF_BUDGET_HINT'] = '1'
check('B10 threshold非法回退0.6', budget_hint(70000, 100000, 1.5).startswith('[ctx-budget:70%]'))
check('B11 threshold布尔回退', budget_hint(70000, 100000, True).startswith('[ctx-budget:70%]'))
check('B12 输出不超160', len(budget_hint(95000, 100000)) <= 160)

td = tempfile.mkdtemp(prefix='zf-bravo-planhook-')
try:
    check('B13 空目录返回空', plan_hook(td) == '')
    check('B14 目录不存在返回空', plan_hook(os.path.join(td, 'nope')) == '')
    with open(os.path.join(td, 'lp-active.md'), 'w', encoding='utf-8') as f:
        f.write('# 计划\n### [x] 步骤 1: 已完成项\n### [ ] 步骤 2: 待办的下一步标题\n')
    with open(os.path.join(td, 'lp-done.md'), 'w', encoding='utf-8') as f:
        f.write('# 全完成\n### [x] 步骤 1: a\n### [✓] 步骤 2: b\n')
    r = plan_hook(td)
    check('B15 活跃计划被抓取', '[活跃计划 lp-active]' in r)
    check('B16 全完成计划不占位', 'lp-done' not in r)
    check('B17 下一步行正确', ('步骤2' in r) and ('待办的下一步标题' in r))
    check('B18 进度数字', '进度 1/2' in r)
    for i in range(5):
        with open(os.path.join(td, 'lp-multi%d.md' % i), 'w', encoding='utf-8') as f:
            f.write('### [ ] 步骤 1: 未完成%d\n' % i)
    r = plan_hook(td)
    check('B19 最多3行', len([x for x in r.split('\n') if x.strip()]) <= 3)
    check('B20 总预算600', len(r) <= 600)
finally:
    shutil.rmtree(td, ignore_errors=True)

spec = importlib.util.spec_from_file_location('plan_batch_probe', os.path.join(ROOT, 'tools', 'coding', 'backend', 'plan_batch.py'))
pb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pb)

td2 = tempfile.mkdtemp(prefix='zf-bravo-claim-')
try:
    fp = os.path.join(td2, 'plan.md')
    with open(fp, 'w', encoding='utf-8') as f:
        f.write('### [ ] 步骤 1: a\n')
    check('B22 台账初始为空', pb._load_claims(fp, 1800) == [])
    pb._add_claim(fp, 1800, [1, 2], 'bravo')
    c = pb._load_claims(fp, 1800)
    check('B23 认领落账', len(c) == 1 and c[0]['steps'] == [1, 2] and c[0]['owner'] == 'bravo')
    pb._add_claim(fp, 1800, [3], 'alpha')
    check('B24 双认领共存', len(pb._load_claims(fp, 1800)) == 2)
    check('B25 原子落盘JSON可解析', json.load(open(fp + '.claims.json', encoding='utf-8'))['claims'][1]['owner'] == 'alpha')
    stale = [{'steps': [9], 'owner': 'ghost', 'ts': time.time() - 99999}]
    with open(fp + '.claims.json', 'w', encoding='utf-8') as f:
        json.dump({'claims': stale}, f)
    check('B26 TTL过期丢弃', pb._load_claims(fp, 1800) == [])
    with open(fp + '.claims.json', 'w', encoding='utf-8') as f:
        json.dump({'claims': stale}, f)
    check('B27 TTL=0退化为旧版', len(pb._load_claims(fp, 0)) == 1)
    os.environ['ZF_PLAN_CLAIM_TTL'] = '0'
    check('B28 TTL环境变量0', pb._claim_ttl() == 0)
    os.environ.pop('ZF_PLAN_CLAIM_TTL', None)
    check('B29 TTL默认1800', pb._claim_ttl() == 1800)
    pb._add_claim(fp, 1800, [5, 6], 'me')
    pb._release_claims(fp, [5], 'me')
    c = pb._load_claims(fp, 1800)
    check('B30 部分出账', len(c) == 1 and c[0]['steps'] == [6])
    pb._release_claims(fp, [6], 'me')
    check('B31 清空整条移除', pb._load_claims(fp, 1800) == [])
    with open(fp + '.claims.json', 'w', encoding='utf-8') as f:
        f.write('NOT_JSON{{')
    check('B32 破损台账降级不抛', pb._load_claims(fp, 1800) == [])
finally:
    shutil.rmtree(td2, ignore_errors=True)

print('==== BRAVO INDEPENDENT PROBE v1: PASS=%d FAIL=%d ====' % (PASS, FAIL))
print('ALL PASS' if FAIL == 0 else 'HAS FAIL')
sys.exit(0 if FAIL == 0 else 1)
