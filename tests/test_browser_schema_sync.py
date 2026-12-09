#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_browser_schema_sync —— CI 漂移闸门（第9组-B1 · alpha 车道）。

断言「引擎注册表 ⊆ 前端 browser_control schema」对两份前端恒成立：
  1. public/js/tools-defs-browser.js          （运行时对话层真源）
  2. tools/minimal/frontend/browser_control.js （tools/ 源口径老版）
漂移（新增动作没进 schema / 幽灵动作 / 重复键）即红，防止 15→85 断层复发。

跑法：python tests/test_browser_schema_sync.py   （被 tests/run_all.py 收编亦可独立跑）
"""
import json
import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, 'server'))

from browser_plugin.schema_gen import (  # noqa: E402
    FRONTENDS, SNAPSHOT_PATH, diff_summary, get_registry, parse_frontend_enum,
)

PASS = []
FAIL = []


def check(name, cond, detail=''):
    (PASS if cond else FAIL).append((name, detail))
    print('[%s] %s %s' % ('PASS' if cond else 'FAIL', name, detail if not cond else ''))


def test_registry_alive():
    acts = get_registry()
    check('注册表可导入且动作数>=80', len(acts) >= 80, '实际 %d' % len(acts))
    check('核心基础动作在注册表', {'goto', 'click', 'snapshot', 'actions_doc'} <= set(acts))
    check('四期前沿动作在注册表', {'shadow_deep', 'net_capture', 'tab_group', 'vclick'} <= set(acts))
    return acts


def test_frontend_sync(acts):
    diffs = diff_summary(acts)
    for name, d in diffs.items():
        if 'error' in d:
            check('%s enum 可解析' % name, False, d['error'])
            continue
        check('%s 无缺失动作(注册表⊆schema)' % name, not d['missing'],
              '缺 %d 个: %s' % (len(d['missing']), ' '.join(d['missing'][:10])))
        check('%s 无幽灵动作' % name, not d['extra'],
              '幽灵: %s' % ' '.join(d['extra'][:10]))
        check('%s 无重复动作' % name, not d['dups'], '重复: %s' % d['dups'])


def test_no_dup_prop_keys():
    """老版 tools/minimal/frontend/browser_control.js 曾有 text/session 键重复定义
    （JS 对象字面量静默取后者，description 断层）。断言 properties 块内无重复键。"""
    path = FRONTENDS['tools-minimal-frontend']
    src = open(path, encoding='utf-8').read()
    m = re.search(r'properties\s*:\s*\{(.*?)\n\s*\},?\s*\n\s*required', src, re.S)
    if not m:
        # 容忍结构变化：退化查 enum 行之前整段
        m = re.search(r'properties\s*:\s*\{(.*)', src, re.S)
    body = m.group(1)
    keys = re.findall(r'\n\s{16,}([A-Za-z_]\w*)\s*:', body)
    dups = sorted({k for k in keys if keys.count(k) > 1})
    check('老版前端 properties 无重复键', not dups, '重复键: %s' % dups)


def test_snapshot_consistent(acts):
    if not os.path.exists(SNAPSHOT_PATH):
        check('actions_snapshot.json 存在', False, '未生成——跑 schema_gen.py --write')
        return
    snap = json.load(open(SNAPSHOT_PATH, encoding='utf-8'))
    check('快照与注册表恒等', snap.get('actions') == list(acts),
          '快照 %d vs 注册表 %d' % (len(snap.get('actions') or []), len(acts)))
    check('快照 total 字段正确', snap.get('total') == len(acts))


def test_runtime_desc_covers_new():
    """运行时真源 tools-defs-browser.js 的 action.description 应覆盖全部 enum 动作
    （每个动作名都在 description 里有一段「动作名=」释义）。"""
    path = FRONTENDS['tools-defs-browser']
    src = open(path, encoding='utf-8').read()
    enum_acts = parse_frontend_enum(path) or []
    desc_m = re.search(r'"description"\s*:\s*"([^"]+)"', src)
    desc = desc_m.group(1) if desc_m else ''
    missing_doc = [a for a in enum_acts if ('%s=' % a) not in desc and ('%s=' % a) not in src]
    check('运行时描述覆盖 enum 动作', not missing_doc,
          '无释义: %s' % ' '.join(missing_doc[:10]))


def main():
    print('=' * 60)
    print('test_browser_schema_sync —— 浏览器 schema 单源漂移闸门')
    print('=' * 60)
    acts = test_registry_alive()
    test_frontend_sync(acts)
    test_no_dup_prop_keys()
    test_snapshot_consistent(acts)
    test_runtime_desc_covers_new()
    print('-' * 60)
    print('TOTAL: %d PASS, %d FAIL' % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
