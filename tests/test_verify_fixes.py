# -*- coding: utf-8 -*-
# [收敛共识② 2026-12-03 bravo] 自 tmp/verify_fixes.py 收编入回归套件（内容原样，相对路径按 cwd=项目根 设计）。
# 单跑：python\python.exe -X utf8 tests/test_verify_fixes.py   （工作目录必须是项目根）
# 全套：python\python.exe -X utf8 tests/run_regression_all.py
"""临时：B-01~B-04 四修复的行为级验证。用完即删。
断言源码形态 + B-03 用真实 SQLite 双连接对照实验证明锁行为。"""
import io
import re
import sqlite3
import sys

BASE = r'E:\朱峰智能体无限\朱峰智能体无限_6.3.0'
ok_all = True

def check(name, cond, detail=''):
    global ok_all
    print(('PASS' if cond else 'FAIL'), '|', name, ('| ' + detail if detail else ''))
    if not cond:
        ok_all = False

def src(rel):
    with io.open(BASE + '\\' + rel, encoding='utf-8') as f:
        return f.read()

# ---------- B-01: swarm_pipeline 阶段2 条件返回 ----------
s = src(r'server\swarm_pipeline.py')
# return 3 必须在 if decision_gate 块内（缩进8），其后必须有缩进4的 return 0
m3 = re.search(r"\n        return 3, report, plans, verdict, _skip_planning", s)
m0 = re.search(r"\n    return 0, report, plans, verdict, _skip_planning", s)
check('B-01 return3 在条件块内(缩进8)', bool(m3))
check('B-01 存在缩进4的 return0 继续后续阶段', bool(m0))
if m3 and m0:
    check('B-01 return0 在 return3 之后', m0.start() > m3.start())

# ---------- B-02: _restore_or_skip 补 return ----------
s2 = src(r'server\hot_reload.py')
fn = re.search(r"def _restore_or_skip\(self.*?(?=\n    def )", s2, re.S)
body = fn.group(0) if fn else ''
check('B-02 _restore_or_skip 含 return _critical_ok', 'return _critical_ok' in body)
check('B-02 编排器仍用 if _critical_ok 驱动 _rebuild_handler',
      '_critical_ok = self._restore_or_skip' in s2 and 'if _critical_ok:' in s2)

# ---------- B-03: cleanup_agent_turns 无条件 commit ----------
s3 = src(r'server\db.py')
fn3 = re.search(r"def cleanup_agent_turns\(\):.*?(?=\ndef |\nclass )", s3, re.S)
b3 = fn3.group(0) if fn3 else ''
check('B-03 commit 在 rowcount 判断之外（无条件收尾）',
      'conn.commit()  # 无条件提交' in b3)
check('B-03 except 有 rollback 兜底', 'conn.rollback()' in b3)
check('B-03 rowcount 仅用于日志', 'if cur.rowcount > 0:' in b3 and '_dbg' in b3.split('conn.commit()  # 无条件提交')[1])

# ---------- B-03 行为对照：0行DELETE不commit → 写锁卡死；commit后恢复 ----------
demo = BASE + r'\tmp\b03_demo.db'
try:
    import os
    if os.path.exists(demo):
        os.remove(demo)
    a = sqlite3.connect(demo, timeout=0.3)
    b = sqlite3.connect(demo, timeout=0.3)
    a.execute('CREATE TABLE t(id INTEGER PRIMARY KEY, v TEXT)')
    a.execute("INSERT INTO t VALUES (1,'x')")
    a.commit()
    # 复现原 bug：0 行 DELETE 开启隐式事务且不收尾
    a.execute('DELETE FROM t WHERE id=999')
    try:
        b.execute("INSERT INTO t VALUES (2,'y')")  # busy_timeout=0.3s
        b.commit()
        check('B-03 对照：0行DELETE不commit 时另一连接可写(不应发生)', False, '意外成功')
    except sqlite3.OperationalError as e:
        check('B-03 对照：0行DELETE不commit 时另一连接写被锁(复现原bug)', 'locked' in str(e).lower() or 'busy' in str(e).lower(), str(e)[:60])
    # 修复语义：无条件 commit 后锁释放
    a.commit()
    b.execute("INSERT INTO t VALUES (2,'y')")
    b.commit()
    check('B-03 对照：commit 后另一连接写成功(修复语义生效)', True)
    a.close(); b.close()
finally:
    try:
        os.remove(demo)
    except Exception:
        pass

# ---------- B-04: force_recover 双事件唤醒 ----------
s4 = src(r'server\chat_gate.py')
fn4 = re.search(r"def force_recover\(ticket.*?(?=\ndef |\nclass )", s4, re.S)
b4 = fn4.group(0) if fn4 else ''
check('B-04 _evt 被接住而非直接丢弃', "http_evt = info.pop('_evt', None)" in b4)
check('B-04 done_evt 照常唤醒车道worker', 'if done_evt:' in b4 and 'done_evt.set()' in b4)
check('B-04 http_evt 单独 set 唤醒HTTP等待方', 'if http_evt:' in b4 and 'http_evt.set()' in b4)

print('\n==>', 'ALL_FIX_CHECKS_PASSED' if ok_all else 'SOME_CHECKS_FAILED')
sys.exit(0 if ok_all else 1)
