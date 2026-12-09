# -*- coding: utf-8 -*-
"""hygiene_gate - 入库卫生闸门 CLI（pre-commit 与快照守护共用同一规则源）。

规则源：tools/coding/backend/_file_protect.py（L0 写入端四查同一套，防规则双份漂移——
吸取旧 pre-commit 双副本钩子双副本漂移的教训）。

用法：
    python tools/hygiene_gate.py            # 检查当前仓库暂存区（pre-commit 语境）
    python tools/hygiene_gate.py --staged   # 同上（显式）
退出码：0=通过；1=存在违规（pre-commit 将拦截提交）；2=闸门自身异常（不拦，fail-open）

五查（仓库卫生策划案 2026-11-22，与 self_check._guard_hygiene 同口径）：
  ①畸形文件名 ②空文件 ③无效 UTF-8（.bat/.ps1/.cmd 与二进制豁免）
  ④U+FFFD 内容毁损 ⑤根目录白名单外新增文件
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tools.coding.backend import _file_protect as fp  # noqa: E402 规则单源

# 二进制/ANSI 扩展名单源：_file_protect.BINARY_EXTS（本文件不再自持一份）


def _git(*args):
    return subprocess.run(['git'] + list(args), capture_output=True)


# 【根目录垃圾治理 2026-12-05 bravo】第⑥查：工作树级根目录垃圾扫描。
# 规则单源：tools/coding/backend/_path_guard.py（句读字符/段长阈值经全仓 2318 条
# tracked 路径误报审计校准：句读命中 0 条硬拦；段长 60（合法最长 54）；40 弃用）。
from tools.coding.backend import _path_guard as _pguard  # noqa: E402 规则单源


def _scan_root_junk():
    """根目录未跟踪未忽略且命名违规的条目（堵「目录不进暂存区」盲区：
    历史实锤「又乱了。停下，深呼吸。…」空目录躺根目录，暂存区 diff 永远看不见）。"""
    out = []
    for name in sorted(os.listdir(ROOT)):
        if name == '.git':
            continue
        rel = name.replace(os.sep, '/')
        r = _git('ls-files', '--', rel)
        if r.returncode == 0 and r.stdout.strip():
            continue  # tracked，入库五查已管
        if _git('check-ignore', '-q', '--', rel).returncode == 0:
            continue  # ignored（zf-trash/tmp 等），有豁免即有主
        if _pguard.path_segment_issue(name):
            out.append(rel + ('/' if os.path.isdir(os.path.join(ROOT, name)) else ''))
    return out


def main():
    try:
        r = _git('diff', '--cached', '--name-status', '-z', '--diff-filter=ACMR')
        if r.returncode != 0:
            # 【fix3#109 2026-12-04 echo车道】git diff 失败原 fail-open（return 2 被当
            # 放行——读不到暂存清单=无法验证卫生，必须硬拦；应急仍可 --no-verify）。
            print('[hygiene-gate] git diff 失败（fail-closed 硬拦，应急走 --no-verify）: %s'
                  % (r.stderr.decode('utf-8', 'replace')[:200] or ('exit=%d' % r.returncode)))
            return 1
        items = r.stdout.decode('utf-8', 'replace').split('\x00')
        pairs = []
        i = 0
        while i < len(items):
            status = items[i].strip()
            if not status:
                i += 1
                continue
            # rename/copy 的 -z 序列是 status\0旧路径\0新路径，取新路径
            if status[0] in ('R', 'C'):
                f = items[i + 2].strip() if i + 2 < len(items) else ''
                i += 3
            else:
                f = items[i + 1].strip() if i + 1 < len(items) else ''
                i += 2
            if f:
                pairs.append((status, f.replace(os.sep, '/')))
        violations = []
        for status, f in pairs:
            fp_abs = os.path.join(ROOT, f)
            if not os.path.isfile(fp_abs):
                continue
            ext = os.path.splitext(f)[1].lower()
            is_new = status.startswith('A')
            # ①畸形文件名（仅新增）
            if is_new:
                issue = fp._name_issue(f)
                if issue:
                    violations.append('[文件名] %s：%s' % (f, issue))
                    continue
            # ②空文件（仅新增）
            if is_new and os.path.getsize(fp_abs) == 0:
                if os.path.basename(f).rsplit('.', 1)[0] not in fp._EMPTY_OK_STEMS:
                    violations.append('[空文件] %s：新增空文件多为意外产物' % f)
                    continue
            # ③④编码与乱码
            if not fp.is_binary_path(f):
                try:
                    with open(fp_abs, 'rb') as fh:
                        data = fh.read()
                    if len(data) <= 2 * 1024 * 1024:
                        try:
                            text = data.decode('utf-8', errors='strict')
                        except UnicodeDecodeError as ue:
                            violations.append('[无效UTF-8] %s：%s' % (f, ue))
                            continue
                        n = text.count('\ufffd')
                        if n:
                            if is_new and n >= fp._FFFD_BLOCK_MIN:
                                violations.append('[乱码] %s：%d 处 U+FFFD（疑似错码写毁）'
                                                  % (f, n))
                            elif not is_new:
                                h = _git('show', 'HEAD:' + f)
                                if h.returncode == 0 and '\ufffd' not in h.stdout.decode(
                                        'utf-8', 'replace'):
                                    violations.append('[乱码] %s：HEAD 干净而暂存版含 %d 处 '
                                                      'U+FFFD（净增污染）' % (f, n))
                except (OSError, ValueError) as e:
                    # 【fix2#109 2026-12-04 delta车道】单文件检查异常原为放行并打警告，
                    # 改为计入违例硬拦（读不到内容=无法验证卫生，宁可误拦可申诉）
                    violations.append('[检查异常] %s：%r' % (f, e))
            # ⑤根目录白名单（仅新增；硬拦——应急走 git commit --no-verify）
            # 【类24修复 2026-12-07 echo】原第二判据 _ROOT_OK_EXTS 后缀免检已删（.bat/.ps1/.vbs/.lnk
            # 曾凭扩展名零登记放行），可执行脚本与普通文件一视同仁按名单判定。
            if is_new and os.path.dirname(fp_abs) == ROOT:
                if os.path.basename(f).lower() not in fp._ROOT_OK_NAMES:
                    violations.append('[根层提醒] %s：根目录新文件（探针请落 tmp/）' % f)
        # 【第⑥查 2026-12-05 bravo】工作树级根目录垃圾扫描（与暂存区五查互补）
        try:
            for junk in _scan_root_junk():
                violations.append('[根层垃圾] %s：未跟踪未忽略且命名违规（句读/超长整句名），'
                                  '请移入 zf-trash/ 归档' % junk)
        except Exception as _e:
            violations.append('[根层垃圾] 扫描自身异常（fail-closed，应急 --no-verify）：%r' % _e)
        if violations:
            print('==== hygiene_gate 拦截 %d 项 ====' % len(violations))
            for v in violations:
                print('  ' + v)
            print('整改：改名/修内容后重新 add；确认无误可用 git commit --no-verify 豁免。')
            return 1
        return 0
    except Exception as e:
        # 【fix2#109 2026-12-04 delta车道】闸门自身异常原 fail-open 放行（exit 2，
        # 调用方把非0当失败但闸门把2当放行），单文件检查异常也放行。收口：出口码
        # 统一 1 硬拦（应急仍可 --no-verify），单文件异常计入违例不再静默。
        print('[hygiene-gate] 闸门自身异常（fail-closed，应急走 git commit --no-verify）：%r' % e)
        return 1


if __name__ == '__main__':
    sys.exit(main())
