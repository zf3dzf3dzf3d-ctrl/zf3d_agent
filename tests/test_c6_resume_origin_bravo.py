#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""C6 resume 生产化 + origin 三分类 独立测试套件（bravo 2026-12-05 组 e0c6）

覆盖：
  T1 快照落盘到 private/agent_steps/snapshots（持久区，跨重启存活）
  T2 kind 三分类文件名前缀 + persisted 标记 + 中文接力说明 + messages 完整
  T3 _resume_latest_snapshot 找回最新持久区快照（engine/kind 过滤）
  T4 _resume_inject_if_available 接力标记注入（防套娃：非标记请求零注入）
  T5 git_save_step._classify_origin 三分类正确
  T6 undo_step scope=ai 双层过滤在位 + 判定语义等价单测
"""
import json
import os
import sys
import time

sys.stdout.reconfigure(encoding='utf-8')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'server'))
sys.path.insert(0, os.path.join(ROOT, 'server', 'engines', 'common'))

PASSED = 0
FAILED = 0
FAILED_LIST = []


def check(name, cond, detail=''):
    global PASSED, FAILED, FAILED_LIST
    if cond:
        PASSED += 1
        print('PASS %s' % name)
    else:
        FAILED += 1
        FAILED_LIST.append(name)
        print('FAIL %s %s' % (name, detail))


def test_snapshot():
    import agent_loop
    msgs = [{'role': 'user', 'content': 'test c6'},
            {'role': 'assistant', 'content': 'half done'},
            {'role': 'user', 'content': 'continue'}]
    for kind in ('budget', 'extension', 'stop'):
        p = agent_loop._budget_snapshot_save('test_engine', msgs, 12345, 200000, kind=kind)
        check('T2.%s filename-prefix' % kind,
              os.path.basename(p).startswith(kind + '_test_engine_'), p)
        with open(p, 'r', encoding='utf-8') as f:
            d = json.load(f)
        check('T2.%s persisted-flag' % kind, d.get('persisted') is True, str(d.get('persisted')))
        check('T2.%s chinese-hint' % kind,
              '接力方法' in d.get('resume_hint', ''), d.get('resume_hint', '')[:40])
        _np = os.path.normpath(p)
        check('T1.%s persist-zone' % kind,
              'private' in _np and 'agent_steps' in _np and 'snapshots' in _np, _np)
        check('T2.%s messages-saved' % kind,
              isinstance(d.get('resume_messages'), list)
              and d['resume_messages'][-1]['content'] == 'continue')


def test_resume_latest():
    import agent_loop
    msgs = [{'role': 'user', 'content': 'resume probe'}]
    p_old = agent_loop._budget_snapshot_save('engine_old', msgs, 100, 5000, kind='budget')
    os.utime(p_old, (time.time() - 120, time.time() - 120))
    p_new = agent_loop._budget_snapshot_save('test_engine', msgs, 999, 5000, kind='extension')
    snap = agent_loop._resume_latest_snapshot(engine_id='test_engine')
    check('T3 latest-wins', bool(snap) and os.path.abspath(snap['file']) == os.path.abspath(p_new),
          str(snap and snap.get('file')))
    if snap:
        check('T3 engine-filter', snap.get('engine_id') == 'test_engine')
        check('T3 file-abs', os.path.isabs(snap.get('file') or ''))
    check('T3 no-engine-none', agent_loop._resume_latest_snapshot(engine_id='no_such_engine') is None)
    k_snap = agent_loop._resume_latest_snapshot(engine_id='test_engine', kind='extension')
    check('T3 kind-filter', bool(k_snap) and k_snap.get('kind') == 'extension')


def test_resume_inject():
    import agent_loop
    msgs = [{'role': 'user', 'content': '正常请求（无标记）'}]
    before = len(msgs)
    agent_loop._resume_inject_if_available('test_engine', msgs)
    check('T4 anti-nesting-zero-inject', len(msgs) == before)
    msgs2 = [{'role': 'user', 'content': '【接力任务·勿再派发】续跑上次中断的任务'}]
    agent_loop._resume_inject_if_available('test_engine', msgs2)
    check('T4 inject-on-marker', len(msgs2) == 2 and msgs2[0]['role'] == 'system',
          json.dumps(msgs2, ensure_ascii=False)[:120])
    check('T4 inject-content',
          'C6 接力' in str(msgs2[0].get('content'))
          and 'resume_messages' in str(msgs2[0].get('content')))


def test_classify_origin():
    src = open(os.path.join(ROOT, 'tools', 'coding', 'backend', 'git_save_step.py'),
               encoding='utf-8').read()
    # 从 def 行首切片（保住行首缩进，否则 def_indent=0 永不截断）
    idx = src.index('def _classify_origin')
    line_start = src.rfind('\n', 0, idx) + 1
    lines = src[line_start:].splitlines()
    def_indent = len(lines[0]) - len(lines[0].lstrip())
    fbody = [lines[0]]
    for ln in lines[1:]:
        if ln.strip() and (len(ln) - len(ln.lstrip())) <= def_indent:
            break
        fbody.append(ln)
    ns = {}
    # 去掉 def 行首缩进再 exec（嵌套函数带缩进会被 exec 当顶层语句报 unexpected indent）
    exec('\n'.join((ln[def_indent:] if ln.strip() else '') for ln in fbody), ns)
    fn = ns['_classify_origin']
    check('T5 auto-snapshot', fn('[自动快照] chore: x') == 'auto_snapshot')
    check('T5 ai-step', fn('[step 3] 保存') == 'ai')
    check('T5 human-step-save', fn('step save @ 2026-12-05 21:00:00') == 'human')
    check('T5 unknown-default-human', fn('手动改的代码') == 'human')
    check('T5 empty-human', fn('') == 'human')


def _pass(scope_ai, rec):
    """与 undo_step L109-127 过滤逻辑语义等价的判定（源码在位性另测）。"""
    if not scope_ai:
        return True
    _origin = str(rec.get('origin') or '')
    if _origin:
        return _origin in ('auto_snapshot', 'ai')
    _msg = (rec.get('message') or '')
    return _msg.startswith('[自动快照]') or _msg.startswith('[AI]')


def test_undo_origin_filter():
    src = open(os.path.join(ROOT, 'tools', 'coding', 'backend', 'undo_step.py'),
               encoding='utf-8').read()
    check('T6 origin-field-first', "rec.get('origin')" in src and "_origin not in" in src)
    check('T6 legacy-prefix-fallback',
          "_msg.startswith('[自动快照]')" in src and "_msg.startswith('[AI]')" in src)
    check('T6 origin-auto-pass', _pass(True, {'origin': 'auto_snapshot'}) is True)
    check('T6 origin-human-skip', _pass(True, {'origin': 'human'}) is False)
    check('T6 origin-ai-pass', _pass(True, {'origin': 'ai'}) is True)
    check('T6 legacy-auto-pass', _pass(True, {'message': '[自动快照] chore: x'}) is True)
    check('T6 legacy-human-skip', _pass(True, {'message': '手动修复bug'}) is False)
    check('T6 noscope-all-pass', _pass(False, {}) is True)


def main():
    test_snapshot()
    test_resume_latest()
    test_resume_inject()
    test_classify_origin()
    test_undo_origin_filter()
    print('')
    print('===== RESULT: PASS=%d FAIL=%d' % (PASSED, FAILED))
    if FAILED_LIST:
        print('FAILED: ' + ', '.join(FAILED_LIST))
    sys.exit(1 if FAILED else 0)


if __name__ == '__main__':
    main()
