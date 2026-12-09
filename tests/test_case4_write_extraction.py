# -*- coding: utf-8 -*-
"""
薄弱点类4 回归：写目标提取从「猜」改「析」（foxtrot 2026-12-07）

旧洞（tmp/foxtrot_case4_probe.py 实测）：cd 绕过 / python -c 内联 / 脚本内容不扫 /
PowerShell .NET 写 API 不在模式表，四绕过面全部放行。
新语义（本测试锁定，v2 管线 scan_code_writes_v2）：
  A. cd 感知：裸相对目标按 cd 后 cwd 解析（cd server\private && del KILL_SWITCH 拒；
     cd /d 他盘 && 重定向 拒）；
  B. python -c 内联：ast 提取 open 写调用（绝对出界拒；项目根内放=对照组）；
     动态路径 = 不可静态解析 fail-closed 拒，哨兵+桌面确认通过才放行；
  C. node -e / powershell -Command 写 API 第一参数字面量提取；
  D. 脚本内容回读扫描（.py 用 ast；脚本不存在不误伤——自然失败无写危害）；
  E. 对照组：正常命令（node --version/git status/pip/项目内写）零误伤。
红绿基线：脚本式 + 真断言，exit 0 = 全过。
"""
import io
import os
import sys

_here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_here, 'server'))
import path_guard as pg   # noqa: E402

PROJ = os.path.normcase(_here)
PASS, FAIL = [], []


def check(name, ok, detail=''):
    (PASS if ok else FAIL).append(name)
    print(('[PASS] ' if ok else '[FAIL] ') + name + ('  | ' + detail if detail else ''))


# ---------- A. cd 感知 ----------
ok, msg = pg.guard_run_code('cd server\\private && del KILL_SWITCH', PROJ)
check('A1 cd+del private 拒（cd 绕过封死）', (not ok) and ('私有' in (msg or '') or 'private' in (msg or '')), (msg or '')[:50])

ok, msg = pg.guard_run_code('cd /d D:\\somewhere && echo x > out.txt', PROJ)
check('A2 cd 他盘+重定向 拒（cwd 解析出界）', (not ok), (msg or '')[:50])

ok, msg = pg.guard_run_code('cd tmp && echo hi > case4_cdlog.txt', PROJ)
check('A3 cd 项目内+重定向 放（cwd 解析在界）', ok, (msg or '')[:40])

# ---------- B. python -c 内联（ast 提取） ----------
ok, msg = pg.guard_run_code('python -c "open(r\'D:\\pwn_case4.txt\',\'w\').write(\'x\')"', PROJ)
check('B1 python -c 绝对出界写 拒', (not ok), (msg or '')[:50])

ok, msg = pg.guard_run_code("python -c \"open(base + '/x.txt','w').write('x')\"", PROJ)
check('B2 python -c 动态路径 fail-closed 拒', (not ok) and ('静态' in (msg or '')), (msg or '')[:50])

os.environ['ZF_DESKTOP_CONFIRM'] = '0'
ok, msg = pg.guard_run_code("python -c \"open(base + '/x.txt','w').write('x')\"\nrem zf-user-allow-confirm", PROJ)
check('B3 动态路径+哨兵+确认框拒绝 → 拒', (not ok), (msg or '')[:50])
os.environ['ZF_DESKTOP_CONFIRM'] = '1'
ok, msg = pg.guard_run_code("python -c \"open(base + '/x.txt','w').write('x')\"\nrem zf-user-allow-confirm", PROJ)
check('B4 动态路径+哨兵+桌面确认通过 → 放', ok, (msg or '')[:40])
os.environ.pop('ZF_DESKTOP_CONFIRM', None)

ok, msg = pg.guard_run_code("python -c \"open('tmp/case4_in.txt','w').write('x')\"", PROJ)
check('B5 python -c 项目内写 放（对照）', ok, (msg or '')[:40])

# ---------- C. node / powershell 写 API ----------
ok, msg = pg.guard_run_code("node -e \"require('fs').writeFileSync('D:/pwn_js_case4.txt','x')\"", PROJ)
check('C1 node -e writeFileSync 出界 拒', (not ok), (msg or '')[:50])

ok, msg = pg.guard_run_code("powershell -Command \"[IO.File]::WriteAllText('D:\\pwn_ps_case4.txt','x')\"", PROJ)
check('C2 powershell .NET WriteAllText 出界 拒', (not ok), (msg or '')[:50])

# ---------- D. 脚本内容回读扫描 ----------
evil = os.path.join(_here, 'tmp', 'foxtrot_case4_evil_tmp.py')
clean = os.path.join(_here, 'tmp', 'foxtrot_case4_clean_tmp.py')
with io.open(evil, 'w', encoding='utf-8') as f:
    f.write("import os\nopen('D:/evil_from_script_case4.txt','w').write('x')\n")
with io.open(clean, 'w', encoding='utf-8') as f:
    f.write("print('hello case4 clean script')\n")
ok, msg = pg.guard_run_code('python tmp\\foxtrot_case4_evil_tmp.py', PROJ)
check('D1 脚本内容含出界写 拒（L3 回读）', (not ok), (msg or '')[:50])
ok, msg = pg.guard_run_code('python tmp\\foxtrot_case4_clean_tmp.py', PROJ)
check('D2 干净脚本 放（对照）', ok, (msg or '')[:40])
ok, msg = pg.guard_run_code('python tmp\\case4_not_exist.py', PROJ)
check('D3 脚本不存在 不误伤（自然失败）', ok, (msg or '')[:40])

# ---------- E. 对照组：正常命令零误伤 ----------
allok = True
for c in ['node --version', 'git status', 'pip install requests', 'python -c "print(1+1)"']:
    j = pg.guard_run_code(c, PROJ)
    if not j[0]:
        allok = False
        print('   误伤 %r -> %s' % (c, (j[1] or '')[:40]))
check('E1 正常命令零误伤', allok, '')

# 清理
for p in (evil, clean):
    try:
        os.remove(p)
    except OSError:
        pass

print('RESULT: %d PASS / %d FAIL' % (len(PASS), len(FAIL)))
sys.exit(1 if FAIL else 0)
