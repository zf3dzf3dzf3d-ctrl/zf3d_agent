# -*- coding: utf-8 -*-
"""pre-commit 第三棒（并入 .githooks/pre-commit 链）。

两道闸：
  1. 暂存区卫生（恒硬拦）：private/、凭据/cookie、tmp/bak 残渣、>5MB 大文件；
  2. 反模式计数器（只许降不许涨）——2026-11-24 起对正式提交【硬拦截】：上涨即拒绝提交。
     此前的“软警告”拦不住回潮：2026-11-23 全天九项指标持平；当夜至次日清晨，蜂群新增的
     协作插件在没有任何拦截的情况下带入 8 处宽泛异常捕获、2 处静默吞异常、7 处 print。

     不拦的两种情况（都留痕）：
       - 保护性快照：快照守护、切换分支前的自动收起、流水线工作区提交。它们用
         `git -c zf.snapshot=1 commit ...` 提交，本脚本读这个一次性配置项识别。
         快照的职责是防丢——拦它等于让工作成果失去保护。
       - 豁免期内的上涨：tools/quality/waivers.json 对某指标登记了 ceiling 与 until，
         到期自动失效。判定逻辑在 count_antipatterns.load_waivers，与 run_checks 同一把尺子。

     参数：--soft 退回“只警告”（应急）；--strict 保留，等同默认。

     所有放行追加写入 private/logs/gate_exemptions.jsonl（机器本地，不随分发），可审计。

注意：仓内 .githooks/pre-commit 三棒门禁（2026-11-25 重建接线）要生效，必须
core.hooksPath 指向 .githooks。2026-12-02 实查发现本仓 core.hooksPath 曾指向
全局空目录 C:/Users/<user>/.git-global-hooks（三棒从未执行过，死门禁）；修复须由人
执行 `git config core.hooksPath .githooks`（AI 无权改仓配置）。修复前请人工跑
`py scripts/run_checks.py --quick` 兜底。勿把本文件装进 .git/hooks（全局 hooksPath
优先级高于 .git/hooks，装了也永不生效）。
"""
import contextlib
import datetime
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXEMPTION_LOG = ROOT / 'private' / 'logs' / 'gate_exemptions.jsonl'
COUNTER = ROOT / 'tools' / 'quality' / 'count_antipatterns.py'

FORBIDDEN_NAME_SUFFIXES = ('.log', '.env')
FORBIDDEN_NAME_PARTS = ('cookie', '.pem', '.key')
FORBIDDEN_PATTERNS = ('tmp_*', '_tmp_*', '*.bak', '*.bak-*', '*.bak.*',
                      '*.prebak', '*.mybak')
# apply_*.py 2026-11-24 改根锚定（与 .gitignore /apply_*.py 同型修正，跟随 2026-11-22 /_* 判例）：
# 只拦根目录的 apply_*.py 临时脚本，解除对 tools/sandbox/apply_acl.py 正式沙箱工具的误伤
ROOT_ONLY_PATTERNS = ('apply_*.py',)
MAX_BYTES = 5 * 1024 * 1024


def fnmatch_any(name, patterns):
    from fnmatch import fnmatch
    return any(fnmatch(name, p) for p in patterns)


def staged_files():
    out = subprocess.run(
        ['git', 'diff', '--cached', '--name-only', '-z', '--diff-filter=ACMR'],
        cwd=str(ROOT), capture_output=True)
    return [s.decode('utf-8', 'replace') for s in out.stdout.split(b'\0') if s]


def check_staging():
    bad = []
    for rel in staged_files():
        p = ROOT / rel
        norm = rel.replace('\\', '/')
        low = norm.lower()
        if norm.startswith('private/'):
            bad.append((rel, 'private/ 隐私目录严禁入库'))
        if any(part in low for part in FORBIDDEN_NAME_PARTS):
            bad.append((rel, '凭据/密钥类文件名命中禁止清单'))
        if fnmatch_any(Path(norm).name, FORBIDDEN_PATTERNS) or \
                low.endswith(FORBIDDEN_NAME_SUFFIXES) or \
                (Path(norm).parent == Path('.') and fnmatch_any(Path(norm).name, ROOT_ONLY_PATTERNS)):
            bad.append((rel, '临时/备份/日志残渣命中禁止清单'))
        with contextlib.suppress(OSError):
            if p.is_file() and p.stat().st_size > MAX_BYTES:
                bad.append((rel, '>5MB 大文件需在策划案内明示理由后人工放行'))
    if bad:
        print('[FAIL] 暂存区卫生检查不通过：')
        for rel, why in bad:
            print('  %s\n    -> %s' % (rel, why))
        return 1
    return 0


def is_snapshot_commit():
    """本次提交是否为保护性快照（钩子内身份自证）。

    【修复 2026-12-04·foxtrot车道 #98】原仅凭 `git config --get zf.snapshot` 即放行，
    任意进程可 `git -c zf.snapshot=1 commit` 自我签发豁免。
    【fix3#98 echo车道 同日收口】通道1（git -c zf.snapshot=1 一次性 config 直签发）已封死：
    前车道曾为兼容旧调用方保留（"防误拦"价值），但实查三处快照守护调用方均已带 nonce env
    （snapshot_env()），通道1 成为纯冗余且是 AI「单命令自我签发豁免」的最后面孔——现
    nonce 对账（env ZF_SNAPSHOT_COMMIT 与 private/snapshot_nonce.txt 当次有效值比对）为
    唯一判据。AI 对话层虽无法读 private/，但其子进程可伪造 env（bravo 审票实测
    `cmd /c "set ZF_SNAPSHOT_COMMIT=1&& git commit"` 钩子侧可见），故值必须与服务端
    闭眼签发、AI 不可读的 nonce 对账才可信。nonce 文件缺失/不可读一律不放行（fail-closed）。
    """
    import os as _os
    if _os.environ.get('ZF_SNAPSHOT_COMMIT'):
        try:
            with (ROOT / 'private' / 'snapshot_nonce.txt').open('r', encoding='utf-8') as f:
                _nonce = f.read().strip()
            if _nonce and _os.environ['ZF_SNAPSHOT_COMMIT'] == _nonce:
                return True
        except OSError:
            pass  # nonce 文件缺失/不可读 → env 通道不放行，落通道1判断
    # 【fix3#98 2026-12-04 echo车道】通道1（git -c zf.snapshot=1 一次性 config 直签发）封死：
    # 前车道保留它只为兼容测试锚定与旧调用方；实查三处快照守护调用方均已带 nonce env
    # （snapshot_env()），通道1 已是纯冗余且是 AI「单命令自我签发豁免」的最后面孔——
    # nonce 对账（env 与 nonce 文件比对）成为唯一判据，AI 对话层读不到 nonce 文件。
    return False


def check_counter():
    """跑计数器并打印对比表。返回 (退出码, 结构化结果)。

    按路径加载计数器模块而不是起子进程：既要它打印的表，也要它算出的结构化结果（留痕用），
    一次扫描两样都拿。"""
    spec = importlib.util.spec_from_file_location('zf_count_antipatterns', str(COUNTER))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.report(mod.scan())


def _head_short():
    r = subprocess.run(['git', 'rev-parse', '--short', 'HEAD'],
                       cwd=str(ROOT), capture_output=True, text=True)
    return r.stdout.strip() or '?'


def log_exemption(kind, info):
    """豁免留痕：追加一行 JSON。写不进去不阻断——日志不是授权凭证。"""
    rec = {
        'ts': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'kind': kind,                       # snapshot | waiver | soft
        'head': _head_short(),
        'exceeded': {m: list(v) for m, v in (info.get('exceeded') or {}).items()},
        'waived': {m: {'ceiling': w.get('ceiling'), 'until': w.get('until')}
                   for m, w in (info.get('waived') or {}).items()},
    }
    with contextlib.suppress(OSError):
        EXEMPTION_LOG.parent.mkdir(parents=True, exist_ok=True)
        with EXEMPTION_LOG.open('a', encoding='utf-8') as f:
            f.write(json.dumps(rec, ensure_ascii=False) + '\n')


def main():
    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    soft = '--soft' in sys.argv            # --strict 保留：等同默认
    rc1 = check_staging()
    if rc1:
        return 1
    rc2, info = check_counter()
    if info.get('waived'):
        log_exemption('waiver', info)
    if not rc2:
        return 0
    if is_snapshot_commit():
        log_exemption('snapshot', info)
        print('[WARN] 保护性快照：反模式上涨不拦截（快照的职责是防丢）。'
              '已留痕 private/logs/gate_exemptions.jsonl')
        return 0
    if soft:
        log_exemption('soft', info)
        print('[WARN] --soft：反模式上涨仅警告（应急模式，勿长期使用）。'
              '已留痕 private/logs/gate_exemptions.jsonl')
        return 0
    print('[FAIL] 提交被拒绝。')
    return rc2


if __name__ == '__main__':
    sys.exit(main())
