# 渐进式披露技能布局指南（references 活体示范）

本文件是「技能深度资料（L3）」的活体示范：它不会被注入模型上下文，
只有当模型在处理任务时判断需要深入了解该技能，才会用 read_file 按需加载。

## 三级架构

| 级别 | 内容 | 何时进入模型上下文 |
|---|---|---|
| L1 目录 | 每技能一行：name(id)：desc≤60字〔触发词〕 | 常驻（compose_prompt 自动带） |
| L2 正文 | SKILL.md 正文（去 frontmatter） | 关键词命中/路由评分选中时 |
| L3 深料 | references/ 与技能目录内文本文件 | 模型自主 read_file，按需 |

## 布局规范（对标 Anthropic Skills / agentskills.io）

```
skills/<id>/
├── SKILL.md            # L2 正文（frontmatter 含 name/description≤60字/triggers）
├── references/         # L3 深度资料（模型按需 read_file）
│   ├── *.md
│   └── ...
└── skill.json          # （可选）双形态兼容视图
```

## 写作纪律

1. description ≤60 字——它是 L1 目录行与路由评分的唯一依据，写清「干什么+何时用」。
2. 正文保持精炼（目标 <500 字）：高频必需内容才进 L2；细节、长清单、示例全部下沉 L3。
3. L3 文件命名即导航：`api-reference.md`、`examples.md`、`checklist.md`。
