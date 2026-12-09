# -*- coding: utf-8 -*-
"""fix4 F-07 回归钉（2026-12-05）：util_policy.project_rel 必须消解 '..' 段后再做规则匹配。

历史洞：project_rel 只做反斜杠归一＋前缀裁剪，`public/../../private/x` 归一后文本仍含
'../..'，匹配不上 `private/*` 类 deny 规则——deny 可被拼写绕过。
本测试钉住：①project_rel 归一语义；②project_rel + _match 组合下 deny 命中拼写变体。
运行：py tests/test_policy_path_normalize.py（退出码 0 = 通过）
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'server'))

from util_policy import project_rel, _match, _REPO_ROOT  # noqa: E402

_fail = []


def check(name, cond):
    if cond:
        print('PASS: %s' % name)
    else:
        print('FAIL: %s' % name)
        _fail.append(name)


# ---- ① project_rel 归一语义 ----
repo = _REPO_ROOT.replace('\\', '/')

# 注：真正的绕过形态是单段 '..'——'public/../private/x' 词法上仍在仓库内、旧实现返回
# 'public/../private/x' 匹配不上 deny；两段 '..'（public/../../private/x）实际逃出仓库，
# 归一后返回仓库外的绝对路径（同样不再伪装成域内相对路径）。
check('域内单段 .. 穿越归一为 private/x',
      project_rel(repo + '/public/../private/x') == 'private/x')
check('域内深 .. 穿越归一（engines/.. 只取消 engines，落 server/private）',
      project_rel(repo + '/server/engines/../private/x') == 'server/private/x')
check('域内相邻 .. 归一', project_rel(repo + '/public/../y') == 'y')
check('反斜杠形式同样归一', project_rel(repo + r'\public\..\private\key.json') == 'private/key.json')
check('逃出仓库的双 .. 返回归一化绝对路径（不再伪装域内）',
      project_rel(repo + '/public/../../private/x') == repo.rsplit('/', 1)[0] + '/private/x')
check('域根自身归一为 .', project_rel(repo + '/public/..') == '.')
check('域外路径返回归一化原路径', project_rel('E:/other/dir/../z.txt') == 'E:/other/z.txt')
check('盘根上溯被钳制', project_rel('E:/../x') == 'E:/x')
check('绝对 POSIX 路径保留根', project_rel('/a/../b') == '/b')
check('多余 .. 保留（相对路径语义不造假）', project_rel('../../etc') == '../../etc')
check('普通路径不受影响', project_rel(repo + '/server/util_policy.py') == 'server/util_policy.py')

# ---- ② deny 规则组合命中（拼写变体不得绕过 private/* deny）----
rule = {'capability': 'fs.write', 'target': 'private/*', 'action': 'deny'}
tricky = project_rel(repo + r'\public\..\private\api_keys.json')
check('拼写变体归一为 private/…', tricky == 'private/api_keys.json')
check('deny 规则命中拼写变体', _match(rule, 'fs.write', tricky) is True)
check('deny 规则命中深 .. 变体',
      _match(rule, 'fs.write', project_rel(repo + '/tools/../private/k.txt')) is True)
check('deny 规则命中反斜杠绝对路径',
      _match(rule, 'fs.write', project_rel(repo + r'\private\k.txt')) is True)
# 对照：归一前的旧实现会把 'public/../../private/api_keys.json' 原样返回，匹配不上
check('旧形态字符串确实匹配不上（证明洞存在过）',
      _match(rule, 'fs.write', 'public/../../private/api_keys.json') is False)
# 非目标能力不误伤
check('其他能力不受 deny 影响', _match(rule, 'net.fetch', tricky) is False)

print('----')
if _fail:
    print('FAIL x%d' % len(_fail))
    sys.exit(1)
print('ALL PASS')
sys.exit(0)
