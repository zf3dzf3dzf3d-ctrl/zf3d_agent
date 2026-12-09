#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
closure_gate.py - 收口质量闸（原创机制，2026-11-28）

【与 hermes-agent turn_stop_gates 的区别（为什么这是原创而不是搬运）】
hermes：4 道停止闸门（LSP迟到/verify-on-stop/pre_verify钩子/kanban守卫），
把候选答案转成 nudge 继续干——纯后台黑盒，闸门拦了什么外部不可见，且对所有
任务一视同仁（闲聊也要过闸）。

本闸门的三点超越：
1. 分档设闸：按任务体量分 0/1/2 档——闲聊(0档)直通零开销；普通任务(1档)
   任意 1 类证据即可过；长任务(2档)需 ≥2 类且含硬证据（实跑命令/实写文件）。
   省掉 hermes「人人过 4 道闸」的 token 浪费。
2. 证据机器可验证：不二次问模型"你做完了吗"，而是从本 run 的事件流
   （tool_result 成功记录）与最终文本（文件路径+行号/退出码/git提交号样式）
   抽取可机器验证的信号——造假比说实话难。
3. 闸门自身被审计：每次拦截/放行落账 jsonl 可复盘（hermes 黑盒无此物），
   且「一次 nudge 二次放行」防打转——闸门永不无限打回，候选答案保留兜底。

【纪律】异常全部吞掉：闸门故障 = 闸门常开，绝不影响主循环（降级安全）。
"""

import json
import os
import re
import time

_MAX_NUDGES = 1          # 最多打回 1 次，第 2 次放行（防 token 打水漂）
# 【fix2#122 2026-12-04】台账迁出记忆库目录（原 private/记忆/ 与记忆库混放、被 git 快照
# 收录放大仓库），改落 server/logs/ 运行时区；沿用统一有界追加（2MB 轮转）。
_LEDGER = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       'logs', 'closure_gate_ledger.jsonl')

# ---------------- 信号抽取 ----------------

def _scan_events(run):
    """从 run 事件流统计工具轨迹信号。"""
    tool_ok = 0        # 成功工具调用数
    tool_names = set() # 出现过的工具名（依赖 loop_s emit tool_result 带 tool 键）
    hard_file = False  # 实写/实改过文件
    hard_exec = False  # 实跑过命令且成功
    warned = False     # 循环检测警告过（说明干了很多轮活）
    for ev in run.get('events') or []:
        k, d = ev.get('kind'), ev.get('data') or {}
        if k == 'tool_result' and d.get('ok'):
            tool_ok += 1
            name = str(d.get('tool') or '')
            if name:
                tool_names.add(name)
                if name in ('write_file', 'replace_text', 'move_file'):
                    hard_file = True
                elif name in ('run_code',):
                    hard_exec = True
        elif k == 'loop_warning':
            warned = True
    return {'tool_ok': tool_ok, 'tools': tool_names,
            'hard_file': hard_file, 'hard_exec': hard_exec, 'warned': warned}

_PAT_LINES = re.compile(r'(L\d{1,5}\s*[-–~]\s*L?\d{1,5})|(第\s*\d+\s*行)|(:(\d{2,5})\D)|(\d{1,5}\s*[-–~]\s*\d{1,5}\s*行)')
_PAT_GIT = re.compile(r'(git\s+[0-9a-fA-F]{7,12})|((提交|commit)\s+[0-9a-fA-F]{7,12})')
_PAT_EXIT = re.compile(r'(退出码\s*\d+)|(exit[_ ]?code[:= ]*\d+)|(rc\s*=\s*\d+)', re.IGNORECASE)  # 2026-11-29 深测修复：删「✅|成功|通过」裸词分支——任何客套话都命中导致弱证据失真，只认结构化退出码表述

def _text_signals(final_text):
    """最终文本里的证据样式（弱证据：说明 AI 至少引用了可核查坐标）。"""
    t = final_text or ''
    return {'cited_lines': bool(_PAT_LINES.search(t)),
            'cited_git': bool(_PAT_GIT.search(t)),
            'cited_exit': bool(_PAT_EXIT.search(t))}

# ---------------- 分档 ----------------

def _level(run, turns):
    """0=闲聊直通；1=普通任务；2=长任务（多轮/干过重活/被警告过）。"""
    try:
        n_reply = sum(1 for ev in run.get('events') or [] if ev.get('kind') == 'model_reply')
        sig = _scan_events(run)
        if turns >= 8 or n_reply >= 8 or sig['warned'] or sig['hard_file'] or sig['hard_exec']:
            return 2
        if n_reply >= 2:
            return 1
    except Exception:
        pass
    return 0

# ---------------- 核心判定 ----------------

def check(run, final_text, turns=0):
    """终局点调用。返回 (pass: bool, nudge: str|None)。pass=True 时 nudge=None。"""
    try:
        lv = _level(run, turns)
        if lv <= 0:
            return True, None
        ev_sig = _scan_events(run)
        tx_sig = _text_signals(final_text)
        hard = ev_sig['hard_file'] or ev_sig['hard_exec']
        weak = (tx_sig['cited_lines'] or tx_sig['cited_git'] or tx_sig['cited_exit'])
        if lv == 1:
            ok = ev_sig['tool_ok'] >= 1 or weak
        else:  # lv 2：≥2 类证据，且含硬证据（实跑/实写）；纯口头引用不够
            kinds = sum([hard, weak, ev_sig['tool_ok'] >= 3])
            ok = hard and kinds >= 2
        if ok:
            _ledger(run, lv, 'pass', final_text)
            return True, None
        if int(run.get('gate_nudges') or 0) >= _MAX_NUDGES:
            _ledger(run, lv, 'pass_after_nudge', final_text)
            return True, None   # 二次放行：闸门永不无限打回
        _ledger(run, lv, 'blocked', final_text)
        return False, _nudge(lv, ev_sig, tx_sig)
    except Exception:
        return True, None       # 闸门故障 = 常开（降级安全，绝不卡死主循环）

def _nudge(lv, ev_sig, tx_sig):
    miss = []
    if not ev_sig['hard_exec']:
        miss.append('实际运行验证（跑测试/跑脚本并给出退出码）')
    if not ev_sig['hard_file']:
        miss.append('实际落盘产物（写了哪个文件、改了哪几行）')
    if not (tx_sig['cited_lines'] or tx_sig['cited_git'] or tx_sig['cited_exit']):
        miss.append('可核查坐标（文件路径+行号 / git 提交号 / 命令退出码）')
    head = ('【收口质量闸·%s档】候选答案已保留，暂不终局：本任务收口还缺机器可验证证据：'
            % ('长任务' if lv >= 2 else '普通'))
    tail = ('补齐任意一项后重新收口即可通过（这是第 1 次也是唯一一次打回，下次自动放行，'
            '请勿空转）；若确实无法提供（如纯讨论类），请在回复中如实说明局限。缺失项：'
            + '；'.join(miss[:2]))
    return head + tail

# ---------------- 落账（闸门自身被审计） ----------------

def _ledger(run, lv, action, final_text):
    try:
        from log_rotate import append_capped  # 【fix2#122】有界追加（2MB 轮转保尾 512KB）
        row = {'ts': time.time(), 'run_id': run.get('run_id'), 'level': lv,
               'action': action, 'result_head': str(final_text or '')[:100]}
        append_capped(_LEDGER, json.dumps(row, ensure_ascii=False) + '\n')
    except Exception:
        pass  # 落账失败不影响闸门判定
