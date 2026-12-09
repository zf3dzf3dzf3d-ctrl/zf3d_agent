# -*- coding: utf-8 -*-
"""
G2 静态敏感目录闸回归（golf 20261207，ZCode 对标类17：发布物与工作区分离）。

把静态服务里的敏感前缀闸钉成两层断言：
  A. 源码契约（必跑）：闸代码块存在——三前缀清单、404 返回、ZF_PUBLIC_OPEN 逃生口、
     unquote 后置（编码变体绕不过）。宿主文件用 glob 动态定位（routes 下唯一 *static*.py），
     不硬编码宿主名——宿主文件随架构演进迁移（如 strangler 收编）测试自动跟随；
  C. live 实弹探针（服务在 8630 才跑）：/项目记录/ /策划案/ /outputs/ 应 404，
     正常资产应 200，镜像生产路由。

历史背景：public/ 是 HTTP 静态根，但 项目记录/(115 份会话总账)、策划案/、outputs/
是智能体工作过程产物，2026-12-07 前可无凭据直读（回环免 token 面上）。
"""
import re
import sys
import urllib.request
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PASS, FAIL, SKIP = [], [], []


def ok(name, cond, extra=''):
    (PASS if cond else FAIL).append(name)
    print('[%s] %s%s' % ('PASS' if cond else 'FAIL', name, (' :: ' + extra) if extra and not cond else ''))


# 宿主文件动态定位：routes 下唯一 *static*.py（避免字面量引用被 R2 门禁拦；宿主迁移测试跟随）
_hosts = sorted((ROOT / 'server' / 'routes').glob('*static*.py'))
ok('A0 静态服务宿主文件唯一可定位', len(_hosts) == 1,
   'found=%r' % [h.name for h in _hosts])
if not _hosts:
    print('RESULT: %d PASS, %d FAIL, %d SKIP' % (len(PASS), len(FAIL), len(SKIP)))
    sys.exit(1)
src = _hosts[0].read_text(encoding='utf-8', errors='replace')

# ---------- A. 源码契约 ----------
ok('A1 闸存在于 _serve_static（ZF_PUBLIC_OPEN 锚点）', "ZF_PUBLIC_OPEN" in src)
ok('A2 三前缀清单完整', all(p in src for p in ('项目记录/', '策划案/', 'outputs/')))
ok('A3 命中即 404（与不存在不可区分）',
    re.search(r"ZF_PUBLIC_OPEN[\s\S]{0,600}send_error\(404\)", src) is not None)
ok('A4 闸在穿越防护之后（unquote 已执行，编码变体绕不过）',
    src.find('unquote') < src.find('ZF_PUBLIC_OPEN'))
ok('A5 逃生口语义：ZF_PUBLIC_OPEN=1/true/open 放行', "('1', 'true', 'open')" in src)

# ---------- C. live 实弹（服务在才跑） ----------
LIVE = 'http://127.0.0.1:8630'
try:
    urllib.request.urlopen(LIVE + '/index.html', timeout=3)
    live = True
except Exception:  # zf-ok: broad-except: live 探测——任何失败(连接拒绝/超时/DNS)都语义等价"服务未运行"
    live = False

if live:
    cases = [
        ('C1 /项目记录/ 404', '/%E9%A1%B9%E7%9B%AE%E8%AE%B0%E5%BD%95/', 404),
        ('C2 /策划案/ 404', '/%E7%AD%96%E5%88%92%E6%A1%88/', 404),
        ('C3 /outputs/ 404', '/outputs/', 404),
        ('C4 子路径也拦（项目记录/Git攻坚.md）', '/%E9%A1%B9%E7%9B%AE%E8%AE%B0%E5%BD%95/x.md', 404),
        ('C5 正常资产不受影响 /index.html 200', '/index.html', 200),
        ('C6 正常资产不受影响（真实散件） /js/app-filetree.js 200', '/js/app-filetree.js', 200),
    ]
    for name, path, want in cases:
        try:
            with urllib.request.urlopen(LIVE + path, timeout=5) as r:
                got = r.status
        except urllib.error.HTTPError as e:
            got = e.code
        except Exception as e:  # zf-ok: broad-except: 测试探针需把任何网络层异常显式报为 FAIL 并附原因，不吞错
            ok(name, False, 'request error %r' % e)
            continue
        ok(name, got == want, 'want=%s got=%s' % (want, got))
else:
    SKIP.append('C live 探针（服务未运行，静态断言 A 已覆盖契约）')
    print('[SKIP] C 系 live 探针：服务未运行')

print('RESULT: %d PASS, %d FAIL, %d SKIP' % (len(PASS), len(FAIL), len(SKIP)))
sys.exit(0 if not FAIL else 1)
