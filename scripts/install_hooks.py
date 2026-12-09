# -*- coding: utf-8 -*-
"""钩子说明（工程基建总纲 P1.2 20261123，本脚本已退役）。

【20261123 重要修正】本仓 core.hooksPath=.githooks（仓库 2026-11-22 已复活
自己的入库卫生闸门），装进 .git/hooks 的钩子永不生效。本脚本最初误装到
.git/hooks，已删除错装文件；门禁棒已直接并入 .githooks/pre-commit 链
（第三棒：tools/hooks/pre_commit_gate.py，暂存卫生硬拦 + 计数器软警告），
随仓库走，clone 即生效，无需任何安装脚本。

钩子链全貌（.githooks/pre-commit）：
  第一棒 tools/hygiene_gate.py            五查卫生（与快照守护共用规则源）
  第二棒 scripts/check_plugin_only.py     一切皆插件门禁（R1~R6）
  第三棒 tools/hooks/pre_commit_gate.py   暂存区卫生 + 反模式计数器（软警告）

硬拦关系：计数器"只许降不许涨"的硬拦在 scripts/run_checks.py（手动全量门禁
/ 未来 CI）；钩子里软警告的理由与升级路径见验收报告 §5.6。
应急豁免：git commit --no-verify 或 ZF_SKIP_HYGIENE_GATE=1（整链跳过）。
"""
print(__doc__)
