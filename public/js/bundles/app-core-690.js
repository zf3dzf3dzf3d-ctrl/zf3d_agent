/* bundle_assets.py 生成（fix4 白屏税治理）：勿手改，改源文件后重跑 --apply */
/* ==== app-logmaster.js ==== */
// ========== app-logmaster.js - 📊 日志大师 & 🧠 上下文大师 ==========
// 功能：
//   1. 对话日志面板（chatbox-logpanel）右上角 Tab 栏内新增两个按钮：
//      📊 日志大师 —— 打包本对话日志统计 + 全部错误日志，发送到新对话让 AI 检查有没有问题/bug 并优化
//      🧠 上下文大师 —— 打包本对话最后一次发送给 AI 的完整上下文，发送到新对话让 AI 找出上下文不合理/bug 的地方并修复
//   2. 实现方式参照 app-toolmaster.js：报告写入 localStorage 暂存 → 新建对话（继承引擎/模型）→ 报告作为首条用户消息自动发送
Object.assign(App, {
    // ===== 📊 日志大师：入口 =====
    logMaster: function(srcBox) {
        var self = this;
        try {
            var chat = self._logMasterFindChat(srcBox);
            var logs = [];
            try { logs = Store.getLogs() || []; } catch (e) {}
            var errLogs = logs.filter(function(l) { return l && l.level === 'error'; });
            if (!logs.length) { self._logMasterToast('当前没有任何日志可分析'); return; }

            // ---- 组装报告：统计概览 + 错误明细 + 全部日志（截断）----
            var lines = [];
            lines.push('===== 📊 运行日志诊断报告 =====');
            lines.push('生成时间: ' + new Date().toLocaleString());
            // 统计概览
            var byLevel = {}, byAction = {};
            logs.forEach(function(l) {
                var lv = l.level || 'unknown'; byLevel[lv] = (byLevel[lv] || 0) + 1;
                var ac = l.action || 'unknown'; byAction[ac] = (byAction[ac] || 0) + 1;
            });
            lines.push('总日志: ' + logs.length + ' 条 | 错误: ' + (byLevel.error || 0) + ' | 警告: ' + (byLevel.warn || 0));
            lines.push('');
            lines.push('【按类别统计】');
            Object.keys(byAction).map(function(k) { return { a: k, c: byAction[k] }; })
                .sort(function(x, y) { return y.c - x.c; })
                .forEach(function(it, i) { lines.push((i + 1) + '. ' + it.a + ' — ' + it.c + ' 条'); });
            lines.push('');
            // 错误明细（重点，逐条完整）
            lines.push('【全部错误日志】共 ' + errLogs.length + ' 条');
            errLogs.forEach(function(l, i) {
                lines.push('--- 错误#' + (i + 1) + ' [' + new Date(l.ts || 0).toLocaleString() + '] ' + (l.action || '') + ' ---');
                lines.push(l.detail || '(无详情)');
            });
            lines.push('');
            // 全部日志（截断到最近 200 条，单条详情截 300 字）
            var recent = logs.slice(-200);
            lines.push('【最近日志】(最多 200 条，单条截断 300 字)');
            recent.forEach(function(l) {
                var d = String(l.detail || '');
                if (d.length > 300) d = d.slice(0, 300) + '…[截断]';
                lines.push('[' + (l.level || '') + '] ' + (l.action || '') + (d ? ' — ' + d : ''));
            });

            var reportText = lines.join('\n');
            var prompt = reportText + '\n\n=====\n' +
                '以上是本系统的「运行日志诊断报告」（含统计概览、全部错误日志明细和最近日志）。' +
                '请你仔细检查这些日志有没有问题：逐条分析错误/警告的含义，定位可能的 bug 或异常模式，判断哪些是偶发、哪些是系统性问题，并给出具体的检查结论和优化修复建议（涉及代码的给出修改位置和内容）。';

            self._logMasterSendToNewChat(srcBox, chat, prompt, '📊 日志诊断', 'logmaster');
            self._logMasterToast('📊 已打包 ' + logs.length + ' 条日志（含 ' + errLogs.length + ' 条错误），正在发送到新对话分析…');
        } catch (e) {
            console.error('[LogMaster]', e);
            self._logMasterToast('日志大师执行出错: ' + e.message);
        }
    },

    // ===== 🧠 上下文大师：入口 =====
    contextMaster: function(srcBox) {
        var self = this;
        try {
            var chat = self._logMasterFindChat(srcBox);
            var ctx = (chat && chat._lastContext) ? chat._lastContext : '';
            if (!ctx) { self._logMasterToast('本对话还没有发送过请求，暂无上下文可分析'); return; }

            // 解析并组装报告
            var lines = [];
            lines.push('===== 🧠 上下文诊断报告 =====');
            lines.push('生成时间: ' + new Date().toLocaleString());
            var parsed = null;
            try { parsed = JSON.parse(ctx); } catch (e) {}
            if (parsed && parsed.messages) {
                var msgs = parsed.messages;
                // 构成统计
                var byRole = { system: 0, user: 0, assistant: 0, tool: 0, other: 0 };
                var charByRole = { system: 0, user: 0, assistant: 0, tool: 0, other: 0 };
                var totalChars = 0;
                msgs.forEach(function(m) {
                    if (!m || !m.role) return;
                    var t = '';
                    if (typeof m.content === 'string') t = m.content;
                    else if (m.content) { try { t = JSON.stringify(m.content); } catch (e) {} }
                    if (m.tool_calls && m.tool_calls.length) { try { t += '\n' + JSON.stringify(m.tool_calls); } catch (e) {} }
                    var r = byRole[m.role] !== undefined ? m.role : 'other';
                    byRole[r]++; charByRole[r] += t.length; totalChars += t.length;
                });
                var toolDefs = 0, toolDefChars = 0;
                if (parsed.tools && parsed.tools.length) {
                    toolDefs = parsed.tools.length;
                    try { toolDefChars = JSON.stringify(parsed.tools).length; } catch (e) {}
                    totalChars += toolDefChars;
                }
                lines.push('消息总数: ' + msgs.length + ' 条 | 工具定义: ' + toolDefs + ' 个 | 总字符: ' + totalChars.toLocaleString());
                lines.push('');
                lines.push('【上下文构成】');
                ['system', 'user', 'assistant', 'tool', 'other'].forEach(function(r) {
                    if (byRole[r] > 0) {
                        var pct = totalChars ? (charByRole[r] * 100 / totalChars).toFixed(1) : '0';
                        lines.push('- ' + r + ': ' + byRole[r] + ' 条 / ' + charByRole[r] + ' 字符 (' + pct + '%)');
                    }
                });
                lines.push('');
                // 消息序列（分层紧凑版：assistant 只留 tool_calls 调用名，tool 只留前 150 字）
                lines.push('【消息序列】(紧凑视图: tool 单条截150字, assistant全量保留)');
                msgs.forEach(function(m, i) {
                    if (!m || !m.role) return;
                    var t = '';
                    if (typeof m.content === 'string') t = m.content;
                    else if (m.content) { try { t = JSON.stringify(m.content); } catch (e) {} }
                    var cap = 800;
                    if (m.role === 'tool') {
                        // 修复：报错关键信息常在尾部（如退出码/异常堆栈），改为「头200字+尾300字」保尾截断
                        if (t.length > 500) t = t.slice(0, 200) + '…[中间省略]…' + t.slice(-300);
                    } else {
                        if (t.length > cap) t = t.slice(0, cap) + '…[截断]';
                    }
                    if (m.tool_calls && m.tool_calls.length) {
                        try { t += '\n[tool_calls] ' + m.tool_calls.map(function(tc){
                            var nm = (tc.function && tc.function.name) || '?';
                            var argStr = '';
                            if (tc.function && tc.function.arguments) {
                                argStr = String(tc.function.arguments);
                                if (argStr.length > 300) argStr = argStr.slice(0, 300) + '…[截断]';
                            }
                            return nm + '(' + argStr + ')';
                        }).join('; '); } catch (e) {}
                    }
                    lines.push('--- #' + (i + 1) + ' [' + m.role + '] ---');
                    lines.push(t || '(空内容)');
                });
            } else {
                // 非标准 JSON，原文截断给出
                lines.push('(上下文非标准 JSON，以下为原文前 20000 字)');
                lines.push(ctx.length > 20000 ? ctx.slice(0, 20000) + '…[截断]' : ctx);
            }

            var reportText = lines.join('\n');
            var prompt = reportText + '\n\n=====\n' +
                '以上是本系统「最后一次发送给 AI 的完整上下文」（含构成统计和完整消息序列）。' +
                '请你仔细检查这份上下文：找出其中不合理的地方（如重复内容、冗余消息、顺序错乱、角色错配、超长未截断、缺失关键信息等）和可能的 bug，逐条定位原因，并给出具体的修复方案（涉及代码的给出修改位置和内容）。';

            self._logMasterSendToNewChat(srcBox, chat, prompt, '🧠 上下文诊断', 'contextmaster');
            self._logMasterToast('🧠 已打包上下文报告（' + prompt.length + ' 字符），正在发送到新对话分析…');
        } catch (e) {
            console.error('[ContextMaster]', e);
            self._logMasterToast('上下文大师执行出错: ' + e.message);
        }
    },

    // ===== 公共：新建对话并发送报告（复用工具大师的链路思路）=====
    _logMasterSendToNewChat: function(srcBox, chat, prompt, title, tag) {
        var self = this;
        // 修复：createChatBox 第三参需要「模型配置 id」而非「模型ID」字符串（详见 app-toolmaster.js 同款修复）
        // 【修复】源模型失效时逐级回退（用户习惯 → 任意可用模型）
                var srcModelId = (typeof App._toolMasterResolveModelId === 'function') ? App._toolMasterResolveModelId(chat || {}) : null;
        var srcModelIdOverride = chat ? (chat._modelIdOverride || '') : '';
        var srcReasoningEffort = chat ? (chat._reasoningEffort || '') : '';
        var r = srcBox.getBoundingClientRect();
        var newBox = self.createChatBox(Math.round(r.left + 40), Math.round(r.top + 40), srcModelId);
        if (!newBox) { self._logMasterToast('新建对话失败（可能触发防风暴限制）'); return; }
        try { _zfMarkMaster(newBox, '日志大师'); } catch (e) {}
        // 回填源对话的模型ID/思考强度快照，防止新对话丢失
        try {
            var _lmChat = (newBox.el) ? newBox : null;
            if (_lmChat) {
                if (srcModelIdOverride) _lmChat._modelIdOverride = srcModelIdOverride;
                if (srcReasoningEffort) _lmChat._reasoningEffort = srcReasoningEffort;
            }
        } catch (e) {}
        // 兼容：createChatBox 返回的是 chat 对象（含 .el），统一转成 DOM 元素，避免 box.querySelector is not a function
        if (newBox.el) newBox = newBox.el;
        var attempts = 0;
        (function trySend() {
            attempts++;
            var newChat = null;
            for (var i = 0; i < (self.chatBoxes || []).length; i++) {
                if (self.chatBoxes[i].id === newBox.id) { newChat = self.chatBoxes[i]; break; }
            }
            if (newChat && !newChat.isSending && attempts < 20) {
                try { self.addMsg(newBox, prompt.substring(0, 120) + '…', 'user', newChat.modelId); } catch (e) {}
                newChat.history.push({ role: 'user', content: prompt });
                try { Store.addLog('info', newChat.id, tag, tag + ' 诊断报告已发送: ' + prompt.length + ' 字符'); } catch (e) {}
                try { self.updateChatTitle(newBox, title); } catch (e) {}
                self.sendToModel(newBox, newChat);
                try { self.activate(newBox); } catch (e) {}
            } else if (attempts < 20) {
                setTimeout(trySend, 300);
            }
        })();
    },

    _logMasterFindChat: function(box) {
        var boxes = this.chatBoxes || [];
        for (var i = 0; i < boxes.length; i++) {
            if (boxes[i].el === box || boxes[i].id === box.id) return boxes[i];
        }
        return null;
    },

    _logMasterToast: function(msg) {
        try {
            if (typeof this._showStormToast === 'function') { this._showStormToast(msg); return; }
        } catch (e) {}
        try { if (typeof this.addMsg === 'function' && this.chatBoxes && this.chatBoxes[0]) { this.addMsg(this.chatBoxes[0].el, msg, 'system'); } } catch (e) { console.log('[LogMaster]', msg); }
    },

    // ===== 往 header 第一排注入 📊 日志大师 / 🧠 上下文大师 按钮（原日志面板内按钮迁移到右上角）=====
    injectLogMasterButtons: function(box) {
        try {
            var row1 = box && box.querySelector('.chatbox-header-row1');
            if (!row1) return;
            var closeBtn = row1.querySelector('.hd-btn.close');
            var insertBefore = closeBtn || row1.firstChild;
            if (!insertBefore) return;
            if (!row1.querySelector('.logmaster-btn')) {
                var btn1 = document.createElement('button');
                btn1.className = 'hd-btn logmaster-btn master-icon';
                btn1.title = '日志大师：打包日志统计+全部错误日志发送给 AI，检查有没有问题/bug 并优化';
                btn1.textContent = '📊';
                btn1.addEventListener('click', function(e) {
                    e.stopPropagation(); e.preventDefault();
                    App.logMaster(box);
                });
                row1.insertBefore(btn1, insertBefore);
            }
            if (!row1.querySelector('.contextmaster-btn')) {
                var btn2 = document.createElement('button');
                btn2.className = 'hd-btn contextmaster-btn master-icon';
                btn2.title = '上下文大师：把最后一次发送给 AI 的完整上下文发给 AI，找出不合理/bug 的地方并修复';
                btn2.textContent = '🧠';
                btn2.addEventListener('click', function(e) {
                    e.stopPropagation(); e.preventDefault();
                    App.contextMaster(box);
                });
                row1.insertBefore(btn2, row1.querySelector('.hd-btn.close') || insertBefore);
            }
            // 兼容：旧位置（日志面板 actions）残留的同名按钮移除，避免双入口
            var lp = box.querySelector('.chatbox-logpanel');
            if (lp) lp.querySelectorAll('.logmaster-btn, .contextmaster-btn').forEach(function(b) { b.remove(); });
        } catch (e) {}
    },
});

// ===== 渲染钩子：renderLogPanel 后自动注入按钮（含动态新建/恢复的对话）=====
try {
    (function () {
        // 每次渲染后补挂（logpanel 内部 innerHTML 每次重建，按钮会消失，需重挂）
        var _origRender = App.renderLogPanel;
        if (typeof _origRender === 'function') {
            App.renderLogPanel = function(box) {
                var r = _origRender.apply(this, arguments);
                try { App.injectLogMasterButtons(box); } catch (e) {}
                return r;
            };
        }
        // 兜底：MutationObserver 监听 logpanel 打开时的重渲染（renderLogPanel 被其他模块覆盖时）
        var _origToggle = App.toggleLogPanel;
        if (typeof _origToggle === 'function') {
            App.toggleLogPanel = function(box) {
                var r = _origToggle.apply(this, arguments);
                try { setTimeout(function() { App.injectLogMasterButtons(box); }, 50); } catch (e) {}
                return r;
            };
        }
        // 兜底2：对话创建/绑定时直接注入到 header 第一排（不依赖日志面板打开）
        var _origCreate2 = App.createChatBox;
        if (typeof _origCreate2 === 'function') {
            App.createChatBox = function() {
                var b = _origCreate2.apply(this, arguments);
                if (b) { try { App.injectLogMasterButtons(b); } catch (e) {} }
                return b;
            };
        }
        var _origBind2 = App.bindChatBox;
        if (typeof _origBind2 === 'function') {
            App.bindChatBox = function(box, chat) {
                var r = _origBind2.apply(this, arguments);
                try { App.injectLogMasterButtons(box); } catch (e) {}
                return r;
            };
        }
    })();
} catch (e) { console.warn('[LogMaster] init failed', e); }
;

/* ==== app-nightfixmaster.js ==== */
// ========== app-nightfixmaster.js - 🌙 夜间修复大师 ==========
// 功能：点一下打包「夜间修复任务」发送到新对话（无头跑），让 AI 复盘每个对话课题、
//       排查 bug、生成只读巡检报告与工单。挂在大师集群下拉菜单内（app-mastercluster.js 注册）。
// 实现参照 app-filemaster.js：提示词 → _logMasterSendToNewChat 公共链路 → 新对话自动发送。
// v2（蜂群收口整改）：①只报告不修改（安全师/反驳师共识）；②cwd 写死项目根路径（反驳师③）；
//                    ③写档回读验证条款（进化师③）；④文案标明需手动触发（反驳师②）。
(function () {
    'use strict';

    function buildPrompt(rootPath) {
        var lines = [];
        lines.push('===== 🌙 夜间修复大师 · 对话课题复盘与 bug 排查任务 =====');
        lines.push('生成时间: ' + new Date().toLocaleString());
        // 【修复】不再写死 F:\..._5.7.0 盘符路径（换机器/改目录名即失效）：
        // 运行时经 GET /api/app-root 取服务端真实项目根（BASE_DIR）；取不到时用中性文案兜底，绝不假设盘符。
        lines.push('项目根目录: ' + (rootPath || '以服务端运行目录为准（勿假设盘符），必要时向用户确认') + '（所有读写/巡检一律以此路径为准）');
        lines.push('');
        lines.push('【你的角色】你是「夜间修复大师」，夜间值守的巡检专家：复盘本系统所有对话课题，');
        lines.push('排查遗留 bug、未完成任务、报错线索，输出巡检报告和待办工单，等用户醒来裁决。');
        lines.push('');
        lines.push('【本次任务】依次完成以下四步：');
        lines.push('1. 课题盘点：读取项目记录（private/记忆/、public/项目记录/）与长期计划（lp-* 未完成项），');
        lines.push('   列出每个对话课题的现状（进行中/已完成/卡住/遗留问题）；');
        lines.push('2. bug 排查：扫描 server/logs/ 的错误日志（fallback_events.jsonl 等）、git 近期提交、');
        lines.push('   运行 `git status --short` 看工作区是否有遗留未提交改动，找出可疑 bug 与半成品改动；');
        lines.push('3. 修复分级：把发现的问题按 P0(阻塞)/P1(影响功能)/P2(优化) 分级，');
        lines.push('   每条写清：文件位置、现象、根因猜测、修复方案、风险；');
        lines.push('4a. 写档纪律：凡用 project_record append/write 落档，必须写后回读验证非空，');
        lines.push('   防止「假 ok」——返回 ok 不等于写入成功，必须回读。');
        lines.push('');
        lines.push('【安全红线 · 必须严格遵守】');
        lines.push('① 白名单永不动：.git/、python/、node_modules/、private/记忆/ 只读不改；');
        lines.push('② 本轮【只报告不修改】：写入/替换/删除代码文件的操作一律禁止，');
        lines.push('   所有修复方案只写进工单，绝不擅动代码，等用户裁决后再执行；');
        lines.push('③ 唯一允许的写操作：用 project_record 落档报告（写后必须回读验证非空）；');
        lines.push('④ 结尾落档「🌙 夜间修复报告」：发现了什么/分级工单清单（文件位置+方案+风险），');
        lines.push('   供用户晨起审阅裁决。');
        lines.push('');
        lines.push('现在开始夜间巡检：本轮只巡检、只报告、只落工单，不修改任何代码，全程如实汇报。');
        return lines.join('\n');
    }

    App.nightFixMaster = function (srcBox) {
        var self = App;
        try {
            var chat = self._logMasterFindChat ? self._logMasterFindChat(srcBox) : null;
            // 【修复】先取服务端项目根再组提示词（/api/app-root → base_root），失败走中性文案
            fetch('/api/app-root', { cache: 'no-store' })
                .then(function (r) { return r.ok ? r.json() : null; })
                .catch(function () { return null; })
                .then(function (d) {
                    var root = (d && d.ok && d.base_root) ? String(d.base_root) : '';
                    var prompt = buildPrompt(root);
                    if (typeof self._logMasterSendToNewChat !== 'function') {
                        self._logMasterToast('夜间修复大师依赖日志大师公共链路，加载失败');
                        return;
                    }
                    self._logMasterSendToNewChat(srcBox, chat, prompt, '🌙 夜间修复', 'nightfixmaster');
                    if (self._logMasterToast) self._logMasterToast('🌙 夜间修复任务已发送到新对话（无头跑，需手动触发）：AI 将只读巡检课题/排查 bug 并落档修复报告与工单…');
                });
        } catch (e) {
            console.error('[NightFixMaster]', e);
            if (self._logMasterToast) self._logMasterToast('夜间修复大师执行出错: ' + e.message);
        }
    };
})();
;

/* ==== app-toolmaster.js ==== */
﻿// ========== app-toolmaster.js - 🧙 工具大师：一键打包本对话的工具执行过程/统计/上下文占用/错误，发到新对话进行 bug 排查 ==========
// 实现方式：
//   1. 对话框右上角（🔧 按钮旁）新增 🧙 按钮
//   2. 点击后收集本对话工具面板内的全部工具卡片结果 + 统计（复用 project-toolstats.js 的收集逻辑）+ 上下文占用 + 错误明细
//   3. 打包成一份诊断报告，写入 localStorage 暂存
//   4. 新建一个对话，报告全文作为首条用户消息自动发送，并附带"找出错误和bug并修复"的分析指令
Object.assign(App, {
    // ===== 🧙 工具大师：入口 =====
    toolMaster: function(srcBox) {
        var self = this;
        try {
            var chat = self._toolMasterFindChat(srcBox);
            if (!chat) { self._toolMasterToast('未找到对话数据'); return; }
            var report = self._toolMasterBuildReport(srcBox, chat);
            if (!report) { self._toolMasterToast('本对话暂无工具调用数据'); return; }
            // 暂存报告，新建对话后自动发出
            try {
                var pend = {};
                try { pend = JSON.parse(localStorage.getItem('toolmaster_pending') || '{}'); } catch (e) {}
                pend['chat_' + Date.now()] = report;
                // 只保留最近 5 份
                var keys = Object.keys(pend);
                if (keys.length > 5) keys.slice(0, keys.length - 5).forEach(function(k) { delete pend[k]; });
                // 【防膨胀护栏】单份报告最大 200KB，超出截断正文
                var lastKey = keys[keys.length - 1];
                if (lastKey && pend[lastKey] && pend[lastKey].length > 200 * 1024) pend[lastKey] = pend[lastKey].slice(0, 200 * 1024) + '\n…(报告过长已截断)';
                // 【防膨胀护栏】总暂存超过 300KB 时清空最旧的全部，只留当前
                try { if (JSON.stringify(pend).length > 300 * 1024) { pend = {}; pend['chat_' + Date.now()] = (''+report).slice(0, 200*1024); } } catch (e2) {}
                localStorage.setItem('toolmaster_pending', JSON.stringify(pend));
            } catch (e) { console.warn('[ToolMaster] 暂存失败', e); }
            // 新建对话（同引擎/同模型继承走 createChatBox 内部逻辑）
            // 修复：createChatBox 第三参需要的是「模型配置 id」（如 火山方舟），不是「模型ID」（如 glm-5.3）。
            // 之前误传 chat._modelIdOverride（模型ID字符串）→ Models.get() 查不到 → 新对话 modelId 无效，
            // 发送时报「原模型配置不存在」且 _modelIdOverride 丢失。
                        // 【修复】源对话 modelId 失效（配置被删/为空）时逐级回退：用户习惯 → 任意可用模型，
                        // 避免新对话发送时报「原模型配置不存在」。
                        var srcModelId = this._toolMasterResolveModelId(chat);
                        var srcModelIdOverride = (chat._modelIdOverride && this._toolMasterOverrideExists(chat._modelIdOverride)) ? chat._modelIdOverride : '';
            var srcReasoningEffort = chat._reasoningEffort || '';
            var r = srcBox.getBoundingClientRect();
            var newBox = self.createChatBox(Math.round(r.left + 40), Math.round(r.top + 40), srcModelId);
            if (!newBox) { self._toolMasterToast('新建对话失败（可能触发防风暴限制）'); return; }
            try { _zfMarkMaster(newBox, '工具大师'); } catch (e) {}
            // 回填源对话的模型ID/思考强度快照，防止新对话丢失
            try {
                var _tmChat = (newBox.el) ? newBox : null;
                if (_tmChat) {
                    if (srcModelIdOverride) _tmChat._modelIdOverride = srcModelIdOverride;
                    if (srcReasoningEffort) _tmChat._reasoningEffort = srcReasoningEffort;
                }
            } catch (e) {}
            // 兼容：createChatBox 返回的是 chat 对象（含 .el），统一转成 DOM 元素，避免 box.querySelector is not a function
            if (newBox.el) newBox = newBox.el;
            self._toolMasterToast('🧙 已打包 ' + report.stats.totalCalls + ' 次工具调用（出错 ' + report.stats.failCalls + ' 处），正在发送到新对话分析…');
            // 等新对话完全初始化后，自动把报告作为用户消息发出
            var attempts = 0;
            (function trySend() {
                attempts++;
                var newChat = null;
                for (var i = 0; i < (self.chatBoxes || []).length; i++) {
                    if (self.chatBoxes[i].id === newBox.id) { newChat = self.chatBoxes[i]; break; }
                }
                if (newChat && !newChat.isSending && attempts < 20) {
                    // 把报告直接注入历史并发送（绕过输入框，走标准发送链路保证工具/日志齐全）
                    var prompt = report.text +
                        '\n\n=====\n' +
                        '以上是另一个对话的「工具执行过程完整诊断报告」（含调用统计、上下文占用、错误明细和各工具完整结果）。\n' +
                        '请你仔细分析这份报告：找出其中的错误、bug、异常模式和可疑行为，逐条定位原因，并给出具体修复方案（涉及代码的给出修改位置和内容）。';
                    try { self.addMsg(newBox, prompt.substring(0, 120) + '…', 'user', newChat.modelId); } catch (e) {}
                    newChat.history.push({ role: 'user', content: prompt });
                    try { Store.addLog('info', newChat.id, 'toolmaster', '工具大师诊断报告已发送: ' + prompt.length + ' 字符'); } catch (e) {}
                    try { self.updateChatTitle(newBox, '🧙 工具诊断'); } catch (e) {}
                    self.sendToModel(newBox, newChat);
                    // 切到新对话让用户看到
                    try { self.activate(newBox); } catch (e) {}
                } else if (attempts < 20) {
                    setTimeout(trySend, 300);
                }
            })();
        } catch (e) {
            console.error('[ToolMaster]', e);
            self._toolMasterToast('工具大师执行出错: ' + e.message);
        }
    },

    _toolMasterFindChat: function(box) {
        var boxes = this.chatBoxes || [];
        for (var i = 0; i < boxes.length; i++) {
            if (boxes[i].id === box.id) return boxes[i];
        }
        return null;
    },

    // ===== 打包诊断报告 =====
    _toolMasterBuildReport: function(box, chat) {
        var self = this;
        var tp = box.querySelector('.chatbox-toolpanel');
        var body = tp ? (tp.querySelector('.chatbox-toolpanel-body') || box.querySelector('.chatbox-body')) : box.querySelector('.chatbox-body');
        if (!body) return null;
        var cards = body.querySelectorAll('.tool-wrap');
        if (!cards.length) return null;

        var lines = [];
        var counts = {}, context = {}, order = [], fails = [];
        var total = 0, failTotal = 0, contextTotal = 0;
        var cardDetails = [];

        for (var i = 0; i < cards.length; i++) {
            var card = cards[i];
            var name = card.getAttribute('data-tool') || 'unknown';
            if (!counts[name]) { counts[name] = 0; context[name] = 0; order.push(name); }
            counts[name]++;
            var bodyEl = card.querySelector('.tool-wrap__body');
            var raw = bodyEl ? String(bodyEl.textContent || '') : '';
            /* 【15组 L6】中英混合加权估算（对齐 agent-03 _estimateTokens C-01 口径：CJK 1 token/字、其余 0.25），
               弃 chars/4 纯英文假设粗估（对中文工具产物低估约 4 倍） */
            var tokens = (function (_src) { try { var _cjk = (String(_src).match(/[\u2E80-\u9FFF\u3000-\u303F\uF900-\uFAFF\uFF00-\uFFEF]/g) || []).length;
                return Math.ceil(_cjk + (String(_src).length - _cjk) * 0.25); } catch (_e) { return Math.ceil(String(_src).length / 4); } })(raw);
            context[name] += tokens;
            contextTotal += tokens;
            total++;
            var isFail = card.classList.contains('tool-wrap--fail');
            var resEl = card.querySelector('.tool-wrap__result');
            var resText = resEl ? String(resEl.textContent || '').replace(/\s+/g, ' ').trim() : '';
            if (isFail) {
                failTotal++;
                fails.push({ name: name, msg: resText });
            }
            // 每个工具的完整结果（截断单条至 1200 字，防报告爆表）
            cardDetails.push({
                idx: i + 1, name: name, ok: !isFail,
                tokens: tokens,
                text: (raw.length > 1200 ? raw.slice(0, 1200) + '…[截断]' : raw).trim()
            });
        }

        // ---- 统计概览 ----
        lines.push('===== 🧙 工具执行过程诊断报告 =====');
        lines.push('对话: ' + (box.querySelector('.title') ? box.querySelector('.title').textContent : box.id));
        lines.push('生成时间: ' + new Date().toLocaleString());
        lines.push('总调用: ' + total + ' 次 | 工具种类: ' + order.length + ' 种 | 出错: ' + failTotal + ' 处 | 上下文总占用: ~' + contextTotal.toLocaleString() + ' tokens');
        lines.push('');

        // ---- 上下文占用排行 ----
        lines.push('【上下文占用排行】(按工具参数+结果文本估算，约4字符=1 token)');
        var ctxSorted = order.map(function(n) { return { name: n, tokens: context[n], count: counts[n] }; });
        ctxSorted.sort(function(a, b) { return b.tokens - a.tokens; });
        ctxSorted.forEach(function(it, idx) {
            var pct = contextTotal ? (it.tokens * 100 / contextTotal) : 0;
            lines.push((idx + 1) + '. ' + it.name + ' — ' + it.tokens.toLocaleString() + ' tokens (' + pct.toFixed(1) + '%，调用 ' + it.count + ' 次)');
        });
        lines.push('');

        // ---- 调用频率排行 ----
        lines.push('【调用频率排行】');
        var cntSorted = order.map(function(n) { return { name: n, count: counts[n] }; });
        cntSorted.sort(function(a, b) { return b.count - a.count; });
        cntSorted.forEach(function(it, idx) {
            lines.push((idx + 1) + '. ' + it.name + ' — ' + it.count + ' 次 (~' + context[it.name].toLocaleString() + ' tokens)');
        });
        lines.push('');

        // ---- 错误明细 ----
        lines.push('【错误明细】(' + fails.length + ' 处)');
        if (fails.length) {
            fails.forEach(function(f, idx) {
                lines.push((idx + 1) + '. [' + f.name + '] ' + (f.msg || '(无错误文本——疑似服务重启/HTTP瞬断，建议同参数重试验证而非按代码缺陷排查)'));
            });
        } else {
            lines.push('（无失败的工具调用）');
        }
        lines.push('');

        // ---- 全部工具完整结果 ----
        lines.push('【工具完整执行过程】(单条结果超 1200 字已截断)');
        cardDetails.forEach(function(d) {
            lines.push('--- #' + d.idx + ' ' + d.name + (d.ok ? '' : ' [失败]') + ' (~' + d.tokens.toLocaleString() + ' tokens) ---');
            lines.push(d.text || '(空结果)');
            lines.push('');
        });

        return {
            text: lines.join('\n'),
            stats: { totalCalls: total, kinds: order.length, failCalls: failTotal, contextTokens: contextTotal }
        };
    },

    // 【修复】解析有效模型配置 id：源对话 → 用户习惯 → 第一个可用模型
    _toolMasterResolveModelId: function(chat) {
        try {
            if (chat.modelId && typeof Models !== 'undefined' && Models.get(chat.modelId)) return chat.modelId;
        } catch (e) {}
        try {
            var h = (window.UserSettings && UserSettings.get) ? UserSettings.get('lastModelSelection', null) : null;
            if (h && h.modelId && typeof Models !== 'undefined' && Models.get(h.modelId)) return h.modelId;
        } catch (e2) {}
        try {
            if (typeof Models !== 'undefined' && Array.isArray(Models.list)) {
                for (var i = 0; i < Models.list.length; i++) { if (Models.list[i] && Models.list[i].id) return Models.list[i].id; }
            }
        } catch (e3) {}
        return null;
    },
    // 【修复】校验 override 的模型 ID 是否存在于任一模型配置，防止无效 override 导致发送失败
    _toolMasterOverrideExists: function(oid) {
        try {
            if (!oid) return false;
            if (typeof Models !== 'undefined' && Array.isArray(Models.list)) {
                for (var i = 0; i < Models.list.length; i++) {
                    var m = Models.list[i];
                    if (m && (m.modelId === oid || (m.modelIdOptions || []).indexOf(oid) >= 0)) return true;
                }
            }
            return false;
        } catch (e) { return false; }
    },
    _toolMasterToast: function(msg) {
        try {
            if (typeof this._showStormToast === 'function') { this._showStormToast(msg); return; }
        } catch (e) {}
        try { if (typeof this.addMsg === 'function' && this.chatBoxes && this.chatBoxes[0]) { this.addMsg(this.chatBoxes[0].el, msg, 'system'); } } catch (e) { console.log('[ToolMaster]', msg); }
    },

    // ===== 注入 🧙 按钮（对话框创建后调用；bindChatBox 里也做兜底） =====
    injectToolMasterButton: function(box) {
        if (!box) return;
        // 【大师集群已接管】若该对话框已有大师集群按钮，则不再注入独立图标，并清掉残留的独立按钮
        try {
            if (box.querySelector('.mastercluster-btn')) {
                box.querySelectorAll('.toolmaster-btn').forEach(function(b) { try { b.remove(); } catch (e) {} });
                return;
            }
        } catch (e) {}
        var existing = box.querySelector('.chatbox-header-row1 .toolmaster-btn, .chatbox-toolpanel-header .toolmaster-btn');
        if (existing) {
            // 旧位置（工具面板头部）残留的搬到 header 第一排
            if (!box.querySelector('.chatbox-header-row1 .toolmaster-btn')) {
                try { existing.remove(); } catch (e) {}
            } else return;
        }
        box.querySelectorAll('.chatbox-header .toolmaster-btn').forEach(function(b) { b.remove(); });
        var btn = document.createElement('button');
        btn.className = 'hd-btn toolmaster-btn master-icon';
        btn.title = '工具大师：打包本对话全部工具结果/统计/上下文占用/错误，发送到新对话进行 bug 分析';
        btn.textContent = '🧙';
        btn.addEventListener('click', function(e) {
            e.stopPropagation();
            e.preventDefault();
            App.toolMaster(box);
        });
        // header 第一排：… 📜 🧙 🎓 ✕（工具大师插在关闭按钮左侧，与导师图标同行）
        var row1 = box.querySelector('.chatbox-header-row1');
        var closeBtn = row1 ? row1.querySelector('.hd-btn.close') : null;
        if (row1 && closeBtn && closeBtn.parentNode) {
            closeBtn.parentNode.insertBefore(btn, closeBtn);
        } else if (row1) {
            row1.appendChild(btn);
        } else {
            var hdr2 = box.querySelector('.chatbox-toolpanel-header') || box.querySelector('.chatbox-header');
            if (hdr2) hdr2.appendChild(btn);
        }
    },
});

// ===== 自动给已存在的对话框注入按钮 =====
try {
    (function initToolMaster() {
        function injectAll() {
            try {
                document.querySelectorAll('.chatbox').forEach(function(b) { App.injectToolMasterButton(b); });
            } catch (e) {}
        }
        if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', injectAll);
        else setTimeout(injectAll, 0);
        // 动态新建的对话框：钩住 createChatBox 之后自动注入
        var _origCreate = App.createChatBox;
        if (typeof _origCreate === 'function') {
            App.createChatBox = function() {
                var b = _origCreate.apply(this, arguments);
                if (b) { try { App.injectToolMasterButton(b); } catch (e) {} }
                return b;
            };
        }
        // 兜底：bindChatBox 后再补一次（防 createChatBox 钩子被其他模块覆盖）
        var _origBind = App.bindChatBox;
        if (typeof _origBind === 'function') {
            App.bindChatBox = function(box, chat) {
                var r = _origBind.apply(this, arguments);
                try { App.injectToolMasterButton(box); } catch (e) {}
                return r;
            };
        }
    })();
} catch (e) { console.warn('[ToolMaster] init failed', e); }
;

/* ==== app-synthmaster.js ==== */
// ========== app-synthmaster.js - 🧩 对话综合大师 ==========
// 功能：一次性打包本对话的「工具执行过程完整报告 + 运行日志 + 最后一次完整上下文 + 对话消息历史」，
//       发送到新对话，让 AI 综合评判：
//       ① 工具调用是否合理 ② 上下文构成是否合理 ③ 对话流程有无问题 ④ 智能体整体 bug 与水平
// 实现方式参照 app-toolmaster.js：新建对话（继承引擎/模型）→ 报告作为首条用户消息自动发送
(function () {
    'use strict';

    var MAX_CTX_CHARS = 150000;   // 完整上下文最大携带字符（防请求爆表）
    var MAX_MSG_CHARS = 4000;     // 对话历史单条最大字符
    var MAX_LOGS_CHARS = 60000;   // 日志部分最大字符

    function findChat(box) {
        var boxes = App.chatBoxes || [];
        for (var i = 0; i < boxes.length; i++) {
            if (boxes[i].id === box.id) return boxes[i];
        }
        return null;
    }

    function toast(msg) {
        try {
            if (typeof App._showStormToast === 'function') { App._showStormToast(msg); return; }
        } catch (e) {}
        try { console.log('[SynthMaster]', msg); } catch (e) {}
    }

    // ---- Part A：工具执行过程（复用工具大师报告） ----
    function buildToolPart(box) {
        try {
            if (typeof App._toolMasterBuildReport !== 'function') return '(工具大师不可用，无法打包工具执行过程)';
            var r = App._toolMasterBuildReport(box, findChat(box) || {});
            return r ? r.text : '(本对话没有工具调用记录)';
        } catch (e) { return '(工具报告生成失败: ' + e.message + ')'; }
    }

    // ---- Part B：运行日志（统计+全部错误） ----
    function buildLogPart() {
        var lines = [];
        var logs = [];
        try { logs = Store.getLogs() || []; } catch (e) {}
        if (!logs.length) return '(没有任何日志)';
        var byLevel = {}, byAction = {};
        logs.forEach(function (l) {
            var lv = l.level || 'unknown';
            byLevel[lv] = (byLevel[lv] || 0) + 1;
            var ac = l.action || 'unknown';
            byAction[ac] = (byAction[ac] || 0) + 1;
        });
        lines.push('总日志: ' + logs.length + ' 条 | 错误: ' + (byLevel.error || 0) + ' | 警告: ' + (byLevel.warn || 0));
        lines.push('');
        lines.push('【按类别统计】');
        Object.keys(byAction).map(function (k) { return { a: k, c: byAction[k] }; })
            .sort(function (x, y) { return y.c - x.c; })
            .forEach(function (it, i) { lines.push((i + 1) + '. ' + it.a + ' — ' + it.c + ' 条'); });
        lines.push('');
        lines.push('【全部错误日志】');
        var errLogs = logs.filter(function (l) { return l && l.level === 'error'; });
        if (!errLogs.length) lines.push('(无错误日志)');
        errLogs.forEach(function (l, i) {
            lines.push('--- 错误#' + (i + 1) + ' [' + new Date(l.ts || 0).toLocaleString() + '] ' + (l.action || '') + ' ---');
            lines.push(l.detail || '(无详情)');
        });
        var text = lines.join('\n');
        if (text.length > MAX_LOGS_CHARS) text = text.slice(0, MAX_LOGS_CHARS) + '\n…[日志过长已截断，原长 ' + lines.join('\n').length + ']';
        return text;
    }

    // ---- Part C：最后一次完整上下文（原样快照） ----
    function buildContextPart(chat) {
        var ctx = (chat && chat._lastContext) ? String(chat._lastContext) : '';
        if (!ctx) return '(本对话还没有发送过请求，无 _lastContext 快照)';
        var note = '（原样完整快照，共 ' + ctx.length + ' 字符）';
        if (ctx.length > MAX_CTX_CHARS) {
            return note + '\n' + ctx.slice(0, MAX_CTX_CHARS) + '\n…[超出 ' + MAX_CTX_CHARS + ' 字符上限已截断，原长 ' + ctx.length + ']';
        }
        return note + '\n' + ctx;
    }

    // ---- Part D：对话消息历史（用户可见对话流） ----
    function buildHistoryPart(chat) {
        var h = (chat && Array.isArray(chat.history)) ? chat.history : [];
        if (!h.length) return '(对话历史为空)';
        var lines = ['共 ' + h.length + ' 条消息'];
        h.forEach(function (m, i) {
            var t = '';
            try {
                if (typeof m.content === 'string') t = m.content;
                else if (m.content) t = JSON.stringify(m.content);
            } catch (e) { t = '(序列化失败)'; }
            if (m.tool_calls && m.tool_calls.length) {
                try { t += '\n[tool_calls] ' + JSON.stringify(m.tool_calls); } catch (e) {}
            }
            if (t.length > MAX_MSG_CHARS) t = t.slice(0, MAX_MSG_CHARS) + '…[截断]';
            lines.push('--- #' + (i + 1) + ' [' + (m.role || '?') + '] ---');
            lines.push(t || '(空)');
        });
        return lines.join('\n');
    }

    // ===== 🧩 对话综合大师：入口 =====
    App.synthMaster = function (srcBox) {
        try {
            var chat = findChat(srcBox);
            if (!chat) { toast('未找到对话数据'); return; }

            var lines = [];
            lines.push('===== 🧩 对话综合评判请求 =====');
            lines.push('源对话: ' + (srcBox.querySelector('.title') ? srcBox.querySelector('.title').textContent : srcBox.id));
            lines.push('生成时间: ' + new Date().toLocaleString());
            lines.push('');
            lines.push('【第一部分 · 工具执行过程完整报告】');
            lines.push(buildToolPart(srcBox));
            lines.push('');
            lines.push('【第二部分 · 运行日志（统计+全部错误）】');
            lines.push(buildLogPart());
            lines.push('');
            lines.push('【第三部分 · 最后一次发送给 AI 的完整上下文】');
            lines.push(buildContextPart(chat));
            lines.push('');
            lines.push('【第四部分 · 对话消息历史】');
            lines.push(buildHistoryPart(chat));
            lines.push('');
            lines.push('=====');
            lines.push('以上四部分是另一个对话（同一个智能体）的完整运行资料。请你扮演「对话综合大师」，做一次综合评判，逐项输出：');
            lines.push('1. 工具调用是否合理：有没有冗余/重复调用、失败模式、参数错误、本该用 A 工具却用了 B 工具的情况；');
            lines.push('2. 上下文是否合理：各部分占比是否失衡、有没有无用信息膨胀、system 提示词是否过长或缺失关键约束、工具结果注入方式是否合理；');
            lines.push('3. 对话流程有没有问题：有没有原地打转、重复提问、答非所问、任务没完成就停止等迹象；');
            lines.push('4. 综合评判这个智能体的 bug 和水平：列出疑似 bug（按严重度排序，给出原因和修复方向），并整体评价其能力水位（工具使用、上下文管理、任务完成度），最后给出最值得优先修复的 3 件事。');

            var prompt = lines.join('\n');

            // 新建对话（模型解析/回退与工具大师一致）
            var srcModelId = null;
            try { srcModelId = App._toolMasterResolveModelId ? App._toolMasterResolveModelId(chat) : chat.modelId; } catch (e) { srcModelId = chat.modelId; }
            if (!srcModelId) { toast('没有可用模型，无法新建对话'); return; }
            var srcModelIdOverride = '';
            try {
                srcModelIdOverride = (chat._modelIdOverride && App._toolMasterOverrideExists && App._toolMasterOverrideExists(chat._modelIdOverride)) ? chat._modelIdOverride : '';
            } catch (e) {}
            var srcReasoningEffort = chat._reasoningEffort || '';

            var r = srcBox.getBoundingClientRect();
            var newBox = App.createChatBox(Math.round(r.left + 40), Math.round(r.top + 40), srcModelId);
            if (!newBox) { toast('新建对话失败（可能触发防风暴限制）'); return; }
            try { _zfMarkMaster(newBox, '对话综合大师'); } catch (e) {}
            try {
                var c = (newBox.el) ? newBox : null;
                if (c) {
                    if (srcModelIdOverride) c._modelIdOverride = srcModelIdOverride;
                    if (srcReasoningEffort) c._reasoningEffort = srcReasoningEffort;
                }
            } catch (e) {}
            if (newBox.el) newBox = newBox.el;

            toast('🧩 已打包完整资料（' + prompt.length + ' 字符），正在发送到新对话综合评判…');

            var attempts = 0;
            (function trySend() {
                attempts++;
                var newChat = null;
                for (var i = 0; i < (App.chatBoxes || []).length; i++) {
                    if (App.chatBoxes[i].id === newBox.id) { newChat = App.chatBoxes[i]; break; }
                }
                if (newChat && !newChat.isSending && attempts < 20) {
                    try { App.addMsg(newBox, prompt.substring(0, 120) + '…', 'user', newChat.modelId); } catch (e) {}
                    newChat.history.push({ role: 'user', content: prompt });
                    try { Store.addLog('info', newChat.id, 'synthmaster', '对话综合大师报告已发送: ' + prompt.length + ' 字符'); } catch (e) {}
                    try { App.updateChatTitle(newBox, '🧩 对话综合评判'); } catch (e) {}
                    App.sendToModel(newBox, newChat);
                    // 切到新对话让用户看到
                    try { App.activate(newBox); } catch (e) {}
                } else if (attempts < 20) {
                    setTimeout(trySend, 300);
                }
            })();
        } catch (e) {
            console.error('[SynthMaster]', e);
            toast('对话综合大师执行出错: ' + e.message);
        }
    };
})();
;

/* ==== app-relaymaster.js ==== */
// ========== app-relaymaster.js - 🔗 对话接力大师 ==========
// 功能：把源对话的「用户提问 + AI 回答」问答清单打包发给新对话，并附上【最后一个问题】的
//       完整资料（问题原文 + AI 当前回答进度 + 该问题触发的全部工具执行结果原样）。
//       让新对话的 AI：接着最后一个问题继续完成任务（而不是重新开始）；同时根据问答清单
//       判断前面哪些问题可能没回答完整；如果全部已完成则输出前因后果收尾总结。
// 设计要点：旧轮次的工具结果全部丢弃（避免上下文膨胀），只保留最后一问的工具结果。
// 实现方式参照 app-synthmaster.js：新建对话（继承引擎/模型/思考强度）→ 报告作为首条用户消息自动发送
(function () {
    'use strict';

    var MAX_QA_CHARS = 4000;      // 历史问答单条最大字符
    var MAX_LASTQ_CHARS = 20000;  // 最后一问问题原文最大字符
    var MAX_LASTANS_CHARS = 8000; // 最后一问的 AI 回答进度最大字符
    var MAX_TOOL_CHARS = 120000;  // 最后一问工具结果总最大字符
    var MAX_TOOL_ITEM_CHARS = 20000; // 单条工具结果最大字符

    function findChat(box) {
        var boxes = App.chatBoxes || [];
        for (var i = 0; i < boxes.length; i++) {
            if (boxes[i].el === box || boxes[i].id === box.id) return boxes[i];
        }
        return null;
    }

    function toast(msg) {
        try {
            if (typeof App._showStormToast === 'function') { App._showStormToast(msg); return; }
        } catch (e) {}
        try { console.log('[RelayMaster]', msg); } catch (e) {}
    }

    function msgText(m) {
        var t = '';
        try {
            if (typeof m.content === 'string') t = m.content;
            else if (m.content) t = JSON.stringify(m.content);
        } catch (e) { t = '(序列化失败)'; }
        return t;
    }

    // ---- Part A：历史问答清单（问 + 答，工具轮只记工具名） ----
    function buildQAPart(chat) {
        var h = (chat && Array.isArray(chat.history)) ? chat.history : [];
        if (!h.length) return '(对话历史为空)';
        var pairs = [];
        for (var i = 0; i < h.length; i++) {
            var m = h[i];
            if (!m) continue;
            if (m.role === 'user') {
                pairs.push({ q: msgText(m), a: '', tools: [] });
            } else if (m.role === 'assistant' && pairs.length) {
                var t = msgText(m);
                if (m.tool_calls && m.tool_calls.length) {
                    var names = m.tool_calls.map(function (tc) { return (tc.function && tc.function.name) || '?'; }).join(', ');
                    pairs[pairs.length - 1].tools.push(names);
                    t += (t ? '\n' : '') + '[本轮 AI 调用了工具: ' + names + '，工具结果见后文/已省略]';
                }
                if (t) pairs[pairs.length - 1].a += (pairs[pairs.length - 1].a ? '\n' : '') + t;
            }
            // role==='tool' 的旧轮次结果：按要求直接丢弃
        }
        var lines = ['共 ' + pairs.length + ' 轮问答'];
        pairs.forEach(function (p, i) {
            var q = p.q || '(空)';
            if (q.length > MAX_QA_CHARS) q = q.slice(0, MAX_QA_CHARS) + '…[截断]';
            var a = p.a || '';
            if (a.length > MAX_QA_CHARS) a = a.slice(0, MAX_QA_CHARS) + '…[截断]';
            lines.push('--- 第 ' + (i + 1) + ' 轮 ---');
            lines.push('[用户] ' + q);
            if (p.tools.length) lines.push('(该轮调用工具: ' + p.tools.join(' → ') + ')');
            lines.push('[AI] ' + (a || '【未回答 / 未回答完整】'));
        });
        return lines.join('\n');
    }

    // ---- Part B-1：最后一个问题原文 + AI 回答进度 ----
    function buildLastQPart(chat) {
        var h = (chat && Array.isArray(chat.history)) ? chat.history : [];
        var lastUserIdx = -1;
        for (var i = h.length - 1; i >= 0; i--) { if (h[i] && h[i].role === 'user') { lastUserIdx = i; break; } }
        if (lastUserIdx < 0) return '(对话里没有用户提问)';
        var q = msgText(h[lastUserIdx]) || '(空)';
        if (q.length > MAX_LASTQ_CHARS) q = q.slice(0, MAX_LASTQ_CHARS) + '…[截断]';
        var ansParts = [];
        for (var j = lastUserIdx + 1; j < h.length; j++) {
            var m = h[j];
            if (!m) continue;
            if (m.role === 'user') break; // 后面又有新提问（理论上不会，防御）
            var t = msgText(m);
            if (m.tool_calls && m.tool_calls.length) {
                var names = m.tool_calls.map(function (tc) { return (tc.function && tc.function.name) || '?'; }).join(', ');
                t += (t ? '\n' : '') + '[调用了工具: ' + names + ']';
            }
            if (t) ansParts.push(t);
        }
        var ans = ansParts.join('\n');
        if (ans.length > MAX_LASTANS_CHARS) ans = ans.slice(0, MAX_LASTANS_CHARS) + '…[截断]';
        var lines = ['【问题原文】', q, '', '【AI 当前回答进度】'];
        lines.push(ans || '（还没有任何回答 → 该问题大概率没回答完整，需要接力完成）');
        return lines.join('\n');
    }

    // ---- Part B-2：最后一个问题触发的全部工具执行结果（从 _lastContext 提取，原样） ----
    function buildLastToolPart(chat) {
        var ctx = (chat && chat._lastContext) ? String(chat._lastContext) : '';
        if (!ctx) return '(本对话还没有发送过请求，无工具结果)';
        var parsed = null;
        try { parsed = JSON.parse(ctx); } catch (e) {}
        var msgs = (parsed && Array.isArray(parsed.messages)) ? parsed.messages : null;
        if (!msgs) return '(上下文非标准 JSON，无法提取工具结果。最后一次上下文原文前 20000 字：\n' + ctx.slice(0, 20000) + ')';

        // 只保留最后一问之后的 assistant(tool_calls) 与 tool 结果对；更早轮次一律丢弃
        var lastUserIdx = -1;
        for (var i = msgs.length - 1; i >= 0; i--) { if (msgs[i] && msgs[i].role === 'user') { lastUserIdx = i; break; } }
        var lines = [];
        var total = 0;
        var toolCount = 0;
        for (var k = Math.max(lastUserIdx, 0); k < msgs.length; k++) {
            var m = msgs[k];
            if (!m) continue;
            if (m.role === 'assistant' && m.tool_calls && m.tool_calls.length) {
                var names = m.tool_calls.map(function (tc) {
                    var s = (tc.function && tc.function.name) || '?';
                    var args = '';
                    try { args = (tc.function && tc.function.arguments) ? String(tc.function.arguments) : ''; } catch (e) {}
                    if (args.length > 600) args = args.slice(0, 600) + '…[截断]';
                    return s + '(' + args + ')';
                }).join('\n  ');
                lines.push('--- 工具调用 #' + (++toolCount) + ' ---');
                lines.push('[assistant tool_calls]\n  ' + names);
            } else if (m.role === 'tool') {
                var t = '';
                try { t = (typeof m.content === 'string') ? m.content : JSON.stringify(m.content); } catch (e) { t = '(序列化失败)'; }
                if (t.length > MAX_TOOL_ITEM_CHARS) t = t.slice(0, MAX_TOOL_ITEM_CHARS) + '…[单条截断，原长 ' + t.length + ']';
                lines.push('[tool 结果' + (m.tool_call_id ? ' · ' + m.tool_call_id : '') + ']');
                lines.push(t);
            }
            if (lines.join('\n').length > MAX_TOOL_CHARS) { lines.push('…[工具结果总体已截断，上限 ' + MAX_TOOL_CHARS + ' 字符]'); break; }
        }
        if (!toolCount) return '(最后一次请求中没有工具调用与工具结果)';
        return '共 ' + toolCount + ' 次工具调用（更早轮次的工具结果已按接力规则丢弃）\n' + lines.join('\n');
    }

    // ===== 🔗 对话接力大师：入口 =====
    App.relayMaster = function (srcBox) {
        try {
            var chat = findChat(srcBox);
            if (!chat) { toast('未找到对话数据'); return; }

            var lines = [];
            lines.push('===== 🔗 对话接力请求 =====');
            lines.push('源对话: ' + (srcBox.querySelector('.title') ? srcBox.querySelector('.title').textContent : srcBox.id));
            lines.push('生成时间: ' + new Date().toLocaleString());
            lines.push('');
            lines.push('【第一部分 · 历史问答清单】（前因后果，旧轮次工具结果已丢弃）');
            lines.push(buildQAPart(chat));
            lines.push('');
            lines.push('【第二部分 · 最后一个问题的完整资料】');
            lines.push(buildLastQPart(chat));
            lines.push('');
            lines.push('【第三部分 · 最后一个问题触发的全部工具执行结果】（原样快照）');
            lines.push(buildLastToolPart(chat));
            lines.push('');
            lines.push('=====');
            lines.push('以上是另一个对话（同一个智能体）的接力资料。请你扮演「对话接力大师」，目标只有一个：接着源对话继续把任务做完。请按以下规则工作：');
            lines.push('1. 先通读【历史问答清单】，理清前因后果；标记出哪些问题可能没回答完整、答非所问或被中断（如果后面用户又继续追问，说明之前没答完）；');
            lines.push('2. 重点处理【最后一个问题】：这是当前待完成任务，资料里已附上它触发的全部工具执行结果。如果它还没有得到完整回答/任务没做完，你必须直接接着做（充分利用已有工具结果，不要重新调查、不要重复已完成的步骤），把任务完成；');
            lines.push('3. 如果最后一个问题已经完成、且之前所有问题都已回答完整，则不要画蛇添足，输出一段简要的收尾总结（前因后果 + 最终结论 + 遗留事项）；');
            lines.push('4. 输出格式：先用 2~3 行说明你的接力判断（哪些问题没答完/最后一问状态），然后直接给出接续完成的工作内容。');

            var prompt = lines.join('\n');

            // 新建对话（模型解析/回退与工具大师一致）
            var srcModelId = null;
            try { srcModelId = App._toolMasterResolveModelId ? App._toolMasterResolveModelId(chat) : chat.modelId; } catch (e) { srcModelId = chat.modelId; }
            if (!srcModelId) { toast('没有可用模型，无法新建对话'); return; }
            var srcModelIdOverride = chat ? (chat._modelIdOverride || '') : '';
            var srcReasoningEffort = chat ? (chat._reasoningEffort || '') : '';
            var r = srcBox.getBoundingClientRect();
            var newBox = App.createChatBox(Math.round(r.left + 40), Math.round(r.top + 40), srcModelId);
            if (!newBox) { toast('新建对话失败（可能触发防风暴限制）'); return; }
            try { _zfMarkMaster(newBox, '对话接力大师'); } catch (e) {}
            // 回填源对话的模型ID/思考强度快照
            try {
                var _rmChat = (newBox.el) ? newBox : null;
                if (_rmChat) {
                    if (srcModelIdOverride) _rmChat._modelIdOverride = srcModelIdOverride;
                    if (srcReasoningEffort) _rmChat._reasoningEffort = srcReasoningEffort;
                }
            } catch (e) {}
            if (newBox.el) newBox = newBox.el;
            var attempts = 0;
            (function trySend() {
                attempts++;
                var newChat = null;
                for (var i = 0; i < (App.chatBoxes || []).length; i++) {
                    if (App.chatBoxes[i].id === newBox.id) { newChat = App.chatBoxes[i]; break; }
                }
                if (newChat && !newChat.isSending && attempts < 20) {
                    try { App.addMsg(newBox, prompt.substring(0, 120) + '…', 'user', newChat.modelId); } catch (e) {}
                    newChat.history.push({ role: 'user', content: prompt });
                    try { Store.addLog('info', newChat.id, 'relaymaster', '对话接力报告已发送: ' + prompt.length + ' 字符'); } catch (e) {}
                    try { App.updateChatTitle(newBox, '🔗 对话接力'); } catch (e) {}
                    App.sendToModel(newBox, newChat);
                    try { App.activate(newBox); } catch (e) {}
                } else if (attempts < 20) {
                    setTimeout(trySend, 300);
                }
            })();
            toast('🔗 已打包 ' + ((chat.history || []).filter(function (m) { return m && m.role === 'user'; }).length) + ' 轮问答 + 最后一问完整资料，正在发送到新对话接力…');
        } catch (e) {
            console.error('[RelayMaster]', e);
            toast('对话接力大师执行出错: ' + e.message);
        }
    };
})();
;

/* ==== app-mastercluster.js ==== */
// ========== app-mastercluster.js - 🧙 大师集群（下拉集合） ==========
// 功能：把原对话框头部第一排的 4 个大师图标收进一个下拉按钮：
//   📊 日志大师 / 🧠 上下文大师 / 🧙 工具大师 / 🎓 导师点评 / 🧩 对话综合大师
// 位置：header 第一排 · 关闭 ✕ 按钮左侧。旧独立图标自动移除、注入函数转为空操作。
(function () {
    'use strict';

    var ITEMS = [
        { icon: '📊', label: '日志大师', cls: 'mc-logmaster', title: '打包日志统计+全部错误日志发送给 AI，检查有没有问题/bug 并优化' },
        { icon: '🧠', label: '上下文大师', cls: 'mc-contextmaster', title: '把最后一次发送给 AI 的完整上下文发给 AI，找出不合理/bug 的地方并修复' },
        { icon: '🧙', label: '工具大师', cls: 'mc-toolmaster', title: '打包本对话全部工具结果/统计/上下文占用/错误，发送到新对话进行 bug 分析' },
        { icon: '🎓', label: '导师点评', cls: 'mc-mentor', title: '把本对话全部内容发给新对话的导师 AI 评论任务处理情况、找 bug' },
        { icon: '🧩', label: '对话综合大师', cls: 'mc-synthmaster', title: '一次性打包工具执行过程+日志+完整上下文+对话历史，发到新对话综合评判：工具是否合理、上下文是否合理、对话有无问题、智能体整体 bug 和水平' },
        { icon: '🔗', label: '对话接力大师', cls: 'mc-relaymaster', title: '把问答清单发给新对话，并附上最后一个问题的完整工具结果，让 AI 接着最后的任务继续做（旧轮次工具结果丢弃）' },
        { icon: '🧹', label: '文件资源管理师', cls: 'mc-filemaster', title: '项目文件体检：垃圾文件扫描、bak 收容、陈旧 bak 清理（二次确认）、git 卫生检查' },
        { icon: '🧬', label: '记忆大师', cls: 'mc-memmaster', title: '跨版本记忆导入：自动探测兄弟版本目录的记忆库，保守导入（永不覆盖/删除，重名改名保留），导入前后各打一次 git 快照' },
        { icon: '🛰️', label: '万能导入大师', cls: 'mc-agentimportmaster', title: '万能智能体数据导入大师：只读导入本机其他 AI Agent（zcode/codex/claude code…）的本地会话库，变成朱峰自己的会话可继续检索。纪律：copy三件套后只读抽取，永不改源库；一源一库隔离；机器|用户|Agent|项目 四元指纹防混；敏感文件永不入库' },
        { icon: '🔑', label: '密码大师', cls: 'mc-passmaster', title: '跨版本密码库/登录态导入：自动探测老版本浏览器 profile（Login Data/Cookies/Local State），保守导入（永不覆盖），导入前后各打一次 git 快照。注意：不解密不展示任何明文密码；换电脑/换 Windows 账户后 DPAPI 加密的旧密码会失效' },
        { icon: '🕶️', label: '无痕模式', cls: 'mc-incognitomaster', title: '无痕模式：开启后本对话所有内容不写入记忆/数据库，关闭页面即全部丢失' },
        { icon: '🌙', label: '夜间修复大师', cls: 'mc-nightfixmaster', title: '夜间修复大师（手动触发）：只读巡检每个对话课题+排查 bug（错误日志/git 工作区/未完成计划），产出分级工单报告发到新对话无头跑，不擅改代码' }
    ];

    // ---------- 下拉菜单显隐 ----------
    function closeAllMenus(except) {
        document.querySelectorAll('.mc-menu').forEach(function (m) {
            if (m !== except) { m.style.display = 'none'; }
        });
    }

    // 滚动/窗口变化时关闭所有菜单（fixed 定位不跟随 header）
    window.addEventListener('resize', function () { closeAllMenus(null); });
    window.addEventListener('scroll', function () { closeAllMenus(null); }, true);

    document.addEventListener('click', function (e) {
        if (!e.target.closest || (!e.target.closest('.mc-toggle') && !e.target.closest('.mc-menu'))) {
            closeAllMenus(null);
        }
    }, true);

    function buildMenu(box, btn) {
        var menu = document.createElement('div');
        menu.className = 'mc-menu';
        menu.style.display = 'none';
        menu.style.cssText += ';position:absolute;z-index:99999;min-width:150px;background:var(--panel,#1e1e2e);border:1px solid var(--border,#3a3a4a);' +
            'border-radius:8px;box-shadow:0 6px 18px rgba(0,0,0,.4);padding:4px;font-size:12px;color:var(--text,#dfe5ef);';

        ITEMS.forEach(function (it) {
            var item = document.createElement('div');
            item.className = 'mc-item ' + it.cls;
            item.textContent = it.label;  // 【去图标】大师菜单项不再显示 emoji 图标，纯文字（与优先级菜单观感统一）
            item.title = it.title;
            if (it.cls === 'mc-incognitomaster') {
                var incDot = document.createElement('span');
                incDot.className = 'mc-inc-dot';
                incDot.style.cssText = 'width:8px;height:8px;border-radius:50%;background:#4a5568;margin-left:auto;flex-shrink:0;';
                item.appendChild(incDot);
                item._incDot = incDot;
                try {
                    var _c = (App.chatBoxes || []).find(function (c) { return c && c.el === box; });
                    var _cid = _c ? _c.id : (box && box.id ? box.id.replace(/^chatbox-/, '') : null);
                    if (_cid && window.IncognitoMaster && IncognitoMaster.isIncognito(_cid)) incDot.style.background = '#2ecc71';
                } catch (e) {}
            }
            item.style.cssText = 'display:flex;align-items:center;gap:8px;padding:5px 8px;border-radius:6px;cursor:pointer;white-space:nowrap;';
            item.addEventListener('mouseenter', function () { item.style.background = 'rgba(79,156,255,.14)'; });
            item.addEventListener('mouseleave', function () { item.style.background = 'transparent'; });
            item.addEventListener('click', function (e) {
                e.stopPropagation();
                e.preventDefault();
                closeAllMenus(null);
                try {
                    if (it.cls === 'mc-logmaster') App.logMaster(box);
                    else if (it.cls === 'mc-filemaster') { if (typeof App.fileMaster === 'function') App.fileMaster(box); else if (App._logMasterToast) App._logMasterToast('文件资源管理师脚本未加载'); }
                    else if (it.cls === 'mc-memmaster') { if (typeof App.memoryImportMaster === 'function') App.memoryImportMaster(box); else if (App._logMasterToast) App._logMasterToast('记忆大师脚本未加载'); }
                    else if (it.cls === 'mc-agentimportmaster') { if (typeof App.agentImportMaster === 'function') App.agentImportMaster(box); else if (App._logMasterToast) App._logMasterToast('万能导入大师脚本未加载'); }
                    else if (it.cls === 'mc-passmaster') { if (typeof App.profileImportMaster === 'function') App.profileImportMaster(box); else if (App._logMasterToast) App._logMasterToast('密码大师脚本未加载'); }
                    else if (it.cls === 'mc-nightfixmaster') { if (typeof App.nightFixMaster === 'function') App.nightFixMaster(box); else if (App._logMasterToast) App._logMasterToast('夜间修复大师脚本未加载'); }
                    else if (it.cls === 'mc-contextmaster') App.contextMaster(box);
                    else if (it.cls === 'mc-toolmaster') App.toolMaster(box);
                    else if (it.cls === 'mc-synthmaster') App.synthMaster(box);
                    else if (it.cls === 'mc-relaymaster') App.relayMaster(box);
                    else if (it.cls === 'mc-incognitomaster') {
                        var _on = (window.IncognitoMaster && IncognitoMaster.toggle(box)) || false;
                        var _chat = (App.chatBoxes || []).find(function (c) { return c && c.el === box; });
                        var _cid = _chat ? _chat.id : (box && box.id ? box.id.replace(/^chatbox-/, '') : null);
                        if (_cid && window.IncognitoMaster) { /* toggle 已按 box.id 处理 */ }
                        var _toast = (App._logMasterToast || function (m) { console.log(m); });
                        if (item._incDot) item._incDot.style.background = _on ? '#2ecc71' : '#4a5568';
                        _toast(_on ? '🕶️ 已进入无痕模式：本对话内容不再写入记忆，关闭页面即丢失' : '已退出无痕模式，恢复记忆写入');
                    }
                    else if (it.cls === 'mc-mentor') {
                        var chat = (App.chatBoxes || []).find(function (c) { return c && c.el === box; });
                        if (chat && typeof App._mentorReviewChat === 'function') App._mentorReviewChat(chat);
                        else if (App._logMasterToast) App._logMasterToast('未找到该对话，无法发起导师点评');
                    }
                } catch (err) {
                    console.error('[MasterCluster]', err);
                }
            });
            menu.appendChild(item);
        });
        return menu;
    }

    // ---------- 注入「大师集群」按钮 ----------
    function injectMasterCluster(box) {
        if (!box) return;

        // 【性能修复】必须先查重再创建！旧逻辑每次都先 buildMenu 挂到 body、末尾才查重，
        // 而 MutationObserver 每条消息渲染都触发 injectAll → body 上堆积数千个孤儿 .mc-menu。
        var _oldBtn = box.querySelector('.mastercluster-btn');
        if (_oldBtn && _oldBtn._menu && _oldBtn._menu.isConnected) return; // 已注入且菜单健在，直接跳过
        if (_oldBtn) { try { _oldBtn.remove(); } catch (e) {} }            // 按钮在但菜单已丢，重建

        var btn = document.createElement('button');
        btn.className = 'hd-btn mastercluster-btn mc-toggle';  // 【去图标】去掉 master-icon 图标样式，只留文字
        btn.title = '大师集群：日志大师 / 上下文大师 / 工具大师 / 导师点评 / 对话综合大师';
        btn.textContent = '大师';  // 【去箭头】大师触发器不再显示下箭头
        btn.style.cssText = 'display:inline-flex;align-items:center;gap:3px;';

        // 菜单挂到 body，fixed 定位，避免被 overflow:hidden 裁剪
        var menu = buildMenu(box, btn);
        btn._menu = menu; // 反向引用，供查重与孤儿清扫
        menu.style.position = 'fixed';
        menu.style.display = 'none';
        document.body.appendChild(menu);
        // 打开时按按钮实际位置摆放（在底部配置行 → 向上弹出）
        function placeMenu() {
            // 菜单隐藏时 offsetHeight/offsetWidth 为 0，先临时显示以便测量
            var wasHidden = (menu.style.display === 'none');
            if (wasHidden) { menu.style.visibility = 'hidden'; menu.style.display = 'block'; }
            var r = btn.getBoundingClientRect();
            var mh = menu.offsetHeight || 200;
            var mw = menu.offsetWidth || 190;
            var margin = 8;
            var top;
            // 【位置修复】按钮已收纳进顶栏（屏幕上半区），改为优先在按钮下方打开，
            // 与优先级菜单一致；下方放不下才向上弹
            if ((window.innerHeight - r.bottom) > (mh + 6)) {
                top = r.bottom + 6;
            } else {
                top = r.top - mh - 6;
            }
            // 钳制在视口内，绝不允许超出屏幕（顶部/底部各留 8px）
            if (top < margin) top = margin;
            if (top + mh > window.innerHeight - margin) top = window.innerHeight - margin - mh;
            if (top < margin) top = margin; // 菜单比视口还高时兜底贴顶
            menu.style.top = top + 'px';
            // 【统一弹出方向】与优先级/上下文菜单一致：左边缘贴按钮左边缘、下方弹出（放不下再向上/钳制）
            var left = r.left;
            if (left + mw > window.innerWidth - margin) left = window.innerWidth - margin - mw;
            if (left < margin) left = margin;
            menu.style.right = 'auto';
            menu.style.left = left + 'px';
            if (wasHidden) { menu.style.display = 'none'; menu.style.visibility = ''; }
        }
        btn._placeMenu = placeMenu;

        // 暴露悬停展开入口：供 chatbox-header-more.js 的 hover 引擎在鼠标
        // 搭到「大师集群」项时调用（出现菜单），鼠标离开活动区后由其统一收起。
        btn.__hoverOpen = function () {
            if (menu.style.display !== 'none') return;
            closeAllMenus(menu);
            placeMenu();
            menu.style.display = 'block';
        };

        btn.addEventListener('click', function (e) {
            e.stopPropagation();
            e.preventDefault();
            var open = menu.style.display !== 'none';
            closeAllMenus(menu);
            if (open) {
                menu.style.display = 'none';
            } else {
                placeMenu();
                menu.style.display = 'block';
            }
        });

        // ① 大师集群按钮搬进「⋯ 更多」菜单（锚点改为菜单容器；菜单未就绪时 relocate 脚本兜底）
        if (box.querySelector('.mastercluster-btn')) return;
        var anchor = box.querySelector('.hd-more-menu')
            || box.querySelector('.model-picker-wrap')
            || box.querySelector('.chatbox-configrow')
            || box.querySelector('.chatbox-inputrow');
        if (anchor && anchor.parentNode) {
            if (anchor.classList && anchor.classList.contains('hd-more-menu')) anchor.appendChild(btn);
            else anchor.parentNode.insertBefore(btn, anchor);
        } else if (typeof box.appendChild === 'function') {
            box.appendChild(btn);
        }
    }

    // ---------- 旧注入函数转空操作（防止日志大师/工具大师再往 header 塞独立图标） ----------
    function neutralize() {
        try { if (typeof App.injectLogMasterButtons === 'function') App.injectLogMasterButtons = function () {}; } catch (e) {}
        try { if (typeof App.injectToolMasterButton === 'function') App.injectToolMasterButton = function () {}; } catch (e) {}
        // 【清扫】移除历史上已被注入的独立大师图标（大师集群已接管入口）
        try {
            document.querySelectorAll('.chatbox .toolmaster-btn, .chatbox .logmaster-btn, .chatbox .contextmaster-btn').forEach(function (b) { try { b.remove(); } catch (e) {} });
        } catch (e) {}
    }

    // ---------- 入口 ----------
    // 【性能修复】清扫历史泄漏的孤儿菜单：body 上不属于任何存活按钮的 .mc-menu 全部移除
    function sweepOrphanMenus() {
        var live = new Set();
        document.querySelectorAll('.mastercluster-btn').forEach(function (b) {
            if (b._menu) live.add(b._menu);
        });
        Array.prototype.forEach.call(document.body.children, function (m) {
            if (m.classList && m.classList.contains('mc-menu') && !live.has(m)) m.remove();
        });
    }

    function injectAll() {
        neutralize();
        sweepOrphanMenus();
        document.querySelectorAll('.chatbox').forEach(injectMasterCluster);
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', injectAll);
    } else {
        setTimeout(injectAll, 0);
    }

    // 动态新建/恢复的对话框：MutationObserver 兜底注入
    // 【FPS攻坚·二批 2026-12-05 alpha】原版无去抖：流式吐字期每条消息变更都直接全量 injectAll
    // （全文档 querySelectorAll ×N），为 bravo 归因 11.5% 忙时占比的最大单点。
    // 改：500ms 尾沿去抖 + 页面隐藏时跳过——DOM 风暴期从每秒上百次全量扫描 → ≤2 次/秒。
    try {
        var mo = new MutationObserver(function () {
            if (document.hidden) return;
            if (window.__zfMcMoPending) return;
            window.__zfMcMoPending = true;
            setTimeout(function () {
                window.__zfMcMoPending = false;
                try { injectAll(); } catch (e2) {}
            }, 500);
        });
        var root = document.getElementById('canvasContent') || document.getElementById('canvasArea') || document.body;
        mo.observe(root, { childList: true, subtree: true });
    } catch (e) {}

    // 兜底：钩住 createChatBox
    try {
        var orig = App.createChatBox;
        if (typeof orig === 'function') {
            App.createChatBox = function () {
                var b = orig.apply(this, arguments);
                try { neutralize(); injectMasterCluster(b); } catch (e) {}
                return b;
            };
        }
    } catch (e) {}

    App._injectMasterCluster = injectMasterCluster;

    // ==================================================================
    // 🧬 记忆大师：跨版本记忆导入向导（candidates → scan 预览 → run 导入）
    // ==================================================================
    App.memoryImportMaster = function () {
        var toast = App._logMasterToast || function (m) { _dlgAlert(m); };
        var overlay = document.createElement('div');
        overlay.style.cssText = 'position:fixed;inset:0;z-index:100000;background:rgba(0,0,0,.55);display:flex;align-items:center;justify-content:center;';
        var dlg = document.createElement('div');
        dlg.style.cssText = 'width:560px;max-width:92vw;max-height:80vh;overflow:auto;background:#1e2430;border:1px solid #3a4356;border-radius:10px;padding:18px;color:#dfe5ef;font-size:13px;box-shadow:0 12px 40px rgba(0,0,0,.6);';
        overlay.appendChild(dlg);
        document.body.appendChild(overlay);
        overlay.addEventListener('click', function (e) { if (e.target === overlay) overlay.remove(); });

        function esc(s) { var d = document.createElement('div'); d.textContent = s; return d.innerHTML; }
        function html(t) { dlg.innerHTML = t; }
        function post(url, body) {
            return fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) })
                .then(function (r) { return r.json(); });
        }

        // ⚡ 一键自动收集：全盘扫描 → 一次性保守导入
        function stepAuto() {
            html('<div style="font-size:15px;font-weight:bold;margin-bottom:10px;">⚡ 一键自动收集</div><div>正在全盘智能扫描所有老版本的记忆库（可能需要十几秒）…<br><span style="color:#8b95a7;">扫描范围：同级目录 + 各盘符常见位置</span></div>');
            post('/api/memory/import/auto').then(function (res) {
                if (!res.ok) { html('<div style="color:#e74c3c;">自动收集失败：' + esc(res.err || '未知错误') + '</div><br><button class="mi-close" style="padding:6px 14px;cursor:pointer;">关闭</button><button class="mi-back" style="padding:6px 14px;margin-left:8px;cursor:pointer;">返回手动选择</button>'); bindClose(); bindBack(); return; }
                var rows = res.results.map(function (r) {
                    if (!r.ok) return '<div style="padding:6px 10px;border:1px solid #3a4356;border-radius:6px;margin-bottom:6px;color:#e74c3c;">❌ ' + esc(r.name) + '：' + esc(r.err || '') + '</div>';
                    return '<div style="padding:6px 10px;border:1px solid #3a4356;border-radius:6px;margin-bottom:6px;"><b>' + esc(r.name) + '</b>：✅ 新增 ' + r.added + ' 个，✏️ 重名改名保留 ' + r.renamed + ' 个</div>';
                }).join('');
                html('<div style="font-size:15px;font-weight:bold;margin-bottom:10px;">⚡ 自动收集完成 ✅</div>' +
                    '<div>共扫描 <b>' + res.sources + '</b> 个版本目录：全新导入 <b style="color:#2ecc71;">' + res.added + '</b> 个文件，重名改名保留 <b style="color:#f39c12;">' + res.renamed + '</b> 个（永不覆盖原记忆）</div><br>' + rows +
                    (res.snapshot_err ? '<div style="color:#f39c12;">⚠️ git 快照异常：' + esc(res.snapshot_err) + '</div>' : '<div style="color:#2ecc71;margin-top:8px;">已自动打 git 快照，可在记忆库历史中回退。</div>') +
                    '<br><div style="text-align:right;"><button class="mi-close" style="padding:6px 14px;cursor:pointer;background:#27ae60;color:#fff;border:none;border-radius:6px;">完成</button></div>');
                bindClose();
            }).catch(function (e) { toast('⚡ 自动收集请求失败：' + e); overlay.remove(); });
        }
        function bindBack() {
            var b = dlg.querySelector('.mi-back');
            if (b) b.addEventListener('click', stepCandidates);
        }

        // 第 1 步：候选列表
        function stepCandidates() {
            html('<div style="font-size:15px;font-weight:bold;margin-bottom:10px;">🧬 记忆大师 · 跨版本记忆导入</div><div>正在全盘智能探测老版本记忆库…</div>');
            post('/api/memory/import/candidates').then(function (res) {
                if (!res.ok) { html('<div style="color:#e74c3c;">探测失败：' + esc(res.err || '未知错误') + '</div><br><button class="mi-close" style="padding:6px 14px;cursor:pointer;">关闭</button>'); bindClose(); return; }
                if (!res.candidates.length) {
                    html('<div style="font-size:15px;font-weight:bold;margin-bottom:10px;">🧬 记忆大师</div>' +
                        '<div>全盘智能扫描未检测到含记忆库（private/记忆/）的老版本目录。<br>当前版本：' + esc(res.current) + '</div><br>' +
                        '<button class="mi-close" style="padding:6px 14px;cursor:pointer;">关闭</button>');
                    bindClose(); return;
                }
                var autoBtn = '<div style="background:#232b3a;border:1px solid #3498db;border-radius:8px;padding:12px;margin-bottom:12px;display:flex;align-items:center;gap:10px;">' +
                    '<div style="flex:1;"><b>⚡ 一键自动收集全部</b><br><span style="color:#8b95a7;font-size:12px;">自动扫描全部 ' + res.candidates.length + ' 个来源，保守导入所有新记忆（永不覆盖，前后 git 快照）</span></div>' +
                    '<button class="mi-auto" style="padding:8px 16px;cursor:pointer;background:#3498db;color:#fff;border:none;border-radius:6px;white-space:nowrap;">立即收集</button></div>';
                var rows = res.candidates.map(function (c, i) {
                    var d = new Date(c.mtime * 1000);
                    return '<div style="display:flex;align-items:center;gap:10px;padding:8px 10px;border:1px solid #3a4356;border-radius:6px;margin-bottom:6px;">' +
                        '<input type="radio" name="mi-src" value="' + esc(c.dir) + '"' + (i === 0 ? ' checked' : '') + ' style="cursor:pointer;">' +
                        '<div style="flex:1;"><b>' + esc(c.name) + '</b><br><span style="color:#8b95a7;font-size:12px;">' + c.count + ' 个记忆文件 · ' + d.toLocaleString() + '</span></div></div>';
                }).join('');
                html('<div style="font-size:15px;font-weight:bold;margin-bottom:4px;">🧬 记忆大师 · 选择来源版本</div>' +
                    '<div style="color:#8b95a7;margin-bottom:10px;">当前版本：' + esc(res.current) + ' · 导入策略：保守导入，永不覆盖/删除，重名自动改名保留</div>' +
                    autoBtn + rows +
                    '<div style="margin-top:12px;display:flex;gap:8px;justify-content:flex-end;">' +
                    '<button class="mi-close" style="padding:6px 14px;cursor:pointer;background:#2c3444;color:#dfe5ef;border:none;border-radius:6px;">取消</button>' +
                    '<button class="mi-next" style="padding:6px 14px;cursor:pointer;background:#3498db;color:#fff;border:none;border-radius:6px;">下一步：预览差异 →</button></div>');
                bindClose();
                dlg.querySelector('.mi-auto').addEventListener('click', stepAuto);
                dlg.querySelector('.mi-next').addEventListener('click', function () {
                    var sel = dlg.querySelector('input[name="mi-src"]:checked');
                    if (sel) stepScan(sel.value);
                });
            }).catch(function (e) { toast('🧬 探测请求失败：' + e); overlay.remove(); });
        }

        // 第 2 步：差异预览
        function stepScan(src) {
            html('<div>正在对比差异…</div>');
            post('/api/memory/import/scan', { src: src }).then(function (res) {
                if (!res.ok) { html('<div style="color:#e74c3c;">预览失败：' + esc(res.err || '') + '</div><br><button class="mi-close" style="padding:6px 14px;cursor:pointer;">关闭</button>'); bindClose(); return; }
                function lst(arr, key) {
                    if (!arr.length) return '<li style="color:#8b95a7;">（无）</li>';
                    return arr.map(function (x) { return '<li>' + esc(typeof x === 'string' ? x : (x.file + ' → ' + x['as'])); }).join('') + '</li>';
                }
                html('<div style="font-size:15px;font-weight:bold;margin-bottom:10px;">🧬 导入预览 · ' + esc(src) + '</div>' +
                    '<div><b style="color:#2ecc71;">✅ 全新导入（' + res.add.length + '）</b><ul style="margin:4px 0 10px 18px;">' + lst(res.add) + '</ul>' +
                    '<b style="color:#f39c12;">✏️ 重名改名保留（' + res.rename.length + '）</b><ul style="margin:4px 0 10px 18px;">' + lst(res.rename) + '</ul>' +
                    '<b style="color:#8b95a7;">⏭️ 跳过（' + res.skip.length + '）</b><ul style="margin:4px 0 10px 18px;">' + lst(res.skip) + '</ul></div>' +
                    '<div style="color:#8b95a7;margin-bottom:12px;">导入前、后各自动打一次 git 快照，可整体回退。</div>' +
                    '<div style="display:flex;gap:8px;justify-content:flex-end;">' +
                    '<button class="mi-close" style="padding:6px 14px;cursor:pointer;background:#2c3444;color:#dfe5ef;border:none;border-radius:6px;">取消</button>' +
                    '<button class="mi-run" style="padding:6px 14px;cursor:pointer;background:#27ae60;color:#fff;border:none;border-radius:6px;">执行导入</button></div>');
                bindClose();
                dlg.querySelector('.mi-run').addEventListener('click', function () { stepRun(src); });
            }).catch(function (e) { toast('🧬 预览请求失败：' + e); overlay.remove(); });
        }

        // 第 3 步：执行导入
        function stepRun(src) {
            html('<div>正在导入…（含前后两次 git 快照，请稍候）</div>');
            post('/api/memory/import/run', { src: src }).then(function (res) {
                if (!res.ok) { html('<div style="color:#e74c3c;">导入失败：' + esc(res.err || '') + '</div><br><button class="mi-close" style="padding:6px 14px;cursor:pointer;">关闭</button>'); bindClose(); return; }
                html('<div style="font-size:15px;font-weight:bold;margin-bottom:10px;">🧬 导入完成 ✅</div>' +
                    '<div>✅ 全新导入：<b>' + res.added + '</b> 个文件<br>✏️ 重名改名保留：<b>' + res.renamed + '</b> 个文件' +
                    (res.snapshot_err ? '<br><span style="color:#f39c12;">⚠️ git 快照异常：' + esc(res.snapshot_err) + '（文件已导入，仅快照未完成）</span>' : '<br><span style="color:#2ecc71;">已自动打 git 快照，可在记忆库历史中回退</span>') +
                    '</div><br><div style="text-align:right;"><button class="mi-close" style="padding:6px 14px;cursor:pointer;background:#27ae60;color:#fff;border:none;border-radius:6px;">完成</button></div>');
                bindClose();
            }).catch(function (e) { toast('🧬 导入请求失败：' + e); overlay.remove(); });
        }

        function bindClose() {
            var c = dlg.querySelector('.mi-close');
            if (c) c.addEventListener('click', function () { overlay.remove(); });
        }

        stepCandidates();
    };

    // ==================================================================
    // 🔑 密码大师：跨版本浏览器 profile/密码库导入向导
    // （candidates → scan 预览 → run 导入；不解密不展示任何明文密码）
    // ==================================================================
    App.profileImportMaster = function () {
        var toast = App._logMasterToast || function (m) { _dlgAlert(m); };
        var overlay = document.createElement('div');
        overlay.style.cssText = 'position:fixed;inset:0;z-index:100000;background:rgba(0,0,0,.55);display:flex;align-items:center;justify-content:center;';
        var dlg = document.createElement('div');
        dlg.style.cssText = 'width:560px;max-width:92vw;max-height:80vh;overflow:auto;background:#1e2430;border:1px solid #3a4356;border-radius:10px;padding:18px;color:#dfe5ef;font-size:13px;box-shadow:0 12px 40px rgba(0,0,0,.6);';
        overlay.appendChild(dlg);
        document.body.appendChild(overlay);
        overlay.addEventListener('click', function (e) { if (e.target === overlay) overlay.remove(); });

        function esc(s) { var d = document.createElement('div'); d.textContent = s; return d.innerHTML; }
        function html(t) { dlg.innerHTML = t; }
        function post(url, body) {
            return fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) })
                .then(function (r) { return r.json(); });
        }
        function bindClose() {
            var c = dlg.querySelector('.mi-close');
            if (c) c.addEventListener('click', function () { overlay.remove(); });
        }
        function bindBack(fn) {
            var b = dlg.querySelector('.mi-back');
            if (b) b.addEventListener('click', fn);
        }

        // ⚡ 一键自动收集
        function stepAuto() {
            html('<div style="font-size:15px;font-weight:bold;margin-bottom:10px;">🔑 密码大师 · ⚡ 一键自动收集</div><div>正在全盘智能扫描所有老版本的浏览器密码库/登录态（可能需要十几秒）…<br><span style="color:#8b95a7;">提示：导入前请关闭浏览器会话，防止数据库文件占用</span></div>');
            post('/api/browser/profile/import/auto').then(function (res) {
                if (!res.ok) { html('<div style="color:#e74c3c;">自动收集失败：' + esc(res.err || '未知错误') + '</div><br><button class="mi-close" style="padding:6px 14px;cursor:pointer;">关闭</button><button class="mi-back" style="padding:6px 14px;margin-left:8px;cursor:pointer;">返回手动选择</button>'); bindClose(); bindBack(stepCandidates); return; }
                var rows = res.results.map(function (r) {
                    if (!r.ok) return '<div style="padding:6px 10px;border:1px solid #3a4356;border-radius:6px;margin-bottom:6px;color:#e74c3c;">❌ ' + esc(r.name) + '：' + esc(r.err || '') + '</div>';
                    return '<div style="padding:6px 10px;border:1px solid #3a4356;border-radius:6px;margin-bottom:6px;"><b>' + esc(r.name) + '</b>：✅ 新增 ' + r.added + ' 个关键文件，✏️ 重名改名保留 ' + r.renamed + ' 个</div>';
                }).join('');
                html('<div style="font-size:15px;font-weight:bold;margin-bottom:10px;">⚡ 密码库收集完成 ✅</div>' +
                    '<div>全新导入 <b style="color:#2ecc71;">' + res.total_add + '</b> 个关键文件，重名改名保留 <b style="color:#f39c12;">' + res.total_rename + '</b> 个（永不覆盖）</div><br>' + rows +
                    '<div style="color:#8b95a7;margin-top:8px;font-size:12px;">⚠️ 换电脑/换 Windows 账户后，DPAPI 加密的旧密码会失效（登录态 Cookie 一般仍有效）。建议重启软件或关闭浏览器会话后重新打开使导入生效。</div>' +
                    '<br><div style="text-align:right;"><button class="mi-close" style="padding:6px 14px;cursor:pointer;background:#27ae60;color:#fff;border:none;border-radius:6px;">完成</button></div>');
                bindClose();
            }).catch(function (e) { toast('🔑 自动收集请求失败：' + e); overlay.remove(); });
        }

        // 第 1 步：候选列表（每个 profile 单元 = 一条）
        function stepCandidates() {
            html('<div style="font-size:15px;font-weight:bold;margin-bottom:10px;">🔑 密码大师 · 跨版本密码库导入</div><div>正在全盘智能探测老版本浏览器 profile（Login Data/Cookies/Local State）…</div>');
            post('/api/browser/profile/import/candidates').then(function (res) {
                if (!res.ok) { html('<div style="color:#e74c3c;">探测失败：' + esc(res.err || '未知错误') + '</div><br><button class="mi-close" style="padding:6px 14px;cursor:pointer;">关闭</button>'); bindClose(); return; }
                if (!res.candidates.length) {
                    html('<div style="font-size:15px;font-weight:bold;margin-bottom:10px;">🔑 密码大师</div>' +
                        '<div>全盘智能扫描未检测到含浏览器密码库/登录态的老版本目录。<br>当前版本：' + esc(res.current) + '</div><br>' +
                        '<button class="mi-close" style="padding:6px 14px;cursor:pointer;">关闭</button>');
                    bindClose(); return;
                }
                var autoBtn = '<div style="background:#232b3a;border:1px solid #3498db;border-radius:8px;padding:12px;margin-bottom:12px;display:flex;align-items:center;gap:10px;">' +
                    '<div style="flex:1;"><b>⚡ 一键自动收集全部</b><br><span style="color:#8b95a7;font-size:12px;">自动扫描全部 ' + res.candidates.length + ' 个 profile 单元，保守导入所有密码库/登录态（永不覆盖，前后 git 快照）</span></div>' +
                    '<button class="mi-auto" style="padding:6px 14px;cursor:pointer;background:#3498db;color:#fff;border:none;border-radius:6px;white-space:nowrap;">⚡ 自动收集</button></div>';
                var rows = res.candidates.map(function (c, i) {
                    var d = new Date(c.mtime * 1000);
                    return '<div style="display:flex;align-items:center;gap:10px;padding:8px 10px;border:1px solid #3a4356;border-radius:6px;margin-bottom:6px;">' +
                        '<input type="radio" name="pi-src" value="' + esc(c.dir) + '" data-pp="' + esc(c.profile_path) + '"' + (i === 0 ? ' checked' : '') + ' style="cursor:pointer;">' +
                        '<div style="flex:1;"><b>' + esc(c.name) + '</b><br><span style="color:#8b95a7;font-size:12px;">' + c.count + ' 个关键文件 · ' + c.total_mb + ' MB · ' + d.toLocaleString() + '</span></div></div>';
                }).join('');
                html('<div style="font-size:15px;font-weight:bold;margin-bottom:4px;">🔑 密码大师 · 选择来源 profile</div>' +
                    '<div style="color:#8b95a7;margin-bottom:10px;">当前版本：' + esc(res.current) + ' · 策略：保守导入，永不覆盖/删除，重名自动改名保留 · 只迁移文件，不解密不展示明文密码</div>' +
                    autoBtn + rows +
                    '<div style="margin-top:12px;display:flex;gap:8px;justify-content:flex-end;">' +
                    '<button class="mi-close" style="padding:6px 14px;cursor:pointer;background:#2c3444;color:#dfe5ef;border:none;border-radius:6px;">取消</button>' +
                    '<button class="mi-next" style="padding:6px 14px;cursor:pointer;background:#3498db;color:#fff;border:none;border-radius:6px;">下一步：预览差异 →</button></div>');
                bindClose();
                var a = dlg.querySelector('.mi-auto');
                if (a) a.addEventListener('click', stepAuto);
                var n = dlg.querySelector('.mi-next');
                if (n) n.addEventListener('click', function () {
                    var sel = dlg.querySelector('input[name="pi-src"]:checked');
                    if (!sel) { toast('请先选择一个来源'); return; }
                    stepScan(sel.value, sel.getAttribute('data-pp'));
                });
            }).catch(function (e) { toast('🔑 探测请求失败：' + e); overlay.remove(); });
        }

        // 第 2 步：scan 预览 → 确认后 run
        function stepScan(src, pp) {
            html('<div style="font-size:15px;font-weight:bold;margin-bottom:10px;">🔑 密码大师 · 差异预览</div><div>正在对比关键文件（Local State / Login Data / Cookies…）…</div>');
            post('/api/browser/profile/import/scan', { src: src, profile_path: pp }).then(function (res) {
                if (!res.ok) { html('<div style="color:#e74c3c;">预览失败：' + esc(res.err || '未知错误') + '</div><br><button class="mi-close" style="padding:6px 14px;cursor:pointer;">关闭</button>'); bindClose(); return; }
                function fmt(arr, icon, label) {
                    if (!arr.length) return '';
                    return '<div style="margin:8px 0 4px;font-weight:bold;">' + icon + ' ' + label + '（' + arr.length + '）</div>' +
                        arr.slice(0, 30).map(function (x) {
                            var t = x.file ? x.file : x;
                            return '<div style="color:#8b95a7;font-size:12px;padding:2px 0 2px 14px;">' + esc(typeof t === 'string' ? t : (t.file + (x.as ? ' → ' + x.as : ''))) + '</div>';
                        }).join('') + (arr.length > 30 ? '<div style="color:#8b95a7;font-size:12px;padding-left:14px;">…等 ' + arr.length + ' 个</div>' : '');
                }
                html('<div style="font-size:15px;font-weight:bold;margin-bottom:4px;">🔑 密码大师 · 确认导入</div>' +
                    '<div style="color:#8b95a7;margin-bottom:8px;">来源：' + esc(src) + '<br>目标：' + esc(res.dst_profile) + '</div>' +
                    '<div>✅ 全新导入：<b style="color:#2ecc71;">' + res.add.length + '</b> 个 · ✏️ 重名改名保留：<b style="color:#f39c12;">' + res.rename.length + '</b> 个（永不覆盖/删除）</div>' +
                    fmt(res.add, '✅', '全新导入') + fmt(res.rename, '✏️', '重名改名') +
                    '<div style="color:#f39c12;margin-top:10px;font-size:12px;">⚠️ 导入前请确保浏览器会话已关闭（防止 SQLite 占用）。导入前后各打一次 git 快照。</div>' +
                    '<br><div style="display:flex;gap:8px;justify-content:flex-end;">' +
                    '<button class="mi-back" style="padding:6px 14px;cursor:pointer;background:#2c3444;color:#dfe5ef;border:none;border-radius:6px;">← 返回</button>' +
                    '<button class="mi-run" style="padding:6px 14px;cursor:pointer;background:#e67e22;color:#fff;border:none;border-radius:6px;">开始导入</button></div>');
                bindClose();
                bindBack(function () { stepCandidates(); });
                var r = dlg.querySelector('.mi-run');
                if (r) r.addEventListener('click', function () { stepRun(src, pp); });
            }).catch(function (e) { toast('🔑 预览请求失败：' + e); overlay.remove(); });
        }

        // 第 3 步：执行导入
        function stepRun(src, pp) {
            html('<div style="font-size:15px;font-weight:bold;margin-bottom:10px;">🔑 密码大师 · 导入中…</div><div>正在保守导入关键文件（不会覆盖任何现有文件）…</div>');
            post('/api/browser/profile/import/run', { src: src, profile_path: pp }).then(function (res) {
                if (!res.ok) { html('<div style="color:#e74c3c;">导入失败：' + esc(res.err || '未知错误') + '</div><br><button class="mi-close" style="padding:6px 14px;cursor:pointer;">关闭</button>'); bindClose(); return; }
                html('<div style="font-size:15px;font-weight:bold;margin-bottom:10px;">🔑 导入完成 ✅</div>' +
                    '<div>✅ 全新导入：<b>' + res.added + '</b> 个关键文件<br>✏️ 重名改名保留：<b>' + res.renamed + '</b> 个</div>' +
                    '<div style="color:#2ecc71;margin-top:8px;">' + esc(res.hint || '完成') + '</div>' +
                    '<br><div style="text-align:right;"><button class="mi-close" style="padding:6px 14px;cursor:pointer;background:#27ae60;color:#fff;border:none;border-radius:6px;">完成</button></div>');
                bindClose();
            }).catch(function (e) { toast('🔑 导入请求失败：' + e); overlay.remove(); });
        }

        stepCandidates();
    };
})();
;

/* ==== app-agentimportmaster.js ==== */
// 🛰️ 万能智能体数据导入大师：外部 Agent（zcode/codex/claude…）本地会话库只读导入
// 纪律：copy-then-read 三件套齐拷、一源一库、四元指纹去重、敏感文件永不入库
(function () {
    function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
    function post(url, body) {
        return fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) }).then(function (r) { return r.json(); });
    }

    App.agentImportMaster = function () {
        // 弹窗骨架（与密码大师同风格）
        var ov = document.createElement('div');
        ov.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.55);z-index:99999;display:flex;align-items:center;justify-content:center;';
        var box = document.createElement('div');
        box.style.cssText = 'background:#1b2230;color:#dfe6f2;border-radius:12px;padding:18px;width:min(680px,92vw);max-height:82vh;overflow:auto;font-size:13px;line-height:1.6;box-shadow:0 8px 40px rgba(0,0,0,.5);';
        ov.appendChild(box); document.body.appendChild(ov);
        function html(h) { box.innerHTML = h; }
        function bind(sel, fn) { var el = box.querySelector(sel); if (el) el.onclick = fn; }
        function close() { ov.remove(); }

        // 第 1 步：候选探测
        function stepCandidates() {
            html('<div style="font-size:15px;font-weight:bold;margin-bottom:10px;">🛰️ 万能导入大师 · 探测本机 Agent 数据源…</div>');
            post('/api/agent/import/candidates').then(function (res) {
                if (!res.ok) { html('<div style="color:#e74c3c;">探测失败：' + esc(res.err || '') + '</div>'); return; }
                var rows = res.candidates.map(function (c, i) {
                    var badge = c.ready ? '<span style="color:#2ecc71;">✔ 可导入</span>' : '<span style="color:#8b95a7;">⛔ 不可用' + esc(c.err ? '（' + c.err + '）' : '') + '</span>';
                    return '<label style="display:flex;gap:8px;align-items:center;padding:8px 10px;border:1px solid #3a4356;border-radius:8px;margin-bottom:6px;cursor:' + (c.ready ? 'pointer' : 'not-allowed') + ';opacity:' + (c.ready ? 1 : .55) + ';">'
                        + '<input type="radio" name="ai-agent" value="' + esc(c.agent) + '"' + (c.ready ? '' : ' disabled') + ' style="cursor:pointer;">'
                        + '<div style="flex:1;"><b>' + c.icon + ' ' + esc(c.label) + '</b> ' + badge + '<br>'
                        + '<span style="color:#8b95a7;font-size:12px;">' + esc(c.path || c.err || '') + (c.size_mb ? ' · ' + c.size_mb + ' MB' : '') + '</span></div></label>';
                }).join('');
                html('<div style="font-size:15px;font-weight:bold;margin-bottom:4px;">🛰️ 万能导入大师 · 选择数据源</div>'
                    + '<div style="color:#8b95a7;margin-bottom:10px;">机器 ' + esc(res.machine) + ' · 用户 ' + esc(res.user) + ' · 纪律：只读拷贝三件套后抽取，永不改动源库；一源一库隔离；四元指纹去重；敏感文件永不入库</div>'
                    + rows
                    + '<div style="margin-top:12px;display:flex;gap:8px;justify-content:flex-end;">'
                    + '<button id="ai-close" style="padding:6px 14px;cursor:pointer;">关闭</button>'
                    + '<button id="ai-scan" style="padding:6px 14px;cursor:pointer;background:#2d6cdf;border:none;color:#fff;border-radius:6px;">下一步：预览</button></div>');
                bind('#ai-close', close);
                bind('#ai-scan', function () {
                    var r = box.querySelector('input[name=ai-agent]:checked');
                    if (r) stepScan(r.value);
                });
            });
        }

        // 第 2 步：scan 预览
        function stepScan(agent) {
            html('<div style="font-size:15px;font-weight:bold;margin-bottom:10px;">🛰️ 万能导入大师 · 预览会话清单…</div>');
            post('/api/agent/import/scan', { agent: agent }).then(function (res) {
                if (!res.ok) { html('<div style="color:#e74c3c;">预览失败：' + esc(res.err || '') + '</div><button onclick="this.closest(\'div\').parentNode" id="ai-back" style="margin-top:8px;padding:6px 14px;cursor:pointer;">返回</button>'); bind('#ai-back', stepCandidates); return; }
                var rows = res.sessions.slice(0, 200).map(function (s) {
                    return '<div style="padding:4px 8px;border-bottom:1px solid #2a3242;display:flex;gap:8px;"><span style="color:#8b95a7;min-width:150px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">' + esc((s.project_path || '').split('\\').pop()) + '</span><span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">' + esc(s.title) + '</span><span style="color:#8b95a7;">' + s.msg_count + '条</span></div>';
                }).join('');
                html('<div style="font-size:15px;font-weight:bold;margin-bottom:4px;">🛰️ 万能导入大师 · 共 ' + res.total + ' 个会话（预览前200）</div>'
                    + '<div style="color:#8b95a7;margin-bottom:8px;">指纹前缀：' + esc(res.fingerprint_prefix) + '|… · 拷贝文件：' + esc((res.copied || []).join(', ')) + '</div>'
                    + '<div style="max-height:340px;overflow:auto;border:1px solid #3a4356;border-radius:8px;margin-bottom:12px;">' + rows + '</div>'
                    + '<div style="display:flex;gap:8px;justify-content:flex-end;">'
                    + '<button id="ai-back" style="padding:6px 14px;cursor:pointer;">返回</button>'
                    + '<button id="ai-run" style="padding:6px 14px;cursor:pointer;background:#27ae60;border:none;color:#fff;border-radius:6px;">导入到朱峰库</button></div>');
                bind('#ai-back', stepCandidates);
                bind('#ai-run', function () { stepRun(agent); });
            });
        }

        // 第 3 步：执行导入
        function stepRun(agent) {
            html('<div style="font-size:15px;font-weight:bold;margin-bottom:10px;">🛰️ 万能导入大师 · 正在导入…<br><span style="color:#8b95a7;font-size:12px;">增量导入：已存在的会话只刷新统计，不会重复插入</span></div>');
            post('/api/agent/import/run', { agent: agent }).then(function (res) {
                if (!res.ok) { html('<div style="color:#e74c3c;">导入失败：' + esc(res.err || '') + '</div>'); return; }
                var dbs = (res.dbs || [])[0] || {};
                var projects = (dbs.projects || []).map(function (p) { return '<div style="padding:2px 0;">📁 ' + esc(p) + '</div>'; }).join('');
                html('<div style="font-size:15px;font-weight:bold;margin-bottom:10px;">✅ 导入完成</div>'
                    + '<div>新增会话 <b>' + res.new_sessions + '</b> · 新增正文消息 <b>' + res.new_messages + '</b> · 已存在刷新 <b>' + res.updated_existing + '</b></div>'
                    + '<div style="margin-top:8px;">库文件：<code style="color:#8b95a7;">' + esc(dbs.path || res.dir) + '</code></div>'
                    + '<div style="margin-top:10px;color:#8b95a7;">项目归属（四元指纹隔离，不会与其他机器/用户/Agent 混淆）：</div>'
                    + '<div style="max-height:200px;overflow:auto;border:1px solid #3a4356;border-radius:8px;padding:6px 10px;margin-top:4px;">' + (projects || '（无）') + '</div>'
                    + '<div style="margin-top:12px;text-align:right;"><button id="ai-close" style="padding:6px 14px;cursor:pointer;">完成</button></div>');
                bind('#ai-close', close);
            });
        }

        stepCandidates();
    };
})();
;

/* ==== app-filemaster.js ==== */
// ========== app-filemaster.js - 🧹 文件资源管理师 ==========
// 功能：点一下打包「文件体检任务」发送到新对话，让 AI 扫描项目垃圾文件：
//   ① 垃圾文件扫描（_tmp_*/临时文件/空文件，只报告）② bak 收容（移到 private/垃圾场/bak收容/）
//   ③ 陈旧 bak 清理（>30天，必须二次确认）④ git 卫生检查 ⑤ 可疑文件查询
// 安全红线（写死在提示词里）：白名单源码目录永不动；bak 只移不删；删除必须用户二次确认。
(function () {
    'use strict';

    function buildPrompt() {
        var lines = [];
        lines.push('===== 🧹 文件资源管理师 · 项目文件体检任务 =====');
        lines.push('生成时间: ' + new Date().toLocaleString());
        lines.push('项目根目录: 以你当前工作目录(cwd)为准,不要假设固定路径');
        lines.push('');
        lines.push('【你的角色】你是「文件资源管理师」，负责项目文件卫生：垃圾文件扫描、bak 收容、陈旧 bak 清理、git 卫生检查、可疑文件查询。');
        lines.push('');
        lines.push('【本次任务】对项目根目录做一次全面文件体检，输出以下四份报告：');
        lines.push('1. 垃圾文件清单：扫描 _tmp_*、_scan*、临时文件、空文件、无主文件（只报告，先不要动）');
        lines.push('2. bak 收容清单：散落各处的 .bak / .bak.* 文件，建议移入收容目录 private/垃圾场/bak收容/（移动前先列出「来源路径 → 收容路径」映射表）');
        lines.push('3. 陈旧 bak 待删清单：收容目录中修改时间超过 30 天的 bak，列出后等待我确认，确认前绝不能删');
        lines.push('4. git 卫生报告：检查 .gitignore 是否覆盖该忽略的目录（缓存/日志/数据），列出未跟踪的可疑文件');
        lines.push('');
        lines.push('【安全红线 · 必须严格遵守】');
        lines.push('① 白名单永不动：server/、public/ 的源码文件、.git、python/、private/记忆/ 一律禁止修改/移动/删除（其中的 .bak 例外，只允许移动到收容目录）');
        lines.push('② 修改时间在 2 小时内的文件标记为「疑似活跃勿动」，只报告不处理');
        lines.push('③ 本轮只允许执行「移动到收容目录」类操作，且必须在消息里给出完整映射表；任何删除操作必须先出清单、等我明确回复确认后才执行');
        lines.push('④ 执行收容/删除前，先对项目做一次 git 提交兜底（如果工作区不干净）；扫描要排除 python/、node_modules/、.git/ 目录，避免卡死');
        lines.push('⑤ 收容目录不存在时先创建；移动后要在报告里保留来源信息，保证可回溯');
        lines.push('');
        lines.push('现在开始体检，先输出四份报告再等我裁决，不要擅自动手删除任何文件。');
        return lines.join('\n');
    }

    App.fileMaster = function (srcBox) {
        var self = App;
        try {
            var chat = self._logMasterFindChat ? self._logMasterFindChat(srcBox) : null;
            var prompt = buildPrompt();
            if (typeof self._logMasterSendToNewChat !== 'function') {
                self._logMasterToast('文件资源管理师依赖日志大师公共链路，加载失败');
                return;
            }
            self._logMasterSendToNewChat(srcBox, chat, prompt, '🧹 文件体检', 'filemaster');
            if (self._logMasterToast) self._logMasterToast('🧹 文件体检任务已发送到新对话，AI 将先出报告再等你确认…');
        } catch (e) {
            console.error('[FileMaster]', e);
            if (self._logMasterToast) self._logMasterToast('文件资源管理师执行出错: ' + e.message);
        }
    };
})();
;

/* ==== app-incognito-master.js ==== */
// ========== app-incognito-master.js - 🕶️ 无痕大师（对话级无痕模式） ==========
// 功能：挂在大师集群下拉菜单内（由 app-mastercluster.js 调用注册）。
//   开启后：本对话的所有内容不写入服务器数据库（chat_history / nodes / 流式补写），
//   关闭页面即全部丢失；仅保留在页面内存中，刷新后也不存在。
// 原理：拦截 DB.addChatMessage、DB._request 的 /chat/ POST、sendBeacon 补写、
//   Store.saveChatBox 落库（无痕对话仍保留内存状态，只是不发送到服务器）。
(function () {
    'use strict';

    var INC = { chats: {} };   // chatId -> true

    function chatIdOf(boxEl) {
        if (!boxEl || !boxEl.id) return null;
        return boxEl.id.replace(/^chatbox-/, '') || null;
    }

    function isIncognito(chatId) { return !!(chatId && INC.chats[chatId]); }

    function toggle(boxEl) {
        var chatId = chatIdOf(boxEl);
        if (!chatId) return false;
        if (INC.chats[chatId]) {
            delete INC.chats[chatId];
            return false;   // 已退出无痕
        }
        INC.chats[chatId] = true;
        return true;        // 已进入无痕
    }

    function markBadge(boxEl, on) {
        try {
            var titleEl = boxEl && boxEl.querySelector('.title');
            if (!titleEl) return;
            if (on) {
                if (!titleEl.dataset._incPrev) titleEl.dataset._incPrev = titleEl.textContent;
                titleEl.textContent = '🕶️ ' + titleEl.dataset._incPrev.replace(/^🕶️ /, '');
            } else if (titleEl.dataset._incPrev) {
                titleEl.textContent = titleEl.dataset._incPrev.replace(/^🕶️ /, '');
                delete titleEl.dataset._incPrev;
            }
        } catch (e) {}
    }

    // ---------- 拦截层：挂到 window.DB 加载后（本文件在 db.js 之后加载） ----------
    function installInterceptors() {
        if (typeof DB === 'undefined') return false;

        // 1) 拦截 addChatMessage（主落库通道）
        if (!DB._incOrigAdd) {
            DB._incOrigAdd = DB.addChatMessage;
            DB.addChatMessage = function (sessionId) {
                if (isIncognito(sessionId)) {
                    return Promise.resolve({ ok: true, incognito: true });
                }
                return DB._incOrigAdd.apply(DB, arguments);
            };
        }

        // 2) 拦截 _request 层（兜底：/chat/xxx 的 POST / DELETE、/nodes 直接 saveNode 等）
        if (!DB._incOrigReq && typeof DB._request === 'function') {
            DB._incOrigReq = DB._request;
            DB._request = function (method, path) {
                try {
                    var m = String(path || '').match(/^\/chat\/([^/?]+)/);
                    if (m && method !== 'GET' && isIncognito(decodeURIComponent(m[1]))) {
                        return Promise.resolve({ ok: true, incognito: true });
                    }
                } catch (e) {}
                return DB._incOrigReq.apply(DB, arguments);
            };
        }

        // 3) 拦截 saveNode / saveCanvasView 中的无痕对话（nodes 落库）
        if (!DB._incOrigSaveNode && typeof DB.saveNode === 'function') {
            DB._incOrigSaveNode = DB.saveNode;
            DB.saveNode = function (box) {
                if (box && isIncognito(box.id)) return Promise.resolve({ ok: true, incognito: true });
                return DB._incOrigSaveNode.apply(DB, arguments);
            };
        }

        return true;
    }

    if (!installInterceptors()) {
        // db.js 尚未加载：延迟安装
        var _t = setInterval(function () { if (installInterceptors()) clearInterval(_t); }, 100);
    }

    // 4) 拦截页面关闭前的 sendBeacon 补写（store.js beforeunload 直发 /chat/）
    window.addEventListener('beforeunload', function () {
        try {
            var origSend = navigator.sendBeacon.bind(navigator);
            // 同步场景无法拦截 sendBeacon 本身，改为清空 pending 流式补写
            if (typeof App !== 'undefined' && Array.isArray(App.chatBoxes)) {
                App.chatBoxes.forEach(function (c) {
                    if (c && isIncognito(c.id)) c._pendingStreamSave = null;
                });
            }
        } catch (e) {}
    }, true);

    // 猴子补 sendBeacon：无痕对话的 /chat/ beacon 直接丢弃
    try {
        var origBeacon = navigator.sendBeacon && navigator.sendBeacon.bind(navigator);
        if (origBeacon) {
            navigator.sendBeacon = function (url, data) {
                try {
                    var m = String(url || '').match(/\/chat\/([^/?]+)/);
                    if (m && isIncognito(decodeURIComponent(m[1]))) return true;   // 假装成功，实际丢弃
                } catch (e) {}
                return origBeacon(url, data);
            };
        }
    } catch (e) {}

    // ---------- 菜单绿点同步：无痕状态变化时刷新下拉菜单里的指示点 ----------
    function updateDockBtn(on) {
        try {
            document.querySelectorAll('.mc-item.mc-incognitomaster .mc-inc-dot').forEach(function (dot) {
                dot.style.background = on ? '#2ecc71' : '#4a5568';
            });
        } catch (e) {}
    }

    // ---------- 开关动画提示：全屏中央短暂横幅 ----------
    function showAnim(on) {
        try {
            var banner = document.createElement('div');
            banner.style.cssText = [
                'position:fixed', 'top:50%', 'left:50%',
                'transform:translate(-50%,-50%) scale(0.9)',
                'z-index:99999', 'pointer-events:none',
                'display:flex', 'align-items:center', 'gap:12px',
                'padding:18px 32px', 'border-radius:14px',
                'font-size:18px', 'font-weight:600', 'color:#fff',
                'background:' + (on ? 'rgba(20,32,26,0.94)' : 'rgba(52,40,22,0.94)'),
                'border:1px solid ' + (on ? '#2ecc71' : '#e0a030'),
                'box-shadow:0 0 30px ' + (on ? 'rgba(46,204,113,0.45)' : 'rgba(224,160,48,0.45)'),
                'opacity:0',
                'transition:opacity .25s ease, transform .25s ease'
            ].join(';');
            var icon = document.createElement('span');
            icon.textContent = '🕶️';
            icon.style.cssText = 'font-size:30px;animation:incWave .9s ease;';
            var txt = document.createElement('div');
            txt.innerHTML = (on ? '已进入 <b>无痕模式</b><br><span style="font-size:13px;opacity:.75;font-weight:400">本对话内容不写入记忆，关闭页面即丢失</span>'
                                   : '已退出无痕模式<br><span style="font-size:13px;opacity:.75;font-weight:400">恢复记忆写入</span>');
            banner.appendChild(icon);
            banner.appendChild(txt);
            document.body.appendChild(banner);

            // 注入动画 keyframes（只注入一次）
            if (!document.getElementById('incognito-anim-style')) {
                var st = document.createElement('style');
                st.id = 'incognito-anim-style';
                st.textContent = '@keyframes incWave{0%{transform:rotate(-20deg) scale(0.5);opacity:0}50%{transform:rotate(10deg) scale(1.2);opacity:1}100%{transform:rotate(0) scale(1)}}';
                document.head.appendChild(st);
            }

            requestAnimationFrame(function () {
                banner.style.opacity = '1';
                banner.style.transform = 'translate(-50%,-50%) scale(1)';
            });
            setTimeout(function () {
                banner.style.opacity = '0';
                banner.style.transform = 'translate(-50%,-50%) scale(0.95)';
                setTimeout(function () { banner.remove(); }, 300);
            }, 1800);
        } catch (e) {}
    }

    // ---------- 对外 API ----------
    window.IncognitoMaster = {
        toggle: function (boxEl) {
            var on = toggle(boxEl);
            markBadge(boxEl, on);
            updateDockBtn(on);
            showAnim(on);
            return on;
        },
        isIncognito: isIncognito
    };
})();
;
