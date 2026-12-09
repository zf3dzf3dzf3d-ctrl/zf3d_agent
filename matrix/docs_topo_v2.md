
## 第4步v2·真AFlow拓扑变异算子（alpha，2026-11-27）

落实第4步挂账「加节点/换路径而不只是流量再分布」，零 LLM 确定性扩展：

- **ADD_NODE**（topology.ExecTopology.op_add_node）：把层注册表里「注册了但没进管线」的层转正插入（默认 llm 兜底前，可指定 at）。提案证据=**影子卷独奏探针**：候选层单独跑一遍影子卷，答对 ≥1 题才提案；守护门再对全管线评估裁决（准确率不降+时延带宽内才接受）。
- **PATH_SWAP**（op_path_swap）：高命中率层（probed≥10 且 answered≥50%）若被压在管线第 2 位之后，提案跨位提到 1 号位（保守目标，不抢 memo 头位）。非相邻移动，与 REORDER 只换相邻互补。
- 守护链路新增两处防御：算子返回 None（未注册/兜底层/重复入管线）→ 提案跳过不崩；BYPASS 提案缺 state 时从参数完整重建，坏提案**必须走守护门裁决并留痕**，不允许静默吞掉。
- 单测 test_topology_v2.py：19 断言全绿（含独奏探针三分类：能答对/永不命中/hit但答错）。
- 三夜演示 runs/topo_v2_20261127_200347/：基线 3/5(p50=1.50ms) → Night1 ADD_NODE temporal 转正 4/5 → Night2 semantic 转正 5/5 → Night3 注入 BYPASS rule 坏提案被守护门拒绝留痕；终态 5/5 p50=0.0018ms，账本 eval/accept/reject 全程可回放。
