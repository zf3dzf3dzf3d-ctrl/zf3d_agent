#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gen_tools_meta_mirror.py — 前端 TOOLS_META 镜像生成器（alpha 车道 2026-12-06）。

单一真源原则：元数据归后端 handler TOOL_META 所有；前端不手写（155 个手写条目必然漂移，
2026-12-06 实测前端 TOOLS_META=0），而是从后端真源自动生成镜像件 public/js/tools-defs-meta.js：

  python\\python.exe tools\\quality\\gen_tools_meta_mirror.py          # 生成/刷新镜像件
  python\\python.exe tools\\quality\\gen_tools_meta_mirror.py --check  # 漂移检测：再生成≠现文件即 exit 1

镜像件形态（被 server/tool_registry_meta.validate_frontend_defs 的 node 探针 require 消费）：
    window.TOOLS_META = window.TOOLS_META || {};
    Object.assign(window.TOOLS_META, { tool_name: {capability:[...], risk:'low', rw:'w', idempotent:true,
                                                   scope:'...', params:{...JSON Schema}}, ... });

v2 完整 schema 单源（bravo D7 2026-12-06）：镜像字段从四元扩到全量——
  capability / risk / rw / idempotent / scope / params。
  params=参数 schema 单源声明（handler TOOL_META 里写一份，前端镜像自动跟随），
  从此前端工具描述/参数面板可零维护对齐后端。derived 缺省工具不带 scope/params。

门禁接线（D7 收口后）：
  - .githooks/pre-commit 第8棒 --check（正式提交当场拦「生成器漏跑」）
  - scripts/run_checks.py tier0 步骤 step_tools_meta_mirror（CI 通道）
  - server/doctor.py check_tool_meta_mirror（工作区体检，warn 级）

前端接线门（均已过）：script 预算棘轮（官方通道：改 ratchet.json+留理由）、
defer 纪律（带 defer）、版本戳 hash_assets --fix 刷新。
"""
import io
import json
import os
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8', errors='replace') if hasattr(sys.stdout, 'reconfigure') else None
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'public' / 'js' / 'tools-defs-meta.js'
sys.path.insert(0, str(ROOT / 'server'))


def build():
    import tool_registry_meta as M
    tools = M.get_registry().all()
    meta = {}
    for name in sorted(tools):
        m = tools[name]
        cap = m.get('capability', [])
        if isinstance(cap, str):
            cap = [cap]
        entry = {'capability': list(cap), 'risk': m.get('risk', 'medium'),
                 'rw': m.get('rw', 'x'), 'idempotent': bool(m.get('idempotent', False))}
        # v2 完整 schema 单源（bravo D7 2026-12-06）：显式声明的 scope/params 随镜像下发
        sc = m.get('scope')
        if isinstance(sc, str) and sc:
            entry['scope'] = sc
        pm = m.get('params')
        if isinstance(pm, dict) and pm:
            entry['params'] = pm
        meta[name] = entry
    body = json.dumps(meta, ensure_ascii=False, separators=(',', ':'))
    return (
        '// tools-defs-meta.js — 前端 TOOLS_META 镜像（自动生成，勿手改；改后端 TOOL_META 后重跑\n'
        '// tools/quality/gen_tools_meta_mirror.py 即可同步）。生成器=单一真源，漂移由 tier0 的 --check 门拦。\n'
        '// 对应后端真源：server/tool_registry_meta.py + 各 handler TOOL_META（alpha 车道 2026-12-06）。\n'
        '// v2 完整 schema（bravo D7 2026-12-06）：capability/risk/rw/idempotent/scope/params 全量单源下发。\n'
        'window.TOOLS_META = window.TOOLS_META || {};\n'
        'Object.assign(window.TOOLS_META, ' + body + ');\n'
    )


def main():
    if '--check' in sys.argv:
        want = build()
        try:
            have = io.open(OUT, 'r', encoding='utf-8').read()
        except OSError:
            print('[FAIL] 前端镜像件缺失:', OUT)
            return 1
        if have != want:
            print('[FAIL] 前端 TOOLS_META 镜像漂移：后端真源已变而镜像未同步。')
            print('  处置：python\\python.exe tools\\quality\\gen_tools_meta_mirror.py 重新生成。')
            return 1
        import tool_registry_meta as M
        print(f'[OK] 前端 TOOLS_META 镜像与后端真源一致（{len(M.get_registry().all())} 个）')
        return 0
    OUT.write_text(build(), encoding='utf-8', newline='\n')
    import tool_registry_meta as M
    n = len(M.get_registry().all())
    print(f'[OK] 镜像已生成: {OUT}（{n} 个工具声明, {OUT.stat().st_size} 字节）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
