#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""innerhtml_ratchet_gate.py — 前端 innerHTML 注入面棘轮门禁（alpha 车道 2026-12-07）。

背景（审计项 #9）：public/js 里 innerHTML 约 1411 处且还在涨（上次审计 1406），无 Trusted Types。
本门禁不追求一次性清零（会拦死所有提交），而是 baseline-ratchet（棘轮）范式——同仓
tool_meta_gate.py / f821_baseline.json / ruff_ratchet.py 同款：现状起步，**只许降不许升**，
每删一处地板自动下调，最终逼近 0（届时可换 Trusted Types 硬策略）。

与同款门禁的关键差异（为什么只审 git 内容、不扫工作区）：
  本仓常态是 20+ 智能体并行干活，工作区常年有他人未提交 WIP。若扫工作区，
  别人的半成品会误伤本提交（假阳性），反之也可能漏放行。故本门禁只审计
  git 对象库里的内容：
    --staged（pre-commit 模式）→ 审计「本次提交将要入库的内容」（git ls-files -s 索引区）
    默认（run_checks/doctor 咨询模式）→ 审计 HEAD 已入库内容（git ls-tree HEAD）
  两模式共用一套基线（per-file blob hash + count），blob 未变的文件直接复用基线计数，
  只对变化的文件重新 cat-file 计数，全量审计 <1s。

扫描范围：public/js/**.js 根级源头；排除 vendor/（第三方库）、_generated/（构建产物）、
bundles/（文件名轮换的打包衍生品——bundle 内容是源头快照，管住源头即管住 bundle）。
计数口径：innerHTML 出现次数（occurrences），与 2026-12-05/06 两轮审计口径一致。

消费端（本次接线）：
  - .githooks/pre-commit 第9棒（--staged，提交当场拦增量）
  - 独立运行（默认 HEAD 模式，供 run_checks/doctor 后续接线，避免本批与并行车道
    在 scripts/run_checks.py / server/doctor.py 上撞车——这两个文件当前有其他车道在改）

基线文件：tools/quality/innerHTML_baseline.json（per-file {count, blob}，total 地板）。
  - 增量=拒绝（拦截并点名文件）；缩减=重写基线（棘轮落齿，幂等）。
  - 棘轮落齿只写工作区基线文件，**不自动 git add**——请把门禁提示的基线文件一并暂存提交，
    否则下次 pre-commit 会幂等重derive同样结果（正确但每次都提示）。
  - 基线损坏 → fail-closed 退出码 1（提示 --reset 经审核重建），不静默自愈，防地板被偷偷重置。

用法：
  python\\python.exe tools\\quality\\innerhtml_ratchet_gate.py             # 审计 HEAD（咨询）
  python\\python.exe tools\\quality\\innerhtml_ratchet_gate.py --staged    # 审计索引区（hook 用）
  python\\python.exe tools\\quality\\innerhtml_ratchet_gate.py --reset     # 经审核重建基线（应急，须留痕）
退出码：0=通过 1=拦截。
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASELINE = Path(__file__).resolve().parent / 'innerHTML_baseline.json'
SCOPE_DIR = 'public/js'
# vendor=第三方库不可控；_generated=构建产物；bundles=打包器衍生快照且文件名带版本号
# 轮换（源头改一行→bundle 换名重打→per-file 棘轮误判"新文件注入面暴涨"），一律排除。
# bundles 内容是源头快照：管住 root-level 源头即管住 bundle，语义闭环。
EXCLUDE_PREFIXES = ('public/js/vendor/', 'public/js/_generated/', 'public/js/bundles/')
NEEDLE = 'innerHTML'
NOTE = ('innerHTML 注入面棘轮基线（审计项#9，alpha 2026-12-07）。total/files 只许降不许升：'
        '新增 innerHTML 会被提交门禁当场拦截；删除由门禁自动下调地板。'
        '扫描范围 public/js/**.js 根级源头，排除 vendor/_generated/bundles；'
        'count=出现次数，blob=git对象指纹。')


def _in_scope(rel):
    """纯函数：路径是否在扫描范围内（便于单测）。rel 用正斜杠。"""
    if not rel.startswith(SCOPE_DIR + '/') or not rel.endswith('.js'):
        return False
    return not rel.startswith(EXCLUDE_PREFIXES)


def _git_blob_hashes(staged):
    """返回 {相对路径: git blob hash}（仅范围内文件）。

    staged=True 读索引区（pre-commit），否则读 HEAD（咨询模式）。
    遇未合并条目（stage!=0）fail-closed 抛错，防把冲突中间态当真值入库。
    """
    if staged:
        cmd = ['git', 'ls-files', '-s', '-z', '--', SCOPE_DIR]
    else:
        cmd = ['git', 'ls-tree', '-r', '-z', 'HEAD', '--', SCOPE_DIR]
    p = subprocess.run(cmd, cwd=str(ROOT), capture_output=True)
    if p.returncode != 0:
        raise RuntimeError(f'git 元数据读取失败: {p.stderr.decode("utf-8", "replace")[:200]}')
    hashes = {}
    for entry in p.stdout.split(b'\0'):
        if not entry:
            continue
        meta, path = entry.split(b'\t', 1)
        parts = meta.decode('ascii').split()
        if staged:
            # git ls-files -s 布局: <mode> SP <blob> SP <stage> TAB <path>
            blob, stage = parts[1], int(parts[2])
            if stage != 0:
                raise RuntimeError('索引区存在未合并条目，请先解决冲突再提交（fail-closed）')
        else:
            # git ls-tree -r 布局: <mode> SP <type> SP <blob> TAB <path>
            blob, stage = parts[2], 0
        rel = path.decode('utf-8', 'replace').replace('\\', '/')
        if _in_scope(rel):
            hashes[rel] = blob
    return hashes


def _count_blobs(blobs):
    """批量读 git blob 并统计 NEEDLE 出现次数（单次子进程）。

    串行逐 blob cat-file 在 382 文件规模实测超时（382 次 spawn），
    --batch 一次管道读回全部，<1s。返回 {blob: count}。"""
    blobs = list(blobs)
    if not blobs:
        return {}
    payload = b''.join(b.encode('ascii') + b'\n' for b in blobs)
    p = subprocess.run(['git', 'cat-file', '--batch'], cwd=str(ROOT), input=payload,
                       capture_output=True, timeout=60)
    if p.returncode != 0:
        raise RuntimeError(f'git cat-file --batch 失败: {p.stderr.decode("utf-8", "replace")[:200]}')
    out = p.stdout
    counts = {}
    pos = 0
    for b in blobs:
        nl = out.find(b'\n', pos)
        if nl < 0:
            raise RuntimeError('cat-file --batch 输出提前截断（fail-closed，不猜计数）')
        header = out[pos:nl].decode('ascii', 'replace').split()
        if len(header) >= 3 and header[1] == 'blob':
            size = int(header[2])
            body = out[nl + 1: nl + 1 + size]
            counts[b] = body.decode('utf-8', 'replace').count(NEEDLE)
            pos = nl + 1 + size + 1          # 内容后紧跟一个换行分隔
        else:
            # '<blob> missing' 等异常行：计 0 但如实点名（防静默吞掉坏对象）
            print(f'[警告] blob 不可读（按 0 计入，建议复查）: {" ".join(header)}')
            counts[b] = 0
            pos = nl + 1
    return counts


def _count_current(hashes, baseline_files):
    """汇总当前计数：blob 未变复用基线，变了才批量重读。返回 {rel: count}。"""
    baseline_files = baseline_files or {}
    stale_blobs = {b for rel, b in hashes.items()
                   if (baseline_files.get(rel) or {}).get('blob') != b}
    fresh = _count_blobs(sorted(stale_blobs))
    counts = {}
    for rel, blob in hashes.items():
        cached = baseline_files.get(rel)
        if cached and cached.get('blob') == blob:
            counts[rel] = int(cached.get('count', 0))
        else:
            counts[rel] = fresh[blob]
    return counts


def _atomic_write(data):
    tmp = BASELINE.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(tmp, BASELINE)


def _build_baseline(counts, hashes, why):
    data = {'note': NOTE, 'generated': time.strftime('%Y-%m-%d %H:%M:%S'), 'why': why,
            'total': sum(counts.values()),
            'files': {rel: {'count': counts[rel], 'blob': hashes[rel]} for rel in sorted(counts)}}
    _atomic_write(data)
    return data


def _load_baseline():
    try:
        return json.loads(BASELINE.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
    except (ValueError, OSError) as e:
        print(f'[拦截] 基线损坏（{BASELINE.name}）: {e}')
        print('       为防地板被静默重置，本门禁不自愈。确认现状后执行 '
              '--reset 重建并留痕（谁批的/为什么）。')
        return '__corrupt__'


def _fmt_files(files):
    return '\n       '.join(files) if files else '(无)'


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    staged = '--staged' in argv
    reset = '--reset' in argv

    hashes = _git_blob_hashes(staged)
    base = _load_baseline()
    if base == '__corrupt__' and not reset:
        return 1   # 损坏基线：拒绝审计；--reset 是唯一重建通道（经审核留痕）

    if base is None or reset:
        fresh = _count_blobs(sorted(set(hashes.values())))
        counts = {rel: fresh[b] for rel, b in hashes.items()}
        why = 'reset 重建（经审核）' if reset else '首次播种'
        data = _build_baseline(counts, hashes, why)
        print(f'[OK] innerHTML 棘轮基线{why}：total={data["total"]} 处'
              f'（{len(counts)} 文件，模式={"索引区" if staged else "HEAD"}，排除 vendor/_generated/bundles）')
        if reset:
            print('[!] --reset 属应急通道，请在本提交说明里留痕（审计项#9 棘轮地板已被重置）')
        print('[i] 基线文件请随本提交一并暂存（tools/quality/innerHTML_baseline.json）')
        return 0

    counts = _count_current(hashes, base.get('files', {}))
    # 两模式删除语义说明：--staged 下 git ls-files -s 覆盖全部已跟踪文件——未暂存文件
    # 索引 blob==HEAD blob 走基线缓存；本次提交删除的文件从索引消失→不在 counts→
    # 走下方 removed 落齿路径（与 HEAD 模式同一条代码路径，无需特判）。
    total = sum(counts.values())
    base_total = int(base.get('total', 0))
    old_files = base.get('files', {})

    if total > base_total:
        worse, fresh = [], []
        for rel in sorted(counts):
            old = int(old_files.get(rel, {}).get('count', 0))
            if rel not in old_files and counts[rel] > 0:
                fresh.append(f'{rel} (+{counts[rel]} 新文件)')
            elif counts[rel] > old:
                worse.append(f'{rel} ({old} -> {counts[rel]})')
        print(f'[拦截] innerHTML 增量 {base_total} -> {total}（棘轮只许降不许升，审计项#9）')
        if worse or fresh:
            print('       涉及文件：\n       ' + _fmt_files(worse + fresh))
        print('       请改用 textContent/createElement/DOM API；确需新增请先清理同文件存量或与审计负责人对齐')
        return 1

    new_files = {rel: {'count': counts[rel], 'blob': hashes[rel]} for rel in sorted(counts)}
    if total < base_total:
        lowered = [f'{rel} ({int(old_files.get(rel, {}).get("count", 0))} -> {counts[rel]})'
                   for rel in sorted(counts) if counts[rel] < int(old_files.get(rel, {}).get('count', 0))]
        removed = [rel for rel in old_files if rel not in counts]
        _build_baseline(counts, hashes, '棘轮落齿（自动下调）')
        print(f'[OK] 棘轮落齿：total {base_total} -> {total}（-{base_total - total} 处）')
        detail = lowered + [f'{rel} (文件已删除)' for rel in removed]
        print('       ' + _fmt_files(detail))
        print('[i] 基线已重写，请把 tools/quality/innerHTML_baseline.json 一并暂存提交')
    else:
        dirty = [rel for rel, v in new_files.items()
                 if old_files.get(rel, {}).get('blob') != v['blob']
                 or int(old_files.get(rel, {}).get('count', -1)) != v['count']]
        if dirty or base.get('total') != total:
            _build_baseline(counts, hashes, '指纹刷新（总数不变）')
        print(f'[OK] innerHTML 棘轮：total={total} 处，无增量（{"索引区" if staged else "HEAD"} 口径）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
