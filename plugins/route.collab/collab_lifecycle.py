# -*- coding: utf-8 -*-
"""
collab_lifecycle - 组生命周期 GC·归档（v33 bravo 2026-11-30 用户令「协助队友继续工作」）

【设计约束：不编辑 collab_channel.py】该文件正被并行窗（协作救援/动态扩缩员）活跃编辑中，
本模块一行都不改它——但会 import 它拿内存注册表真身（cc.teams/cc._lock/cc._save_teams），
保证归档与活服务的内存态一致（纯磁盘镜像方案会被服务下一次 _save_teams 回写复活，废弃）。
后续如需并入通道层，等并行窗收口后另行合并。

【痛点实锤】组注册表里堆积 8 个「冒烟-30人组」等测试残留假组（部分系 v30/v32 hear 风暴
冒烟所留），有 35~76 条 say 往来（零往来幽灵判据 gc_ghost_teams 够不着）、无绑定窗
（v20 死组过滤够不着），只能干等 7 天 TTL。groups 列表被污染 → AGI 种子发现协作现场时误认领。

【归档语义】归档 ≠ 删：组从 cc.teams 注册表移除（groups/status/peek/join 全世界不再看见，
也不再占 state.json），整组数据（含 members/logs）搬进 collab_lifecycle.json 归档文件留痕
（带 archived reason/at 可人工恢复）；transcript.md 档案不动照常可读。

【三类判据（宁漏勿杀）】
  A ttl_expired   组龄 > STATE_TEAM_TTL（与通道层 7 天同值；channel 各处已屏蔽但条目仍占注册表）
  B finished_grace 全员 done/left 终态，且最近活动已过终态宽限 FINISHED_GRACE(24h)
  C stale_working 存在 working 成员，全组无任何活窗绑定、无 standby 值守成员，
                  且最近活动 > STALE_WORKING(2h)——真值守组/活跃组不受影响
  【全局豁免】① 组内有未退场未 done 的 standby 成员 → 整组豁免（standby=常驻值守语义）；
          ② 组内有任一活窗绑定（chat_id 可达，判活 fail-open 宁可误留）→ 整组豁免（v26 同精神：
             窗开着=用户视角组还在）；③ 组内 inj_open>0（有未回应插话义务未清）→ 豁免；
          ④ 组龄 < min_age_sec（默认 600s）不动，防刚建组误杀。
【confirm 点名制】dry_run（默认）只报告；confirm=true 真归档时建议带 team_ids 显式点名，
  未点名则归档全部候选（与 mode=done 的显式点名哲学一致，双保险）。

【接线】tools/minimal/backend/collab.py 的 gc 分支 mode=lifecycle。
"""
import json
import os
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
# 归档文件路径【运行时动态跟随通道层 cc.ARCHIVE_DIR】——测试隔离（ZF_CC_TEST_ARCHIVE_DIR
# env）与生产目录（private/记忆/协作档案）都由通道层统一裁决，本模块不自己推断目录
# （bravo 2026-11-30 实测教训：静态推断写成 server/data/collab_archives，与通道层真身
# private/记忆/协作档案 脱节，留痕文件落错位）。
LIFECYCLE_FP_FALLBACK = os.path.join(
    _HERE, '..', '..', 'private', '记忆', '协作档案', 'collab_lifecycle.json')


def store_fp():
    """归档文件路径：跟随通道层 ARCHIVE_DIR（call 时求值，env 隔离自动生效）。"""
    cc = _cc()
    base = str(getattr(cc, 'ARCHIVE_DIR', '') or '').strip()
    if base:
        return os.path.join(os.path.abspath(base), 'collab_lifecycle.json')
    return os.path.abspath(LIFECYCLE_FP_FALLBACK)

STATE_TEAM_TTL = 7 * 24 * 3600.0   # A 类判据（与通道层 STATE_TEAM_TTL 同值）
FINISHED_GRACE = 24 * 3600.0       # B 类终态宽限
STALE_WORKING = 2 * 3600.0         # C 类假死阈值
MIN_AGE = 600.0                    # 防刚建组误杀


def _cc():
    """延迟 import 通道层（工具层/测试均已把 plugins/route.collab 注入 sys.path）。"""
    import collab_channel as cc
    return cc


def _chat_alive(chat_id):
    """窗判活副本（对齐通道层 _chat_alive 语义：查得到=活，查失败=宁可误留返回 True）。
    不 import 通道层此函数（保持本文件与通道层唯一的耦合点是注册表读写），逻辑同款。"""
    try:
        import sqlite3
        from config import DB_PATH
        conn = sqlite3.connect(DB_PATH, timeout=3)
        try:
            return conn.execute('SELECT 1 FROM sessions WHERE id = ?',
                                (str(chat_id or '').strip(),)).fetchone() is not None
        finally:
            conn.close()
    except Exception:
        return True


def _latest_act(t):
    """组最近活动时间：六类日志 ts 与成员 done_at/joined 取 max，兜底 created。"""
    ts_list = [float(t.get('created') or 0)]
    for key in ('say_log', 'inject_log', 'note_log', 'l1_log', 'done_log', 'ack_log'):
        for e in (t.get(key) or []):
            try:
                ts_list.append(float((e or {}).get('ts', 0)))
            except (TypeError, ValueError):
                continue
    for m in (t.get('members') or {}).values():
        for k in ('done_at', 'joined'):
            try:
                ts_list.append(float((m or {}).get(k) or 0))
            except (TypeError, ValueError):
                continue
    return max(ts_list) if ts_list else 0.0


def _live_cids(t):
    """组内绑过窗且当前判活的 chat_id 列表（判活 fail-open）。"""
    out = []
    for m in (t.get('members') or {}).values():
        cid = str((m or {}).get('chat_id') or '').strip()
        if cid and _chat_alive(cid):
            out.append(cid)
    return out


def _has_active_standby(members):
    return any((not (m or {}).get('left')) and (not (m or {}).get('done_at'))
               and (m or {}).get('status') == 'standby'
               for m in members.values())


def _all_terminal(members):
    return all((m or {}).get('done_at') or (m or {}).get('left')
               for m in members.values())


def _load_store():
    try:
        with open(store_fp(), 'r', encoding='utf-8') as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get('teams'), dict):
            return d
    except (OSError, ValueError):
        pass
    return {'version': 1, 'teams': {}}


def _save_store(store):
    try:
        fp = store_fp()
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        store['saved_at'] = time.time()
        tmp = fp + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(store, f, ensure_ascii=False)
        os.replace(tmp, fp)
        return True
    except (OSError, ValueError, TypeError):
        return False


def gc_lifecycle(dry_run=True, min_age_sec=MIN_AGE, team_ids=None):
    """组生命周期 GC：扫描 cc.teams 注册表，按 A/B/C 三类判据选候选并归档。
    dry_run=True（默认）只报告不动数据；False 真归档（注册表移除+归档文件落盘）。
    team_ids：显式点名白名单（列表），给了则候选/归档都限定在名单内（防误杀双保险）。
    返回 {'ok', 'candidates':[{team_id,reason,age_h,latest_str,members}], 'archived':[tid]}。"""
    cc = _cc()
    cc._require_on()
    now = cc._now()
    if team_ids is not None:
        allow = {str(x or '').strip() for x in team_ids if str(x or '').strip()}
    else:
        allow = None
    candidates = []
    archived = []
    store = None
    with cc._lock:   # RLock 可重入：锁内调 cc._save_teams 安全（audit：同 peek→list_groups 先例）
        for tid, t in list(cc.teams.items()):
            if allow is not None and tid not in allow:
                continue
            ms = t.get('members') or {}
            if not ms:
                continue
            created = float(t.get('created') or 0)
            age = now - created
            if age < min_age_sec:
                continue  # 防刚建组误杀
            # 全局豁免：standby 值守 / 活窗在场 / 未清插话义务
            if _has_active_standby(ms):
                continue
            if _live_cids(t):
                continue
            if any(not e.get('answered') for e in (t.get('inject_log') or [])):
                continue
            latest = _latest_act(t)
            reason = None
            if age > cc.STATE_TEAM_TTL:
                reason = 'ttl_expired'
            elif _all_terminal(ms):
                if now - latest > FINISHED_GRACE:
                    reason = 'finished_grace'
            else:
                if now - latest > STALE_WORKING:
                    reason = 'stale_working'
            if not reason:
                continue
            candidates.append({
                'team_id': tid,
                'reason': reason,
                'age_h': round(age / 3600.0, 1),
                'latest_str': cc._ts_str(latest),
                'members': {cn: {'status': m.get('status'), 'done': bool(m.get('done_at')),
                                 'left': bool(m.get('left'))} for cn, m in ms.items()},
            })
        if not dry_run and candidates:
            store = _load_store()
            for c in candidates:
                tid = c['team_id']
                t = cc.teams.pop(tid, None)
                if t is None:
                    continue
                t['_archived'] = {'reason': c['reason'], 'at': now,
                                  'by': 'lifecycle_gc', 'latest_str': c['latest_str']}
                store['teams'][tid] = t
                archived.append(tid)
                cc._archive(tid, 'gc', 'system',
                            '【生命周期归档】%s（组龄%.1fh，末次活动%s）组移出注册表，'
                            '数据转入 collab_lifecycle.json；transcript 档案保留可查'
                            % (c['reason'], c['age_h'], c['latest_str']))
            if archived:
                cc._save_teams()   # 注册表瘦身落盘（锁内：RLock 重入安全）
                _save_store(store)  # 归档文件落盘（失败仅丢留痕副本，组已在注册表移除）
    return {'ok': True, 'candidates': candidates, 'archived': archived,
            'tip': ('dry_run 报告 %d 个生命周期候选（未动数据）；确认后 confirm=true 重发'
                    '（建议带 team_ids 点名）' % len(candidates)) if dry_run
            else '已归档 %d 组：注册表移除+collab_lifecycle.json 留痕+transcript 保留' % len(archived)}

# 【生产 runbook·bravo 2026-11-30 教训】
# ① Python 侧改动（本模块+工具层接线）需服务重启后生效；confirm 必须在服务进程内执行
#    （重启后经 collab 工具 action=gc mode=lifecycle，或服务停止时跑 CLI 脚本）。
# ② 严禁经 /api/plugin/collab/dispatch 调 GC——dispatch 是消息分发端点不是工具执行器，
#    bravo 实测误用会按兜底逻辑误创组（垃圾组 collab_1796023671823_c46a 即此产物，
#    待重启后用 gc mode=ghost 或 lifecycle 清理）。
# ③ 脚本进程直接 confirm（不重启不经服务）= 只改自己进程内存+盘，活服务内存仍是旧
#    注册表，下次 _save_teams 会把已归档组写回复活（实测复现：3 个 v22 测试组曾复活），
#    故「脚本归档后必须服务重启才落定」或干脆等重启后走 collab 工具在进程内归档。
