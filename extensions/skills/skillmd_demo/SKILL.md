---
name: SKILL.md示例技能
description: 演示「纯 SKILL.md 形态」技能——只放一个 SKILL.md 文件即可注册为技能（对齐 Anthropic Agent Skills 规范），无需 skill.json
triggers:
  - skillmd示例
  - 技能规范演示
tools: [read_file, search_in_files]
popularity: 0.8   # 市场先验字段示例（P2-2）：0~1，折算进路由热度信号（上限60%满格）
---
本技能是「SKILL.md 适配层 v2」的活体演示：目录里**只有一个 SKILL.md**（frontmatter + 正文），没有 skill.json，系统自动识别注册。

适用场景：当用户提到「skillmd示例」或「技能规范演示」时，向用户讲解——

1. **放包即用**：把任意大厂（Anthropic/Claude Code 等）SKILL.md 技能包原样拷进 `extensions/skills/<id>/`，无需改任何文件即可被识别。
2. **双形态兼容**：目录里同时有 skill.json 和 SKILL.md 时，json 优先、md 补缺（description/tools/triggers）。
3. **方言归一**：`allowed-tools`/`when_to_use`/`disable-model-invocation` 等大厂方言字段自动映射到本系统字段。
4. **体检接口**：`GET /api/ext/skills/validate` 可在导入第三方技能前做预检（frontmatter 完整性/正文长度/方言提示）。
5. **标准导出**：`GET /api/ext/skills/export?id=<id>` 输出标准双文件形态，可直接分享给其他 Agent 生态。

管理接口示例：`POST /api/ext/skills/set_enabled {"id":"skillmd_demo","enabled":false}` 停用本演示技能（纯 md 技能写 .enabled 侧车，不污染本文件）。
