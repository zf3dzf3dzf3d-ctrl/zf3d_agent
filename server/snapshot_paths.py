# -*- coding: utf-8 -*-
"""
snapshot_paths.py - 快照路径单一真源（L2 写读路径断层根治，alpha 2026-12-06）
组 collab_1796559674967_0c6e（第 2 组·快照与崩溃续命·P0）

【痛点】写侧两目录（private/agent_steps/snapshots 主写 + server/data/_budget_snapshots
persist=0 旧路）与读侧 loop_resume.py 硬编码第三处（server/engines/common/_budget_snapshots）
三集合零交集——生产循环落的快照看门狗永远扫不到，崩溃续命链路断头。

【方案】全部目录/前缀常量收敛本模块，写读两侧同源 import；历史目录由
loop_resume.migrate_legacy_snapshots() 启动时一次性合并入 canonical。
"""
import glob
import itertools
import os
import time

SERVER_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SERVER_DIR)

# 文件名唯一性序列号（进程内自增，配合毫秒时间戳彻底防同毫秒撞名）
_NAME_SEQ = itertools.count()

# ===== canonical 目录（唯一写点 = 首选读点，跨重启持久区）=====
SNAPSHOT_DIR = os.path.join(PROJECT_ROOT, 'private', 'agent_steps', 'snapshots')

# ===== 历史/兼容目录（只读合并，写侧不再落）=====
LEGACY_DIRS = (
    os.path.join(PROJECT_ROOT, 'server', 'data', '_budget_snapshots'),
    os.path.join(SERVER_DIR, 'engines', 'common', '_budget_snapshots'),
)

# ===== 读侧扫描根集合（canonical 优先 + 历史目录兜底）=====
SNAPSHOT_DIRS_ALL = (SNAPSHOT_DIR,) + LEGACY_DIRS

# ===== kind 前缀统一口径（budget=超预算收口 / extension=续命 / checkpoint=周期 / stop=停止）=====
SNAPSHOT_PREFIXES = ('budget_', 'stop_', 'extension_', 'checkpoint_')


def ensure_dir():
    os.makedirs(SNAPSHOT_DIR, exist_ok=True)
    return SNAPSHOT_DIR


def new_snapshot_path(kind, engine_id, ts_str=None):
    ensure_dir()
    # 【2026-12-06 修】毫秒精度+进程内序列号：秒级时间戳同秒多轮会撞名互相覆盖；
    # 毫秒+序列双保险后，同进程内任意两次调用必不重名（互审建议采纳：彻底封死理论撞名面）
    ts = ts_str or ('%s_%03d%05d' % (time.strftime('%Y%m%d_%H%M%S'),
                                     int(time.time() * 1000) % 1000,
                                     next(_NAME_SEQ) % 100000))
    return os.path.join(SNAPSHOT_DIR, '%s_%s_%s.json' % (kind, engine_id or 'agent', ts))


def iter_snapshot_files(cap=500):
    """全目录×全 kind 前缀枚举快照（新→旧）。返回绝对路径列表（含 .json 主体文件）。"""
    out = []
    seen = set()
    for d in SNAPSHOT_DIRS_ALL:
        if not os.path.isdir(d):
            continue
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for fn in names:
            if not fn.endswith('.json') or not fn.startswith(SNAPSHOT_PREFIXES):
                continue
            fp = os.path.normpath(os.path.join(d, fn))
            if fp in seen:
                continue
            seen.add(fp)
            try:
                out.append((os.path.getmtime(fp), fp))
            except OSError:
                continue
    out.sort(reverse=True)
    return [fp for _mt, fp in out[:max(1, int(cap))]]


def find_snapshot_file(name_or_prefix):
    """按文件名/去扩展名/纯前缀在三目录中找最新匹配，返回绝对路径或 None。"""
    cand = os.path.normpath(name_or_prefix)
    if os.path.isfile(cand):
        return cand
    base = name_or_prefix
    for suf in ('.json.claimed', '.json.done', '.json'):
        if base.endswith(suf):
            base = base[:-len(suf)]
            break
    hits = []
    # 无 kind 前缀的名字自动补齐四种前缀搜索（engX_123 → budget_engX_123 等）
    bases = [base]
    for pre in SNAPSHOT_PREFIXES:
        bases.append(pre + base)
    seen_bases = set()
    for b in bases:
        if b in seen_bases:
            continue
        seen_bases.add(b)
        for d in SNAPSHOT_DIRS_ALL:
            c = os.path.join(d, b + '.json')
            if os.path.isfile(c):
                hits.append(c)
                continue
            try:
                hits.extend(glob.glob(os.path.join(d, b + '*.json')))
            except Exception:
                pass
    hits = sorted(set(os.path.normpath(h) for h in hits),
                  key=lambda h: (os.path.getmtime(h) if os.path.exists(h) else 0), reverse=True)
    return hits[0] if hits else None


def is_stale(path, min_age_s):
    """mtime 距今超过 min_age_s 视为 stale（防与活循环双跑的判活依据）。"""
    try:
        return (time.time() - os.path.getmtime(path)) >= float(min_age_s)
    except (OSError, TypeError, ValueError):
        return False


def migrate_legacy_snapshots():
    """历史双目录一次性合并入 canonical（L2 收敛，alpha 2026-12-06）。

    把 LEGACY_DIRS（server/data/_budget_snapshots、server/engines/common/_budget_snapshots）
    中的快照主体文件移动到 SNAPSHOT_DIR。同名冲突时保留 mtime 较新的一份（旧份改名 .migrated）。
    只动 .json 主体；.claimed/.done 附属状态文件一并随迁（保持状态语义）。
    返回 {moved, skipped, errors}。
    """
    ensure_dir()
    moved = 0
    skipped = 0
    errors = []
    for src_dir in LEGACY_DIRS:
        if not os.path.isdir(src_dir):
            continue
        try:
            names = sorted(os.listdir(src_dir))
        except OSError as e:
            errors.append('listdir %s: %r' % (src_dir, e))
            continue
        for fn in names:
            if not (fn.endswith('.json') or '.json.' in fn):
                continue
            src = os.path.join(src_dir, fn)
            dst = os.path.join(SNAPSHOT_DIR, fn)
            try:
                if os.path.exists(dst):
                    # 同名冲突：保留较新的一份，旧份加 .migrated 后缀留档
                    if os.path.getmtime(src) > os.path.getmtime(dst):
                        os.replace(dst, dst + '.migrated')
                        os.replace(src, dst)
                        moved += 1
                    else:
                        os.replace(src, src + '.migrated')
                        skipped += 1
                else:
                    os.replace(src, dst)
                    moved += 1
            except OSError as e:
                errors.append('%s: %r' % (fn, e))
    return {'moved': moved, 'skipped': skipped, 'errors': errors}
