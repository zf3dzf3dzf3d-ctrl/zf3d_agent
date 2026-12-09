# -*- coding: utf-8 -*-
"""蜂群工具：把现有 dispatch_swarm 暴露为智能体可调用的工具（复用，不重复造轮子）。

工具：
- swarm_dispatch: 一次并发派发 N 个子任务（每批上限 20），立即返回 batch_id
- swarm_collect:  等待并收集某批次结果
"""
import json

# [D4 2026-12-06 alpha] task 并发预算闸：同跑子智能体上限（ZF_TASK_ACTIVE_LIMIT 可调，默认3）
_TASK_ACTIVE = 0
_TASK_ACTIVE_LIMIT = int(__import__('os').environ.get('ZF_TASK_ACTIVE_LIMIT', '3') or 3)
_TASK_LOCK = __import__('threading').Lock()

_SWARM_SCHEMA = [
    {
        'type': 'function',
        'function': {
            'name': 'task',
            'description': '子智能体任务委派（同步单件）：把一个自包含子目标派给隔离子智能体独立执行（独立上下文+全量工具，不泄漏主对话历史），阻塞等待其完成后只回传结论摘要（超长自动压缩防上下文污染）。适合单件调研/验证/分析类子任务需要立即拿结论；批量并行子任务请改用 swarm_dispatch+swarm_collect。子智能体不能再委派（无 task/蜂群工具，天然防递归）。',
            'parameters': {
                'type': 'object',
                'properties': {
                    'prompt': {'type': 'string', 'description': '子目标（必须自包含：目标+验收标准+涉及文件相对路径；子智能体看不到主对话历史）'},
                    'context': {'type': 'string', 'description': '补充上下文（可选）：项目背景/已完成产出摘要'},
                    'model': {'type': 'string', 'description': '模型名（可选，默认自动选路）'},
                    'timeout_sec': {'type': 'integer', 'description': '同步等待上限秒（30~900，默认300）；超时未完自动转后台，返回 batch_id 供 swarm_collect 续收'},
                    'summary_max_chars': {'type': 'integer', 'description': '结论回传预算字符（500~16000，默认4000），超长掐头留尾压缩'},
                    'track': {'type': 'string', 'description': '赛道选模（auto/strong/fast，默认auto）'},
                    'allowed_tools': {'type': 'array', 'items': {'type': 'string'}, 'description': '工具白名单（可选）：只让子智能体使用这些工具'},
                },
                'required': ['prompt'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'swarm_dispatch',
            'description': '蜂群并发派发：把 N 个独立子任务同时派给后台 LLM 并发执行（上限20个/批），立即返回 batch_id。适合多文件并行分析、多方案同时生成等场景。可传 allowed_tools 限制子任务可用的工具白名单（如继承对话框当前配置的工具集）。【2026-11-22 收尾硬校验】凡涉及产出文件的子任务，goal 必须带一行【产出文件】小节列出预期相对路径（逗号分隔）；收尾时系统逐文件核验存在/mtime/非空，缺失即判 failed，不再让子任务虚报完成。',
            'parameters': {
                'type': 'object',
                'properties': {
                    'tasks': {
                        'type': 'array',
                        'items': {'type': 'object', 'properties': {
                            'goal': {'type': 'string', 'description': '子任务目标（必须明确、自包含）；涉及文件产出时必须附【产出文件】相对路径清单（逗号分隔），供收尾硬校验'},
                            'context': {'type': 'string', 'description': '子任务上下文（可选）'},
                        }, 'required': ['goal']},
                        'description': '子任务列表',
                    },
                    'model': {'type': 'string', 'description': '模型名（可选，默认用默认模型）'},
                    'context': {'type': 'string', 'description': '所有子任务共享的上下文（可选）'},
                    'allowed_tools': {
                        'type': 'array',
                        'items': {'type': 'string'},
                        'description': '工具白名单（可选）：只让子任务使用这些工具，如 ["read_file","run_code","search_in_files"]。不传则子任务可用全量工具。',
                    },
                },
                'required': ['tasks'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'swarm_status',
            'description': '查看蜂群批次每个小弟的实时状态，返回 JSON 进度 + mermaid 流程图文本。把 mermaid 代码块直接输出到对话中即可渲染为状态图。',
            'parameters': {
                'type': 'object',
                'properties': {
                    'batch_id': {'type': 'string', 'description': 'swarm_dispatch 返回的批次 ID'},
                },
                'required': ['batch_id'],
            },
        },
    },
    {
        'type': 'function',
        'function': {
            'name': 'swarm_collect',
            'description': '收集蜂群批次结果（非阻塞优先）：默认 wait_sec=0 立即返回当前进度+已完成小弟的产出，不阻塞主脑。小弟全部完成时系统会自动发[蜂群来信]提醒，收到后再调本工具取全量产出即可。',
            'parameters': {
                'type': 'object',
                'properties': {
                    'batch_id': {'type': 'string', 'description': 'swarm_dispatch 返回的批次 ID'},
                    'wait_sec': {'type': 'integer', 'description': '最长等待秒数，默认0=立即返回不等待；仅确需同步等待时才传>0（上限600）'},
                },
                'required': ['batch_id'],
            },
        },
    },
]


def get_schemas():
    return _SWARM_SCHEMA


def execute(name, args, ctx):
    import sys, os
    base = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if base not in sys.path:
        sys.path.insert(0, base)
    import dispatch_swarm as swarm
    # ===== [D4 2026-12-06 alpha] task：子智能体任务委派（同步单件+结论回传）=====
    # 语义对标 Claude Code Task 工具：自包含子目标 → 隔离子智能体（_run_subtask 独立
    # messages+全量工具+16轮循环）→ 只回传结论摘要（掐头留尾压缩，防上下文污染）。
    # 三道闸：①并发预算闸（同跑 task ≤ TASK_ACTIVE_LIMIT）②超时转后台（collect 续收）
    # ③递归结构性安全：子智能体工具源为前端 tools-defs（无 task/蜂群工具，无法再委派）。
    if name == 'task':
        import threading as _th
        global _TASK_ACTIVE
        prompt = str(args.get('prompt') or '').strip()
        if not prompt:
            return False, 'task 失败: prompt 必填（自包含子目标：目标+验收标准+涉及文件相对路径）'
        timeout_sec = min(900, max(30, int(args.get('timeout_sec') or 300)))
        sum_max = min(16000, max(500, int(args.get('summary_max_chars') or 4000)))
        with _TASK_LOCK:
            if _TASK_ACTIVE >= _TASK_ACTIVE_LIMIT:
                return False, ('task 拒绝: 并发委派已达上限 %d（预算闸），'
                               '请先用 swarm_collect 收现有批次或稍后再试' % _TASK_ACTIVE_LIMIT)
            _TASK_ACTIVE += 1
        try:
            _tobj = {'goal': prompt,
                     'context': str(args.get('context') or ''),
                     'track': str(args.get('track') or 'auto')}
            _allow = args.get('allowed_tools')
            batch_id = swarm.submit([_tobj],
                                    model_name=str(args.get('model') or '') or None,
                                    shared_context='',
                                    allowed_tools=(_allow if isinstance(_allow, list) else None))
            res = swarm.collect(batch_id, wait_sec=timeout_sec)
            if not res or res.get('status') != 'done':
                return True, json.dumps(
                    {'ok': True, 'status': 'running', 'batch_id': batch_id,
                     'hint': '子智能体仍在后台执行（同步等待 %ss 超时转后台），'
                             '稍后用 swarm_collect("%s", wait_sec=0) 续收' % (timeout_sec, batch_id),
                     'timeout_sec': timeout_sec}, ensure_ascii=False)
            _tasks = res.get('tasks') or []
            _t0 = _tasks[0] if _tasks else {}
            _out = str(_t0.get('output') or '')
            _summary = _out if len(_out) <= sum_max else (
                _out[:int(sum_max * 0.6)] + '\n[中段已压缩 %d 字符，完整产出落盘: %s]\n'
                % (len(_out) - int(sum_max * 0.6) - max(0, sum_max - int(sum_max * 0.6) - 60))
                + _out[-max(0, sum_max - int(sum_max * 0.6) - 60):])
            return True, json.dumps(
                {'ok': _t0.get('status') == 'done', 'status': _t0.get('status'),
                 'summary': _summary, 'truncated': len(_out) > len(_summary),
                 'full_saved_to': res.get('saved_to'), 'elapsed': _t0.get('elapsed'),
                 'model': _t0.get('model', ''), 'batch_id': batch_id}, ensure_ascii=False)
        except Exception as e:
            return False, 'task 失败: %s' % e
        finally:
            with _TASK_LOCK:
                _TASK_ACTIVE -= 1
    if name == 'swarm_dispatch':
        try:
            batch_id = swarm.submit(args.get('tasks') or [],
                                    model_name=args.get('model') or None,
                                    shared_context=str(args.get('context') or ''),
                                    allowed_tools=(args.get('allowed_tools') if isinstance(args.get('allowed_tools'), list) else None))
            return True, json.dumps({'ok': True, 'batch_id': batch_id,
                                     'hint': '用 swarm_collect(batch_id) 收集结果'}, ensure_ascii=False)
        except Exception as e:
            return False, 'swarm_dispatch 失败: %s' % e
    if name == 'swarm_status':
        try:
            bid = str(args.get('batch_id') or '')
            st = swarm.status(bid)
            if not st:
                return False, '批次不存在: %s' % bid
            mm = swarm.mermaid(bid)
            return True, json.dumps({'progress': st, 'mermaid': mm},
                                    ensure_ascii=False)
        except Exception as e:
            return False, 'swarm_status 失败: %s' % e
    if name == 'swarm_collect':
        try:
            res = swarm.collect(str(args.get('batch_id') or ''),
                                wait_sec=int(args.get('wait_sec') or 0))
            return True, json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return False, 'swarm_collect 失败: %s' % e
    return False, 'unknown swarm tool: %s' % name
