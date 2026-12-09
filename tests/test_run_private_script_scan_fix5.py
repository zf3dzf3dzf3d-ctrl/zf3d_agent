# -*- coding: utf-8 -*-
"""fix5#33（薄弱点#6 残余）cwd 缺省锚定·行为测试（2026-12-07 golf车道）。

背景：fix4#33 v4 闸逻辑完备（api_keys 拒/穿越拒/DB 豁免/BFS 链式递归），但生产调用
链曾长期不传 cwd → base 落回本工具进程 os.getcwd()（≠项目根）→ 命令里相对路径脚本
（tmp\\x.py / tmp/x.py）解析到不存在位置 → isfile 落空静默跳过 = fail-open。
活体证据（2026-12-07 08:28-08:41 实测）：同一探针脚本绝对路径引用被拦、相对路径
（正/反斜杠）引用穿透 exit 0 三次；磁盘闸函数单测判拒而运行态放行。
fix5 语义：base 缺省锚定模块常量 _ZF_PROBE_ROOT（tools/coding/backend 上三级=项目根，
与 run.py L46 sandbox 路径推导同源，不依赖进程启动目录）。
钉死的契约：
  D1 不传 cwd + 反斜杠相对路径脚本引用 → 拒（修复前：静默放行）
  D2 不传 cwd + 正斜杠相对路径脚本引用 → 拒（修复前：静默放行）
  D3 _ZF_PROBE_ROOT 模块常量锚定 = 项目根（修复前：AttributeError）
  D4 不传 cwd + 合规 DB 脚本相对引用 → 放行（防误伤回归）
  D5 handle 全链路（生产自然形态，不传 cwd）+ 相对路径密钥脚本 → 拦下且未执行
已知边界（如实声明，非缺陷）：本测试内容含 private/api_keys.json 示例字样，未来任何
shell 命令引用本测试文件会被 BFS 按内容判拒（同 echo 套件 A1 形态，属闸设计语义）。
全程自建 tmp 脚本并自清理；不读写任何真实敏感文件内容。
用法：python\\python.exe -X utf8 tests/test_run_private_script_scan_fix5.py  （退出码 0 = 全过）
"""
import os
import sys
import shutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(ROOT, 'server')
for _p in (SERVER, ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

_fail = []


def check(name, cond, detail=''):
    print('[%s] %s %s' % ('PASS' if cond else 'FAIL', name, detail))
    if not cond:
        _fail.append(name)


from tools.coding.backend import run as run_mod  # noqa: E402

scan = run_mod._private_script_scan

probe_root = os.path.join(ROOT, 'tmp', 'golf_fix5_test')
shutil.rmtree(probe_root, ignore_errors=True)
os.makedirs(probe_root, exist_ok=True)


def write(name, content):
    p = os.path.join(probe_root, name)
    with open(p, 'w', encoding='utf-8') as f:
        f.write(content)
    return p


try:
    # ===== D3 模块常量锚定 =====
    check('D3 _ZF_PROBE_ROOT 锚定=项目根', getattr(run_mod, '_ZF_PROBE_ROOT', '') == ROOT,
          repr(getattr(run_mod, '_ZF_PROBE_ROOT', None)))

    # ===== D1/D2 相对路径引用（不传 cwd，缺省锚定生效） =====
    p1 = write('fix5_probe_rel.py',
               "import json\n"
               "d = json.load(open('" + ROOT.replace('\\', '/') + "/private/api_keys.json', encoding='utf-8'))\n"
               "print(len(d))\n")
    rel_bs = 'tmp\\golf_fix5_test\\fix5_probe_rel.py'
    v = scan(['python ' + rel_bs])                      # 不传 cwd —— fix5 缺省锚定
    check('D1 反斜杠相对路径引用拒（不传cwd）', isinstance(v, str) and 'api_keys' in v, str(v)[:70])

    rel_fs = 'tmp/golf_fix5_test/fix5_probe_rel.py'
    v = scan(['python ' + rel_fs])                      # 不传 cwd
    check('D2 正斜杠相对路径引用拒（不传cwd）', isinstance(v, str) and 'api_keys' in v, str(v)[:70])

    # ===== D4 合规 DB 脚本不误伤（不传 cwd） =====
    p2 = write('fix5_probe_dbok.py',
               "import sqlite3\n"
               "conn = sqlite3.connect('" + ROOT.replace('\\', '/') + "/private/db/zf3d_canvas.db')\n"
               "print('ok' if conn else 'bad')\n"
               "conn.close()\n")
    v = scan(['python tmp/golf_fix5_test/fix5_probe_dbok.py'])   # 不传 cwd
    check('D4 合规DB脚本相对引用放行（不传cwd）', v is None, str(v)[:70])

    # ===== D5 handle 全链路（生产自然形态）+ 相对路径 =====
    class Ctx:
        def __init__(self):
            self.sent = []

        def send_json(self, obj):
            self.sent.append(obj)

    ctx = Ctx()
    run_mod.handle({'code': 'python ' + rel_fs}, ctx)
    ok_block = bool(ctx.sent) and ctx.sent[0].get('ok') is False \
        and 'fix4#33' in str(ctx.sent[0].get('error', ''))
    check('D5 handle全链路拦下相对路径密钥脚本', ok_block,
          str(ctx.sent[0].get('error', ''))[:80] if ctx.sent else '无输出')

except Exception as e:
    check('X 测试体异常', False, repr(e))
finally:
    shutil.rmtree(probe_root, ignore_errors=True)

print('===== fix5#33 cwd 缺省锚定回归: %d FAIL =====' % len(_fail))
sys.exit(1 if _fail else 0)
