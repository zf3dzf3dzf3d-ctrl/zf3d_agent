# -*- coding: utf-8 -*-
"""task_dag - A 轨定时任务依赖编排评估器（D2 最小子集）。

对标：Celery canvas（chain/group/chord）与 Airflow DAG 依赖语义的纯函数抽取，
对齐 alpha 全球对标调研（项目记录《定时调度自动化攻坚战-成果与路线》第七节 D2 项）。

设计原则（Temporal durable 思路的轻量落地第一步）：
- 零状态零 IO：本模块只读传入的 task 映射，返回判定结果与原因；
  任何启动/写盘副作用归调用方（schedule.py 接线层），便于单测注入。
- 语义三档（业界权威语义子集，见 Airflow/Celery）：
  all_success = chain/chord 语义（全部依赖成功才跑，默认）
  any_success = 任一依赖成功即跑（备份源/竞争拉起场景）
  all_done    = 全部依赖退出即跑（成败不管，串联清理类任务）
- 防死等：all_success 模式下依赖失败会永不满足 → 提供 depends_timeout_secs
  超时判定，由接线层跳过任务并记原因（Airflow handshake 类似思路）。

任务字典约定（与 schedule.py 持久化字段对齐）：
  name: str                任务唯一名
  running: bool            是否执行中
  last_exit_code: int|None 最近一次退出码（None=从未跑过或尚未退出）
  depends_on: [str]        依赖任务名列表（空/缺省=无依赖）
  depends_mode: str        all_success(默认)|any_success|all_done
  depends_since_ms: int    开始等待依赖的时刻（接线层维护；0=未在等待）
  depends_timeout_secs: int 依赖等待超时秒（0=永不超时）
"""

MODE_ALL_SUCCESS = 'all_success'
MODE_ANY_SUCCESS = 'any_success'
MODE_ALL_DONE = 'all_done'
VALID_MODES = (MODE_ALL_SUCCESS, MODE_ANY_SUCCESS, MODE_ALL_DONE)


def dep_state(dep):
    """单依赖任务状态 -> 'running'|'success'|'failed'|'pending'

    语义适配【2026-12-06 alpha E2E 实证修正】：schedule 任务是 interval/cron
    常驻循环（ unlike Celery 一次性任务），"依赖成功"必须指最近一次执行结果
    （last_exit_code==0）而非任务停止——否则 A 永远 running=True，B 永远死等。
    - ec is None：从未完成过任何一次执行 → running(执行中)/pending(未开始)
    - ec == 0：最近一次执行成功（任务可继续循环）→ success
    - ec != 0：最近一次执行失败（重试成功后 ec 回 0 自动恢复）→ failed
    """
    ec = dep.get('last_exit_code')
    if ec is None:
        return 'running' if dep.get('running') else 'pending'
    return 'success' if ec == 0 else 'failed'


def deps_satisfied(task, tasks_by_name):
    """依赖满足判定。返回 (bool, reason)，reason 供执行流水/summary 展示。

    reason 取值：no-deps / bad-mode:X / dep-missing:N / deps-met / waiting[a=running,...]
    """
    names = task.get('depends_on') or []
    if not names:
        return True, 'no-deps'
    mode = task.get('depends_mode') or MODE_ALL_SUCCESS
    if mode not in VALID_MODES:
        return False, 'bad-mode:%s' % mode
    states = {}
    for n in names:
        d = tasks_by_name.get(n)
        if d is None:
            return False, 'dep-missing:%s' % n
        states[n] = dep_state(d)
    if mode == MODE_ALL_SUCCESS:
        ok = all(s == 'success' for s in states.values())
    elif mode == MODE_ANY_SUCCESS:
        ok = any(s == 'success' for s in states.values())
    else:  # MODE_ALL_DONE
        ok = all(s in ('success', 'failed') for s in states.values())
    if ok:
        return True, 'deps-met'
    brief = ','.join('%s=%s' % (n, s) for n, s in states.items())
    return False, 'waiting[%s]' % brief


def timed_out(task, now_ms):
    """依赖等待超时判定：depends_timeout_secs>0 且等待已超限 -> True。
    接线层应跳过该任务并记录原因（防 all_success 死等）。"""
    t = int(task.get('depends_timeout_secs') or 0)
    if t <= 0:
        return False
    since = int(task.get('depends_since_ms') or 0)
    if since <= 0:
        return False
    return (now_ms - since) >= t * 1000


def assert_acyclic(tasks_list, extra_edges=()):
    """依赖环检测（start 时调用，fail-closed）。有环 raise ValueError('cycle: a->b->a')。

    tasks_list: 现有任务列表（读各自 depends_on 边）
    extra_edges: [(from_name, dep_name), ...] 新任务拟新增的边（尚未入列表时）
    """
    edges = {}
    for t in tasks_list:
        frm = t.get('name')
        if frm:
            for d in (t.get('depends_on') or []):
                edges.setdefault(frm, set()).add(d)
    for frm, d in extra_edges:
        edges.setdefault(frm, set()).add(d)
    for v in {d for ds in edges.values() for d in ds}:
        edges.setdefault(v, set())  # 补全终点节点，保证遍历覆盖

    WHITE, GRAY, BLACK = 0, 1, 2
    color = {n: WHITE for n in edges}
    path = []

    def dfs(u):
        color[u] = GRAY
        path.append(u)
        for v in sorted(edges.get(u, ())):
            if color.get(v, WHITE) == GRAY:
                i = path.index(v)
                raise ValueError('cycle: ' + '->'.join(path[i:] + [v]))
            if color.get(v, WHITE) == WHITE:
                dfs(v)
        color[u] = BLACK
        path.pop()

    for n in sorted(edges):
        if color.get(n, WHITE) == WHITE:
            dfs(n)
