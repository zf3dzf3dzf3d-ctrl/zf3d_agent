# -*- coding: utf-8 -*-
"""script_budget_gate 自举棘轮语义单测（charlie 缺陷1 修复闭环）——任何 cwd 可直接跑。

    py tests/test_script_budget_gate.py

环境隔离：交换模块 INDEX/STATE 指向临时目录，零污染真实 index.html 与棘轮状态文件；
标签计数口径与生产一致（<script ... src= 正则），只是 HTML 由测试手工合成。
"""
import importlib.util
import json
import os
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

_spec = importlib.util.spec_from_file_location(
    'script_budget_gate', os.path.join(ROOT, 'tools', 'quality', 'script_budget_gate.py'))
sbg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sbg)

_tmp = tempfile.mkdtemp(prefix='sbg_test_')
_REAL_INDEX, _REAL_STATE = sbg.INDEX, sbg.STATE
sbg.INDEX = Path(_tmp) / 'index.html'
sbg.STATE = Path(_tmp) / 'ratchet.json'


def set_env(tag_count, state_budget):
    """合成含 tag_count 个外链 script 标签的假 index.html；state_budget=None 表示删状态文件（首跑态）。"""
    sbg.INDEX.write_text(
        ''.join('<script src="x%d.js"></script>' % i for i in range(tag_count)), encoding='utf-8')
    if state_budget is None:
        if sbg.STATE.exists():
            sbg.STATE.unlink()
    else:
        sbg.STATE.write_text(json.dumps({'budget': state_budget, 'locked': 'test', 'note': 'test'}),
                             encoding='utf-8')


# T1 自举：首跑基线锁当前实测数（而非旧硬编码天花板 241——那是 v1 的 5 标签回弹洞）
set_env(236, None)
assert sbg.main() == 0
assert json.loads(sbg.STATE.read_text(encoding='utf-8'))['budget'] == 236, '自举必须锁实测数 236'
print('T1 自举锁定实测数 OK')

# T2 恒等 GREEN
set_env(236, 236)
assert sbg.main() == 0
print('T2 恒等 GREEN OK')

# T3 charlie 篡改场景：+1 标签立即 RED（v1 缺陷：237 仍 GREEN 放行）
set_env(237, 236)
assert sbg.main() == 1, '篡改 +1 必须 RED'
print('T3 篡改 +1 RED OK')

# T4 计数下降 → 基线自动收紧（治理红利锁死）
set_env(234, 236)
assert sbg.main() == 0
assert json.loads(sbg.STATE.read_text(encoding='utf-8'))['budget'] == 234, '基线必须自动收紧到 234'
print('T4 自动收紧 OK')

# T5 收紧后的回弹被拦
set_env(235, 234)
assert sbg.main() == 1, '收紧后回弹必须 RED'
print('T5 收紧后回弹 RED OK')

# T6 合法上涨：先经放松通道（改状态文件 budget）再 +1 → GREEN
set_env(237, 237)
assert sbg.main() == 0
print('T6 放松通道 +1 GREEN OK')

# T7 状态文件损坏 fail-closed：拒读、不静默重锚基线
set_env(236, None)
sbg.STATE.write_text('{broken json', encoding='utf-8')
assert sbg.main() == 1, '状态文件损坏必须 RED'
print('T7 损坏 fail-closed OK')

# 防御性还原模块全局（本文件单进程直跑不依赖它，防未来被合跑时串环境）
sbg.INDEX, sbg.STATE = _REAL_INDEX, _REAL_STATE
print('\nscript_budget_gate: ALL 7 TESTS PASSED')
