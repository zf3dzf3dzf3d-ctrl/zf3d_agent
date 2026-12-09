# -*- coding: utf-8 -*-
"""chat_pool：对话池——请求生命周期托管 + 断点续读缓冲区（池系统 v1.0 完整版）。

产品语义（用户定义，见 docs/池系统设计方案-2026-09-09.md）：
- 槽位(Slot) = 一个对话框(box)在池中的常驻位置，游戏对象池语义：
  可擦除、可复用、池本身常驻进程生命周期。
- Turn = 一轮"发往大模型"的托管请求，前端 turn_id 幂等（Wi-Fi 瞬断重发不重复计费）。
- 事件缓冲 = 上游回复先落槽位（seq 单调递增），浏览器随时订阅、
  断线带游标(cursor)续读——请求所有权在服务器手里，浏览器断了照收。

与现有系统分工（铁律）：chat_gate=交警（谁先走），池=车队+仓库。
worker 内 acquire/release 与旧路径同参同义，让道/AIMD/小狗守卫零改动兼容；
小狗守卫/风筝不耦合（本模块只提供只读快照）。

锁序约定（防死锁）：slot.lock/cond 在内层，_POOL_LOCK 在外层独立使用；
凡需要同时持有两者时，一律先 slot 后 _POOL_LOCK（见 submit/_cleanup_once）。
"""
import os
import json
import time
import threading

from util_log import get_logger

log = get_logger('chat_pool')
# --- bugfix: silent-except logger (auto) ---
def _bf_dbg(tag, e):
    # 【2026-10-17 修复】异常分支只打印不再递归调用自身（原写法可能无限递归栈溢出）
    try:
        import sys
        log.info('[bf] %s %s: %s', tag, type(e).__name__, e)  # 【fix2#209】print→结构化日志（进 zf-server.log）
    except Exception:
        pass  # 【except治理 2026-12-06】正当静默：日志系统自身的兜底墙，再抛会递归炸栈


_BASE = os.path.dirname(os.path.abspath(__file__))
_CFG_PATH = os.path.join(_BASE, 'private', 'chat_pool.json')

DEFAULT_CFG = {
    'enabled': True,            # 总开关：false=前端自动走旧 /api/proxy(_stream)
    'max_slots': 64,             # 槽位上限（超了按闲置时长淘汰）
    'slot_idle_sec': 1800,       # 空闲槽位回收时长
    'replay_keep_sec': 600,      # Turn 结束后事件缓冲保留时长（断线重连窗口，需大于前端轮间重试间隔 300s，避免重连时缓冲已被清理导致 gone）
    'event_max_count': 4000,     # 单轮事件条数上限（防内存膨胀，超限停缓冲打标记）
    'event_max_bytes': 8000000,  # 单轮缓冲字节上限
    'conn_pool': {
        'enabled': True,         # 连接池开关：false=worker 用 _urlopen_retry（完全旧行为）
        'per_host': 3,
        'idle_sec': 60,
    },
}

_cfg = dict(DEFAULT_CFG)
_cfg_mtime = 0.0
_CFG_LOCK = threading.Lock()

_POOL_LOCK = threading.Lock()
# 锁协议（2026-10-18 补记）：
#   - _POOL_LOCK 仅保护 _turns/_recent_done/_seq 等池级全局，临界区必须短；
#   - slot.cond 保护单槽位状态；锁序单向：slot.cond -> _POOL_LOCK，
#     严禁反向嵌套（_POOL_LOCK 内不得再取任何 slot.cond）；
#   - slot.cond = Condition(普通 Lock) 不可重入，持锁期间只能调 *_locked 方法。
_slots = {}          # box_id -> Slot
_turns = {}          # turn_id -> box_id（幂等索引，随缓冲清理）
_TITLES = {}         # turn_id -> 标题短句（i托管面板显示用，随缓冲清理）
_TITLES_MAX = 500    # 【fix2#139 2026-12-04】写入侧硬上限：超限丢最旧一半，防长跑泄漏
_TITLES_LOCK = threading.Lock()


def _titles_put(turn_id, title):
    """有界写入（_POOL_LOCK 外独立小锁，锁序无嵌套）。"""
    try:
        with _TITLES_LOCK:
            if len(_TITLES) >= _TITLES_MAX:
                for _k in list(_TITLES.keys())[:_TITLES_MAX // 2]:
                    _TITLES.pop(_k, None)
            _TITLES[str(turn_id)] = str(title or '')[:80]
    except RuntimeError as e:
        # 【except治理 2026-12-06】标题缓存是尽力而为的展示数据：失败只影响面板显示，
        # dict/lock 操作只可能 RuntimeError，留痕不阻断
        _bf_dbg('chat_pool.py:_titles_put', e)
# 【误杀豁免窗 2026-10-18】reaper 清空 _turns 后，老代次 turn_id 的重试在
# submit 查重时查不到条目，会掉进孤儿收割路径误杀在跑的新 Turn（L422 警告
# 的死亡风暴场景）。收割/摘除索引时把 id 记入此表，submit 查重一并视作
# "已见过" → 走让位(superseded)路径安静退出。条目带时间戳，超时自然失效。
_recent_done = {}    # turn_id -> 收割时间戳
_RECENT_DONE_TTL = 600.0  # 豁免窗 10 分钟，足够覆盖重试周期
_seq = 0
_bg_started = False


def _load_cfg():
    """mtime 热加载（与 chat_gate 同款模式：外部手改 json 即时生效）。
    【fix2#142 2026-12-04】_CFG_LOCK 不可重入死锁根除：完整加载只在「未持锁」时
    进行（acquire(False) 检测），外层 cfg() 已持锁时直接返回当前快照——同一把
    普通 Lock 同线程二次 acquire 原自锁死，这是锁纪律审计出的隐患点。"""
    global _cfg, _cfg_mtime
    if _CFG_LOCK.acquire(False):
        try:
            try:
                mtime = os.path.getmtime(_CFG_PATH)
            except OSError:
                try:
                    os.makedirs(os.path.dirname(_CFG_PATH), exist_ok=True)
                    with open(_CFG_PATH, 'w', encoding='utf-8') as f:
                        json.dump(DEFAULT_CFG, f, ensure_ascii=False, indent=2)
                    _cfg_mtime = os.path.getmtime(_CFG_PATH)
                except (OSError, ValueError) as _e:
                    _bf_dbg('chat_pool.py:72', _e)
                _cfg = dict(DEFAULT_CFG)
            else:
                if mtime != _cfg_mtime:
                    _cfg_mtime = mtime
                    try:
                        with open(_CFG_PATH, 'r', encoding='utf-8-sig') as f:
                            d = json.load(f)
                        merged = dict(DEFAULT_CFG)
                        if isinstance(d, dict):
                            merged.update({k: v for k, v in d.items() if k in DEFAULT_CFG})
                        _cfg = merged
                    except (OSError, ValueError) as _e:
                        _bf_dbg('chat_pool.py:85', _e)
            try:
                import conn_pool
                conn_pool.apply_cfg(_cfg.get('conn_pool') or {})
            except ImportError as _e:
                _bf_dbg('chat_pool.py:90', _e)
        finally:
            _CFG_LOCK.release()
    return _cfg


def cfg():
    """【fix2#142】持锁读配置快照；_load_cfg 内部改为不可重入进入式加载。"""
    with _CFG_LOCK:
        return _load_cfg()


def enabled():
    return bool(cfg().get('enabled'))


def _log(level, box_id, action, detail):
    """写 app_logs（失败静默，不阻断请求）。"""
    try:
        from routes.mixin_base import db_write_log
        db_write_log(level, box_id, action, detail)
    except (ImportError, OSError, TypeError) as _e:
        _bf_dbg('chat_pool.py:112', _e)


class Slot:
    """对话槽位：box 在池中的常驻位置。线程安全靠 self.lock + self.cond。

    注意：self.cond = Condition(self.lock)，同一线程不可重入（普通 Lock），
    持锁期间只能调用 *_locked 方法，不能再 with self.cond。
    """

    def __init__(self, box_id):
        self.box_id = box_id
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self.events = []            # 本轮事件缓冲 [{seq, kind, ...}, ...]
        self.next_seq = 1
        self.gen = 0                # F5：代次号，每轮 reset_for_turn 自增（防旧游标错乱）
        self.turn = None            # 当前 Turn（dict），None=空闲
        self.engine = ''
        self.provider = ''
        self.model = ''
        self.loop_mode = ''
        self.project_path = ''
        self.last_active = time.time()
        self.created_at = time.time()
        self.stats = {'turns': 0, 'prompt_tokens': 0, 'completion_tokens': 0,
                      'cached_tokens': 0, 'net_errors': 0}
        self._buffer_bytes = 0
        self._truncated = False

    # ---- 事件缓冲 ----
    def emit(self, kind, data):
        """追加事件并唤醒所有订阅者。事件必须是可 JSON 序列化的纯数据。

        方案E（2026-10-15）：chunk 合并窗口。同一 Turn 内连续 chunk 在
        50ms 窗口内合并为一条（文本拼接），减少 SSE 下行帧数与唤醒次数。
        窗口 0 = 关闭（保持逐 chunk 直发，行为与旧版完全一致）。
        配置：private/chat_pool.json -> sse_coalesce_ms（默认 0 关闭）。
        注意：合并只影响 chunk 文本流；done/error/meta 等控制事件
        到达时立即冲刷挂起的 chunk，保证语义顺序不变。
        """
        # ---- 合并窗口（仅 chunk，且窗口 > 0 时启用） ----
        try:
            _win = int(cfg().get('sse_coalesce_ms', 0))
        except (TypeError, ValueError):
            _win = 0  # 【except治理】配置值非法(非数值)时按禁用合并窗口处理
        if kind == 'chunk' and _win > 0:
            with self.cond:
                # Turn 已换代则直接丢弃（与 _emit 的守卫语义一致）
                pend = getattr(self, '_pend_chunk', None)
                now = time.time()
                text = ''
                if isinstance(data, dict):
                    text = (data.get('text') or data.get('content')
                            or data.get('delta') or '')
                # 控制事件到达会置 _pend_flush；此处只管攒 chunk
                if pend is not None and now - pend[0] < _win / 1000.0:
                    pend[1] += text
                    return  # 挂起，等待后续 chunk 或冲刷
                # 首个挂起 chunk：先冲刷上一个已满窗口的挂起（若有）
                if pend is not None and pend[1]:
                    self._append_locked('chunk', {'text': pend[1]})
                self._pend_chunk = [now, text]
                return  # 延迟落缓冲

        self._append(kind, data)

    def flush_coalesce(self, force=False):
        """冲刷挂起的合并 chunk（控制事件前 / 订阅读取前调用）。
        force=True 无视窗口立即冲；否则仅窗口到期才冲（订阅轮询用）。

        【2026-10-17 修复】整个读-判-冲-清必须全程持 self.cond：
        原实现 append 在锁内、置 _pend_chunk=None 在锁外，与 emit 并发时
        emit 可能刚把新 chunk 并入 pend 又被锁外的 None 清掉 → 丢正文。

        【2026-10-26 死锁修复】拆出 flush_coalesce_locked：调用方已持
        self.cond 时（events 订阅轮询）绝不能再走本方法——cond 包的是普通
        Lock 不可重入，同线程再抢 = 自我死锁且握着槽位锁不放，worker 的
        _emit/cancel/submit/active 全部连锁挂死（"自配模型发消息无响应"
        的根因）。持锁场景请调 flush_coalesce_locked()。
        """
        with self.cond:
            self.flush_coalesce_locked(force=force)

    def flush_coalesce_locked(self, force=False):
        """flush_coalesce 的已持锁版本（调用方必须已持有 self.cond）。"""
        try:
            _win = int(cfg().get('sse_coalesce_ms', 0))
        except (TypeError, ValueError):
            _win = 0
        pend = getattr(self, '_pend_chunk', None)
        if pend is None:
            return
        expired = force or _win <= 0 or (time.time() - pend[0] >= _win / 1000.0)
        if expired:
            if pend[1]:
                self._append_locked('chunk', {'text': pend[1]})
            self._pend_chunk = None

    def _append(self, kind, data):
        with self.cond:
            self._append_locked(kind, data)

    def _append_locked(self, kind, data):
        """原 emit 主体（必须已持 self.cond）。

        【2026-10-17 死锁修复】本方法体内严禁再 `with self.cond:`：
        Slot.cond 包的是普通 Lock（不可重入），调用方 _append/emit 合并窗口/
        flush_coalesce 都已持锁，这里再加一次 = 自我死锁且握着槽位锁不放，
        全池 submit/status/active/events 连锁挂死（5.7.0 对话卡死不发字的根因）。
        """
        now = time.time()
        ev = {'seq': self.next_seq, 'gen': self.gen, 'kind': kind,
              'ts': round(now, 2)}
        ev.update(data if isinstance(data, dict) else {})
        # 缓冲上限保护：超限不再缓冲 chunk（直播不受影响，重放标记截断）
        if kind == 'chunk':
            try:
                size = len(json.dumps(ev, ensure_ascii=False))
            except (TypeError, ValueError):
                size = 256
            limit_n = int(cfg().get('event_max_count', 4000))
            limit_b = int(cfg().get('event_max_bytes', 8000000))
            if len(self.events) >= limit_n or self._buffer_bytes + size > limit_b:
                if not self._truncated:
                    self._truncated = True
                    _log('warn', self.box_id, 'pool-buffer-truncated',
                         '事件缓冲达上限，后续增量不再可重放（直播不受影响）')
                    # F4（2026-10-15）：首次截断时落一条标记事件（kind 非 chunk
                    # 不受截断限流，订阅端能明确感知"重放不完整"而非静默缺失）。
                    self.events.append({'seq': self.next_seq,
                                        'kind': 'buffer_truncated',
                                        'ts': round(now, 2),
                                        'limit_count': limit_n,
                                        'limit_bytes': limit_b})
                self.next_seq += 1     # seq 继续前进，订阅端游标不回退
                self.cond.notify_all()
                return
            self._buffer_bytes += size
        self.events.append(ev)
        self.next_seq += 1
        self.cond.notify_all()

    def reset_for_turn_locked(self):
        """新 Turn 开始：擦除旧缓冲（对象池"重写"语义）。调用方必须已持锁。
        F5：gen 代次号 +1，订阅端可凭 gen 识别缓冲重写、丢弃旧代次游标。"""
        self.events = []
        self.next_seq = 1
        self.gen = self.gen + 1
        self._buffer_bytes = 0
        self._truncated = False
        self._pend_chunk = None   # 【2026-10-17 修复】清掉上一轮挂起的合并 chunk，防跨轮串字

    def snapshot_turn(self):
        """当前 Turn 的可序列化快照（剥离内部对象）。"""
        with self.lock:
            t = self.turn
            if not t:
                return None
            return {k: t.get(k) for k in ('turn_id', 'state', 'provider', 'model',
                                          'engine', 'created_at', 'started_at',
                                          'ended_at', 'error', 'superseded')}


def _resolve_provider(body, provider):
    """根治通道误归：本机 8787 是 ai_proxy 转发网关，provider 记成真实上游主机名。
    按模型名查 ai_proxy 的渠道表（zhipu-sub/api -> open.bigmodel.cn，ark -> ark.cn-beijing...），
    查不到（代理转发了未知模型）才回退本机地址，由统计层 glm 前缀启发式兜底。"""
    if str(provider or '').lower() not in ('127.0.0.1', 'localhost', '::1', '[::1]'):
        return provider
    try:
        import sys as _sys, os as _os
        _root = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
        if _root not in _sys.path:
            _sys.path.insert(0, _root)
        import ai_proxy as _ap
        m = str(((body or {}).get('_body') or {}).get('model') or '')
        ch = _ap._default_channel(m)
        if ch and _ap.CHANNELS.get(ch, {}).get('url'):
            from urllib.parse import urlparse as _up
            real = _up(_ap.CHANNELS[ch]['url']).hostname
            if real:
                return real
    except Exception as _e:
        _bf_dbg('chat_pool._resolve_provider', _e)
    return provider


def _new_turn(box_id, turn_id, body):
    provider = ''
    model = ''
    engine = ''
    try:
        from urllib.parse import urlparse
        provider = _resolve_provider(body, urlparse(str(body.get('_target_url') or '')).hostname or '')
    except Exception as _e:
        _bf_dbg('chat_pool.py:195', _e)
        pass
    try:
        model = str((body.get('_body') or {}).get('model') or '')[:60]
    except Exception as _e:
        _bf_dbg('chat_pool.py:199', _e)
        pass
    try:
        engine = str(body.get('_engine') or '')
    except Exception as _e:
        _bf_dbg('chat_pool.py:203', _e)
        pass
    return {
        'turn_id': turn_id, 'state': 'waiting', 'box': box_id,
        'provider': provider, 'model': model, 'engine': engine,
        'created_at': time.time(), 'started_at': None, 'ended_at': None,
        'error': '', 'usage': {}, 'superseded': False,
        'cancel_evt': threading.Event(),   # 内部对象：快照时剥离
    }


def _get_slot(box_id):
    """取/建槽位（超上限时淘汰闲置且无 Turn 的槽位）。"""
    c = cfg()
    with _POOL_LOCK:
        slot = _slots.get(box_id)
        if slot is None:
            slot = Slot(box_id)
            _slots[box_id] = slot
            max_slots = int(c.get('max_slots', 64))
            if len(_slots) > max_slots:
                now = time.time()
                for bid in sorted(_slots, key=lambda b: _slots[b].last_active):
                    if bid == box_id:
                        continue
                    s = _slots.get(bid)
                    if s is None:
                        continue
                    # F2（2026-10-15）：淘汰判定持 s.lock 二次复查 s.turn is None，
                    # 防"读到 turn=None → 并发 submit 恰好在此刻建 Turn → 槽被 pop"
                    # 的竞态（该 Turn 将变成无人管理的孤儿）。
                    # 【2026-10-17 死锁修复】此处持 _POOL_LOCK 期间绝不能阻塞等 s.lock：
                    # submit 持 slot.cond 再取 _POOL_LOCK（锁序 slot→pool），本处若
                    # 阻塞取 s.lock（锁序 pool→slot）即锁序倒置互等死锁。改 trylock：
                    # 抢不到说明有 submit 正在该槽上活动 → 视为不可淘汰，直接跳过。
                    if not s.lock.acquire(False):
                        continue
                    try:
                        evictable = (s.turn is None and now - s.last_active > 30)
                    finally:
                        s.lock.release()
                    if evictable:
                        _slots.pop(bid, None)
                    if len(_slots) <= max_slots:
                        break
        slot.last_active = time.time()
        return slot


def find_slot(box_id):
    """供 SSE 订阅端查询；不存在返回 None。"""
    with _POOL_LOCK:
        return _slots.get(box_id)


def _engine_own_tools(body):
    """own_tools 引擎（服务端 agent 循环）不走池——回退旧路径。"""
    try:
        import engines_loader
        eng_id = str(body.get('_engine') or '') or engines_loader.DEFAULT_ENGINE
        return bool(engines_loader.engine_owns_tools(eng_id))
    except Exception:
        return False


def _alloc_turn_id(turn_id):
    """铸造新 turn_id（只取 _POOL_LOCK，不得在持有 slot.cond 之外反向使用）"""
    global _seq
    with _POOL_LOCK:
        _seq += 1
        return 'tp%d-%d' % (int(time.time()), _seq)


def _seen_turn_id(turn_id):
    """幂等索引查询（只取 _POOL_LOCK）"""
    with _POOL_LOCK:
        return turn_id in _turns or _recent_done.get(turn_id, 0) > time.time() - _RECENT_DONE_TTL


def _unindex_orphan(cur):
    """孤儿摘除幂等索引并记豁免窗（只取 _POOL_LOCK）"""
    try:
        with _POOL_LOCK:
            _turns.pop(str(cur.get('turn_id', '')), None)
            # 记入豁免窗：防止该旧 id 的迟到重试误杀本新 Turn
            _recent_done[str(cur.get('turn_id', ''))] = time.time()
    except Exception as _e:
        # 【except治理 2026-12-06】索引摘除失败：豁免窗缺失最坏情况是迟到重试被误杀，
        # 保底路径 _reap_orphan 仍有 cancel_evt 兜底
        _bf_dbg('chat_pool.py:unindex_orphan', _e)


def _reap_orphan(cur, box_id, turn_id):
    """孤儿收割（调用方必须已持有 slot.cond；内部按 slot.cond→_POOL_LOCK 同序）"""
    cur['superseded'] = True
    try:
        cur['cancel_evt'].set()
    except Exception as _e:
        _bf_dbg('chat_pool.py:306', _e)
        pass
    # 【内存泄露修复】旧 Turn 即刻作废且 slot.turn 将被替换，唯一清理点
    # _cleanup_once 只清"当前 slot.turn"，此条目会永久残留 → 现在就摘除幂等索引
    _unindex_orphan(cur)
    _log('info', box_id, 'pool-orphan-reaped',
         '新Turn %s 取消旧Turn %s（孤儿收割）'
         % (turn_id[-12:], str(cur.get('turn_id', ''))[-12:]))
    # F6（2026-10-15）：孤儿即刻强制回收旧 Turn 占用的车道票，
    # 不再等上游超时（可达数分钟）才释放车道。
    try:
        import chat_gate
        chat_gate.force_recover_box(box_id, '孤儿收割即时回收')
    except Exception as _e:
        _bf_dbg('chat_pool.py:orphan-recover', _e)
        pass


def _install_turn_locked(slot, turn, body):
    """把新 Turn 装入槽位（调用方必须已持有 slot.cond；只写 slot 字段，不再取 _POOL_LOCK）"""
    slot.turn = turn
    slot.engine = turn['engine']
    slot.provider = turn['provider']
    slot.model = turn['model']
    try:
        slot.loop_mode = str(body.get('_loop_mode') or '')
        slot.project_path = str(body.get('_project_path') or '')
    except Exception as _e:
        _bf_dbg('chat_pool.py:319', _e)
        pass
    slot.reset_for_turn_locked()
    slot.stats['turns'] += 1


def _spawn_worker(slot, turn, body, box_id, turn_id):
    """启动 worker 线程（无锁区；断点续跑登记必须在线程启动前）"""
    # 【断点续跑】登记可恢复快照（终态时由 _turn_worker/cancel 移除）
    # 注意：必须在线程启动【前】登记，否则 worker 极速终态时 mark_done 会先于
    # mark_running 执行，登记被"先清后写"留下僵尸条目（或根本没写上）。
    try:
        import pool_resume
        pool_resume.mark_running(box_id, turn_id, body)
    except Exception as _e:
        _bf_dbg('chat_pool.py:332', _e)
        pass
    t = threading.Thread(target=_turn_worker, args=(slot, turn, body),
                         name='pool-turn-%s' % turn_id[-8:], daemon=True)
    t.start()
    _log('info', box_id, 'pool-turn-start',
         'Turn %s 入池 | provider=%s | model=%s'
         % (turn_id[-12:], turn['provider'], turn['model']))


def submit(body, turn_id=''):
    """POST /api/chat-pool/chat 入口：托管发起一轮上游请求。

    返回（全部可 JSON 序列化）：
      {'ok': True, 'slot_id', 'turn_id', 'state'}
      {'ok': False, 'fallback': 'proxy_stream'}   ← 引擎形态不支持，前端回退旧路径
      {'ok': False, 'status': 400, 'error': ...}  ← 参数问题（对齐旧 /api/proxy 形状）

    【锁序契约 2026-11-06 拆分重排】唯一持锁点集中在 submit 本体：
    slot.cond →（内嵌）_POOL_LOCK，严格单向；各 helper 只在持 cond 下被调用，
    内部只按同序取 _POOL_LOCK，绝不反向（本模块有 cond 不可重入自死锁前科）。
    """
    c = cfg()
    _ensure_bg_thread()
    if not c.get('enabled'):
        return {'ok': False, 'fallback': 'proxy_stream', 'error': 'chat_pool disabled'}
    if not isinstance(body, dict):
        return {'ok': False, 'status': 400, 'error': 'Invalid body'}
    if not body.get('_target_url'):
        return {'ok': False, 'status': 400, 'error': 'Missing _target_url'}
    if _engine_own_tools(body):
        return {'ok': False, 'fallback': 'proxy_stream',
                'error': 'own_tools engine not pooled'}

    box_id = str(body.get('_box_id') or body.get('box_id') or '') or '_general'
    if not turn_id:
        turn_id = _alloc_turn_id('')
    turn_id = str(turn_id)

    slot = _get_slot(box_id)
    with slot.cond:
        cur = slot.turn
        # 幂等（分两段）：
        #  a) 同 turn_id 且仍在跑（waiting/running）→ 直接返回现状（Wi-Fi 瞬断重投/前端
        #     重试同 id 重投都不再铸造新 Turn，断线重连语义）
        #  b) 同 turn_id 已完结 → 落到下方正常建轮（重试想重跑，原 id 重建 fresh run）
        if cur and cur.get('turn_id') == turn_id and cur.get('state') in ('waiting', 'running'):
            return {'ok': True, 'slot_id': box_id, 'turn_id': turn_id,
                    'state': cur.get('state', 'waiting')}
        seen = _seen_turn_id(turn_id)
        if cur and cur.get('state') in ('waiting', 'running'):
            if seen:
                # 【让位 2026-09-10】老代次 Turn 的重试撞上更新的 Turn：绝不夺位再杀。
                # 旧行为（任何不同 id 的 submit 都收割在途 Turn）曾导致同框两条循环
                # 互相收割的死亡风暴：每次重试=一次谋杀，Turn 全部 3~10 秒夭折。
                # 报告被取代，调用方应安静退出让位给新 Turn。
                return {'ok': False, 'status': 0, 'superseded': True,
                        'error': 'superseded by newer turn'}
            # 【幼Turn豁免 2026-11-14】刚出生 <8s 的在途 Turn 绝不收割：
            # 兄弟循环并发 submit 时旧 Turn 可能才拿到车道票几百毫秒，此时收割
            # 是"误杀婴儿"——死亡风暴实测（闸门历史 run_s=0.04~0.3s 全灭）。
            # 真孤儿（浏览器早掐断）活不过 8 秒后被正常覆盖收割，语义不损。
            _cur_age = time.time() - (cur.get('created_at') or time.time())
            if _cur_age < 8.0:
                return {'ok': False, 'status': 0, 'superseded': True,
                        'error': 'superseded by newer turn (young-turn grace)'}
            # 孤儿收割：全新逻辑请求提交时旧 Turn 还在跑（已存活≥8s，非误杀窗）
            # → 自动取消（根治旧路径"浏览器掐断后孤儿请求继续占上游"的雪崩问题）
            _reap_orphan(cur, box_id, turn_id)
        turn = _new_turn(box_id, turn_id, body)
        # 标题提取（i托管面板显示人话标题）：取最后一条 user 消息首行截 40 字
        try:
            _ms = ((body.get('_body') or {}).get('messages')) or []
            _title = ''
            for _m in reversed(_ms):
                if isinstance(_m, dict) and _m.get('role') == 'user':
                    _c = _m.get('content')
                    if isinstance(_c, list):
                        _c = ' '.join(str(p.get('text') or '') for p in _c if isinstance(p, dict))
                    _title = str(_c or '').strip().replace('\n', ' ')
                    break
            if _title:
                # 【fix2#139 2026-12-04】统一走有界写入（_TITLES_LOCK），不再裸写+
                # len>500 时 clear()（原写法并发下先写后清再写，条目静默丢失）
                _titles_put(turn_id, _title[:40])
        except Exception as _e:
            _bf_dbg('chat_pool.py:title', _e)
            pass
        _install_turn_locked(slot, turn, body)
        with _POOL_LOCK:
            _turns[turn_id] = box_id

    _spawn_worker(slot, turn, body, box_id, turn_id)
    return {'ok': True, 'slot_id': box_id, 'turn_id': turn_id, 'state': 'waiting'}


def discard(box_id):
    """彻底丢弃一个槽位：取消未完成 Turn + 立即清缓冲 + 从池中移除。

    用于"关闭对话框"场景：对话没了，槽位/事件缓冲/赛道占用都不应残留
    等 30 分钟闲置回收，必须立刻擦除（游戏对象池"销毁"语义）。
    运行中的 Turn 线程会被 cancel_evt 通知，worker 收尾时走安全路径
    （_finish_turn/_emit 对已移除槽位幂等，不会崩）。
    """
    bid = str(box_id or '')
    with _POOL_LOCK:
        slot = _slots.pop(bid, None)
    if not slot:
        return {'ok': False, 'error': 'slot not found'}
    # 取消运行中的 Turn（若有）
    with slot.lock:
        t = slot.turn
        if t:
            t['cancel_evt'].set()
            # F6：槽位擦除时同步强制回收车道票（worker 后续 release 幂等，安全）
            try:
                import chat_gate
                chat_gate.force_recover_box(bid, '槽位擦除回收')
            except Exception as _e:
                _bf_dbg('chat_pool.py:discard-recover', _e)
                pass
            try:
                import pool_resume
                pool_resume.mark_done(t.get('turn_id'))
            except Exception as _e:
                _bf_dbg('chat_pool.py:discard', _e)
                pass
    # 幂等索引清理：该槽位名下的 turn 索引全部移除
    with _POOL_LOCK:
        for tid in [k for k, v in _turns.items() if v == bid]:
            _turns.pop(tid, None)
    # 清空事件缓冲（释放内存）
    with slot.lock:
        slot.events = []
        slot._buffer_bytes = 0
        slot.turn = None
    _log('info', bid, 'pool-slot-discard', '槽位已彻底擦除（对话关闭）')
    return {'ok': True, 'slot_id': bid, 'discarded': True}


def cancel(box_id, turn_id=''):
    """停止一轮 Turn（用户停止/超时掐断都走这里）。"""
    slot = find_slot(str(box_id or ''))
    if not slot:
        return {'ok': False, 'error': 'slot not found'}
    with slot.lock:
        t = slot.turn
        if not t:
            return {'ok': False, 'error': 'no active turn'}
        if turn_id and t.get('turn_id') != str(turn_id):
            return {'ok': False, 'error': 'turn mismatch'}
        t['cancel_evt'].set()
        # 【断点续跑】用户主动停止=不需要恢复，立即移除登记
        try:
            import pool_resume
            pool_resume.mark_done(t.get('turn_id'))
        except Exception as _e:
            _bf_dbg('chat_pool.py:359', _e)
            pass
        return {'ok': True, 'turn_id': t.get('turn_id'), 'state': t.get('state')}


def _turn_worker(slot, turn, body):
    """Turn 工作线程：过闸门 → 发上游 → 事件落缓冲 → 释放闸门 → 收尾。

    阻塞在闸门 acquire 的是本线程，不占浏览器连接也不占 HTTP 线程——
    这是池相对旧架构的关键优势（旧路径浏览器 fetch 全程被闸门排队拖着）。
    所有路径统一在 finally 收尾（done 事件 + release + 记账），不会双收尾。
    """
    ticket = None
    ok, err, net_err = True, '', ''
    # 【自评+接棒】往 messages 末尾注入输出格式指令（幂等，接力机制 v1.0）
    try:
        import score_parser
        _msgs = ((body.get('_body') or {}).get('messages'))
        if isinstance(_msgs, list) and _msgs:
            score_parser.inject_instruction(_msgs)
    except Exception as _e:
        _bf_dbg('chat_pool.py:selfeval-inject', _e)
        pass

    def _emit_with_selfeval(kind, data):
        """拦截 result 事件：从聚合正文解析自评+接棒，随消息下发并入库。"""
        try:
            if kind == 'result' and isinstance(data, dict):
                _d = (data.get('result') or {}).get('data')
                _txt = ''
                if isinstance(_d, dict):
                    _ch = (_d.get('choices') or [{}])[0]
                    _msg = (_ch or {}).get('message') or {}
                    _txt = str(_msg.get('content') or '')
                if _txt:
                    try:
                        import contest_capture
                        contest_capture.record(turn.get('turn_id'), turn.get('box'),
                                               turn.get('model'), _txt)  # i大赛作答捕获 2026-11-12
                    except Exception as _e:
                        _bf_dbg('chat_pool.py:contest_capture', _e)  # 【except治理】可选挂件失败留痕不阻断
                    try:
                        import trustee_evidence
                        trustee_evidence.save(turn.get('turn_id'), turn.get('box'),
                                              turn.get('model'), _txt)  # i托管P1.5证据落盘 2026-11-16
                    except Exception as _e:
                        _bf_dbg('chat_pool.py:trustee_evidence', _e)  # 【except治理】可选挂件失败留痕不阻断
                    import score_parser
                    _parsed = score_parser.parse(_txt)
                    if _parsed:
                        if isinstance(_d, dict):
                            _d['_self_eval'] = _parsed
                        score_parser.record(turn.get('box'), turn.get('model'), _parsed)
        except Exception as _e:
            _bf_dbg('chat_pool.py:self_eval', _e)  # 【except治理】自评估是旁路增强，失败留痕不阻断主事件流
        _emit(slot, turn, kind, data)

    try:
        import chat_gate
        try:
            ticket = chat_gate.acquire(
                turn['box'], engine=turn['engine'], model=turn['model'],
                entry='pool', provider=turn['provider'])
            # 【v4.9 心跳续期】池内 turn 同样可能长思考，心跳防止被 5 分钟硬杀（30 分钟封顶）
            try:
                import threading as _th
                _hb_stop = _th.Event()
                def _hb_loop(t=ticket, stop=_hb_stop, max_beats=30):
                    for _ in range(max_beats):
                        if stop.wait(60):
                            return
                        chat_gate.touch(t)
                _th.Thread(target=_hb_loop, daemon=True,
                           name='pool-hb-%s' % str(ticket)[:12]).start()
                turn['_hb_stop'] = _hb_stop
            except Exception as _e:
                _bf_dbg('chat_pool.py:heartbeat', _e)  # 【except治理】心跳续期尽力而为：失败只影响长任务保活，留痕
        except chat_gate.GateRejected as gr:
            # 闸门拒绝：与旧路径同形（{ok:false, gate:true, status, error}）
            _emit(slot, turn, 'result',
                  {'result': {'ok': False, 'gate': True,
                              'status': int(getattr(gr, 'http_code', 503)),
                              'error': str(gr)}})
            turn['state'] = 'failed'
            turn['error'] = str(gr)
            return
        except Exception as ge:
            # 闸门自身异常不阻断业务（放行直通），与旧路径一致
            log.error('[ChatPool] 闸门异常(直通放行): %s' % ge)
            ticket = None

        # 排队期间被取消/被新 Turn 取代 → 立即归还车道（主动取消不毒化 AIMD）
        if turn['cancel_evt'].is_set():
            turn['state'] = 'cancelled'
            return

        turn['state'] = 'running'
        turn['started_at'] = time.time()
        _emit(slot, turn, 'meta', {'state': 'running', 'turn_id': turn['turn_id']})

        from routes import pool_worker
        ok, err, net_err, usage = pool_worker.run_upstream(
            body, turn, _emit_with_selfeval)
        turn['usage'] = usage or {}
        if turn['cancel_evt'].is_set():
            # 非流式读取是阻塞的，取消在读取结束后生效：状态必须服从用户意图
            turn['state'] = 'cancelled'
            ok = True   # 主动取消不算失败（AIMD 不受用户停止影响）
        elif ok:
            turn['state'] = 'done'
        else:
            turn['state'] = 'failed'
            turn['error'] = str(err or net_err)[:500]
        # 【failed/cancelled 补发 result 2026-11-14】非 done 终态必须发一个
        # 带 ok:false 的 result 事件，否则前端等 result 等到 done 才发现没有，
        # 只能报信息失真的 "turn ended without result (failed)" 盲目重试。
        # cancelled/superseded 也发（前端凭 ok:false 安静退出，不触发重试风暴）。
        if turn['state'] in ('failed', 'cancelled') and not turn.get('superseded'):
            _emit(slot, turn, 'result', {'result': {'ok': False, 'status': 0,
                                                    'gate': False,
                                                    'error': str(turn.get('error') or turn['state'])[:500]}})
    except Exception as e:
        ok, err = False, str(e)
        turn['state'] = 'failed'
        turn['error'] = str(e)[:500]
        _emit(slot, turn, 'error', {'error': '池内部错误: %s' % e, 'status': 0, 'ok': False})
        log.error('[ChatPool] turn worker 异常: %s' % e)
    finally:
        if ticket:
            try:
                _hs = turn.get('_hb_stop')
                if _hs:
                    _hs.set()
            except RuntimeError as e:
                # 【except治理 2026-12-06】Event.set 理论上只可能 RuntimeError；留痕
                _bf_dbg('chat_pool.py:hb_stop', e)
            try:
                import chat_gate
                # error 传网络级失败优先（带 '<urlopen error' 前缀，闸门让道识别器认这个）
                # 【v4.10】把输出 token 数交给闸门：AIMD 按 token 速度判"变慢"（总时长会被回答长度带偏）。
                # 热重载窗口内 chat_gate 若仍是旧版（release 不认 out_tokens），按旧签名归还——票据绝不漏还
                _out_tok = (turn.get('usage') or {}).get('completion_tokens')
                try:
                    chat_gate.release(ticket, ok=ok and not net_err, error=net_err or err,
                                      out_tokens=_out_tok)
                except TypeError:
                    chat_gate.release(ticket, ok=ok and not net_err, error=net_err or err)
            except Exception as _e:
                # 【except治理 2026-12-06】票据归还兜底：闸门不可用时也不能阻断 finally 链
                _bf_dbg('chat_pool.py:release_fallback', _e)
        _emit(slot, turn, 'done', {'state': turn['state'],
                                  'usage': turn.get('usage') or {},
                                  'net_err': bool(net_err),
                                  'superseded': bool(turn.get('superseded'))})
        # 【断点续跑】终态（含 failed/cancelled/superseded）移除恢复登记；
        # 进程若在 running 途中崩溃，登记残留 → 下次启动 recover 重投
        try:
            import pool_resume
            pool_resume.mark_done(turn.get('turn_id'))
        except Exception as _e:
            # 【except治理 2026-12-06】断点恢复登记失败：下次启动 recover 可能重投该 turn，属可接受降级
            _bf_dbg('chat_pool.py:resume_mark_done', _e)
        _finish_turn(slot, turn)
        # 用量记账（前缀缓存观测数据）+ 缓存命中率观测 + Token 用量入库
        u = turn.get('usage') or {}
        try:
            import cache_watch
            _fp = cache_watch.prefix_fingerprint((body.get('_body') or {}))
            # 【观测增强 2026-11-22】title 透传：事后按 box 回溯浪费会话时能对上业务
            # （此前 cache_watch 无 title，app_logs 7 天轮转后最差会话无法定位）
            _cw_title = str(body.get('session_title') or body.get('_session_title')
                            or body.get('title') or '')[:120]
            cache_watch.record_usage(slot.provider, slot.model, u,
                                     box_id=slot.box_id, fp=_fp, title=_cw_title)
        except Exception as _e:
            # 【except治理 2026-12-06】观测旁路失败不阻断业务，留痕
            _bf_dbg('chat_pool.py:cache_watch_usage', _e)
        try:
            import token_usage_stats
            _dur = 0
            try:
                _sa = turn.get('started_at') or turn.get('created_at')
                if _sa:
                    _dur = int((time.time() - _sa) * 1000)
            except (TypeError, ValueError, OSError):
                _dur = 0  # 【except治理】时长计算兜底：时间字段异常按 0 记
            _sess = ''
            try:
                _sess = str(body.get('session_title') or body.get('_session_title')
                            or body.get('title') or '')[:120]
            except Exception as _e:
                _bf_dbg('chat_pool.py:sess_title', _e)  # 【except治理】body 异常对象时留痕按空记
                _sess = ''
            token_usage_stats.record_token_usage(
                provider=slot.provider, model=slot.model, box_id=slot.box_id,
                prompt_tokens=u.get('prompt_tokens'),
                completion_tokens=u.get('completion_tokens'),
                cached_tokens=u.get('cached_tokens'),
                session_title=_sess,
                duration_ms=_dur,
                status=('error' if net_err else 'ok'))
        except Exception as _e:
            # 【except治理 2026-12-06】token 记账失败不阻断主流程，留痕
            _bf_dbg('chat_pool.py:token_usage', _e)
        try:
            with slot.lock:
                slot.stats['prompt_tokens'] += int(u.get('prompt_tokens') or 0)
                slot.stats['completion_tokens'] += int(u.get('completion_tokens') or 0)
                slot.stats['cached_tokens'] += int(u.get('cached_tokens') or 0)
                if net_err:
                    slot.stats['net_errors'] += 1
        except RuntimeError as e:
            # 【except治理 2026-12-06】stats 是普通 dict：key 缺失/类型错才可能到这，留痕
            _bf_dbg('chat_pool.py:slot_stats', e)


def _emit(slot, turn, kind, data):
    """事件落缓冲；Turn 已被新 Turn 取代时静默丢弃（无人订阅）。
    方案E：chunk 以外的控制事件到达前先冲刷挂起的合并 chunk，保序。"""
    # 【卡死自动取证】事件到达=有进度，刷新看门狗心跳；>90s 无事件自动 dump
    try:
        import stuck_watch
        stuck_watch.watch('turn-%s' % turn.get('turn_id'),
                          '%s %s %s' % (turn.get('box'), turn.get('provider'),
                                        turn.get('model')))
    except Exception as _e:
        _bf_dbg('chat_pool.py:stuck_watch', _e)  # 【except治理】卡死取证旁路失败留痕
    with slot.lock:
        if slot.turn is not turn:
            return
    if kind != 'chunk':
        try:
            # 【2026-10-17 修复】控制事件前必须 force 冲刷：原来 force=False，
            # 窗口未到期时 done/result 会先于尾段正文落缓冲 → 重放/订阅端
            # 收到 done 后立即断开，最后一段正文永久丢失（错序）。
            slot.flush_coalesce(force=True)
        except Exception as _e:
            _bf_dbg('chat_pool.py:flush_before_ctrl', _e)  # 【except治理】冲刷失败留痕，emit 主路径继续
    slot.emit(kind, data)


def _finish_turn(slot, turn):
    turn['ended_at'] = time.time()
    try:  # 【卡死自动取证】Turn 收尾，注销看门狗观察
        import stuck_watch
        stuck_watch.unwatch('turn-%s' % turn.get('turn_id'))
    except Exception as _e:
        _bf_dbg('chat_pool.py:stuck_unwatch', _e)  # 【except治理】取证注销失败留痕（观察项由看门狗超时自清）
    u = turn.get('usage') or {}
    failed = turn['state'] == 'failed'
    _log('error' if failed else 'info', turn['box'], 'pool-turn-done',
         'Turn %s %s | prompt=%s completion=%s cached=%s | err=%s'
         % (turn['turn_id'][-12:], turn['state'],
            u.get('prompt_tokens', '-'), u.get('completion_tokens', '-'),
            u.get('cached_tokens', '-'), (turn.get('error') or '')[:300]))


# ===== 只读快照（面板/状态接口用；小狗守卫/风筝本期不接，只留接口）=====

def active_snapshot():
    """轻量活跃快照：仅正在跑的 Turn（几百字节级）。"""
    cfg()
    now = time.time()
    with _POOL_LOCK:
        slots = list(_slots.values())
    out = []
    for s in slots:
        with s.lock:
            t = s.turn
            if not t or t.get('state') not in ('waiting', 'running'):
                continue
            out.append({
                'box': s.box_id, 'turn_id': t.get('turn_id'),
                'state': t.get('state'), 'provider': t.get('provider'),
                'model': t.get('model'), 'engine': t.get('engine'),
                'age': round(now - (t.get('created_at') or now), 1),
                'run_now': round(now - t['started_at'], 1) if t.get('started_at') else 0,
                'seq': s.next_seq - 1,
            })
    return {'ok': True, 'active': out, 'now': now}


def status_snapshot():
    """全池状态（含每槽用量统计与连接池视图）。"""
    c = cfg()
    now = time.time()
    with _POOL_LOCK:
        all_slots = list(_slots.items())
    slots_out = []
    for bid, s in all_slots:
        with s.lock:
            slots_out.append({
                'box': bid, 'engine': s.engine, 'provider': s.provider,
                'model': s.model, 'loop_mode': s.loop_mode,
                'turn': ({k: s.turn.get(k) for k in
                          ('turn_id', 'state', 'created_at', 'started_at', 'ended_at',
                           'error', 'usage')}
                         if s.turn else None),
                'events_buffered': len(s.events), 'next_seq': s.next_seq,
                'gen': s.gen, 'truncated': s._truncated,
                'last_active_age': round(now - s.last_active, 1),
                'stats': dict(s.stats),
            })
    try:
        import conn_pool
        cp = conn_pool.snapshot()
    except Exception as _e:
        _bf_dbg('chat_pool.py:conn_pool_snapshot', _e)  # 【except治理】观测快照失败按空展示
        cp = {}
    # 缓存命中率观测（前缀缓存观测 v1.1）
    try:
        import cache_watch
        cw = cache_watch.snapshot()
    except Exception as _e:
        _bf_dbg('chat_pool.py:cache_watch_snapshot', _e)  # 【except治理】观测快照失败按空展示
        cw = {}
    return {
        'ok': True, 'enabled': bool(c.get('enabled')),
        'slots': slots_out, 'slot_count': len(slots_out),
        'conn_pool': cp,
        'cache_watch': cw,
        'cfg': {k: v for k, v in c.items() if k != 'conn_pool'},
        'now': now,
    }


# ===== 后台清理 =====

def _bg_cleanup():
    while True:
        try:
            time.sleep(30)
            _cleanup_once()
        except Exception as _e:
            _bf_dbg('chat_pool.py:563', _e)
            pass


def _cleanup_once():
    """每 30s：①Turn 完结超 replay_keep → 擦除缓冲（对象池"擦除"语义）
    ②槽位闲置超 slot_idle_sec → 回收复用 ③连接池清空闲。"""
    c = cfg()
    now = time.time()
    replay_keep = float(c.get('replay_keep_sec', 600))
    idle_sec = float(c.get('slot_idle_sec', 1800))
    with _POOL_LOCK:
        box_ids = list(_slots.keys())
    for bid in box_ids:
        s = _slots.get(bid)
        if s is None:
            continue
        with s.cond:
            t = s.turn
            if t and t.get('state') in ('done', 'failed', 'cancelled') \
                    and t.get('ended_at') and now - t['ended_at'] > replay_keep:
                _turns.pop(t.get('turn_id', ''), None)
                # 【2026-10-17 修复】幂等索引慢泄漏：顺手清掉本槽名下所有已完结
                # turn 的索引条目（正常换轮后旧 id 若不清理会永久残留）
                with _POOL_LOCK:
                    now_ts = time.time()
                    for _tid in [k for k, v in _turns.items() if v == bid]:
                        _turns.pop(_tid, None)
                    # 清掉的 id 记入误杀豁免窗（防老代次重试掉进孤儿收割误杀新 Turn）
                    _recent_done[t.get('turn_id', '')] = now_ts
                    # 惰性清理过期豁免条目
                    for _k in [k for k, ts in _recent_done.items()
                               if now_ts - ts > _RECENT_DONE_TTL]:
                        _recent_done.pop(_k, None)
                s.events = []
                s._buffer_bytes = 0
                s.turn = None
            if s.turn is None and now - s.last_active > idle_sec:
                with _POOL_LOCK:
                    if _slots.get(bid) is s:
                        _slots.pop(bid, None)
    try:
        import conn_pool
        conn_pool.cleanup_idle()
    except Exception as _e:
        _bf_dbg('chat_pool.py:595', _e)
        pass


def _ensure_bg_thread():
    global _bg_started
    with _POOL_LOCK:
        if _bg_started:
            return
        _bg_started = True
    threading.Thread(target=_bg_cleanup, name='chat-pool-cleanup',
                     daemon=True).start()
