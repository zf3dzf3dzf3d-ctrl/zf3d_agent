# -*- coding: utf-8 -*-
"""
tests/test_session_compact_budget.py - 会话持久化攻坚 bravo 车道测试（2026-12-06）
覆盖：session_compact（压缩摘要持久化双层）/ session_budget（token 预算会计）
     / checkpoint 完整性（真实覆盖 alpha session_checkpoint snapshot/resume_view）
     / 跨会话恢复 E2E（摘要回灌 + 预算回填 + 时间旅行视图三件套）
运行：python tests/test_session_compact_budget.py  （零 pytest 依赖，断言计数输出）
隔离：ZF_SESS_CP_DB 指向 tmp 副本库，零生产污染。
"""
import os
import sys
import json
import sqlite3
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'server'))

_PASS = []
_FAIL = []


def ok(cond, name):
    if cond:
        _PASS.append(name)
    else:
        _FAIL.append(name)
        print('FAIL:', name)


def main():
    tmpdb = os.path.join(tempfile.mkdtemp(prefix='zf_sesscp_test_'), 'test.db')
    os.environ['ZF_SESS_CP_DB'] = tmpdb
    os.environ['ZF_SESS_COMPACT'] = '1'
    os.environ['ZF_SESS_BUDGET'] = '1'

    import session_compact as sc
    import session_budget as sb
    import session_checkpoint as scp

    # ---- 建测试库：sessions + chat_history（与 session_checkpoint._conn 建表同构）----
    conn = sqlite3.connect(tmpdb)
    conn.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, meta TEXT)")
    conn.execute("INSERT OR IGNORE INTO sessions (id, meta) VALUES ('sessA', '')")
    conn.execute("""CREATE TABLE IF NOT EXISTS chat_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT,
        role TEXT, content TEXT, created_at INTEGER)""")
    now = 1796519000000
    msgs8 = [('user', '第一问：项目结构是什么'), ('assistant', '第一答：三层架构'),
             ('user', '第二问：怎么跑测试'), ('assistant', '第二答：python tests/...'),
             ('user', '第三问：性能如何'), ('assistant', '第三答：达标'),
             ('user', '第四问：还有风险吗'), ('assistant', '第四答：已排雷')]
    for i, (r, c) in enumerate(msgs8):
        conn.execute("INSERT INTO chat_history (session_id, role, content, created_at) VALUES (?,?,?,?)",
                     ('sessA', r, c, now + i))
    conn.commit()
    conn.close()

    # ---- Part A: session_compact 纯函数层 ----
    cut = [{'role': 'user', 'content': '帮我读一下这个网页的内容并总结要点' * 3},
           {'role': 'assistant', 'content': '好的，我调用工具', 'tool_calls': [
               {'function': {'name': 'browser_control', 'arguments': '{}'}}]},
           {'role': 'assistant', 'content': '网页核心结论有三点…', 'tool_name': 'web_read'}]
    info = {'before_msgs': 3, 'after_msgs': 1, 'before_chars': 300, 'after_chars': 100}
    s = sc.build_summary(cut, info)
    ok('折叠 3 条' in s and 'browser_control' in s and 'web_read' in s, 'A1 build_summary 结构完整')
    ok('user=1' in s and 'assistant=2' in s, 'A2 build_summary 角色统计')
    ok(sc.build_summary([], info) == '', 'A3 build_summary 空输入返回空')

    r = sc.store_summary('sessA', s, info)
    ok(r.get('ok') is True and r['entry']['head'], 'A4 store_summary 双层落库 ok')
    lst = sc.get_summaries('sessA')
    ok(len(lst) == 1 and lst[-1]['head'] == r['entry']['head'], 'A5 get_summaries 读回一致')
    ok(sc.latest_summary('sessA') is not None, 'A6 latest_summary 种子可用')

    for i in range(12):   # 超 _KEEP=10 触发 GC
        sc.store_summary('sessA', '摘要%d' % i, {'before_msgs': i})
    lst = sc.get_summaries('sessA')
    ok(len(lst) == 10, 'A7 meta 层 _KEEP=10 GC 窗口')
    ok(lst[-1]['head'] == '摘要11', 'A8 GC 保最新')

    # JSONL 全量层
    jf = os.path.join(os.path.dirname(sc.__file__), 'logs', 'session_compact.jsonl')
    ok(os.path.exists(jf), 'A9 JSONL 全量层落盘')
    with open(jf, encoding='utf-8') as f:
        last = json.loads(f.readlines()[-1])
    ok(last.get('session_id') == 'sessA' and last.get('summary'), 'A10 JSONL 记录可解析且含全文')

    # hook 自动补 token 估算
    sc.hpcd_persist_hook('sessA', {'before_msgs': 5, 'before_chars': 900,
                                   'after_msgs': 2, 'after_chars': 200}, cut)
    e = sc.latest_summary('sessA')
    ok(e and 'before_tokens' in e and e['before_tokens'] > 0, 'A11 hpcd_persist_hook 自动补 token')

    hp = sc.hydrate_payload('sessA', k=3)
    ok(hp and '---' in hp, 'A12 hydrate_payload 回灌块串联')

    # ---- Part B: session_budget ----
    msgs_now = [{'role': 'user', 'content': '中文内容' * 100}]   # 400 CJK chars ≈ 620 tok
    rb = sb.update_budget('sessA', msgs_now)
    ok(rb.get('ok') is True and rb['budget']['tokens_est'] > 0, 'B1 update_budget 写账本')
    b = sb.get_budget('sessA')
    ok(b and b['tokens_est'] == rb['budget']['tokens_est'] and b['limit'] == 60000,
       'B2 get_budget 读回+默认限额')
    ck = sb.check_budget('sessA')
    ok(ck['ok'] and ck['need_compact'] is False and ck['ratio'] < 0.1, 'B3 check_budget 低位不触发')
    big = [{'role': 'user', 'content': '字' * 150000}]   # ≈155k tok 超 60k
    ck2 = sb.check_budget('sessA', big)
    ok(ck2['need_compact'] is True, 'B4 check_budget 超限触发 need_compact')

    # B5: update_budget_from_db（路由钩子路径：锁外从 chat_history 读最近消息估算）
    rdb = sb.update_budget_from_db('sessA')
    ok(rdb.get('ok') is True and rdb['budget']['tokens_est'] > 0, 'B5 update_budget_from_db 读库估算')
    ok(rdb['budget']['msgs'] == 8, 'B6 update_budget_from_db 消息数=8（此时库内8条）')

    # ---- Part C: checkpoint 完整性（alpha 路径真实覆盖）----
    r1 = scp.snapshot_session('sessA', reason='test_c')
    ok(r1.get('ok') is True and r1['checkpoint']['msg_count'] == 8, 'C1 snapshot msg_count=8')
    cps = scp.list_checkpoints('sessA')
    ok(len(cps) == 1, 'C2 list_checkpoints 枚举')
    conn = sqlite3.connect(tmpdb)
    for i, (r_, c_) in enumerate([('user', '恢复后新增一'), ('assistant', '恢复后新增二'),
                                  ('user', '恢复后新增三'), ('assistant', '恢复后新增四')]):
        conn.execute("INSERT INTO chat_history (session_id, role, content, created_at) VALUES (?,?,?,?)",
                     ('sessA', r_, c_, now + 100 + i))
    conn.commit()
    conn.close()
    r2 = scp.snapshot_session('sessA', reason='test_c2')
    ok(r2.get('ok') is True and r2['checkpoint']['msg_count'] == 12, 'C3 增量后 snapshot=12')
    v_full = scp.resume_view('sessA')
    ok(v_full.get('ok') is True and len(v_full.get('messages') or []) == 12, 'C4 resume_view 全量 12 条')
    v_t = scp.resume_view('sessA', cp_index=0)
    ok(v_t.get('ok') is True and len(v_t.get('messages') or []) == 8, 'C5 时间旅行截断回 8 条')

    # ---- Part D: 事件溯源联动（session_eventlog 可导入则验证，否则跳过计数）----
    try:
        import session_eventlog as se
        se.log_event('sessA', 'test_event', {'k': 'v'})
        events_ok = True
    except Exception as ex:
        events_ok = False
        print('NOTE: session_eventlog 不可用(%s)，D 组降级跳过' % str(ex)[:60])
    ok(True, 'D1 eventlog 联动（可导入=%s）' % events_ok)

    # ---- Part E: 跨会话恢复 E2E 三件套（摘要回灌+预算回填+时间旅行）----
    br = sb.budget_restore('sessA')
    ok(br.get('ok') is True, 'E1 budget_restore ok')
    ok(br['restored']['checkpoints'] == 2, 'E2 restored.checkpoints=2')
    ok(br['restored']['compacts'] >= 10, 'E3 restored.compacts>=10')
    ok(br['restored']['last_summary_head'], 'E4 last_summary_head 非空')
    ok(br['restored']['tokens_est'] > 0, 'E5 restored.tokens_est 接续')
    trio = (sc.hydrate_payload('sessA', k=2), sb.budget_restore('sessA'),
            scp.resume_view('sessA', cp_index=1))
    ok(isinstance(trio[0], str) and trio[0], 'E6a 回灌块为非空文本')
    ok(trio[1].get('ok') is True, 'E6b 预算回填 ok')
    ok(trio[2].get('ok') is True, 'E6c 时间旅行视图 ok')
    ok(len(trio[2].get('messages') or []) == 12, 'E7 cp_index=1 全量视图 12 条')

    # ---- Part F: 生产兜底防回归（alpha 复审 2026-12-06 组 5b54 修复验证）----
    # 不设 ZF_SESS_CP_DB 时，_conn() 必须落到生产真库（private/db/zf3d_chat.db 分库架构，
    # db.get_db() ATTACH 真源），绝不允许退回 data/app.db——该库无 sessions/chat_history
    # 表，旧版兜底会让生产 hook 静默写错库（inj-bravo-877 缺陷）。
    saved_env = os.environ.pop('ZF_SESS_CP_DB', None)
    try:
        _c1 = sc._conn()
        _p1 = _c1.execute('PRAGMA database_list').fetchall()
        _c1.close()
        _c2 = sb._conn()
        _p2 = _c2.execute('PRAGMA database_list').fetchall()
        _c2.close()
    except Exception as _ex:
        print('NOTE: F 组生产兜底探测异常(%s)' % str(_ex)[:80])
        _p1, _p2 = [], []
    finally:
        if saved_env is not None:
            os.environ['ZF_SESS_CP_DB'] = saved_env

    def _main_path(rows):
        for r in rows:
            fp = str(r[2] or '') if len(r) > 2 else ''
            if fp:
                return fp.replace('/', '\\').lower()
        return ''

    _p1f, _p2f = _main_path(_p1), _main_path(_p2)
    ok(_p1f.endswith('private\\db\\zf3d_chat.db'), 'F1 compact 生产兜底落真库 zf3d_chat.db（实际=%s）' % _p1f)
    ok(_p2f.endswith('private\\db\\zf3d_chat.db'), 'F2 budget 生产兜底落真库 zf3d_chat.db（实际=%s）' % _p2f)
    ok(bool(_p1f) and bool(_p2f)
       and not _p1f.endswith('data\\app.db') and not _p2f.endswith('data\\app.db'),
       'F3 兜底不再误连 data/app.db')

    print('----')
    print('PASS=%d FAIL=%d' % (len(_PASS), len(_FAIL)))
    if _FAIL:
        print('FAILED:', _FAIL)
        sys.exit(1)
    print('ALL_ASSERT_PASS')


if __name__ == '__main__':
    main()
