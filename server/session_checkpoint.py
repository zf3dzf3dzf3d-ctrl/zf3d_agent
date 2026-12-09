# -*- coding: utf-8 -*-
"""
session_checkpoint.py - 会话 checkpoint 快照 + resume 回放 + 历史知识回灌
（P0-A2'/A3'/A4' bravo 车道，2026-12-06，组 collab_1796506458283_19e8）
ZF_SESS_CP 开关（默认开，置 0/false/off 关闭回退现状）。

对标（alpha 车道全球调研结论）：
- LangGraph checkpointer：按 thread 落状态快照 + 保留窗口防无限增长（官方坑 G8 内置 GC）；
- Claude Code --resume/--continue：会话可枚举、可回放、分叉续做；
- Letta/MemGPT 分层记忆：蒸馏知识卡跨会话回灌（外部记忆注入）。

设计要点（与 LangGraph 全量 checkpoint 的关键差异）：
- 快照=轻量指针（msg_count + last_msg_id）写入 sessions.meta，不复制消息体——
  chat_history 本身就是追加式时间线真源，指针即可精确回放任意历史切面，省 208MB 库的拷贝空间；
- 源会话永不改写；resume_view 只读；
- 全程吞异常降级（与 closure_gate/session_distill 同款纪律），绝不影响对话主路径。

核心 API：
- snapshot_session(session_id, reason)     落一个 checkpoint（meta.checkpoints 追加，保留 _KEEP 个）
- list_checkpoints(session_id)             枚举 checkpoint（resume picker 数据源）
- resume_view(session_id, cp_index=None)   回放视图：cp_index=None→全量最新；给 index→该时刻截断（时间旅行）
- hydrate_new_session(new_session_id, ...) A4' 回灌：蒸馏卡+前会话尾部摘要→system 消息注入新会话
- msg_persist_hook(session_id[, role, content]) 每条消息落库后调用；每 _EVERY 条节流自动快照（接线点用）
- verify_checkpoint(session_id[, cp_index])   校验指针：digest 吻合+指针有效（last_msg_id 在库）+链校验
"""
import os
import json
import time
import sqlite3
import hashlib

_KEEP = 10        # 每会话保留 checkpoint 数（LangGraph G8 坑内置 GC）
_EVERY = 5        # 每 N 条消息自动快照一次


def _enabled():
    return os.environ.get('ZF_SESS_CP', '1').strip().lower() not in ('0', 'false', 'no', 'off')


def _conn():
    """与 turn_tree.py 同款连接：优先 server/db.get_db()（真库 zf3d_chat.db）。
    测试可用 ZF_SESS_CP_DB 覆盖路径（指向 tmp 副本库，零生产污染）。"""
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
        # 兜底直连修正（alpha 2026-12-06）：生产 chat_history 在 private/db/zf3d_chat.db
        # （config.DB_CHAT_PATH 分库架构），不再错连 app.db（无 chat 表，写进去即丢）
        try:
            import config as _cfg
            return sqlite3.connect(_cfg.DB_CHAT_PATH, timeout=5)
        except Exception:
            return sqlite3.connect(os.path.abspath(os.path.join(
                os.path.dirname(os.path.abspath(__file__)), '..', 'private', 'db', 'zf3d_chat.db')))


def _meta_load(cur, sid):
    cur.execute("SELECT COALESCE(meta,'') FROM sessions WHERE id=?", (sid,))
    row = cur.fetchone()
    if not row:
        return None, 'session_not_found'
    try:
        m = json.loads(row[0]) if row[0] else {}
    except Exception:
        m = {}
    if not isinstance(m, dict):
        m = {}
    return m, None


def _meta_save(conn, sid, m):
    conn.execute("UPDATE sessions SET meta=? WHERE id=?",
                 (json.dumps(m, ensure_ascii=False), sid))
    conn.commit()


def snapshot_session(session_id, reason='auto'):
    """落一个 checkpoint 指针。返回 dict 或 {'ok':False,'error':...}。"""
    if not _enabled():
        return {'ok': False, 'error': 'disabled'}
    try:
        conn = _conn()
        cur = conn.cursor()
        m, err = _meta_load(cur, session_id)
        if err:
            conn.close()
            return {'ok': False, 'error': err}
        cur.execute("SELECT COUNT(*), COALESCE(MAX(id),0) FROM chat_history WHERE session_id=?",
                    (session_id,))
        cnt, last_id = cur.fetchone()
        cps = m.get('checkpoints') or []
        _ts = int(time.time() * 1000)
        _reason = str(reason)[:80]
        cp = {'ts': _ts, 'msg_count': int(cnt),
              'last_msg_id': int(last_id), 'reason': _reason,
              'digest': _cp_digest(_ts, int(cnt), int(last_id), _reason)}
        cps.append(cp)
        while len(cps) > _KEEP:      # 保留窗口 GC（防 meta 无限膨胀，对标 G8）
            cps.pop(0)
        m['checkpoints'] = cps
        _meta_save(conn, session_id, m)
        conn.close()
        # 溯源层：checkpoint 也落事件流（SQLite/JSONL 双层互证；失败不影响快照本体）
        try:
            import session_eventlog as _ev
            _ev.log_event(session_id, 'checkpoint', {
                'ts': cp['ts'], 'msg_count': cp['msg_count'],
                'last_msg_id': cp['last_msg_id'],
                'digest': cp.get('digest'), 'reason': cp['reason']})
        except Exception:
            pass
        return {'ok': True, 'checkpoint': cp, 'kept': len(cps)}
    except Exception as e:
        return {'ok': False, 'error': str(e)[:120]}


def list_checkpoints(session_id):
    """枚举该会话全部 checkpoint（resume picker 数据源）。失败返回 []。"""
    if not _enabled():
        return []
    try:
        conn = _conn()
        cur = conn.cursor()
        m, err = _meta_load(cur, session_id)
        conn.close()
        if err:
            return []
        return m.get('checkpoints') or []
    except Exception:
        return []


def resume_view(session_id, cp_index=None, limit=500):
    """时间旅行回放（只读）：cp_index=None→最新全量；给 checkpoint 序号→该时刻截断视图。
    返回 {ok, messages:[{id,role,head,created_at}], total, truncated_at} 或 {'ok':False,...}。
    配合 turn_tree.fork_session 使用：先 resume_view 预览切面，再 fork 续做（CC 分支语义）。"""
    if not _enabled():
        return {'ok': False, 'error': 'disabled'}
    try:
        conn = _conn()
        cur = conn.cursor()
        _, err = _meta_load(cur, session_id)  # 会话存在性校验（不存在→明确报错，对标 CC resume 语义）
        if err:
            conn.close()
            return {'ok': False, 'error': err}
        cut_id = None
        if cp_index is not None:
            cps = list_checkpoints(session_id)
            if not cps or cp_index < 0 or cp_index >= len(cps):
                conn.close()
                return {'ok': False, 'error': 'checkpoint_not_found'}
            cut_id = int(cps[cp_index]['last_msg_id'])
        if cut_id is None:
            cur.execute("SELECT id, role, substr(COALESCE(content,''),1,120), created_at "
                        "FROM chat_history WHERE session_id=? AND role!='__closed__' "
                        "ORDER BY id LIMIT ?", (session_id, int(limit)))
        else:
            cur.execute("SELECT id, role, substr(COALESCE(content,''),1,120), created_at "
                        "FROM chat_history WHERE session_id=? AND id<=? AND role!='__closed__' "
                        "ORDER BY id LIMIT ?", (session_id, cut_id, int(limit)))
        rows = cur.fetchall()
        cur.execute("SELECT COUNT(*) FROM chat_history WHERE session_id=? AND role!='__closed__'",
                    (session_id,))
        total = cur.fetchone()[0]
        conn.close()
        return {'ok': True, 'total': int(total),
                'truncated_at': cut_id,
                'messages': [{'id': r[0], 'role': r[1], 'head': r[2], 'ts': r[3]} for r in rows]}
    except Exception as e:
        return {'ok': False, 'error': str(e)[:120]}


def _latest_distill_cards(max_cards=2):
    """扫 private/记忆/会话沉淀/ 最新 N 张知识卡（session_distill 产物）。失败返回 []。"""
    base = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        'private', '记忆', '会话沉淀')
    out = []
    try:
        cands = []
        for root, _, files in os.walk(base):
            for f in files:
                if f.endswith('.md'):
                    p = os.path.join(root, f)
                    cands.append((os.path.getmtime(p), p))
        cands.sort(reverse=True)
        for _, p in cands[:max_cards]:
            with open(p, encoding='utf-8', errors='ignore') as fh:
                out.append(fh.read(1200))
    except Exception:
        pass
    return out


def hydrate_new_session(new_session_id, from_session_id=None, limit_chars=2000):
    """A4' 历史知识回灌：蒸馏卡 + 前会话尾部对话摘要 → 注入新会话一条 system 消息。
    from_session_id 为空时自动选最近活跃的旧会话。返回 {'ok':True,'chars':N,'sources':[...]}。"""
    if not _enabled():
        return {'ok': False, 'error': 'disabled'}
    try:
        conn = _conn()
        cur = conn.cursor()
        cur.execute("SELECT id FROM sessions WHERE id=?", (new_session_id,))
        if not cur.fetchone():
            conn.close()
            return {'ok': False, 'error': 'session_not_found'}
        # 选源会话：显式指定 > 最近更新的其他会话
        src = from_session_id
        if not src:
            cur.execute("SELECT id FROM sessions WHERE id!=? ORDER BY updated_at DESC LIMIT 1",
                        (new_session_id,))
            r = cur.fetchone()
            src = r[0] if r else None
        parts, sources = [], []
        # 源1：前会话尾部摘要（user/assistant 交替的最近 12 条，压成短摘要）
        if src:
            cur.execute("SELECT role, substr(COALESCE(content,''),1,200) FROM chat_history "
                        "WHERE session_id=? AND role IN ('user','assistant') "
                        "ORDER BY id DESC LIMIT 12", (src,))
            tail = list(reversed(cur.fetchall()))
            if tail:
                parts.append('【前会话 %s 尾部对话摘要】' % src)
                parts += ['%s: %s' % (r[0], r[1].replace('\n', ' ')) for r in tail]
                sources.append('chat_history:%s' % src)
        # 源2：最新蒸馏知识卡（session_distill 产物，跨会话长期记忆层）
        cards = _latest_distill_cards(2)
        for i, c in enumerate(cards):
            parts.append('【蒸馏知识卡 #%d】%s' % (i + 1, c))
            sources.append('distill_card:%d' % (i + 1))
        # 【源3 alpha 2026-12-06 组 collab_1796528977293_9982】压缩史回灌：
        # session_compact.hydrate_payload 文档声明本机制但原实现漏接线（孤儿 API）。
        # 现接通：新会话回灌时带上源会话最近压缩摘要——恢复后模型知道「聊过什么、压缩过什么」。
        if src:
            try:
                import session_compact as _sc
                _cb = _sc.hydrate_payload(src, k=3)
                if _cb:
                    parts.append(_cb)
                    sources.append('compact_history:%s' % src)
            except Exception:
                pass  # 压缩史缺席绝不阻断回灌主路径（降级纪律）
        text = '\n'.join(parts)[:int(limit_chars)]
        conn.close()
        if not text:
            return {'ok': False, 'error': 'nothing_to_hydrate'}
        # 回灌落库：role='system' 专有标记（前端可识别折叠；chat_history.role 为自由 TEXT）
        conn = _conn()
        conn.execute("INSERT INTO chat_history (session_id, role, content, created_at, model_id) "
                     "VALUES (?,?,?,?,?)",
                     (new_session_id, 'system', '[hydrate] ' + text, int(time.time() * 1000), 'checkpoint'))
        conn.commit()
        conn.close()
        return {'ok': True, 'chars': len(text), 'sources': sources, 'from_session': src}
    except Exception as e:
        return {'ok': False, 'error': str(e)[:120]}


def msg_persist_hook(session_id, role='', content='', db_id=0, created_at=None):
    """消息落库后钩子（api_dispatch_post 接线点）：①每条消息落事件流（溯源层）
    ②每 _EVERY 条节流自动快照。role/content/db_id/created_at 由接线点透传（db_id 缺省 0=旧调用兼容）。
    降级安全：任何异常静默吞掉，绝不影响消息主路径。"""
    if not _enabled():
        return
    try:
        # ① 事件溯源埋点：每条消息 → JSONL 事件流（双层持久化的第二层）
        try:
            import session_eventlog as _ev
            if content:
                _ev.record_msg(session_id, db_id, role, content, created_at)
        except Exception:
            pass
        # ② 节流快照（原有逻辑不动）
        conn = _conn()
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM chat_history WHERE session_id=? AND role!='__closed__'",
                    (session_id,))
        cnt = cur.fetchone()[0]
        conn.close()
        if cnt and cnt % _EVERY == 0:
            snapshot_session(session_id, reason='auto_every%d' % _EVERY)
    except Exception:
        pass


def verify_checkpoint(session_id, cp_index=None):
    """checkpoint 校验（本车道核心新增）：
    ①digest 自校验（防 meta 被手改/坏 JSON）；②指针有效性（last_msg_id 仍在库、
    msg_count 吻合——TTL 归档/误删会在此现形）；③事件流哈希链校验（防 JSONL 被截断篡改）。
    cp_index=None 校验全部。返回 {ok, checked, bad:[{cp_index, reason}], chain:{...}}。"""
    if not _enabled():
        return {'ok': False, 'error': 'disabled'}
    cps = list_checkpoints(session_id)
    if cp_index is not None and (cp_index < 0 or cp_index >= len(cps)):
        return {'ok': False, 'error': 'checkpoint_not_found', 'checked': 0, 'bad': []}
    targets = None  # （保留位：全量/单点选择已由下方生成器条件承担）
    checked, bad = 0, []
    try:
        conn = _conn()
        cur = conn.cursor()
        for i, cp in ((idx, c) for idx, c in enumerate(cps)
                      if cp_index is None or idx == cp_index):
            checked += 1
            # ① digest 自校验（无 digest 的旧指针视为 legacy 未校验，不算坏但单独报告）
            dg = cp.get('digest')
            if not dg:
                bad.append({'cp_index': i, 'reason': 'legacy_no_digest'})
                continue
            raw = '%s|%s|%s|%s' % (cp.get('ts'), cp.get('msg_count'),
                                   cp.get('last_msg_id'), str(cp.get('reason') or ''))
            want = hashlib.sha256(raw.encode('utf-8', 'ignore')).hexdigest()[:16]
            if dg != want:
                bad.append({'cp_index': i, 'reason': 'digest_mismatch'})
                continue
            # ② 指针有效性：last_msg_id 仍指向在库消息
            cur.execute("SELECT COUNT(*) FROM chat_history WHERE id=? AND session_id=?",
                        (cp.get('last_msg_id'), session_id))
            if not cur.fetchone()[0]:
                bad.append({'cp_index': i, 'reason': 'pointer_orphan(last_msg_id 不在库，疑被归档/误删)'})
                continue
            cur.execute("SELECT COUNT(*) FROM chat_history WHERE session_id=? AND id<=? "
                        "AND role!='__closed__'", (session_id, cp.get('last_msg_id')))
            if int(cur.fetchone()[0]) != int(cp.get('msg_count')):
                bad.append({'cp_index': i, 'reason': 'msg_count_drift'})
                continue
        conn.close()
    except Exception as e:
        return {'ok': False, 'error': str(e)[:120], 'checked': checked, 'bad': bad}
    # ③ 事件流链校验（eventlog 缺席不视为坏——可独立运行）
    chain = None
    try:
        import session_eventlog as _ev
        chain = _ev.verify_chain(session_id)
    except Exception:
        pass
    return {'ok': not any(b.get('reason') != 'legacy_no_digest' for b in bad),
            'checked': checked, 'bad': bad, 'chain': chain}


def _cp_digest(ts, msg_count, last_msg_id, reason):
    return hashlib.sha256(('%s|%s|%s|%s' % (ts, msg_count, last_msg_id,
                                            str(reason or ''))).encode('utf-8', 'ignore')).hexdigest()[:16]
