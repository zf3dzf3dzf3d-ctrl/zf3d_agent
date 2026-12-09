/* dog-guard-cleanup.js — 修复“安全助手(小狗守卫)打开后无法关闭”
 * 背景：app-dog-guard.js / dog-guard-chat.js 已被移除（备份于 private/备份/dog-guard-移除备份/），
 * 但历史会话的 localStorage（dogGuardEnabled=1）与残留 DOM 仍会让守卫按钮/面板出现且无法关闭。
 * 本脚本：1) 清除开启标记并持久化；2) 移除残留按钮与面板 DOM；3) 若按钮将来被其它代码重建，也自动再次移除。
 */
(function () {
    'use strict';
    if (window.__DOG_GUARD_CLEANUP__) return;
    window.__DOG_GUARD_CLEANUP__ = true;

    var SET_KEY = 'dogGuardEnabled';

    function clearFlag() {
        try {
            localStorage.removeItem(SET_KEY);
            localStorage.setItem(SET_KEY, '0');
            localStorage.removeItem('dogGuardX');
            localStorage.removeItem('dogGuardY');
        } catch (e) { }
    }

    function cleanup() {
        // 1) 残留按钮
        var btn = document.getElementById('dogGuardBtn');
        if (btn) {
            btn.classList.remove('dog-guard-btn--on');
            btn.style.display = 'none';
            btn.setAttribute('aria-pressed', 'false');
            // 若其行容器整体只为守卫服务，则整行隐藏
            var row = btn.closest('.studio-switch-row, .zf-dock-btn-wrap, li, .switch-row');
            if (row && row !== document.body) row.style.display = 'none';
        }
        // 2) 残留面板/悬浮窗（dog guard 聊天面板等）
        var panelIds = ['dogGuardPanel', 'dogGuardChatPanel', 'dog-guard-panel', 'dogChatPanel'];
        panelIds.forEach(function (id) {
            var el = document.getElementById(id);
            if (el) el.remove();
        });
        document.querySelectorAll('.dog-guard-panel, .dog-guard-chat, [data-dog-guard-panel]').forEach(function (el) { el.remove(); });
        // 3) 记录全局引用清空，避免其它脚本误用
        try { if (window.App) { window.App._dogGuardEl = null; } } catch (e) { }
    }

    clearFlag();
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', cleanup);
    } else {
        cleanup();
    }
    /* ===== 【FPS攻坚 P0 2026-12-05】旧实现两大烧点治理：
       ① MO 挂 documentElement+subtree，流式输出每个 token 追加都同步跑 cleanup()，
          而 cleanup 内有全页 querySelectorAll('.dog-guard-panel,...')——窗口越多/消息越多烧得越狠；
       ② setInterval(cleanup,3000) 常驻全页扫描，页面隐藏时也在跑。
       治理：MO 回调加 addedNodes 特征预筛（新增节点 id/class 含 dog-guard 特征才 cleanup，
       绝大多数变更 0 成本跳过）+ 200ms 合帧节流；兜底轮询 3s→15s 且 document.hidden 跳过。
       漏网场景（残留面板藏在大容器内整体挂载）由 15s 兜底轮询覆盖，功能无感知差异。 */
    function scheduleCleanup() {
        if (scheduleCleanup._t) return;
        scheduleCleanup._t = setTimeout(function () {
            scheduleCleanup._t = null;
            if (!document.hidden) cleanup();
        }, 200);
    }
    setInterval(function () { if (!document.hidden) cleanup(); }, 15000);
    try {
        new MutationObserver(function (muts) {
            for (var i = 0; i < muts.length; i++) {
                var added = muts[i].addedNodes;
                if (!added || !added.length) continue;
                for (var j = 0; j < added.length; j++) {
                    var n = added[j];
                    if (n.nodeType !== 1) continue;
                    var sig = (n.id || '') + ' ' + (typeof n.className === 'string' ? n.className : '');
                    if (/dog-?guard|dogChat/i.test(sig)) { scheduleCleanup(); return; }
                }
            }
        }).observe(document.documentElement, { childList: true, subtree: true });
    } catch (e) { }
})();
