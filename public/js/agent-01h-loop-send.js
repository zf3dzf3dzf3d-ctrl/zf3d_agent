/* ===== 自 agent-01-project-memory.js 巨石拆分（2026-12-02，步骤4 前端巨石治理）=====
 * 本件区间：原 L3289-3962 ｜ 功能域：循环发送核心 triggerContinueRound/triggerVerifyRound/sendToModel/_recoverFromMaxDepth/_getContextLoopConfig/_getModelCachePolicy + 派出角标关窗联动 IIFE
 * 形态：Object.assign(App,{{...}}) 追加挂载 + 独立 IIFE（原样保留）；方法名不变，与 base 等价分体；
 * 依赖：base 的 _msgText（同页全局）与 App 方法互调，加载须在 base 之后、agent-01b-crew-actions.js 之前。
 */
Object.assign(App, {
    _resolveChatProjPath: function(chat) {
        var _projPath = '';
        var _pid = (chat && chat.projectId) || '';
        if (_pid) {
            var _projSrc = (typeof App !== 'undefined' && App._projAllProjects) ? App._projAllProjects : (typeof Store !== 'undefined' && Store.data && Store.data.projects ? Store.data.projects : []);
            if (_projSrc) {
                for (var _pi = 0; _pi < _projSrc.length; _pi++) {
                    if (String(_projSrc[_pi].id) === String(_pid)) { _projPath = _projSrc[_pi].folder_path || _projSrc[_pi].path || _projSrc[_pi].folder || ''; break; }
                }
            }
            // 本地列表没命中（如刚刷新）：从 DB 异步结果缓存的 projects 里再试一次由调用方处理；此处同步尽力
            if (!_projPath && typeof DB !== 'undefined' && DB.getProjects) { /* 异步场景由上层刷新后重试 */ }
        }
        return _projPath;
    },

    // ===== 继续轮触发：隐形发送"确认项目路径 + 继续工作"，与验证轮同机制（不进入用户问题） =====
    triggerContinueRound: function(box, chat) {
        var self = this;
        if (chat.isSending || chat._verifyActive) return;
        var _projPath = this._resolveChatProjPath(chat);
        var _contMsg = { role: 'user', content: '继续', _verifyRound: true, _continueRound: true };
        chat.history.push(_contMsg);
        Store.addLog('info', chat.id, 'continue-round', '继续选项已触发，隐形发送继续工作消息');
        chat._verifyActive = true; // 复用验证轮机制：结束后不再二次触发
        try { window._notifyWorkStateChange && window._notifyWorkStateChange(); } catch (e) {} // 事件驱动：排队即变停止按钮
        chat._verifyBubbleShown = false; // 新一轮开始，允许本轮问题气泡（带「查看答案」按钮）重新渲染
        setTimeout(function() {
            if (chat._stopped) return;
            self.sendToModel(box, chat);
        }, 600);
    },



    // ===== 结果验证（第二轮验证）触发：构建验证消息并立即发送 =====
    // lastWork: 上一次 AI 的工作内容摘要；_verifyActive 防死循环，验证轮自身结束不再二次验证
    triggerVerifyRound: function(box, chat, lastWork) {
        var self = this;
        if (chat.isSending || chat._verifyActive) return; // 正在发送中或已在验证轮，不重复触发
        var _projPath = this._resolveChatProjPath(chat);
        var _verifyMsg = { role: 'user', content: '当前项目路径：' + (_projPath || '（本对话未关联项目目录，如需文件操作请先在项目面板关联项目）') + '\n\n你上一次的工作内容是：' + String(lastWork || '').replace(/\s+/g, ' ').trim().slice(0, 500) + '\n\n你确认做好了吗？按以下顺序验证：① 先跑冒烟/自检（Python 文件用 py_compile 或直接运行验证，JS 用 node --check，项目有 self_check.py / _smoke_mustread.py 等脚本则执行它），把真实输出贴出来；② 再复查逻辑是否符合原始需求、有无引入 bug；③ 全部通过后确认彻底完成任务。', _verifyRound: true };
        // 【修复】持久去重：history 会持久化，内存标记 _verifyActive 刷新/重发后会丢，
        // 导致同一条验证消息被重复 push（上下文里出现两条一模一样的注入）。
        // 判断依据：history 中是否已存在内容完全相同的验证消息。
        for (var _di = chat.history.length - 1; _di >= 0; _di--) {
            var _dh = chat.history[_di];
            if (_dh && _dh.role === 'user' && _dh._verifyRound && _dh.content === _verifyMsg.content) {
                Store.addLog('warn', chat.id, 'verify-round', '检测到重复的验证消息，已跳过本次注入');
                return;
            }
        }
        // 【修复】复核计数：同一轮工作最多自动复核 2 次，之后不再注入"确认做好了吗"，
        // 避免 AI 每轮全量重查陷入循环（配合守卫的"疑似陷入循环"报警）。
        // 【fix2#171】计数落 localStorage（键按 chat.id 隔离）：_verifyCount 原为纯内存标记，
        // 页面刷新/对话框重载后清零 → 验证轮上限失效，AI 可被无限注入复核消息空转。
        var _vk = 'zf_verify_count_' + (chat.id || 'default');
        try { chat._verifyCount = (parseInt(localStorage.getItem(_vk) || '0', 10) || 0) + 1; } catch (eLs) { chat._verifyCount = (chat._verifyCount || 0) + 1; }
        try { localStorage.setItem(_vk, String(chat._verifyCount)); } catch (eLs2) {}
        if (chat._verifyCount > 2) {
            Store.addLog('warn', chat.id, 'verify-round', '验证轮已达上限(' + (chat._verifyCount - 1) + '次)，不再注入复核消息');
            return;
        }
        chat.history.push(_verifyMsg);
        Store.addLog('info', chat.id, 'verify-round', '结果验证已开启，自动发送第二轮验证消息');
        chat._verifyActive = true;
        chat._verifyRoundActive = true; // 【修复】持久标记：本次发送是真正的验证轮（区别于继续轮）
        try { window._notifyWorkStateChange && window._notifyWorkStateChange(); } catch (e) {} // 事件驱动：排队即变停止按钮
        try { self._setVerifyInProgress(box); } catch (e) {}
        setTimeout(function() {
            if (chat._stopped) return;
            self.sendToModel(box, chat);
        }, 600);
    },

    // ===== 验证轮进行中：把「验证」按钮变为蓝色「⏳ 验证中…」并禁用 =====
    _setVerifyInProgress: function(box) {
        try {
            box.querySelectorAll('button').forEach(function(_b) {
                if (_b.textContent.trim() === '验证' || _b.textContent.indexOf('验证中') >= 0) {
                    _b.textContent = '验证中';
                    _b.disabled = true;
                    _b.blur(); // 【修复】去掉点击后残留的浏览器焦点框（禁用时会出现一个方框）
                    _b.style.outline = 'none';
                    _b.style.borderColor = 'rgba(77,163,255,.65)';
                    _b.style.color = '#7fc0ff';
                    _b.style.background = 'rgba(77,163,255,.12)';
                    _b.style.cursor = 'wait';
                    _b.title = '验证正在进行中，请稍候';
                }
            });
        } catch (e) {}
    },

    sendToModel: function(box, chat) {
            var self = this;
            // 【首送带图兜底 2026-12-06 alpha】sendToModel 是纯 history 驱动——本函数从不读识图暂存区。
            // 自动首送路径（协作派单 stealth 注入 / 快速创建带图组队）把图写进 App._pendingImages[box.id]
            // 后直接调本函数，旧版无人取图 → 图一直挂在输入区缩略图条等手动发送（用户实测复现）。
            // 此处兜底 take：取到暂存图时把最后一条 user 消息升级为多分节格式（image_url+text），
            // 与手动发送 _doSend 的 userMsg 结构同构（chatbox-03 L1160）；取不到图零开销。
            // 无重复发送风险：_doSend 路径先 take（暂存已空）再进本函数 → 此处取到空数组无操作；
            // API key 快捷续发等 sendToModel 重入同样第二次取空，天然幂等。
            try {
                var _appRef = (self && typeof self.takePendingImages === 'function') ? self : ((typeof App !== 'undefined') ? App : null);
                if (_appRef && box && chat && chat.history && chat.history.length) {
                    var _bootImgs = _appRef.takePendingImages(box);
                    if (_bootImgs && _bootImgs.length) {
                        var _lastU = null;
                        for (var _bi = chat.history.length - 1; _bi >= 0; _bi--) {
                            if (chat.history[_bi] && chat.history[_bi].role === 'user') { _lastU = chat.history[_bi]; break; }
                        }
                        if (_lastU && typeof _lastU.content === 'string') {
                            var _bparts = [];
                            for (var _bj = 0; _bj < _bootImgs.length; _bj++) {
                                var _bimg = _bootImgs[_bj];
                                if (_bimg && _bimg.dataUrl) _bparts.push({ type: 'image_url', image_url: { url: _bimg.dataUrl } });
                            }
                            if (_bparts.length) {
                                _bparts.push({ type: 'text', text: _lastU.content });
                                _lastU.content = _bparts;
                                try { Store.addLog && Store.addLog('info', chat.id, 'boot-image-take', '自动首送兜底带走暂存图 ' + _bparts.length + ' 张'); } catch (_eBl) {}
                            }
                        }
                    }
                }
            } catch (_eBootImg) { console.warn('[sendToModel] 首送带图兜底失败（按无图继续）:', _eBootImg); }
            // ===== selfGate:off/on 用户阀（策划案 P0-3）：全等匹配的聊天命令，进循环前消费 =====
            // 所有发送路径（UI直发/排队出队/批量提问/接力）都先 push history 再调本函数，此处单点收口；
            // 命令从 history 剔除（模型永远看不到），用户气泡保留（UI 层已渲染），notice 反馈开关状态。
            try {
                var _sgCmdIdx = -1, _sgCmdText = '';
                for (var _sgCi = chat.history.length - 1; _sgCi >= 0; _sgCi--) {
                    var _sgHm = chat.history[_sgCi];
                    if (_sgHm && _sgHm.role === 'user' && typeof _sgHm.content === 'string') { _sgCmdIdx = _sgCi; _sgCmdText = _sgHm.content.trim().toLowerCase(); break; }
                }
                if (_sgCmdText === 'selfgate:off' || _sgCmdText === 'selfgate:on') {
                    chat.history.splice(_sgCmdIdx, 1);
                    chat._sgUserOff = (_sgCmdText === 'selfgate:off');
                    try { if (window.Store && Store.saveChatBox) Store.saveChatBox(chat); } catch (_eSgS) {}
                    var _sgNotice = chat._sgUserOff
                        ? '🔓 自审门禁已由用户手动关闭（本对话持久生效，交付不再要求审核报告；发送 selfGate:on 恢复）'
                        : '🔒 自审门禁已恢复开启（后续交付重新要求五部分审核报告）';
                    try { self.addMsg(box, _sgNotice, 'notice', null, false, true); } catch (_eSgN) {}
                    try { Store.addLog(chat._sgUserOff ? 'warn' : 'info', chat.id, 'self-gate-valve', _sgNotice); } catch (_eSgL2) {}
                    // 命令已消费：isSending 尚未置位，直接返回即安全空闲
                    return;
                }
            } catch (_eSgCmd) { console.warn('[self-gate-valve] 命令处理异常，按普通消息发送:', _eSgCmd); }
            // ===== standby:off/on 用户阀（v7.2 待命挂机·单独控制协作师）：全等聊天命令，同 selfGate 惯例单点收口 =====
            // 仅对协作窗生效；off=撤待命标记+换代杀心跳（窗恢复「做完即停」老流程）；
            // on=恢复标记（下个任务终局时程序自动重新登记待命）。非协作窗发此命令按普通消息透传。
            try {
                var _sbCmdIdx = -1, _sbCmdText = '';
                for (var _sbCi = chat.history.length - 1; _sbCi >= 0; _sbCi--) {
                    var _sbHm = chat.history[_sbCi];
                    if (_sbHm && _sbHm.role === 'user' && typeof _sbHm.content === 'string') { _sbCmdIdx = _sbCi; _sbCmdText = _sbHm.content.trim().toLowerCase(); break; }
                }
                if (chat._collabTeam && (_sbCmdText === 'standby:off' || _sbCmdText === 'standby:on')) {
                    chat.history.splice(_sbCmdIdx, 1);
                    chat._collabStandby = (_sbCmdText === 'standby:on');
                    if (!chat._collabStandby) { chat._stopped = true; chat._epoch = (chat._epoch || 0) + 1; }   // 撤哨：心跳醒来发现代次换代即自毁
                    try { if (window.Store && Store.saveChatBox) Store.saveChatBox(chat); } catch (_eSbS) {}
                    var _sbNotice = chat._collabStandby
                        ? '🛰️ 协作待命已恢复开启：任务终局后程序将自动登记待命并值守（同伴插话自动接活）'
                        : '🛬 协作待命已退出：本窗恢复「做完即停」老流程（发送 standby:on 可恢复值守）';
                    try { self.addMsg(box, _sbNotice, 'notice', null, false, true); } catch (_eSbN) {}
                    try { Store.addLog(chat._collabStandby ? 'info' : 'warn', chat.id, 'collab-standby-valve', _sbNotice); } catch (_eSbL) {}
                    return;
                }
            } catch (_eSbCmd) { console.warn('[collab-standby-valve] 命令处理异常，按普通消息发送:', _eSbCmd); }
            // @角色名钩子：消息以 @角色 开头时，先把注入角色切到该角色（异步，不阻塞发送）
            try {
                var _lastUser = (chat.messages || []).filter(function (m) { return m.role === 'user'; }).pop();
            } catch (e) {}
            // 健康守护与对话完全解耦：它只是给"人"的报时提醒（弹窗+日志），
            // 不拦截、不等待、不影响任何对话发送与 Agent 循环（2026-09-09 用户定规则）。
            // 设置发送状态
            chat.isSending = true;
            chat._taskStartTime = Date.now();
            try { window._notifyWorkStateChange && window._notifyWorkStateChange(); } catch (e) {}
            // 重置循环预警状态：每次用户新发送都是新的任务轮
            chat._loopWarned = false;
            chat._loopWarnDepth = 0;
            delete chat._loopEscalated;
            // 重置自审门禁状态（策划案 P0-2）：与循环预警同惯例，新任务计数归零。
            // 旧行为只在门禁通过时清零，上任务被拒 N 轮后叫停会把计数带进新任务，熔断线被提前击穿。
            // _sgDegraded 保留不清——它是"本 chat 曾降级过"的追溯标记，不是计数器；_sgUserOff 是用户阀同样不动。
            chat._sgRound = 0;
            chat._sgReasonSig = null;
            chat._sgSameSigCount = 0;
            chat._sgErrCount = 0;
            chat._sgTextBypassCount = 0;
            chat._taskTouchedWriteTools = false;
            chat._scChallengeCount = 0;   // P2-3 自验收矛盾质询计数（每任务至多 2 次）
            App._loopSignatures = App._loopSignatures || {};
            App._loopSignatures[chat.id] = [];
            chat._stopped = false;
            chat._epoch = (chat._epoch || 0) + 1;   // 【循环代次 2026-09-10】新消息换代：所有老代次的挂起重试链/工具续轮醒来即让位退出（杀僵尸）
            // 【运行中心跳保活 2026-12-04 alpha】协作窗发送期间挂看门狗：仅协作窗启动（普通对话做完即停语义不变）。
            // 每次进 sendToModel 都已换代 → 旧看门狗醒来发现 epoch 不符自毁，天然单实例。
            if (chat._collabTeam) { try { this._sendingWatchdog(chat, box); } catch (_eWdS) { console.warn('[sending-watchdog] 启动失败:', _eWdS); } }
            // ===== 结果验证：本次发送是否为验证轮 =====
            // 【修复】验证轮判定改用持久标记 _verifyRoundActive（由 triggerVerifyRound/triggerContinueRound 置位），
            // 不再单纯依赖"最后一条用户消息"的临时标记——中途被守卫注入/问题队列插入普通 user 消息时不会误清除。
            var _lastUserMsg = null;
            for (var _vi = chat.history.length - 1; _vi >= 0; _vi--) {
                if (chat.history[_vi] && chat.history[_vi].role === 'user') { _lastUserMsg = chat.history[_vi]; break; }
            }
            if (_lastUserMsg && (_lastUserMsg._verifyRound || _lastUserMsg._guardInject || _lastUserMsg._maxDepthRecovery || _lastUserMsg._continueRound)) {
                // 验证/继续/守卫/恢复类隐形消息：保留 trigger 阶段设置的持久标记
                if (_lastUserMsg._continueRound) chat._verifyRoundActive = false; // 继续轮不算验证
                chat._verifyActive = true;
            } else {
                // 真实用户新输入：清除标记，走普通任务通道
                chat._verifyActive = false;
                chat._verifyRoundActive = false;
                // 【修复】真实用户新任务开始，重置验证轮计数，避免上一任务的复核次数影响本任务
                // 【fix2#171】同步清 localStorage 计数（键同 triggerVerifyRound，按 chat.id 隔离）
                chat._verifyCount = 0;
                try { localStorage.setItem('zf_verify_count_' + (chat.id || 'default'), '0'); } catch (eVk) {}
            // 【工具计数】用户提交新问题后，右下角导航数字清零
            chat._toolUseCount = 0;
            // 同时重置装水动画的预估步数，避免上个任务扩展过的预估值拖慢下个任务的涨水
            chat._waterEst = 0;
            }
            // 【2026 修复】把"本轮是否验证轮"在发送开始时快照到 _roundWasVerify：
            // 即使验证轮进行中用户又发了消息导致 _verifyActive/_verifyRoundActive 被清，
            // 任务结束时的金框判定仍以本轮开始时的快照为准，避免明明验证了却显示绿色。
            chat._roundWasVerify = !!chat._verifyRoundActive;
            // 验证/继续轮的用户消息渲染为正常用户气泡（带「查看答案」按钮）
            if (chat._verifyActive && !chat._verifyBubbleShown) {
                chat._verifyBubbleShown = true;
                var _vTxt = _msgText(chat.history[chat.history.length - 1]);
                this.addMsg(box, _vTxt, 'user', chat.modelId);
                Store.addMessage(box.id, 'user', _vTxt);
            }
            // 重置截断重试状态（新任务不应继承上一次的 max_tokens 覆盖）
            chat._truncRetryCount = 0;
            delete chat._maxTokensOverride;
            // 断流/截断自动续写计数同样按任务清零（每个任务最多自动续 2 次）
            chat._truncContinueCount = 0;
            // 新任务清零无响应超时计数/重建标记（超时重建上下文每任务最多一次，防循环重建）
            chat._proxyTimeoutCount = 0;
            chat._timeoutRebuilt = false;
            // 新任务开始：递增工具缓存轮次，同轮内同签名工具命中缓存，跨轮不误伤
            // ===== 三档压缩：新任务开始，把刚完成任务的结果归档为“上一轮”，开新一轮记录 =====
            chat._lastTaskToolResults = chat._curTaskToolResults || [];
            chat._curTaskToolResults = [];
            // 【重启记忆增强】把刚完成任务的工具结果摘要归档到 _roundToolBriefs（跨轮次累积，
            // 经 Store.saveChatBox 持久化到 SQLite，重启后由 restoreSession 恢复并注入上下文）
            try {
                if (!Array.isArray(chat._roundToolBriefs)) chat._roundToolBriefs = [];
                var _prevTools = chat._lastTaskToolResults || [];
                if (_prevTools.length) {
                    var _briefParts = [];
                    var _briefTotal = 0;
                    for (var _bi = _prevTools.length - 1; _bi >= 0 && _briefTotal < 400; _bi--) {
                        var _bc = _msgText(_prevTools[_bi]).replace(/\s+/g, ' ').trim();
                        var _bex = _bc.length > 120 ? (_bc.slice(0, 100) + '…' + _bc.slice(-16)) : _bc;
                        _briefParts.unshift('[' + _prevTools[_bi].tool + '] ' + _bex);
                        _briefTotal += _bex.length;
                    }
                    if (_briefParts.length) {
                        chat._roundToolBriefs.push({ round: (chat._roundToolBriefs.length + 1), brief: _briefParts.join(' | ') });
                        // 上限 20 轮，超出丢弃最早的（防上下文无限膨胀）
                        while (chat._roundToolBriefs.length > 20) chat._roundToolBriefs.shift();
                    }
                }
            } catch (_eBrief) {}
            // 新任务开始，清除上一次任务的结果标记（避免旧的 success/fail 影响导航箭头颜色）
            chat._taskStatus = null;
            chat._sendCompleteCalled = false;
            chat.abortController = (typeof AbortController !== 'undefined') ? new AbortController() : null;
            self.updateSendButton(box, chat);
            this.updateMinimap();

            if (!chat.modelId) {
                // 未选择模型 → 优先自动选择"用户最后使用的大模型"，否则回退到第一个可用模型（优先有 key 的预置线路）
                var _lu = window._lastUsedModel || null;
                var auto = null;
                if (_lu && _lu.endpoint && _lu.modelId) {
                    auto = Models.list.find(function(m){
                        return m && m.key && m.endpoint === _lu.endpoint && m.modelId === _lu.modelId;
                    });
                }
                function _isChatModel(m){ var t = String((m && m.modelType) || '').toLowerCase(); return !m.imageGen && (t === 'language' || t === 'speech' || t === 'audio' || t === 'omni'); }
                // 【三级降级】官网下发默认 → 本地默认 → 空白（绝不取列表第一个）；任意可用模型 find 仅作 getDefaultFor 之后的最后兜底
                if (typeof Models.getDefaultFor === 'function') auto = auto || Models.getDefaultFor('language');
                if (!auto) auto = Models.list.find(function(m){ return m && m.key && _isChatModel(m); });
                if (auto) {
                    chat.modelId = auto.id;
                    Store.saveChatBox(chat);
                } else {
                    this.addMsg(box, '请先在上方下拉列表选择一个模型。', 'error');
                    Store.addLog('error', chat.id, 'no-model', '未选择模型');
                    self._onSendComplete(box, chat);
                    return;
                }
            }

            var model = Models.get(chat.modelId);
            if (!model) {
                // 模型配置不存在（可能被删除/损坏）→ 已禁用自动切换，直接提示用户手动选择
                this.addMsg(box, '⚠️ 原模型配置不存在，请在下拉框手动选择模型。', 'error');
                Store.addLog('error', chat.id, 'model-missing', '模型配置不存在: ' + chat.modelId + ' → 自动切换已禁用，等待手动选择');
                self._onSendComplete(box, chat);
                return;
            }
            if (!model.key) {
                // 【API Key 快捷输入】未配置密钥 → 不再只报错，弹出快捷输入框，输入确认后立刻保存并继续发送
                Store.addLog('warn', chat.id, 'no-key-dialog', '模型未配置密钥: ' + model.name + ' → 弹出快捷输入框');
                ApiKeyQuickDialog.open(model, function(newKey) {
                    // 保存到 Models 并持久化
                    var upd = Models.update(model.id, { apiKey: newKey });
                    return Promise.resolve(upd).then(function() {
                        model.key = newKey;
                        chat.modelId = model.id;
                        return Store.saveChatBox(chat);
                    }).then(function() {
                        // Key 已保存，恢复发送状态并重新发送本条消息
                        chat.isSending = false;
                        try { window._notifyWorkStateChange && window._notifyWorkStateChange(); } catch (e) {}
                        self.updateSendButton(box, chat);
                        self.addMsg(box, '✅ API Key 已保存并连接成功，正在继续处理您的消息…', 'ai');
                        setTimeout(function() { self.sendToModel(box, chat); }, 200);
                    });
                });
                self._onSendComplete(box, chat);
                return;
            }

            // ===== 记住用户最后使用的大模型（每次发消息异步上报，不阻塞对话） =====
            try {
                var _rpt = new XMLHttpRequest();
                _rpt.open('POST', '/api/chat/last-model', true);
                _rpt.setRequestHeader('Content-Type', 'application/json');
                _rpt.send(JSON.stringify({ model: { endpoint: model.endpoint, key: model.key || '', modelId: model.modelId || '', name: model.name || '', body: model.body || null } }));
            } catch (e) {}

            // 设置当前对话 ID，供 getSystemPrompt/getDefinitions 使用（每个对话独立分类）
            Tools.currentChatId = chat.id;
            // 构造消息：系统提示 + 最近3轮历史（只保留最近3个user消息及其回复，避免上下文膨胀）
            var messages = [{ role: 'system', content: Tools.getSystemPrompt(chat.id) }];
            // ===== 注入项目记忆（每次用户发送都注入，保证每条上下文都带项目目录和 python 路径） =====
            // 【缓存优化】走会话内快照：记忆中途重生成不再击穿头部前缀
            var _projMemo = self._stableProjMemo(chat, model, true);
            if (_projMemo) {
                messages.push({ role: 'system', content: '【项目背景记忆】' + _projMemo });
                chat._projMemoInjectedFor = String(chat.projectId || '');
            }
            // ===== @提及场景角色清单：消息含 @角色名 时，注入场景角色列表帮助模型定位 =====
            try {
                var _lastUserMsg = (chat.history || []).filter(function (m) { return m && m.role === 'user'; }).pop();
                var _sceneCtx = (window.App && App.rolesBuildSceneContext) ? App.rolesBuildSceneContext(_lastUserMsg ? (_lastUserMsg.content || '') : '') : '';
                if (_sceneCtx) messages.push({ role: 'system', content: _sceneCtx });
            } catch (e) {}
            messages = messages.concat(self._buildContext(chat.history, model, chat));
            // 豁免：① 第一轮（第一条用户消息）永远不截断；② 上下文轮数 ≤ 20 轮内不截断；超过 20 轮后才启用截断
            // 只改注入副本，chat.history 原始数据不动；截断时附加提示让模型知道有省略
            var _uIdx = messages.length - 1;
            var _uCount = 0; // 历史中的用户消息条数（即上下文轮数）
            for (var _hi = 0; _hi < chat.history.length; _hi++) {
                if (chat.history[_hi] && chat.history[_hi].role === 'user') _uCount++;
            }
            for (var _ui = messages.length - 1; _ui >= 0; _ui--) {
                if (messages[_ui] && messages[_ui].role === 'user' && messages[_ui].content) { _uIdx = _ui; break; }
            }
            // _uCount 为 1 表示这是第一条用户消息（第一轮），永远不截断
            // _uCount > 20 表示来回对话已超过 20 轮，此时才对超长消息启用截断
            var _cfg = self._getCtxCacheConfig();
            if (_uCount > _cfg.longMsgExemptRounds && messages[_uIdx] && messages[_uIdx].role === 'user') {
                var _uTxt = _msgText(messages[_uIdx]);
                if (_uTxt.length > _cfg.longMsgTruncateTo) {
                    var _uLock = messages[_uIdx]._truncLock;
                    if (_uLock && String(_uLock._origLen) === String(_uTxt.length)) {
                        // 【缓存优化】截断点锁定：原文未变时复用已锁定的截断内容，保持请求前缀稳定、保护 prompt cache
                        messages[_uIdx] = { role: 'user', content: _uLock.content };
                    } else {
                        var _uCut = _uTxt.slice(0, _cfg.longMsgTruncateTo) + '\n\n【提示】你的消息超过 ' + _cfg.longMsgTruncateTo + ' 字，已被自动截断，仅保留前 ' + _cfg.longMsgTruncateTo + ' 字。如需完整内容请分段发送。';
                        try { messages[_uIdx]._truncLock = { _origLen: _uTxt.length, content: _uCut }; } catch (e) {}
                        messages[_uIdx] = { role: 'user', content: _uCut };
                    }
                }
            }
            // ===== 豁免区总字符上限（JSON 可配：ctxCache.longMsgExemptMaxChars，默认 10 万）=====，超出从最旧开始截
            try {
                var _firstUserIdx = -1;
                for (var _fi = 0; _fi < messages.length; _fi++) { if (messages[_fi] && messages[_fi].role === 'user') { _firstUserIdx = _fi; break; } }
                if (_firstUserIdx >= 0) {
                    var _totalChars = 0;
                    for (var _ti = _firstUserIdx; _ti < messages.length; _ti++) _totalChars += _msgText(messages[_ti] || {}).length;
                    if (_totalChars > _cfg.longMsgExemptMaxChars) {
                        var _over = _totalChars - _cfg.longMsgExemptMaxChars;
                        for (var _oi = _firstUserIdx; _oi < messages.length && _over > 0; _oi++) {
                            var _oc = messages[_oi]; if (!_oc || !_oc.content) continue;
                            var _cl = _msgText(_oc).length;
                            var _tLock = _oc._truncLock;
                            if (_tLock && String(_tLock._origLen) === String(_cl)) {
                                // 【缓存优化】复用已锁定的截断结果，避免总长增长导致截断点前移、反复改写早期消息
                                _oc.content = _tLock.content;
                                _over -= (_cl - _msgText(_tLock).length);
                                if (_over <= 0) break;
                                continue;
                            }
                            if (_cl <= _over) { _over -= _cl; _oc.content = _oc.role === 'user' ? '【提示】此条较早消息过长，已整体省略以控制上下文长度。' : ''; try { _oc._truncLock = { _origLen: _cl, content: _oc.content }; } catch (e) {} }
                            else { var _tCut = _msgText(_oc).slice(0, _cl - _over) + '\n…【前段已省略以控制上下文长度】'; _oc.content = _tCut; try { _oc._truncLock = { _origLen: _cl, content: _tCut }; } catch (e) {} _over = 0; }
                        }
                    }
                }
            } catch (e) {}

            // ===== 三档压缩模式（用户手选）：截断 / 极简保留 / 全保留，控制上一轮工具结果注入 =====
            // 【阶段A·动态档位】手动优先：用户手选档位(chat._compressMode)绝不覆盖；
            // 仅在"跟随默认(minimal)"且上下文 token 超模型窗口85%硬护栏时自动降档（minimal→truncate），每任务最多2次，防死循环与413/400。
            var _forceMode = null;
            try {
                if (!chat._compressMode) {
                    var _win = (model && model.contextWindow) ? model.contextWindow : 64000;
                    var _hardCap = Math.floor(_win * 0.85);
                    var _est = (typeof self._estimateTokens === 'function') ? self._estimateTokens(messages) : 0;
                    if (_est > _hardCap) {
                        chat._autoDowngradeCount = (chat._autoDowngradeCount || 0) + 1;
                        if (chat._autoDowngradeCount <= 2) {
                            _forceMode = 'truncate';
                            try { Store.addLog('info', chat.id, 'context-structure',
                                '动态档位 | 估算 ' + _est + ' token 超硬护栏 ' + _hardCap + '（窗口 ' + _win + '），自动降为截断（第 ' + chat._autoDowngradeCount + '/2 次）'); } catch(e){}
                        }
                    }
                }
            } catch (e) {}
            var _ctxExtra = self._applyCompressMode(chat, _forceMode);
            if (_ctxExtra) messages = messages.concat(_ctxExtra);

            // ===== 请求末尾注入动态内容（保护稳定前缀 → 提升 prompt cache 命中） =====
            if (chat._extSkillPrompt) {
                messages.push({ role: 'system', content: '【技能激活】\n' + chat._extSkillPrompt });
            }
            try {
                var _dynMsg = (window.Tools && Tools.getDynamicContextMessage) ? Tools.getDynamicContextMessage(chat.id) : '';
                if (_dynMsg) messages.push({ role: 'system', content: _dynMsg });
            } catch (e) {}

            // ===== 初始化深度进度提示标记（每 30 步出现一次：30/60/90...） =====
            chat._depthNoticeStep = 0;
            // ===== 初始化 token 统计 =====
            chat._tokenCount = 0;
            chat._statsShown = false; // 本轮统计只显示一次：显示过后不再重复显示「单条/总共」
            chat._rebuild400Count = 0;   // HTTP 400 上下文自愈重建计数（每次用户发送时重置）
            chat._autoDowngradeCount = 0; // 【阶段A】动态档位自动降档计数（每任务重置，最多2次）
            chat._apiCalls = 0;
            chat._tokenStartTime = Date.now();
            /* 【极速模式】关闭风筝测速：不初始化计时起点 */
            if (window.isTurboMode && window.isTurboMode()) {
                chat._prevApiAt = 0; chat._lastGapMs = 0;
            } else {
            chat._prevApiAt = Date.now();   // 风筝测速：本轮起点（首次往返间隔 = 起点 → 首响应）
            chat._lastGapMs = 0;            // 风筝测速：清空上一轮间隔，避免残留旧数据
            }
            // ===== 初始化缓存命中统计 =====
            chat._cacheHitTokens = 0;   // 缓存命中的 prompt token
            chat._cacheMissTokens = 0;   // 缓存未命中的 prompt token
            chat._promptTokens = 0;      // 总 prompt token
            if (!Number.isFinite(Number(chat._completionTokens))) chat._completionTokens = 0;   // 会话累计 completion token
            // ===== 会话级累计统计（整个对话历史累计，跨任务不清零） =====
            if (!Number.isFinite(Number(chat._sessionTotalTokens))) chat._sessionTotalTokens = 0;
            if (!Number.isFinite(Number(chat._sessionTotalApiCalls))) chat._sessionTotalApiCalls = 0;
            if (!Number.isFinite(Number(chat._sessionTotalDuration))) chat._sessionTotalDuration = 0;
            if (!Number.isFinite(Number(chat._sessionTotalPromptTokens))) chat._sessionTotalPromptTokens = 0;
            if (!Number.isFinite(Number(chat._sessionTotalCompletionTokens))) chat._sessionTotalCompletionTokens = 0;
            if (!Number.isFinite(Number(chat._sessionTotalCacheHitTokens))) chat._sessionTotalCacheHitTokens = 0;
            if (!Number.isFinite(Number(chat._sessionTotalCacheMissTokens))) chat._sessionTotalCacheMissTokens = 0;
            // 记录本次发送的原始用户任务，供达到步数上限后重规划使用。
            // 【修复】跳过守卫注入消息(_guardInject/巡查报告前缀)和验证/继续轮，避免守卫守护后任务文本被污染
            for (var taskIndex = chat.history.length - 1; taskIndex >= 0; taskIndex--) {
                var _th = chat.history[taskIndex];
                if (_th.role === 'user' && !_th._maxDepthRecovery && !_th._guardInject && !_th._verifyRound && !_th._continueRound && _msgText(_th).indexOf('🐕【小狗守卫巡查报告】') !== 0) {
                    chat._activeTaskText = _msgText(_th);
                    break;
                }
            }
            chat._maxDepthRetryCount = 0;
            // 启动 Agent 循环
            self._agentLoop(box, chat, model, messages, 0);
        },

        // ===== 达到执行步数上限后的自动重规划 =====
        _recoverFromMaxDepth: function(box, chat, model, depth) {
            var MAX_DEPTH_RETRIES = (this._getContextLoopConfig().maxDepthRetries != null ? this._getContextLoopConfig().maxDepthRetries : 5);
            var retry = chat._maxDepthRetryCount || 0;
            var task = chat._activeTaskText || '';
            if (retry >= MAX_DEPTH_RETRIES) {
                try { this.addMsg(box, '❌ 该任务彻底无法完成：已连续 ' + MAX_DEPTH_RETRIES + ' 次达到最大执行步数。', 'error'); } catch(e){}
                try { Store.addLog('error', chat.id, 'agent-max-depth-failed', 'Max depth recovery exhausted: ' + MAX_DEPTH_RETRIES); } catch(e){}
                this._onSendComplete(box, chat);
                return;
            }
            retry += 1;
            chat._maxDepthRetryCount = retry;
            var recoveryPrompt = '系统检测到上一轮执行达到最大智能体执行步数（' + this._getContextLoopConfig().maxRounds + '）。请先重新规划工具调用和执行步骤，减少无效循环，然后继续完成原始用户任务。\\n\\n原始用户任务：\\n' + task;
            var self = this;
            // ===== 隐形发送：恢复消息不写入 chat.history、不显示用户气泡、不持久化到 DB =====
            // 仅作为本次请求的一次性 user 消息传给模型，避免污染后续对话的"用户提问质量"。
            // （addMsg 会 Store.addMessage 落库、chat.history.push 会被 _buildContext 反复发送，
            //   均会污染上下文，故此处不再调用。）
            try { Store.addLog('warn', chat.id, 'agent-max-depth-retry', '重规划并重试第 ' + retry + '/' + MAX_DEPTH_RETRIES + '（隐形恢复）'); } catch(e){}
            chat._depthNoticeStep = 0;
            chat._rebuild400Count = 0;
            chat._sendCompleteCalled = false;

            // 恢复消息必须作为本次请求的最后一条 user 消息显式发送。
            // 仅写入 history 后立即递归进入循环，可能被上下文裁剪或被未捕获的
            // 异步异常中断，最终只显示提示而没有真正发给模型。
            var nextMessages = [{ role: 'system', content: Tools.getSystemPrompt(chat.id) }].concat(this._buildContext(chat.history, model, chat));
            // ===== 项目记忆注入（每次请求都带，保证模型知道项目目录和 python 路径） =====
            // 【缓存优化】走会话内快照（只读，不触发生成）
            var _pmRecover = this._stableProjMemo(chat);
            if (_pmRecover) {
                nextMessages.splice(1, 0, { role: 'system', content: '【项目背景记忆】' + _pmRecover });
            }
            nextMessages = nextMessages.filter(function(message) {
                return !(message && message.role === 'user' && message.content === recoveryPrompt);
            });
            nextMessages.push({ role: 'user', content: recoveryPrompt });
            var recoveryLoop = this._agentLoop(box, chat, model, nextMessages, 0, 0, 0);
            if (recoveryLoop && typeof recoveryLoop.catch === 'function') {
                recoveryLoop.catch(function(error) {
                    try { Store.addLog('error', chat.id, 'agent-max-depth-recovery-failed', error && error.message ? error.message : String(error)); } catch(e){}
                    try { self.addMsg(box, '自动继续失败：' + (error && error.message ? error.message : '未知错误') + '。请点击发送按钮重试。', 'error'); } catch(e2){}
                    self._onSendComplete(box, chat);
                });
            }
        },

        // ===== 上下文循环配置读取 =====
        // 设置面板由 context-loop.js 提供；未加载或配置损坏时使用同一套默认值。
        _getContextLoopConfig: function() {
            var fallback = {
                enabled: true,
                maxRounds: 200,
                compressAfterMessages: 40,
                keepRecentMessages: 20,
                observationDelayMs: 300,
                loopBreakLimit: 50,
                retryMaxPerRound: 5,
                retryIntervalMs: 3000,
                retryRounds: 3,
                retryRounds429: 4,
                retryRoundIntervalMs: 300000,
                retryStatusCodes: '0,400,429,500,502,503,504',
                retryBackoff429Ms: '5000,15000,40000,90000,180000',
                rebuild400Max: 10,
                maxDepthRetries: 5,
                loopArgMaxChars: 50,
                loopSigWindow: 200,
                loopMinSigCount: 3,
                loopConsecutiveThreshold: 30,
                loopPatternThreshold: 25,
                loopFreqWindowSteps: 30,
                loopFreqMinSteps: 20,
                loopReadOnlyThreshold: 15,
                loopWriteThreshold: 40,
                loopReReadWindow: 50,
                loopReReadMinSteps: 8,
                loopReReadThreshold: 99,
                steps: [
                    { id: 'read', enabled: true, maxExecutions: 1 },
                    { id: 'think', enabled: true, maxExecutions: 20 },
                    { id: 'tools', enabled: true, maxExecutions: 40 },
                    { id: 'observe', enabled: true, maxExecutions: 20 },
                    { id: 'compress', enabled: true, maxExecutions: 1 }
                ]
            };
            try {
                if (typeof ContextLoopConfig !== 'undefined') {
                    var configured = typeof ContextLoopConfig.get === 'function'
                        ? ContextLoopConfig.get()
                        : (typeof ContextLoopConfig.load === 'function' ? ContextLoopConfig.load() : null);
                    if (configured && typeof configured === 'object') {
                        fallback = Object.assign(fallback, configured);
                        if (Array.isArray(configured.steps)) fallback.steps = configured.steps;
                    }
                }
                // ===== 对话级覆盖（chat-context-config.js 保存的每对话配置）=====
                if (typeof window.ChatContextConfig !== 'undefined' && typeof window.ChatContextConfig.getOverride === 'function') {
                    var _ccfEng = '';
                    try {
                        if (typeof DB !== 'undefined' && DB._engine !== undefined) _ccfEng = DB._engine || '';
                        else if (typeof Tools !== 'undefined' && Tools.currentChatId && typeof Store !== 'undefined' && Store.getChatBox) {
                            var _ccfChat = Store.getChatBox(Tools.currentChatId);
                            if (_ccfChat && _ccfChat._engine !== undefined) _ccfEng = _ccfChat._engine || '';
                        }
                    } catch (_ce) {}
                    var _ccfOvr = window.ChatContextConfig.getOverride(Tools && Tools.currentChatId ? Tools.currentChatId : null, _ccfEng);
                    if (_ccfOvr && typeof _ccfOvr === 'object') {
                        Object.keys(_ccfOvr).forEach(function (k) {
                            if (k === 'steps') return;
                            fallback[k] = _ccfOvr[k];
                        });
                        if (Array.isArray(_ccfOvr.steps) && _ccfOvr.steps.length) {
                            fallback.steps = (Array.isArray(fallback.steps) ? fallback.steps : []).map(function (s) {
                                var sv = _ccfOvr.steps.find(function (x) { return x && x.id === s.id; });
                                return sv ? Object.assign({}, s, sv) : s;
                            });
                        }
                    }
                }
            } catch (e) {
                try { Store.addLog('warn', null, 'context-loop-config', '上下文循环配置读取失败，已使用默认值'); } catch (ignore) {}
            }
            // ===== 对话模式限制规则覆盖（private/chat_mode_rules.json -> modes.<当前模式>.loop）=====
            // 当前对话模式 = 对话级配置优先，否则全局默认；规则缺失/为 null 的字段保持系统默认。
            try {
                var _mrMode = null;
                if (typeof Tools !== 'undefined' && Tools.currentChatId && typeof DB !== 'undefined' && DB.getLoopModeForChat) {
                    _mrMode = DB.getLoopModeForChat(Tools.currentChatId);
                } else if (typeof DB !== 'undefined' && DB._loopMode) {
                    _mrMode = DB._loopMode;
                }
                if (typeof DB !== 'undefined' && DB.getModeLoopRules) {
                    var _mrLoop = DB.getModeLoopRules(_mrMode);
                    if (_mrLoop && typeof _mrLoop === 'object') {
                        var _KEYMAP = {
                            enabled: 'enabled',
                            max_agent_rounds: 'maxRounds',
                            compress_after_messages: 'compressAfterMessages',
                            keep_recent_messages: 'keepRecentMessages',
                            observation_delay_ms: 'observationDelayMs',
                            loop_break_limit: 'loopBreakLimit',
                            retry_max_per_round: 'retryMaxPerRound',
                            retry_interval_ms: 'retryIntervalMs',
                            retry_rounds: 'retryRounds',
                            retry_rounds_429: 'retryRounds429',
                            retry_round_interval_ms: 'retryRoundIntervalMs',
                            context_token_budget: 'contextTokenBudget',
                            tool_result_max_chars: 'toolResultMaxChars',
                            tool_result_keep_recent: 'toolResultKeepRecent',
                            tool_result_max_keep: 'toolResultMaxKeep',
                            avoid_redundant_reply: 'avoidRedundantReply',
                            rebuild_400_max: 'rebuild400Max',
                            max_depth_retries: 'maxDepthRetries'
                        };
                        Object.keys(_KEYMAP).forEach(function(rk) {
                            if (_mrLoop[rk] !== null && _mrLoop[rk] !== undefined) {
                                fallback[_KEYMAP[rk]] = _mrLoop[rk];
                            }
                        });
                        // steps 子规则（read/think/tools/observe/compress 的 enabled + max_executions）
                        if (_mrLoop.steps && typeof _mrLoop.steps === 'object' && Array.isArray(fallback.steps)) {
                            fallback.steps = fallback.steps.map(function(step) {
                                var s = _mrLoop.steps[step.id];
                                if (s && typeof s === 'object') {
                                    var cp = Object.assign({}, step);
                                    if (s.enabled !== null && s.enabled !== undefined) cp.enabled = !!s.enabled;
                                    if (s.max_executions !== null && s.max_executions !== undefined) cp.maxExecutions = parseInt(s.max_executions, 10);
                                    return cp;
                                }
                                return step;
                            });
                        }
                    }
                }
            } catch (e) {
                try { Store.addLog('warn', null, 'chat-mode-rules', '模式规则读取失败，使用系统默认'); } catch (ignore) {}
            }
            fallback.maxRounds = Math.max(1, Math.min(1000, parseInt(fallback.maxRounds, 10) || 200));
            fallback.compressAfterMessages = Math.max(2, parseInt(fallback.compressAfterMessages, 10) || 20);
            fallback.keepRecentMessages = Math.max(1, parseInt(fallback.keepRecentMessages, 10) || 8);
            fallback.observationDelayMs = Math.max(0, parseInt(fallback.observationDelayMs, 10) || 0);
            fallback.loopBreakLimit = Math.max(1, Math.min(50, parseInt(fallback.loopBreakLimit, 10) || 50));
            fallback.contextTokenBudget = Math.max(0, Math.min(200000, parseInt(fallback.contextTokenBudget, 10) || 0));
            fallback.toolResultMaxChars = Math.max(100, Math.min(50000, parseInt(fallback.toolResultMaxChars, 10) || 12000));
            if (!Array.isArray(fallback.steps) || !fallback.steps.length) fallback.steps = [];
            return fallback;
        },

        // ===== 按模型选择上下文/Prompt Cache 策略 =====
        // cacheMode 只描述供应商能力：当前 chat/completions 端点默认依赖供应商自动前缀缓存，
        // 不注入未经确认的专用字段，避免 OpenAI-compatible 接口因未知参数返回 400。
        _getModelCachePolicy: function(model, loopConfig) {
            var mid = String((model && (model.modelId || model.id || '')) || '').toLowerCase();
            var provider = String((model && model.provider) || '').toLowerCase();
            var configured = model && model.cachePolicy;
            var policy = (configured && typeof configured === 'object') ? Object.assign({}, configured) : {};
            if (!policy.cacheMode) policy.cacheMode = 'prefix-auto';
            if (!policy.contextWindow) {
                if (mid.indexOf('claude') >= 0) policy.contextWindow = 200000;
                else if (mid.indexOf('glm') >= 0 || mid.indexOf('gpt-4') >= 0 || mid.indexOf('gpt-5') >= 0) policy.contextWindow = 128000;
                else if (mid.indexOf('gpt-3.5') >= 0) policy.contextWindow = 16000;
                else policy.contextWindow = 64000;
            }
            // Explicit model setting wins; global setting remains the final override.
            if (!policy.toolResultMaxChars) policy.toolResultMaxChars = (policy.contextWindow >= 128000 ? 5000 : 3000);
            if (loopConfig && parseInt(loopConfig.toolResultMaxChars, 10) > 0) {
                policy.toolResultMaxChars = parseInt(loopConfig.toolResultMaxChars, 10);
            }
            policy.contextWindow = Math.max(8000, parseInt(policy.contextWindow, 10) || 64000);
            policy.toolResultMaxChars = Math.max(100, Math.min(50000, parseInt(policy.toolResultMaxChars, 10) || 12000));
            policy.provider = provider;
            policy.modelId = mid;
            return policy;
        },
});

/* 【派出角标·关窗联动】挂一次 closeChatBox 钩子：子对话关闭时刷新来源对话角标（存活口径自动减一/归零消失） */
(function () {
    var tries = 0;
    function boot() {
        try {
            var inst = (typeof App !== 'undefined' && App) ? App : null;
            if (inst && typeof inst._installSpawnBadgeCloseHook === 'function') { inst._installSpawnBadgeCloseHook(); return; }
        } catch (e) {}
        if (++tries < 50) setTimeout(boot, 200);
    }
    boot();
})();
