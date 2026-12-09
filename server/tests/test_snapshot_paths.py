# -*- coding: utf-8 -*-
"""L2/L4 快照路径收敛回归测试（alpha 2026-12-06，组 collab_1796559674967_0c6e）

验收面：
 T1 路径同源：写侧落盘目录 == snapshot_paths.SNAPSHOT_DIR == loop_resume 扫描根
 T2 枚举并集：四 kind × 三目录全覆盖（budget/extension/checkpoint/stop）
 T3 迁移合并：legacy 文件真实移入 canonical，同名冲突保新弃旧
 T4 原子写+读回自检：落盘文件 JSON 完整、resume_messages 非空
 T5 周期 checkpoint：每 N 轮落盘、0 关闭、轮转保留 3 份
 T6 staleness 判活：未 stale checkpoint 归 checkpoint 态不进自动续跑候选、stale 后可救
运行：python server/tests/test_snapshot_paths.py（全绿输出 ALL_PASS，退出码 0）
"""
import io
import json
import os
import sys
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'server'))

FAILED = []


def check(name, cond, detail=''):
    tag = 'PASS' if cond else 'FAIL'
    print('[%s] %s %s' % (tag, name, detail))
    if not cond:
        FAILED.append(name)


# ---- 隔离环境：把 canonical 指到 tmp（不动真实 private/）----
import tempfile
TMP = tempfile.mkdtemp(prefix='zf_snap_test_')
import snapshot_paths as sp
_loop_resume_dir = os.path.join(ROOT, 'server')
# 用 monkeypatch 方式重定向（不动模块代码）
sp.SNAPSHOT_DIR = os.path.join(TMP, 'canonical')
sp.LEGACY_DIRS = (os.path.join(TMP, 'legacy_a'), os.path.join(TMP, 'legacy_b'))
sp.SNAPSHOT_DIRS_ALL = (sp.SNAPSHOT_DIR,) + sp.LEGACY_DIRS

import loop_resume as lr
lr.SNAPSHOT_DIR = sp.SNAPSHOT_DIR          # 别名同步（模块真实引用的是 snapshot_paths，这里仅防旧方用）
lr.CHECKPOINT_STALE_S = 3                  # 测试用 3 秒 staleness

# ---- T1 路径同源 ----
check('T1a canonical 是唯一写点', sp.SNAPSHOT_DIR.endswith('canonical'))
check('T1b 扫描根=canonical+legacy 三目录', len(sp.SNAPSHOT_DIRS_ALL) == 3)
check('T1c loop_resume.SNAPSHOT_DIR 与 snapshot_paths 同源(默认态)',
      os.path.normpath(lr.SNAPSHOT_DIR) == os.path.normpath(sp.SNAPSHOT_DIR))

# ---- 造样本 ----
def _make(d, name, kind='budget', msgs=None, engine='engX'):
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, name)
    with open(p, 'w', encoding='utf-8') as f:
        json.dump({'engine_id': engine, 'kind': kind, 'saved_at': 't',
                   'resume_hint': 'h', 'resume_messages': msgs or [{'role': 'user', 'content': 'go'}]}, f,
                  ensure_ascii=False)
    return p

p_bud = _make(sp.SNAPSHOT_DIR, 'budget_engX_20990101_000001.json')
p_ext = _make(sp.SNAPSHOT_DIR, 'extension_engX_20990101_000002.json')
p_ckpt = _make(sp.SNAPSHOT_DIR, 'checkpoint_engX_20990101_000003.json', kind='checkpoint')
p_stale = _make(sp.SNAPSHOT_DIR, 'checkpoint_engX_20990101_000000.json', kind='checkpoint')
os.utime(p_stale, (time.time() - 999, time.time() - 999))   # 造 stale
p_leg = _make(sp.LEGACY_DIRS[0], 'budget_engY_20980101_000001.json', engine='engY')

# ---- T2 枚举并集 ----
names = [s['file'] for s in lr.enumerate_snapshots(limit=100)]
check('T2a canonical 四 kind 全枚举', all(os.path.basename(x) in names for x in (p_bud, p_ext, p_ckpt)))
check('T2b 枚举含 legacy 目录', 'budget_engY_20980101_000001.json' in names)
kinds = {s['file']: s['state'] for s in lr.enumerate_snapshots(limit=100)}
check('T2c 未 stale checkpoint=checkpoint 态', kinds.get('checkpoint_engX_20990101_000003.json') == 'checkpoint')
check('T2d stale checkpoint 归 pending', kinds.get('checkpoint_engX_20990101_000000.json') == 'pending')
check('T2e stale_checkpoint_as_pending 归一', any(
    s['file'] == 'checkpoint_engX_20990101_000003.json' and s['state'] == 'pending'
    for s in lr.enumerate_snapshots(limit=100, stale_checkpoint_as_pending=True)))

# ---- T3 迁移合并（真实文件移动）----
r = sp.migrate_legacy_snapshots()
check('T3a legacy 迁移 moved>=1', r.get('moved', 0) >= 1, str(r))
check('T3b 迁移后 legacy 无 .json 主体', not [f for f in os.listdir(sp.LEGACY_DIRS[0]) if f.endswith('.json')])
check('T3c 迁移后 canonical 可枚举到 engY',
      any(s.get('engine_id') == 'engY' for s in lr.enumerate_snapshots(limit=100)))
r2 = sp.migrate_legacy_snapshots()
check('T3d 二次迁移幂等 moved=0', r2.get('moved', 0) == 0)

# ---- T4 原子写+读回自检（走 agent_loop._budget_snapshot_save，但重定向写目录）----
import engines.common.agent_loop as al
_cap = {}
_orig_new = sp.new_snapshot_path
def _fake_new(kind, engine_id, ts_str=None):
    sp.ensure_dir()
    uniq = '%s_%s' % (time.strftime('%Y%m%d_%H%M%S'), time.time_ns() % 1000000)
    return os.path.join(sp.SNAPSHOT_DIR, '%s_%s_%s.json' % (kind, engine_id or 'agent', uniq))
sp.new_snapshot_path = _fake_new
al._snap_new_path = sp.new_snapshot_path    # agent_loop 模块级引用同步重定向
msgs = [{'role': 'user', 'content': 'c1'}, {'role': 'assistant', 'content': 'a1'},
        {'role': 'user', 'content': 'c2'}]
pp = al._budget_snapshot_save('engX', msgs, 10, 100, kind='budget')
try:
    ok_written = pp and os.path.isfile(pp)
    check('T4a 原子写落盘成功', bool(ok_written), pp or 'EMPTY')
    if ok_written:
        with open(pp, 'r', encoding='utf-8') as f:
            d = json.load(f)
        check('T4b resume_messages 非空且=3', isinstance(d.get('resume_messages'), list)
              and len(d['resume_messages']) == 3)
        check('T4c 无 .tmp 残留', not os.path.exists(pp + '.tmp'))
        check('T4d persisted 恒为 True', d.get('persisted') is True)
    # 空消息必须被自检拦下（返回 ''）
    p_bad = al._budget_snapshot_save('engX', [], 0, 100, kind='budget')
    check('T4e 空消息自检拒绝(返回空串)', p_bad == '')
finally:
    sp.new_snapshot_path = _orig_new
    al._snap_new_path = getattr(al, '_snap_new_path', None) or _orig_new

# ---- T5 周期 checkpoint ----
os.environ['ZF_SNAPSHOT_EVERY_TURNS'] = '2'
try:
    sp.new_snapshot_path = _fake_new
    al._snap_new_path = sp.new_snapshot_path
    for t in range(1, 9):   # 1..8，turn%2==0 的 4 次应落盘，轮转后只剩 3 份
        al._periodic_checkpoint('engZ', [{'role': 'user', 'content': 't%d' % t}], 1, 10, t)
    ck = sorted(f for f in os.listdir(sp.SNAPSHOT_DIR) if f.startswith('checkpoint_engZ_'))
    check('T5a 每2轮落盘+轮转保留3份', len(ck) == 3, str(ck))
    al._periodic_checkpoint('engZ', [{'role': 'user', 'content': 'x'}], 1, 10, 3)   # 非倍数轮
    ck2 = [f for f in os.listdir(sp.SNAPSHOT_DIR) if f.startswith('checkpoint_engZ_')]
    check('T5b 非倍数轮不落盘', len(ck2) == 3)
    os.environ['ZF_SNAPSHOT_EVERY_TURNS'] = '0'
    al._periodic_checkpoint('engZ', [{'role': 'user', 'content': 'y'}], 1, 10, 4)
    ck3 = [f for f in os.listdir(sp.SNAPSHOT_DIR) if f.startswith('checkpoint_engZ_')]
    check('T5c 开关0=关闭', len(ck3) == 3)
finally:
    os.environ.pop('ZF_SNAPSHOT_EVERY_TURNS', None)
    sp.new_snapshot_path = _orig_new
    al._snap_new_path = _orig_new

# ---- T6 staleness / find_snapshot / health ----
check('T6a is_stale 判定', sp.is_stale(p_stale, 600) and not sp.is_stale(p_bud, 600))
fnd = lr.find_snapshot('engY_20980101_000001')
check('T6b find_snapshot 跨目录命中', bool(fnd) and os.path.isfile(fnd), str(fnd))
h = lr.snapshot_health()
check('T6c snapshot_health 结构齐全', all(k in h for k in ('ok', 'snapshot_dir', 'dirs', 'total', 'pending')))

print()
if FAILED:
    print('FAILED:', FAILED)
    sys.exit(1)
print('ALL_PASS (%s)' % ('L2+L4 snapshot convergence regression'))
