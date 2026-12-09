# -*- coding: utf-8 -*-
"""server/task_kernel.py - 统一任务编排内核（swarm/crew/employee/flow 单一收口）。

世界级对标（2026-12-06 组调研）：
- Temporal:  任务 ID 复用策略（AllowDuplicate）-> submit_idempotent 幂等提交
- Celery:    worker prefetch / 并发上限 -> InFlightGate 背压闸
- Airflow:   pool 槽位 -> InFlightGate.shared；SLA miss -> deadlock_scan 卡死探查
- LangGraph: checkpointer 断点恢复 -> 复用 dispatch_swarm.resume（内核不重复造）
- K8s Lease: TTL 租约 + 过期回收 -> LeaseManager（本仓首创补齐，旧 _LEASES 无 TTL）

四条主干职责（零第三方依赖，纯标准库）：
1. normalize_task(s): 任务参数 schema 化（v1 唯一真源，Kahn 环检测收口）
2. submit_idempotent: 幂等提交（同 idempotency_key 窗口内重放返回原 batch_id）
3. InFlightGate: 全局并发背压闸（reject/queue 双模式，进程级单例）
4. LeaseManager: 统一写租约（TTL 过期回收 + 心跳续约 + 统一 API）
5. deadlock_scan: 运行时死锁检测（等待图找环 + 无心跳卡死探查）
6. timeline: 编排层事件时间线（可视化追踪统一收口）

设计约束：
- 内核不负责执行（执行归各自宿主），只收口「提交-背压-租约-死锁-追踪」横切面。
- 最小侵入：宿主 try-import 桥接；ZF_TASK_KERNEL=0 一键旁路（零回归兜底）。
- 线程安全：公开方法可多线程并发调用；锁粒度最小、无嵌套获取（防重入死锁）。
"""
import os
import time
import threading

# ============ schema v1：任务参数唯一真源 ============

SCHEMA_VERSION = 1

# 字段规格：字段名 -> (类型元组, 默认值, 最大长度/元素上限, 必需, 说明)
_TASK_FIELDS = {
    'goal':            ((str,), '', 20000, True,  '任务目标（自然语言）'),
    'context':         ((str,), '', 60000, False, '附加上下文'),
    'track':           ((str,), 'auto', 16, False, '模型赛道 auto/code/web/doc/...'),
    'model_name':      ((str,), '', 64, False, '指定模型名（空=自动选路）'),
    'allowed_tools':   ((list,), None, 200, False, '工具白名单 list[str]，None=全量'),
    'depends_on':      ((list,), [], 20, False, '依赖业务序号（1 起整数列表）'),
    'idempotency_key': ((str,), '', 128, False, '幂等键（同键重提交返回原批次）'),
    'max_retries':     ((int,), 2, 4, False, '重试次数上限（0=禁用）'),
    'priority':        ((str,), 'normal', 8, False, '优先级 normal/high/low'),
    'timeout_s':       ((int,), 0, 86400, False, '任务超时秒（0=宿主默认）'),
    'trace_id':        ((str,), '', 64, False, '追踪 ID（空=宿主生成）'),
    'lease_paths':     ((list,), [], 20, False, '写目标路径清单（统一租约）'),
}

_ALLOWED_PRIORITIES = ('high', 'normal', 'low')


def _idx(i):
    return i if i is not None else '?'


def normalize_task(raw, index=None):
    """任意来源的任务 dict 归一化为 schema v1。返回 (task, warnings)。
    非法（goal 缺失空、depends_on 非整数/越界、priority 未知回落并告警）-> ValueError/告警。"""
    if not isinstance(raw, dict):
        raise ValueError('任务 #%s 必须是 dict，收到 %s' % (_idx(index), type(raw).__name__))
    task = {}
    warnings = []
    for name, spec in _TASK_FIELDS.items():
        types, default, maxlen, required, _desc = spec
        v = raw.get(name)
        if v is None or v == '':
            if required:
                raise ValueError('任务 #%s 缺少必需字段 %s' % (_idx(index), name))
            task[name] = default
            continue
        if not isinstance(v, types):
            if isinstance(v, str) and int in types:
                try:
                    v = int(v.strip())
                except (TypeError, ValueError):
                    raise ValueError('任务 #%s 字段 %s 需要整数，收到 %r' % (_idx(index), name, v))
            elif isinstance(v, (int, float)) and str in types:
                v = str(v)
            elif not isinstance(v, list):
                v = [v]
            warnings.append('字段 %s 类型自动转换' % name)
        if isinstance(v, str):
            if len(v) > maxlen:
                v = v[:maxlen]
                warnings.append('字段 %s 超长截断至 %d' % (name, maxlen))
        elif isinstance(v, list):
            v = [str(x) for x in v if str(x).strip()][:maxlen]
        if name == 'priority' and v not in _ALLOWED_PRIORITIES:
            v = 'normal'
            warnings.append('priority 非法值 %r 回落 normal' % v)
        if name == 'depends_on':
            ds = []
            for d in v:
                try:
                    dn = int(d)
                except (TypeError, ValueError):
                    raise ValueError('任务 #%s depends_on 含非整数 %r' % (_idx(index), d))
                if dn < 1:
                    raise ValueError('任务 #%s depends_on 序号必须 >= 1，收到 %d' % (_idx(index), dn))
                ds.append(dn)
            v = sorted(set(ds))
        task[name] = v
    for k in raw.keys():
        if k not in _TASK_FIELDS:
            warnings.append('未知键 %s 已丢弃' % k)
    task['schema_version'] = SCHEMA_VERSION
    return task, warnings


def normalize_tasks(raw_list):
    """批量归一化 + 跨任务 depends_on 边界复检 + Kahn 环检测（fail-closed，任一非法整体拒）。
    返回 (tasks, warnings)。"""
    if not isinstance(raw_list, list) or not raw_list:
        raise ValueError('tasks 不能为空')
    tasks, warnings = [], []
    for i, raw in enumerate(raw_list):
        t, w = normalize_task(raw, index=i + 1)
        tasks.append(t)
        warnings.extend(w)
    n = len(tasks)
    for i, t in enumerate(tasks):
        for d in t['depends_on']:
            if d > n:
                raise ValueError('任务 #%d depends_on 序号 %d 越界（本批共 %d 个任务）' % (i + 1, d, n))
            if d == i + 1:
                raise ValueError('任务 #%d 依赖自身' % (i + 1))
    deps = {}
    for i, t in enumerate(tasks):
        if t['depends_on']:
            deps[i + 1] = t['depends_on']
    if deps:
        indeg = dict((no, len(ds)) for no, ds in deps.items())
        succs = {}
        for no, ds in deps.items():
            for d in ds:
                succs.setdefault(d, []).append(no)
        q = [k for k in range(1, n + 1) if indeg.get(k, 0) == 0]
        seen = 0
        while q:
            no = q.pop()
            seen += 1
            for s in succs.get(no, []):
                indeg[s] -= 1
                if indeg[s] == 0:
                    q.append(s)
        if seen < n:
            cyc = sorted(no for no, dg in indeg.items() if dg > 0)
            raise ValueError('依赖成环，涉及任务序号: %s' % cyc)
    return tasks, warnings


# ============ 幂等提交（Temporal AllowDuplicate 语义） ============

_IDEM_LOCK = threading.Lock()
_IDEM = {}  # idempotency_key -> {'batch_id':..., 'ts':...}
_IDEM_TTL = max(60, int(os.environ.get('ZF_KERNEL_IDEM_TTL', '3600') or '3600'))
_IDEM_MAX = max(100, int(os.environ.get('ZF_KERNEL_IDEM_MAX', '2000') or '2000'))


def _gc_idem_locked(now=None):
    """幂等表 GC：过期清理 + 容量上限（最旧先出）。必须在持 _IDEM_LOCK 时调用。"""
    now = now or time.time()
    for k in [k for k, v in _IDEM.items() if (now - v['ts']) >= _IDEM_TTL]:
        _IDEM.pop(k, None)
    while len(_IDEM) > _IDEM_MAX:
        oldest = min(_IDEM, key=lambda k: _IDEM[k]['ts'])
        _IDEM.pop(oldest, None)


def idem_call(keys, fn, *args):
    """幂等执行原语（2026-12-06 交叉复审后补）：_IDEM_LOCK 内「查重→执行→绑定」原子完成。
    keys: 幂等键列表（str，空列表=不幂等直接执行）；fn 首次执行，返回值作为登记 id。
    返回 (result, replay)：replay=True 表示命中窗口内同 key（result=原登记 id，fn 未执行）。
    【重入约束】fn 持锁期间严禁调用 idem_lookup/idem_bind/idem_call/submit_idempotent
    （_IDEM_LOCK 非 RLock，重入即死锁）——调用方闭包必须保持纯业务。
    宿主接线范例见 dispatch_swarm.submit（wrapper 闭包收口，取代分离式 lookup/bind），
    flow_runtime 等其余宿主按同模式改造（alpha 车道进行中）。"""
    keys = [str(k) for k in (keys or []) if k]
    if not keys:
        return fn(*args), False
    with _IDEM_LOCK:  # 查重→执行→登记全程持锁，check-then-act 不再可分割
        now = time.time()
        _gc_idem_locked(now)
        for k in keys:
            hit = _IDEM.get(k)
            if hit and (now - hit['ts']) < _IDEM_TTL:
                return hit['batch_id'], True
        result = fn(*args)
        _gc_idem_locked()
        ts = time.time()
        for k in keys:
            _IDEM[k] = {'batch_id': result, 'ts': ts}
        return result, False


def submit_idempotent(fn_submit, tasks, model_name=None, shared_context='', allowed_tools=None):
    """幂等提交：tasks 任一任务带 idempotency_key 即启用。
    返回 (batch_id, replay)。replay=True 表示窗口内同 key 重放命中原批次，宿主零执行。
    内部走 idem_call 原语（查重→执行→绑定原子，2026-12-06 交叉复审后统一收口）。
    【修复 2026-12-06 alpha复审/严重】fn_submit 全程持 _IDEM_LOCK；
    dispatch_swarm L1624 接线已审计无重入。"""
    keys = []
    for t in (tasks or []):
        k = (t or {}).get('idempotency_key') if isinstance(t, dict) else None
        if k:
            keys.append(str(k))
    if not keys:
        return fn_submit(tasks, model_name, shared_context, allowed_tools), False
    return idem_call(keys, fn_submit, tasks, model_name, shared_context, allowed_tools)


def idem_bind(keys, batch_id):
    """宿主提交成功后绑定幂等键 -> batch_id（submit_idempotent 的宿主侧等价物）。"""
    if not keys:
        return 0
    with _IDEM_LOCK:
        _gc_idem_locked()
        n = 0
        for k in keys:
            if k:
                _IDEM[str(k)] = {'batch_id': str(batch_id), 'ts': time.time()}
                n += 1
    return n


def idem_lookup(key):
    """查幂等键当前绑定（只读不绑定）。返回 batch_id 或 None。"""
    with _IDEM_LOCK:
        _gc_idem_locked()
        hit = _IDEM.get(str(key))
        return hit['batch_id'] if hit else None


def idem_forget(key):
    """解除幂等绑定（宿主批次被 GC 后允许同 key 重提交）。"""
    with _IDEM_LOCK:
        return bool(_IDEM.pop(str(key), None))


# ============ 背压闸 InFlightGate（Celery prefetch / Airflow pool 语义） ============

class InFlightGate(object):
    """并发背压闸：超上限 acquire 拒单（reject，fail-closed）或排队（queue）。
    进程级按 name 单例（shared），多宿主共享同一池防总洪水。"""

    _REGISTRY = {}
    _REG_LOCK = threading.Lock()

    def __init__(self, name='default', max_concurrency=None, mode='reject'):
        self.name = name
        mx = max_concurrency if max_concurrency else int(os.environ.get('ZF_KERNEL_GATE_MAX', '16') or '16')
        self.max = max(1, int(mx))
        self.mode = mode
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._inflight = 0
        self._waiters = 0

    @classmethod
    def shared(cls, name='default', max_concurrency=None):
        with cls._REG_LOCK:
            g = cls._REGISTRY.get(name)
            if not g:
                g = cls(name=name, max_concurrency=max_concurrency)
                cls._REGISTRY[name] = g
            elif max_concurrency and int(max_concurrency) != g.max:
                g.resize(max_concurrency)
            return g

    def acquire(self, timeout=None):
        """拿槽位。reject 模式超载返回 False；queue 模式最多等 timeout 秒（None=轮询等待）。"""
        deadline = (time.time() + timeout) if timeout else None
        with self._cond:
            if self.mode == 'reject':
                if self._inflight >= self.max:
                    return False
                self._inflight += 1
                return True
            self._waiters += 1
            try:
                while self._inflight >= self.max:
                    if deadline is not None:
                        remaining = deadline - time.time()
                        if remaining <= 0:
                            return False
                        self._cond.wait(remaining)
                    else:
                        self._cond.wait(0.5)
                self._inflight += 1
                return True
            finally:
                self._waiters -= 1

    def release(self):
        with self._cond:
            if self._inflight > 0:
                self._inflight -= 1
            if self._waiters > 0:
                self._cond.notify()

    def resize(self, max_concurrency):
        with self._cond:
            self.max = max(1, int(max_concurrency))
            self._cond.notify_all()

    def hit(self):
        """观测计数（不受 max 限制，纯仪表）：宿主默认观测模式用，enforce 模式用 acquire。"""
        with self._cond:
            self._inflight += 1

    def try_acquire(self):
        """零等待拿槽位：reject 模式超载立即 False；queue 模式仅当有空闲槽位才 True。
        【补 2026-12-06 alpha复审/缺陷4】此前 dispatch_swarm L1646 enforce 分支调用本方法
        而 GATE 无此方法，AttributeError 被 L1651 except 静默吞掉——背压拒单从未生效。
        接线调用点零改动。"""
        with self._cond:
            if self._inflight >= self.max:
                return False
            self._inflight += 1
            return True

    def stats(self):
        with self._cond:
            return {'name': self.name, 'max': self.max, 'inflight': self._inflight,
                    'waiters': self._waiters, 'mode': self.mode}


# ============ 统一租约 LeaseManager（K8s Lease/TTL 语义） ============

_LEASE_LOG = None


def _lease_logger():
    global _LEASE_LOG
    if _LEASE_LOG is None:
        try:
            from util_log import get_logger
            _LEASE_LOG = get_logger('task_kernel')
        except Exception:
            _LEASE_LOG = False
    return _LEASE_LOG


def _norm_path(p):
    """租约键归一化：反斜杠统一+小写。
    【修复 2026-12-06 alpha复审】原 lstrip('./') 按字符剥，'.env'→'env'、'../x'→'x'，
    不同文件租约键碰撞（复审探针实锤）。改为只剥完整 './' 前缀单元（重复前缀逐层剥），
    '.env'、'../x' 等不再变形。"""
    s = str(p or '').replace('\\', '/').strip().lower()
    while s.startswith('./'):
        s = s[2:]
    return s


class LeaseManager(object):
    """统一写租约：acquire 原子（同组全拿或全不拿）、TTL 过期自动回收、
    renew 心跳续约（活任务不被误回收）、release 兼容全释放语义。"""

    def __init__(self, ttl_s=None):
        ttl = ttl_s if ttl_s else int(os.environ.get('ZF_KERNEL_LEASE_TTL', '1800') or '1800')
        self.ttl = max(30, int(ttl))
        self._lock = threading.Lock()
        self._leases = {}  # path -> {'holder': 'batch:task', 'ts': float, 'prio': str}
        self._expired_count = 0

    def acquire(self, holder, paths, priority='normal'):
        """登记租约，返回 (ok, conflicts)。ok=False 时全部未登记（原子）。"""
        if not paths:
            return True, []
        holder_key = str(holder)
        paths = [_norm_path(p) for p in paths if str(p).strip()]
        if not paths:
            return True, []
        now = time.time()
        with self._lock:
            self._expire_locked(now)
            conflicts = []
            for p in paths:
                cur = self._leases.get(p)
                if cur and cur['holder'] != holder_key:
                    conflicts.append({'path': p, 'holder': cur['holder'],
                                      'age_s': round(now - cur['ts'], 1), 'preemptable': False})
            if conflicts:
                return False, conflicts
            for p in paths:
                cur = self._leases.get(p)
                if cur and cur['holder'] == holder_key:
                    cur['ts'] = now  # 续约语义
                    cur['prio'] = priority
                else:
                    self._leases[p] = {'holder': holder_key, 'ts': now, 'prio': priority}
            return True, []

    def renew(self, holder, paths):
        """心跳续约：刷新持有路径的 ts。返回续约成功的路径数。"""
        holder_key = str(holder)
        now = time.time()
        with self._lock:
            n = 0
            for p in (paths or []):
                cur = self._leases.get(_norm_path(p))
                if cur and cur['holder'] == holder_key:
                    cur['ts'] = now
                    n += 1
            return n

    def release(self, holder, paths=None):
        """释放租约。paths=None 释放该 holder 全部（兼容旧 _lease_release 语义）。"""
        holder_key = str(holder)
        with self._lock:
            if paths is None:
                freed = [p for p, v in self._leases.items() if v['holder'] == holder_key]
                for p in freed:
                    self._leases.pop(p, None)
                return freed
            n = 0
            for p in (paths or []):
                cur = self._leases.get(_norm_path(p))
                if cur and cur['holder'] == holder_key:
                    self._leases.pop(_norm_path(p), None)
                    n += 1
            return n

    def _expire_locked(self, now):
        """TTL 过期回收（killed worker 不再永久占锁）。持 self._lock 调用。"""
        for p in list(self._leases.keys()):
            cur = self._leases[p]
            if (now - cur['ts']) > self.ttl:
                self._leases.pop(p, None)
                self._expired_count += 1
                lg = _lease_logger()
                if lg:
                    try:
                        lg.info('[lease-expired] path=%s holder=%s age>ttl=%ds TTL回收' % (p, cur['holder'], self.ttl))
                    except Exception:
                        pass

    def scan(self):
        """过期扫描 + 当前租约快照（死锁检测/看板用）。"""
        now = time.time()
        with self._lock:
            self._expire_locked(now)
            out = []
            for p, v in sorted(self._leases.items()):
                out.append({'path': p, 'holder': v['holder'],
                            'age_s': round(now - v['ts'], 1), 'prio': v.get('prio', 'normal')})
            return out

    def stats(self):
        with self._lock:
            return {'ttl_s': self.ttl, 'active': len(self._leases),
                    'expired_total': self._expired_count}


LEASES = LeaseManager()


# ============ 旧 _LEASES 迁移桥（shadow 双写观察 -> on 内核为准 -> off 纯旧表） ============

_BRIDGE = {'mode': os.environ.get('ZF_KERNEL_LEASE_BRIDGE', 'shadow').strip().lower(),
           'mismatch': 0}


def bridge_acquire(batch_id, task_id, targets, priority='normal'):
    """dispatch_swarm._lease_acquire 的桥接版（只被宿主网关调用）：
    shadow=双写双读比对（返回旧表结果，零行为变化，mismatch 计数观察）；
    on=内核为准（旧表仅作镜像）；off=纯旧表。
    递归审计：此处只调 dispatch_swarm._lease_acquire_legacy / _lease_release_legacy，
    绝不调宿主网关函数 _lease_acquire/_lease_release（否则无限递归）。"""
    import dispatch_swarm as _ds
    ok_old, conf_old = _ds._lease_acquire_legacy(batch_id, task_id, targets)
    if _BRIDGE['mode'] == 'off':
        return ok_old, conf_old
    ok_k, conf_k = LEASES.acquire('%s:%s' % (batch_id, task_id), targets, priority=priority)
    if bool(ok_old) != bool(ok_k):
        _BRIDGE['mismatch'] += 1
    if _BRIDGE['mode'] == 'on':
        if not ok_k and ok_old:
            _ds._lease_release_legacy(batch_id, task_id)  # 内核为准：回滚旧表镜像
        if ok_k:
            return True, []
        return False, conf_k
    return ok_old, conf_old


def bridge_release(batch_id, task_id):
    import dispatch_swarm as _ds
    _ds._lease_release_legacy(batch_id, task_id)
    if _BRIDGE['mode'] in ('on', 'shadow'):
        LEASES.release('%s:%s' % (batch_id, task_id))


# ============ 死锁检测 deadlock_scan（等待图找环 + 卡死探查） ============

_WFG_LOCK = threading.Lock()
_WAIT_GRAPH = {}  # node_id -> set(等待的 node_id)
_NODE_TS = {}     # node_id -> 最近心跳时间
DEADLOCK_STUCK_S = max(60, int(os.environ.get('ZF_KERNEL_STUCK_S', '1800') or '1800'))


def wf_register_wait(node_id, waits_on):
    """注册等待边：node_id 等待 waits_on（list）。空清单=清除出边（就绪）。"""
    with _WFG_LOCK:
        nid = str(node_id)
        if waits_on:
            _WAIT_GRAPH[nid] = set(str(x) for x in waits_on)
        else:
            _WAIT_GRAPH.pop(nid, None)
        _NODE_TS[nid] = time.time()


def wf_heartbeat(node_id):
    """节点活动心跳（卡死探查；worker tick 时顺手调用）。"""
    with _WFG_LOCK:
        _NODE_TS[str(node_id)] = time.time()


def wf_remove(node_id):
    with _WFG_LOCK:
        nid = str(node_id)
        _WAIT_GRAPH.pop(nid, None)
        _NODE_TS.pop(nid, None)


def deadlock_scan():
    """死锁扫描：①等待图 DFS 三色找环（真死锁）②无心跳超阈值节点（准卡死）。
    纯只读（快照后锁外计算），随时可调。"""
    now = time.time()
    with _WFG_LOCK:
        graph = dict((k, set(v)) for k, v in _WAIT_GRAPH.items())
        ts = dict(_NODE_TS)
    cycles = []
    WHITE, GRAY, BLACK = 0, 1, 2
    color = dict((k, WHITE) for k in graph)
    for start in graph:
        if color.get(start, WHITE) != WHITE:
            continue
        # 迭代式 DFS，栈元素 = (node, 邻居迭代器)
        # 【修复 2026-12-06 alpha复审/严重】弹栈时 node 回退 WHITE（原实现弹栈即 BLACK）：
        # 黑色节点被后续起点/树枝重访时被直接跳过，漏检经由不同树枝共享节点组成的第二环
        # （复审探针：C→D/D→C 双环只报一环）。回溯清灰后共享节点可被再次展开，
        # 逐 start 枚举 + 原始序列去重（环的旋转按复审口径视为独立发现）。
        # 全部初等环的完备枚举属 Johnson 算法范畴；死锁判定只需 cycles 非空，
        # 本实现对常见编排等待图（<500 节点）可枚举到全部回边环。
        stack = [(start, iter(sorted(graph.get(start, ()))))]
        color[start] = GRAY
        path = [start]
        pos_in_path = {start: 0}
        while stack:
            node, it = stack[-1]
            advanced = False
            for nxt in it:
                if nxt not in graph:
                    continue  # 等待目标未注册（跨宿主），不入环检测
                c = color.get(nxt, WHITE)
                if c == GRAY:
                    # 回边 -> 环 = path 中从 nxt 起的子路径 + nxt 收尾
                    i = pos_in_path.get(nxt, 0)
                    cyc = path[i:] + [nxt]
                    if cyc not in cycles:
                        cycles.append(cyc)
                    advanced = False
                    break
                if c == WHITE:
                    color[nxt] = GRAY
                    pos_in_path[nxt] = len(path)
                    path.append(nxt)
                    stack.append((nxt, iter(sorted(graph.get(nxt, ())))))
                    advanced = True
                    break
            if not advanced:
                stack.pop()
                color[node] = WHITE  # 回溯清灰：允许后续树枝重访（双环漏检修复核心）
                if path:
                    path.pop()
        # path 残留清理（pos_in_path 只在环检测用，无需精确）
    stuck = []
    for k, v in ts.items():
        idle = now - v
        if idle > DEADLOCK_STUCK_S:
            stuck.append({'id': k, 'idle_s': round(idle, 1)})
    stuck.sort(key=lambda x: -x['idle_s'])
    return {'cycles': cycles, 'stuck': stuck, 'nodes': len(graph)}


# ============ 追踪时间线（编排层事件统一收口） ============

_TL_LOCK = threading.Lock()
_TL = {}  # trace_id -> list[event]（容量封顶 500/trace，trace 数封顶 500）


def tl_record(trace_id, kind, name, status='ok', detail=''):
    """记录编排层事件（既有 trace_core 的宿主继续用 trace_core，不冲突）。"""
    if not trace_id:
        return
    with _TL_LOCK:
        if len(_TL) > 500 and str(trace_id) not in _TL:
            # trace 数封顶：淘汰最旧 trace
            old_k = min(_TL, key=lambda k: _TL[k][0]['ts'] if _TL[k] else 0)
            _TL.pop(old_k, None)
        lst = _TL.setdefault(str(trace_id), [])
        lst.append({'ts': time.time(), 'kind': str(kind), 'name': str(name)[:200],
                    'status': str(status), 'detail': str(detail)[:500]})
        if len(lst) > 500:
            del lst[:-500]


def tl_get(trace_id, limit=200):
    with _TL_LOCK:
        lst = _TL.get(str(trace_id)) or []
        return list(lst[-limit:])


def timeline(trace_id):
    """渲染可读时间线文本（编排事件流水，贴对话/看板即用）。"""
    evs = tl_get(trace_id)
    if not evs:
        return '(无事件) trace=%s' % trace_id
    lines = ['[timeline %s] %d 条事件' % (trace_id, len(evs))]
    for e in evs:
        lines.append('%s [%s] %s -> %s%s' % (
            time.strftime('%H:%M:%S', time.localtime(e['ts'])),
            e['kind'], e['name'], e['status'],
            (' | ' + e['detail']) if e['detail'] else ''))
    return '\n'.join(lines)


# ============ 宿主健康总览（看板/doctor 接入点） ============

def kernel_stats():
    """一键总览：闸/租约/幂等/等待图/桥接/时间线。看板与 doctor 接这一个就够。"""
    with _IDEM_LOCK:
        idem_n = len(_IDEM)
    return {
        'schema_version': SCHEMA_VERSION,
        'gate': GATE.stats(),
        'leases': LEASES.stats(),
        'lease_snapshot': LEASES.scan()[:20],
        'idempotency': {'keys': idem_n, 'ttl_s': _IDEM_TTL, 'max': _IDEM_MAX},
        'wait_graph': deadlock_scan(),
        'bridge': {'mode': _BRIDGE['mode'], 'mismatch': _BRIDGE['mismatch']},
        'timeline_traces': len(_TL),
    }


def kernel_enabled():
    """宿主总开关：ZF_TASK_KERNEL=0/false/no/off 时宿主全走旧路径（零回归兜底）。"""
    return os.environ.get('ZF_TASK_KERNEL', '1').strip().lower() not in ('0', 'false', 'no', 'off')


# 模块级共享实例（宿主桥接用）
GATE = InFlightGate.shared('task_kernel')
