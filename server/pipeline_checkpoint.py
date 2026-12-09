# -*- coding: utf-8 -*-
"""server/pipeline_checkpoint.py - 工作流编排·阶段级持久检查点（durable checkpoint）

[世界级编排攻坚 2026-12-06 bravo 施工]
对标 LangGraph checkpointer / Temporal durable execution 核心思想：
流水线每完成一个节点（阶段）就把「足以跳过该节点重跑」的最小状态持久化落库；
进程崩溃/重启后，恢复执行从最后完成的节点继续，而不是从头重跑（省 token、省时间）。

表结构对齐 alpha 设计稿《工作流编排攻坚-全球调研与架构设计》4.2 节（bravo 落表以此为准）：
  workflow_runs   / workflow_nodes / workflow_events 三表 —— 未来 FlowSpec→DAG 拓扑引擎
  （flow_runtime Checkpointer）与本模块共用同一套表，蜂群五阶段流水线视为一条 run：
    run_id = jobs.job_id；节点 = converge(策划+收口裁决) / build(施工) / review(审核)
  DAG 引擎上线后其节点（plan_1/merge/build/audit…）按 node_id 落同一批表，互不冲突。

与既有机制的关系（不重复建设，只补缺口）：
- resume_verdict（既有）：手动续跑注入裁决跳过策划收口 —— 本模块是其超集：
  converge 节点恢复复用该机制（cp.verdict → resume_verdict 注入），并扩展到施工/审核。
- reconcile_jobs_on_startup（既有 db.py）：崩溃任务标 failed —— 本模块提供
  reconcile_interrupted_runs() 把 run 表对账为 interrupted（供 resume 与未来 DAG 引擎判读），
  db.py 零改动（反向 import 会循环，本模块函数级延迟 import db）。

用法（mixin_jobs worker 内）：
    import pipeline_checkpoint as pc
    exit_code, report = swarm_pipeline.run_pipeline(cfg, cwd=..., log=...,
                                                    checkpoint_store=pc.store, job_id=job_id)
    # 恢复：resume handler 检查 pc.has_checkpoint(job_id) → cfg['resume_from_checkpoint']=True
"""
import json
import time

try:
    from util_log import get_logger
    log = get_logger('pipeline_checkpoint')
except Exception:  # 兜底：独立脚本/测试环境无 util_log 时用 print
    log = print

_CP_READY = False

# 蜂群五阶段流水线的节点 id（workflow_nodes.node_id 取值约定）
NODE_CONVERGE = 'converge'   # 策划+收口裁决（output: verdict/plans/skip_planning）
NODE_BUILD = 'build'         # 施工（output: build_results）
NODE_REVIEW = 'review'       # 审核（output: reviews/review_rounds/review_passed/machine_gates_ok）

# payload 体积护栏：checkpoint 只存「跳过重跑所需」的最小状态，不存全文
_PAYLOAD_CAP = 64 * 1024          # 单节点 output_json 上限（64KB）
_VERDICT_CAP = 8000               # verdict 截断（stage2/4 上下文注入远小于此）
_BUILD_ITEM_CAP = 4000            # build_results 单条截断（与 _STAGE_CTX_LIMIT 同量级）


def _ensure_tables(conn):
    """惰性建三表（仿 db._ensure_jobs 范式；锁内检查+建表，线程安全）。"""
    global _CP_READY
    if _CP_READY:
        return
    import sqlite3
    import db as _db
    with _db._db_lock:
        if _CP_READY:
            return
        try:
            conn.execute('''CREATE TABLE IF NOT EXISTS workflow_runs (
                run_id TEXT PRIMARY KEY,
                spec_id TEXT,
                spec_version INTEGER DEFAULT 1,
                status TEXT DEFAULT 'pending',
                goal TEXT,
                ctx_json TEXT,
                created_at INTEGER,
                updated_at INTEGER
            )''')
            conn.execute('''CREATE TABLE IF NOT EXISTS workflow_nodes (
                run_id TEXT,
                node_id TEXT,
                status TEXT DEFAULT 'pending',
                attempts INTEGER DEFAULT 0,
                input_json TEXT,
                output_json TEXT,
                started_at INTEGER,
                finished_at INTEGER,
                error TEXT,
                PRIMARY KEY (run_id, node_id)
            )''')
            conn.execute('''CREATE TABLE IF NOT EXISTS workflow_events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT,
                ts INTEGER,
                level TEXT,
                kind TEXT,
                node_id TEXT,
                payload_json TEXT
            )''')
            conn.execute('CREATE INDEX IF NOT EXISTS idx_wf_nodes_run '
                         'ON workflow_nodes(run_id)')
            conn.execute('CREATE INDEX IF NOT EXISTS idx_wf_events_run '
                         'ON workflow_events(run_id, seq)')
            conn.commit()
            _CP_READY = True
        except sqlite3.Error as e:
            log('[checkpoint] 惰性建表失败(忽略，本次按无checkpoint降级): %s' % e)


def _cap_json(obj, cap=_PAYLOAD_CAP):
    """payload 体积护栏：超限时逐条截断后仍超则整体截断标记（fail-soft，绝不阻断主流程）。"""
    try:
        raw = json.dumps(obj, ensure_ascii=False)
        if len(raw) <= cap:
            return obj
    except Exception:
        return {'_truncated': True}
    # 逐值截断（str 优先）
    if isinstance(obj, dict):
        slim = {}
        for k, v in obj.items():
            if isinstance(v, str) and len(v) > 2000:
                v = v[:2000] + '…[截断]'
            slim[k] = v
        obj = slim
    try:
        if len(json.dumps(obj, ensure_ascii=False)) <= cap:
            return obj
    except Exception:
        pass
    return {'_truncated': True}


class DbCheckpointStore:
    """SQLite 版 checkpoint store。协议：node_done / get_node / get_run / clear_run。
    duck-typing 接口，未来可换文件/Redis 版而不动内核。
    所有方法 fail-soft：checkpoint 属加速器，任何失败不阻断流水线主流程。"""

    # ---------- run 级 ----------
    def run_start(self, run_id, goal='', spec_id='swarm-five-stage', ctx=None):
        """流水线启动：upsert workflow_runs status=running（幂等，恢复重跑也走这）。"""
        import sqlite3
        import db as _db
        try:
            conn = _db.get_db()
            _ensure_tables(conn)
            now = int(time.time())
            with _db._db_lock:
                conn.execute(
                    '''INSERT INTO workflow_runs
                       (run_id, spec_id, spec_version, status, goal, ctx_json, created_at, updated_at)
                       VALUES (?,?,?,?,?,?,?,?)
                       ON CONFLICT(run_id) DO UPDATE SET
                       status='running', goal=excluded.goal,
                       ctx_json=excluded.ctx_json, updated_at=excluded.updated_at''',
                    (run_id, spec_id, 1, 'running', str(goal or '')[:500],
                     json.dumps(ctx or {}, ensure_ascii=False)[:4000], now, now))
                conn.commit()
            self._event(run_id, 'info', 'run', None, {'action': 'start'})
            return True
        except Exception as e:
            log('[checkpoint] run_start 失败(降级): %s' % e)
            return False

    def run_finish(self, run_id, status):
        """流水线终态：done/failed/interrupted。failed/interrupted 保留节点供恢复。"""
        import sqlite3
        import db as _db
        try:
            conn = _db.get_db()
            _ensure_tables(conn)
            with _db._db_lock:
                conn.execute('UPDATE workflow_runs SET status=?, updated_at=? WHERE run_id=?',
                             (status, int(time.time()), run_id))
                conn.commit()
            self._event(run_id, 'info', 'run', None, {'action': 'finish', 'status': status})
            return True
        except Exception as e:
            log('[checkpoint] run_finish 失败(忽略): %s' % e)
            return False

    def clear_run(self, run_id):
        """run 成功收口后清 checkpoint（runs/nodes/events 全清）。返回是否成功。"""
        import sqlite3
        import db as _db
        try:
            conn = _db.get_db()
            _ensure_tables(conn)
            with _db._db_lock:
                conn.execute('DELETE FROM workflow_events WHERE run_id=?', (run_id,))
                conn.execute('DELETE FROM workflow_nodes WHERE run_id=?', (run_id,))
                conn.execute('DELETE FROM workflow_runs WHERE run_id=?', (run_id,))
                conn.commit()
            return True
        except Exception as e:
            log('[checkpoint] clear_run 失败(忽略): %s' % e)
            return False

    # ---------- node 级 ----------
    def node_done(self, run_id, node_id, output, session_id=None):
        """节点完成：upsert workflow_nodes status=done + 事件追加。output 会做体积护栏。"""
        import sqlite3
        import db as _db
        try:
            conn = _db.get_db()
            _ensure_tables(conn)
            now = int(time.time())
            payload = _cap_json(output)
            with _db._db_lock:
                conn.execute(
                    '''INSERT INTO workflow_nodes
                       (run_id, node_id, status, attempts, output_json, finished_at)
                       VALUES (?,?,?,1,?,?)
                       ON CONFLICT(run_id, node_id) DO UPDATE SET
                       status='done', attempts=attempts+1,
                       output_json=excluded.output_json,
                       finished_at=excluded.finished_at, error=NULL''',
                    (run_id, node_id, 'done',
                     json.dumps(payload, ensure_ascii=False), now))
                conn.commit()
            self._event(run_id, 'info', 'node', node_id,
                        {'status': 'done', 'session': session_id})
            return True
        except Exception as e:
            log('[checkpoint] node_done(%s) 失败(降级): %s' % (node_id, e))
            return False

    def get_node(self, run_id, node_id):
        """读节点 output dict；不存在/读失败返回 None（fail-soft）。"""
        try:
            import db as _db
            conn = _db.get_db()
            _ensure_tables(conn)
            cur = conn.execute(
                'SELECT status, output_json FROM workflow_nodes WHERE run_id=? AND node_id=?',
                (run_id, node_id))
            row = cur.fetchone()
            if not row or row['status'] != 'done':
                return None
            return json.loads(row['output_json'] or '{}')
        except Exception as e:
            log('[checkpoint] get_node(%s) 失败(按无checkpoint处理): %s' % (node_id, e))
            return None

    def get_run(self, run_id):
        """读 run 概要 + 全部节点状态（恢复决策用）。返回 {status, nodes:{id:output}} 或 None。"""
        try:
            import db as _db
            conn = _db.get_db()
            _ensure_tables(conn)
            cur = conn.execute('SELECT status FROM workflow_runs WHERE run_id=?', (run_id,))
            rrow = cur.fetchone()
            if not rrow:
                return None
            cur = conn.execute(
                'SELECT node_id, status, output_json FROM workflow_nodes WHERE run_id=?',
                (run_id,))
            nodes = {}
            for r in cur.fetchall():
                nodes[r['node_id']] = {
                    'status': r['status'],
                    'output': json.loads(r['output_json'] or '{}') if r['status'] == 'done' else None,
                }
            return {'status': rrow['status'], 'nodes': nodes}
        except Exception as e:
            log('[checkpoint] get_run 失败: %s' % e)
            return None

    def has(self, run_id):
        """存在性探测：有任一 done 节点即视为可恢复。"""
        try:
            import db as _db
            conn = _db.get_db()
            _ensure_tables(conn)
            cur = conn.execute(
                "SELECT 1 FROM workflow_nodes WHERE run_id=? AND status='done' LIMIT 1",
                (run_id,))
            return cur.fetchone() is not None
        except Exception:
            return False

    # ---------- 事件与对账 ----------
    def _event(self, run_id, level, kind, node_id, payload):
        try:
            import db as _db
            conn = _db.get_db()
            _ensure_tables(conn)
            with _db._db_lock:
                conn.execute(
                    'INSERT INTO workflow_events (run_id, ts, level, kind, node_id, payload_json) '
                    'VALUES (?,?,?,?,?,?)',
                    (run_id, int(time.time()), level, kind, node_id,
                     json.dumps(payload or {}, ensure_ascii=False)[:2000]))
                conn.commit()
        except Exception:
            pass  # 事件溯源属辅助，静默失败不干扰主流程

    def reconcile_interrupted_runs(self):
        """[启动对账] 把 workflow_runs 里残留 running/pending 的 run 标 interrupted。
        时机：server 启动钩子（与 db.reconcile_jobs_on_startup 同窗口）调用一次；
        此刻内存无任何 worker，表中 running 必为上进程遗留。返回对账 run_id 列表。"""
        import sqlite3
        import db as _db
        ids = []
        try:
            conn = _db.get_db()
            _ensure_tables(conn)
            with _db._db_lock:
                cur = conn.execute(
                    "SELECT run_id FROM workflow_runs WHERE status IN ('running','pending')")
                ids = [r['run_id'] for r in cur.fetchall()]
                if ids:
                    conn.executemany(
                        "UPDATE workflow_runs SET status='interrupted', updated_at=? WHERE run_id=?",
                        [(int(time.time()), rid) for rid in ids])
                    for rid in ids:
                        conn.execute(
                            'INSERT INTO workflow_events (run_id, ts, level, kind, node_id, payload_json) '
                            "VALUES (?,?,?,?,?,?)",
                            (rid, int(time.time()), 'warn', 'interrupt', None,
                             '{"reason":"process_restart_reconcile"}'))
                    conn.commit()
        except Exception as e:
            log('[checkpoint] reconcile 失败(忽略): %s' % e)
        return ids


# 模块级单例：mixin_jobs / swarm_pipeline / server_runtime 共用
store = DbCheckpointStore()


def has_checkpoint(job_id):
    """轻量探测：该 job 是否有可恢复 checkpoint。"""
    return store.has(job_id)


def checkpoint_summary(job_id):
    """API/面板用摘要：{status, recoverable, done_nodes:[...], updated_at} 或 None。"""
    try:
        import db as _db
        conn = _db.get_db()
        _ensure_tables(conn)
        cur = conn.execute('SELECT status, updated_at FROM workflow_runs WHERE run_id=?',
                           (job_id,))
        rrow = cur.fetchone()
        cur = conn.execute(
            "SELECT node_id, finished_at FROM workflow_nodes "
            "WHERE run_id=? AND status='done' ORDER BY finished_at", (job_id,))
        done_nodes = [r['node_id'] for r in cur.fetchall()]
        if not rrow and not done_nodes:
            return None
        last_at = max([rrow['updated_at'] or 0] + [r['finished_at'] or 0 for r in cur.fetchall()] or [0])
        return {'run_status': rrow['status'] if rrow else 'unknown',
                'recoverable': bool(done_nodes),
                'done_nodes': done_nodes, 'updated_at': last_at}
    except Exception as e:
        log('[checkpoint] summary 失败: %s' % e)
        return None


def build_recovery_plan(job_id, cfg, store_ref=None):
    """[纯逻辑·可单测] 按 checkpoint 推导恢复计划（应复用哪些节点产物）。

    返回 dict：
      reuse_converge: bool   → verdict/plans 可复用（走既有 resume_verdict 快路径跳策划收口）
      resume_verdict: str    → 注入的裁决文本（用户显式裁决优先级最高）
      reuse_build: bool      → build_results 可复用（跳施工）
      build_results: list    → 复用的施工产出
      reuse_review: bool     → 审核已通过，可跳审核直接总结
      reviews / review_rounds: list
      from_checkpoint: bool  → 是否处于恢复模式（has 任一 done 节点）
    无 checkpoint 时全部 False/None，内核零行为变化（零回归）。"""
    _store = store_ref or store
    plan = {'reuse_converge': False, 'resume_verdict': '',
            'reuse_build': False, 'build_results': None,
            'reuse_review': False, 'reviews': None, 'review_rounds': None,
            'from_checkpoint': False}
    if not job_id or not bool((cfg or {}).get('resume_from_checkpoint')):
        return plan
    run = _store.get_run(job_id)
    if not run:
        return plan
    nodes = run.get('nodes') or {}
    plan['from_checkpoint'] = True

    # 用户显式裁决 > 持久化裁决（人工修正优先）；resume_verdict 始终返回最终生效裁决
    user_verdict = str((cfg or {}).get('resume_verdict') or '').strip()
    nd = (nodes.get(NODE_CONVERGE) or {})
    if nd.get('status') == 'done' and isinstance(nd.get('output'), dict):
        plan['reuse_converge'] = True
        plan['resume_verdict'] = user_verdict or str(nd['output'].get('verdict') or '')

    bd = (nodes.get(NODE_BUILD) or {})
    if bd.get('status') == 'done' and isinstance(bd.get('output'), dict) \
            and bd['output'].get('build_results'):
        plan['reuse_build'] = True
        plan['build_results'] = bd['output'].get('build_results') or []

    rd = (nodes.get(NODE_REVIEW) or {})
    if rd.get('status') == 'done' and isinstance(rd.get('output'), dict) \
            and rd['output'].get('review_passed'):
        plan['reuse_review'] = True
        plan['reviews'] = rd['output'].get('reviews') or []
        plan['review_rounds'] = rd['output'].get('review_rounds') or []
    return plan
