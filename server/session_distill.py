# -*- coding: utf-8 -*-
"""
session_distill.py - 会话记忆自动沉淀管道（P0#3，2026-12-05 alpha，组 collab_1796465452768_a684）
ZF_SESS_DISTILL 开关（默认开，置 0/false/off 关闭回退现状）。

对标：LangGraph Store（跨会话知识库，put/search 语义）+ Anthropic note-taking 手法
（会话外置笔记，跨会话可复用）。

设计：
- 终局钩子：run_loop_s 两处 done 终局（文本终局 / task_complete 终局）调用 distill_run(run)，
  从 run['events'] 蒸馏会话轨迹 → 落两张东西：
  1) 知识卡：private/记忆/会话沉淀/<YYYY-MM>/<run_id>_<HHMMSS>.md（人可读，project_record 同源目录）
  2) 台账：server/logs/session_distill.jsonl（机器可检索索引，有界追加 2MB 轮转）
- 蒸馏内容：终态/轮次/工具调用统计(名称+成功失败计数)/资源指纹清单/警告与错误事件/收口结论摘要
- 降级纪律：任何异常静默吞掉，绝不影响主循环终局（与 closure_gate 同款）。
- 检索接口：search_recent(n) 返回台账尾部 n 条（P2 FactCard 共享的基座，本期只落库）。
"""
import os
import sys
import json
import time
import threading

_TAUDIT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       'logs', 'session_distill.jsonl')
_TAUDIT_MAX = 2 * 1024 * 1024          # 2MB 轮转，与 closure_gate/restart_ledger 同模式
_KB_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                        '..', 'private', '记忆', '会话沉淀'))
_LOCK = threading.Lock()

# 供知识卡统计的纯读工具名不做白名单——全部工具一视同仁计数，蒸馏是只读动作


def _enabled():
    v = os.environ.get('ZF_SESS_DISTILL', '1').strip().lower()
    return v not in ('0', 'false', 'no', 'off')


def _append_capped(path, line):
    """有界追加：超 2MB 轮转 .old（与 restart_ledger 同模式，只增不改语义保留）。"""
    try:
        if os.path.exists(path) and os.path.getsize(path) > _TAUDIT_MAX:
            old = path + '.old'
            if os.path.exists(old):
                try:
                    os.remove(old)
                except Exception as _e:
                    # 【except治理 2026-12-06 alpha】原 pass——.old 删除失败（盘满/占用）留痕后继续，
                    # Windows os.replace 对已存在目标仍可覆盖。
                    try:
                        sys.stderr.write('[session_distill] .old remove failed: %r\n' % (_e,))
                    except Exception as _e2:
                        _ = _e2  # stderr 不可用极端场景的最终兜底
            os.replace(path, old)
        with open(path, 'a', encoding='utf-8') as f:
            f.write(line)
    except Exception as _e:
        # 【except治理 2026-12-06 alpha】原 pass 静默吞——蒸馏台账写失败=知识卡产物静默丢失。
        # 台账属诊断旁路不阻断主流程，但必须 stderr 留痕（避免递归蒸馏），然后吞并继续。
        try:
            sys.stderr.write('[session_distill] audit append failed: %r\n' % (_e,))
        except Exception as _e2:
            _ = _e2  # stderr 不可用极端场景的最终兜底（外层已尽力留痕）


def _summarize_events(run):
    """从 run['events'] 蒸馏：工具统计/警告/错误。只读，零副作用。"""
    tools = {}          # name -> {'ok': n, 'fail': n}
    warns = []          # 最近 10 条 warning/error 事件摘要
    n_turn = 0
    for ev in (run.get('events') or []):
        k = ev.get('kind') or ''
        d = ev.get('data') or {}
        if k == 'turn_start':
            n_turn += 1
        elif k == 'tool_result':
            name = d.get('tool') or 'unknown'
            slot = tools.setdefault(name, {'ok': 0, 'fail': 0})
            slot['ok' if d.get('ok') else 'fail'] += 1
        elif k in ('loop_warning', 'gate_blocked', 'tool_result_truncated'):
            warns.append({'t': k, 'turn': d.get('turn'), 'why': d.get('why') or d.get('level'),
                          'res': (d.get('resource') or '')[:60]})
        elif k == 'error':
            warns.append({'t': 'error', 'why': str(d.get('err'))[:120]})
    del warns[:-10]
    return n_turn, tools, warns


def distill_run(run, final_text=None):
    """终局蒸馏主入口。run=loop_s run dict；final_text 缺省取 run['result']。
    产出知识卡 + 台账行；全程吞异常（降级安全）。返回落盘路径或 None。"""
    if not _enabled() or not isinstance(run, dict):
        return None
    try:
        run_id = str(run.get('run_id') or ('r_%d' % int(time.time())))
        state = str(run.get('state') or 'unknown')
        result = final_text if final_text is not None else (run.get('result') or '')
        n_turn, tools, warns = _summarize_events(run)
        ts = time.time()
        now = time.localtime(ts)
        month_dir = os.path.join(_KB_ROOT, time.strftime('%Y-%m', now))
        os.makedirs(month_dir, exist_ok=True)
        fname = '%s_%s.md' % (run_id, time.strftime('%H%M%S', now))
        fpath = os.path.join(month_dir, fname)

        tool_lines = '\n'.join(
            '- %s：成功 %d / 失败 %d' % (n, v.get('ok', 0), v.get('fail', 0))
            for n, v in sorted(tools.items(), key=lambda kv: -(kv[1].get('ok', 0) + kv[1].get('fail', 0)))
        ) or '-（无工具调用）'
        warn_lines = '\n'.join(
            '- [%s] turn=%s %s%s' % (w['t'], w.get('turn'), w.get('why') or '',
                                     (' 资源:' + w['res']) if w.get('res') else '')
            for w in warns) or '-（无警告/错误）'
        res_lines = '\n'.join('- ' + r[:80] for r in (run.get('res_sigs') or [])[-16:]) or '-（无资源指纹）'
        card = '''# 会话沉淀卡 · %s

> 由 ZF_SESS_DISTILL 管道自动生成（对标 LangGraph Store put）· %s
- 终态：**%s** · 轮次：%d · 收口结论摘要：%s

## 工具调用统计
%s

## 操作过的资源（尾部16个指纹）
%s

## 警告与错误事件
%s
''' % (run_id, time.strftime('%Y-%m-%d %H:%M:%S', now), state, n_turn,
       (str(result)[:200].replace('\n', ' ') or '（无）'),
       tool_lines, res_lines, warn_lines)
        with open(fpath, 'w', encoding='utf-8') as f:
            f.write(card)

        idx = {'ts': round(ts, 3), 'run_id': run_id, 'state': state, 'turns': n_turn,
               'tools': tools, 'n_warn': len(warns),
               'result_head': str(result)[:100], 'card': os.path.relpath(fpath, os.path.dirname(_TAUDIT))}
        with _LOCK:
            _append_capped(_TAUDIT, json.dumps(idx, ensure_ascii=False) + '\n')
        # 【P2 FactCard 共享 ZF_FACT_SHARE】收口结论蒸馏成跨会话事实卡（接缝约定#2 桥接）
        try:
            from fact_share import write as _fsw
            _fsw([('结论|' + str(result)[:300]), ('工具|' + ','.join(sorted(tools))[:200])
                  if tools else None, ('警告数|%d' % len(warns))],
                 session=str(run.get('session_id') or '')[:60], run_id=run_id)
        except Exception:
            pass
        return fpath
    except Exception:
        return None


def search_recent(n=20):
    """读台账尾部 n 条索引（P2 多会话 FactCard 共享的检索基座）。失败返回 []。"""
    try:
        with open(_TAUDIT, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        out = []
        for ln in lines[-int(n):]:
            try:
                out.append(json.loads(ln))
            except Exception:
                continue
        return out
    except Exception:
        return []
