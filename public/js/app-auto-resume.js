// ========== app-auto-resume.js - 🔄 重启后自动续跑未完成对话 ==========
// 功能：
//  服务器重启（或页面刷新）后，若某对话框持久化状态仍是「发送中」(isSending=true)，
//  而池内已无该对话的活动 Turn（对账已收敛为空闲），说明任务中断——
//  延迟数秒后自动隐形补发一次「继续工作」消息（复用 App.triggerContinueRound），
//  让 Agent 循环接着跑，无需用户手动点继续。
// 安全设计：
//  1. 每次页面加载只执行一次检测（sessionStorage 防重入）；
//  2. 延迟 12 秒启动，等待 Store 会话恢复 + 池对账（agent-05）完成；
//  3. 只补发一次，补发前再查 isSending/_verifyActive 防重复；
//  4. 若后端 pool_resume 已重投该 Turn（对账显示服务器侧仍在跑），则跳过不补发。
//  5. 【⑥盲区修复 2026-12-03 charlie】尾部悬挂工具日志（role='tool_call'/type='tool'）
//     且无后续 assistant 收尾的窗，isSending 可能已复位——同样视为中断候选补发。
// 依赖：Store、App.triggerContinueRound（agent-01-project-memory.js）。加载顺序放其后。
(function () {
    'use strict';

    var _RESUME_FLAG = 'auto_resume_done_' + Date.now(); // 每次页面加载一个新 key，天然防同页重入

    function _getChats() {
        try { if (window.App && App.chatBoxes && App.chatBoxes.length) return App.chatBoxes; } catch (e) {}
        try { return (window.Store && Store.data && Store.data.chatBoxes) || []; } catch (e) { return []; }
    }

    function _findBox(chat) {
        try { return document.getElementById(chat.id) || (App.chatBoxes && App.chatBoxes.indexOf(chat) >= 0 ? chat.el : null); } catch (e) { return null; }
    }

    function _toast(msg) {
        try {
            var t = document.createElement('div');
            t.style.cssText = 'position:fixed;top:52px;right:16px;z-index:100000;max-width:360px;' +
                'padding:10px 14px;border-radius:10px;font-size:13px;line-height:1.5;' +
                'background:rgba(20,24,32,.92);border:1px solid rgba(90,200,140,.5);' +
                'color:#e8eef7;box-shadow:0 8px 24px rgba(0,0,0,.35);white-space:pre-wrap;';
            t.textContent = msg;
            document.body.appendChild(t);
            setTimeout(function () {
                t.style.transition = 'opacity .4s'; t.style.opacity = '0';
                setTimeout(function () { try { t.remove(); } catch (e) {} }, 450);
            }, 4200);
        } catch (e) {}
    }

    /* 【⑥盲区修复 2026-12-03 charlie】判定窗的持久化历史尾部是否悬挂工具日志而无
       assistant 收尾：从尾往前找，跳过 meta/typing 占位；首个真实条目为
       role='tool_call'/type='tool'/'tool_call'/role='tool' → 悬挂=true；
       首个真实条目是 assistant/user → 不悬挂（轮次已自然收尾）。 */
    function _tailToolPending(chat) {
        try {
            var h = chat.history || (chat._persisted && chat._persisted.history) || [];
            for (var i = h.length - 1; i >= 0; i--) {
                var m = h[i];
                if (!m || m.type === 'typing') continue;
                if (m._meta) continue; // 打字中占位等元数据
                var r = String(m.role || '');
                var ty = String(m.type || '');
                var isToolLog = (r === 'tool_call' || r === 'tool' || ty === 'tool' || ty === 'tool_call');
                if (isToolLog) return true;
                return false; // 首个真实条目非工具日志：已收尾
            }
        } catch (e) {}
        return false;
    }

    function _checkPoolActive(cb) {
        // 询问服务器侧池是否仍有活动 Turn（pool_resume 重投成功则不补发）
        try {
            fetch('/api/chat-pool/active', { cache: 'no-store' })
                .then(function (r) { return r.json(); })
                .then(function (j) { cb(!!(j && (j.active || (j.turns && j.turns.length) || j.running))); })
                .catch(function () { cb(false); });
        } catch (e) { cb(false); }
    }

    function _run() {
        if (window.__autoResumeRan) return;
        window.__autoResumeRan = true;
        try { sessionStorage.setItem(_RESUME_FLAG, '1'); } catch (e) {}

        var chats = _getChats();
        if (!chats.length) return;

        // 找出「持久化为发送中」但本地循环已死（无 abortController 且不在池中运行）的对话
        var candidates = [];
        chats.forEach(function (chat) {
            if (!chat) return;
            var persistedSending = chat.isSending === true ||
                (chat._persisted && chat._persisted.isSending === true);
            var loopAlive = !!(chat.abortController || (chat.queue && chat.queue.length) || chat._verifyActive);
            /* 【⑥盲区修复 2026-12-03 charlie】原判定只认 isSending——若窗的持久化尾部是
               工具调用/结果日志（role='tool_call'/type='tool'）而无后续 assistant 收尾，
               说明轮次在「工具执行完→模型回复前」被斩断（isSending 已复位，永不补发）。
               补第二判定路径：尾部悬挂工具日志且循环已死 → 同样视为中断候选。 */
            var tailToolPending = _tailToolPending(chat);
            if ((persistedSending || loopAlive || tailToolPending) && !chat.abortController && !(chat.queue && chat.queue.length)) {
                /* 【防误报】若最后一条 AI 消息已是「✅ 任务完成」，说明任务其实跑完了，
                   只是 isSending 标志未落盘重置——纠正状态、不算中断、不弹提示 */
                try {
                    var _h = chat.history || [];
                    for (var _i = _h.length - 1; _i >= 0; _i--) {
                        if (_h[_i] && _h[_i].role === 'assistant' && !_h[_i]._meta) {
                            if (String(_h[_i].content || '').indexOf('✅ 任务完成') !== -1) {
                                chat.isSending = false;
                                return;
                            }
                            break; // 只看最后一条真实 AI 消息
                        }
                    }
                } catch (e) {}
                candidates.push(chat);
            }
        });
        if (!candidates.length) return;

        _checkPoolActive(function (poolBusy) {
            var resumed = 0;
            candidates.forEach(function (chat) {
                // 池在跑（pool_resume 已重投）→ 前端对账会接管，不补发
                if (poolBusy) return;
                if (chat.isSending || chat._verifyActive || chat.abortController) return;
                var box = _findBox(chat);
                if (!box) return;
                if (typeof App.triggerContinueRound !== 'function') return;
                try {
                    App.triggerContinueRound(box, chat);
                    chat.isSending = false; // 【⑥修复】补发后清尾部悬挂态，防下次误判重发
                    resumed++;
                } catch (e) {}
            });
            if (resumed > 0) {
                _toast('🔄 检测到 ' + resumed + ' 个对话在重启时任务中断，已自动补发「继续工作」，任务续跑中…');
            }
        });
    }

    // 延迟 12 秒：等 Store 会话恢复、池对账收敛、后端 pool_resume 重投完成
    function _boot() {
        setTimeout(_run, 12000);
    }
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', _boot);
    } else {
        _boot();
    }
})();
