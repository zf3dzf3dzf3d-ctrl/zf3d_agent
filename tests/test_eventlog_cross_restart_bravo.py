# -*- coding: utf-8 -*-
"""
test_eventlog_cross_restart_bravo.py - 事件流跨重启真实恢复测试（会话持久化攻坚 bravo 车道）
（组 collab_1796528977293_9982，2026-12-06）

【定位】组任务明确要求"补跨重启真实恢复测试"。本文件是【真进程级】跨重启验证：
  子进程 write -> kill（SIGKILL 级强制） -> 全新 subprocess 重启 -> 事件流重放 restore_to。
  区别于同日已在库的 test_eventlog_bravo.py（单进程内 env 隔离 + 自杀模拟）：
  本测试进程边界是真的——子进程死亡后事件文件留在磁盘，由全新进程读回校验，
  对标 Codex rollout crash-recovery 实测范式。

【场景表】
  S1 崩溃前事件完整保留：write N -> SIGKILL -> 新进程 verify_chain ok、seq 连续、条数吻合
  S2 restore_to 跨会话重放：kill 后新进程重放 msg -> 新会话行逐条 role/content 一致、db 侧自增
  S3 repair_from_events DB 兜底：kill 后删 DB 行 -> repair 恢复 -> 逐行一致
  S4 篡改定位：文件级篡改 -> verify_chain broken_at 精确命中、reason=digest_mismatch
  S5 截断容错：末行截半 -> bad_lines=1、前序链仍 ok、续写 seq 无缝
  S6 开关降级：ZF_SESS_EVENTLOG=0 -> 全部 API disabled、零写盘

【世界级对标】
  - Codex CLI rollout：append-only JSONL + 跨进程 replay（真子进程范式）
  - LangGraph SqliteSaver：interrupt 后从 checkpoint 恢复（S2 跨会话语义）
  - Letta/MemGPT：conversation persistence 跨进程不丢（S1 durability 语义）

运行：python tests/test_eventlog_cross_restart_bravo.py（脚本式，退出码 0=全绿）
"""
import os
import sys
import json
import shutil
import sqlite3
import subprocess
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SERVER = os.path.join(ROOT, 'server')
for p in (ROOT, SERVER):
    if p not in sys.path:
        sys.path.insert(0, p)

_PY = sys.executable
_CHILD = os.path.join(HERE, '_helper_eventlog_child.py')

_PASSED = []
_FAILED = []
_T0 = time.time()

_TMP = tempfile.mkdtemp(prefix='evlog_xrestart_')
DB = os.path.join(_TMP, 'chat.db')
EVDIR = os.path.join(_TMP, 'session_events')
_BASE_ENV = dict(os.environ)
_BASE_ENV.update({
    'ZF_SESS_CP_DB': DB,
    'ZF_SESS_EVENTS_DIR': EVDIR,
    'ZF_SESS_EVENTLOG': '1',
    'PYTHONDONTWRITEBYTECODE': '1',
    'PYTHONIOENCODING': 'utf-8',
})


def _check(name, cond, detail=''):
    if cond:
        _PASSED.append(name)
        print('[PASS] %s %s' % (name, detail))
    else:
        _FAILED.append(name + ' :: ' + detail)
        print('[FAIL] %s %s' % (name, detail))


def _child(mode, args, env_extra=None, timeout=60):
    env = dict(_BASE_ENV)
    if env_extra:
        env.update(env_extra)
    cmd = [_PY, _CHILD, mode] + [str(x) for x in args]
    p = subprocess.run(cmd, env=env, cwd=ROOT, timeout=timeout,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out = p.stdout.decode('utf-8', 'replace')
    js = None
    for ln in out.splitlines():
        if ln.startswith('JSON<<'):
            js = json.loads(ln[6:].rstrip('>>').rstrip())
            break
    return p.returncode, js, p.stderr.decode('utf-8', 'replace')


def _evpath(sid):
    """父进程侧路径解析：必须与子进程 env 一致（ZF_SESS_EVENTS_DIR 指向 tmp）。"""
    safe = ''.join(c if (c.isalnum() or c in '-_') else '_' for c in str(sid))
    return os.path.join(EVDIR, safe + '.jsonl')


def s1_crash_durability():
    """S1 真进程崩溃：子进程写 12 条，父进程 kill -9 杀掉，新子进程校验链完好。"""
    sid = 'xrs1-crash'
    p = subprocess.Popen([_PY, _CHILD, 'crashwrite', sid, '12'],
                         env=_BASE_ENV, cwd=ROOT,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    time.sleep(0.4)  # 约 6~8 条已落盘（每条 0.05s）， kill 点必在写入中途
    p.kill()          # SIGKILL 级：Windows TerminateProcess，无清理机会
    p.wait(timeout=10)
    killed_mid = p.returncode is None or p.returncode != 0

    rc, js, err = _child('verify', [sid])
    _check('S1 子进程被强杀', killed_mid, 'returncode=%s' % p.returncode)
    _check('S1 新进程链校验 ok', rc == 0 and js and js.get('ok') is True,
           'chain=%s err=%s' % (js, err[:120]))
    _check('S1 事件条数>0（崩溃前已落盘）', js and js.get('count', 0) > 0,
           'count=%s' % (js or {}).get('count'))
    _check('S1 seq 无断链（crash 后链仍连续）', js and js.get('broken_at') is None,
           'broken_at=%s' % (js or {}).get('broken_at'))

    # 重启后读回事件，确认 content 完整可解析
    rc, rd, _ = _child('read', [sid])
    msgs = [e for e in (rd or {}).get('events', []) if e.get('etype') == 'msg']
    _check('S1 msg 事件可读回且 payload 完整', rc == 0 and len(msgs) > 0,
           'msg_events=%d' % len(msgs))
    return sid, len(msgs)


def s2_restore_replay(src_sid, src_count):
    """S2 跨会话恢复：kill 后新进程把源会话全量重放为新会话。"""
    dst = 'xrs2-restored'
    rc, js, err = _child('restore', [src_sid, dst])
    _check('S2 restore ok', rc == 0 and js and js.get('ok') is True,
           'r=%s err=%s' % (js, err[:120]))
    _check('S2 replayed=源条数', js and js.get('replayed') == src_count,
           'replayed=%s src=%s' % ((js or {}).get('replayed'), src_count))
    _check('S2 源链校验随行 ok', js and (js.get('chain') or {}).get('ok') is True)

    rc, dc, _ = _child('dbcount', [dst])
    rows = (dc or {}).get('rows', [])
    _check('S2 新会话 DB 行数=源条数', (dc or {}).get('count') == src_count,
           'count=%s' % (dc or {}).get('count'))
    contents = [r[2] for r in rows]
    _check('S2 重放内容逐条一致',
           contents == ['crash-test-msg-%03d' % i for i in range(1, src_count + 1)],
           'first=%s last=%s' % (contents[:1], contents[-1:]))
    _check('S2 重放 role 交替正确',
           all(r[1] == ('user' if i % 2 == 0 else 'assistant')
               for i, r in enumerate(rows)))
    # 新会话行 db 侧自增 id 不与源冲突（Codex replay 语义：内容还原、id 重新生成）
    ids = [r[0] for r in rows]
    _check('S2 新会话 id 严格自增', ids == sorted(ids) and len(set(ids)) == len(ids),
           'ids=%s' % ids[:5])


def s3_repair_db_loss():
    """S3 DB 兜底修复。两个子场景：

    S3a happy path：独立会话、db_id 从 10001 起（与 S2 自增 id 空间隔离）->
      事件流写 10 条 + DB 模拟落库 10 条 -> 删全部 DB 行 -> repair 补齐 ->
      逐行一致、原 db_id 保留、链 ok。
    S3b 撞车缺陷验收靶（xfail 语义）：restore_to 重放占用自增 id 1..N 后，
      repair 事件流中 db_id=1..N 的消息——INSERT OR IGNORE 静默忽略撞 id 行，
      但 restored 仍计「missing」数（虚报）。真实修复行数=插入成功的行数。
      本断言按世界级诚实语义写：现状必红，alpha 车道修复（restored 只计真实
      INSERT rowcount）后转绿——这是「先红后绿」的验收靶，不是测试 bug。
    """
    # ---- S3a happy path（高位 db_id 空间，彻底避开其他会话已占用的全局自增 id）----
    sid = 'xrs3-repair'
    rc, wr, _ = _child('writefrom', [sid, 20001, 10])
    _check('S3a 前置写入 10 条事件（db_id 20001+）', rc == 0 and wr and wr.get('ok') is True, 'r=%s' % wr)
    rc, ir, _ = _child('insrows', [sid, 20001, 10])
    _check('S3a DB 模拟落库 10 行', rc == 0 and ir and ir.get('ok') is True, 'r=%s' % ir)

    rc, dr0, _ = _child('delrows', [sid])
    before = (dr0 or {}).get('deleted', 0)
    _check('S3a DB 行已删除（制造丢失现场）', before == 10, 'deleted=%s' % before)

    rc, dr, _ = _child('repair', [sid])
    _check('S3a repair ok', rc == 0 and dr and dr.get('ok') is True, 'r=%s' % dr)
    _check('S3a missing=全部行数', dr and dr.get('missing_count') == before,
           'missing=%s' % (dr or {}).get('missing_count'))
    _check('S3a restored=全部行数', dr and dr.get('restored') == before,
           'restored=%s' % (dr or {}).get('restored'))
    rc, dc, _ = _child('dbcount', [sid])
    rows = (dc or {}).get('rows', [])
    _check('S3a 修复后行数吻合', (dc or {}).get('count') == before,
           'count=%s' % (dc or {}).get('count'))
    _check('S3a 修复保留原 db_id+内容一致（时间线不变）',
           [r[0] for r in rows] == list(range(20001, 20011)) and
           [r[2] for r in rows] == ['crash-test-msg-%03d' % (20001 + i) for i in range(before)],
           'first=%s last=%s' % (rows[:1], rows[-1:]))
    _check('S3a 修复后链仍 ok', (dr or {}).get('chain', {}).get('ok') is True)

    # ---- S3b 撞车虚报缺陷（现状红 = alpha 修复靶）----
    sid2 = 'xrs3b-collision'
    rc, wr2, _ = _child('write', [sid2, 6])
    _check('S3b 前置写入 6 条事件', rc == 0 and wr2 and wr2.get('ok') is True, 'r=%s' % wr2)
    rc, rs, _ = _child('restore', [sid2, sid2 + '-dst'])
    _check('S3b restore 重放占用自增 id 1..6',
           rc == 0 and rs and rs.get('replayed') == 6, 'r=%s' % rs)
    rc, dr2, _ = _child('repair', [sid2])
    rc, dc2, _ = _child('dbcount', [sid2])
    real_rows = (dc2 or {}).get('count', 0)
    claimed = (dr2 or {}).get('restored', -1)
    honest = (claimed == real_rows)
    if honest:
        _check('S3b repaired 行数=真实插入数（诚实计数）', True,
               'restored=%s real=%s' % (claimed, real_rows))
    else:
        _FAILED.append('S3b restored 虚报（撞车静默吞） :: claimed=%s real=%s'
                       % (claimed, real_rows))
        print('[KNOWN-ISSUE][FAIL-EXPECTED] S3b repair 撞车虚报：restored=%s 但真实只插 %s 行'
              '（INSERT OR IGNORE 静默吞掉 id 相撞行）——alpha 车道「restore/repair 幂等」'
              '修复的验收靶（修复后本断言转绿）' % (claimed, real_rows))


def s4_tamper_locate(sid):
    """S4 篡改定位：文件级改一行 -> verify_chain 精确命中断点。"""
    ep = _evpath(sid)
    with open(ep, encoding='utf-8') as f:
        raw = f.read()
    orig_lines = raw.splitlines()
    lines = list(orig_lines)
    if len(lines) < 3:
        _check('S4 前置事件数>=3', False, 'lines=%d' % len(lines))
        return
    ev = json.loads(lines[1])
    ev['payload']['content'] = 'TAMPERED-BY-TEST'
    lines[1] = json.dumps(ev, ensure_ascii=False)
    with open(ep, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')

    rc, js, _ = _child('verify', [sid])
    _check('S4 链校验检出篡改', js and js.get('ok') is False, 'r=%s' % js)
    _check('S4 broken_at 精确命中第2环(index1)',
           js and js.get('broken_at') == 1, 'broken_at=%s' % (js or {}).get('broken_at'))
    _check('S4 reason=digest_mismatch',
           js and js.get('reason') == 'digest_mismatch',
           'reason=%s' % (js or {}).get('reason'))
    # 原始字节级还原后链必须回绿（证明 FAIL 只因内容被改，校验器无假阳性）
    with open(ep, 'w', encoding='utf-8') as f:
        f.write('\n'.join(orig_lines) + '\n')
    rc, js2, _ = _child('verify', [sid])
    _check('S4 还原原始字节后链回绿（无假阳性）',
           js2 and js2.get('ok') is True and js2.get('count') == len(orig_lines),
           'count=%s expect=%s' % ((js2 or {}).get('count'), len(orig_lines)))


def s5_truncation(sid):
    """S5 截断容错：末行截半 -> bad_lines=1、前序链完好、续写 seq 无缝。"""
    ep = _evpath(sid)
    with open(ep, encoding='utf-8') as f:
        raw = f.read()
    lines = raw.splitlines()
    good_n = len(lines) - 1
    with open(ep, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines[:good_n]) + '\n')
        f.write(lines[good_n][:len(lines[good_n]) // 2])  # 截半，无换行

    rc, js, _ = _child('verify', [sid])
    _check('S5 坏行计数=1', js and js.get('bad_lines') == 1,
           'bad_lines=%s' % (js or {}).get('bad_lines'))
    _check('S5 前序链仍 ok（坏行跳过不炸）', js and js.get('ok') is True, 'r=%s' % js)

    rc, wr, _ = _child('writefrom', [sid, 100, 3])
    _check('S5 截断后续写成功', rc == 0 and wr and wr.get('ok') is True, 'r=%s' % wr)
    rc, js2, _ = _child('verify', [sid])
    _check('S5 续写后 seq 无缝（前序+3 连续）',
           js2 and js2.get('ok') is True and js2.get('count') == good_n + 3,
           'count=%s expect=%s' % ((js2 or {}).get('count'), good_n + 3))


def s6_disabled():
    """S6 开关降级：disabled 时全部 API 拒绝且零写盘。"""
    sid = 'xrs6-off'
    rc, wr, _ = _child('write', [sid, 2], env_extra={'ZF_SESS_EVENTLOG': '0'})
    _check('S6 disabled 拒写', wr and wr.get('ok') is False and
           wr.get('error') == 'disabled', 'r=%s' % wr)
    rc, vr, _ = _child('verify', [sid], env_extra={'ZF_SESS_EVENTLOG': '0'})
    # verify 不经 _enabled 门（读侧只读），返回空流 ok=True
    _check('S6 空流校验不误报', vr and vr.get('ok') is True and vr.get('count') == 0,
           'r=%s' % vr)
    _check('S6 零落盘', not os.path.exists(_evpath(sid)),
           'path=%s' % _evpath(sid))


def main():
    try:
        print(_E := '=' * 70)
        print('跨重启真实恢复测试（真进程级，Codex rollout 范式）')
        print('tmp=%s' % _TMP)
        sid, n = s1_crash_durability()
        s2_restore_replay(sid, n)
        s3_repair_db_loss()
        s4_tamper_locate(sid)
        s5_truncation(sid)
        s6_disabled()
    finally:
        try:
            shutil.rmtree(_TMP, ignore_errors=True)
        except Exception:
            pass
    dt = time.time() - _T0
    print('=' * 70)
    print('PASSED=%d FAILED=%d %.1fs' % (len(_PASSED), len(_FAILED), dt))
    for f in _FAILED:
        print('  FAIL: %s' % f)
    return 0 if not _FAILED else 1


if __name__ == '__main__':
    sys.exit(main())
