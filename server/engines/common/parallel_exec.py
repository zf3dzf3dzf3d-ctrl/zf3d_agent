# -*- coding: utf-8 -*-
"""parallel_exec —— 工具并行执行内核（P2 攻坚 2026-12-05 bravo）

【背景·断链修复】engines/codex_style/engine.py execute_tool_calls() 早已写好并行
加速调用（execute_parallel(norm, ctx, reg) + READONLY_TOOLS 判定），但本模块此前
并不存在——import 每轮静默 ImportError 被 except:pass 吞掉，多工具调用永远串行。
本模块真实落地该契约，接通断链。

【对标】Claude Code / GPT 系智能体在一轮返回多个工具调用时并发执行只读工具，
写操作串行——本模块对齐该行为。

【安全边界】
- 只并行 READONLY_TOOLS 白名单内工具（只读：无副作用/无写盘/无网络发送）；
  任何白名单外工具调用混合出现时由调用方（engine.py）回退全串行，本模块兜底同样校验。
- 每条调用独立异常隔离：单条失败不影响其他，返回 _ok=False 带原因。
- 每条调用超时护栏（ZF_PARALLEL_TIMEOUT，默认 90s），超时判失败不死等。
- 总开关 ZF_PARALLEL_EXEC=0 一键回退串行语义（结果仍由本模块按序产出，行为等价旧串行）。

【线程安全】ctx 由各工具共享：事件累积 ctx['_tool_events'] 为 list.append（GIL 原子），
主线程单点 pop（agent_loop._tools_phase），并行安全。
"""
import json
import os
import concurrent.futures as _fut

# 只读工具白名单：两套命名都收（通用工具名 + codex 引擎 codex_* 前缀），
# 判定语义：白名单内=纯读可并发；白名单外=视为有写嫌疑，整批回退串行。
# 【alpha 终审修复 2026-12-06】移除 task_list/long_plan/plan_batch 三件——它们是
# 写操作工具（task_list 内部走 _commit_selective 执行 git commit；long_plan/plan_batch
# 走 _save_snapshot 写计划快照 JSON），并发两写会 git index.lock 冲突/半截快照，
# 违反本模块"只读才并行"安全承诺。如确需放开，走 ZF_PARALLEL_EXTRA_READONLY 自担风险。
# 【alpha 终审修复 2026-12-06】并入 codex 引擎真实暴露的只读件（源码核验无写副作用）：
#   codex_read/codex_read_lines/codex_list_dir/codex_diffstat/search_archive/swarm_status
# ——修复前白名单与 codex 注册表交集为空，并行分支在生产拓扑永不可达（死代码）。
# 【车道⑤扩充 2026-12-06 bravo】通用名逐件源码核验纯读（tmp/probe_readonly*.py 探针留痕）：
#   git 系5件（git_log/git_status/git_blame/git_search/diff_preview + verify_brief/code_outline）：
#     全走 git_async.run → Popen 只读 git 子命令，均无工作区写副作用；
#     注意 git_async._git_lock 进程级互斥会让 git 系并行退化串行（有界不死锁，安全但加速打折）。
#   对话库3件（query_answers/recent_questions/search_chat）：ctx.get_db() 线程本地连接
#     + WAL 快照读（server/db.py get_db），SELECT 纯读不阻塞写锁，真并行安全。
READONLY_TOOLS = frozenset({
    # 通用工具名（loop_s dry 审批白名单对齐 + 常用只读检索类）
    'read_file', 'read_lines', 'search_in_files', 'find_files', 'file_info',
    'tree_dir', 'list_dir', 'get_tool_result',
    # —— 车道⑤ 2026-12-06 并入（源码核验纯读）——
    'git_log', 'git_status', 'git_blame', 'git_search', 'diff_preview',
    'verify_brief', 'code_outline',
    'query_answers', 'recent_questions', 'search_chat',
    # —— alpha 终审 2026-12-06 并入：codex 引擎真实暴露的只读件（修复死代码）——
    'codex_read', 'codex_read_lines', 'codex_list_dir', 'codex_diffstat',
    'search_archive', 'swarm_status',
})

# 环境变量扩充口：ZF_PARALLEL_EXTRA_READONLY="a,b,c"（逗号分隔，增量并入白名单）
_extra = os.environ.get('ZF_PARALLEL_EXTRA_READONLY', '')
if _extra.strip():
    READONLY_TOOLS = frozenset(READONLY_TOOLS | {x.strip() for x in _extra.split(',') if x.strip()})


def _env_flag(name, default='1'):
    v = (os.environ.get(name, '') or '').strip()
    return v if v else default


def _load_args(arguments):
    """arguments 归一为 dict：兼容 str(JSON)/dict/None，坏 JSON 交工具自身报缺参。"""
    if arguments is None:
        return {}
    if isinstance(arguments, dict):
        return arguments
    if isinstance(arguments, str):
        try:
            v = json.loads(arguments or '{}')
            return v if isinstance(v, dict) else {'_raw': v}
        except (ValueError, TypeError):
            return {'_raw': arguments}
    return {'_raw': arguments}


def _exec_one(reg, name, args, tc_id, ctx, timeout):
    """单条工具执行（子线程内），永不抛出——返回标准 tool 消息 dict。"""
    try:
        ok, result = reg.execute(name, args, ctx)
        return {'tool_call_id': tc_id, 'role': 'tool',
                'content': str(result or ''), '_ok': bool(ok)}
    except Exception as e:  # [bare_except] 单条隔离：失败不带崩同批其他工具
        return {'tool_call_id': tc_id, 'role': 'tool',
                'content': '[parallel] 工具 %s 执行异常: %s' % (name, e), '_ok': False}


def execute_parallel(calls, ctx, reg, timeout=None):
    """并发执行一批（已判定全只读的）工具调用，结果按调用顺序返回。

    calls: [{name, arguments, tool_call_id}]（engine.py 已归一的结构）
    reg:   工具注册表，须有 .execute(name, args_dict, ctx) -> (ok, result)
    ctx:   引擎上下文（原样透传）
    timeout: 单条超时秒数；默认 ZF_PARALLEL_TIMEOUT 或 90。

    回退语义：
    - ZF_PARALLEL_EXEC=0 → 严格串行逐条执行（行为等价旧串行路径）；
    - 单条调用（len<=1）→ 直接串行，无线程开销。
    返回: [{tool_call_id, role:'tool', content, _ok}]，顺序与 calls 一一对应。
    """
    calls = list(calls or [])
    if timeout is None:
        try:
            timeout = max(5, int(_env_flag('ZF_PARALLEL_TIMEOUT', '90')))
        except (ValueError, TypeError):
            timeout = 90

    # 一键回退开关：串行产出（与旧 codex 串行路径同语义：reg.execute 原样调用）
    if _env_flag('ZF_PARALLEL_EXEC', '1') == '0' or len(calls) <= 1:
        out = []
        for c in calls:
            name = c.get('name') or ''
            out.append(_exec_one(reg, name, _load_args(c.get('arguments')),
                                 c.get('tool_call_id') or c.get('id') or '', ctx, timeout))
        return out

    # 兜底安全校验：白名单外工具混入 → 整批回退串行（与 engine.py 判定双保险）
    if any((c.get('name') or '') not in READONLY_TOOLS for c in calls):
        return _serial_fallback(calls, ctx, reg, timeout)

    max_workers = min(4, len(calls))
    results = [None] * len(calls)
    pool = _fut.ThreadPoolExecutor(max_workers=max_workers,
                                   thread_name_prefix='zfp')
    futs = {}
    for i, c in enumerate(calls):
        futs[pool.submit(_exec_one, reg, c.get('name') or '',
                         _load_args(c.get('arguments')),
                         c.get('tool_call_id') or c.get('id') or '',
                         ctx, timeout)] = i
    try:
        # 整批护栏：超时后未完成的一律判失败，绝不拖死调用方
        for fu in _fut.as_completed(futs, timeout=timeout):
            i = futs[fu]
            try:
                results[i] = fu.result(timeout=1)
            except Exception as e:  # [bare_except] future 级兜底
                cid = calls[i].get('tool_call_id') or calls[i].get('id') or ''
                results[i] = {'tool_call_id': cid, 'role': 'tool',
                              'content': '[parallel] 调度异常: %s' % e, '_ok': False}
    except _fut.TimeoutError:
        for fu, i in futs.items():
            if results[i] is None:
                cid = calls[i].get('tool_call_id') or calls[i].get('id') or ''
                results[i] = {'tool_call_id': cid, 'role': 'tool',
                              'content': '[parallel] 工具 %s 超时(%ss)未返回' % (
                                  calls[i].get('name') or '?', timeout),
                              '_ok': False}
    finally:
        # 不死等 hang 线程：取消未启动任务即刻返回（已启动的自行结束）
        try:
            pool.shutdown(wait=False, cancel_futures=True)
        except TypeError:  # py<3.9 无 cancel_futures
            pool.shutdown(wait=False)
    # 保序兜底（理论上 as_completed 已按索引回填，此处防御 None 漏网）
    for i, r in enumerate(results):
        if r is None:
            cid = calls[i].get('tool_call_id') or calls[i].get('id') or ''
            results[i] = {'tool_call_id': cid, 'role': 'tool',
                          'content': '[parallel] 内部错误：结果缺失', '_ok': False}
    return results


def _serial_fallback(calls, ctx, reg, timeout):
    """白名单外工具混入时的串行回退（等价旧路径语义）。"""
    out = []
    for c in calls:
        out.append(_exec_one(reg, c.get('name') or '', _load_args(c.get('arguments')),
                             c.get('tool_call_id') or c.get('id') or '', ctx, timeout))
    return out
