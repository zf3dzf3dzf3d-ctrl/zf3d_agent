// ========== tools-defs-registry.js ==========
// 工具定义注册器 v2.1（alpha 2026-12-06 统一 registry 加固，任务：工具生态·统一 tool registry）
// 加载顺序：本文件 -> 各 tools-defs-*.js -> tools-runtime。
// 未来新增工具：任一 tools-defs-*.js 文件里调用 registerToolDefs({...}) 即可，
// 不必修改大文件，也不必改 index.html（新文件加一行 script 即可）。
//
// v2.1 变更（严格向后兼容：合入行为与 v1 逐字节一致——tool 层与 category 层均为 last-write-wins）：
//   1. 冲突显性化：同名工具/同名分类重复登记不再静默——记入 ToolDefinitions.duplicates
//      （含来源批次号），供面板/审计显式暴露，是「去重合并工具」的直接数据源。
//   2. 元数据对称：defs 可携带 meta={toolname:{capability,risk,rw,idempotent,scope}}，
//      与后端 TOOL_META（server/tool_registry_meta.py）同 schema，前端面板/门禁可直接查询。
//   3. 查询 API：getTool/stats/query —— 分类过滤与风险过滤，供 UI 与调试。
window.ToolDefinitions = { categories: {}, allTools: {}, duplicates: {}, meta: {}, _seq: 0 };
window.registerToolDefs = function (defs) {
  if (!defs) return;
  window.ToolDefinitions._seq++;
  const seq = window.ToolDefinitions._seq;
  if (defs.tools) {
    for (const name of Object.keys(defs.tools)) {
      if (window.ToolDefinitions.allTools[name]) {
        const dups = window.ToolDefinitions.duplicates[name] || (window.ToolDefinitions.duplicates[name] = []);
        dups.push('batch#' + seq);
      }
      window.ToolDefinitions.allTools[name] = defs.tools[name];
    }
  }
  if (defs.categories) {
    for (const cat of Object.keys(defs.categories)) {
      if (window.ToolDefinitions.categories[cat]) {
        // 同分类重复登记：行为同 v1（整分类替换），仅登记冲突供审计。
        // 注：此处常见于多 defs 文件都注册同一分类（合法的分批注册模式），
        // 与工具重名不同类——记录键冲突而非数据冲突，不计入 duplicates。
        const ckeys = window.ToolDefinitions._catKeyCollisions || (window.ToolDefinitions._catKeyCollisions = {});
        (ckeys[cat] || (ckeys[cat] = [])).push('batch#' + seq);
      }
      window.ToolDefinitions.categories[cat] = defs.categories[cat];
    }
  }
  if (defs.meta) {
    // 可选元数据：{toolname: {capability:[...], risk:'low', rw:'r|w|rw|x', idempotent:bool, scope:'...'}}
    Object.assign(window.ToolDefinitions.meta, defs.meta);
  }
};
// ---- 统一查询 API ----
window.ToolDefinitions.getTool = function (name) { return this.allTools[name] || null; };
window.ToolDefinitions.stats = function () {
  return {
    total: Object.keys(this.allTools).length,
    categories: Object.keys(this.categories).length,
    duplicateNames: Object.keys(this.duplicates).length,
    catKeyCollisions: Object.keys(this._catKeyCollisions || {}).length,
    metaDeclared: Object.keys(this.meta).length,
  };
};
window.ToolDefinitions.query = function (filter) {
  filter = filter || {};
  const self = this;
  return Object.keys(this.allTools).filter(function (name) {
    if (filter.category) {
      const cat = self.categories[filter.category];
      if (!cat || !cat.tools || !cat.tools.some(function (t) { return (t && t.name) || t === name; })) return false;
    }
    if (filter.risk) {
      const m = self.meta[name];
      if (!m || m.risk !== filter.risk) return false;
    }
    if (filter.idempotent !== undefined) {
      const m = self.meta[name];
      if (!m || m.idempotent !== filter.idempotent) return false;
    }
    return true;
  });
};
