# .zplug 插件共享包格式 v1（zplug@1）

> 「一切皆插件」跨智能体共享格式。任何遵循本格式的宿主可互认插件包。

## 包结构
`.zplug` 文件 = **ZIP 字节流 + `\n` + 一行签名 JSON**（UTF-8）。

ZIP 内为插件目录内容（manifest.json 必须在根），签名 JSON：
```json
{"sha256": "<zip字节流的sha256>", "manifest_sha256": "...", "plugin": "<id>", "format": "zplug@1"}
```

## manifest.json 必填字段
| 字段 | 说明 |
|---|---|
| id | `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$` |
| spec | 数字 `1` |
| entry | `{"py": "main.py"}` |
| capabilities | 已知能力白名单子集（见下） |

## 能力白名单（gate3）
`tool.register` `log.write` `plugin.manage` `net.fetch` `ui.mount` `event.listen` `store.write` `http.route`

## 导入四道闸
1. **大小闸**：包 ≤ 10MB
2. **结构闸**：manifest.json 存在、spec==1、id 合法、zip 条目无 `..`/绝对路径/盘符
3. **能力闸**：capabilities ⊆ 白名单
4. **签名闸**：footer sha256 与 zip 字节一致（篡改即拒）

## 导入行为
解包到 `plugins/<id>/`，**不自动 enable**（需管理器显式启用）。

## 参考实现
- 导出/导入：`plugins/zplug.core/main.py`（export_zplug / import_zplug）
- 端点：POST `/api/plugin-manager/zplug-export|zplug-import`（X-Plugin-Token 门禁，仅 exports/|uploads/ 取包）
- 跨智能体互认：POST `/api/bridge/mcp`（tools/list | tools/call | manifest，同 token 门禁）

## 样本包
`exports/tool.file-tools.zplug`（由 zplug.core 实际导出，可作互认测试向量）

## 工具计数口径（终验固化）
工具总数 = 内核 tools 表注册数 + route 型挂载数（如 bridge.mcp 挂 dispatcher，不进 tools 表）。例：终验 tools 表 24 + route 挂载 1 = 25。
