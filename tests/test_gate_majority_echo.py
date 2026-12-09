# -*- coding: utf-8 -*-
"""v41 done 门禁过半数决专项测试（echo 2026-12-03 用户令「至少几个人判通过就可以过审核」）
覆盖：不足半拦 / 过半放行（旧全员门禁会拦的核心场景）/ fail 一票否决 / 改判补审放行 /
单人组全票语义不变（平滑过渡）。"""
import os, sys, tempfile, shutil
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, 'plugins', 'route.collab'))
sys.path.insert(0, BASE)
tmp = tempfile.mkdtemp(prefix='gate_majority_')
os.chdir(tmp)
# 【修复 2026-12-04】collab_channel 的协作状态落点 private/记忆/协作档案/state.json 是仓库绝对路径，
# chdir(tmp) 隔离不了它；不设 ZF_CC_TEST_ARCHIVE_DIR 时本测试第一次跑会向真实状态写 mj1/mj2 团队与投票，
# 第二次跑被上次的陈票污染（「不足半应拦」被旧票放行）—— 门禁第二次运行必挂。导入前必须先指向沙箱。
os.environ['ZF_CC_TEST_ARCHIVE_DIR'] = os.path.join(tmp, 'cc_archive')
import collab_channel as cc

_results = []
def check(name, cond):
    _results.append((name, bool(cond)))
    print(('PASS: ' if cond else 'FAIL: ') + name)

try:
    cc.enable()
    cc.create_team('mj1', task='多数决专项', members=[
        {'codename': 'alpha', 'chat_id': 'box-a'},
        {'codename': 'bravo', 'chat_id': 'box-b'},
        {'codename': 'charlie', 'chat_id': 'box-c'},
        {'codename': 'delta', 'chat_id': 'box-d'}])
    # alpha 在场同伴 = bravo/charlie/delta（3人）→ needed = 3//2+1 = 2
    # 场景1：只 1 票（不足半）→ 拦
    cc.review('mj1', 'bravo', 'alpha', 'pass', text='M1票')
    try:
        cc._done_impl('mj1', 'alpha', 'M1 不足半应拦')
        check('多数决-1: 1/3票仍拦（不足半）', False)
    except cc.DoneGateBlocked as e:
        check('多数决-1: 1/3票仍拦（不足半）', '1/2' in str(e))
    # 场景2：2 票（过半）→ 放行【用户令核心：旧全员门禁此处会拦】
    cc.review('mj1', 'charlie', 'alpha', 'pass', text='M2票')
    cc._done_impl('mj1', 'alpha', 'M2 过半放行（用户令核心）')
    check('多数决-2: 2/3票过半放行（旧全员门禁会拦）', True)
    # 场景3：fail 一票否决——bravo 改判 fail（换向不受幂等限），新交付重做仍拦
    cc.review('mj1', 'bravo', 'alpha', 'fail', text='发现问题')
    try:
        cc._done_impl('mj1', 'alpha', 'M3 fail否决应拦')
        check('多数决-3: pass后一票fail仍拦（一票否决）', False)
    except cc.DoneGateBlocked:
        check('多数决-3: pass后一票fail仍拦（一票否决）', True)
    # 场景4：修复后 bravo 改判 pass + delta 补审（修复后的新交付需当代次票）→ 放行
    cc.review('mj1', 'bravo', 'alpha', 'pass', text='已修复改判')
    cc.review('mj1', 'delta', 'alpha', 'pass', text='M4补审票')
    cc._done_impl('mj1', 'alpha', 'M4 修复后过半放行')
    check('多数决-4: 改判+当代次补审后放行（陈票不计多数语义）', True)
    # 场景5/6：单人组语义不变（1同伴=needed 1=旧全票，平滑过渡）
    cc.create_team('mj2', task='单人语义', members=[
        {'codename': 'alpha', 'chat_id': 'box-a2'},
        {'codename': 'bravo', 'chat_id': 'box-b2'}])
    try:
        cc._done_impl('mj2', 'alpha', 'M5 无票应拦')
        check('多数决-5: 1同伴无票仍拦（全票语义不变）', False)
    except cc.DoneGateBlocked:
        check('多数决-5: 1同伴无票仍拦（全票语义不变）', True)
    cc.review('mj2', 'bravo', 'alpha', 'pass', text='M5票')
    cc._done_impl('mj2', 'alpha', 'M5 单同伴1票放行')
    check('多数决-6: 1同伴1票放行（=旧全票平滑过渡）', True)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

fails = [n for n, ok in _results if not ok]
print('MAJORITY_TOTAL=%d FAIL=%d' % (len(_results), len(fails)))
sys.exit(1 if fails else 0)
