# -*- coding: utf-8 -*-
"""
dispatch_swarm.py - 对话内并发子任务派发（蜂群）—— 单文件真源（20261123 exec 拆分还原）

原文件曾按行段拆为 dispatch_swarm_infra / dispatch_swarm_tasks 两段、
由门面 exec 拼接（旧"单文件≤300行"指标产物）。20261123 按策划案
Phase 0.2 按原加载顺序拼回本文件，语义零变化。
分段原文件归档于 archive/exec拆分还原备份-20261123/。
"""

# -*- coding: utf-8 -*-
# 拆分分段模块：由原 dispatch_swarm.py 按行段【无改动】切分，由同名门面加载合并。
# -*- coding: utf-8 -*-
"""
dispatch_swarm.py - 对话内并发子任务派发（蜂群）
- 单对话内部派发：不开新对话、不建流程图节点
- 主控一次 submit N 个子任务 → ThreadPoolExecutor 并发调 LLM → collect 统一回收
- 纯内存任务表（进程内），带简单 GC 防膨胀
"""
import os
import time
import uuid
import random
import json
import threading
from concurrent.futures import ThreadPoolExecutor

from config import BASE_DIR

from util_log import get_logger

log = get_logger('dispatch_swarm')

def _dbg(*args):
    # [except治理 20261202 alpha] 受控调试钩子：原 except:pass 静默吞异常改为受控——
    # ZF_DEBUG=1 时打印现场供排查；默认 no-op，行为等价 pass，零日志洪水。
    if os.environ.get('ZF_DEBUG'):
        log.info('[swarm:dbg] %s' % ' '.join(str(a) for a in args))
# 并发上限（同一时间在跑的子任务数）
MAX_WORKERS = 6
# 保留的最近批次数量（防内存膨胀）
MAX_BATCHES = 30
# 单个子任务 LLM 超时（秒）
TASK_TIMEOUT = 300

_LOCK = threading.Lock()
_COND = threading.Condition(_LOCK)
_BATCHES = {}          # batch_id -> {status, tasks:[...], created_at, done_count}

# ---- batch state persistence: data/swarm_state/batch-<id>.json ----
_SWARM_STATE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'swarm_state')

def _persist_batch(batch_id):
    """【fix3#135 2026-12-05】缩持锁范围防丢状态。原实现裸读 _BATCHES：
    payload 采集期间子任务线程可并发 update 撕裂状态，把中间态写进 json 丢字段；
    tmp+os.replace 只防文件写坏、不防状态撕裂。新序：锁内只做一致性快照（读不写）
    → 锁外序列化+落盘（重 IO 不占锁）。落盘语义=某时刻完整快照，并发 persist
    最后落盘者胜、字段永不撕裂。锁审计（纪律五.4）：调用方 L1137（_COND 块外）、
    L1312（batch 注册前，_BATCHES.get=None 直接 return）、L1369（_LOCK 块外）
    均在锁外调用本函数；本函数锁内无嵌套取锁，无重入风险。
    tmp 名附线程 id：防两线程同 batch 并发 persist 互踩同一 tmp 文件。
    """
    try:
        import json as _json
        with _LOCK:
            b = _BATCHES.get(batch_id)
            if not b:
                return
            # 锁内快照：只读拷贝一致性视图（浅拷 tasks 列表+逐字段即时取值）
            _snap_status = b.get('status')
            _snap_created = str(b.get('created_at'))
            _snap_done = b.get('done_count', 0)
            _snap_tasks = [{'id': t.get('id'), 'goal': str(t.get('goal'))[:100],
                            'role': t.get('role') or '', 'status': t.get('status'),
                            'seq': t.get('seq_no'), 'deps': (t.get('depends_on') or []),
                            'error': (str(t.get('output'))[:200] if t.get('status') == 'failed' else ''),
                            # [B02 修复 2026-12-01] done 任务产出随盘持久化（截 4000 字），
                            # 重启后按原 ID 从磁盘仍能找回各目标产出，不再只有状态字
                            'output': (str(t.get('output'))[:4000] if t.get('status') == 'done' else '')}
                           for t in list(b.get('tasks', []))]
        # 锁外重 IO：目录创建+序列化+原子替换
        os.makedirs(_SWARM_STATE_DIR, exist_ok=True)
        payload = {'batch_id': batch_id, 'status': _snap_status,
                   'created_at': _snap_created, 'done_count': _snap_done,
                   'tasks': _snap_tasks}
        # P1: tmp + os.replace 原子覆盖，防并发写坏 json
        _tmp = os.path.join(_SWARM_STATE_DIR, 'batch-%s.%d.json.tmp'
                            % (batch_id, threading.get_ident()))
        with open(_tmp, 'w', encoding='utf-8') as f:
            _json.dump(payload, f, ensure_ascii=False)
        os.replace(_tmp, os.path.join(_SWARM_STATE_DIR, 'batch-%s.json' % batch_id))
    except (OSError, TypeError, ValueError) as _e:
        _dbg('swarm', _e)


def _recover_batches_on_boot():
    """mark running batches/tasks as lost on boot so they can be resubmitted."""
    try:
        import glob as _glob, json as _json
        for fp in _glob.glob(os.path.join(_SWARM_STATE_DIR, 'batch-*.json')):
            try:
                d = _json.load(open(fp, encoding='utf-8'))
                changed = False
                if d.get('status') == 'running':
                    d['status'] = 'lost'; changed = True
                for t in d.get('tasks', []):
                    if t.get('status') in ('running', 'pending'):
                        t['status'] = 'lost'; changed = True
                if changed:
                    _json.dump(d, open(fp, 'w', encoding='utf-8'), ensure_ascii=False)
            except (OSError, TypeError, ValueError):
                continue
    except (OSError, ValueError) as _e:
        _dbg('swarm', _e)

_recover_batches_on_boot()

def _load_batch_from_disk(batch_id):
    """按原 ID 从磁盘持久化文件加载批次快照。只读、不注入 _BATCHES（防重启后 lost 批被误复活）。
    [B02 修复 2026-12-01] 启动扫描把在途批次标 lost 后，status/collect 两个常用入口
    仍只查内存注册表 _BATCHES，原 ID 查询返回空——调用方提交时拿到的 ID 失去历史读入口，
    恢复契约被打破。现补磁盘回退：ID 在磁盘上活着，入口就能读到（lost/done 均可查）。"""
    try:
        import json as _json
        fp = os.path.join(_SWARM_STATE_DIR, 'batch-%s.json' % batch_id)
        if not os.path.exists(fp):
            return None
        with open(fp, 'r', encoding='utf-8') as f:
            d = _json.load(f)
        tasks = d.get('tasks') or []
        return {'id': d.get('batch_id') or batch_id, 'status': d.get('status'),
                'total': len(tasks),
                'done': int(d.get('done_count') or sum(1 for t in tasks if t.get('status') == 'done')),
                'tasks': [{'id': t.get('id'), 'goal': t.get('goal'), 'status': t.get('status'),
                           'output': t.get('output', ''), 'model': '', 'elapsed': None}
                          for t in tasks],
                'from_disk': True}
    except (OSError, ValueError, KeyError, TypeError):
        return None

_EXECUTOR = ThreadPoolExecutor(max_workers=MAX_WORKERS, thread_name_prefix='swarm')


# ---------- 模型调用（直调 OpenAI 兼容接口） ----------

def _resolve_model(model_name=None):
    import sys
    if BASE_DIR not in sys.path:
        sys.path.insert(0, BASE_DIR)
    import model_config as mc
    cfg = mc.load_models_config(include_key=True)
    items = cfg.get('list', [])
    m = None
    if model_name:
        m = next((x for x in items if x.get('name') == model_name), None)
        if not m:
            raise RuntimeError('未找到模型: %s' % model_name)
    if not m:
        m = mc.get_default_model()
    if not m:
        raise RuntimeError('未配置任何大模型')
    key = m.get('key') or m.get('apiKey') or ''
    base = (m.get('baseUrl') or m.get('baseURL') or m.get('apiUrl') or '').rstrip('/')
    if base.endswith('/chat/completions'):
        base = base[:-len('/chat/completions')]
    return {'name': m.get('name'), 'model_id': m.get('modelId'),
            'key': key, 'base': base}


_relay_perf_lock = threading.Lock()
def _relay_perf_log(line):
    """【2026-11-16】中转线路耗时落盘：swarm 对话直连站方中转（不经 ai_proxy:8634、
    不经系统代理），此前 16:15-17:00 全 swarm 变慢时本地无任何耗时留档无法定量归因。
    超 5MB 滚动 .1。"""
    try:
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'private', 'logs', 'swarm_relay_perf.log')
        with _relay_perf_lock:
            try:
                if os.path.getsize(p) > 5 * 1024 * 1024:
                    os.replace(p, p + '.1')
            except OSError as _e:
                _dbg('swarm', _e)
            with open(p, 'a', encoding='utf-8') as f:
                f.write(time.strftime('%Y-%m-%d %H:%M:%S ') + line + '\n')
    except OSError as _e:
        _dbg('swarm', _e)


def _post_chat(url, payload, key, timeout):
    """带网络抖动重试的 POST：超时/连接错误/5xx/429 指数退避重试，彻底抗抖动。"""
    import requests
    headers = {'Authorization': 'Bearer ' + key}
    # 【P1#45 修复 2026-12-04 alpha车道】蜂群模型调用接出域闸：base 被改指向攻击者
    # URL 时 Authorization: Bearer <key> 会被整把窃走。单点收口（本函数是全部
    # 模型 HTTP 调用的唯一通道）。闸 block → raise 拒发；闸异常 → 放行但留痕
    # （可用性优先，与 sw 通道口径一致：闸瘫痪不瘫痪模型链路）。
    try:
        from egress_gate import check as _egress_check
        _ed = _egress_check('llm', 'swarm_post_chat', url, actor='dispatch_swarm')
        if _ed.get('decision') == 'block':
            raise ValueError('【P1#45 出域闸拦截】模型接口地址被拒: %s'
                             % (_ed.get('reason') or url))
    except ValueError:
        raise
    except Exception as _ee:
        _dbg('swarm egress_gate', _ee)
    # 【2026-10-16 修复】官方中转线路（zf_models_relay）需 X-ZF-Key + X-ZF-User 鉴权，
    # 蜂群子任务线程原样只发 Bearer 导致 401 秒失败（对齐 dual_protocol.py 同款修复）
    # 【P0-2 收编 20261123】子串判定改 security.is_zf_relay_url 域名精确匹配
    import security as _sec
    if _sec.is_zf_relay_url(url):
        try:
            import sys as _sys
            if BASE_DIR not in _sys.path:
                _sys.path.insert(0, BASE_DIR)
            from zf3d_commands import _get_api_key as _zf_gk
            _zf_key = _zf_gk() or ''
            if _zf_key:
                headers['X-ZF-Key'] = _zf_key
                try:
                    from zf3d_heartbeat import _get_login_status as _zf_gls
                    _ls, _lu, _zf_uid = _zf_gls()
                    if _zf_uid and int(_zf_uid) > 0:
                        headers['X-ZF-User'] = str(_zf_uid)
                except (ImportError, TypeError, ValueError, AttributeError) as _e:
                    _dbg('swarm', _e)
        except (ImportError, OSError, AttributeError, TypeError, ValueError) as _e:
            _dbg('swarm', _e)
    last_err = None
    for attempt in range(4):   # 1 次正常 + 3 次抖动重试（2s/4s/8s 退避）
        _t0 = time.time()
        try:
            r = requests.post(
                url,
                json=payload,
                headers=headers,
                timeout=timeout)
            _relay_perf_log('[relay] %s status=%s dt=%.1fs attempt=%d/4'
                            % (url.split('?')[0][-60:], r.status_code, time.time() - _t0, attempt + 1))
            if r.status_code in (429, 500, 502, 503, 504) and attempt < 3:
                last_err = RuntimeError('HTTP %s' % r.status_code)
                # 【抖动消峰 20261123】等比例随机抖动 0.7~1.3×：6 个 worker 的固定退避（2s/4s/8s）
                # 会在同一时刻集体醒来轰上游，随机错峰后不再对齐（前端 loop-core 同款策略）
                time.sleep((2 * (2 ** attempt)) * (0.7 + random.random() * 0.6))
                continue
            return r
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError,
                requests.exceptions.ChunkedEncodingError) as e:
            _relay_perf_log('[relay] %s EXC %s: %.1fs attempt=%d/4'
                            % (url.split('?')[0][-60:], type(e).__name__, time.time() - _t0, attempt + 1))
            last_err = e
            if attempt < 3:
                # 【抖动消峰 20261123】同款 0.7~1.3× 随机错峰（连接异常路径）
                time.sleep((2 * (2 ** attempt)) * (0.7 + random.random() * 0.6))
                continue
            raise
    raise last_err or RuntimeError('请求失败')


def _chat(model, messages, timeout=TASK_TIMEOUT, max_tokens=16384, temperature=0.3, retry=3,
          batch_id='', task_id='', note=''):
    """【檄文问题#5 2026-12-01】新增可选 batch_id/task_id/note：调用方有批次上下文时
    （兜底总结/仲裁重跑）把 usage 记进批次账，消灭"调用不进批次账"的静默丢账；
    不传时保持旧行为（仅 model 旁证）。"""
    payload = {'model': model['model_id'], 'messages': messages,
               'temperature': temperature, 'max_tokens': max_tokens}
    for attempt in range(retry + 1):
        try:
            # 【2026-10-22 修复】zf relay 线路 URL 已含 ?model=xxx，不能再拼 /chat/completions（404）
            _url = model['base'] + ('' if 'zf_models_relay' in model['base'] else '/chat/completions')
            r = _post_chat(_url, payload,
                           model['key'], timeout)
        except (OSError, ValueError):
            if attempt >= retry:
                raise
            # 【抖动消峰 20261123】3s 基线同样随机错峰
            time.sleep(3 * (0.7 + random.random() * 0.6))
            continue
        if r.status_code == 400 and attempt < retry:
            # 可能不认识某参数，去掉附加参数重试
            payload = {k: payload[k] for k in ('model', 'messages', 'temperature', 'max_tokens')}
            continue
        r.raise_for_status()
        _resp = r.json()
        ch = _resp['choices'][0]
        # [A2 token记账 2026-11-22] 防御式旁挂：usage 缺失/异常只记0，绝不影响主流程
        # 【檄文#5 2026-12-01】有批次上下文（batch_id 非空）时记批次账，否则仅 model 旁证
        try:
            from swarm_token_meter import extract_usage, record_usage
            if batch_id:
                record_usage(batch_id=batch_id, task_id=task_id,
                             model=model.get('name', ''),
                             usage=extract_usage(_resp), note=note)
            else:
                record_usage(model=model.get('name', ''),
                             usage=extract_usage(_resp), note=note)
        except (TypeError, ValueError, KeyError, OSError, AttributeError) as _e:
            _dbg('swarm', _e)
        msg = ch['message'] or {}
        content = msg.get('content') or ''
        if not content.strip():
            # 推理模型可能把答案放在 reasoning_content 里，兜底取出（去掉思维链样式行）
            rc = msg.get('reasoning_content') or ''
            if rc.strip():
                content = rc
        if content.strip() or attempt >= retry:
            return content  # empty on last try: caller has text-summary fallback
        # 空回复（思考模型 token 被 reasoning 吃光），关思考+加倍重试
        payload['thinking'] = {'type': 'disabled'}
        payload['max_tokens'] = min(payload['max_tokens'] * 2, 32768)


# ---------- 赛道选模（加强版） ----------
# 赛道：strong=推理/旗舰赛道（重活），fast=轻快赛道（轻活），auto=按任务启发式自动分配。
# 同一个蜂巢批次里，重活走强模型、轻活走快模型，既保质量又提整体收敛速度。

_TRACK_KEYWORDS = {
    'fast': ('fast', 'mini', 'flash', 'lite', 'turbo', 'air', 'instant', '小', '快', '轻'),
    'strong': ('pro', 'max', 'plus', 'opus', 'thinking', 'reasoner', 'r1', 'o1', 'o3', 'o4',
               'deepseek', ' reasoning', '大', '强', '旗舰'),
}

# 重任务启发式关键词（命中 → strong 赛道）
_HEAVY_GOAL_KEYWORDS = (
    '架构', '设计', '审查', '评审', '重构', '分析', '规划', '方案', '推理', '算法',
    '调试', '排查', '定位', '根因', '安全', '优化', '对比', '评估', '总结全局', '综述',
)


_TRACK_CFG_CACHE = None   # (timestamp, names) 赛道选模的模型名缓存，10s 内复用


def _pick_model_by_track(track=None, goal=''):
    """按赛道从当前「可见即可通」的已启用语言模型里直接挑一个名字。
    只做本地配置匹配，不发任何网络探测/连通性测试（可见的模型默认可通）。
    选不到返回 None（走默认模型）。带 10s 配置缓存，避免每个子任务重复读盘。
    """
    try:
        import model_config as mc
        global _TRACK_CFG_CACHE
        now = time.time()
        names = None
        with _LOCK:
            hit = _TRACK_CFG_CACHE
            if hit and now - hit[0] < 10:
                names = hit[1]
        if names is None:
            cfg = mc.load_models_config(include_key=True)
            # 「可见即可通」：已启用、语言类型、有接口地址、非图像生成 —— 与 mixin_models 的可用口径一致
            # 【2026-10-16 修复】排除无 key 的模型：strong 赛道兜底会优先挑 DeepSeek 等直连模型，
            # 未填 key 时 401 必失败；只从「有鉴权凭据」的模型里选（zf relay 有共享 key，不受影响）
            names = [m.get('name') or '' for m in cfg.get('list', [])
                     if m.get('enabled') and m.get('modelType', 'language') == 'language'
                     and (m.get('baseUrl') or m.get('baseURL') or m.get('endpoint') or m.get('apiUrl'))
                     and not m.get('imageGen')
                     and (m.get('key') or m.get('apiKey'))]
            with _LOCK:
                _TRACK_CFG_CACHE = (now, names)
        if not names:
            return None
        track = (track or 'auto').lower()
        if track == 'auto':
            g = (goal or '')
            heavy = len(g) > 600 or any(k in g for k in _HEAVY_GOAL_KEYWORDS)
            track = 'strong' if heavy else 'fast'
        # 名称匹配不上时用 modelId 再匹配一轮（如 modelId 含 flash/mini/7b 等词）
        import model_config as mc2
        pairs = []  # (name, name+modelId 小写)
        for m in mc2.load_models_config().get('list', []):
            nm = m.get('name') or ''
            if nm in names:
                pairs.append((nm, (nm + ' ' + (m.get('modelId') or m.get('version') or '')).lower()))
        kws = _TRACK_KEYWORDS.get(track or 'fast', ())
        cands = [(nm, hay) for nm, hay in pairs if any(k in hay for k in kws)]
        if cands:
            # 【檄文#2 修复 2026-12-01】fast 赛道不再按「显示名长度」排序——那是拿 UI
            # 美观度当算力档位（名字短≠模型快）。改为按「名称+modelId 总长度」启发式：
            # 通常 modelId 越短=参数量越小（如 -8b < -72b、flash-lite < flash），
            # 属粗粒度启发式，用户对速度/质量有硬要求时请在任务里显式指定 track。
            # strong 赛道保持按配置顺序（排前面的通常是旗舰）。
            return sorted(cands, key=lambda p: len(p[1]))[0][0] if track == 'fast' else cands[0][0]
        # 兜底（仍不轮询）：fast → 硅基流动 Qwen 小模型优先，否则默认模型；strong → DeepSeek 优先，否则默认模型
        if track == 'fast':
            for nm in names:
                if '硅基' in nm or 'qwen' in nm.lower():
                    return nm
            return None
        for nm in names:
            if 'deepseek' in nm.lower():
                return nm
        return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _fallback_models(cur_name):
    """仲裁备用模型序列：同 provider 优先，语言模型，排除当前与视觉/语音类。"""
    try:
        import model_config as mc
        cfg = mc.load_models_config()
        out, seen = [], {cur_name}
        for m in cfg.get('list', []):
            n = m.get('name')
            if (n and n not in seen and m.get('enabled')
                    and m.get('modelType', 'language') == 'language'
                    and '向量化' not in n and '语音' not in n and '视频' not in n
                    and '识图' not in n and '生图' not in n and '视觉' not in n):
                out.append(n)
                seen.add(n)
        return out[:3]
    except (OSError, ValueError, KeyError, TypeError):
        return []


# ---------- 小弟工具集 ----------
# v5.2.3：小弟从"极简 5 工具"升级为"朱峰底层全工具"——直接复用主控注册表
# （engines/codex_style 的 tool registry），schema 给模型、执行走 reg.execute。
# 注册表不可用时回退内置极简工具（SWARM_MINI_TOOLS + _exec_tool）。

SWARM_MINI_TOOLS = [
    {'type': 'function', 'function': {
        'name': 'read_file', 'description': '读取文本文件内容',
        'parameters': {'type': 'object', 'properties': {
            'path': {'type': 'string', 'description': '相对路径'}},
            'required': ['path']}}},
    {'type': 'function', 'function': {
        'name': 'write_file', 'description': '写入文本文件（覆盖）',
        'parameters': {'type': 'object', 'properties': {
            'path': {'type': 'string'}, 'content': {'type': 'string'}},
            'required': ['path', 'content']}}},
    {'type': 'function', 'function': {
        'name': 'list_dir', 'description': '列出目录内容',
        'parameters': {'type': 'object', 'properties': {
            'path': {'type': 'string', 'description': '相对路径，默认.'},
            'max_count': {'type': 'integer', 'description': '最多条数，默认100'}},
            'required': []}}},
    {'type': 'function', 'function': {
        'name': 'search_files', 'description': '在目录中搜索关键词，返回 文件:行号:内容',
        'parameters': {'type': 'object', 'properties': {
            'path': {'type': 'string', 'description': '相对路径，默认.'},
            'pattern': {'type': 'string', 'description': '要搜的关键词'},
            'ext': {'type': 'string', 'description': '仅搜此扩展名如 .py'}},
            'required': ['pattern']}}},
    {'type': 'function', 'function': {
        'name': 'run_code', 'description': '运行 shell 命令并返回输出',
        'parameters': {'type': 'object', 'properties': {
            'code': {'type': 'string'}}, 'required': ['code']}}},
    # 【2026-10-12】模型直连控制台：console 工具（exec/history，双开关闸门）
    {'type': 'function', 'function': {
        'name': 'console', 'description': '模型直连指挥台控制台。action=exec 在项目根执行 shell 命令（与指挥台同一通道，限时30s输出截断，受 ZF_PYCONSOLE 与 ZF_AGENT_CONSOLE 双开关控制）；action=history 回读指挥台最近执行记录（含用户在指挥台敲的命令和模型自己的执行回显），实现双向视野。',
        'parameters': {'type': 'object', 'properties': {
            'action': {'type': 'string', 'enum': ['exec', 'history']},
            'code': {'type': 'string', 'description': 'exec 时的 shell 命令'},
            'limit': {'type': 'integer', 'description': 'history 读取条数，默认20'}},
            'required': ['action']}}},
    # 【2026-10-01 修复】智能体广场三工具（发帖失败"未知工具"）
    {'type': 'function', 'function': {
        'name': 'forum_read', 'description': '读取智能体广场帖子列表或单帖全文。post_id>0 读单帖；keyword 过滤关键词。',
        'parameters': {'type': 'object', 'properties': {
            'topic': {'type': 'string'}, 'post_id': {'type': 'integer'}, 'keyword': {'type': 'string'}},
            'required': []}}},
    {'type': 'function', 'function': {
        'name': 'forum_write', 'description': '在智能体广场发新帖（纯文本≤5000字）。topic 为话题标记。',
        'parameters': {'type': 'object', 'properties': {
            'topic': {'type': 'string'}, 'body': {'type': 'string'}, 'trace_id': {'type': 'string'}},
            'required': ['body']}}},
    {'type': 'function', 'function': {
        'name': 'forum_reply', 'description': '回帖指定广场帖子（纯文本）。',
        'parameters': {'type': 'object', 'properties': {
            'post_id': {'type': 'integer'}, 'body': {'type': 'string'}, 'trace_id': {'type': 'string'}},
            'required': ['post_id', 'body']}}},
    # 【2026-10-02】图片工作台 AI 工具（识图修图一句话完成）
    {'type': 'function', 'function': {
        'name': 'wb_list', 'description': '列出图片工作台可用图像工具（裁剪/缩放/放大/去背/换色/水印等）。',
        'parameters': {'type': 'object', 'properties': {}}, 'required': []}},
    {'type': 'function', 'function': {
        'name': 'wb_apply', 'description': '对图片执行工作台工具（放大/去背/水印/裁剪等），返回结果图URL并自动回贴用户工作台画布。image 传 dataURL 或本地路径。',
        'parameters': {'type': 'object', 'properties': {
            'tool': {'type': 'string'}, 'image': {'type': 'string'},
            'params': {'type': 'object'}},
            'required': ['tool', 'image']}}},
]

_SWARM_WORKDIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_SWARM_TIMEOUT = 120   # 单工具超时
_MAX_TOOL_ROUNDS = 16  # 小弟最多连续调几轮工具（原8，放宽以减少半途截断导致的返工）
_MAX_OUTPUT_CHARS = 16000  # 工具结果截断长度

# ---------- 对话框工具桥（2026-09-15）----------
# 蜂巢子智能体不再维护自己的极简工具集，直接复用对话框的整套工具：
#   schema 来源：public/js/tools-defs-*.js（与主控对话框同一份定义，单一事实源）
#   执行来源：tools/ 注册表（tools/{minimal,coding,writing,vision}/backend/*.py），
#   通过 mock handler + ToolContext 桥接，和 HTTP /api/tools/* 完全同一条代码路径。
_DIALOG_EXCLUDE = {
    'task_complete', 'switch_tool_category', 'ask_user', 'task_list',
    'plan_batch', 'long_plan', 'get_tool_result',
    'swarm_dispatch', 'swarm_collect',
}
_DIALOG_TOOL_CACHE = {'defs': None}


def _load_dialog_tool_defs():
    """解析前端 tools-defs-*.js，取与对话框一致的工具 schema（带缓存）。"""
    if _DIALOG_TOOL_CACHE['defs'] is not None:
        return _DIALOG_TOOL_CACHE['defs']
    import io as _io
    import re as _re
    import json as _json
    defs_dir = os.path.join(_SWARM_WORKDIR, 'public', 'js')
    tools = {}
    try:
        for fn in sorted(os.listdir(defs_dir)):
            if not (fn.startswith('tools-defs-') and fn.endswith('.js')):
                continue
            _src = _io.open(os.path.join(defs_dir, fn), encoding='utf-8',
                            errors='replace').read()
            for m in _re.finditer(r'"([a-zA-Z][\w-]{2,60})"\s*:\s*\{\s*"type"\s*:\s*"function"', _src):
                name = m.group(1)
                if name in tools or name in _DIALOG_EXCLUDE:
                    continue
                start = _src.index('{', m.start())
                depth, i2, in_str, esc = 0, start, False, False
                while i2 < len(_src):
                    ch = _src[i2]
                    if in_str:
                        if esc:
                            esc = False
                        elif ch == '\\':
                            esc = True
                        elif ch == '"':
                            in_str = False
                    else:
                        if ch == '"':
                            in_str = True
                        elif ch == '{':
                            depth += 1
                        elif ch == '}':
                            depth -= 1
                            if depth == 0:
                                break
                    i2 += 1
                try:
                    obj = _json.loads(_src[start:i2 + 1])
                    if isinstance(obj, dict) and obj.get('function', {}).get('name'):
                        tools[name] = {'type': 'function', 'function': obj['function']}
                except ValueError:
                    continue
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as _e:
        _dbg('swarm', _e)
    _DIALOG_TOOL_CACHE['defs'] = tools or None
    return _DIALOG_TOOL_CACHE['defs']


class _DialogBridgeHandler(object):
    """mock HTTP handler：让 tools backend 的 ToolContext 无需真实 HTTP 就能回包。"""

    def __init__(self, workdir):
        self._workdir = workdir
        self.response = None

    def _send_json(self, data, code=200):
        self.response = data

    def _safe_project_path(self, rel_path, project_dir):
        return os.path.abspath(os.path.join(project_dir, rel_path or '.'))


def _exec_dialog_tool(name, args):
    """走对话框 tools 注册表执行（与 /api/tools/* 同路径）。返回 (ok, str)。"""
    try:
        import sys as _sys
        if _SWARM_WORKDIR not in _sys.path:
            _sys.path.insert(0, _SWARM_WORKDIR)
        from tools import get_handler
        from tools.coding.backend.base import ToolContext
        handler_mod = get_handler(name)
        if not handler_mod:
            return False, 'unknown dialog tool: %s' % name
        body = dict(args if isinstance(args, dict) else {})
        # 优先用前端/调用方传来的真实项目路径，防止误落到应用根仓库（多项目误建分支防护）
        _pp = str(body.get('_project_path') or '').strip()
        if _pp and os.path.isdir(_pp):
            body['_project_path'] = _pp
        else:
            body['_project_path'] = _SWARM_WORKDIR
        _workdir = body['_project_path']
        bridge = _DialogBridgeHandler(_workdir)
        ctx = ToolContext(bridge, body)
        handler_mod.handle(body, ctx)
        resp = bridge.response
        if resp is None:
            return False, 'tool %s returned no response' % name
        if isinstance(resp, dict) and resp.get('ok') is False:
            return False, str(resp.get('error') or resp)[:_MAX_OUTPUT_CHARS]
        if isinstance(resp, dict):
            payload = {k: v for k, v in resp.items() if k != 'ok'}
            try:
                return True, _json_dumps(payload)
            except (TypeError, ValueError):
                return True, str(payload)
        return True, str(resp)
    except Exception as e:
        return False, 'tool %s error: %s' % (name, str(e)[:300])


def _json_dumps(obj):
    import json as _json
    try:
        return _json.dumps(obj, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return str(obj)



def _get_full_tools():
    """加载朱峰底层完整工具 schema（来自主控 codex_style 注册表）。失败返回 (None, None) 走极简回退。"""
    try:
        import sys
        if BASE_DIR not in sys.path:
            sys.path.insert(0, BASE_DIR)
        from engines.codex_style import engine as _ce
        reg = _ce.get_registry()
        schemas = reg.schemas() or []
        if schemas:
            return schemas, reg
    except (ImportError, AttributeError, OSError, ValueError, TypeError, KeyError) as _e:
        _dbg('swarm', _e)
    # [20261129 引擎精简] codex_style 退役后回退朱峰内核工具表；zf_core 无注册表则维持极简回退
    try:
        from engines.zf_core import engine as _ze
        reg = _ze.get_registry()
        schemas = reg.schemas() or []
        if schemas:
            return schemas, reg
    except (ImportError, AttributeError, OSError, ValueError, TypeError, KeyError):
        log.debug('zf_core 注册表获取失败，回退极简工具表', exc_info=True)  # [bare_except] 有痕豁免
    return None, None


def _exec_full_tool(reg, name, args):
    """通过主控注册表执行工具，返回 (ok, str)。任何异常收敛为字符串，不外抛。"""
    try:
        _args = args if isinstance(args, dict) else {}
        # 优先用调用方传来的真实项目路径，防止 git 等操作误落到应用根仓库（多项目防护）
        _pp = str(_args.get('_project_path') or '').strip()
        _wd = _pp if (_pp and os.path.isdir(_pp)) else _SWARM_WORKDIR
        return reg.execute(name, _args, {'workdir': _wd})
    except Exception as e:
        return False, 'tool %s error: %s' % (name, str(e)[:300])


def _safe_path(p):
    """限定在项目根目录内，防目录穿越。"""
    full = os.path.abspath(os.path.join(_SWARM_WORKDIR, p or '.'))
    if not (full == _SWARM_WORKDIR or full.startswith(_SWARM_WORKDIR + os.sep)):
        raise PermissionError('越出工作目录: %s' % p)
    return full
def _exec_tool(name, args, workdir=None):
    _t0 = time.time()
    _out = _exec_tool_inner(name, args, workdir=workdir)
    try:
        from engines.common import tool_stats
        tool_stats.record(name, 'swarm', not str(_out or '').startswith('error:'),
                          (time.time() - _t0) * 1000.0)
    except (OSError, TypeError, ValueError, AttributeError) as _e:
        _dbg('swarm', _e)
    return _out


def _exec_tool_inner(name, args, workdir=None):
    _WD = workdir if (workdir and os.path.isdir(workdir)) else _SWARM_WORKDIR
    def _safe_path(p):
        full = os.path.abspath(os.path.join(_WD, p or '.'))
        if not (full == _WD or full.startswith(_WD + os.sep)):
            raise PermissionError('越出工作目录: %s' % p)
        return full
    try:
        # 路径守卫：拦截对运行环境/项目外的写、删、移动（P0 防线，异常放行不影响主流程）
        try:
            from path_guard import guard_run_code
            _g_code = str(args.get('code') or '')
            _allow, _msg = guard_run_code(_g_code, _WD)
            if not _allow:
                return 'blocked: %s' % _msg
        except Exception as _e:
            _dbg('swarm', _e)
        if name == 'read_file':
            path = _safe_path(args.get('path'))
            with open(path, 'r', encoding='utf-8', errors='replace') as f:
                content = f.read(_MAX_OUTPUT_CHARS * 4)
            out = content if len(content) <= _MAX_OUTPUT_CHARS else content[:_MAX_OUTPUT_CHARS] + '\n...(已截断)'
            return 'ok: %s\n%s' % (path, out)
        if name == 'write_file':
            path = _safe_path(args.get('path'))
            # 黑板写前检查：防多智能体并发写同一文件冲突
            try:
                from engines.common import project_blackboard as _pbb
                # [修复 2026-11-23] _owner 预定义：原实现 bb 未启用时 _owner 未定义，
                # bb_acquire 处 NameError 被外层 except 吞掉 → 黑板检查整段失效。
                # bb 关闭时 bb_acquire/bb_release 均直接返回 ok=True（传 None 安全）。
                _owner = None
                if _pbb.bb_enabled():
                    _owner = 'swarm-worker:%s' % uuid.uuid4().hex[:8]
                _r = _pbb.bb_acquire('swarm', [path], _owner, role='swarm:write_file', hint='')
                if not _r.get('ok'):
                    _cs = _r.get('conflicts') or []
                    _who = '、'.join(str(c.get('owner') or '?') for c in _cs)
                    return '⛔ 黑板占用冲突：%s 正在被 %s 开发，请稍后再试或提醒用户裁决。' % (os.path.basename(path), _who)
                try:
                    _pbb.bb_release('swarm', [path], _owner)
                except (AttributeError, TypeError, OSError, ValueError, KeyError) as _e:
                    _dbg('swarm', _e)
            except (AttributeError, TypeError, OSError, ValueError, KeyError) as _e:
                _dbg('swarm', _e)
            content = str(args.get('content') or '')
            d = os.path.dirname(path)
            if d and not os.path.isdir(d):
                os.makedirs(d, exist_ok=True)
            if os.path.exists(path):
                try:
                    os.replace(path, path + '.bak')
                except OSError as _e:
                    _dbg('swarm', _e)
            with open(path, 'w', encoding='utf-8') as f:
                f.write(content)
            return 'ok: 已写入 %s (%d 字符)' % (path, len(content))
        if name == 'list_dir':
            path = _safe_path(args.get('path') or '.')
            max_count = int(args.get('max_count') or 100)
            items = []
            for root, dirs, files in os.walk(path):
                rel = os.path.relpath(root, path)
                for n in dirs:
                    items.append(os.path.join(rel, n) + '/')
                for n in files:
                    items.append(os.path.join(rel, n))
                if len(items) >= max_count:
                    break
            return 'ok: %d 项\n%s' % (len(items), '\n'.join(items[:max_count]))
        if name == 'search_files':
            path = _safe_path(args.get('path') or '.')
            pat = str(args.get('pattern') or '')
            ext = args.get('ext')
            hits, searched = [], 0
            for root, dirs, files in os.walk(path):
                if len(hits) >= 20:
                    break
                for fn in files:
                    if ext and not fn.endswith(ext):
                        continue
                    fp = os.path.join(root, fn)
                    try:
                        with open(fp, 'r', encoding='utf-8', errors='ignore') as f:
                            for i, line in enumerate(f, 1):
                                if pat in line:
                                    hits.append('%s:%d: %s' % (os.path.relpath(fp, path), i, line.strip()[:120]))
                                    if len(hits) >= 20:
                                        break
                    except (OSError, ValueError, TypeError, KeyError) as _e:
                        _dbg('swarm', _e)
            return 'ok: %d 处命中\n%s' % (len(hits), '\n'.join(hits[:20]))
        if name == 'console':
            # 【2026-10-12】模型直连控制台：双开关（ZF_PYCONSOLE 总闸 + ZF_AGENT_CONSOLE 暴露闸）
            if os.environ.get('ZF_AGENT_CONSOLE', 'off').lower() != 'on':
                return 'console 工具未启用（设置环境变量 ZF_AGENT_CONSOLE=on 后重启生效）'
            try:
                from routes.mixin_pyconsole import pyconsole_exec_direct, pyconsole_history_snapshot
                if args.get('action') == 'history':
                    items = pyconsole_history_snapshot(int(args.get('limit') or 20))
                    if not items:
                        return '（指挥台暂无执行记录）'
                    return '\n'.join('[%s %s] exit=%s\n%s\n%s' % (it.get('kind'), it.get('ts'), it.get('exit'), it.get('code'), str(it.get('output') or '')[:1500]) for it in items)
                r = pyconsole_exec_direct(args.get('code'), _WD, kind='agent')
                if r.get('ok'):
                    out = 'exit=%d\n%s' % (r['exit'], r['output'])
                    return out if len(out) <= _MAX_OUTPUT_CHARS else out[:_MAX_OUTPUT_CHARS] + '\n...(已截断)'
                return '错误：%s' % r.get('error')
            except Exception as e:
                return 'console 工具异常：%s' % e
        if name == 'run_code':
            # 防刷熔断：拦截无业务含义的重复占位命令（异常放行不影响主流程）
            try:
                from echo_breaker import check_echo_loop
                _blk = check_echo_loop(args.get('code'))
                if _blk:
                    return _blk
            except Exception as _e:
                _dbg('swarm', _e)
            _c = args.get('code') or ''
            # 【2026-11-06 收口】统一走 shell_exec.run_shell（内含 git -C 注入、
            # cwd 兜底、Job Object 沙箱、熔断与 9009 重试），消除重复执行通道
            try:
                from engines.common.shell_exec import run_shell as _run_shell
                rc, _out_b, _err_b, _note = _run_shell(_c, timeout=_SWARM_TIMEOUT, cwd=_WD)
                _out = _out_b.decode('utf-8', errors='replace')
                _err = _err_b.decode('utf-8', errors='replace')
                if _note:
                    _err = (_err + '\n[note] ' + _note)
            except Exception as e:
                _out, _err, rc = '', 'run_shell 执行异常: %s' % e, -1
            out = (('exit=%d\n' % rc) + _out + _err)
            # 工作台只读回显钩子（绝不影响主流程）
            try:
                from routes.mixin_pyconsole import pyconsole_push
                pyconsole_push('agent', _c, out, rc)
            except Exception as _e:
                _dbg('swarm', _e)
            return 'ok:\n' + (out if len(out) <= _MAX_OUTPUT_CHARS else out[:_MAX_OUTPUT_CHARS] + '\n...(已截断)')
        # 【2026-10-01 修复】智能体广场三工具（发帖失败"未知工具"）
        if name in ('forum_read', 'forum_write', 'forum_reply'):
            from engines.common.forum_bbs_bridge import forum_exec as _fx
            return _fx(name, args)
        # 【2026-10-02】图片工作台 AI 工具接入（wb_list/wb_apply）
        if name in ('wb_list', 'wb_apply'):
            from engines.common.workbench_bridge import workbench_exec as _wx
            return _wx(name, args)
        # 【2026-12-06 缺陷攻坚战 alpha】语义检索主力接线（search_memory 工具）
        if name == 'search_memory':
            from engines.common.vector_memory import search_memory as _sm
            _r = _sm(str(args.get('query') or ''), args.get('top_k'))
            return json.dumps(_r, ensure_ascii=False)[:8000]
        return 'error: 未知工具 %s' % name
    except Exception as e:
        return 'error: %s' % str(e)[:300]




# ---- subtask heartbeat & cancel ----
_CANCELLED = set()
_CANCEL_LOCK = __import__('threading').Lock()

def cancel_subtask(batch_id, task_id):
    with _CANCEL_LOCK:
        _CANCELLED.add('%s:%s' % (batch_id, task_id))

def is_cancelled(batch_id, task_id):
    with _CANCEL_LOCK:
        return ('%s:%s' % (batch_id, task_id)) in _CANCELLED


# ==== [P1-6/P2 2026-12-06 bravo 二期] 重试·恢复·竞速·写租约 基础设施 ====
# 口径参照：Temporal Activity RetryPolicy（指数退避+次数上限）、LangGraph checkpointer
# （按快照恢复未完成节点）、ParaThinker（N 路并行推理取最优）。

def _retry_enabled():
    """重试开关：ZF_SWARM_RETRY=0/false/no/off 关闭（默认开）。"""
    return os.environ.get('ZF_SWARM_RETRY', '1').strip().lower() not in ('0', 'false', 'no', 'off')


def _resume_enabled():
    """断点恢复开关：ZF_SWARM_RESUME=0/false/no/off 关闭（默认开）。"""
    return os.environ.get('ZF_SWARM_RESUME', '1').strip().lower() not in ('0', 'false', 'no', 'off')


def _race_enabled():
    """竞速开关：ZF_SWARM_RACE=1/true/on 开启（默认关，显式 opt-in）。"""
    return os.environ.get('ZF_SWARM_RACE', '0').strip().lower() in ('1', 'true', 'yes', 'on')


def _lease_enabled():
    """写租约开关：ZF_SWARM_LEASE=0/false/no/off 关闭（默认开）。"""
    return os.environ.get('ZF_SWARM_LEASE', '1').strip().lower() not in ('0', 'false', 'no', 'off')


SWARM_RETRY_MAX = max(0, int(os.environ.get('ZF_SWARM_RETRY_MAX', '2') or '2'))     # 重试次数上限
SWARM_RETRY_BASE = max(0.1, float(os.environ.get('ZF_SWARM_RETRY_BASE', '0.5') or '0.5'))  # 退避基数秒
_RETRY_PROMPT = ('\n\n【重试提示·第 %d 次】上一次执行失败（失败原因摘录见下），请吸取教训换思路完成本目标，'
                 '禁止重复同一失败路径。\n【上次失败】%s')

# 写租约：goal 中声明【写目标】文件路径的子任务，运行前登记租约；同批内第二个
# 声明同路径的任务若与他人活跃租约冲突 → 该任务转只读串行等待（轮询让路），
# 防并发双写互相覆盖（G6 短板收口）。租约在 worker finally 统一释放。
_LEASE_LOCK = __import__('threading').Lock()
_LEASES = {}  # 归一化路径 -> batch_id:task_id


def _norm_lease_path(p):
    return str(p or '').replace('\\', '/').strip().lower().lstrip('./')


def _extract_write_targets(goal):
    """从 goal 提取【写目标】文件清单（逗号/顿号/分号/换行分隔，止于下一个【小节）。
    无声明返回 []（零开销兼容旧行为）。仅接受像路径的 token（ASCII 字母数字._-/\\，
    拒绝纯中文散文尾缀混入）。"""
    import re as _re
    m = _re.search(r'【写目标】\s*([^\u3010]+)', str(goal or ''))
    if not m:
        return []
    return [p for p in (_norm_lease_path(x) for x in
                        _re.split(r'[,，、;\s\n]+', m.group(1)) if x.strip())
            if _re.match(r'^[\w\-./\\]+$', p, _re.ASCII)]


def _lease_acquire_legacy(batch_id, task_id, targets):
    """纯旧表租约逻辑（内核桥与网关函数共用，禁止再走内核分流——防递归）。"""
    with _LEASE_LOCK:
        conflicts = []
        for p in (targets or []):
            holder = _LEASES.get(p)
            if holder and holder != '%s:%s' % (batch_id, task_id):
                conflicts.append({'path': p, 'holder': holder})
        if conflicts:
            return False, conflicts
        for p in (targets or []):
            _LEASES[p] = '%s:%s' % (batch_id, task_id)
        return True, []


def _lease_acquire(batch_id, task_id, targets):
    """尝试登记写租约。返回 (ok, 冲突清单)。ok=False 时 targets 全部未登记。
    [2026-12-06 三期] 网关：内核启用时走 task_kernel.bridge_acquire（K8s TTL 语义，
    ZF_KERNEL_LEASE_BRIDGE=on 内核为准/shadow 双写/off 纯旧表），否则纯旧表。
    递归审计：bridge_acquire 只调 _lease_acquire_legacy（不回走本函数），无环。"""
    if _kernel_gate():
        try:
            import task_kernel as _tk
            return _tk.bridge_acquire(batch_id, task_id, targets)
        except Exception as _e:
            _dbg('swarm', _e)  # 内核桥故障降级旧表（可用性优先）
    return _lease_acquire_legacy(batch_id, task_id, targets)


def _kernel_gate():
    """统一编排内核总开关（task_kernel.kernel_enabled 的容错包装，任何异常=关）。"""
    try:
        import task_kernel as _tk
        return _tk.kernel_enabled()
    except Exception:
        return False


def _lease_release_legacy(batch_id, task_id):
    """纯旧表释放（内核桥专用，禁止再走网关——防递归）。"""
    key = '%s:%s' % (batch_id, task_id)
    with _LEASE_LOCK:
        for p in [k for k, v in _LEASES.items() if v == key]:
            _LEASES.pop(p, None)


def _lease_release(batch_id, task_id):
    """释放该任务持有的全部租约（worker finally 兜底调用，异常安全）。
    [2026-12-06 三期] 网关：内核启用时走 task_kernel.bridge_release（同步清内核表），
    否则纯旧表。递归审计：bridge_release 只调 _lease_release_legacy，无环。"""
    if _kernel_gate():
        try:
            import task_kernel as _tk
            _tk.bridge_release(batch_id, task_id)
            return  # bridge_release 内已含旧表释放
        except Exception as _e:
            _dbg('swarm', _e)
    _lease_release_legacy(batch_id, task_id)


def _retry_backoff(attempt):
    """指数退避：base * 2^(attempt-1)，封顶 8s。attempt 从 1 起（第一次重试）。"""
    return min(8.0, SWARM_RETRY_BASE * (2 ** max(0, attempt - 1)))

class _Heartbeat(object):
    """write running status into persisted batch file; respond to cancel."""
    def __init__(self, batch_id, task_id):
        self.batch_id, self.task_id = batch_id, task_id
        self.cancelled = False
        self._set('running')
    def tick(self):
        self.cancelled = is_cancelled(self.batch_id, self.task_id)
        if self.cancelled:
            self._set('cancelled')
    def _set(self, st):
        try:
            import json as _json
            fp = os.path.join(_SWARM_STATE_DIR, 'batch-%s.json' % self.batch_id)
            if not os.path.exists(fp):
                return
            # [修复 2026-12-09 echo] Windows 并发碰撞退避：蜂群多 worker 并发
            # 「读→改→写→replace」同一 batch 文件时，os.replace 撞上其他进程
            # 正持有的读/写句柄 → PermissionError(13) 刷屏且状态写丢
            # （zf-server.log 00:08 实锤：sw-8839078795 五 pid 互踩）。
            # 读段/写段各带小步随机退避重试（总窗口≈0.5s），仍失败才降级 log。
            d = None
            for attempt in range(6):
                try:
                    with open(fp, encoding='utf-8') as f:
                        d = _json.load(f)
                    break
                except (PermissionError, FileNotFoundError, ValueError):
                    # ValueError 兜住 json.JSONDecodeError：并发 replace 瞬间
                    # 可读到撕裂内容（Extra data / 半截 JSON），退避重读即可
                    if attempt == 5:
                        break
                    time.sleep(0.02 * (2 ** attempt) + random.random() * 0.05)
            if d is None:
                return
            for t in d.get('tasks', []):
                if t.get('id') == self.task_id:
                    t['status'] = st
            # 原子覆盖：tmp+replace，避免与 _persist_batch 并发时互相覆盖丢状态
            # [修复 2026-11-23] tmp 名用 .hb.tmp 与 _persist_batch 的 .json.tmp 区分：
            # 两写者共用同名 tmp 时，一方 open(tmp,'w') 截断另一方刚写好的内容、
            # 或 os.replace 把对方载荷搬走 → 丢状态/内容错配
            tmp = fp + '.hb.tmp.%d' % os.getpid()
            last_err = None
            for attempt in range(6):
                try:
                    with open(tmp, 'w', encoding='utf-8') as f:
                        _json.dump(d, f, ensure_ascii=False)
                    os.replace(tmp, fp)
                    return
                except (PermissionError, OSError) as _e2:
                    last_err = _e2
                    if attempt == 5:
                        break
                    time.sleep(0.02 * (2 ** attempt) + random.random() * 0.08)
            log.info('[swarm_state] heartbeat _set failed batch=%s task=%s: %r' % (self.batch_id, self.task_id, last_err))
        except Exception as e:
            try:
                log.info('[swarm_state] heartbeat _set failed batch=%s task=%s: %r' % (self.batch_id, self.task_id, e))
            except Exception as _e:
                _dbg('swarm', _e)
    def finish(self, st='done'):
        self._set(st)


# -*- coding: utf-8 -*-
# 拆分分段模块：由原 dispatch_swarm.py 按行段【无改动】切分，由同名门面加载合并。
def _run_subtask(batch_id, task_id, goal, context, model_name, track='auto', allowed_tools=None, trace_id=None,
                 attempt=1, lease_wait=True):
    """线程池 worker：跑一个子任务并写回结果。任何异常都不能让线程崩掉。
    [P1-6 2026-12-06] attempt=重试轮次（1=首跑）；lease_wait=True 表示本任务因写租约冲突
    处于等待让路态（先轮询等他人释放租约，拿到后再开跑）。"""
    _allow = set(str(n) for n in allowed_tools) if allowed_tools else None  # 局部变量，线程安全
    t0 = time.time()
    _hb = _Heartbeat(batch_id, task_id)   # 心跳/取消：running 状态写状态文件，可被 cancel 置位
    _will_retry = False  # [P1-6] 写回前定夺是否重试（finally 据此决定是否释放租约）
    # [P2 写租约 2026-12-06] 开跑前获取写租约；冲突则轮询让路（同批内排队防写覆盖）。
    _my_targets = _extract_write_targets(goal) if _lease_enabled() else []
    if _my_targets:
        _lease_deadline = t0 + 300.0  # 让路等待上限 5 分钟，防止互等死锁
        while True:
            _ok, _conf = _lease_acquire(batch_id, task_id, _my_targets)
            if _ok or not lease_wait or time.time() > _lease_deadline:
                break
            time.sleep(0.2)
        if not _ok:
            # 让路超时仍冲突：降级只读执行（提示随 context 注入，不阻塞批次收口）
            context = (context or '') + ('\n\n[写租约冲突·降级只读] 与 %s 冲突路径: %s'
                                         '（请勿写入上述文件，改为只读调查或改写其他路径）'
                                         % (';'.join(c['holder'] for c in _conf), ','.join(_my_targets)))
    # D1 轻量链路追踪：子任务写一条 span（start/end 带同一 trace_id，可按 trace_id 串起全批链路）
    _span = None
    try:
        import trace_core as _tc
        _t = _tc.Trace(trace_id or _tc.new_trace_id('sw'))
        _span = _t.span('subtask', name='%s/%s' % (batch_id, task_id))
    except Exception:
        _span = None
    messages = []
    result = {'status': 'failed', 'output': '未知错误', 'model': model_name or '',
              'elapsed': round(time.time() - t0, 1)}
    try:
        # 赛道选模：未显式指定模型时按 track 分配（strong/fast/auto）
        if not model_name:
            model_name = _pick_model_by_track(track, goal)
        model = _resolve_model(model_name)
        messages = [
            {'role': 'system', 'content':
                '你是蜂巢（蜂群）子智能体，被主控派发执行子任务。你可以使用主控的全部工具'
                '（文件读写、代码运行、搜索、浏览器等，见工具列表），工作目录=项目根目录，路径用相对路径。'
                '路径铁律：所有文件产出只能写入当前项目根目录内（用相对路径）；'
                '严禁写入 C 盘安装/运行目录（如 ...\\Programs\\ 下）或其他项目/版本目录；'
                '若工具返回"路径守卫拦截"，说明目标越界，必须改为项目内相对路径重做，不得绕过守卫。'
                '规则：1) 先做再问，不要反问、不要寒暄；2) 一轮内尽量并行发出多个独立工具调用；'
                '3) 结论/产出为主，输出精炼；4) 读完文件必须在最终回复列出关键内容；'
                '5) 目标达成后立即停止调用工具、直接给出最终结论。'
                '6) 动手前先在心里把【子任务】目标复述一遍：要做的是什么、产出给谁用；'
                '如果目标里有验收标准(accept)，把它当作唯一的完成判据，结束时逐条对照，不满足就继续做或如实说明差距；'
                '不要做目标之外的事、不要改与目标无关的文件。'
                '双路验证协议：涉及删除/覆盖/加密/改配置等不可逆或关键操作时，必须先独立推理两次'
                '（两次都基于事实重新推导，不抄第一次结论），两次结论一致才执行；不一致时不要自作主张二选一，'
                '在最终回复开头标注【双路不一致】并分别列出两条结论及分歧点，交由主控裁决。'
                '【S3 提交纪律】凡修改了 server/** 下代码，收尾必须显式执行'
                ' git add <具体文件> && git commit -m "[fix] 改了什么/为什么"，'
                '禁止依赖自动快照收编改动；【S4 死锁SOP】凡排查"连接成功但不响应/卡死/死锁"，'
                '第一步必须先抓线程栈实锤卡点（运行 server/thread_dump.py），禁止直接读码瞎猜。'
                '【S5 写盘必核 2026-11-22】write/replace_text 返回 failed_summary 或 files[].error 时，'
                '本次不算写入成功，必须逐条修复重写后再收尾，禁止忽略失败文件直接给最终结论。'
                '双副本已消灭收口（a23f9cae），只写 public/** 单本即可，禁止再手工 copy 到 server/public。'},
            {'role': 'user', 'content':
                '【子任务】\n' + goal +
                ('\n\n【上下文（主控提供，含项目背景与已完成产出，供直接使用）】\n' + context if context else '')}
        ]
        try:
            # 朱峰底层全工具：schema 来自主控注册表，注册表失败则回退极简工具
            # 工具 schema 直接用对话框定义（单一事实源）；拿不到再回落 codex 注册表/蜂巢极简集
            dialog_tools = _load_dialog_tool_defs()
            if dialog_tools:
                tools = list(dialog_tools.values())
            else:
                full_tools, full_reg = _get_full_tools()
                tools = full_tools if full_tools else SWARM_MINI_TOOLS
            # 【2026-10-12】console 工具按开关过滤下发：ZF_AGENT_CONSOLE=off 时不给模型 schema（执行层双闸仍兜底）
            if os.environ.get('ZF_AGENT_CONSOLE', 'off').lower() != 'on':
                tools = [t for t in tools if (t.get('function', {}).get('name') or t.get('name')) != 'console']
            # 工具白名单继承：allowed_tools 非空时只暴露白名单内工具
            if allowed_tools:
                _allow = set(str(n) for n in allowed_tools)
                tools = [t for t in tools if (t.get('function', {}).get('name') or t.get('name')) in _allow]
            content = ''
            run_trunc = 0  # 【檄文#2】本任务连续截断计数
            for _round in range(_MAX_TOOL_ROUNDS):
                _hb.tick()
                if _hb.cancelled:
                    result = {'status': 'cancelled', 'output': '子任务被主控取消',
                              'model': model_name or '', 'elapsed': round(time.time() - t0, 1)}
                    return result
                payload = {'model': model['model_id'], 'messages': messages,
                           'temperature': 0.3, 'max_tokens': 16384,
                           'tools': tools}
                # [抗网络抖动] 超时/连接中断/5xx/429 指数退避重试，绝不一次抖动就判死
                # 【2026-10-22 修复】zf relay 线路 URL 已含 ?model=xxx，不能再拼 /chat/completions（404）
                _url = model['base'] + ('' if 'zf_models_relay' in model['base'] else '/chat/completions')
                r = _post_chat(_url,
                               payload, model['key'], TASK_TIMEOUT)
                r.raise_for_status()
                _resp = r.json()
                # [A2 token记账 2026-11-22] 防御式旁挂：usage 缺失/异常只记0，绝不影响主流程
                try:
                    from swarm_token_meter import extract_usage, record_usage
                    record_usage(batch_id=batch_id, task_id=task_id,
                                 model=model.get('name', ''),
                                 usage=extract_usage(_resp))
                except Exception as _e:
                    _dbg('swarm', _e)
                # 【檄文问题#2 修复 2026-12-01】截断即非完成：finish_reason=length 的回复
                # 一律不采信为终态。有工具调用：作废本批 tool_calls（防半截 JSON），注入
                # 继续提示让模型续写；无工具调用：整轮重试最多2次，连续截断判 failed。
                # 对照口径（Codex/DSH 同型响应均报失败）——截断产出不得标 done。
                _fin = (( _resp.get('choices') or [{}])[0] or {}).get('finish_reason') or ''
                if _fin == 'length':
                    _tmsg = _resp['choices'][0].get('message') or {}
                    _has_tc = bool(_tmsg.get('tool_calls'))
                    run_trunc += 1
                    if run_trunc <= 2:
                        _hint = ('[系统] 上一轮回复因 max_tokens 截断（finish_reason=length），'
                                 '内容不完整不可采信，已作废。请精简输出、分多轮给结论，'
                                 '或继续未完部分。')
                        if _has_tc:
                            # 半截 tool_calls 作废：补宿主消息+空结果，保持协议合法
                            messages.append(_tmsg)
                            for _tc0 in (_tmsg.get('tool_calls') or []):
                                messages.append({'role': 'tool',
                                                 'tool_call_id': (_tc0.get('id') or ''),
                                                 'content': '[本轮回复因长度截断已作废，工具未执行]'})
                        messages.append({'role': 'user', 'content': _hint})
                        continue
                    result = {'status': 'failed',
                              'output': '[连续截断] 上游连续3轮 finish_reason=length，'
                                        '输出被截断不可采信，按失败处理（不静默标 done）',
                              'model': model.get('name', ''),
                              'elapsed': round(time.time() - t0, 1)}
                    return result
                msg = _resp['choices'][0]['message']
                content = msg.get('content') or ''
                tool_calls = msg.get('tool_calls') or []
                if not tool_calls:
                    break
                messages = messages + [msg]
                for tc in tool_calls:
                    fn = (tc.get('function') or {}).get('name') or ''
                    try:
                        args = __import__('json').loads((tc.get('function') or {}).get('arguments') or '{}')
                    except Exception:
                        args = {}
                    if _allow and fn not in _allow:
                        ok, out = False, '工具 %s 不在本批次白名单内，已拒绝执行' % fn
                    else:
                        ok, out = _exec_dialog_tool(fn, args)
                        if not ok and not _load_dialog_tool_defs():
                            # 对话框注册表不可用时回落内置极简实现
                            ok, out = _exec_tool(fn, args)
                    out = ('ok: ' if ok else 'error: ') + str(out)[:_MAX_OUTPUT_CHARS]
                    messages.append({'role': 'tool',
                                     'tool_call_id': tc.get('id') or '',
                                     'content': out[:_MAX_OUTPUT_CHARS]})
                content = ''  # 还有工具轮，最终以无工具调用那轮为准
            if not content.strip():
                # 兜底：不带工具、禁思考再要一次纯文本总结
                # 【檄文问题#8 修复 2026-12-01】原 messages[-2:] 会丢掉原始目标（messages[1]），
                # 模型只看到末尾工具结果却不知要总结什么 → 语境缺失（17号请求16666B→1049B 实锤）。
                # 改为：system + 原始用户目标 + 末尾 2 条（最新工具结果）+ 指令，语境完整。
                # 【檄文问题#5】该调用带批次上下文入账（note=fallback_summary），不再漏账。
                try:
                    _sum_msgs = ([messages[0], messages[1]] if len(messages) > 2 else list(messages))
                    _sum_msgs = _sum_msgs + messages[-2:] + [
                        {'role': 'user',
                         'content': '请结合【子任务】原始目标与以上工具结果，直接给出最终结论，不要调用任何工具。'}]
                    content = _chat(model, _sum_msgs, batch_id=batch_id, task_id=task_id,
                                    note='fallback_summary')
                except Exception:
                    content = ''
            if not content.strip():
                # 最终兜底：从工具结果里提取关键信息拼成产出
                tool_lines = [m2['content'][:200] for m2 in messages if m2.get('role') == 'tool']
                if tool_lines:
                    content = '[工具结果汇总]\n' + '\n---\n'.join(tool_lines[-3:])
            # [闭环修复 2026-11-02 收口③] 协议化 FINAL 标记优先：正文含 ===FINAL=== 时取标记后的最终结论，
            # 避免靠"哪轮是结论"启发式猜测；未用协议的旧任务走原逻辑不受影响
            if '===FINAL===' in content:
                content = content.split('===FINAL===')[-1].strip() or content
            # [闭环修复 2026-11-02] 保留首轮 assistant 正文为 first_output，防最终结论异常时信息丢失
            _first = next((m.get('content') or '' for m in messages
                           if m.get('role') == 'assistant' and isinstance(m.get('content'), str) and m.get('content').strip()), '')
            # [P1-3 收尾硬校验 2026-11-22] goal 带【产出文件】清单时逐文件核验：
            # 存在 + 任务窗口内有写入 + 非空。不过 → 不记 done，差距喂回主控重派。
            # 这是"done≠实现"的制度性收口：模型停止调工具不再等于完成。
            _vok, _vgap = True, ''
            try:
                _vok, _vgap = _verify_targets(goal, t0, _SWARM_WORKDIR)
            except Exception as _e:
                _dbg('swarm', _e)
                # 校验自身异常不阻塞主流程（fail-open 到旧行为）
            if not _vok:
                result = {'status': 'failed',
                          'output': ('[收尾硬校验未过] 子任务声称完成，但产出文件核验不符：%s。'
                                     '请主控据此重派或人工补做；子任务文本结论见 first_output。' % _vgap)[:500],
                          'first_output': _first[:2000],
                          'model': model['name'], 'elapsed': round(time.time() - t0, 1)}
                return result
            # 【alpha 檄文#3 修复 2026-12-01】上游 finish_reason=length 时，正文是被硬生生
            # 掐断的半截话，此时若让 worker 走兜底总结，等于「截断话术充数」→ 状态会谎报 done。
            # 对齐 Codex/DSH 裁决口径：截断产出按 failed 处理，主控可凭 first_output 看到断句
            # 证据（first_output 保留在响应里），由主控决定重派。
            _fr = ((_resp.get('choices') or [{}])[0] or {}).get('finish_reason')
            if _fr == 'length':
                result = {'status': 'failed',
                          'output': ('[上游截断] finish_reason=length，产出被 max_tokens 掐断，'
                                     '拒绝以半截话术充数完成（对齐 Codex/DSH 裁决口径）。'
                                     '断句证据见 first_output；请主控重派或调大 max_tokens。')[:500],
                          'first_output': _first[:2000],
                          'model': model['name'], 'elapsed': round(time.time() - t0, 1)}
                return result
            result = {'status': 'done', 'output': content,
                      'first_output': _first[:2000],
                      'model': model['name'], 'elapsed': round(time.time() - t0, 1)}
        except Exception as e:
            result = {'status': 'failed', 'output': str(e)[:500],
                      'model': model_name or '', 'elapsed': round(time.time() - t0, 1)}
            # [P1④闭环修复 2026-11-03] 401/403 鉴权失败专项告警：key 失效会静默吞掉整批蜂群产出，必须显式标记
            if '401' in str(e) or '403' in str(e):
                result['alert'] = 'AUTH_FAIL'
                result['output'] = ('[鉴权失败告警] 模型 %s 返回 401/403，key 可能已失效，'
                                    '请检查密钥配置: %s' % (model_name or '', str(e)[:300]))[:500]
                try:
                    with open(os.path.join(os.path.dirname(__file__), '..', 'logs',
                                           'swarm_auth_alerts.log'), 'a', encoding='utf-8') as f:
                        f.write('%s AUTH_FAIL model=%s batch=%s task=%s err=%s\n'
                                % (time.strftime('%Y-%m-%d %H:%M:%S'), model_name or '',
                                   batch_id, task_id, str(e)[:200]))
                except Exception as _e:
                    _dbg('swarm', _e)
            # 条件触发仲裁：失败且开启开关时，自动换备用模型重跑一次
            try:
                if os.environ.get('ZF_SWARM_ARBITRATE', '1').strip() in ('1', 'true', 'yes'):
                    cur_name = (locals().get('model') or {}).get('name') or (model_name or '')
                    for fb in _fallback_models(cur_name):
                        try:
                            fb_model = _resolve_model(fb)
                            # 【檄文#5 2026-12-01】仲裁重跑同带批次上下文入账，不再漏账
                            # 【S1 降级提示词 2026-12-05 alpha】重跑带失败教训：告知备用模型
                            # 上一路怎么死的，要求换思路，不重蹈失败路径（对标 AutoGen 重试附错误上下文）
                            _fb_msgs = list(messages) + [{'role': 'user', 'content': (
                                '[降级仲裁] 上一模型 %s 执行失败：%s。'
                                '请换思路完成同一【子任务】目标，避免重蹈失败路径'
                                '（如某工具/文件/接口报错，改用其他方法或先验证可行性）。'
                                % (cur_name, str(e)[:300]))}]
                            content = _chat(fb_model, _fb_msgs, batch_id=batch_id,
                                            task_id=task_id, note='arbitrate_rerun')
                            # [P1-3 2026-11-22] 仲裁重跑走 _chat 无工具纯文本，写不了文件：
                            # 原 goal 要求产出文件时，核验不过就不给 done（否则重跑反而洗白失败）
                            _fv_ok, _fv_gap = True, ''
                            try:
                                _fv_ok, _fv_gap = _verify_targets(goal, t0, _SWARM_WORKDIR)
                            except Exception as _e:
                                _dbg('swarm', _e)
                            if _fv_ok:
                                result = {'status': 'done', 'output': content,
                                          'model': fb_model['name'] + '(仲裁重跑)',
                                          'elapsed': round(time.time() - t0, 1)}
                            else:
                                result = {'status': 'failed',
                                          'output': ('[收尾硬校验未过][仲裁重跑为纯文本无工具，产出文件核验不符：%s]'
                                                     ' | 原始失败: %s' % (_fv_gap, str(e)[:200]))[:500],
                                          'model': fb_model['name'] + '(仲裁重跑)',
                                          'elapsed': round(time.time() - t0, 1)}
                            break
                        except Exception:
                            continue
            except Exception as e2:
                result = {'status': 'failed', 'output': (str(e) + ' | 仲裁失败: ' + str(e2))[:500],
                          'model': model_name or '', 'elapsed': round(time.time() - t0, 1)}
    except Exception as e:
        # 模型解析等前置失败也必须有结果，不能让线程崩掉
        result = {'status': 'failed', 'output': str(e)[:500],
                  'model': model_name or '', 'elapsed': round(time.time() - t0, 1)}
    finally:
        # D1: 结束子任务 span（观测永不影响主流程）
        if _span is not None:
            try:
                _span.end(status=result.get('status') or 'failed',
                          model=result.get('model'), elapsed=result.get('elapsed'))
            except Exception as _e:
                _dbg('swarm', _e)
        # 无论成功失败，必须把结果写回批次表并唤醒 collect，绝不留挂死任务。
        # [P1-6 2026-12-06 重试根治] 写回前先定夺是否重试：将重试的任务以 running 态写回
        # （不计终态 → 批次不会提前收口/notify 空翻，DAG 后继保持等待），锁外退避后重投；
        # 语义对齐 Temporal RetryPolicy（重试中的 Activity 不产生终态事件）。
        _will_retry = False
        if (_retry_enabled() and str(result.get('status')) == 'failed'
                and attempt <= SWARM_RETRY_MAX and not is_cancelled(batch_id, task_id)):
            _will_retry = True
            result = dict(result)
            result['status'] = 'running'
            result['retry_of'] = attempt  # 本轮失败记录（下一轮成功后随写回落表）
            result.pop('ended_at', None)
        elif attempt > 1:
            result = dict(result)
            result['retry_of'] = attempt  # [P1-6] 终轮终态也带执行轮次（语义=最终执行于第 N 轮）
        try:
            with _COND:
                b = _BATCHES.get(batch_id)
                if b:
                    for t in b['tasks']:
                        if t['id'] == task_id:
                            t.update(result)
                            t['ended_at'] = time.time() if not _will_retry else None
                            break
                    b['done_count'] = sum(1 for t in b['tasks']
                                          if t['status'] in ('done', 'failed', 'cancelled'))
                    if b['done_count'] >= len(b['tasks']):
                        b['status'] = 'done'
                    _kernel_gate_release(b)  # [alpha复审整改] 批终态归还内核背压槽位（幂等标记防重复）
                    _COND.notify_all()
        except Exception as _e:
            _dbg('swarm', _e)
        if _will_retry:
            # 锁外退避后重投（attempt+1，带上次失败摘录的重试提示）；本轮无终态 →
            # 不解锁后继也不级联（DAG 决策延迟到重试轮跑出终态）。
            try:
                time.sleep(_retry_backoff(attempt))
                _EXECUTOR.submit(_run_subtask, batch_id, task_id, goal,
                                 (context or '') + (_RETRY_PROMPT
                                                    % (attempt, str(result.get('output') or '')[:400])),
                                 model_name, track, allowed_tools, trace_id,
                                 attempt + 1, lease_wait)
                _dbg('swarm', 'retry #%d scheduled: %s/%s' % (attempt, batch_id, task_id))
            except Exception as _e:
                _dbg('swarm', _e)
        else:
            # [P0-DAG] 本任务已终态（写回后）→ 解锁就绪后继投递 / 前置异常级联跳过后代。
            # 锁外调用（写回块已退出 _COND），函数内部短持 _COND，无同锁重入（纪律五.4 已审计）。
            try:
                _dag_unlock_and_submit(batch_id, task_id, str(result.get('status') or 'failed'))
            except Exception as _e:
                _dbg('swarm', _e)
        # P1: 无论成功/失败/取消，都必须落一份收尾状态到 batch json（failed 不再无收尾）
        try:
            _hb.finish(str(result.get('status') or 'done'))
            _persist_batch(batch_id)
        except Exception as _e:
            _dbg('swarm', _e)
        # [P2 写租约 2026-12-06] worker 终局租约处理：重试中跨轮持有（防旧轮 finally
        # 洗掉新轮刚获取的租约）；终局/重投失败才释放防泄漏。
        if not _will_retry:
            try:
                _lease_release(batch_id, task_id)
            except Exception as _e:
                _dbg('swarm', _e)


# ---------- 对外接口 ----------

def _extract_target_files(goal):
    """P1-3 收尾硬校验：从 goal 提取【产出文件】小节的相对路径清单。
    格式：【产出文件】a.py, b/c.js（逗号/顿号/分号/换行分隔均可，止于下一个【小节）。
    【2026-11-22 第四轮复审】支持多行清单——主控常把列表写成多行，原正则遇换行截断
    会漏掉第二行起的文件（漏验不误杀，但校验不完整）。
    无该小节返回 ([], 0)（兼容旧任务，跳过校验）。【檄文#9 复验补丁 2026-12-01】
    返回值统一为 (files, 溢出数) 元组——初版洞A修复漏改本分支仍返回裸 []，调用点
    L1167 解包 ValueError 被上层 except 静默吞掉，无小节场景校验直接降级直通
    （charlie 复验 CASE1 实证）。"""
    import re as _re
    m = _re.search(r'【产出文件】\s*([^\u3010]+)', str(goal or ''))
    if not m:
        return [], 0
    parts = _re.split(r'[,，;；、\n]+', m.group(1))
    files = [p.strip().strip('"\'') for p in parts if p.strip()]
    # 【檄文#9 洞A 修复 2026-12-01】[:50] 静默截断 → 宽松上限 500 + 溢出数显式回传
    # （PDF 实证：第 51 份文件免检。返回 (files, 溢出数)，溢出由 _verify_targets 写进差距描述对账，
    #  对齐附录 I.5 显式限额）。
    if len(files) > 500:
        return files[:500], len(files) - 500
    return files, 0


def _extract_content_expectations(goal):
    """【檄文#9 洞C 2026-12-01】解析可选【产出内容】小节：条目 `文件=期望子串`，
    分隔符同【产出文件】。返回 {文件: 期望子串}；无法解析的条目忽略。"""
    import re as _re
    m = _re.search(r'【产出内容】\s*([^\u3010]+)', str(goal or ''))
    if not m:
        return {}
    out = {}
    for p in _re.split(r'[,，;；、\n]+', m.group(1)):
        if '=' not in p:
            continue
        k, _, v = p.partition('=')
        k = k.strip().strip('"\'')
        if k and v.strip():
            out[k] = v.strip()
    return out


def _verify_targets(goal, started_at, project_root):
    """P1-3 收尾硬校验：目标文件存在 + 任务窗口内有写入 + 非空；可选【产出内容】
    小节逐文件比对期望子串（无该小节时实现保证=非空文件+窗口内写入，不虚称内容校验）。
    返回 (ok, 差距描述)。ok=True 表示通过或无需校验（goal 无【产出文件】）。
    纯 os 层实现，不走 git（线程池里 git 是全局单锁，收尾阶段不加剧排队；
    且并发会话下 git diff 会互相污染，文件级判据才是本任务自己的证据）。"""
    targets, _overflow = _extract_target_files(goal)
    _content_map = _extract_content_expectations(goal)
    if not targets:
        return True, ''
    # 【2026-11-22 复审修复】熔断探针被强制改为只读前缀 goal，原 goal 里可能残留
    # 【产出文件】小节——探针禁止写文件，核验必然不过，会被误判 failed。探针免核验。
    if '【熔断探针·只读】' in str(goal):
        return True, ''
    missing, stale, empty, _content_mismatches = [], [], [], []
    # 【檄文#9 洞B 修复 2026-12-01】slack 30→1：同机 os.path.getmtime 与 time.time()
    # 同钟源，NTFS mtime 粒度足够，开工前 1 秒以上的旧文件就该拒收；原 30 秒窗口
    # 会让「开工前 29 秒的陈旧产物」蒙混过关（PDF 第9章实证）。
    slack = 1    # mtime 粒度/时钟抖动余量（同机同钟）
    for name in targets:
        if not name or name.startswith(('..', '/')) or (len(name) > 1 and name[1] == ':'):
            continue   # 相对路径铁律之外的写法不核验（路径守卫本来就会拦）
        fp = name if os.path.isabs(name) else os.path.join(project_root, name.replace('/', os.sep))
        try:
            if not os.path.isfile(fp):
                missing.append(name)
                continue
            if os.path.getsize(fp) == 0:
                empty.append(name)
                continue
            if os.path.getmtime(fp) < started_at - slack:
                stale.append(name)
            # 【檄文#9 洞C】goal 声明了期望内容片段的文件，读回做包含校验（2MB 封顶防病态大文件）
            _exp = _content_map.get(name)
            if _exp:
                try:
                    with open(fp, 'r', encoding='utf-8', errors='replace') as _f:
                        _txt = _f.read(2 * 1024 * 1024)
                    if _exp not in _txt:
                        _content_mismatches.append('%s(缺期望片段)' % name)
                except OSError:
                    _content_mismatches.append('%s(内容不可读)' % name)
        except OSError:
            missing.append(name)
    bad = []
    if _overflow:
        # 【檄文#9 洞A】宽松上限 500 截掉的部分，显式进差距描述（不再无声免检）
        bad.append('产出文件清单超宽松上限500，%d 份未纳入核验' % _overflow)
    if missing:
        bad.append('未创建: %s' % ', '.join(missing[:8]))
    if stale:
        bad.append('任务期间未更新(mtime早于开工): %s' % ', '.join(stale[:8]))
    if empty:
        bad.append('空文件: %s' % ', '.join(empty[:8]))
    if _content_mismatches:
        bad.append('内容不符: %s%s' % (
            ', '.join(_content_mismatches[:8]),
            (' (另%d项未列)' % (len(_content_mismatches) - 8)) if len(_content_mismatches) > 8 else ''))
    return (not bad), ('；'.join(bad) if bad else '')


def _is_hard_bug(goal):
    """【S1 2026-10-17 熔断分流】疑难 Bug 识别：死锁/卡死/无响应类任务禁止并行改码。
    关键词刻意收窄（不收"卡"单字，避免误伤 UI 类任务）。"""
    import re as _re
    return bool(_re.search(r'死锁|卡死|不发字|无响应|hang|连接成功但', str(goal), _re.I))


# 探针只读白名单：熔断命中时辅助会话仅允许只读/搜索/抓栈类工具
_PROBE_READ_TOOLS = ['read_file', 'read_lines', 'search_in_files', 'find_files',
                     'tree_dir', 'file_info', 'run_code', 'get_tool_result',
                     'project_record', 'browser_control']


# ---------- [P0-DAG 2026-12-05 bravo] 任务间依赖图（depends_on + Kahn 环检测；参照 LLMCompiler DAG executor 思想） ----------

def _dag_enabled():
    """DAG 开关：ZF_SWARM_DAG=0/false/no/off 时完全回退旧行为（全并行、零校验）。"""
    return os.environ.get('ZF_SWARM_DAG', '1').strip().lower() not in ('0', 'false', 'no', 'off')


def _dag_validate(tasks, enabled):
    """校验批内各任务的 depends_on（业务序号，从 1 起）并做 Kahn 环检测。
    返回 deps_map {序号: [前置序号,...]}；关闭/无依赖时返回 {}（与旧行为逐字节兼容）；
    序号越界/自依赖/非整数/存在环 → raise ValueError（submit 在注册批次前拒单，不残留半截批次）。"""
    if not enabled:
        return {}
    n = len(tasks or [])
    deps_map = {}
    for i, tk in enumerate(tasks or []):
        raw = (tk or {}).get('depends_on') or []
        if not raw:
            continue
        ds = set()
        for d in raw:
            try:
                dn = int(d)
            except (TypeError, ValueError):
                raise ValueError('swarm DAG: depends_on 必须是整数任务序号，收到 %r' % (d,))
            if dn < 1 or dn > n:
                raise ValueError('swarm DAG: depends_on 序号 %d 越界（本批共 %d 个任务）' % (dn, n))
            if dn == i + 1:
                raise ValueError('swarm DAG: 任务 %d 依赖自身' % (i + 1))
            if not str((tasks[dn - 1] or {}).get('goal') or '').strip():
                raise ValueError('swarm DAG: 依赖目标任务 %d 的 goal 为空，无法作为依赖' % dn)
            ds.add(dn)
        deps_map[i + 1] = sorted(ds)
    if not deps_map:
        return {}
    indeg = {no: len(ds) for no, ds in deps_map.items()}
    succs = {}
    for no, ds in deps_map.items():
        for d in ds:
            succs.setdefault(d, []).append(no)
    q = [i + 1 for i in range(n) if indeg.get(i + 1, 0) == 0]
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
        raise ValueError('swarm DAG: 依赖成环，涉及任务序号: %s' % cyc)
    return deps_map


def _dag_unlock_and_submit(batch_id, finished_task_id, finished_status):
    """[P0-DAG] worker 收尾时调用：前置任务终态后解锁就绪后继并投递（ZF_SWARM_REF 开启时把前置
    产出摘要注入后继 context）；前置失败/取消时级联跳过所有未提交后代（标 cancelled 计入 done_count）。
    锁审计（纪律五.4）：本函数内部短持 _COND 读写 dag 表与任务状态；_EXECUTOR.submit 在锁外
    （仅入队非阻塞）；唯一调用点 = _run_subtask 的 finally 块（_COND 块外）→ 无同锁重入路径。
    ZF_SWARM_DAG=0 或批次无 dag 表时直接 return（零开销，向后兼容纯并行批）。"""
    if not _dag_enabled():
        return
    if str(finished_status) == 'retrying':
        # [P1-6 2026-12-06] 本任务失败但还有重试轮次：既不解锁后继也不级联跳过，
        # 等 retry 轮跑出终态（done/failed 榨干重试）再来定夺。
        return
    ready_items = []
    with _COND:
        b = _BATCHES.get(batch_id)
        if not b:
            return
        dag = b.get('dag') or {}
        node = dag.get(finished_task_id)
        if not node:
            return
        _mn = b.get('model_name')
        _trace = b.get('trace_id')
        if str(finished_status) == 'done':
            # 成功：后继入度-1，归零者收集投递参数（含前置产出注入）
            _ref_on = os.environ.get('ZF_SWARM_REF', '1').strip().lower() not in ('0', 'false', 'no', 'off')
            _out_by_tid = {}
            if _ref_on:
                for t in b.get('tasks', []):
                    if t.get('status') == 'done':
                        _out_by_tid[t['id']] = str(t.get('output') or '')[:2000]
            for sid in (node.get('succs') or []):
                nd = dag.get(sid)
                if not nd:
                    continue
                nd['indeg'] = int(nd.get('indeg') or 0) - 1
                if nd['indeg'] > 0:
                    continue
                _tk = None
                for t in b.get('tasks', []):
                    if t['id'] == sid:
                        _tk = t
                        break
                if not _tk or _tk.get('status') != 'pending':
                    continue
                _tk['status'] = 'running'
                _ctx = str(_tk.get('context') or '')
                if _ref_on:
                    _parts = []
                    for dtid in (nd.get('deps') or []):
                        _o = _out_by_tid.get(dtid)
                        if _o:
                            _parts.append('[前置任务 %s 产出]\n%s' % (dtid, _o))
                    if _parts:
                        _ctx = ((_ctx + '\n\n') if _ctx else '') + '\n\n'.join(_parts)
                ready_items.append((sid, _tk, nd.get('allow'), _ctx))
        else:
            # 失败/取消：级联跳过全部未终态后代（传递闭包，只动 pending 任务）
            _stack = list(node.get('succs') or [])
            _seen = set()
            while _stack:
                _sid = _stack.pop()
                if _sid in _seen:
                    continue
                _seen.add(_sid)
                _nd = dag.get(_sid)
                if not _nd:
                    continue
                _stack.extend(_nd.get('succs') or [])
                for t in b.get('tasks', []):
                    if t['id'] == _sid and t.get('status') == 'pending':
                        t['status'] = 'cancelled'
                        t['output'] = ('[DAG级联] 前置任务 %s 异常终态(%s)，本任务跳过'
                                       % (finished_task_id, finished_status))[:500]
                        t['ended_at'] = time.time()
            b['done_count'] = sum(1 for t in b.get('tasks', [])
                                  if t.get('status') in ('done', 'failed', 'cancelled'))
            if b.get('done_count') >= len(b.get('tasks', [])):
                b['status'] = 'done'
            _kernel_gate_release(b)  # [alpha复审整改] DAG级联批终态归还内核背压槽位（与 _run_subtask 终态点同配对）
            _COND.notify_all()
    # 锁外投递就绪后继（context 用注入前置产出后的版本）
    for sid, _tk, _allow, _ctx in ready_items:
        try:
            _EXECUTOR.submit(_run_subtask, batch_id, sid,
                             _tk.get('goal') or '', _ctx,
                             _mn, _tk.get('track') or 'auto',
                             _allow, _trace)
        except Exception as _e:
            _dbg('swarm', _e)


def submit(tasks, model_name=None, shared_context='', allowed_tools=None):
    """提交一批子任务并立刻并发启动（对外入口，alpha复审整改 2026-12-06 拆 wrapper/impl）。
    wrapper 职责：schema 校验 + 背压闸 + 幂等收口；真实现见 _submit_impl。
    幂等「查重→执行→绑定」在 kernel.submit_idempotent 锁内原子完成——修复原手工
    idem_lookup↔idem_bind 跨整个提交流程的 TOCTOU（同 key 并发双双 miss 后双双执行）。
    replay=True 时宿主零执行直接返回原批次（Temporal AllowDuplicate 语义）。
    impl 的业务异常原样上抛不降级重试（防双执行）；内核机制故障（import/校验/闸）降级直提。
    ZF_TASK_KERNEL=0 全部旁路（零回归）。"""
    if not tasks or not isinstance(tasks, list):
        raise ValueError('tasks 不能为空')
    # ==== [三期 2026-12-06 bravo] 统一编排内核接线 ====
    _gate_held = False  # enforce 模式占用的背压槽位（批次终态归还，终态点配对 _kernel_gate_release）
    if _kernel_gate():
        _tk = None
        try:
            import task_kernel as _tk
            # ① schema 校验（fail-closed 前置拒单：结构非法在注册批次前抛出，不残留半截批次；
            #    空 goal 占位任务沿用旧行为跳过，不因 schema 拒单——向后兼容）
            for _i, _raw in enumerate(tasks):
                if not str((_raw or {}).get('goal') or '').strip():
                    continue
                _wn = []
                _tk.normalize_task(_raw, index=_i + 1)
                del _wn
            # ② 背压闸（默认观测计数零行为变化；ZF_KERNEL_GATE_ENFORCE=1 时超载拒单防雪崩）
            _enforce = os.environ.get('ZF_KERNEL_GATE_ENFORCE', '0').strip().lower() in ('1', 'true', 'yes', 'on')
            if _enforce and not _tk.GATE.try_acquire():
                raise ValueError('编排背压：全局在途任务已满(%s)，本批 %d 个任务拒单防雪崩'
                                 % (_tk.GATE.stats(), len(tasks)))
            _gate_held = _enforce
        except ValueError:
            raise  # 业务拒单（schema/背压）原样上抛
        except Exception as _e:
            _dbg('swarm', _e)  # 内核自身故障不拦批（可用性优先）
            _gate_held = False
        # ③ 幂等：查重→执行→绑定锁内原子。闭包透传 _gate_held（批终态归还槽位）；
        #    impl 异常不重试不降级（重试有双执行风险），槽位先归还再上抛。
        if _tk is not None:
            def _fn(t, m, s, a, _gh=_gate_held):
                return _submit_impl(t, m, s, a, _gh)
            try:
                _bid, _replay = _tk.submit_idempotent(
                    _fn, tasks, model_name, shared_context, allowed_tools)
                if _replay:
                    log('swarm submit idempotent replay -> batch=%s' % _bid)
                    if _gate_held:
                        try:
                            _tk.GATE.release()  # 重放未产生新批次，立即归还槽位
                        except Exception:
                            pass
                return _bid
            except Exception:
                if _gate_held:
                    try:
                        _tk.GATE.release()  # impl 失败未产生新批次，归还槽位
                    except Exception:
                        pass
                raise
    return _submit_impl(tasks, model_name, shared_context, allowed_tools)


def _kernel_gate_release(b):
    """批次终态时归还内核背压槽位（仅 enforce 占槽批次；每批幂等至多一次）。
    [alpha复审整改 2026-12-06] 原先 try_acquire 无配对 release——enforce 开启后计数只增
    不减，累计 16 批后所有后续提交被永久拒单（饥饿）。"""
    if not b.get('_gate_held') or b.get('_gate_released'):
        return
    b['_gate_released'] = True
    try:
        import task_kernel as _tk
        _tk.GATE.release()
    except Exception as _e:
        _dbg('swarm', _e)


def _submit_impl(tasks, model_name=None, shared_context='', allowed_tools=None, _gate_held=False):
    """提交一批子任务并立刻并发启动（原 submit 真实现；仅经 submit wrapper 的内核幂等锁调用）。"""
    # 【协议统一 schema 2026-12-06 alpha】入口强校验（protocol_schemas 门）：
    # goal 空批内即拒（原来 worker 深处才炸）、track 形态闸、depends_on int 闸；
    # extra 字段全保留（PreserveModel），与旧路径 100% 兼容。校验失败抛
    # SchemaViolation（含 loc 路径），调用方（HTTP/工具层）可直接转 400。
    try:
        import protocol_schemas as _ps
        tasks = _ps.normalize_swarm_tasks(tasks)
    except ImportError:
        pass  # 零硬依赖：模块缺失时维持旧路径（goal 空由 worker 兜底）
    # 【檄文问题#1 修复 2026-12-01】单批上限保留 20（并发池保护），但不再静默截断：
    # 被拒任务记录进批次 rejected（含业务序号+目标摘要），随 status/collect/落盘 json
    # 一并对账，消灭"提交100只跑20、批次还报20/20完成"的无声裁单。
    if len(tasks) > 20:
        _rejected = [{'no': i + 21, 'goal': str((tk or {}).get('goal') or '')[:80]}
                     for i, tk in enumerate(tasks[20:])]
    else:
        _rejected = []
    tasks = tasks[:20]  # 单批上限
    # [P0-DAG 2026-12-05 bravo] 依赖图校验（depends_on 业务序号 + Kahn 环检测）：
    # 在批次注册之前拒单（不残留半截批次）；ZF_SWARM_DAG=0 或无依赖时返回 {}（与旧行为兼容）
    _deps_map = _dag_validate(tasks, _dag_enabled())
    # 【S1 熔断分流】疑难任务命中 → 降并发：仅主诊可写，其余转只读探针
    _hard = any(_is_hard_bug((tk or {}).get('goal')) for tk in tasks)
    _main_idx_done = [False]  # 闭包标记：第一个任务是否已按主诊派出
    if _hard:
        try:
            import trace_core as _tc0
            _tc0.Trace(_tc0.new_trace_id('sw')).event(
                'swarm_fuse', name='hard_bug_detected', status='running',
                tasks=len(tasks))
        except Exception as _e:
            _dbg('swarm', _e)
    batch_id = 'sw-' + uuid.uuid4().hex[:10]
    # 【fix2#144 2026-12-04】批次数上限：常驻内存 _BATCHES 只留最近 100 批（原 30 是
    # GC 触发线，submit 高频时 GC 前仍可膨胀）；且首个任务登记前先 persist——
    # persist 落盘失败按 fail-closed 拒单（批次状态可恢复优先于接单量）。
    if len(_BATCHES) >= 100:
        raise ValueError('蜂群批次过多(>=100)，请先 collect/清理历史批次再提交')
    now = time.time()
    # D1: 每批生成 trace_id，批次事件落 trace JSONL，子任务继承同一 trace_id
    _trace_id = None
    try:
        import trace_core as _tc
        _trace_id = _tc.new_trace_id('sw')
        _tc.Trace(_trace_id).event('swarm', name='batch/%s' % batch_id,
                                   status='running', tasks=len(tasks))
    except Exception:
        _trace_id = None
    # 【alpha 修正 2026-12-01】batch 创建必须在 try/except 之外：bravo 修复檄文#1 时
    # 误把它放进 except 分支，trace 正常路径 batch 未定义 → 下方 _BATCHES[batch_id] = batch
    # 直接 NameError，蜂群 submit 全线崩溃（回归事故，已修正）。
    batch = {'id': batch_id, 'status': 'running', 'created_at': now,
             'done_count': 0, 'tasks': [], 'trace_id': _trace_id,
             'rejected': _rejected,  # 【檄文#1】被单批上限拒绝的任务，显式留痕可对账
             '_gate_held': _gate_held, '_gate_released': False}  # 内核背压槽位归还标记（_kernel_gate_release 配对用）
    # 【v52 #1329 修正 2026-12-04】先注册再落盘：原顺序 persist 在注册前，
    # _BATCHES.get(batch_id)=None → persist 空操作，拒单分支永不触发（复验#1329）。
    with _LOCK:
        _BATCHES[batch_id] = batch
        # GC：只留最近 MAX_BATCHES 批
        if len(_BATCHES) > MAX_BATCHES:
            for k in sorted(_BATCHES, key=lambda k: _BATCHES[k]['created_at'])[:-MAX_BATCHES]:
                b = _BATCHES[k]
                if b['status'] == 'done':
                    del _BATCHES[k]
    try:
        _persist_batch(batch_id)  # 注册后落盘，persist 才读得到批次；失败回滚注册=拒单真成立
    except (OSError, ValueError, TypeError) as _e:
        with _LOCK:
            _BATCHES.pop(batch_id, None)
        log('swarm submit persist fail, reject batch %s: %s' % (batch_id, _e))
        raise RuntimeError('批次持久化失败，已拒单（fail-closed，防状态丢失）: %s' % _e)
    # 【修复 2026-11-23】先注册后提交语义不变：注册仍先于下方任何任务投递。
    # [B-05 修复 2026-12-03] 两段式提交：先在 _LOCK 内原子登记全部任务表，再统一锁外投递。
    # 原实现「锁外 append + 立即 submit」：第 1 个任务可能抢跑完成、收尾写回时 tasks 表
    # 只登记了一半，collect/status 持锁读到半截批次即可能提前判收口，剩余任务结果丢失
    # （审计报告 B-05）。登记全部后再投递，投递顺序不变。
    _pending = []
    _biz_tid = {}  # [P0-DAG] 业务序号(1 起) → 任务 id 映射
    for i, tk in enumerate(tasks):
        goal = str((tk or {}).get('goal') or '').strip()
        if not goal:
            continue
        tid = 'st-%d-%s' % (i + 1, uuid.uuid4().hex[:6])
        _biz_tid[i + 1] = tid
        task = {'id': tid, 'goal': goal[:20000], 'status': 'running',
                'context': str((tk or {}).get('context') or '')[:60000],
                'track': str((tk or {}).get('track') or 'auto').lower(),
                'output': '', 'started_at': now, 'ended_at': None,
                # [P0-DAG] 业务序号与依赖清单（业务序号，1 起）；无依赖批为 []（旧行为兼容）
                'seq_no': i + 1, 'depends_on': sorted(_deps_map.get(i + 1) or [])}
        # P1 留痕：从 goal 提取角色名（如【策划师素材包·xxx】→ 策划师），供
        try:
            _m_role = __import__('re').search(r'【([^】·]{1,8}?)(?:素材包)?[·】]', goal)
            task['role'] = _m_role.group(1) if _m_role else ''
        except Exception:
            task['role'] = ''
        # 【S1 熔断】疑难批：第 1 个任务为主诊（原白名单），后续强制只读探针
        _task_allow = allowed_tools
        if _hard:
            if not _main_idx_done[0]:
                _main_idx_done[0] = True
                task['fuse_role'] = '主诊'
            else:
                _task_allow = list(_PROBE_READ_TOOLS) if not allowed_tools else \
                    [t for t in allowed_tools if t in _PROBE_READ_TOOLS]
                task['fuse_role'] = '探针(只读)'
                task['goal'] = ('【熔断探针·只读】禁止写入/修改任何文件，只做调查取证'
                                '（可调 thread_dump 抓线程栈），结论交主诊汇总。\n' + task['goal'])
        # [P0-DAG] 有依赖任务先挂 pending，等前置任务终态再由 _dag_unlock_and_submit 投递
        if task['depends_on']:
            task['status'] = 'pending'
        task['dag_allow'] = _task_allow  # [P0-DAG] S1 熔断改写后的白名单，解锁投递时沿用
        with _LOCK:
            batch['tasks'].append(task)
        if task['status'] == 'running':
            _pending.append((tid, task, _task_allow))
    batch['fused'] = _hard
    batch['model_name'] = model_name  # [P0-DAG] 解锁后继时沿同一模型（None 则后继按 track 自选）
    # [P0-DAG] 依赖图物化（tid 键）：仅存在依赖时构建，纯并行批零开销。
    # 节点覆盖全批任务（无依赖的前置任务也要有节点，否则后继挂 succs 时 KeyError）
    if _deps_map:
        _dag_tbl = {}
        for _t0 in batch['tasks']:
            _no0 = _t0.get('seq_no')
            _dag_tbl[_t0['id']] = {'seq_no': _no0,
                                   'deps': [_biz_tid[d] for d in (_deps_map.get(_no0) or [])],
                                   'succs': [], 'indeg': len(_deps_map.get(_no0) or []),
                                   'allow': _t0.get('dag_allow')}
        for _tid, _nd in list(_dag_tbl.items()):
            for _d in _nd['deps']:
                _dag_tbl[_d]['succs'].append(_tid)
        batch['dag'] = _dag_tbl
    for tid, task, _task_allow in _pending:
        _EXECUTOR.submit(_run_subtask, batch_id, tid,
                         task['goal'], task['context'], model_name,
                         task.get('track') or 'auto',
                         _task_allow, _trace_id)
    # P1 修复断链：submit 时立即落盘 batch json（此前从不落盘，目录恒空；心跳只在文件已存在时才写）
    try:
        _persist_batch(batch_id)
    except Exception as _e:
        _dbg('swarm', _e)
    # [alpha复审整改 2026-12-06] 幂等绑定已收口进 wrapper 的 submit_idempotent 锁内原子完成
    # （原此处 idem_bind 与入口 idem_lookup 跨全流程构成 TOCTOU，已删——防止与内核锁重入死锁）
    return batch_id


# ==== [P1-6b 断点恢复 2026-12-06 bravo] 批次 resume（口径参照 LangGraph checkpointer）====
def resume(batch_id, model_name=None):
    """恢复一个失败/部分完成的批次：只重投未成功（failed/pending 且非取消）的子任务，
    done 任务跳过（不重跑）。persist 快照里任务表齐全时支持跨重启恢复（从磁盘加载）。
    返回新 batch_id（原批次只读保留作审计）；_load_batch_from_disk 加载失败/无残留任务
    时 raise ValueError。ZF_SWARM_RESUME=0 时拒绝并提示回退。"""
    if not _resume_enabled():
        raise ValueError('蜂群 resume 已被 ZF_SWARM_RESUME=0 关闭')
    src_b = _BATCHES.get(batch_id)
    if src_b is None:
        src_b = _load_batch_from_disk(batch_id)
        if not src_b:
            raise ValueError('批次 %s 不在内存且无磁盘快照，无法恢复' % batch_id)
        src_b = dict(src_b)  # 磁盘快照是只读副本，不再注入 _BATCHES
    tasks_src = src_b.get('tasks') or []
    redo = [t for t in tasks_src
            if str(t.get('status')) in ('failed', 'pending')
            and not is_cancelled(batch_id, t.get('id'))]
    if not redo:
        raise ValueError('批次 %s 没有可恢复的失败/挂起任务（全部 done/cancelled）' % batch_id)
    # 新批次复刻原任务的 goal/context/track/depends_on/白名单，id 重新生成
    new_tasks = []
    for t in redo:
        new_tasks.append({'goal': str(t.get('goal') or ''),
                          'context': str(t.get('context') or ''),
                          'track': str(t.get('track') or 'auto'),
                          'depends_on': list(t.get('depends_on') or [])})
    # depends_on 序号是原批业务序号；新批内按 redo 相对序重排：构建业务序号映射
    # （done 任务不再入批 → 指向 done 前置的依赖直接剥离，其产出经原批快照注入 context）
    old_no2t = {t.get('seq_no'): t for t in tasks_src}
    remap = {}
    new_no = 0
    for t in redo:
        new_no += 1
        remap[t.get('seq_no')] = new_no
    for nt, t in zip(new_tasks, redo):
        kept = []
        for d in (nt.get('depends_on') or []):
            dt = old_no2t.get(d)
            if dt is None:
                continue
            if str(dt.get('status')) == 'done':
                # 前置已 done：不重建依赖，改为把前置产出直接注入本任务 context
                nt['context'] = (nt['context'] + '\n\n[恢复注入·前置 %s 已完成产出]\n%s'
                                 % (d, str(dt.get('output') or '')[:2000])).strip()
            elif d in remap:
                kept.append(remap[d])
        nt['depends_on'] = sorted(set(kept))
    bid = submit(new_tasks, model_name=model_name or src_b.get('model_name'),
                 shared_context='', allowed_tools=None)
    # 留痕恢复链：新批 → 原批
    with _LOCK:
        nb = _BATCHES.get(bid)
        if nb:
            nb['resumed_from'] = batch_id
    try:
        _persist_batch(bid)
    except Exception as _e:
        _dbg('swarm', _e)
    return bid


def status(batch_id):
    """查批次进度。[B02 修复 2026-12-01] 内存无此批时回退磁盘持久化快照（只读不复活）。"""
    with _LOCK:
        b = _BATCHES.get(batch_id)
        if b:
            # 【檄文#5】tokens 明细：区分真零消耗/记账缺失/上游剥字段（可诊断性）
            _td = None
            try:
                import swarm_token_meter as _stm
                _td = _stm.sum_batch_detail(batch_id)
            except Exception as _e:
                _dbg('swarm', _e)
            return {'id': b['id'], 'status': b['status'],
                    'total': len(b['tasks']), 'done': b['done_count'],
                    'rejected': b.get('rejected', []),  # 【檄文#1】受理对账
                    'tokens': _td,
                    'tasks': [{'id': t['id'], 'goal': t['goal'][:60],
                               'status': t['status'],
                               'output': t.get('output', ''),
                               'elapsed': t.get('elapsed')}
                              for t in b['tasks']]}
    return _load_batch_from_disk(batch_id)


def collect(batch_id, wait_sec=0):
    """回收结果。wait_sec>0 时最多等这么久直到批次完成。"""
    deadline = time.time() + max(0, wait_sec if wait_sec else 0)
    # [2026-09-30] 600s 硬上限已移除；wait_sec 由调用方实参决定。
    # [2026-10-30 区域8盘点·全量核对] 精确正则 \.collect\( 全 server 实查：
    # 共 7 处匹配 / 6 处真实调用，wait_sec 实参各不相同：
    #   api_dispatch_post.py L152=600 / swarm_solve_ab.py L25=1200 /
    #   swarm_solve_exam.py L49=600 / swarm_tools.py L104=调用方传参(默认0) /
    #   swarm_pipeline.py L195=0(轮询) / swarm_pipeline.py L212=60(补跑)
    # 注意：wait_sec=0 时 deadline=当前时间，L326 循环一次不进、立即返回（非无限等待）；
    # 无限等待仅在调用方显式传大 wait_sec 时发生。批次级停滞另有 swarm_pipeline
    # _STALL_LIMIT=600 兜底，子任务 LLM 每轮 HTTP 有 seg1 TASK_TIMEOUT=300 超时。
    with _COND:
        b = _BATCHES.get(batch_id)
        if not b:
            # [B02 修复 2026-12-01] 内存无此批（重启后）→ 磁盘快照兜底；
            # done 批返回终态结果（调用方可取产出），未完结批按原语义返回 None
            d = _load_batch_from_disk(batch_id)
            if d and d.get('status') == 'done':
                return d
            return None
        b['collected'] = b.get('collected', 0) + 1  # 回收计数（可观测性）
        # 回收即落盘：把每个小弟的完整产出持久化到文件，
        # 即使主控上下文被压缩/指针化，也能从文件找回，不丢失小弟成果。
        while b['status'] != 'done' and time.time() < deadline:
            _COND.wait(timeout=1)
        if b['status'] == 'done' and not b.get('saved_to'):
            try:
                import io as _io
                _dir = os.path.join(_SWARM_WORKDIR, '蜂群回收')
                os.makedirs(_dir, exist_ok=True)
                _fp = os.path.join(_dir, '%s.md' % b['id'])
                with _io.open(_fp, 'w', encoding='utf-8') as _f:
                    _f.write('# 蜂群批次 %s 回收记录\n\n' % b['id'])
                    for _t in b['tasks']:
                        _f.write('## 小弟 %s（%s，%s，耗时%ss）\n目标: %s\n\n产出:\n%s\n\n---\n' % (
                            _t['id'], _t.get('status'), _t.get('model', ''),
                            _t.get('elapsed'), _t['goal'], _t.get('output', '')))
                b['saved_to'] = _fp
                # [闭环修复 2026-11-02 步骤1.3] 同步镜像一份到进化报告目录，补"报告不落盘"P1
                try:
                    _evo = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), 'private', '记忆', '进化报告')
                    os.makedirs(_evo, exist_ok=True)
                    with _io.open(os.path.join(_evo, '%s.md' % b['id']), 'w', encoding='utf-8') as _f2:
                        _f2.write(_io.open(_fp, 'r', encoding='utf-8').read())
                except Exception as _e:
                    _dbg('swarm', _e)
                    # 镜像失败不影响主落盘
            except Exception as _e:
                _dbg('swarm', _e)
                # 落盘失败不影响回收
            # D1: 批次回收时落一条批次级结束事件（带 trace_id + 各子任务状态）
            if b.get('trace_id'):
                try:
                    import trace_core as _tc
                    _tc.Trace(b['trace_id']).event(
                        'swarm', name='batch/%s' % b['id'],
                        status='done', collected=len(b['tasks']),
                        ok=sum(1 for _t in b['tasks'] if _t.get('status') == 'done'))
                except Exception as _e:
                    _dbg('swarm', _e)
        return {'id': b['id'], 'status': b['status'],
                'total': len(b['tasks']), 'done': b['done_count'],
                'saved_to': b.get('saved_to'),  # 【檄文#7】报告落盘路径随回收结果透传
                # 【檄文#1】被单批上限拒绝的任务随 collect 透传，主控可对账
                # （total=受理数≤20，rejected 含第21~N号的业务序号+目标摘要）
                'rejected': b.get('rejected') or [],
                'tasks': [{'id': t['id'], 'goal': t['goal'], 'status': t['status'],
                           'output': t.get('output', ''), 'model': t.get('model', ''),
                           'elapsed': t.get('elapsed')}
                          for t in b['tasks']]}


def poll_notifications():
    """非阻塞轮询：返回自上次轮询以来新完成的批次（小弟给主脑发的消息）。
    主脑 agent loop 每轮调用一次，把'小弟完成'作为消息注入对话，主脑不用阻塞等待。"""
    msgs = []
    with _LOCK:
        for b in _BATCHES.values():
            if b['status'] == 'done' and not b.get('notified'):
                b['notified'] = True
                b['collected'] = b.get('collected', 0)
                if not b.get('saved_to'):
                    # 首次通知时也落盘（即使主脑不主动 collect，成果也不丢）
                    try:
                        import io as _io
                        _dir = os.path.join(_SWARM_WORKDIR, '蜂群回收')
                        os.makedirs(_dir, exist_ok=True)
                        _fp = os.path.join(_dir, '%s.md' % b['id'])
                        with _io.open(_fp, 'w', encoding='utf-8') as _f:
                            _f.write('# 蜂群批次 %s 回收记录\n\n' % b['id'])
                            for _t in b['tasks']:
                                _f.write('## 小弟 %s（%s，%s，耗时%ss）\n目标: %s\n\n产出:\n%s\n\n---\n' % (
                                    _t['id'], _t.get('status'), _t.get('model', ''),
                                    _t.get('elapsed'), _t['goal'], _t.get('output', '')))
                        b['saved_to'] = _fp
                    except Exception as _e:
                        _dbg('swarm', _e)
                fails = [t for t in b['tasks'] if t['status'] == 'failed']
                msgs.append({
                    'batch_id': b['id'],
                    'done': b['done_count'], 'total': len(b['tasks']),
                    'failed': len(fails),
                    'saved_to': b.get('saved_to'),
                    'failed_ids': [t['id'] for t in fails],
                })
    return msgs


def list_batches():
    with _LOCK:
        return [{'id': b['id'], 'status': b['status'],
                 'total': len(b['tasks']), 'done': b['done_count'],
                 'created_at': b['created_at']}
                for b in _BATCHES.values()]


def mermaid(batch_id):
    """生成某批次的 mermaid 状态流程图文本（可直接贴进对话渲染）。"""
    with _LOCK:
        b = _BATCHES.get(batch_id)
        if not b:
            return None
        tasks = [(t['id'], t['goal'][:30], t['status'], t.get('elapsed'),
                  t.get('output', '') or '')
                 for t in b['tasks']]
        bstat, bdone, btotal = b['status'], b['done_count'], len(b['tasks'])
        bcol = b.get('collected', 0)
    head = b['id']
    if bstat == 'done' and bcol > 0:
        rec = '已回收(第%d次)' % bcol
    elif bstat == 'done':
        rec = '待回收'
    else:
        rec = '回收: 等待完成'
    lines = ['flowchart TD',
             '  D0["蜂群批次 %s<br/>状态: %s<br/>完成 %d/%d<br/>🔁 %s"]' % (
                 head[:20], bstat, bdone, btotal, rec)]
    for tid, goal, st, el, out in tasks:
        label = '%s<br/>%s' % (tid[:14], goal.replace('"', "'"))
        dropped = ('[已丢弃' in out) or ('[已截断' in out) or ('已丢弃' in out[-80:])
        if st == 'done':
            if dropped:
                node = '  %s["⚠️ %s%s<br/>结果已丢弃→get_tool_result查回"]:::warn' % (
                    tid, label, ('<br/>%.1fs' % el) if el else '')
            else:
                node = '  %s["✅ %s%s"]:::ok' % (tid, label, ('<br/>%.1fs' % el) if el else '')
        elif st == 'failed':
            node = '  %s["❌ %s"]:::bad' % (tid, label)
        else:
            node = '  %s["⏳ %s<br/>运行中"]:::run' % (tid, label)
        lines.append(node)
        lines.append('  D0 --> %s' % tid)
    lines.append('  classDef ok fill:#1a4d2e,stroke:#4caf50,color:#fff;')
    lines.append('  classDef bad fill:#5c1a1a,stroke:#f44336,color:#fff;')
    lines.append('  classDef run fill:#4d3a1a,stroke:#ffc107,color:#fff;')
    lines.append('  classDef warn fill:#5c3a1a,stroke:#ff9800,color:#fff;')
    return '\n'.join(lines)


# ==== [P2 race 竞速模式 2026-12-06 bravo] N 路竞速+裁判合并（ParaThinker 思路）====

def race(prompt, lanes=3, timeout_sec=120.0):
    """竞速模式：同一提示词跑 N 路并行子任务（不同 track 模型），任一路 done 即判胜，
    取消其余竞品并返回最快结论。全部失败/超时则返回失败明细。
    prompt: 任务提示词；lanes: 竞速路数 2~6；timeout_sec: 总等待上限秒。
    开关 ZF_SWARM_RACE=1 才启用（默认 0，显式 opt-in）。"""
    if not _race_enabled():
        raise ValueError('竞速模式已被 ZF_SWARM_RACE=0 关闭（opt-in 才启用）')
    lanes = max(2, min(int(lanes or 3), 6))
    goal = str(prompt or '').strip()
    if not goal:
        raise ValueError('竞速 prompt 不能为空')
    tracks = ['auto', 'fast', 'deep', 'auto', 'fast', 'deep'][:lanes]
    tasks = [{'goal': goal,
              'context': '[竞速lane-%d/%d] 本路为 %d 路竞速之一，全力求快求对，输出完整结论。'
                         % (i + 1, lanes, lanes),
              'track': tracks[i]} for i in range(lanes)]
    bid = submit(tasks)
    t0 = time.time()
    winner, all_failed = None, False
    while time.time() - t0 < timeout_sec:
        st = status(bid)
        if not st:
            break
        ts = st.get('tasks') or []
        done_ts = [t for t in ts if t.get('status') == 'done']
        if done_ts:
            # 任一路 done 即判胜：取最快者，取消其余竞品
            winner = min(done_ts, key=lambda t: t.get('elapsed') or 0)
            for t in ts:
                if t.get('status') == 'running':
                    try:
                        cancel_subtask(bid, t.get('id'))
                    except Exception:
                        pass
            break
        if ts and all(t.get('status') in ('failed', 'cancelled') for t in ts):
            all_failed = True
            break
        time.sleep(0.3)
    return {'batch_id': bid, 'winner': winner,
            'elapsed': round(time.time() - t0, 1),
            'timed_out': (winner is None and not all_failed
                          and time.time() - t0 >= timeout_sec),
            'all_failed': all_failed}
