/* modules/boot.js — 模块区唯一入口（前端模块化迁移计划 P4 · 2026-12-05）
 * index.html 只有一个内联 module 标签导入本文件；后续迁移一律在这里加 import。
 * 区内纪律：显式 import、不挂 window、≤800 行（newjs_line_limit 执法）。 */
import { escapeHtml } from './zfmod-utils.js';

// 加载链路自证：文档根上打引导完成标记（迁移期排障用，迁完第三批后移除）
document.documentElement.dataset.zfmodBooted = '1';

// 叶子工具桥接（第一批迁移的兼容期手法，docs/前端模块化迁移计划.md）：
// canonical 实现在 modules/zfmod-utils.escapeHtml；巨石里的重复实现（如 app-filetree
// 的 _ftEsc）改为委托此处桥接，引导未加载时各自保留本地回退。
window.zfModEscapeHtml = escapeHtml;
