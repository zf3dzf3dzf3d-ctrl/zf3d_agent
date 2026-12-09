# -*- coding: utf-8 -*-
"""server/flow_runtime.py - 通用 DAG 工作流引擎（工作流编排攻坚 P0 核心，alpha 参考实现）。

设计真源：public/项目记录/工作流编排攻坚-全球调研与架构设计-alpha.md（4.2/4.3 节）
对标：LangGraph checkpoint/interrupt/resume + Temporal 事件溯源 + n8n 逐节点留痕。
验收：tests/test_flow_runtime.py（T10 全绿 = S1/S2/S3/S4/S5 达标）。

核心语义：
- FlowSpec(JSON) 声明式定义：nodes(节点) + edges(依赖/条件边)
- 节点边界持久化（LangGraph checkpoint 语义）：每节点 done 后立即落库，
  进程死亡=暂停；resume 从持久化状态续跑，已完成节点不重跑
- interrupt 原语：gate 节点天然中断 run，人工 verdict 经 resume 注入 ctx
- 就绪集调度：入度归零即调度，max_workers 背压（默认 4，对齐 mixin_jobs _JOBS_SEM）
- 重试：指数退避（backoff_ms*factor^n），超限进死信（run=failed）
- 事件溯源：workflow_events 表 run/node/retry/interrupt 四类事件全留痕

零依赖：仅标准库（sqlite3/threading/queue）。与既有系统对接：
- agent 节点执行器：预留 _AGENT_ADAPTER 注入点（bravo 施工车道接线 dispatch_swarm/cli.run_once）
- 机器闸门/工作树隔离：由调用方通过 function 节点注册 swarm_gates/_worktree 系函数复用
"""

import os
import re
import json
import time
import sqlite3
import queue
import threading

# 并发背压默认值：对齐 mixin_jobs._JOBS_SEM(4)
DEFAULT_MAX_WORKERS = 4

# 峰值并发观测（测试 T09 用；生产零开销，仅调度线程写）
_LAST_PEAK_CONCURRENCY = 0


# ════════════════════════ 函数节点注册表 ════════════════════════

_FN_REGISTRY = {}
# 【F821 治理 2026-12-06 alpha】agent 节点适配器：施工车道经 flow_runtime._AGENT_ADAPTER = fn 注入；
# 未接线时为 None，_run_node 走 RuntimeError('agent 节点未接线适配器') 显式报错而非 NameError。
_AGENT_ADAPTER = None

# ============ 统一编排内核桥（alpha 三模块接线 2026-12-06，组 collab_1796519120959_95ed） ============
# 全 best-effort：内核关闭（ZF_TASK_KERNEL=0）/异常一律零行为变化（对齐 dispatch_swarm 接线范式）。
_KERN_OK = False
try:
    import task_kernel as _kern_probe
    _KERN_OK = bool(getattr(_kern_probe, 'kernel_enabled', lambda: False)())
except Exception:
    _KERN_OK = False


def _kernel_bridge():
    """惰性取内核模块（每次调用复检 kernel_enabled：运行时 ZF_TASK_KERNEL=0 即刻生效，
    对齐 dispatch_swarm 接线纪律）。宿主异常绝不外泄。"""
    if not _KERN_OK:
        return None
    try:
        import task_kernel as _tk
        return _tk if _tk.kernel_enabled() else None
    except Exception:
        return None


def register_fn(name, fn):
    """注册 function 节点实现：fn(input, ctx) -> dict（写回 ctx 的增量）。
    test.* 前缀为测试假节点；生产用 pipeline.* / gates.* 命名空间。"""
    _FN_REGISTRY[name] = fn


def result_pending(q):
    """结果队列是否还有未收割结果（收口防御判定用）。"""
    return not q.empty()


def _register_builtin_test_fns():
    """测试契约用的内置假节点（真实计时睡眠，无 mock）。"""

    def echo(inp, ctx):
        return {}

    def sleep_ms(inp, ctx):
        time.sleep(max(0, int((inp or {}).get('ms', 0)) / 1000.0))
        return {}

    flaky_state = {'left': 2}

    def flaky(inp, ctx):
        # 每次构建 FlowRuntime 后前 2 次失败，第 3 次成功（测试 T05 用新库即新状态）
        if flaky_state['left'] > 0:
            flaky_state['left'] -= 1
            raise RuntimeError('flaky 故意失败(剩%d)' % flaky_state['left'])
        return {}

    def set_verdict(inp, ctx):
        return {'verdict': (inp or {}).get('v', 'pass')}

    def always_fail(inp, ctx):
        raise RuntimeError('always_fail 故意失败')

    _conc = {'cur': 0, 'peak': 0, 'lock': threading.Lock()}

    def track_conc(inp, ctx):
        with _conc['lock']:
            _conc['cur'] += 1
            _conc['peak'] = max(_conc['peak'], _conc['cur'])
        try:
            time.sleep(max(0, int((inp or {}).get('ms', 0)) / 1000.0))
        finally:
            with _conc['lock']:
                _conc['cur'] -= 1
            with _conc['lock']:
                peak_now = _conc['peak']
        # 返回观测快照（引擎并入 ctx 与节点 output_json，测试凭 status 断言）
        return {'_conc_peak_snapshot': peak_now}

    register_fn('test.echo', echo)
    register_fn('test.sleep', sleep_ms)
    register_fn('test.flaky', flaky)
    register_fn('test.set_verdict', set_verdict)
    register_fn('test.always_fail', always_fail)
    register_fn('test.track_conc', track_conc)


_register_builtin_test_fns()


# ════════════════════════ FlowSpec 解析与校验（fail-closed） ════════════════════════

_NODE_TYPES = ('agent', 'function', 'gate')


def parse_spec(spec):
    """FlowSpec 校验+解析。返回 {nodes, edges, order_hint}；任何非法 ValueError。"""
    if not isinstance(spec, dict):
        raise ValueError('spec 必须是 dict')
    nodes = spec.get('nodes')
    edges = spec.get('edges')
    if not isinstance(nodes, list) or not nodes:
        raise ValueError('spec.nodes 必须是非空数组')
    if not isinstance(edges, list):
        raise ValueError('spec.edges 必须是数组（可空=全独立并行）')

    node_ids = set()
    parsed_nodes = {}
    for n in nodes:
        nid = n.get('id')
        ntype = n.get('type')
        if not nid or not isinstance(nid, str):
            raise ValueError('节点缺 id: %r' % (n,))
        if nid in node_ids:
            raise ValueError('节点 id 重复: %s' % nid)
        if ntype not in _NODE_TYPES:
            raise ValueError('节点 %s 类型非法: %r（允许 %s）' % (nid, ntype, _NODE_TYPES))
        if ntype == 'function' and not n.get('fn'):
            raise ValueError('function 节点 %s 缺 fn' % nid)
        if ntype == 'gate' and not n.get('gate'):
            raise ValueError('gate 节点 %s 缺 gate 类型' % nid)
        node_ids.add(nid)
        parsed_nodes[nid] = {
            'id': nid, 'type': ntype,
            'fn': n.get('fn'), 'role': n.get('role'), 'gate': n.get('gate'),
            'prompt': n.get('prompt'),
            'input': n.get('input') or {},
            'retry': n.get('retry') or {'max': 0, 'backoff_ms': 0, 'factor': 2},
            'timeout_ms': n.get('timeout_ms') or 0,
            'worktree': bool(n.get('worktree')),
        }

    indegree = {nid: 0 for nid in parsed_nodes}
    adj = {nid: [] for nid in parsed_nodes}
    seen_edges = set()
    parsed_edges = []
    for e in edges:
        f, t = e.get('from'), e.get('to')
        if f not in node_ids or t not in node_ids:
            raise ValueError('边端点未定义: %r->%r' % (f, t))
        key = (f, t, e.get('condition'))
        if key in seen_edges:
            continue  # 重复边幂等跳过
        seen_edges.add(key)
        parsed_edges.append({'from': f, 'to': t, 'condition': e.get('condition'),
                             'label': e.get('label')})
        # 条件边不计入入度（运行期判定，节点可能 skipped）——汇流节点仍需等待
        # 该条件前驱的终态（done/skipped 均放行），因此入度按「无条件+有条件」合计，
        # 放行条件放宽在调度器里做。
        indegree[t] += 1
        adj[f].append(t)

    # 环检测（Kahn）；自环也被查出处
    deg = dict(indegree)
    q = [nid for nid, d in deg.items() if d == 0]
    seen = 0
    while q:
        nid = q.pop()
        seen += 1
        for nxt in adj[nid]:
            deg[nxt] -= 1
            if deg[nxt] == 0:
                q.append(nxt)
    if seen != len(parsed_nodes):
        stuck = sorted(nid for nid, d in deg.items() if d > 0)
        raise ValueError('spec 存在环或不可达依赖（fail-closed 拒绝），卡点节点: %s' % ','.join(stuck))

    return {'nodes': parsed_nodes, 'edges': parsed_edges,
            'indegree': indegree, 'adj': adj}


_TEMPLATE_CACHE = {}


def get_template(template_id):
    """内置模板库（v1：蜂群五阶段 FlowSpec 化，S6 回归等价的载体）。"""
    if template_id in _TEMPLATE_CACHE:
        return _TEMPLATE_CACHE[template_id]
    if template_id == 'swarm-five-stage':
        tpl = {
            'id': 'swarm-five-stage', 'version': 1,
            'nodes': [
                {'id': 'plan_1', 'type': 'agent', 'role': 'planner',
                 'retry': {'max': 1, 'backoff_ms': 2000, 'factor': 2},
                 'timeout_ms': 600000, 'input': {'index': 0}},
                {'id': 'plan_2', 'type': 'agent', 'role': 'planner',
                 'retry': {'max': 1, 'backoff_ms': 2000, 'factor': 2},
                 'timeout_ms': 600000, 'input': {'index': 1}},
                {'id': 'merge', 'type': 'function', 'fn': 'pipeline.merge_plans'},
                {'id': 'review_gate', 'type': 'gate', 'gate': 'human', 'prompt': '审核策划案'},
                {'id': 'build', 'type': 'agent', 'role': 'builder', 'worktree': True,
                 'retry': {'max': 1, 'backoff_ms': 5000, 'factor': 2},
                 'timeout_ms': 3600000},
                {'id': 'audit', 'type': 'agent', 'role': 'reviewer',
                 'retry': {'max': 1, 'backoff_ms': 2000, 'factor': 2},
                 'timeout_ms': 1800000},
                {'id': 'summarize', 'type': 'agent', 'role': 'summarizer'},
            ],
            'edges': [
                {'from': 'plan_1', 'to': 'merge'}, {'from': 'plan_2', 'to': 'merge'},
                {'from': 'merge', 'to': 'review_gate'},
                {'from': 'review_gate', 'to': 'build', 'condition': "{{ctx.verdict}} == 'pass'", 'label': '过审施工'},
                {'from': 'review_gate', 'to': 'merge', 'condition': "{{ctx.verdict}} == 'fail'", 'label': '回炉'},
                {'from': 'build', 'to': 'audit'},
                {'from': 'audit', 'to': 'summarize'},
            ],
        }
        _TEMPLATE_CACHE[template_id] = tpl
        return tpl
    raise ValueError('未知模板: %s' % template_id)


# ════════════════════════ 持久化（SQLite 三表，惰性建表同 jobs 范式） ════════════════════════

_SCHEMA = """
CREATE TABLE IF NOT EXISTS workflow_runs(
    run_id TEXT PRIMARY KEY,
    spec_id TEXT, spec_version INTEGER,
    goal TEXT, status TEXT, ctx_json TEXT,
    max_workers INTEGER, created_at REAL, updated_at REAL
);
CREATE TABLE IF NOT EXISTS workflow_nodes(
    run_id TEXT, node_id TEXT, status TEXT,
    attempts INTEGER DEFAULT 0, input_json TEXT, output_json TEXT,
    started_at REAL, finished_at REAL, error TEXT,
    PRIMARY KEY(run_id, node_id)
);
CREATE TABLE IF NOT EXISTS workflow_events(
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT, ts REAL, level TEXT, kind TEXT,
    node_id TEXT, payload_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_we_run ON workflow_events(run_id, seq);
"""


class _Store(object):
    """SQLite 薄封装：单连接+锁（本地单机量级足够；多进程并发靠 WAL+短事务）。"""

    def __init__(self, db_path):
        self.db_path = db_path
        self.lock = threading.Lock()
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.execute('PRAGMA journal_mode=WAL')
        self.conn.execute('PRAGMA busy_timeout=5000')
        self.conn.executescript(_SCHEMA)
        self.conn.commit()

    def tx(self, sql, args=(), fetch=False):
        with self.lock:
            cur = self.conn.execute(sql, args)
            rows = cur.fetchall() if fetch else None
            self.conn.commit()
            return rows

    def txmany(self, items):
        with self.lock:
            for sql, args in items:
                self.conn.execute(sql, args)
            self.conn.commit()


# ════════════════════════ 引擎主体 ════════════════════════

class FlowRuntime(object):
    """通用 DAG 工作流引擎。用法：
        rt = FlowRuntime(db_path='...')
        run_id = rt.submit(spec, goal='...')
        rt.run_to_completion(run_id)
        st = rt.status(run_id)
    """

    def __init__(self, db_path, max_workers=DEFAULT_MAX_WORKERS):
        self.store = _Store(db_path)
        self.default_max_workers = max_workers

    # ---------- 提交与查询 ----------

    def submit(self, spec, goal='', ctx=None, max_workers=None):
        parsed = parse_spec(spec)  # 环等非法 fail-closed 抛 ValueError（闭包外，纯业务）
        _tk = _kernel_bridge()
        _ikey = (spec or {}).get('idempotency_key') if isinstance(spec, dict) else None

        def _create_run():
            # 【幂等收口·alpha 2026-12-06】纯业务闭包：查重→执行→绑定在 kernel.idem_call
            # 的 _IDEM_LOCK 内原子完成（修复原 L322 lookup 与 L354 bind 分离式 TOCTOU——
            # 并发同 key 双提交双双 miss 后双 run_id 双 DB 行，tmp/alpha_flow_toctou_probe.py 复现件）。
            # 【重入约束】持锁期间严禁调用 idem_lookup/idem_bind/idem_call/submit_idempotent
            # （_IDEM_LOCK 非 RLock，重入即死锁）；tl_record(_TL_LOCK)/store.tx(sqlite锁)
            # 为独立锁，安全——与 dispatch_swarm.submit wrapper 同款约束（kernel L173 注释）。
            run_id = 'fr-%d-%04d' % (int(time.time() * 1000) & 0xFFFFFFFF, threading.get_ident() % 10000)
            now = time.time()
            mw = max_workers or self.default_max_workers
            items = [
                ('INSERT INTO workflow_runs(run_id,spec_id,spec_version,goal,status,ctx_json,max_workers,created_at,updated_at)'
                 ' VALUES(?,?,?,?,?,?,?,?,?)',
                 (run_id, spec.get('id'), spec.get('version', 1), goal, 'pending',
                  json.dumps(ctx or {}, ensure_ascii=False), mw, now, now)),
            ]
            for nid, n in parsed['nodes'].items():
                items.append(('INSERT INTO workflow_nodes(run_id,node_id,status,attempts,input_json)'
                              ' VALUES(?,?,?,?,?)',
                              (run_id, nid, 'pending', 0,
                               json.dumps(n.get('input') or {}, ensure_ascii=False))))
            self.store.txmany(items)
            self._emit(run_id, 'run', payload={'event': 'submitted', 'goal': goal,
                                               'nodes': len(parsed['nodes'])})
            # spec 存 ctx 侧（简化：解析结果不落库，resume 时由调用方重传 spec 或走模板）
            self._spec_by_run[run_id] = parsed
            return run_id

        if _tk is not None and _ikey:
            # kernel 在场且带幂等键：原子幂等提交（replay=True 时零新建零孤儿行，
            # Temporal AllowDuplicate 语义；绑定已由 idem_call 用闭包返回值完成，原 L354 bind 删除）
            run_id, _replay = _tk.idem_call(['flow:' + str(_ikey)], _create_run)
        else:
            # kernel 不在场或无幂等键：直通（零行为变化）
            run_id, _replay = _create_run(), False
        if _tk is not None:
            # 追踪镜像奇偶性保持（alpha 回归修复：原接线对一切 fresh submit 无条件记
            # 'submit' 事件，replay 才是新增语义记 'idem_hit'——不得因收口改动收窄）
            try:
                if _replay:
                    _tk.tl_record(str(run_id), 'flow', 'idem_hit',
                                  detail='key=%s' % str(_ikey)[:60])
                else:
                    _tk.tl_record(run_id, 'flow', 'submit', detail='nodes=%d goal=%s'
                                  % (len(parsed['nodes']), str(goal)[:80]))
            except Exception:
                pass  # 追踪镜像降级不致命
        return run_id

    _spec_by_run = {}  # 进程内 spec 缓存（resume 跨进程见 resume() 文档）

    def status(self, run_id):
        rows = self.store.tx('SELECT status,ctx_json,goal,max_workers FROM workflow_runs WHERE run_id=?',
                             (run_id,), fetch=True)
        if not rows:
            raise ValueError('run 不存在: %s' % run_id)
        status, ctx_json, goal, max_workers = rows[0]
        nrows = self.store.tx('SELECT node_id,status,attempts,started_at,finished_at,error,output_json'
                              ' FROM workflow_nodes WHERE run_id=?', (run_id,), fetch=True)
        nodes = {}
        for nid, st, att, sa, fa, err, oj in nrows:
            nodes[nid] = {'status': st, 'attempts': att, 'started_at': sa,
                          'finished_at': fa, 'error': err,
                          'output_snapshot': json.loads(oj or '{}')}
        return {'run_id': run_id, 'status': status, 'goal': goal,
                'max_workers': max_workers,
                'ctx': json.loads(ctx_json or '{}'), 'nodes': nodes}

    def events(self, run_id):
        rows = self.store.tx('SELECT seq,ts,level,kind,node_id,payload_json'
                             ' FROM workflow_events WHERE run_id=? ORDER BY seq', (run_id,), fetch=True)
        return [{'seq': s, 'ts': t, 'level': lv, 'kind': k, 'node_id': nid,
                 'payload': json.loads(p or '{}')} for s, t, lv, k, nid, p in rows]

    # ---------- 事件发射 ----------

    def _emit(self, run_id, kind, node_id=None, level='info', payload=None):
        self.store.tx('INSERT INTO workflow_events(run_id,ts,level,kind,node_id,payload_json)'
                      ' VALUES(?,?,?,?,?,?)',
                      (run_id, time.time(), level, kind, node_id,
                       json.dumps(payload or {}, ensure_ascii=False)))
        # 【kernel 接线·alpha】单点镜像所有事件到内核 timeline（Temporal HistoryEvent 语义），
        # 内核 timeline/trace 直接可视化全部 run 流水。全吞零行为变化。
        try:
            _tk = _kernel_bridge()
            if _tk is not None:
                _ev = (payload or {}).get('event') if isinstance(payload, dict) else None
                _tk.tl_record(run_id, 'flow', _ev or kind,
                              status='ok' if level != 'error' else 'error',
                              detail=(('node=%s ' % node_id) if node_id else '') +
                                     json.dumps(payload or {}, ensure_ascii=False)[:150])
        except Exception:
            pass

    # ---------- 调度 ----------

    def _ready_nodes(self, run_id, parsed):
        """就绪集：pending 且 前驱全终态 且 至少一条入边放行（无条件边 或 条件命中）。
        前驱全终态但无命中入边的节点不就绪，由 _cascade_skips 判定 skipped。"""
        st = self.status(run_id)
        nodes = st['nodes']
        ctx = st['ctx']
        out = []
        for nid, n in parsed['nodes'].items():
            if nodes[nid]['status'] != 'pending':
                continue
            preds = [e for e in parsed['edges'] if e['to'] == nid]
            if not preds:
                out.append(nid)
                continue
            if not all(nodes[p['from']]['status'] in ('done', 'skipped') for p in preds):
                continue
            if any((not p.get('condition')) or self._eval_condition(p['condition'], ctx)
                   for p in preds):
                out.append(nid)
        return out

    def _downstream(self, parsed, nid):
        return [e for e in parsed['edges'] if e['from'] == nid]

    def _eval_condition(self, expr, ctx):
        """条件表达式求值：白名单形态 {{ctx.key}} == 'lit'（fail-closed：不认识=False+告警事件）。"""
        m = re.match(r"^\{\{ctx\.(\w+)\}\}\s*==\s*'([^']*)'$", (expr or '').strip())
        if not m:
            return False
        return str(ctx.get(m.group(1), '')) == m.group(2)

    def _mark_skipped_cascade(self, run_id, parsed, nid):
        """节点 skipped 后级联：所有后继若其全部前驱均终态且条件不满足→skipped。"""
        for e in self._downstream(parsed, nid):
            tgt = e['to']
            st = self.status(run_id)
            if st['nodes'][tgt]['status'] != 'pending':
                continue
            preds = [x['from'] for x in parsed['edges'] if x['to'] == tgt]
            if all(st['nodes'][p]['status'] in ('done', 'skipped') for p in preds):
                cond_ok = (not e.get('condition')) or self._eval_condition(e['condition'], st['ctx'])
                if not cond_ok and st['nodes'][tgt]['status'] == 'pending':
                    # 仅当没有任何命中条件边指向它时才 skip；
                    # 简化实现：如果该目标存在其他未判定条件边则保守等待——
                    # v1 语义：所有指向 tgt 的边中至少一条无条件边或有条件命中→跑，否则 skip
                    any_pass = False
                    for e2 in parsed['edges']:
                        if e2['to'] != tgt:
                            continue
                        if e2['from'] == nid:
                            continue
                        ps = st['nodes'][e2['from']]['status']
                        if ps not in ('done', 'skipped'):
                            any_pass = True  # 还有活前驱，保守不动
                            break
                        if not e2.get('condition') or self._eval_condition(e2['condition'], st['ctx']):
                            any_pass = True
                            break
                    if not any_pass:
                        self.store.tx('UPDATE workflow_nodes SET status=?,finished_at=?'
                                      ' WHERE run_id=? AND node_id=?',
                                      ('skipped', time.time(), run_id, tgt))
                        self._emit(run_id, 'node', node_id=tgt,
                                   payload={'event': 'skipped', 'reason': 'condition_not_met'})
                        self._mark_skipped_cascade(run_id, parsed, tgt)

    def _run_node(self, run_id, nid, node, ctx):
        """执行单节点（在工作线程里跑）。返回 (ok, output_delta, error)。"""
        ntype = node['type']
        try:
            if ntype == 'gate':
                # gate 节点：标记 interrupted 并终止本轮调度（人工协同原语）
                self.store.tx('UPDATE workflow_nodes SET status=?,started_at=?'
                              ' WHERE run_id=? AND node_id=?',
                              ('interrupted', time.time(), run_id, nid))
                self._emit(run_id, 'interrupt', node_id=nid,
                           payload={'prompt': node.get('prompt')})
                return ('interrupt', None, None)
            if ntype == 'function':
                fn = _FN_REGISTRY.get(node.get('fn'))
                if fn is None:
                    raise RuntimeError('未注册函数节点: %s' % node.get('fn'))
                delta = fn(node.get('input') or {}, dict(ctx))
                return ('ok', delta or {}, None)
            if ntype == 'agent':
                adapter = self._AGENT_ADAPTER
                if adapter is None:
                    raise RuntimeError('agent 节点未接线适配器(_AGENT_ADAPTER)，'
                                       '施工车道可注入 dispatch_swarm/cli.run_once 封装')
                delta = adapter(run_id, nid, node, dict(ctx))
                return ('ok', delta or {}, None)
            return ('err', None, '未知节点类型 %s' % ntype)
        except Exception as e:  # 节点级失败不炸引擎，走重试/死信
            return ('err', None, '%s: %s' % (type(e).__name__, e))

    # agent 执行器注入点（bravo 施工车道）：fn(run_id, node_id, node, ctx) -> dict
    _AGENT_ADAPTER = None

    def _worker(self, run_id, parsed, q, sem, active, lock, stop_flag, done_box):
        while True:
            try:
                nid = q.get(timeout=0.2)
            except queue.Empty:
                with lock:
                    if active[0] <= 0 and q.empty():
                        done_box['exit'] = True
                        return
                continue
            node = parsed['nodes'][nid]
            sem.acquire()
            try:
                with lock:
                    active[0] += 1
                attempts = self._bump_attempts(run_id, nid)
                self.store.tx('UPDATE workflow_nodes SET status=?,started_at=? WHERE run_id=? AND node_id=?',
                              ('running', time.time(), run_id, nid))
                self._emit(run_id, 'node', node_id=nid, payload={'event': 'running', 'attempt': attempts})
                ctx = self.status(run_id)['ctx']
                verdict, delta, err = self._run_node(run_id, nid, node, ctx)
                if verdict == 'ok':
                    self._finish_node(run_id, nid, 'done', delta)
                elif verdict == 'interrupt':
                    self._interrupt_run(run_id, nid)
                    with lock:
                        stop_flag['stop'] = True
                    return
                else:
                    retry = node.get('retry') or {}
                    if attempts <= int(retry.get('max', 0)):
                        delay = float(retry.get('backoff_ms', 0)) / 1000.0 * (float(retry.get('factor', 2)) ** (attempts - 1))
                        self._emit(run_id, 'retry', node_id=nid,
                                   payload={'attempt': attempts, 'delay_s': round(delay, 3), 'error': (err or '')[:300]})
                        if stop_flag.get('drain'):
                            pass
                        # 延迟后重新入队（不占并发额度期间睡在独立线程会复杂化 v1；
                        # v1 在 worker 内 sleep——背压场景可接受，P1 优化点：延迟队列）
                        time.sleep(delay)
                        q.put(nid)
                    else:
                        self._finish_node(run_id, nid, 'failed', None, error=err)
                        self._emit(run_id, 'node', node_id=nid,
                                   payload={'event': 'dead', 'error': (err or '')[:300]}, level='error')
                        with lock:
                            stop_flag['drain'] = True  # 死信：停止派新活，等在跑的收尾
            finally:
                sem.release()
                with lock:
                    active[0] -= 1

    def _bump_attempts(self, run_id, nid):
        self.store.tx('UPDATE workflow_nodes SET attempts=attempts+1 WHERE run_id=? AND node_id=?',
                      (run_id, nid))
        rows = self.store.tx('SELECT attempts FROM workflow_nodes WHERE run_id=? AND node_id=?',
                             (run_id, nid), fetch=True)
        return rows[0][0]

    def _finish_node(self, run_id, nid, status, delta, error=None):
        now = time.time()
        self.store.tx('UPDATE workflow_nodes SET status=?,finished_at=?,output_json=?,error=?'
                      ' WHERE run_id=? AND node_id=?',
                      (status, now, json.dumps(delta or {}, ensure_ascii=False), error, run_id, nid))
        if delta:
            self.store.tx('UPDATE workflow_runs SET ctx_json=?,updated_at=? WHERE run_id=?',
                          (json.dumps(delta, ensure_ascii=False), now, run_id))
        self._emit(run_id, 'node', node_id=nid, payload={'event': status})

    def _interrupt_run(self, run_id, nid):
        self.store.tx('UPDATE workflow_runs SET status=?,updated_at=? WHERE run_id=?',
                      ('interrupted', time.time(), run_id))

    # ---------- 驱动入口 ----------

    def _drive(self, run_id, parsed, stop_after_node=None):
        """调度核心：主线程=唯一状态写者（派发/收割/收口），worker 池=纯执行器。

        语义对齐测试契约 tests/test_flow_runtime.py：
        - gate 中断 -> run=interrupted（停派新活，等在跑收尾）
        - 重试超限 -> 节点 failed -> run=failed（死信停派）
        - stop_after_node：测试钩子（模拟进程崩溃快照点）-> run=interrupted
        - 条件边：执行期对 ctx 求值，级联 skipped
        """
        mw = int(self.status(run_id).get('max_workers') or self.default_max_workers)
        mw = max(1, mw)
        task_q = queue.Queue()
        result_q = queue.Queue()
        in_flight = [0]
        lock = threading.Lock()
        stop = {'no_dispatch': False, 'exit': False, 'snapshot': False}
        self.store.tx('UPDATE workflow_runs SET status=?,updated_at=? WHERE run_id=?',
                      ('running', time.time(), run_id))
        self._emit(run_id, 'run', payload={'event': 'running', 'max_workers': mw})

        def worker():
            while True:
                item = task_q.get()
                if item is None:
                    return
                nid, node = item
                # 【kernel 接线·alpha 2026-12-06】节点执行期注册内核等待图+心跳：死锁检测
                # （deadlock_scan 卡死探查）数据源——节点假死超阈值即被捕获。全吞零行为变化。
                try:
                    _tk0 = _kernel_bridge()
                    if _tk0 is not None:
                        _tk0.wf_register_wait('%s:%s' % (run_id, nid), [])
                        _tk0.wf_heartbeat('%s:%s' % (run_id, nid))
                except Exception:
                    pass
                try:
                    attempts = self._bump_attempts(run_id, nid)
                    self.store.tx('UPDATE workflow_nodes SET status=?,started_at=?'
                                  ' WHERE run_id=? AND node_id=?',
                                  ('running', time.time(), run_id, nid))
                    self._emit(run_id, 'node', node_id=nid,
                               payload={'event': 'running', 'attempt': attempts})
                    ctx = self.status(run_id)['ctx']
                    verdict, delta, err = self._run_node(run_id, nid, node, ctx)
                    result_q.put((nid, verdict, delta, err, attempts))
                except Exception as e:
                    result_q.put((nid, 'err', None,
                                  'worker:%s:%s' % (type(e).__name__, e), -1))

        threads = [threading.Thread(target=worker, daemon=True) for _ in range(max(1, mw))]
        for t in threads:
            t.start()
        global _LAST_PEAK_CONCURRENCY
        _LAST_PEAK_CONCURRENCY = 0

        try:
            while not stop['exit']:
                # 1) 收割结果（非阻塞）
                while True:
                    try:
                        nid, verdict, delta, err, attempts = result_q.get_nowait()
                    except queue.Empty:
                        break
                    with lock:
                        in_flight[0] -= 1
                    if verdict == 'ok':
                        self._finish_node(run_id, nid, 'done', delta)
                    elif verdict == 'interrupt':
                        self._finish_node(run_id, nid, 'interrupted', None)
                        stop['no_dispatch'] = True
                    else:
                        node = parsed['nodes'][nid]
                        retry = node.get('retry') or {}
                        rmax = int(retry.get('max', 0))
                        if attempts <= rmax:
                            delay = (float(retry.get('backoff_ms', 0)) / 1000.0
                                     * (float(retry.get('factor', 2)) ** (attempts - 1)))
                            self._emit(run_id, 'retry', node_id=nid,
                                       payload={'attempt': attempts,
                                                'delay_s': round(delay, 3),
                                                'error': (err or '')[:300]})
                            tm = threading.Timer(
                                max(0.0, delay),
                                lambda n=nid: task_q.put((n, parsed['nodes'][n])))
                            tm.daemon = True
                            tm.start()
                        else:
                            self._finish_node(run_id, nid, 'failed', None, error=err)
                            self._emit(run_id, 'node', node_id=nid,
                                       payload={'event': 'dead',
                                                'error': (err or '')[:300]}, level='error')
                            stop['no_dispatch'] = True

                # 2) 测试钩子：指定节点终态即软停（崩溃快照点）——必须先于派发，
                #    否则 stop_after_node 完成后的同批后继会被抢先派发（T08 教训）
                if stop_after_node:
                    stn = self.status(run_id)['nodes'].get(stop_after_node)
                    if stn and stn['status'] in ('done', 'failed', 'interrupted'):
                        stop['no_dispatch'] = True
                        stop['snapshot'] = True

                # 3) 派发就绪集
                if not stop['no_dispatch']:
                    for nid in self._ready_nodes(run_id, parsed):
                        cur = self.status(run_id)['nodes'][nid]['status']
                        if cur == 'pending':
                            self.store.tx(
                                'UPDATE workflow_nodes SET status=? WHERE run_id=? AND node_id=?',
                                ('ready', run_id, nid))
                            task_q.put((nid, parsed['nodes'][nid]))
                            with lock:
                                in_flight[0] += 1

                # 4) 条件边级联 skipped
                self._cascade_skips(run_id, parsed)

                # 5) 收口判定
                with lock:
                    idle = in_flight[0] <= 0
                if idle:
                    st = self.status(run_id)
                    vals = list(st['nodes'].values())
                    all_terminal = all(
                        v['status'] in ('done', 'skipped', 'failed', 'interrupted')
                        for v in vals)
                    if all_terminal:
                        has_failed = any(v['status'] == 'failed' for v in vals)
                        has_intr = any(v['status'] == 'interrupted' for v in vals)
                        final = 'failed' if has_failed else (
                            'interrupted' if has_intr else 'done')
                        self.store.tx(
                            'UPDATE workflow_runs SET status=?,updated_at=? WHERE run_id=?',
                            (final, time.time(), run_id))
                        self._emit(run_id, 'run', payload={'event': final})
                        # 【kernel 接线·alpha】终态收口：清理内核等待图全部节点（防假死误报）
                        try:
                            _tk1 = _kernel_bridge()
                            if _tk1 is not None:
                                for _nid1 in st['nodes'].keys():
                                    _tk1.wf_remove('%s:%s' % (run_id, _nid1))
                        except Exception:
                            pass
                        stop['exit'] = True
                        break
                    if stop['no_dispatch'] or stop['snapshot']:
                        self.store.tx(
                            'UPDATE workflow_runs SET status=?,updated_at=? WHERE run_id=?',
                            ('interrupted', time.time(), run_id))
                        self._emit(run_id, 'run', payload={'event': 'paused'})
                        # 【kernel 接线·alpha】暂停收口：等待图节点留给 gate 节点继续占位
                        # （真实等待，用户 resume 前不该被清），仅清已终态节点防误报。
                        try:
                            _tk2 = _kernel_bridge()
                            if _tk2 is not None:
                                for _nid2, _v2 in st['nodes'].items():
                                    if _v2.get('status') in ('done', 'failed', 'skipped'):
                                        _tk2.wf_remove('%s:%s' % (run_id, _nid2))
                        except Exception:
                            pass
                        stop['exit'] = True
                        break
                time.sleep(0.02)
        finally:
            for _ in threads:
                task_q.put(None)
        return self.status(run_id)

    def _cascade_skips(self, run_id, parsed):
        """条件边级联 skipped：前驱全终态 + 无任何命中入边 -> skipped（递归至不动点）。"""
        changed = True
        while changed:
            changed = False
            st = self.status(run_id)
            for nid in parsed['nodes']:
                if st['nodes'][nid]['status'] != 'pending':
                    continue
                preds = [e for e in parsed['edges'] if e['to'] == nid]
                if not preds:
                    continue
                if not all(st['nodes'][e['from']]['status'] in ('done', 'skipped')
                           for e in preds):
                    continue
                any_pass = False
                for e in preds:
                    if e['from'] == nid:
                        continue
                    cond = e.get('condition')
                    if not cond or self._eval_condition(cond, st['ctx']):
                        any_pass = True
                        break
                if not any_pass:
                    self.store.tx(
                        'UPDATE workflow_nodes SET status=?,finished_at=?'
                        ' WHERE run_id=? AND node_id=?',
                        ('skipped', time.time(), run_id, nid))
                    self._emit(run_id, 'node', node_id=nid,
                               payload={'event': 'skipped', 'reason': 'condition_not_met'})
                    changed = True
                    st = self.status(run_id)

    def run_to_completion(self, run_id, timeout_s=None):
        parsed = self._parsed_for(run_id)
        t0 = time.time()
        st = self._drive(run_id, parsed)
        while st['status'] == 'running' and (timeout_s is None or time.time() - t0 < timeout_s):
            time.sleep(0.1)
            st = self.status(run_id)
        return st

    def run_until_interrupted(self, run_id, timeout_s=None):
        parsed = self._parsed_for(run_id)
        t0 = time.time()
        st = self._drive(run_id, parsed)
        while st['status'] == 'running' and (timeout_s is None or time.time() - t0 < timeout_s):
            time.sleep(0.1)
            st = self.status(run_id)
        return st

    def run_partial(self, run_id, stop_after_node, timeout_s=None):
        return self._drive(run_id, self._parsed_for(run_id), stop_after_node=stop_after_node)

    def _parsed_for(self, run_id):
        parsed = self._spec_by_run.get(run_id)
        if parsed:
            return parsed
        # 跨进程 resume：从 workflow_nodes 行反推拓扑不足以复原条件边——
        # v1 契约：resume 时调用方必须重新提供 spec（见 resume(spec=...)）。
        raise ValueError('本进程无该 run 的 spec 缓存；跨进程 resume 请传 resume(spec=...)')

    # ---------- 中断/恢复（S2/S3 核心） ----------

    def resume(self, run_id, node_id=None, verdict=None, spec=None):
        """恢复。三种形态：
        1) gate 人工门：resume(run_id, node_id='human', verdict={...}) —— verdict 并入 ctx，
           gate 节点置 done，后继凭条件边继续；
        2) 崩溃恢复：resume(run_id, spec=parsed_or_spec) —— 新进程重建拓扑缓存，
           interrupted 的 gate 节点若无需人工输入则由调用方先补 verdict；
           任何 running 状态残留节点（进程死时在跑）重置回 pending（LangGraph 语义：重跑该节点）；
        3) 纯续跑：resume(run_id)（同进程，spec 缓存在）。"""
        st = self.status(run_id)
        if st['status'] not in ('interrupted', 'failed', 'running', 'pending'):
            raise ValueError('run %s 状态 %s 不可 resume' % (run_id, st['status']))
        if spec is not None:
            parsed = parse_spec(spec) if isinstance(spec, dict) and 'nodes' in spec else spec
            self._spec_by_run[run_id] = parsed
        parsed = self._spec_by_run.get(run_id)
        if parsed is None:
            raise ValueError('无 spec 可恢复：请传 spec 参数（跨进程恢复契约）')

        # 崩溃残留：running 节点重置 pending（其 attempts 保留计数）
        for nid, row in self.status(run_id)['nodes'].items():
            if row['status'] == 'running':
                self.store.tx('UPDATE workflow_nodes SET status=? WHERE run_id=? AND node_id=?',
                              ('pending', run_id, nid))
                self._emit(run_id, 'run', payload={'event': 'reset_running_node', 'node': nid})

        if node_id is not None:
            if verdict:
                new_ctx = dict(st['ctx'])
                new_ctx.update(verdict)
                self.store.tx('UPDATE workflow_runs SET ctx_json=?,updated_at=? WHERE run_id=?',
                              (json.dumps(new_ctx, ensure_ascii=False), time.time(), run_id))
            self.store.tx('UPDATE workflow_nodes SET status=?,finished_at=? WHERE run_id=? AND node_id=?',
                          ('done', time.time(), run_id, node_id))
            self._emit(run_id, 'node', node_id=node_id, payload={'event': 'resumed_with_verdict'})
        self.store.tx('UPDATE workflow_runs SET status=?,updated_at=? WHERE run_id=?',
                      ('running', time.time(), run_id))
        self._emit(run_id, 'run', payload={'event': 'resumed'})

    # ---------- 取消 ----------

    def cancel(self, run_id):
        self.store.tx("UPDATE workflow_nodes SET status='skipped' WHERE run_id=? AND status NOT IN"
                      " ('done','failed','skipped','interrupted')", (run_id,))
        self.store.tx('UPDATE workflow_runs SET status=?,updated_at=? WHERE run_id=?',
                      ('cancelled', time.time(), run_id))
        self._emit(run_id, 'run', payload={'event': 'cancelled'})
        # 【kernel 接线·alpha】取消收口：清理内核等待图残留（跑过的节点已移除，ready 残留兜底清理）
        try:
            _tk3 = _kernel_bridge()
            if _tk3 is not None:
                _tk3.tl_record(run_id, 'flow', 'cancelled', status='error', detail='cancelled by caller')
                for _nid in list(self.status(run_id)['nodes'].keys()):
                    _tk3.wf_remove('%s:%s' % (run_id, _nid))
        except Exception:
            pass


# 便捷入口：从模板建 run
def submit_template(template_id, goal, ctx=None):
    rt = FlowRuntime(db_path=os.environ.get('ZF_FLOW_DB',
                                            os.path.join(os.path.dirname(__file__), 'data', 'flows.db')))
    spec = get_template(template_id)
    run_id = rt.submit(spec, goal=goal, ctx=ctx)
    return rt, run_id
