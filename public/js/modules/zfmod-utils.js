/* ES Module 试点·工具模块（delta 2026-12-04）
 * P1 解构「无构建巨石体系」示范：浏览器原生 <script type="module">，零构建零 node 工具链。
 * 区内约定：public/js/modules/ 下新代码一律 ES module——显式 import 依赖、
 * 不挂 window 全局、文件 ≤800 行（tools/quality/newjs_line_limit.py 执法）。 */
export function escapeHtml(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

export function nowStamp() {
  var d = new Date();
  var p = function (n) { return (n < 10 ? '0' : '') + n; };
  return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) +
    ' ' + p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
}
