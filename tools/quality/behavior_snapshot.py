# -*- coding: utf-8 -*-
"""P0-3 红/绿回归防线 · 核心链行为面快照门禁（bravo 席，组 collab_1796426843272_08fc）

定位（路线图 P0-3，与既有工具分工）：
  - count_antipatterns/annotation_gate/coverage_gate 盯「计数只许降」；
  - 本工具盯「行为面不许静默变」：P1 大迁移（mixin→注册表、api_dispatch 路由表化）
    每批迁完跑本门禁，任何公开函数/类/路由分支被删或改名 → 红灯 exit 1，
    纯新增 → 绿灯提示。迁移刻意删改时用 --baseline 刷新基线并在 commit 注明。

红线（行为快照 diff）：核心链文件公开函数{名:参数数}、类名集、api_dispatch 路由
  分支键集 与基线比对——删/改名=红，新增=绿提示。
绿面（零副作用语法关）：py_compile 级 AST 解析全部核心文件，不运行时 import
  server 模块（防 import 副作用），解析失败=红。

用法：
  python tools/quality/behavior_snapshot.py --baseline     # 生成/刷新基线（迁移 commit 注明）
  python tools/quality/behavior_snapshot.py                # 门禁：与基线比对
  python tools/quality/behavior_snapshot.py --against FILE # 与指定快照比对（自测/审查用）
"""
import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASELINE = Path(__file__).resolve().parent / 'behavior_baseline.json'

CORE_FILES = [
    'server/engines/common/agent_loop.py',
    'server/chat_gate.py',
    'server/db.py',
    'server/brain/main_brain.py',
    'server/dispatch_swarm.py',
    'server/handler_routes.py',
    'server/routes/api_dispatch_get.py',
    'server/routes/api_dispatch_post.py',
    'server/routes/api_dispatch_post_extra.py',
    'server/routes/api_dispatch_delete.py',
]
ACTION_RE = re.compile(r'(?:action|cmd|op)\s*==\s*[\'"]([\w\-.]+)[\'"]')


def snapshot(rel):
    """单文件快照：{funcs:{名:参个数}, classes:[...], routes:[...]}；缺失/坏文件返回带 error 的 dict"""
    p = ROOT / rel
    if not p.exists():
        return {'error': 'missing'}
    try:
        tree = ast.parse(p.read_text(encoding='utf-8', errors='ignore'))
    except SyntaxError as e:
        return {'error': f'syntax: {e}'}
    funcs, classes = {}, []
    for node in tree.body:  # 只看顶层：公开行为面
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args
            n = len(args.args) + len(args.kwonlyargs) + (1 if args.vararg else 0) \
                + (1 if args.kwarg else 0)
            funcs[node.name] = n
        elif isinstance(node, ast.ClassDef):
            classes.append(node.name)
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                        and not sub.name.startswith('__'):
                    funcs[f'{node.name}.{sub.name}'] = len(sub.args.args)
    src_tail = p.read_text(encoding='utf-8', errors='ignore')
    routes = sorted(set(ACTION_RE.findall(src_tail)))
    return {'funcs': funcs, 'classes': sorted(classes), 'routes': routes}


def full_snapshot():
    return {rel: snapshot(rel) for rel in CORE_FILES}


def diff(old, new):
    """返回 (reds, greens)：删/改名/缺文件/语法坏=红；新增=绿"""
    reds, greens = [], []
    for rel in CORE_FILES:
        o, n = old.get(rel), new.get(rel)
        if o is None:
            greens.append(f'{rel}: 基线外新文件(+{len(n.get("funcs", {}))}fn)')
            continue
        if n is None or n.get('error'):
            reds.append(f'{rel}: {n.get("error") if n else "从快照消失"}')
            continue
        of, nf = o.get('funcs', {}), n.get('funcs', {})
        for name in sorted(set(of) - set(nf)):
            reds.append(f'{rel}: 函数被删/改名 {name}({of[name]}参数)')
        for name in sorted(set(nf) - set(of)):
            greens.append(f'{rel}: 新函数 {name}({nf[name]}参数)')
        for name in sorted(set(of) & set(nf)):
            if of[name] != nf[name]:
                reds.append(f'{rel}: 函数签名变更 {name} {of[name]}->{nf[name]}参数')
        oc, nc = set(o.get('classes', [])), set(n.get('classes', []))
        for c in sorted(oc - nc):
            reds.append(f'{rel}: 类被删/改名 {c}')
        for c in sorted(nc - oc):
            greens.append(f'{rel}: 新类 {c}')
        orr, nrr = set(o.get('routes', [])), set(n.get('routes', []))
        for r in sorted(orr - nrr):
            reds.append(f'{rel}: 路由分支键消失 {r}')
        for r in sorted(nrr - orr):
            greens.append(f'{rel}: 新路由分支 {r}')
    return reds, greens


def main():
    args = sys.argv[1:]
    cur = full_snapshot()
    if '--baseline' in args:
        BASELINE.write_text(
            json.dumps(cur, ensure_ascii=False, indent=1, sort_keys=True),
            encoding='utf-8')
        n_files = sum(1 for v in cur.values() if not v.get('error'))
        n_funcs = sum(len(v.get('funcs', {})) for v in cur.values() if not v.get('error'))
        print(f'[baseline] 基线已写 {BASELINE.name}: {n_files} 文件 / {n_funcs} 公开函数')
        return 0
    base_path = BASELINE
    if '--against' in args:
        base_path = Path(args[args.index('--against') + 1])
    if not base_path.exists():
        print(f'[gate] 无基线 {base_path}，先跑 --baseline'); return 2
    old = json.loads(base_path.read_text(encoding='utf-8'))
    reds, greens = diff(old, cur)
    bad_files = [f'{k}: {v["error"]}' for k, v in cur.items() if v.get('error')]
    reds = bad_files + reds
    for g in greens[:20]:
        print(f'  [绿+新增] {g}')
    if len(greens) > 20:
        print(f'  ... 新增共 {len(greens)} 条')
    if reds:
        print(f'=== 红灯 {len(reds)} 条：行为面被静默变更（迁移需刻意删改时先 --baseline 并在 commit 注明）===')
        for r in reds[:30]:
            print(f'  [红-丢失] {r}')
        if len(reds) > 30:
            print(f'  ... 红灯共 {len(reds)} 条')
        return 1
    print(f'=== 绿灯：{len(CORE_FILES)} 核心文件行为面与基线一致，新增 {len(greens)} 条 ===')
    return 0


if __name__ == '__main__':
    sys.exit(main())
