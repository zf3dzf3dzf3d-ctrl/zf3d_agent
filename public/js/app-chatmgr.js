// ========== app-chatmgr.js - 对话管理 + 小地图更新 ==========
Object.assign(App, {
        // ===== 对话管理工具（供 Tools.execute 调用） =====
        chatManage: function(args, callerId) {
            var self = this;
            args = args || {};
            var action = args.action || 'list';
            // 【跨对话指挥链 G2】身份打通：callerId = 发起本条命令的对话 id（由 tools-04-execute 透传 executionChatId）。
            //   兜底：若上游没透传（如宏/流水线直接调用），退回当前活跃对话 currentChatId。
            //   供 close self 与审核归属判定使用；解析后挂到 args._callerId 供各分支共享。
            var _cid = callerId || self.currentChatId || '';
            args._callerId = _cid;
            self._lastCallerId = _cid;

            if (action === 'list') {
                // 列出所有对话框
                var boxes = self.chatBoxes.map(function(c) {
                    var title = c.el.querySelector('.title') ? c.el.querySelector('.title').textContent : '';
                    return {
                        id: c.id,
                        title: title,
                        modelId: c.modelId || '',
                        isSending: !!c.isSending,
                        historyLen: c.history.length,
                        queueLen: c.queue.length
                    };
                });
                var msg = '当前共有 ' + boxes.length + ' 个对话：\n';
                boxes.forEach(function(b, i) {
                    msg += (i+1) + '. [' + b.id + '] ' + b.title + ' | 模型: ' + (b.modelId || '未选择模型') + ' | 历史: ' + b.historyLen + '条' + (b.isSending ? ' | 发送中' : '') + '\n';
                });
                return { success: true, message: msg, tool: 'chat_manage', data: { boxes: boxes } };
            }

            if (action === 'create') {
                // 新建对话
                var canvas = document.getElementById('canvasContent') || document.getElementById('canvasArea');
                var cRect = canvas.getBoundingClientRect();
                // 如果有现成对话，在最近的右边偏移创建；否则在画布中心
                var lastBox = self.chatBoxes[self.chatBoxes.length - 1];
                var posX, posY;
                // 鼠标位置优先（记录自全局 mousemove），仅 AI 工具调用未指定坐标时使用
                var _m = (typeof window.__zfLastMouse === 'object' && window.__zfLastMouse) ? window.__zfLastMouse : null;
                if (typeof args.x === 'number' && typeof args.y === 'number') {
                    posX = args.x;
                    posY = args.y;
                } else if (_m && typeof _m.clientX === 'number' && typeof _m.clientY === 'number' && (_m.clientX > 0 || _m.clientY > 0)) {
                    // 换算为画布坐标（画布可能被 transform 平移/缩放）
                    var _tf = getComputedStyle(canvas).transform;
                    var _parts = (_tf && _tf !== 'none') ? _tf.match(/matrix\(([^)]+)\)/) : null;
                    var _vals = _parts ? _parts[1].split(',').map(parseFloat) : null;
                    // 优先取 matrix(a,b,c,d,e,f) 中的 a/d；非等比缩放时取几何均值兜底
                    var _scale = 1;
                    if (_vals && _vals.length >= 4 && isFinite(_vals[0]) && isFinite(_vals[3]) && _vals[0] && _vals[3]) {
                        _scale = (_vals[0] === _vals[3]) ? _vals[0] : Math.sqrt(Math.abs(_vals[0] * _vals[3]));
                    }
                    posX = (_m.clientX - cRect.left) / _scale;
                    posY = (_m.clientY - cRect.top) / _scale;
                } else if (lastBox && lastBox.el) {
                    posX = parseInt(lastBox.el.style.left) + 60;
                    posY = parseInt(lastBox.el.style.top) + 40;
                } else {
                    // 画布可见区域左上角
                    posX = Math.max(10, -cRect.left + 100);
                    posY = Math.max(10, -cRect.top + 60);
                }
                // 防散落保护：若目标位置离所有现有窗口都超过3000px（说明坐标异常/画布曾在坏状态下），
                // 改为跟随最靠右的窗口创建，避免新窗口被放到荒地导致"会话分家"
                if (self.chatBoxes.length > 0) {
                    var minDist = Infinity;
                    var rightBox = null, rightX = -Infinity;
                    self.chatBoxes.forEach(function(c) {
                        if (!c.el) return;
                        var bx = parseFloat(c.el.style.left) || 0;
                        var by = parseFloat(c.el.style.top) || 0;
                        var d = Math.max(Math.abs(bx - posX), Math.abs(by - posY));
                        if (d < minDist) minDist = d;
                        if (bx > rightX) { rightX = bx; rightBox = c; }
                    });
                    if (minDist > 3000 && rightBox && rightBox.el) {
                        console.warn('[ChatManage] 检测到新窗口位置异常（离群 ' + Math.round(minDist) + 'px），已自动吸附到主群右侧');
                        posX = (parseFloat(rightBox.el.style.left) || 0) + 60;
                        posY = (parseFloat(rightBox.el.style.top) || 0) + 40;
                    }
                }
                // 转换为客户端坐标
                var clientX = posX + cRect.left;
                var clientY = posY + cRect.top;
                // 模型ID：优先用参数指定的，其次用户习惯（上次选择），最后用最后一个对话的模型
                var modelId = args.model_id;
                if (!modelId) {
                    try {
                        var _hbit = (window.UserSettings && UserSettings.get) ? UserSettings.get('lastModelSelection', null) : null;
                        if (_hbit && _hbit.modelId && Models.get(_hbit.modelId)) modelId = _hbit.modelId;
                    } catch (e) {}
                }
                if (!modelId) modelId = lastBox ? lastBox.modelId : null;

                var chat = self.createChatBox(clientX, clientY, modelId);
                if (!chat) {
                    return { success: false, message: '创建对话失败', tool: 'chat_manage' };
                }

                // 【bugfix 20261116】派师窗消息丢失病灶修复：原逻辑要求显式传 auto_send=true 才发送，
                // 导致只传 message 的调用（i进化 M0 第2轮实锤 0 条消息入队）被静默丢弃。
                // 新语义：有 message 默认自动发送（auto_send 默认 true），显式传 false 才不发送。
                var _autoSend = (args.message != null && args.message !== '') ? (args.auto_send !== false) : false;
                if (_autoSend && args.message) {
                    var input = chat.el.querySelector('textarea');
                    if (input) {
                        input.value = args.message;
                    }
                    // 模拟发送流程
                    self.addMsg(chat.el, args.message, 'user', chat.modelId);
                    self.showQueryPin(chat.el, args.message);
                    self.updateChatTitle(chat.el, args.message);
                    chat.history.push({ role: 'user', content: args.message });
                    Store.addLog('info', chat.id, 'send', 'chat_manage 自动发送消息');
                    self.sendToModel(chat.el, chat);
                }
                // 【补丁J 20261116】师窗30秒健康检查：create 附 message 时登记哨兵，
                // 30s 后检查是否已有 assistant 回复；0 回复则告警并提示降级自跑。
                if (_autoSend) {
                    (function (cid) {
                        setTimeout(function () {
                            var c2 = self.findChat ? self.findChat(cid) : null;
                            if (!c2) return; // 已被关闭：无需健康检查
                            var hasReply = false;
                            try {
                                var hist = c2.messages || [];
                                for (var i = 0; i < hist.length; i++) { if (hist[i] && hist[i].role === 'assistant') { hasReply = true; break; } }
                            } catch (e) {}
                            if (!hasReply) {
                                Store.addLog('warn', cid, 'health-check', '补丁J：师窗派单30秒无回复（消息可能未入队/模型未响应），建议主对话降级自跑');
                                try { console.warn('[补丁J] 师窗 ' + cid + ' 30秒健康检查未通过：无 assistant 回复，请降级自跑'); } catch (e2) {}
                            }
                        }, 30000);
                    })(chat.id);
                }

                return {
                    success: true,
                    message: '已新建对话 [' + chat.id + ']，模型: ' + (modelId || '未选择模型') + (_autoSend ? '，已自动发送消息' : (args.message ? '，⚠️消息已填入但未自动发送（auto_send=false）' : '')),
                    tool: 'chat_manage',
                    data: { chat_id: chat.id }
                };
            }

            if (action === 'batch') {
                /* 【批量建组派窗 2026-12-06 alpha】一次调用建 N 个组、每组 M 窗，组壳/席位/文本全参数化：
                   args.groups = [{ team:'gzNN', size:2, task:'组任务', seats:[{codename:'alpha', x:画布X, y:画布Y, message:'派单文本', model_id?}, ...] }, ...]
                   时序保证（防混组的核心）：① 同步建组壳（size 个预留席，幂等）→ ② 逐席 createChatBox 第4参 trustedSpawn=true
                   （跳过 chatbox-00-toast.js 的自动 autobind 抢绑）→ ③ 立即同步 XHR /api/collab/autobind {chat_id, team_id}
                   显式领席（服务端按空席顺序领，先建先领 alpha 后建领 bravo；组满员即拒，绝不混组）→ ④ 回填身份落库 →
                   ⑤ 填 message 自动发送。坐标为画布绝对坐标（与 create 的 args.x/y 同语义）。 */
                var groups = args.groups || [];
                if (!groups.length) return { success: false, message: 'batch 需要 groups 数组', tool: 'chat_manage' };
                var _xsync = function (url, bodyObj) {
                    try {
                        var x2 = new XMLHttpRequest();
                        x2.open('POST', url, false);
                        x2.setRequestHeader('Content-Type', 'application/json');
                        x2.send(JSON.stringify(bodyObj));
                        return JSON.parse(x2.responseText || '{}');
                    } catch (e) { return { ok: false, error: String(e) }; }
                };
                var _batchResults = [], _batchErrs = [];
                groups.forEach(function (g, _gi) {
                    /* 【防撞名 2026-12-06 alpha】同步循环内 Date.now() 同毫秒多组会生成同名 team →
                       组壳幂等合并成一组导致混组，补组序号后缀保证唯一 */
                    var team = g.team || ('gz' + Date.now() + '_' + (_gi + 1));
                    var size = g.size || 2;
                    // 1) 组壳（collab create 同 id 幂等）
                    var shell = _xsync('/api/collab', { action: 'create', team: team, size: size, task: g.task || (team + ' 批量攻坚') });
                    if (!shell || !shell.ok) _batchErrs.push(team + ' 组壳异常: ' + ((shell && (shell.error || shell.msg)) || '未知'));
                    // 2) 逐席建窗+显式绑席（严格串行，席序=数组序）
                    (g.seats || []).forEach(function (st) {
                        /* 【坐标语义修正 2026-12-06 alpha】trustedSpawn=true 时 createChatBox 直用画布逻辑坐标
                           （chatbox-00-toast.js 信任派单守卫），此前 +cRect.left/top 是把逻辑坐标又加一遍
                           视口偏移（app-quick-create.js 同款漂移 bug），画布平移/缩放后子窗会飞出视口。 */
                        var chatB = self.createChatBox(st.x || 0, st.y || 0, st.model_id || null, true);
                        if (!chatB) { _batchErrs.push(team + '/' + (st.codename || '?') + ' 建窗失败'); return; }
                        var bres = _xsync('/api/collab/autobind', { chat_id: chatB.id, team_id: team });
                        var cnB = (bres && bres.codename) || '';
                        try {
                            if (bres && bres.ok && bres.bound) {
                                chatB._collabTeam = team; chatB._collabCodename = cnB;
                                if (chatB.el) { chatB.el._collabTeam = team; chatB.el._collabCodename = cnB; }
                                Store.saveChatBox(chatB);
                            }
                        } catch (e2) {}
                        // 3) 派单消息（默认自动发送，语义与 create 一致）
                        if (st.message) {
                            if (st.auto_send !== false) {
                                var inputB = chatB.el.querySelector('textarea');
                                if (inputB) inputB.value = st.message;
                                self.addMsg(chatB.el, st.message, 'user', chatB.modelId);
                                self.showQueryPin(chatB.el, st.message);
                                self.updateChatTitle(chatB.el, st.message);
                                chatB.history.push({ role: 'user', content: st.message });
                                Store.addLog('info', chatB.id, 'send', 'batch 批量派单消息');
                                self.sendToModel(chatB.el, chatB);
                            }
                        }
                        _batchResults.push({ chat_id: chatB.id, team: team, codename: cnB, bound: !!(bres && bres.bound), x: st.x, y: st.y });
                    });
                });
                var _okN = _batchResults.filter(function (r) { return r.bound; }).length;
                return {
                    success: _batchErrs.length === 0 && _okN === _batchResults.length && _batchResults.length > 0,
                    message: '批量完成：建窗 ' + _batchResults.length + ' 个，绑席成功 ' + _okN + (_batchErrs.length ? '；错误：' + _batchErrs.join('；') : ''),
                    tool: 'chat_manage',
                    data: { results: _batchResults, errors: _batchErrs }
                };
            }

            if (action === 'wait') {
                // 【指挥链 G1】异步等待目标对话空闲（返回 Promise，不冻结页面）
                var wChat = self.findChat ? self.findChat(args.chat_id) : null;
                if (!wChat) return { success: false, message: 'wait 未找到对话 [' + args.chat_id + ']', tool: 'chat_manage' };
                // 【6.3 唤醒接线】页面整页刷新（用户重启/更新）会杀掉本页所有挂起的 setTimeout，
                // agentLoop 层看不到 Promise 超时 → 指挥链永久干挂卡死项目进度（v6.2 用户实录）。
                // 对策：wait 派单时登记「活凭证」+ 心跳时间戳；页面加载时发现超龄凭证，
                // 说明对应发起方已随旧页面死亡 → 向发起对话窗补投一条高优先级唤醒消息，让接力者知情。
                try {
                    if (!window.__zfWaitLedger) window.__zfWaitLedger = {};
                    window.__zfWaitLedger['wait_' + Date.now()] = {
                        chatId: String(args.chat_id || ''), ts: Date.now(),
                        callerChatId: String((self.currentChat && self.currentChat.id) || (self.activeChat && self.activeChat.id) || '')
                    };
                    // 清理超 30 分钟的旧凭证，防膨胀
                    var _wlNow = Date.now();
                    Object.keys(window.__zfWaitLedger).forEach(function (_k) {
                        if (_wlNow - window.__zfWaitLedger[_k].ts > 1800000) delete window.__zfWaitLedger[_k];
                    });
                } catch (_wlE) {}
                // 【补丁H】wait 带 backflow:true 时：等目标说完 → 产出自动回流主对话队列（用户免手动粘贴）
                if (args.backflow) {
                    return self._asyncWaitIdle(wChat, {
                        timeoutMs: args.timeout_ms, idleForMs: args.idle_for_ms,
                        requireReply: args.require_reply !== false, checkQueue: args.check_queue
                    }).then(function (w) {
                        if (!w || !w.success) return w;
                        // 【补丁H·修复】外层已等完→alreadyIdle 跳过内部二次等待；显式传主对话定位参数
                        return self.chainAutoBackflow(wChat.id, { excerpt_chars: args.excerpt_chars, alreadyIdle: true, main_chat_id: args.main_chat_id });
                    });
                }
                return self._asyncWaitIdle(wChat, {
                    timeoutMs: args.timeout_ms, idleForMs: args.idle_for_ms,
                    requireReply: args.require_reply, checkQueue: args.check_queue
                });
            }

            if (action === 'backflow') {
                // 【补丁H·独立入口】立即对已说完话的师窗执行产出回流（不再等待）
                return self.chainAutoBackflow(args.chat_id, { excerpt_chars: args.excerpt_chars });
            }

            if (action === 'review') {
                // 【指挥链 G3】给目标对话派 N 个客观审核窗（复用审核员派单内核 _objectiveVerify）
                var rvChat = self.findChat ? self.findChat(args.chat_id) : null;
                if (!rvChat) return { success: false, message: 'review 未找到对话 [' + args.chat_id + ']', tool: 'chat_manage' };
                if (rvChat.isSending) return { success: false, message: '目标对话 [' + rvChat.id + '] 还在回复中：review 前必须先 wait 等它说完', tool: 'chat_manage' };
                if (typeof App._objectiveVerify !== 'function' || typeof App._objectiveVerifySend !== 'function') {
                    return { success: false, message: '当前页面缺少审核员自动派单能力（App._objectiveVerify 不可用），无法执行 review', tool: 'chat_manage' };
                }
                var rvCount = Math.max(1, Math.min(parseInt(args.count) || 2, 5));
                var rvAuto = (args.gather !== false);
                // 【回收凭证必须在建 pair 之前写入】verify-arrow:431 派单时读凭证给 pair 打 autoloop=true
                //   ⚠️ 写入基准必须是 Date.now()（与真源 agent-01-project-memory.js:1174 同源，过去时间戳）。
                //      曾写 Date.now()+180000（未来时间戳）：autoGatherOn()（verify-arrow:106 判 (now-t)<600000）
                //      有效期虽仍成立，但 tryGroupAutoGather 的 1 秒防抖 :908 `if (t - ts < 1000) return;`
                //      对 ts>now 恒为真（负数）→ 凭证污染期内（约3分钟）所有「非 autoloop」配对分组回收
                //      被整体跳过，连与指挥链无关的用户手动派单自动回收也被阻断（跨功能副作用）。
                //      延长有效期不该靠凭证时间戳，autoloop 配对本就由 autoLoopGather 独立接管（不依赖凭证）。
            /* 【2026-11-01 彻底移除自动返回】凭证永不写入 */
            try { window._zfAutoGatherNext = 0; window._zfGatherExpireWarned = false; } catch (e) {}
                // 【批次起点】本次派单的时间下界；review_wait 用 pair._createdAt >= 它 过滤，
                //   排除目标对话上「历史遗留、与本次派单无关」的审核配对（否则误判/空转到超时）
                var _rvBatchStart = Date.now();
                // 【批次凭证】供 review_wait 默认识别"最近一次指挥链派单"（同对话才生效）
                try { window._zfLastReviewBatch = { chatId: String(rvChat.id), ts: _rvBatchStart, count: rvCount }; } catch (eB) {}
                var _pairsBefore = 0;
                // 【复审残余①修正】"派完即走"(wait_for_pairs=false) 的捷径判据必须与派单同源：
                //   原实现用「全局 pair 总数增长」，他对话在本轮 10s 轮询窗口内建箭头会误触发提前结束。
                //   改为只统计 srcId === 本目标对话 的 pair 数（不含批次时间过滤，保持原"有新建即走"语义）。
                try { var _VA0 = (typeof ZFVerifyArrow !== 'undefined' && ZFVerifyArrow.getPairs) ? ZFVerifyArrow : (window.ZFVerifyArrow || null); var _pb0 = _VA0 && _VA0.getPairs ? _VA0.getPairs() : []; for (var _pbI = 0; _pbI < _pb0.length; _pbI++) { if (String(_pb0[_pbI].srcId) === String(rvChat.id)) _pairsBefore++; } } catch (e) {}
                for (var _ri = 0; _ri < rvCount; _ri++) {
                    // 错峰 600ms：防同帧连续建窗被限流/渲染互踩（沿用菜单批量派单节奏）
                    //   ⚠️ setTimeout 第二实参（延时 ms）绝不能省：省了等于全部 0ms 同帧建窗，注释成空话
                    setTimeout((function (c, box, chat, opts) { return function () {
                        try { App._objectiveVerify({ el: chat.el }, chat, opts); } catch (e) {
                            try { if (chat && chat.messages) chat.messages.push({ role: 'assistant', content: '⚠️ 自动派审核失败（' + (e && e.message || e) + '），请改用菜单手动派单' }); } catch (e2) {}
                        }
                    }; })(_ri, App, rvChat, { gather: rvAuto }), _ri * 600);
                }
                var rvWait = args.wait_for_pairs !== false;
                return new Promise(function (resolve) {
                    var _t0 = Date.now(), _hit = 0;
                    var _tk = setInterval(function () {
                        try {
                            var _VAr = (typeof ZFVerifyArrow !== 'undefined' && ZFVerifyArrow.getPairs) ? ZFVerifyArrow : (window.ZFVerifyArrow || null);
                            var ps = _VAr && _VAr.getPairs ? _VAr.getPairs() : [];
                            _hit = 0;
                            var _tgtAll = 0; // 【复审残余①】本目标对话的 pair 总数（不做批次过滤），供"派完即走"捷径同源比对
                            // 【打回②修正】只统计「本批次新建」的 pair（_createdAt >= 批次起点，
                            //   该字段由 verify-arrow:419 建 pair 时必写），排除目标对话上历史遗留的旧审核，
                            //   否则还没真建窗就把旧 pair 计入 _hit → 误报"已建 N 个"
                            for (var i = 0; i < ps.length; i++) {
                                if (String(ps[i].srcId) !== String(rvChat.id)) continue;
                                _tgtAll++;
                                if (!(ps[i]._createdAt > 0 && ps[i]._createdAt < _rvBatchStart)) _hit++;
                            }
                            var done = _hit >= rvCount || (Date.now() - _t0 > 10000);
                            if (!rvWait && _tgtAll > _pairsBefore) done = true;
                            if (!done) return;
                            clearInterval(_tk);
                            resolve({
                                success: _hit >= rvCount,
                                tool: 'chat_manage',
                                message: '目标对话 [' + rvChat.id + '] 审核窗：已建 ' + _hit + '/' + rvCount + ' 个' +
                                    (_hit >= rvCount ? '，回收凭证已挂 ' + rvAuto + '，后续用 review_wait 取结论' : '（部分审核窗可能被闸门拦截：同一对话未审轮数硬顶 2、高分自动收口；也可能页面缺少派单能力——请改用菜单手动派单）'),
                                data: { chat_id: rvChat.id, pairs_created: _hit, pairs_before: _pairsBefore, requested: rvCount, gather: rvAuto, batch_start: _rvBatchStart }
                            });
                        } catch (eT) { clearInterval(_tk); resolve({ success: false, message: 'review 轮询异常: ' + (eT && eT.message || eT), tool: 'chat_manage' }); }
                    }, 400);
                });
            }

            if (action === 'review_wait') {
                // ⚠️【S2 拆分触发点·触发条件债】改动本段（L246~约L330 轮询/批次隔离/DECIDED判定/评分汇总）必须连带执行黑板《调查-i托管三文件代码结构审查-20261116》S2 拆分方案（拆 _reviewSummary 私有方法）。本债已在收口裁决档案登记，代码内锚点即机械提醒——改此段先还债。
                // 【指挥链 G4】轮询审核配对直至出结论（事件方案不可行：zf-autoloop-done 全项目 0 监听者）
                var rwChatId = args.chat_id || '';
                var rwTimeout = Math.min(Math.max(parseInt(args.timeout_ms) || 600000, 5000), 720000);
                return new Promise(function (resolve) {
                    var _t0 = Date.now();
                    // 【6.3 修复·停止窗投票干挂自动拉回场】审核窗被用户停止（_stopped）或页面刷新后，
                    // pending/reviewing 的审核配对永远不会出结论 → review_wait 空等到超时，项目进度卡死
                    // （v6.2 用户实录：delta 监工等审票干挂）。对策：本批配对等待期间定期探活，
                    // 发现审核窗已停/审核窗已不存在时，先催一次（把原任务发回审核窗队列拉它回场出票）。
                    var _urged = false;
                    var _urgeTk = setInterval(function () {
                        try {
                            if (_urged) { clearInterval(_urgeTk); return; }
                            var _VAu = (typeof ZFVerifyArrow !== 'undefined' && ZFVerifyArrow.getPairs) ? ZFVerifyArrow : (window.ZFVerifyArrow || null);
                            var _psu = _VAu && _VAu.getPairs ? _VAu.getPairs() : [];
                            var _bsu = parseInt(args.batch_start);
                            if (isNaN(_bsu)) {
                                _bsu = 0;
                                try { var _lbu = window._zfLastReviewBatch; if (_lbu && String(_lbu.chatId) === String(rwChatId) && _lbu.ts > 0) _bsu = _lbu.ts; } catch (eBU) {}
                            }
                            var _pending = [];
                            for (var iu = 0; iu < _psu.length; iu++) {
                                var pu = _psu[iu];
                                if (String(pu.srcId) !== String(rwChatId)) continue;
                                if (_bsu && pu._createdAt > 0 && pu._createdAt < _bsu) continue;
                                if (!{ passed: 1, revising: 1, modified: 1, suspended: 1, failed: 1 }[pu.status]) _pending.push(pu);
                            }
                            if (!_pending.length) { clearInterval(_urgeTk); return; }
                            // 超过 90 秒仍无结论才开始催（给正常审核留时间）
                            if (Date.now() - _t0 < 90000) return;
                            _urged = true;
                            clearInterval(_urgeTk);
                            // 逐个检查 pending 审核窗：死了/停了的，把审核任务重新发回它的队列拉回场
                            _pending.forEach(function (pu) {
                                var qc = self.findChat ? self.findChat(pu.qcId) : null;
                                var dead = !qc || !document.contains(qc.el);
                                var stopped = qc && qc._stopped && !qc.isSending && !(qc.queue && qc.queue.length);
                                if (!dead && !stopped) return;
                                // 组装催票消息：把原审核要求原样发回（审核窗收到后继续出票）
                                var srcChat = self.findChat ? self.findChat(rwChatId) : null;
                                var lastAsst = '';
                                if (srcChat && srcChat.history) {
                                    for (var hi = srcChat.history.length - 1; hi >= 0; hi--) {
                                        if (srcChat.history[hi].role === 'assistant') { lastAsst = String(srcChat.history[hi].content || '').substring(0, 1500); break; }
                                    }
                                }
                                var urgeMsg = '【审核催票·6.3 自动拉回场】你此前领的审核任务（审核对象 [' + rwChatId + ']）尚未出票，且你的窗口曾被停止/关闭。系统自动把你拉回场。请立即继续完成该审核： objective 已完成内容摘要如下 —— ' + (lastAsst || '（读对话记录）') + ' 请按客观标准给出 pass/fail 结论。';
                                // 优先走 monitor 队列（服务端持久化，页面刷新也不丢）；箭头还在则直接双保险
                                try {
                                    fetch('/api/monitor/send', {
                                        method: 'POST',
                                        headers: { 'Content-Type': 'application/json' },
                                        body: JSON.stringify({ chat_id: String(pu.qcId), message: urgeMsg, key: 'collab_watchdog_' + rwChatId + '_urge_' + Date.now() })
                                    });
                                } catch (eUS) {}
                                if (!dead && qc && !qc.isSending) {
                                    try {
                                        qc._stopped = false; // 撤销停止态，允许继续循环
                                        self.addMsg(qc.el, urgeMsg, 'user', qc.modelId);
                                        qc.history.push({ role: 'user', content: urgeMsg });
                                        self.sendToModel(qc.el, qc);
                                    } catch (eUD) {}
                                }
                                try { Store.addLog('info', rwChatId, 'review-urge', '审核窗 ' + pu.qcId + (dead ? ' 已被关闭' : ' 已被停止') + '，已自动拉回场催票'); } catch (eUL) {}
                            });
                        } catch (eU) { try { clearInterval(_urgeTk); } catch (eU2) {} }
                    }, 30000);
                    var _tk = setInterval(function () {
                        try {
                            var _VA = (typeof ZFVerifyArrow !== 'undefined' && ZFVerifyArrow.getPairs) ? ZFVerifyArrow : (window.ZFVerifyArrow || null);
                            var ps = _VA && _VA.getPairs ? _VA.getPairs() : [];
                            // 【打回②修正·批次隔离】batch_start 优先取调用方显式传入（review 返回的
                            //   data.batch_start），缺省回落 window._zfLastReviewBatch（仅同对话才生效），
                            //   两者都没有才退回旧行为（按 srcId 全量）。避免把历史遗留审核配对误当本次结论。
                            var _bs = parseInt(args.batch_start);
                            if (isNaN(_bs)) {
                                _bs = 0;
                                try {
                                    var _lb = window._zfLastReviewBatch;
                                    if (_lb && String(_lb.chatId) === String(rwChatId) && _lb.ts > 0) _bs = _lb.ts;
                                } catch (eBS) {}
                            }
                            var mine = [], staleCnt = 0;
                            for (var i = 0; i < ps.length; i++) {
                                if (String(ps[i].srcId) !== String(rwChatId)) continue;
                                if (_bs && ps[i]._createdAt > 0 && ps[i]._createdAt < _bs) { staleCnt++; continue; }
                                mine.push(ps[i]);
                            }
                            if (mine.length === 0) {
                                if (Date.now() - _t0 > rwTimeout) {
                                    clearInterval(_tk);
                                    resolve({ success: false, tool: 'chat_manage', message: 'review_wait 超时：目标 [' + rwChatId + '] 在本批次（batch_start=' + (_bs || '未指定') + '）内没有任何审核配对' + (staleCnt ? '；该对话上有 ' + staleCnt + ' 个历史遗留配对已被批次隔离排除——请确认是否漏传 review 返回的 data.batch_start' : '（可能还没 review，或箭头已被回收清理）'), data: { chat_id: rwChatId, batch_start: _bs, stale_pairs_excluded: staleCnt, elapsed_ms: Date.now() - _t0 } });
                                }
                                return;
                            }
                            // 【打回②附加·结论态可提前回报】passed=通过；revising/modified=已出结论但要求返工
                            //   （即本轮不通过）；suspended=护栏挂起；failed=失败 —— 都属"审核已给结论"，
                            //   不该再空等到超时（原逻辑只认 passed/suspended，FAIL 场景必然耗满 720s）。
                            //   仍在等结论的是 pending/reviewing。原终态集合里的 'done' 在 STATUS 枚举中不存在，已删。
                            var DECIDED = { passed: 1, revising: 1, modified: 1, suspended: 1, failed: 1 };
                            var allDone = mine.every(function (p) { return !!DECIDED[p.status]; });
                            if (!allDone) {
                                if (Date.now() - _t0 > rwTimeout) {
                                    clearInterval(_tk);
                                    resolve({ success: false, tool: 'chat_manage', message: 'review_wait 超时（' + rwTimeout + 'ms）：仍有审核未出结论（pending/reviewing）', data: { chat_id: rwChatId, batch_start: _bs, pairs: mine, stale_pairs_excluded: staleCnt, elapsed_ms: Date.now() - _t0 } });
                                }
                                return;
                            }
                            clearInterval(_tk);
                            var hist = [], lastExcerpt = '';
                            // 【批次隔离同源】评分轨迹直接取本批次配对的 scoreHistory（getScoreHistory(srcId)
                            //   返回的是"该源对话第一个匹配 pair"的历史，批次隔离后会误读旧审核分数）
                            for (var hi = 0; hi < mine.length; hi++) {
                                var _sh = mine[hi] && mine[hi].scoreHistory;
                                if (_sh && _sh.length) hist = hist.concat(_sh);
                            }
                            var _qc0 = self.findChat ? self.findChat(mine[0].qcId) : null;
                            if (_qc0) { try { lastExcerpt = self._chainLastAssistant(_qc0, parseInt(args.excerpt_chars) || 300); } catch (eL) {} }
                            var _scores = hist.map(function (h) { return h && h.score; }).filter(function (v) { return typeof v === 'number'; });
                            var _passLine = self._chainPassLine(args.pass_score);
                            var _passedAll = mine.every(function (p) { return p.status === 'passed'; });
                            var _needRework = mine.filter(function (p) { return p.status === 'revising' || p.status === 'modified' || p.status === 'failed'; });
                            resolve({
                                success: _passedAll, tool: 'chat_manage',
                                message: '审核完成：本批次 ' + mine.length + ' 个审核窗' + (_bs ? '（batch_start=' + _bs + (staleCnt ? '，已排除历史遗留 ' + staleCnt + ' 个' : '') + '）' : '') +
                                    '，全部通过=' + _passedAll +
                                    (_scores.length ? '，最低分 ' + Math.min.apply(null, _scores) + '（通过线 ' + _passLine + '）' : '') +
                                    (_needRework.length ? '；⚠️ ' + _needRework.length + ' 个审核要求返工/未通过（revising/modified/failed），已提前回报不再空等' : '') +
                                    (_needRework.length && mine.some(function (p) { return p.autoloop; }) ? '；ℹ️ 本批次存在 autoloop 自驱动闭环（收口→回注→原对话改完→自动复审，见 verify-arrow:1107/696），若走自动重审请再次 review_wait（沿用同一 batch_start）取终局 passed，勿拿到返工态就直接关链' : '') +
                                    (mine.some(function (p) { return p.status === 'suspended'; }) ? '；⚠️ 有审核被护栏挂起（suspended，指纹重复/轮数硬顶），需人工介入' : ''),
                                data: {
                                    chat_id: rwChatId, batch_start: _bs, stale_pairs_excluded: staleCnt,
                                    pairs: mine, score_history: hist, pass_line: _passLine,
                                    min_score: _scores.length ? Math.min.apply(null, _scores) : null,
                                    passed_all: _passedAll, need_rework: _needRework.length,
                                    // 【复审残余②】本批次是否有 autoloop 自驱动闭环在跑：有则返工态非终局，
                                    //   应沿用同一 batch_start 再次 review_wait 等"改完→复审→passed"，勿直接关链
                                    autoloop_active: mine.some(function (p) { return !!p.autoloop && !p._loopDone && p.status !== 'suspended'; }),
                                    last_excerpt: lastExcerpt, elapsed_ms: Date.now() - _t0
                                }
                            });
                        } catch (eT2) { clearInterval(_tk); resolve({ success: false, message: 'review_wait 轮询异常: ' + (eT2 && eT2.message || eT2), tool: 'chat_manage' }); }
                    }, 800);
                });
            }

            if (action === 'close') {
                var targetId = args.chat_id || '';
                if (targetId === 'all') {
                    // 【误关防护·v2】关闭所有对话属高危操作（cb337 事故教训），必须显式 confirm:true
                    if (args.confirm !== true) {
                        return { success: false, tool: 'chat_manage',
                            message: 'close all 现在语义为「全部最小化到标题」（P1 止血：数据一律保留，不删除任何内容）。如确认要全部折叠请显式传 confirm:true；只想折叠自己请用 chat_id:"self"。真删需走 App.confirmRealDelete 通道。' };
                    }
                    // 关闭所有对话
                    var count = self.chatBoxes.length;
                    var toClose = self.chatBoxes.slice(); // 复制数组
                    toClose.forEach(function(c) {
                        self.closeChatBox(c);
                    });
                    return { success: true, message: '已将全部 ' + count + ' 个对话最小化到标题（confirm 放行；数据全部保留未删除）', tool: 'chat_manage' };
                }
                // 关闭指定对话
                // 【指挥链 G5】chat_id='self' = 关闭"发起本条命令的对话自己"（callerId 由 tools-04-execute 透传）
                var isSelf = (targetId === 'self' || targetId === 'current' || targetId === '');
                if (isSelf) {
                    targetId = args._callerId || self.currentChatId || '';
                    if (!targetId) return { success: false, message: 'close self 失败：无法确定发起方对话身份（callerId 为空），请改用具体 chat_id', tool: 'chat_manage' };
                    // 护栏②「仅链最后一步」：关自己必须是整条链的收尾，否则链中途自杀 = 后续步骤没人发。
                    if (args.last_step !== true) {
                        return { success: false, tool: 'chat_manage', chat_id: targetId,
                            message: '已拒绝关闭发起方自己 [' + targetId + ']：close self 必须显式传 last_step:true（确认这是整条指挥链的最后一步、结论已交付完毕）。现在保持存活，可先做 review/review_wait。' };
                    }
                }
                var target = self.chatBoxes.find(function(c) { return c.id === targetId; });
                if (!target) {
                    return { success: false, message: '未找到对话 [' + targetId + ']，可用 list 操作查看所有对话', tool: 'chat_manage' };
                }
                // 护栏③「异常态不关」：正在回复 / 队列非空 / 正在审核中 → 拒绝，不销毁现场
                var _busy = !!target.isSending || (target.queue && target.queue.length);
                var _verifying = false;
                try {
                    var _VAc = (typeof ZFVerifyArrow !== 'undefined' && ZFVerifyArrow.getPairs) ? ZFVerifyArrow : (window.ZFVerifyArrow || null);
                    var _ps = _VAc && _VAc.getPairs ? _VAc.getPairs() : [];
                    _verifying = _ps.some(function (p) { return String(p.srcId) === String(targetId) && p.status !== 'passed' && p.status !== 'done'; });
                } catch (e) {}
                if (_busy || _verifying) {
                    return { success: false, tool: 'chat_manage', chat_id: targetId,
                        message: '已拒绝关闭对话 [' + targetId + ']：' + (_busy ? '仍在回复或队列未清空' : '尚有未出结论的审核配对') + '。请先 wait / review_wait 收尾，避免销毁现场。' };
                }
                // 【误关防护·v2】关闭"别人的窗"须确认：目标是发起方自己之外的窗口、且窗内有真实消息（历史≥2 或画布窗有 DOM 消息）时，
                // 必须显式 confirm:true 才允许关。空窗/无内容窗可直接关（不影响清理测试窗的正常场景）。
                // 背景：cb337 事故——某对话用 chat_manage.close 关掉了用户正在用的他窗，消息被转入归档、画布节点被删。
                if (!isSelf && args.confirm !== true) {
                    var _hasContent = false;
                    try {
                        var _histLen = Array.isArray(target.history) ? target.history.length : 0;
                        var _domMsgs = target.el ? target.el.querySelectorAll('.msg, .message, .chat-msg').length : 0;
                        _hasContent = (_histLen >= 2) || (_domMsgs >= 1);
                    } catch (eC) {}
                    if (_hasContent) {
                        return { success: false, tool: 'chat_manage', chat_id: targetId,
                            message: '已拒绝折叠对话 [' + targetId + ']：这不是发起方自己的窗口（折叠会把窗最小化到标题条，用户可能正在使用）。如果确认要折叠，请显式传 confirm:true；只想折叠自己请用 chat_id:"self" + last_step:true。注意：折叠不删除任何数据，真删需走 App.confirmRealDelete。' };
                    }
                }
                // 护栏①「先 flush 结果」：关窗前强制落盘 + 抓最后一条回复留档（关窗后仍可在记录/历史中查到）
                var _flushed = '', _flushOk = false;
                try { _flushed = self._chainLastAssistant(target, 400); } catch (e) {}
                try {
                    if (typeof Store !== 'undefined' && Store.saveChatBox) Store.saveChatBox(target, true); // flushNow=true：关窗前强制落盘（store.js:343）
                    if (typeof Store !== 'undefined' && Store.save) Store.save();
                    _flushOk = true;
                } catch (e) {
                    return { success: false, tool: 'chat_manage', chat_id: targetId,
                        message: '已拒绝关闭对话 [' + targetId + ']：结果落盘失败（' + (e && e.message || e) + '），不关窗以免丢内容。' };
                }
                self.closeChatBox(target);
                self.updateMinimap();
                return { success: true, tool: 'chat_manage', data: { chat_id: targetId, closed_self: isSelf, flushed_chars: _flushed.length, last_reply_excerpt: _flushed },
                    message: '已折叠对话 [' + targetId + '] 到标题条（数据保留未删除）' + (isSelf ? '（发起方自关，结果已先落盘 ' + _flushed.length + ' 字）' : '') +
                        (_flushed ? '\n【末条回复留档】' + _flushed : '') };
            }

            if (action === 'move') {
                var moveId = args.chat_id || '';
                var moveChat = self.chatBoxes.find(function(c) { return c.id === moveId; });
                if (!moveChat) {
                    return { success: false, message: '未找到对话 [' + moveId + ']', tool: 'chat_manage' };
                }
                var newX = parseInt(args.x);
                var newY = parseInt(args.y);
                if (isNaN(newX) || isNaN(newY)) {
                    return { success: false, message: 'move 操作需要 x 和 y 参数', tool: 'chat_manage' };
                }
                /* 【负坐标修复】原 Math.max(0,..) 会把负坐标压回 0，导致重启后布局挤成一排。
                   改宽松边界：允许负坐标（画布可平移到负区），仅防极端值丢失 */
                var clampX = Math.min(Math.max(newX, -50000), 200000);
                var clampY = Math.min(Math.max(newY, -50000), 200000);
                moveChat.el.style.left = clampX + 'px';
                moveChat.el.style.top = clampY + 'px';
                Store.saveChatBox(moveChat);
                self.updateMinimap();
                return { success: true, message: '已移动对话 [' + moveId + '] 到 (' + newX + ', ' + newY + ')', tool: 'chat_manage' };
            }

            if (action === 'send') {
                var sendId = args.chat_id || '';
                var sendChat = self.chatBoxes.find(function(c) { return c.id === sendId; });
                if (!sendChat) {
                    return { success: false, message: '未找到对话 [' + sendId + ']，可用 list 操作查看所有对话', tool: 'chat_manage' };
                }
                var msg = args.message || '';
                if (!msg.trim()) {
                    return { success: false, message: 'send 操作需要 message 参数', tool: 'chat_manage' };
                }
                if (sendChat.isSending) {
                    return { success: false, message: '对话 [' + sendId + '] 正在发送中，请等待完成后再发送', tool: 'chat_manage' };
                }
                // 发送消息（复用 bindChatBox 中的 send 逻辑）
                self.addMsg(sendChat.el, msg, 'user', sendChat.modelId);
                self.showQueryPin(sendChat.el, msg);
                self.updateChatTitle(sendChat.el, msg);
                sendChat.history.push({ role: 'user', content: msg });
                Store.addLog('info', sendChat.id, 'send', 'chat_manage 发送消息: ' + msg.substring(0, 80));
                self.sendToModel(sendChat.el, sendChat);
                return { success: true, message: '已向对话 [' + sendId + '] 发送消息：' + msg.substring(0, 100), tool: 'chat_manage' };
            }

            if (action === 'pipeline') {
                // 画布流水线：mermaid 文本 -> 真实对话节点 + 流水线连线 + 自动汇流
                if (!window.Pipeline) {
                    return { success: false, message: 'Pipeline 模块未加载', tool: 'chat_manage' };
                }
                var pr = window.Pipeline.deploy(args.mermaid || args.message || '', {
                    name: args.name || '',
                    model_id: args.model_id,
                    prompts: args.prompts || {},
                    finalPrompt: args.final_prompt || ''
                });
                pr.tool = 'chat_manage';
                return pr;
            }

            if (action === 'macro_save') {
                // 保存宏：{action:'macro_save', name, steps:[{use:'chat_manage', args:{...}}, ...], desc}
                // 宏库服务端落盘（private/用户设置/macro_lib.json），localStorage 仅作离线缓存
                var mname = args.name || '';
                if (!mname || !Array.isArray(args.steps) || args.steps.length === 0) {
                    return { success: false, message: 'macro_save 需要 name 和非空 steps 数组', tool: 'chat_manage' };
                }
                if (args.steps.length > 100) return { success: false, message: '宏步骤数超上限(100)', tool: 'chat_manage' };
                var saveRes = self._macroServerSync('POST', { name: mname, desc: args.desc || '', steps: args.steps });
                if (!saveRes || saveRes.ok !== true) {
                    return { success: false, message: '宏保存失败（服务端）: ' + (saveRes && saveRes.error || '网络错误'), tool: 'chat_manage' };
                }
                var lib = self._macroLib(true);
                lib[mname] = { desc: args.desc || '', steps: args.steps, saved_at: Date.now() };
                self._macroSaveCache(lib);
                return { success: true, message: '宏 [' + mname + '] 已保存到服务端宏库（' + args.steps.length + ' 步）', tool: 'chat_manage' };
            }

            if (action === 'macro_list') {
                var lib2 = self._macroLib(true);
                var names = Object.keys(lib2);
                if (names.length === 0) return { success: true, message: '宏库为空', tool: 'chat_manage', data: { macros: [] } };
                var msg2 = '宏库共 ' + names.length + ' 个宏（服务端 private/用户设置/macro_lib.json）：\n';
                names.forEach(function(n) { msg2 += '- ' + n + '：' + (lib2[n].desc || '') + '（' + (lib2[n].steps || []).length + ' 步）\n'; });
                return { success: true, message: msg2, tool: 'chat_manage', data: { macros: names } };
            }

            if (action === 'macro_delete') {
                var delRes = self._macroServerSync('POST', { name: args.name, action: 'delete' });
                if (!delRes || delRes.ok !== true) {
                    return { success: false, message: '宏删除失败（服务端）: ' + (delRes && delRes.error || '网络错误'), tool: 'chat_manage' };
                }
                var lib3 = self._macroLib(true);
                delete lib3[args.name];
                self._macroSaveCache(lib3);
                return { success: true, message: '宏 [' + args.name + '] 已删除', tool: 'chat_manage' };
            }

            if (action === 'macro_run') {
                // 运行宏：{action:'macro_run', name, params:{key:val}, dry_run?:bool}
                // 护栏：含 close/delete 的步骤需步骤 args.confirm===true 才执行；步骤支持 wait:true+timeout_ms 等待目标对话空闲；dry_run 预演不执行
                var lib4 = self._macroLib(true);
                var mac = lib4[args.name];
                if (!mac) return { success: false, message: '宏 [' + args.name + '] 不存在，可用 macro_list 查看', tool: 'chat_manage' };
                var params = args.params || {};
                var results = [];
                var steps = JSON.parse(JSON.stringify(mac.steps));
                var dry = args.dry_run === true;
                if (dry) results.push({ step: 0, use: 'dry_run', ok: true, message: '预演模式：不实际执行' });
                for (var si = 0; si < steps.length; si++) {
                    var st = steps[si];
                    var raw = JSON.stringify(st.args || {});
                    Object.keys(params).forEach(function(k) {
                        raw = raw.split('${' + k + '}').join(String(params[k]));
                    });
                    var stArgs = JSON.parse(raw);
                    // 护栏1：危险操作（close/delete）需显式 confirm
                    var danger = (stArgs.action === 'close' || stArgs.action === 'delete' || stArgs.action === 'macro_delete');
                    if (danger && stArgs.confirm !== true) {
                        return { success: false, message: '宏 [' + args.name + '] 第 ' + (si+1) + ' 步是危险操作（' + stArgs.action + '）但未带 confirm:true，已中止。如确认执行，请在该步骤 args 中加 confirm:true', tool: 'chat_manage', data: { results: results } };
                    }
                    if (dry) {
                        results.push({ step: si + 1, use: st.use, ok: true, message: '[预演] ' + JSON.stringify(stArgs).substring(0, 120) });
                        continue;
                    }
                    var r;
                    try {
                        if (st.use === 'chat_manage') { r = self.chatManage(stArgs); }
                        else if (window.Tools && typeof window.Tools.execute === 'function') { r = window.Tools.execute(st.use, stArgs); }
                        else { r = { success: false, message: '未知步骤工具: ' + st.use }; }
                    } catch (e) { r = { success: false, message: '步骤' + (si+1) + '异常: ' + e.message }; }
                    results.push({ step: si + 1, use: st.use, ok: r && r.success !== false, message: ((r && r.message) || '').substring(0, 120) });
                    if (!r || r.success === false) {
                        return { success: false, message: '宏 [' + args.name + '] 在第 ' + (si+1) + ' 步中止：' + (r && r.message) + '（重跑可能重复建对话，必要时先 chat_manage list 核对）', tool: 'chat_manage', data: { results: results } };
                    }
                    // 护栏2：wait 语义——等待目标对话空闲（流水线编排核心）
                    if (st.wait && stArgs.action === 'send' && r.data && r.data.box_id) {
                        var w = self._macroWaitIdle(r.data.box_id, st.timeout_ms || 300000);
                        results.push({ step: si + 1, use: 'wait', ok: w.ok, message: w.message });
                        if (!w.ok) {
                            return { success: false, message: '宏 [' + args.name + '] 等待第 ' + (si+1) + ' 步完成时超时/失败：' + w.message, tool: 'chat_manage', data: { results: results } };
                        }
                    }
                }
                return { success: true, message: '宏 [' + args.name + ']' + (dry ? ' 预演完成' : ' 执行完成') + '（' + steps.length + ' 步）', tool: 'chat_manage', data: { results: results } };
            }

            if (action === 'register_tool') {
                // 三期自举：受控造工具。{action:'register_tool', name, desc, params, code, dry_run?}
                // 工具保存为 data/user_tools/<name>.js，状态 pending，需审核 approve 后才可执行
                var tname = (args.name || '').trim();
                if (!/^[A-Za-z_][A-Za-z0-9_-]{0,48}$/.test(tname)) {
                    return { success: false, message: '工具名不合法：字母/数字/下划线/连字符，字母开头，≤49字符', tool: 'chat_manage' };
                }
                var tcode = String(args.code || '');
                if (!tcode.trim()) return { success: false, message: 'register_tool 需要非空 code（JS 函数体，可用变量 args/ctx）', tool: 'chat_manage' };
                if (tcode.length > 128 * 1024) return { success: false, message: '代码超上限 128KB', tool: 'chat_manage' };
                // dry_run：本地沙箱试运行一次（不落盘、不持久化），验证代码能跑通
                if (args.dry_run === true) {
                    try {
                        // 【已审计】new Function：自定义工具沙箱试运行，code 来自 register_tool 且落盘后需 approve 审核闸门才可执行，受控
                        var fn0 = new Function('args', 'ctx', '"use strict";\n' + tcode);
                        var out0 = fn0(args.test_args || {}, { sandbox: true });
                        return { success: true, message: '沙箱试运行通过，返回: ' + String(JSON.stringify(out0)).substring(0, 200), tool: 'chat_manage', data: { result: out0 } };
                    } catch (e0) {
                        return { success: false, message: '沙箱试运行失败: ' + e0.message, tool: 'chat_manage' };
                    }
                }
                var rtRes = self._userToolsSync('POST', { action: 'save', name: tname, desc: args.desc || '', params: args.params || {}, code: tcode });
                if (!rtRes || rtRes.ok !== true) {
                    return { success: false, message: '工具注册失败: ' + (rtRes && rtRes.error || '网络错误'), tool: 'chat_manage' };
                }
                self._userToolCache = null; // 失效缓存
                return { success: true, message: '工具 [' + tname + '] 已注册（状态 pending）。需审核 approve（action=approve_tool, approved:true）后才可执行', tool: 'chat_manage' };
            }

            if (action === 'approve_tool' || action === 'disable_tool') {
                // 【P0#6 安全整改 2026-12-04】审核闸门改 fail-closed：args.approved 由模型自传不可信（审计报告区域①#6），
                // 升级为必须经 window.confirm 人工同步确认——模型无法替用户点弹窗；无头环境/自动化里 confirm
                // 不可用或被拒时一律拒绝（fail-closed）。disable 不涉危险放行，维持参数校验即可。
                if (action === 'approve_tool') {
                    if (args.approved !== true) {
                        return { success: false, message: 'approve_tool 需显式 approved:true（审核闸门第一步：确认已人工/审核师复核代码）', tool: 'chat_manage' };
                    }
                    var tName = args.name || '';
                    var tInfo = (self._userToolsLoad(true) || {})[tName] || null;
                    if (!tInfo || !tInfo.code) {
                        return { success: false, message: '未找到待审工具 [' + tName + ']（不存在或代码为空）', tool: 'chat_manage' };
                    }
                    if (tInfo.status === 'enabled') {
                        return { success: true, message: '工具 [' + tName + '] 已是启用状态，无需重复审批', tool: 'chat_manage' };
                    }
                    // 幂等人机确认：同一工具同一代码摘要 10 分钟内已人工确认过则不再弹窗
                    var codeDigest = String(tInfo.code.length) + ':' + (function (s) { var h = 0; for (var i = 0; i < s.length; i++) { h = ((h << 5) - h + s.charCodeAt(i)) | 0; } return String(h); })(String(tInfo.code));
                    var apKey = 'zf3d_utl_appr_' + tName;
                    var apMemo = null;
                    try { apMemo = JSON.parse(localStorage.getItem(apKey) || 'null'); } catch (e0a) { apMemo = null; }
                    var memoValid = !!(apMemo && apMemo.digest === codeDigest && (Date.now() - apMemo.ts) < 10 * 60 * 1000);
                    if (memoValid) {
                        // 同代码 10 分钟内已确认过：幂等放行，不重复打扰（同步路径）
                        try { localStorage.setItem(apKey, JSON.stringify({ digest: codeDigest, ts: Date.now() })); } catch (e0c) {}
                    } else {
                        // 【自有弹窗统一 2026-12-07】window.confirm → 站内 _dlgConfirm（异步）。
                        // 同步语义保持：chatManage 立即同步返回 pending_approval 结果（AI 工具调用/宏执行不被挂起）；
                        // 用户在站内弹窗点「批准」后才真正完成审批（fail-closed 不变：模型无法自传 approved 绕过，
                        // 弹窗点击即人工批准本身；无头环境弹窗无法交互 → 审批永不完成，等效拒绝）。
                        var prev = String(tInfo.code || '');
                        var showCode = prev.length > 600 ? prev.substring(0, 600) + '\n…（已截断，共 ' + prev.length + ' 字符）' : prev;
                        var gateMsg = '【人工审核闸门】是否启用自定义工具 [' + tName + ']？\n\n'
                            + '该工具代码将由 AI 在页面同源执行（可读全部对话缓存），请确认你已人工复核以下代码：\n\n'
                            + showCode + '\n\n【批准=人工确认启用】【取消/关闭=拒绝】';
                        var dlg = (typeof _dlgConfirm === 'function')
                            ? _dlgConfirm(gateMsg)
                            : (typeof ConfirmDialog !== 'undefined'
                                ? ConfirmDialog.confirm({ title: '人工审核闸门', message: gateMsg, danger: true, okText: '批准', cancelText: '拒绝' })
                                : null);
                        if (dlg && typeof dlg.then === 'function') {
                            dlg.then(function (ok) {
                                if (!ok) return; // 用户拒绝/关闭：不审批（fail-closed）
                                try { localStorage.setItem(apKey, JSON.stringify({ digest: codeDigest, ts: Date.now() })); } catch (e1) {}
                                var apRes2 = self._userToolsSync('POST', { action: 'approve', name: args.name, approved: true });
                                self._userToolCache = null;
                                if (typeof showToast === 'function') {
                                    showToast(apRes2 && apRes2.ok === true
                                        ? '工具 [' + tName + '] 已批准启用'
                                        : '工具 [' + tName + '] 审批失败: ' + (apRes2 && apRes2.error || '网络错误'), apRes2 && apRes2.ok === true ? 'ok' : 'err');
                                }
                            });
                        }
                        return { success: false, pending_approval: true, message: '工具 [' + tName + '] 待人工审批：已弹出站内审核框（【批准】=启用，【取消/关闭】=拒绝）。本次调用先返回，用户在弹窗中批准后自动完成审批；同代码 10 分钟内幂等免重复弹窗。approve 不能由模型自传 approved:true 绕过弹窗。', tool: 'chat_manage' };
                    }
                }
                var apRes = self._userToolsSync('POST', { action: action === 'approve_tool' ? 'approve' : 'disable', name: args.name, approved: args.approved });
                if (!apRes || apRes.ok !== true) {
                    return { success: false, message: (action === 'approve_tool' ? '启用' : '禁用') + '失败: ' + (apRes && apRes.error || '网络错误'), tool: 'chat_manage' };
                }
                self._userToolCache = null;
                return { success: true, message: '工具 [' + args.name + '] 已' + (action === 'approve_tool' ? '启用' : '禁用'), tool: 'chat_manage' };
            }

            if (action === 'unregister_tool') {
                // 文件级回滚：直接删 js + 元数据
                var urRes = self._userToolsSync('POST', { action: 'delete', name: args.name });
                if (!urRes || urRes.ok !== true) {
                    return { success: false, message: '删除失败: ' + (urRes && urRes.error || '网络错误'), tool: 'chat_manage' };
                }
                if (self._userToolFns) delete self._userToolFns[args.name];
                self._userToolCache = null;
                return { success: true, message: '工具 [' + args.name + '] 已删除（回滚完成）', tool: 'chat_manage' };
            }

            if (action === 'list_tools') {
                var lt = self._userToolsLoad(true);
                var en = [], pend = [];
                Object.keys(lt).forEach(function(n) {
                    (lt[n].status === 'enabled' ? en : pend).push(n + '（' + lt[n].status + '）: ' + (lt[n].desc || ''));
                });
                var msg3 = '用户自定义工具：已启用 ' + en.length + ' 个，待审/禁用 ' + pend.length + ' 个\n' + en.concat(pend).join('\n');
                if (!en.length && !pend.length) msg3 = '用户自定义工具库为空（可用 register_tool 注册）';
                return { success: true, message: msg3, tool: 'chat_manage', data: { tools: lt } };
            }

            if (action === 'call_tool') {
                // 调用已启用的自定义工具（隔离：单次调用 try/catch，失败不影响主系统）
                var fn = self._userToolGet(args.name);
                if (!fn) {
                    return { success: false, message: '自定义工具 [' + args.name + '] 不可用（不存在/未启用/代码有误）', tool: 'chat_manage' };
                }
                try {
                    var out = fn(args.args || {}, { chatId: '' });
                    return { success: true, message: '工具 [' + args.name + '] 返回: ' + String(JSON.stringify(out)).substring(0, 500), tool: 'chat_manage', data: { result: out } };
                } catch (e1) {
                    return { success: false, message: '工具 [' + args.name + '] 执行异常: ' + e1.message, tool: 'chat_manage' };
                }
            }

            if (action === 'arrange') {
                // 如果画布上没有对话框，但数据库中有，先恢复
                if ((!self.chatBoxes || self.chatBoxes.length === 0) && typeof Store !== 'undefined' && Store.data && Store.data.chatBoxes && Store.data.chatBoxes.length > 0) {
                    self.restoreSession();
                }

                // 按状态排列所有对话框（发送中→空闲，水平一字排开）
                var boxes = self.chatBoxes;
                if (!boxes || boxes.length === 0) {
                    return { success: true, message: '没有可排列的对话框', tool: 'chat_manage', data: { count: 0 } };
                }

                // 优先使用已有的 arrangeChatBoxes 方法（支持换行等高级功能）
                if (typeof self.arrangeChatBoxes === 'function') {
                    self.arrangeChatBoxes();
                } else {
                    // 后备：内联排列逻辑
                    var sorted = boxes.slice().sort(function(a, b) {
                        if (a.isSending && !b.isSending) return -1;
                        if (!a.isSending && b.isSending) return 1;
                        return (a.createdAt || 0) - (b.createdAt || 0);
                    });
                    var boxWidth = 370, gap = 20, startX = 20, startY = 20;
                    var view = self.canvasGetView ? self.canvasGetView() : { x: 0, y: 0 };
                    sorted.forEach(function(chat, i) {
                        if (!chat.el) return;
                        chat.el.style.left = (startX + i * (boxWidth + gap) - view.x) + 'px';
                        chat.el.style.top = (startY - view.y) + 'px';
                        if (typeof Store !== 'undefined' && Store.saveChatBox) Store.saveChatBox(chat);
                    });
                    if (self._minimapDraw) self._minimapDraw();
                }

                var count = self.chatBoxes.length;
                var sendingCount = self.chatBoxes.filter(function(c) { return c.isSending; }).length;
                var msg = '已按状态排列 ' + count + ' 个对话框';
                if (sendingCount > 0) {
                    msg += '（发送中 ' + sendingCount + ' 个排在前）';
                }
                return { success: true, message: msg, tool: 'chat_manage', data: { count: count, sending: sendingCount } };
            }

            return { success: false, message: '未知操作: ' + action + '，支持: create, close, move, send, list, arrange, pipeline, wait, review, review_wait, macro_save, macro_list, macro_run, macro_delete, register_tool, approve_tool, disable_tool, unregister_tool, list_tools, call_tool', tool: 'chat_manage' };
        },

        // ===== 宏库存取（服务端 private/用户设置/macro_lib.json 为准，localStorage 仅离线缓存） =====
        _macroServerSync: function(method, body) {
            // 同步调用 /api/macro-lib；返回 {ok, macros?/error?}
            try {
                var xhr = new XMLHttpRequest();
                xhr.open(method, '/api/macro-lib', false); // 同步：宏指令在工具调用链里需即时结果
                if (method === 'POST') xhr.setRequestHeader('Content-Type', 'application/json');
                xhr.send(method === 'POST' ? JSON.stringify(body) : null);
                if (xhr.status === 200) return JSON.parse(xhr.responseText);
                return { ok: false, error: 'HTTP ' + xhr.status };
            } catch (e) { return { ok: false, error: e.message }; }
        },
        _macroSrvFailAt: 0, // 服务端最近一次同步失败时间戳（退避：30s 内不再重复同步请求，防阻塞刷屏）
        _macroLib: function(fromServer) {
            var self = this;
            if (fromServer) {
                if (Date.now() - (self._macroSrvFailAt || 0) > 30000) {
                    var res = self._macroServerSync('GET');
                    if (res && res.ok && res.macros) {
                        self._macroSrvFailAt = 0;
                        self._macroSaveCache(res.macros);
                        return res.macros;
                    }
                    self._macroSrvFailAt = Date.now(); // 服务端不可达：30s 内降级本地缓存，不再反复同步阻塞
                }
                // 退避期内直接用本地缓存
            }
            return self._macroReadCache();
        },
        _macroReadCache: function() {
            try { return JSON.parse(localStorage.getItem('zf3d_macro_lib') || '{}'); } catch (e) { return {}; }
        },
        _macroSaveCache: function(lib) {
            try { localStorage.setItem('zf3d_macro_lib', JSON.stringify(lib)); } catch (e) {}
        },

        // ===== 用户自定义工具库（三期自举 register_tool）：服务端 data/user_tools/ 为准 =====
        _userToolsSync: function(method, body) {
            try {
                var xhr = new XMLHttpRequest();
                xhr.open(method, '/api/user-tools', false);
                if (method === 'POST') xhr.setRequestHeader('Content-Type', 'application/json');
                xhr.send(method === 'POST' ? JSON.stringify(body) : null);
                if (xhr.status === 200) return JSON.parse(xhr.responseText);
                try { return JSON.parse(xhr.responseText); } catch (e2) {}
                return { ok: false, error: 'HTTP ' + xhr.status };
            } catch (e) { return { ok: false, error: e.message }; }
        },
        _userToolsLoad: function(fromServer) {
            var self = this;
            if (fromServer) {
                if (Date.now() - (self._userToolsFailAt || 0) > 30000) {
                    var res = self._userToolsSync('GET');
                    if (res && res.ok && res.tools) {
                        self._userToolsFailAt = 0;
                        try { localStorage.setItem('zf3d_user_tools', JSON.stringify(res.tools)); } catch (e2) {}
                        return res.tools;
                    }
                    self._userToolsFailAt = Date.now(); // 退避：30s 内不再同步阻塞
                }
            }
            try { return JSON.parse(localStorage.getItem('zf3d_user_tools') || '{}'); } catch (e) { return {}; }
        },
        _userToolFns: null, // 已编译函数缓存 {name: fn}；仅含 status=enabled 的工具
        _userToolGet: function(name) {
            var self = this;
            // 编译缓存命中直接返回
            if (self._userToolFns && self._userToolFns[name]) return self._userToolFns[name];
            var tools = self._userToolsLoad(true);
            var info = tools[name];
            if (!info || info.status !== 'enabled' || !info.code) return null;
            try {
                // 【已审计】new Function：编译用户自定义工具，仅 status=enabled（经审核闸门）的工具代码，受控
                var fn = new Function('args', 'ctx', '"use strict";\n' + info.code);
                self._userToolFns = self._userToolFns || {};
                self._userToolFns[name] = fn;
                return fn;
            } catch (e) {
                return null; // 代码有误：静默不可用，不拖垮主系统
            }
        },

        // wait 语义：轮询目标对话直到空闲（isSending=false）或超时
        _macroWaitIdle: function(boxId, timeoutMs) {
            var self = this;
            var deadline = Date.now() + (timeoutMs || 300000);
            var box = null;
            while (Date.now() < deadline) {
                box = (self.chatBoxes || []).filter(function(c) { return c.id === boxId || c.boxId === boxId; })[0];
                if (!box) return { ok: false, message: '目标对话 ' + boxId + ' 已不存在' };
                if (!box.isSending) return { ok: true, message: '对话 ' + boxId + ' 已完成' };
                // 同步休眠 500ms（工具调用链为同步语境）
                var t = Date.now() + 500; while (Date.now() < t) {}
            }
            return { ok: false, message: '等待对话 ' + boxId + ' 超时（' + (timeoutMs || 300000) + 'ms）' };
        },

        // ===== 【跨对话指挥链 G1/G3/G4 helper】 =====
        // 按 id 找对话（id 或 boxId 兼容）。此前 App 上没有 findChat，指挥链各分支需要，补此通用方法。
        //   ⚠️ 命名核对：全局 grep 'App.findChat' 原为 0 处使用，新增此名不与既有代码冲突。
        findChat: function(id) {
            if (id === undefined || id === null || id === '') return null;
            var arr = this.chatBoxes || [];
            for (var i = 0; i < arr.length; i++) {
                if (String(arr[i].id) === String(id) || String(arr[i].boxId) === String(id)) return arr[i];
            }
            return null;
        },
        // 通过线真源：window.ZF_PASS_LINE（缺省 60，见 chatbox-verify-arrow.js:50-52）；pass_score 仅作显式覆盖
        _chainPassLine: function(v) {
            var n = parseInt(v);
            if (!isNaN(n)) return n;
            try { if (typeof window.ZF_PASS_LINE === 'number') return window.ZF_PASS_LINE; } catch (e) {}
            return 60;
        },
        // 【补丁H 20261116·产出自动回流技术层】师窗产出沿父子关系自动回注主对话，用户不再手动粘贴。
        //   流程：_chainAutoBackflow(srcChatId, opts) → 轮询 srcChat 等待 assistant 回复（复用 _asyncWaitIdle）
        //   → 取末条 assistant 正文（_chainLastAssistant）→ 以「（师窗产出·自动回流）」前缀入队主对话 queue
        //   （与人工 send 同通道，由既有队列泵自然拾取触发主对话 AI；带 _backflow 标记防重入）。
        //   opts: { excerpt_chars: 默认 4000；idle_for_ms: 默认 1500；timeout_ms: 默认 600000 }
        chainAutoBackflow: function (srcChatId, opts) {
            opts = opts || {};
            var self = this;
            var src = self.findChat(srcChatId);
            if (!src) return Promise.resolve({ success: false, message: '回流失败：未找到源对话 [' + srcChatId + ']', tool: 'chat_manage' });
            // 防重入：同一源对话已有回流在跑则拒绝
            if (self._backflowRunning && self._backflowRunning[srcChatId]) {
                return Promise.resolve({ success: false, message: '回流失败：源对话 [' + srcChatId + '] 已有回流任务进行中', tool: 'chat_manage' });
            }
            self._backflowRunning = self._backflowRunning || {};
            self._backflowRunning[srcChatId] = true;
            // 【补丁H·修复1】主对话定位：显式指定 > 父子连线（_parent/parent_id）> chatBoxes[0] 兜底
            //   旧实现硬编码 chatBoxes[0]，多窗场景会回流错目标；现优先沿父子关系找发起方。
            var mainChat = null;
            var mainId = opts.main_chat_id || (opts.mainChatId);
            if (mainId) mainChat = self.findChat(mainId);
            if (!mainChat && src) {
                var parentId = src._parent || src.parent_id || src.parentChatId || null;
                if (parentId) mainChat = self.findChat(parentId);
            }
            if (!mainChat && self.chatBoxes && self.chatBoxes.length) {
                for (var bi = 0; bi < self.chatBoxes.length; bi++) {
                    var cand = self.findChat(self.chatBoxes[bi].id);
                    if (cand && cand.id !== src.id) { mainChat = cand; break; }
                }
            }
            if (!mainChat) {
                delete self._backflowRunning[srcChatId];
                return Promise.resolve({ success: false, message: '回流失败：未找到主对话（无指定/父子连线/候选）', tool: 'chat_manage' });
            }
            // 【补丁H·修复2】alreadyIdle：wait backflow 路径外层已 _asyncWaitIdle 等完，跳过内部二次等待（旧实现等两轮）
            if (opts.alreadyIdle) {
                return Promise.resolve({ success: true }).then(function () { return finishBackflow(); });
            }
            return self._asyncWaitIdle(src, {
                timeoutMs: opts.timeout_ms || 600000,
                idleForMs: opts.idle_for_ms || 1500,
                requireReply: true,
                excerptChars: 200
            }).then(function (w) {
                if (!w || !w.success) {
                    delete self._backflowRunning[srcChatId];
                    return { success: false, message: '回流失败：等待源对话产出' + (w && w.message || '超时'), tool: 'chat_manage', data: w && w.data || null };
                }
                return finishBackflow();
            });

            function finishBackflow() {
                var full = self._chainLastAssistantFull ? self._chainLastAssistantFull(src, opts.excerpt_chars || 4000) : self._chainLastAssistant(src, opts.excerpt_chars || 4000);
                if (!full || !full.trim()) {
                    delete self._backflowRunning[srcChatId];
                    return { success: false, message: '回流失败：源对话末条回复为空', tool: 'chat_manage' };
                }
                var payload = '（师窗产出·自动回流｜来自 [' + src.id + '] ' + (src.title || '').slice(0, 40) + '）\n' + full;
                // 入队主对话（与人工 send 同通道；带 _backflow 标记便于识别与去重）
                if (!mainChat.queue) mainChat.queue = [];
                var dup = mainChat.queue.some(function (q) { return q && q._backflow && q.content === payload; });
                if (dup) {
                    delete self._backflowRunning[srcChatId];
                    return { success: false, message: '回流拦截：相同内容已在主对话队列中（防重复入队）', tool: 'chat_manage' };
                }
                mainChat.queue.push({ role: 'user', content: payload, _backflow: true, _from: src.id, ts: Date.now() });
                try { if (typeof Store !== 'undefined' && Store.addLog) Store.addLog('info', mainChat.id, 'backflow', '补丁H：师窗 [' + src.id + '] 产出已自动回流主对话队列（' + full.length + ' 字）'); } catch (eL) {}
                delete self._backflowRunning[srcChatId];
                return { success: true, tool: 'chat_manage', message: '师窗 [' + src.id + '] 产出已自动回流主对话 [' + mainChat.id + '] 队列（' + full.length + ' 字，主对话队列泵将自动拾取）', data: { src_chat_id: src.id, main_chat_id: mainChat.id, chars: full.length } };
            };
        },
        // 取对话最后一条 assistant 回复正文（截断，供跨对话结果摘要）
        _chainLastAssistant: function(c, maxChars) {
            if (!c || !c.messages) return '';
            for (var i = c.messages.length - 1; i >= 0; i--) {
                var m = c.messages[i];
                if (m && m.role === 'assistant') {
                    var t = typeof m.content === 'string' ? m.content : ((m.content && m.content.text) || '');
                    if (t) return t.length > maxChars ? t.slice(0, maxChars) + '…' : t;
                }
            }
            return '';
        },
        // 【异步等待·指挥链命门】Promise + setTimeout 轮询，绝不冻结页面。
        //   ⚠️ 严禁复用 _macroWaitIdle 的 `while(Date.now()<t){}` 同步自旋——那会卡死整页。
        //   ⚠️ 内部超时上限 12min：低于工具层 15min 硬超时（agent-02-loop-core.js _TOOL_TIMEOUT_MS），
        //      否则 wait 会被硬杀成「工具超时」错误，拿不到结构化结论。
        _asyncWaitIdle: function(chat, opts) {
            opts = opts || {};
            var self = this;
            var timeoutMs = Math.min(Math.max(parseInt(opts.timeoutMs) || 300000, 1000), 720000);
            var idleForMs = Math.max(parseInt(opts.idleForMs) || 1200, 200);
            var requireReply = !!opts.requireReply;
            var checkQueue = opts.checkQueue !== false;
            var lastCount = chat && chat.messages ? chat.messages.length : 0;
            var idleSince = 0;
            // 【6.3 修复】打断/等待期插话不再靠登记表（v1 半成品孤儿 _interruptedInterjections 已移除）：
            //   ① wait 挂起期间 → 协作守望轮询未回应插话代投进目标窗队列（_guardInject，见轮询内 relay 块）；
            //   ② 超时回报 → 从队列 live 状态 + 代投账本计算 interrupted/relayed_injects（接力者知情）。
            return new Promise(function (resolve) {
                var t0 = Date.now();
                var tk = setInterval(function () {
                    try {
                        // 每轮重新 find：防僵尸对象（对话可能在等待期间被重建/关闭）
                        var c = self.findChat ? self.findChat(chat.id) : chat;
                        if (!c) { clearInterval(tk); resolve({ success: false, message: '目标对话 [' + chat.id + '] 在等待期间已被关闭', tool: 'chat_manage' }); return; }
                        // 【6.3 修复】等待期间用户向目标对话手动插话（直接发消息进队列）→ 立即视为「有事发生」，
                        // 清空空闲计时，等插话处理完再重新计空闲；插话以系统消息入历史，必然进入下轮上下文
                        if (checkQueue && c.queue && c.queue.length) { idleSince = 0; }
                        var busy = !!c.isSending;
                        if (checkQueue && c.queue && c.queue.length) busy = true;
                        // 【6.3 插话透传·协作守望】wait 挂起期间轮询该窗未回应协作插话 → 代投进目标窗队列
                        // （打 _guardInject 标记：流式中→回合尾队列泵取件；已停→停窗放行守卫；空闲→队列泵直发），
                        // 保证插话必入下一轮上下文，不再依赖「轮间 hear 旁听被机械循环无视」。5s 节流、失败静默。
                        try {
                            var _RTK = window._zfWaitRelayTick = window._zfWaitRelayTick || {};
                            if (Date.now() - (_RTK[chat.id] || 0) > 5000) {
                                _RTK[chat.id] = Date.now();
                                var _team = chat._collabTeam, _code = chat._collabCodename;
                                if (_team && _code) {
                                    (function (_tm, _cd) {
                                        fetch('/api/tools/collab', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                            body: JSON.stringify({ action: 'status', team: _tm, codename: _cd }) })
                                            .then(function (r) { return r.json(); })
                                            .then(function (j) {
                                                try {
                                                    if (!j || !j.ok) return;
                                                    var mine = (j.injects || []).filter(function (e2) { return e2.to === _cd && !e2.answered; });
                                                    if (!mine.length) return;
                                                    var _RS = window._zfWaitRelaySeen = window._zfWaitRelaySeen || {};
                                                    var _rs = _RS[chat.id] = _RS[chat.id] || {};
                                                    var fresh = mine.filter(function (e2) { return !_rs[e2.id]; });
                                                    if (!fresh.length) return;
                                                    if (!c.queue) c.queue = [];
                                                    for (var fi = 0; fi < fresh.length; fi++) {
                                                        var e2 = fresh[fi];
                                                        _rs[e2.id] = 1;
                                                        try { c._injSeen = c._injSeen || {}; c._injSeen[e2.id] = 1; } catch (eS1) {}
                                                        try { if (chat !== c) { chat._injSeen = chat._injSeen || {}; chat._injSeen[e2.id] = 1; } } catch (eS2) {}
                                                        c.queue.push({ id: 'q' + Date.now() + '_' + fi, text: '【定向插话·' + e2.from + '·协作守望代投】' + e2.text + '\n（务必先调 collab(action=ack, ref=' + e2.id + ', text=收到+要点复诵) 回应，再继续原任务）', _guardInject: true });
                                                    }
                                                    try {
                                                        if (typeof App !== 'undefined' && App.renderQueue) {
                                                            /* DOM 约定（app-focus-mode.js 实证）：box.className='chatbox'，box.id=会话id 本身 */
                                                            var _bxs = document.querySelectorAll('.chatbox');
                                                            for (var bi = 0; bi < _bxs.length; bi++) {
                                                                if (_bxs[bi].id === c.id) { App.renderQueue(_bxs[bi], c); break; }
                                                            }
                                                        }
                                                    } catch (eR2) {}
                                                    try { Store.addLog('info', c.id, 'wait-relay', 'wait 挂起期协作插话代投 ' + fresh.length + ' 条（_guardInject 直入下轮上下文）'); } catch (eL2) {}
                                                } catch (eJ) {}
                                            })
                                            .catch(function () {});
                                    })(_team, _code);
                                }
                            }
                        } catch (eRelay) {}
                        if (busy) { idleSince = 0; }
                        else if (!idleSince) { idleSince = Date.now(); }
                        var idleOk = idleSince && (Date.now() - idleSince >= idleForMs);
                        var replyOk = true;
                        if (requireReply) {
                            var hist = c.messages || [];
                            var last = hist.length ? hist[hist.length - 1] : null;
                            replyOk = hist.length > lastCount && !!last && last.role === 'assistant';
                        }
                        if (idleOk && replyOk) {
                            clearInterval(tk);
                            resolve({ success: true, tool: 'chat_manage', message: '对话 [' + c.id + '] 已空闲（等待 ' + (Date.now() - t0) + 'ms）', data: { chat_id: c.id, idle_ms: Date.now() - t0, waited_ms: Date.now() - t0, last_reply_excerpt: self._chainLastAssistant(c, opts.excerptChars || 200) } });
                            return;
                        }
                        if (Date.now() - t0 > timeoutMs) {
                            clearInterval(tk);
                            resolve({ success: false, tool: 'chat_manage', message: '等待对话 [' + chat.id + '] 超时（' + timeoutMs + 'ms）：仍在回复中', data: { chat_id: chat.id, waited_ms: Date.now() - t0, timeout: true, isSending: !!c.isSending, interrupted: !!(c.queue && c.queue.length), relayed_injects: (c.queue || []).filter(function (q) { return q && q._guardInject; }).length } });
                        }
                    } catch (e) {
                        clearInterval(tk);
                        resolve({ success: false, message: '异步等待异常: ' + (e && e.message || e), tool: 'chat_manage' });
                    }
                }, 400);
            });
        },
        updateMinimap: function() {
            // 占位 - 实际函数在 setupMinimap 中动态设置
            if (this._mmRaf) return;
            var self = this;
            this._mmRaf = requestAnimationFrame(function() {
                self._mmRaf = 0;
                if (self._minimapDraw) self._minimapDraw();
            });
        },
});
