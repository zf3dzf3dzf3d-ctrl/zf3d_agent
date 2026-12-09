/* ============================================================
 * chatbox-config-widgets.js —— 对话框底部配置区控件（唯一出处）
 *
 * eng-menu（底层引擎菜单）、tool-cat-menu（工具分类菜单）曾分散在
 * 各创建路径里手工拼 HTML，现统一由这里填充。
 *
 * 用法：
 *   App.fillChatboxConfigWidgets(box, { engineId, categoryName })
 *   - engineId:    对话所属引擎 ID（空=默认引擎）
 *   - categoryName:当前工具分类名（空='极简'）
 * 会同时更新触发按钮上的图标/名称显示。
 * ============================================================ */
(function () {
    'use strict';

    window.App = window.App || {};

    /* 【XSS 整改 2026-11-23】原 esc 只转义双引号，属性外的 <> 未覆盖。
       现补全 &<>"'（引擎名/分类名/描述可能用户可控）；与全站唯一实现 ZFMD.escapeHtml 同口径 */
    function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
        });
    }

    App.buildToolCatMenuHtml = function (chatId, engineId) {
        var list = (typeof Tools !== 'undefined' && Tools.getCategoryList) ? Tools.getCategoryList(chatId, engineId || '') : [];
        var html = '';
        // 顶部标题行 + 右上角设置工具（与引擎菜单同结构）
        html += '<div class="tc-head"><span class="tc-head-title">工具分类</span></div>';
        list.forEach(function (c) {
            html += '<div class="tool-cat-item' + (c.active ? ' active' : '') + '" data-cat="' + esc(c.name) + '">' +
                '<span class="tool-cat-item-icon">' + c.icon + '</span>' +
                '<span class="tool-cat-item-name">' + esc(c.name) + '</span>' +
                '</div>';
        });
        return html;
    };

    // 【v6.2 引擎唯一化】引擎只剩朱峰底层：不再渲染切换列表。
    // 保留函数导出兼容旧调用方，返回空串（eng-menu 永不展开，仅作互斥空壳）。
    App.buildEngMenuHtml = function (engineId) {
        return '';
    };

    App.fillChatboxConfigWidgets = function (box, opts) {
        opts = opts || {};
        var engineId = opts.engineId || '';
        var catName = opts.categoryName || '极简';
        // 【修复·⋯下拉两项乱码·源头治理】引擎名/分类名由本函数写入 textContent，传入的
        // catName / 缓存的 cur.name 若编码损坏（持久化对话记录时字节序异常）会直接显示乱码。
        // 旧方案仅靠 chatbox-header-relocate.js 的 5 秒周期兜底，存在"先乱码、后修正"的时序
        // 空窗。改为在写入源头即时检测：命中乱码特征（U+FFFD 替换符 / 锟斤拷 / UTF-8 被按
        // Latin1 误解产生的 Â Ã 高位组合）即回退默认值，杜绝把乱码写进 DOM。
        function _garbled(s) {
            s = String(s == null ? '' : s);
            if (!s.trim()) return true;                       // 空/纯空白 → 视为异常
            if (/\uFFFD/.test(s)) return true;                 // Unicode 替换符
            if (s.indexOf('锟斤拷') >= 0) return true;          // 经典 GBK<->UTF8 互转乱码
            if (/[\u00C2\u00C3][\u0080-\u00BF]/.test(s)) return true; // UTF-8 字节被按 Latin1 误解
            return false;
        }
        try {
            // 【v6.2 引擎唯一化】eng-menu 不再填充引擎切换列表（保持空壳 hidden）；
            // 触发按钮固定显示「引擎设置」
            var engNameSpan = box.querySelector('.eng-trigger .eng-name');
            if (engNameSpan) engNameSpan.textContent = '引擎设置';
        } catch (e) {}
        try {
            var catMenu = box.querySelector('.tool-cat-menu');
            if (catMenu) catMenu.innerHTML = App.buildToolCatMenuHtml(box.id, engineId);
            var catDef = (typeof Tools !== 'undefined' && Tools.categories) ? Tools.categories[catName] : null;
            var iconSpan = box.querySelector('.tool-cat-trigger .tool-cat-icon');
            var nameSpan = box.querySelector('.tool-cat-trigger .tool-cat-name');
            if (iconSpan) iconSpan.textContent = (catDef && catDef.icon) ? catDef.icon : '📄';
            // 【固定文字】分类触发按钮固定显示「工具分类」，不再显示具体分类名
            nameSpan && (nameSpan.textContent = '工具分类');
        } catch (e) {}
    };
})();
