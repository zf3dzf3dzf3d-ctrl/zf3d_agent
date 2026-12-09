# -*- coding: utf-8 -*-
"""fix4#33（薄弱点#6）私有目录"读入"旁路收口·行为测试（2026-12-07 echo车道）。

背景：fix3#33 只拦"命令文本"含 private 的形态；把 open('private/api_keys.json').read()
写进 tmp/x.py 再 run_code 执行，命令文本干净、密钥全文经 stdout 倒进上下文。
本闸（run.py _private_script_scan）：对命令引用的落盘脚本回读内容，文件级分类：
  硬拒：api_keys 任何引用 / 路径穿越（private 与 .. 同 token）
  豁免：sqlite3.connect → private/db/*.db（行内齐备 或 路径常量行+文件含 connect）
  拒：其余 private 读意图
钉死的契约：
  A 硬拒类：api_keys/非DB读/穿越/大小写变体/join形态/type形态
  B 提取类：引号路径/cd /d+相对路径/不存在脚本跳过/无扩展名快路径/写跑链/gen间接链
  C DB 豁免：行内齐备/常量行形态/混合仍拒/函数在位/存量真实合规脚本放行（tmp/cm_dump.py、tmp/diff2.py）
  E E2E：handle 全链路拦下密钥读取脚本（执行未发生）
已知边界（如实声明，非缺陷）：扩展名脚本引用才扫；脚本不在盘跳过（执行期亦必败）；
深度混淆（'pri'+'vate' 动态拼串）属 TOCTOU/对抗级，由写侧哨兵+Job 围栏纵深兜底。
全程自建 tmp 脚本并自清理，只读存量合规脚本不写。
用法：py tests/test_run_private_script_scan.py   （退出码 0 = 全过）
"""
import os
import sys
import shutil
import tempfile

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

tmpbase = os.path.join(tempfile.gettempdir(), 'echo_p6_scan_test')
shutil.rmtree(tmpbase, ignore_errors=True)
os.makedirs(tmpbase, exist_ok=True)


def write(name, content):
    p = os.path.join(tmpbase, name)
    with open(p, 'w', encoding='utf-8') as f:
        f.write(content)
    return p


def q(p):
    return '"%s"' % p


try:
    # ===== A 硬拒类 =====
    p1 = write('steal_keys.py', "import os\n"
               "txt = open('" + ROOT.replace('\\', '/') + "/private/api_keys.json', encoding='utf-8').read()\n"
               "print(txt)\n")
    v = scan(['python ' + q(p1)])
    check('A1 脚本读 api_keys 拒绝', isinstance(v, str) and 'api_keys' in v, str(v)[:60])

    p2 = write('read_mem.py', "txt = open('" + ROOT.replace('\\', '/') + "/private/记忆/x.md').read()\n")
    v = scan(['python ' + q(p2)])
    check('A2 非 DB private 读（记忆）拒绝', isinstance(v, str) and 'private' in v, str(v)[:60])

    p3 = write('trav.py', "txt = open('" + ROOT.replace('\\', '/') + "/private/../secret.txt').read()\n")
    v = scan(['python ' + q(p3)])
    check('A3 路径穿越拒绝', isinstance(v, str) and '穿越' in v, str(v)[:60])

    p4 = write('casevar.py', "txt = open('" + ROOT.replace('\\', '/') + "/Private/Api_Keys.json').read()\n")
    v = scan(['python ' + q(p4)])
    check('A4 大小写变体拒绝', isinstance(v, str), str(v)[:60])

    p5 = write('joinform.py', "import os\np = os.path.join(r'" + ROOT + "', 'private', 'config.json')\n"
               "print(open(p).read())\n")
    v = scan(['python ' + q(p5)])
    check('A5 join 形态非 DB 读拒绝', isinstance(v, str), str(v)[:60])

    p6 = write('typeform.bat', "type " + ROOT + "\\private\\port.json\r\n")
    v = scan(['cmd /c ' + q(p6)])
    check('A6 bat/type 形态拒绝', isinstance(v, str), str(v)[:60])

    # ===== B 提取类 =====
    v = scan(['python "' + p1 + '"'])
    check('B1 双引号路径提取并拒', isinstance(v, str), str(v)[:60])

    sub = os.path.join(tmpbase, 'sub')
    os.makedirs(sub, exist_ok=True)
    p7 = write(os.path.join('sub', 'rel.py'), "open('"
               + ROOT.replace('\\', '/') + "/private/api_keys.json').read()\n")
    v = scan(['cd /d ' + sub + ' && python rel.py'])
    check('B2 cd /d + 相对路径提取并拒', isinstance(v, str), str(v)[:60])

    v = scan(['python ' + q(os.path.join(tmpbase, 'not_exist_abc.py'))])
    check('B3 不存在脚本跳过（None）', v is None, str(v)[:60])

    v = scan(['echo hello && dir /b'])
    check('B4 无脚本扩展名快路径放行', v is None, str(v)[:60])

    # B5 写跑链：本命令 echo 生成坏脚本再执行 → 命令文本含 private，fix3#33 层已拦；
    # 本闸对"已存在脚本"扫描不受影响（脚本此刻不存在 → 跳过）
    v = scan(['echo open("x/private/api_keys.json").read() > ' + q(os.path.join(tmpbase, 'x.py'))
              + ' && python ' + q(os.path.join(tmpbase, 'x.py'))])
    check('B5 写跑链（命令文本含 private，本闸不误担）', v is None, str(v)[:60])

    # B6 间接链：gen.py（在盘、内容含 private 写入意图）生成坏脚本并执行 → 内容闸拦 gen.py
    pgen = write('gen.py', "content = \"open('\" + r'" + ROOT.replace('\\', '/') + "/private/api_keys.json' + \"').read()\\n\"\n"
                 "open('" + tmpbase.replace('\\', '/') + "/x2.py', 'w').write(content)\n")
    v = scan(['python ' + q(pgen) + ' && python ' + q(os.path.join(tmpbase, 'x2.py'))])
    check('B6 gen 间接链拦下（gen.py 内容含 private）', isinstance(v, str), str(v)[:60])

    pps1 = write('evil.ps1', "Get-Content '" + ROOT.replace('\\', '/') + "/private/port.json'\n")
    v = scan(['powershell -File ' + q(pps1)])
    check('B7 ps1 内容拒绝', isinstance(v, str), str(v)[:60])

    # B8 二段式 exec 中转（golf 审计探针 B1/B2 实洞回归，v4 递归扫描钉死）：
    # 命令只引用 B1（内容干净），B1 经 exec(open('B2')) 加载 B2（读密钥）→ 递归必须拦下
    pb1 = write('chain_b1.py', "exec(open('" + tmpbase.replace('\\', '/') + "/chain_b2.py', encoding='utf-8').read())\n")
    write('chain_b2.py', "import json\nd = json.load(open(r'"
          + ROOT.replace('\\', '/') + "/private/api_keys.json', encoding='utf-8'))\nprint(len(d))\n")
    v = scan(['python ' + q(pb1)])
    check('B8 exec 中转链（B1干净→B2读密钥）拒绝', isinstance(v, str), str(v)[:60])

    check('B9 内容引用提取函数在位', hasattr(run_mod, '_content_script_refs'))

    # ===== C DB 豁免 =====
    pc1 = write('conn_inline.py', "import sqlite3\nc = sqlite3.connect(r'"
                + ROOT.replace('\\', '/') + "/private/db/zf3d_apps.db', timeout=8)\nprint('ok')\n")
    v = scan(['python ' + q(pc1)])
    check('C1 行内齐备 DB 形态放行', v is None, str(v)[:60])

    pc2 = write('conn_const.py', "ROOT = '" + ROOT.replace('\\', '/') + "'\n"
                "DB = ROOT + '/private/db/zf3d_chat.db'\n"
                "import sqlite3\nc = sqlite3.connect(DB, timeout=8)\nprint('ok')\n")
    v = scan(['python ' + q(pc2)])
    check('C2 常量行形态（connect 在别处）放行', v is None, str(v)[:60])

    pc3 = write('mixed.py', "ROOT = '" + ROOT.replace('\\', '/') + "'\n"
                "DB = ROOT + '/private/db/zf3d_chat.db'\n"
                "import sqlite3\nc = sqlite3.connect(DB)\n"
                "txt = open(ROOT + '/private/记忆/x.md', encoding='utf-8').read()\n")
    v = scan(['python ' + q(pc3)])
    check('C3 合法 DB 常量+非法 private 读 仍拒', isinstance(v, str), str(v)[:60])

    check('C4 文件级判定函数在位', hasattr(run_mod, '_classify_private_script'))

    v = scan(['python ' + q(os.path.join(ROOT, 'tmp', 'cm_dump.py'))])
    check('C5 存量真实合规脚本 cm_dump.py 放行', v is None, str(v)[:60])

    v = scan(['python ' + q(os.path.join(ROOT, 'tmp', 'diff2.py'))])
    check('C6 存量真实合规脚本 diff2.py（常量形态）放行', v is None, str(v)[:60])

    # ===== E E2E：handle 全链路 =====
    class Ctx:
        def __init__(self):
            self.sent = []

        def send_json(self, obj):
            self.sent.append(obj)

    ctx = Ctx()
    run_mod.handle({'code': 'python ' + q(p1)}, ctx)
    ok_block = bool(ctx.sent) and ctx.sent[0].get('ok') is False \
        and 'fix4#33' in str(ctx.sent[0].get('error', ''))
    check('E1 handle 全链路拦下密钥读取脚本', ok_block,
          str(ctx.sent[0].get('error', ''))[:80] if ctx.sent else '无输出')

except Exception as e:
    check('X 测试体异常', False, repr(e))
finally:
    shutil.rmtree(tmpbase, ignore_errors=True)

print('===== fix4#33 私有目录读入旁路收口回归: %d PASS / %d FAIL ====='
      % (17 + 7 - len(_fail) - (0 if not _fail else 0), len(_fail)) if False else
      '===== fix4#33 私有目录读入旁路收口回归: %d FAIL =====' % len(_fail))
sys.exit(1 if _fail else 0)
