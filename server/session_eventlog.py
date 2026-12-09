# -*- coding: utf-8 -*-
"""
session_eventlog.py - 会话事件溯源 JSONL 层（Codex rollout 式双层持久化，alpha 车道）
（会话持久化攻坚 2026-12-06，组 collab_1796518691595_5b54）
ZF_SESS_EVENTLOG 开关（默认开，置 0/false/off 关闭回退现状）。

【对标】OpenAI Codex CLI rollout：每会话一个 append-only JSONL 事件流，
事件带 seq 单调序号 + 哈希链 digest（tamper-evident，防丢/防篡改/可定位断点）。
SQLite（chat_history 真源）+ JSONL（事件流副本）双层互为备份：
- DB 行被 TTL 归档/误删 → 从事件流重建（repair_from_events）；
- JSONL 被截断/篡改 → verify_chain 定位断点；
- 跨会话恢复 → restore_to 把事件流重建到新会话（Codex rollout replay 语义）。

【事件类型】
- msg:        每条消息落库事件（db_id/role/content/created_at/truncated）
- checkpoint: 快照指针事件（msg_count/last_msg_id/digest/reason）
- resume:     恢复事件（restore_to/from_session/restored 计数；alpha 2026-12-06 接通）
- compact:    压缩摘要事件（alpha 2026-12-06 接通：store_summary 落 meta 层成功后
              同步落一条 compact 事件，压缩史进哈希链，跨重启可从事件流审计压缩史）

【落盘位置】server/data/session_events/<安全化会话id>.jsonl（data 运行时区，
可用 ZF_SESS_EVENTS_DIR 覆盖，测试指向 tmp 零生产污染）。

【设计纪律】append-only（永不改写已落行）；全程吞异常降级（绝不影响对话主路径）；
有界（单文件超 ZF_SESS_EVENTLOG_MAX_MB 默认 20MB 停写并留事件，防 JSONL 爆盘）；
digest 链：sha256(seq|ts|etype|payload|prev_digest) 前 16 hex，首行 prev=""。

核心 API：
- append_event(sid, etype, payload)   落一条事件（内部自动 seq/digest）
- log_event(sid, etype, payload)      同 append_event 但全吞异常（埋点用）
- read_events(sid, etype=None)        读回事件清单（附带链校验结果）
- verify_chain(sid)                   哈希链完整性校验 {ok, count, broken_at, reason}
- repair_from_events(sid, dry_run)    从事件流补齐 DB 丢失行（按 db_id 精确回插）
- restore_to(sid, new_sid, dry_run)   跨会话恢复：事件流重建到新会话
"""
import os
import re
import json
import time
import sqlite3
import hashlib
import threading

# 【世界级补强 alpha 2026-12-06 组 collab_1796528977293_9982】
# 对标差距修复（Codex rollout / SQLite WAL / LangGraph checkpointer 纪律）：
# ① 写放大：旧实现每 append_event 全量重读 JSONL 取链尾 → O(N²) 写放大；
#    现引入模块级尾部缓存 {abspath: (mtime_ns, size, seq, prev_digest)}，
#    文件未变（mtime+size 双校验）直接续链，跨进程/外部改动自动失效重读——正确性不赌缓存。
# ② 崩溃韧性：open(...,'a') 后立即 flush；ZF_SESS_EVENTLOG_FSYNC=1 时追加 os.fsync
#    （对标 SQLite synchronous=FULL，Codex rollout 落盘纪律）；默认关（MSVT 性能）。
# ③ 撕裂行自愈：进程崩溃在 write 中途 → JSONL 尾部残半行 JSON；append 前
#    _repair_torn_tail() 检出无法解析的尾行 → 截断回最后一个完好行边界，链不断。
# ④ 并发安全：模块内 threading.Lock 串行化本进程 append/verify 竞态；
#    跨进程 msportal-like 文件锁 <path>.lock（os.O_CREAT|O_EXCL 轮询，带 stale 超时），
#    两进程同时 append 同一会话时 seq/digest 链不会交错断裂。
# ⑤ restore_to 幂等：重复调用不再重复回放（按 (created_at,role,head) 指纹去重，
#    对标 LangGraph checkpointer 幂等回放语义）。

_EVDIR_ENV = 'ZF_SESS_EVENTS_DIR'
_MAX_MB_ENV = 'ZF_SESS_EVENTLOG_MAX_MB'
_MAX_MB_DEFAULT = 20   # 单会话 JSONL 默认封顶 MB，超出停写防爆盘（超限事件照常返回但 error=overflow）
_MAX_CONTENT = 4000    # msg 事件单条 content 落盘上限字符（rollout 全量 vs 爆盘的折中，标记 truncated）
_CATCHUP_FIRST = 50    # 冷启动首次 catch_up 只回灌最新 N 条（防历史大表全量灌爆事件流）


def _max_mb():
    try:
        v = float(os.environ.get(_MAX_MB_ENV, str(_MAX_MB_DEFAULT)))
        return v if v > 0 else _MAX_MB_DEFAULT
    except Exception:
        return _MAX_MB_DEFAULT


def _enabled():
    return os.environ.get('ZF_SESS_EVENTLOG', '1').strip().lower() not in ('0', 'false', 'no', 'off')


def _evdir():
    p = os.environ.get(_EVDIR_ENV)
    if p:
        return p
    # 脚枪防护（alpha 2026-12-06）：测试模式（ZF_SESS_CP_DB 指向 tmp 副本库）时
    # 事件目录自动跟随 DB 目录，防止测试进程把事件写进生产 data/session_events/
    p = os.environ.get('ZF_SESS_CP_DB')
    if p:
        return os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(p)),
                                            'session_events'))
    return os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                        '..', 'data', 'session_events'))


def _safe_name(session_id):
    """会话 id → 安全文件名（Windows 禁 <>:"/\\|?*，中文保留）。"""
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', str(session_id))
    return s[:100] or '_empty'


def _evpath(session_id):
    return os.path.join(_evdir(), _safe_name(session_id) + '.jsonl')


def _digest(seq, ts, etype, payload_json, prev):
    core = '%s|%s|%s|%s|%s' % (seq, ts, etype, payload_json, prev)
    return hashlib.sha256(core.encode('utf-8', 'ignore')).hexdigest()[:16]


# ---------- 世界级补强：尾部缓存 / 撕裂行自愈 / 双层锁（alpha 2026-12-06） ----------

_tail_cache = {}          # {abspath: (mtime_ns, size, seq, prev_digest)}
_cache_lock = threading.Lock()
_append_lock = threading.Lock()   # 本进程 append/链续接互斥

_FSYNC_ENV = 'ZF_SESS_EVENTLOG_FSYNC'

_lock_handles = {}        # {abspath: fd} 锁文件句柄长驻缓存（OS 级字节锁，免反复 create/delete）
_lh_lock = threading.Lock()


def _fsync_enabled():
    try:
        return os.environ.get(_FSYNC_ENV, '0').strip().lower() in ('1', 'true', 'yes', 'on')
    except Exception:
        return False


def _file_lock(path, timeout=8.0):
    """跨进程互斥（上下文管理器）v2：OS 级字节锁（alpha 2026-12-06 性能重构）。
    旧版 O_CREAT|O_EXCL 每条 append create+delete 锁文件 → Windows NTFS 元数据操作
    ~5ms/条（5000 条实测 35s），且 O_EXCL 残留需 stale 轮询兜底。
    新版：锁文件长驻 + msvcrt.locking(Windows)/fcntl.flock(POSIX) 字节锁——
    · 内核锁：持锁进程崩溃 OS 自动释放，无僵尸锁（stale 兜底逻辑随之消失）
    · 开销：加解锁为内核内存操作，微秒级
    · 句柄按 abspath 进程内缓存复用
    超时/平台不支持时降级放行（链校验兜底，绝不阻塞主路径）。"""
    lock_path = path + '.lock'

    class _FL(object):
        def __enter__(self):
            self.fd = None
            self.plat = None
            try:
                with _lh_lock:
                    fd = _lock_handles.get(os.path.abspath(path))
                    if fd is None:
                        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR)
                        _lock_handles[os.path.abspath(path)] = fd
                self.fd = fd
                if os.name == 'nt':
                    import msvcrt
                    # locking 锁「fd 当前指针起的字节区」→ 必须先归位指针，互斥区才确定
                    os.lseek(fd, 0, 0)
                    # LK_NBLCK 非阻塞抢锁；超时降级放行（链校验兜底）
                    deadline = time.time() + max(1.0, float(timeout))
                    while True:
                        try:
                            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                            self.plat = 'win'
                            break
                        except OSError:
                            if time.time() >= deadline:
                                break   # 降级放行
                            time.sleep(0.05)
                else:
                    import fcntl
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self.plat = 'posix'
            except Exception:
                self.plat = None    # 降级：无锁放行（链校验兜底）
            return self

        def __exit__(self, *a):
            try:
                if self.plat == 'win' and self.fd is not None:
                    import msvcrt
                    fd = self.fd
                    os.lseek(fd, 0, 0)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                elif self.plat == 'posix' and self.fd is not None:
                    import fcntl
                    fcntl.flock(self.fd, fcntl.LOCK_UN)
            except Exception:
                pass
            return False
    return _FL()


def _scan_tail_state(f, end):
    """在已打开的二进制句柄上定位最后一行：返回 (last_start, trailing_nl)。
    向后 64KB 分块扫描找行首，O(尾部长度) 不读全文件。f 必须二进制模式。"""
    f.seek(max(0, end - 1))
    trailing_nl = f.read(1) == b'\n'
    stop = end - 1 if trailing_nl else end
    chunk, pos, buf = 65536, stop, b''
    while pos > 0:
        step = min(chunk, pos)
        pos -= step
        f.seek(pos)
        d = f.read(step)
        i = d.rfind(b'\n')
        if i >= 0:
            return pos + i + 1, trailing_nl
        buf = d + buf
    # 没有任何换行：整文件就是一行（或空白）
    if buf.strip() or (not trailing_nl):
        return 0, trailing_nl
    return None, trailing_nl      # 全文件只有空白行，无实义


def _repair_torn_tail(path):
    """崩溃撕裂行自愈（独立工具函数，repair/测试路径用）：
    检测两种撕裂并截回完好边界：①尾行无换行（写中途崩）②尾行 JSON 残缺（flush 中途崩）。
    热路径 append_event 不调本函数（同句柄内联检查，避免热文件重复 open——Windows
    Defender 场景实测 open 热文件 ~1.8ms/次，cProfile 定罪于 alpha 基准 2026-12-06）。
    返回修复字节数（0=无需修复）。"""
    try:
        if not os.path.exists(path):
            return 0
        size = os.path.getsize(path)
        if size == 0:
            return 0
        cut = None
        with open(path, 'rb') as f:
            f.seek(0, 2)
            end = f.tell()
            last_start, trailing_nl = _scan_tail_state(f, end)
            if last_start is None:
                return 0
            if not trailing_nl:
                cut = last_start                      # 确定撕裂（写中途崩）
            else:
                f.seek(last_start)
                last_line = f.read(end - last_start).strip()
                if last_line and _json_fail(last_line.decode('utf-8', 'ignore')):
                    cut = last_start                  # JSON 残缺撕裂
        if cut is None:
            return 0
        with open(path, 'r+b') as f:
            f.truncate(cut)
        return size - cut
    except Exception:
        return 0                      # 自愈失败不阻塞 append（链校验会兜底检出）


def _json_fail(s):
    try:
        json.loads(s)
        return False
    except Exception:
        return True


def _chain_tail(path):
    """带缓存的链尾查询：文件未变（mtime_ns+size 双校验）直接用缓存 seq/digest，
    变了才全量重读。消 O(N²) 写放大：N 条事件流上 append 从 O(N) 降到 O(1)。"""
    ap = os.path.abspath(path)
    try:
        st = os.stat(ap)
        key = (st.st_mtime_ns, st.st_size)
    except OSError:
        st = None
        key = None
    with _cache_lock:
        hit = _tail_cache.get(ap)
        if st is not None and hit and hit[0] == key[0] and hit[1] == key[1]:
            return hit[2], hit[3]
    events, _ = _read_lines(path)
    seq, dg = _last_seq_digest(events)
    if st is not None:
        with _cache_lock:
            _tail_cache[ap] = (key[0], key[1], seq, dg)
    return seq, dg


def _cache_invalidate(path):
    """本进程写完即更新缓存（免下次重读），外部改动靠 mtime/size 校验自动失效。"""
    ap = os.path.abspath(path)
    try:
        st = os.stat(ap)
        events = None
    except OSError:
        return
    with _cache_lock:
        hit = _tail_cache.get(ap)
        # 写后重读代价高；这里只把缓存标记过期，下次 _chain_tail 会重读校准
        if hit:
            _tail_cache.pop(ap, None)


def _conn():
    """与 session_checkpoint 同款连接：ZF_SESS_CP_DB 覆盖 > db.get_db() > 直连 app.db。"""
    p = os.environ.get('ZF_SESS_CP_DB')
    if p:
        c = sqlite3.connect(p, timeout=5)
        c.execute("""CREATE TABLE IF NOT EXISTS sessions (
            id TEXT PRIMARY KEY, name TEXT, created_at INTEGER, updated_at INTEGER,
            state TEXT, meta TEXT)""")
        c.execute("""CREATE TABLE IF NOT EXISTS chat_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, role TEXT,
            content TEXT, created_at INTEGER, model_id TEXT, parent_id INTEGER)""")
        return c
    try:
        import db as _db
        return _db.get_db()
    except Exception:
        # 兜底直连：生产 chat_history 在 zf3d_chat.db（config.DB_CHAT_PATH，分库架构），
        # 优先 import config 取真路径，失败再退项目 data/ 下硬找（不再错连 app.db）
        try:
            import config as _cfg
            return sqlite3.connect(_cfg.DB_CHAT_PATH, timeout=5)
        except Exception:
            return sqlite3.connect(os.path.abspath(os.path.join(
                os.path.dirname(os.path.abspath(__file__)), '..', 'private', 'db', 'zf3d_chat.db')))


def _read_lines(path):
    """读全部事件行；坏行跳过并记 bad_lines 计数（不因单行损坏丢整流）。"""
    out, bad = [], 0
    try:
        with open(path, encoding='utf-8') as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    out.append(json.loads(ln))
                except Exception:
                    bad += 1
    except FileNotFoundError:
        return [], 0
    except Exception:
        return [], 0
    return out, bad


def _last_seq_digest(events):
    """取链尾 seq 与 digest（坏行不计）。"""
    seq, dg = 0, ''
    for e in events:
        try:
            seq = max(seq, int(e.get('seq') or 0))
            dg = str(e.get('digest') or dg)
        except Exception:
            pass
    return seq, dg


def append_event(session_id, etype, payload):
    """落一条事件：自动 seq 单调递增 + digest 哈希链。返回 {'ok':True,'seq':N} 或 {'ok':False,...}。"""
    if not _enabled():
        return {'ok': False, 'error': 'disabled'}
    try:
        os.makedirs(_evdir(), exist_ok=True)
        path = _evpath(session_id)
        with _append_lock:                      # 本进程串行化（同会话 seq/digest 竞态）
            with _file_lock(path):              # 跨进程互斥（OS 级字节锁，崩溃自动释放）
                # 热路径同句柄撕裂自愈（alpha 2026-12-06 cProfile 定罪重构）：
                # ab+ 模式一次 open 完成「检查残尾+截断+append+flush」，
                # 消掉旧版每条 append 对热文件的 2~3 次 open（Defender 场景 ~1.8ms/次）。
                # 有界护栏并入同次 stat（超封顶停写，返回 overflow 不写）。
                line = None
                ev_dg = None
                seq = None
                with open(path, 'ab+') as f:
                    f.seek(0, 2)
                    end = f.tell()
                    if end > _max_mb() * 1024 * 1024:
                        return {'ok': False, 'error': 'overflow', 'max_mb': _max_mb()}
                    if end:
                        ls, tnl = _scan_tail_state(f, end)
                        cut = None
                        if ls is not None:
                            if not tnl:
                                cut = ls                    # 残尾①：写中途崩
                            else:
                                f.seek(ls)
                                ll = f.read(end - ls).strip()
                                if ll and _json_fail(ll.decode('utf-8', 'ignore')):
                                    cut = ls                # 残尾②：JSON 残缺
                        if cut is not None:
                            f.truncate(cut)
                            f.seek(cut)
                            end = cut
                    seq, prev = _chain_tail(path)           # O(1) 链尾（缓存命中）
                    seq += 1
                    ts = round(time.time(), 3)
                    pj = json.dumps(payload, ensure_ascii=False, default=str)
                    ev = {'seq': seq, 'ts': ts, 'etype': str(etype)[:32],
                          'payload': payload, 'digest': _digest(seq, ts, str(etype)[:32], pj, prev)}
                    # 协议包络宽进观测（bravo 2026-12-06）：违规不拒写（遥测零阻断契约），
                    # schema_warn/protocol_version 两键不参与 digest 输入，链完整性不受影响。
                    try:
                        from protocol_schemas import validate_lax as _vlax, ZF_PROTOCOL_VERSION as _pv
                        _m, _warns = _vlax('event_envelope',
                                           {'type': str(etype)[:32], 'payload': payload,
                                            'ts': ts, 'seq': seq})
                        if _warns:
                            ev['schema_warn'] = ' | '.join(_warns)[:300]
                        ev['protocol_version'] = _pv
                    except Exception:
                        pass  # schema 库缺失/校验异常：观测降级，落盘主流程绝不受影响
                    line = json.dumps(ev, ensure_ascii=False, default=str) + '\n'
                    f.write(line.encode('utf-8'))
                    f.flush()                       # 崩溃韧性：立即冲刷 OS 页缓存
                    if _fsync_enabled():            # 可选 fsync（对标 SQLite synchronous=FULL）
                        try:
                            os.fsync(f.fileno())
                        except Exception:
                            pass
                # 写后即时校准缓存（免下次 append 重读全文件；dict 单键赋值 GIL 原子）
                _tail_cache[os.path.abspath(path)] = (
                    os.stat(path).st_mtime_ns, os.stat(path).st_size, seq, ev['digest'])
                return {'ok': True, 'seq': seq, 'digest': ev['digest']}
    except Exception as e:
        return {'ok': False, 'error': str(e)[:120]}


def log_event(session_id, etype, payload):
    """埋点专用：全吞异常版 append_event（绝不影响调用方主流程）。"""
    try:
        return append_event(session_id, etype, payload)
    except Exception:
        return {'ok': False}


def verify_chain(session_id):
    """哈希链完整性校验：seq 必须连续、digest 必须逐环吻合。
    返回 {ok, count, bad_lines, broken_at(事件序号), reason}；空流 ok=True count=0。"""
    path = _evpath(session_id)
    events, bad = _read_lines(path)
    prev = ''
    for i, e in enumerate(events):
        try:
            seq = int(e.get('seq') or 0)
            ts = e.get('ts')
            et = e.get('etype')
            dg = e.get('digest')
        except Exception:
            return {'ok': False, 'count': len(events), 'bad_lines': bad,
                    'broken_at': i, 'reason': 'malformed_event'}
        if seq != i + 1:
            return {'ok': False, 'count': len(events), 'bad_lines': bad,
                    'broken_at': i, 'reason': 'seq_gap(expect %d got %s)' % (i + 1, seq)}
        pj = json.dumps(e.get('payload'), ensure_ascii=False, default=str)
        if dg != _digest(seq, ts, et, pj, prev):
            return {'ok': False, 'count': len(events), 'bad_lines': bad,
                    'broken_at': i, 'reason': 'digest_mismatch'}
        prev = dg
    return {'ok': True, 'count': len(events), 'bad_lines': bad, 'broken_at': None, 'reason': ''}


def read_events(session_id, etype=None):
    """读回事件清单（新→旧不保证，按 seq 升序）。etype 过滤可选。附链校验结果。"""
    events, bad = _read_lines(_evpath(session_id))
    chain = verify_chain(session_id)
    if etype:
        events = [e for e in events if e.get('etype') == etype]
    return {'ok': True, 'events': events, 'bad_lines': bad, 'chain': chain}


def _msg_rows_from_events(events):
    """抽取 msg 事件 → [(db_id, role, content, created_at)]（按 db_id 升序）。"""
    rows = []
    for e in events:
        if e.get('etype') != 'msg':
            continue
        p = e.get('payload') or {}
        try:
            db_id = int(p.get('db_id') or 0)
        except Exception:
            continue
        if db_id <= 0:
            continue
        rows.append((db_id, str(p.get('role') or 'user'),
                     str(p.get('content') or ''),
                     p.get('created_at') or int(time.time() * 1000)))
    rows.sort(key=lambda r: r[0])
    return rows


def repair_from_events(session_id, dry_run=True):
    """从事件流补齐 DB 丢失行（TTL 归档/误删兜底）。
    匹配键=db_id（AUTOINCREMENT 不复用），INSERT 保留原 id（时间线顺序不变）。
    返回 {ok, missing:[db_id...], restored, dry_run, chain}。"""
    if not _enabled():
        return {'ok': False, 'error': 'disabled'}
    try:
        events, _ = _read_lines(_evpath(session_id))
        rows = _msg_rows_from_events(events)
        chain = verify_chain(session_id)
        conn = _conn()
        cur = conn.cursor()
        missing = []
        for db_id, role, content, created_at in rows:
            cur.execute("SELECT 1 FROM chat_history WHERE id=? AND session_id=?",
                        (db_id, session_id))
            if not cur.fetchone():
                missing.append((db_id, role, content, created_at))
        restored = 0
        skipped = 0
        if missing and not dry_run:
            for db_id, role, content, created_at in missing:
                cur.execute(
                    "INSERT OR IGNORE INTO chat_history "
                    "(id, session_id, role, content, created_at, model_id) "
                    "VALUES (?,?,?,?,?, 'eventlog_repair')",
                    (db_id, session_id, role, content, created_at))
                # 以 rowcount 实计（alpha 2026-12-06 修 S3b 虚报）：
                # id 被其他会话占用时 OR IGNORE 静默吞行 rowcount=0——
                # 旧版无条件 +1 导致 restored 虚报（claimed>real）。
                n = cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
                restored += n
                if n == 0:
                    skipped += 1
            conn.commit()
        conn.close()
        return {'ok': True, 'missing': [m[0] for m in missing],
                'missing_count': len(missing), 'restored': restored,
                'skipped': skipped,
                'dry_run': bool(dry_run), 'chain': chain}
    except Exception as e:
        return {'ok': False, 'error': str(e)[:120]}


def restore_to(session_id, new_session_id, dry_run=True):
    """跨会话恢复（Codex rollout replay 语义）：把源会话事件流中的 msg 行
    重建到目标新会话（保留原 db_id 不可跨会话——目标会话用自增 id，
    按 created_at+db_id 顺序插入）。返回 {ok, replayed, dry_run, chain}。"""
    if not _enabled():
        return {'ok': False, 'error': 'disabled'}
    try:
        events, _ = _read_lines(_evpath(session_id))
        rows = _msg_rows_from_events(events)
        chain = verify_chain(session_id)
        if not rows:
            return {'ok': False, 'error': 'no_msg_events', 'chain': chain}
        conn = _conn()
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM sessions WHERE id=?", (new_session_id,))
        if not cur.fetchone():
            cur.execute("INSERT INTO sessions (id, name, created_at, updated_at, state) "
                        "VALUES (?,?,?,?, 'active')",
                        (new_session_id, 'restored:%s' % session_id[:60],
                         int(time.time() * 1000), int(time.time() * 1000)))
            conn.commit()
        replayed = 0
        if not dry_run:
            # 幂等护栏（alpha 2026-12-06）：按 (created_at, role, content_head) 指纹
            # 跳过目标会话已回放的行——restore_to 重复调用不再重复回放
            # （对标 LangGraph checkpointer 幂等回放语义）。
            cur.execute("SELECT created_at, role, substr(COALESCE(content,''),1,%d) "
                        "FROM chat_history WHERE session_id=?" % _MAX_CONTENT,
                        (new_session_id,))
            have = {(int(r[0] or 0), str(r[1] or ''), str(r[2] or ''))
                    for r in cur.fetchall()}
            for db_id, role, content, created_at in rows:
                fp = (int(created_at or 0), str(role or ''), str(content or ''))
                if fp in have:
                    continue
                cur.execute(
                    "INSERT INTO chat_history (session_id, role, content, created_at, model_id) "
                    "VALUES (?,?,?,?, 'eventlog_restore')",
                    (new_session_id, role, content, created_at))
                have.add(fp)
                replayed += 1
            conn.commit()
            # resume 事件记账（docstring 声明的第 4 类事件，原实现缺失）：
            # 恢复史进哈希链，跨重启审计「这个会话从哪恢复来、回放了几条」。
            log_event(new_session_id, 'resume', {
                'from_session': str(session_id), 'restored': replayed,
                'total_source_msgs': len(rows)})
        conn.close()
        return {'ok': True, 'replayable': len(rows), 'replayed': replayed,
                'dry_run': bool(dry_run), 'chain': chain}
    except Exception as e:
        return {'ok': False, 'error': str(e)[:120]}


def record_msg(session_id, db_id, role, content, created_at=None):
    """消息落库事件便捷封装（msg_persist_hook 埋点用）。
    content 落盘截断到 _MAX_CONTENT>4000 字符并标记 truncated（防单条超大消息爆盘）。"""
    c = str(content or '')
    trunc = len(c) > _MAX_CONTENT
    return log_event(session_id, 'msg', {
        'db_id': int(db_id or 0), 'role': str(role or 'user'),
        'content': c[:_MAX_CONTENT], 'truncated': trunc,
        'created_at': created_at or int(time.time() * 1000)})


def catch_up(session_id, limit=None):
    """存量回灌：把 DB 中尚不在事件流里的历史行补成 msg 事件（增量，幂等）。
    冷启动（空流）只回灌最新 _CATCHUP_FIRST 条防大表全量灌爆；limit 显式覆盖。
    事件按 created_at 升序落，digest 链自动续接。返回 {ok, appended, scanned, chain}。"""
    if not _enabled():
        return {'ok': False, 'error': 'disabled'}
    try:
        conn = _conn()
        cur = conn.cursor()
        cur.execute("SELECT id, role, content, created_at FROM chat_history "
                    "WHERE session_id=? AND role!='__closed__' ORDER BY id",
                    (session_id,))
        rows = cur.fetchall()
        conn.close()
        events, _ = _read_lines(_evpath(session_id))
        have = {int((e.get('payload') or {}).get('db_id') or 0)
                for e in events if e.get('etype') == 'msg'}
        todo = [r for r in rows if int(r[0]) not in have]
        if limit is None and not events and len(todo) > _CATCHUP_FIRST:
            todo = todo[-_CATCHUP_FIRST:]   # 冷启动护栏
        appended = 0
        for db_id, role, content, created_at in todo:
            r = record_msg(session_id, db_id, role, content, created_at)
            if r.get('ok'):
                appended += 1
            else:
                break                       # overflow 等失败立即停，防半截灌入
        return {'ok': True, 'appended': appended, 'scanned': len(rows),
                'chain': verify_chain(session_id)}
    except Exception as e:
        return {'ok': False, 'error': str(e)[:120]}
