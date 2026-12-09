# -*- coding: utf-8 -*-
"""
_helper_eventlog_child.py - 事件流跨重启/压力测试的子进程 worker（bravo 2026-12-06）
文件名不以 test_ 开头，pytest 不收集；由测试父进程以 subprocess 调用：
    python _helper_eventlog_child.py <mode> [args...]

env（父进程注入）：
  ZF_SESS_CP_DB       测试用 sqlite 库路径（eventlog 的 DB 侧真源）
  ZF_SESS_EVENTS_DIR  测试用事件 JSONL 目录
  ZF_SESS_EVENTLOG    开关（默认 1）
  PYTHONDONTWRITEBYTECODE=1  PYTHONIOENCODING=utf-8

输出协议：结果 JSON 单行打印为  JSON<<{...}>>  （父进程按前缀解析）。

modes:
  write <sid> <n>               写 n 条 msg（db_id=1..n，逐条独立 open/close）
  writefrom <sid> <start> <n>   同上但 db_id 从 start 起（续写/并发用）
  crashwrite <sid> <n>          同 write，每条后 sleep 0.05s（父进程中途 kill 用）
  verify <sid>                  打印 verify_chain JSON
  restore <src> <dst>           restore_to dry_run=False，打印 JSON
  repair <sid>                  repair_from_events dry_run=False，打印 JSON
  catchup <sid>                 catch_up，打印 JSON
  read <sid>                    打印 read_events JSON（精简 payload）
  dbcount <sid>                 打印该会话 chat_history 行数与全部行
"""
import os
import sys
import json
import time

SERVER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'server')
if SERVER not in sys.path:
    sys.path.insert(0, SERVER)

import session_eventlog as el  # noqa: E402


def _out(obj):
    sys.stdout.write('JSON<<' + json.dumps(obj, ensure_ascii=False, default=str) + '>>\n')
    sys.stdout.flush()


def _msg(sid, db_id):
    return el.record_msg(sid, db_id,
                         'user' if db_id % 2 == 1 else 'assistant',
                         'crash-test-msg-%03d' % db_id,
                         1700000000000 + db_id - 1)


def _write_range(sid, start, n, slow=False):
    for i in range(n):
        r = _msg(sid, start + i)
        if not r.get('ok'):
            _out({'ok': False, 'error': r.get('error'), 'at': i, 'written_before_fail': i})
            return 2
        if slow:
            time.sleep(0.05)
    _out({'ok': True, 'written': n, 'first_db_id': start})
    return 0


def main():
    mode = sys.argv[1]
    a = sys.argv[2:]

    if mode == 'write':
        return _write_range(a[0], 1, int(a[1]))
    if mode == 'writefrom':
        return _write_range(a[0], int(a[1]), int(a[2]))
    if mode == 'crashwrite':
        return _write_range(a[0], 1, int(a[1]), slow=True)



    if mode == 'bigwrite':
        # 大 payload 写入（压测封顶用）：content 为 kb KB 的填充块
        sid, start, n, kb = a[0], int(a[1]), int(a[2]), int(a[3])
        pad = 'X' * (kb * 1024)
        for i in range(n):
            r = el.record_msg(sid, start + i,
                              'user' if (start + i) % 2 == 1 else 'assistant',
                              'big-%s' % pad, 1700000000000 + start + i - 1)
            if not r.get('ok'):
                _out({'ok': False, 'error': r.get('error'), 'at': i,
                      'written_before_fail': i})
                return 2
        _out({'ok': True, 'written': n})
        return 0

    if mode == 'verify':
        _out(el.verify_chain(a[0]))
        return 0
    if mode == 'restore':
        _out(el.restore_to(a[0], a[1], dry_run=False))
        return 0
    if mode == 'repair':
        _out(el.repair_from_events(a[0], dry_run=False))
        return 0
    if mode == 'catchup':
        _out(el.catch_up(a[0]))
        return 0
    if mode == 'read':
        r = el.read_events(a[0])
        r['events'] = [{'seq': e.get('seq'), 'etype': e.get('etype'),
                        'payload': e.get('payload')} for e in r.get('events', [])]
        _out(r)
        return 0
    if mode == 'dbcount':
        conn = el._conn()
        cur = conn.cursor()
        cur.execute('SELECT COUNT(*) FROM chat_history WHERE session_id=?', (a[0],))
        n = cur.fetchone()[0]
        cur.execute('SELECT id, role, content FROM chat_history WHERE session_id=? ORDER BY id', (a[0],))
        rows = [list(r) for r in cur.fetchall()]
        conn.close()
        _out({'ok': True, 'count': n, 'rows': rows})
        return 0

    if mode == 'delrows':
        conn = el._conn()
        cur = conn.cursor()
        cur.execute('SELECT COUNT(*) FROM chat_history WHERE session_id=?', (a[0],))
        before = cur.fetchone()[0]
        cur.execute('DELETE FROM chat_history WHERE session_id=?', (a[0],))
        conn.commit()
        conn.close()
        _out({'ok': True, 'deleted': before})
        return 0

    if mode == 'insrows':
        # 模拟「消息曾落库」：按 db_id 原样插入（repair 丢失现场的构造步骤）
        sid, start, n = a[0], int(a[1]), int(a[2])
        conn = el._conn()
        cur = conn.cursor()
        for i in range(n):
            cur.execute('INSERT OR IGNORE INTO chat_history '
                        '(id, session_id, role, content, created_at, model_id) '
                        'VALUES (?,?,?,?,?, ?)',
                        (start + i, sid,
                         'user' if (start + i) % 2 == 1 else 'assistant',
                         'crash-test-msg-%03d' % (start + i),
                         1700000000000 + start + i - 1, 'test'))
        conn.commit()
        conn.close()
        _out({'ok': True, 'inserted_upto': start + n - 1})
        return 0

    if mode == 'dbmaxid':
        conn = el._conn()
        cur = conn.cursor()
        cur.execute('SELECT COALESCE(MAX(id),0) FROM chat_history')
        mx = cur.fetchone()[0]
        conn.close()
        _out({'ok': True, 'max_id': mx})
        return 0

    _out({'ok': False, 'error': 'unknown_mode:' + mode})
    return 2


if __name__ == '__main__':
    sys.exit(main())
