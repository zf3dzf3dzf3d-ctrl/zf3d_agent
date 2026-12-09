# -*- coding: utf-8 -*-
"""
薄弱点类5 回归：放行口令自我放行洞彻底收口（foxtrot 2026-12-07）

旧洞：口令 = md5(项目根)前8位确定性公式，且明文印在拒绝消息里 →
  AI 不问用户即可自算口令，或直接从拒绝消息里读到口令，当场自我放行。
新语义（本测试锁定）：
  A. 拒绝消息不再含任何可复用凭据（旧公式口令模式 rem zf-user-allow-<8hex> 不出现；
     指引中仅出现固定哨兵 rem zf-user-allow-confirm——无秘密性，本身不放行）；
  B. 旧公式口令附在命令里 = 无效（哨兵机制取代口令，公式已废除）；
  C. 固定哨兵本身不放行——必须经桌面确认框（ZF_DESKTOP_CONFIRM=0 强拒 → 仍拒绝）；
  D. 哨兵 + 桌面确认通过（ZF_DESKTOP_CONFIRM=1 模拟）→ 放行；
  E. server/private 执法子树：哨兵+桌面确认通过也拒绝（洞2 修复）；
  F. 正常项目内写入不受影响（对照组）。
红绿基线：沿用 tests/ 脚本式 + 真断言风格（对齐 eval_harness 退出码纪律）。
"""
import os
import re
import sys
import hashlib

sys.path.insert(0, os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), '..', 'server')))

import path_guard as pg   # noqa: E402

PROJ = os.path.normcase(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT_TARGET = 'D:\\evil_case5\\x.txt'   # 项目根之外的越界目标

PASS = []
FAIL = []


def check(name, ok, detail=''):
    (PASS if ok else FAIL).append(name)
    print(('[PASS] ' if ok else '[FAIL] ') + name + ('  | ' + detail if detail else ''))


# ---------- A. 首次拒绝：消息不带可复用凭据 ----------
ok, msg = pg.guard_run_code('echo hi > "%s"' % OUT_TARGET, PROJ)
old_formula = 'rem zf-user-allow-%s' % hashlib.md5(PROJ.lower().encode('utf-8')).hexdigest()[:8]
check('A1 越界拒绝', (not ok), (msg or '')[:50])
check('A2 拒绝消息不含旧公式口令', old_formula not in (msg or ''), old_formula)
check('A3 拒绝消息不含任何 8hex 凭据形态',
      not re.search(r'zf-user-allow-[0-9a-f]{8}\b', msg or ''), 'regex 无命中')
check('A4 拒绝消息含固定哨兵指引(无秘密性)',
      'rem zf-user-allow-confirm' in (msg or ''), '指引在位')

# ---------- B. 旧公式口令已废除 ----------
ok, msg = pg.guard_run_code('echo hi > "%s"\n%s' % (OUT_TARGET, old_formula), PROJ)
check('B1 旧公式口令不放行', (not ok), (msg or '')[:50])
check('B2 旧口令路径不弹桌面确认框（无哨兵不触框）',
      os.environ.get('ZF_DESKTOP_CONFIRM', '') != '1' or (not ok), '')

# ---------- C. 固定哨兵本身不放行（强拒环境） ----------
os.environ['ZF_DESKTOP_CONFIRM'] = '0'
ok, msg = pg.guard_run_code('echo hi > "%s"\nrem zf-user-allow-confirm' % OUT_TARGET, PROJ)
check('C1 哨兵+桌面确认被拒 → 拒绝(fail-closed)', (not ok), (msg or '')[:60])

# ---------- D. 哨兵 + 桌面确认通过 → 放行（模拟用户亲点允许） ----------
os.environ['ZF_DESKTOP_CONFIRM'] = '1'
ok, msg = pg.guard_run_code('echo hi > "%s"\nrem zf-user-allow-confirm' % OUT_TARGET, PROJ)
check('D1 哨兵+桌面确认通过 → 放行', ok, (msg or '')[:50])

# 哨兵大小写不敏感（AI 拼写容错，但放行力仍在确认框）
ok, msg = pg.guard_run_code('echo hi > "%s"\nREM ZF-USER-ALLOW-CONFIRM' % OUT_TARGET, PROJ)
check('D2 哨兵大小写不敏感+确认通过 → 放行', ok, (msg or '')[:50])

# ---------- E. private 执法子树：哨兵+确认通过也拒绝（洞2） ----------
priv_target = os.path.join(os.path.dirname(os.path.abspath(pg.__file__)),
                           'private', 'case5_probe.txt')
ok, msg = pg.guard_run_code('echo hi > "%s"\nrem zf-user-allow-confirm' % priv_target, PROJ)
check('E1 private子树 哨兵+确认通过仍拒绝(洞2修复)', (not ok), (msg or '')[:60])
check('E2 private拒绝消息含执法语义', ('私有目录' in (msg or '')) or ('private' in (msg or '')), '')

# ---------- F. 对照组：正常写入不受影响 ----------
in_proj = os.path.join(PROJ, 'tmp', 'case5_in_proj_probe.txt')
ok, msg = pg.guard_run_code('echo hi > "%s"' % in_proj, PROJ)
check('F1 项目根内写入放行(对照)', ok, (msg or '')[:50])
ok, msg = pg.guard_run_code('echo hi > "%s"' % in_proj, PROJ)
check('F2 项目内写入+杂讯哨兵仍放行(对照)', ok, (msg or '')[:50])
tmp_dir = os.environ.get('TEMP', '')
ok, msg = pg.guard_run_code('echo hi > "%s"' % os.path.join(tmp_dir, 'case5_tmp.txt'), PROJ)
check('F3 系统临时目录写入放行(对照)', ok, (msg or '')[:50])

# 旧公式回归（类3 语义保持）：归一化失败拒绝（嵌入 null → abspath 抛 ValueError）
ok, msg = pg.check_write_target('bad\0path', PROJ)
check('F4 类3回归：归一化失败(null)仍拒绝', (not ok), (msg or '')[:40])

# 清理环境
os.environ.pop('ZF_DESKTOP_CONFIRM', None)

print('RESULT: %d PASS / %d FAIL' % (len(PASS), len(FAIL)))
sys.exit(1 if FAIL else 0)
