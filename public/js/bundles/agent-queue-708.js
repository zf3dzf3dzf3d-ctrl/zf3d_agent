/* bundle_assets.py 生成（fix4 白屏税治理）：勿手改，改源文件后重跑 --apply */
/* ==== agent-00-send-status.js ==== */
﻿// ==== 拆分自 app-agent.js：发送到模型（Agent 循环）_发送状态管理_更新标题栏状态小_停止发送_发送完成后的处理_渲染排队区域_编辑排队消息_删除排队消息_HTML 转义（_获取项目记忆（用 ====
Object.assign(App, {


        // ===== 发送到模型（Agent 循环） =====

        // ===== 发送状态管理 =====
        updateSendButton: function(box, chat) {
            var sendBtn = box.querySelector('.send-btn');
            if (!sendBtn) return;
            var sendIcon = sendBtn.querySelector('.send-icon');
            var stopIcon = sendBtn.querySelector('.stop-icon');
            // 图标可见性统一交给 .sending class + CSS opacity 0.2s 交叉淡变（见 send-icon-themes.js 注入样式）
            // 不再用 style.display 硬切，否则 display 切换会跳过过渡动画导致生硬
            if (chat.isSending) {
                sendBtn.classList.add('sending');
                sendBtn.title = '点击停止当前对话';
            } else {
                var _wasSending = sendBtn.classList.contains('sending');
                sendBtn.classList.remove('sending');
                sendBtn.title = '发送消息';
                // 飞毯归位：仅当真实从「发送中」切换到「空闲」时触发降落冒烟动画
                if (_wasSending && window.App && App._sendBtnLand) {
                    try { App._sendBtnLand(sendBtn); } catch (e) {}
                }
            }
            this.updateStatusDot(chat);
        },

        // ===== 更新标题栏状态小圆点（修复：此方法原本被调用但从未定义，导致 updateSendButton 抛 TypeError） =====
        // 七态状态机接线：本方法是所有发送/结束路径的汇聚点，在此把运行标志翻译为七态 runState（唯一真源），
        // 再由 ZFStatusMachine 统一落 DOM + 持久化 + 广播（title/minimal 档状态点实时着色）
        updateStatusDot: function(chat) {
            if (!chat || !chat.el) return;
            // 非发送态时清掉工具标志（残留会让 idle 误显 tool_running）
            if (!chat.isSending) chat._toolRunning = false;
            // 七态翻译：isSending 内细分 streaming / tool_running（工具循环置位 chat._toolRunning）；
            // waiting_user 判定：非发送且最后一条历史是 AI 回复 → 等待用户输入（含 ask_user 拍板）
            var st = 'idle';
            if (chat.isSending) {
                st = chat._toolRunning ? 'tool_running' : 'streaming';
            } else {
                var _hist = (chat.history && chat.history.length) ? chat.history : null;
                var _last = _hist ? _hist[_hist.length - 1] : null;
                if (chat.queue && chat.queue.length) st = 'queued';
                else if (_last && _last.role === 'assistant') st = 'waiting_user';
            }
            if (window.ZFStatusMachine) {
                // 唯一写入路径：走状态机（DOM类+持久化+广播）后直接返回；
                // 下方旧五态直改逻辑仅作 ZFStatusMachine 未加载时的降级，两路径互斥无双写
                ZFStatusMachine.set(chat.el, st);
                return;
            }
            // 降级：ZFStatusMachine 未加载时保持旧五态行为
            var dot = chat.el.querySelector('.status-dot');
            if (!dot) return;
            var status = 'status-idle';
            if (chat.isSending) {
                status = chat._toolRunning ? 'status-active' : 'status-sending';
            } else if (st === 'queued') {
                status = 'status-queued';
            } else if (st === 'waiting_user') {
                status = 'status-success';
            }
            dot.className = 'status-dot ' + status;
        },

        // ===== 停止发送 =====
        stopSending: function(chat) {
            // 【2026 修复】兼容"发送中标志丢失但循环实际仍在运行"的情况：
            // 场景一：切换模型/模型ID覆盖后，旧一轮 _agentLoop 的重试链（setTimeout）仍在挂起，
            //         但 chat.isSending 已被 _onSendComplete 置 false → 原逻辑直接 return，
            //         停止按钮失效，用户看到"对话停不下来"
            // 场景二：isSending 丢失但 abortController 还在 / 队列未清 → 同样需要强制停止
            var _loopAlive = !!(chat.abortController || (chat.queue && chat.queue.length));
            if (!chat.isSending && !_loopAlive) return;
            /* 【v22 三态 2026-11-28 用户令「协作师必须永不停止」】协作窗点停止=挂起当前轮+转待机：
               只中止本次请求与挂起重试链（epoch 换代），_stopped 不置 true——值守心跳守卫1
               原本因 _stopped 自毁导致协作师真停且永不再值守；现心跳存续、下轮 tick 照常
               查义务/自动登记待命，同伴插话照常拉回场。停止=把 AI 拍睡（待机），不再=拍死。
               普通对话窗不受影响（_collabTeam 为空走原路径）。 */
            if (chat._collabTeam && chat._collabStandby !== false) {
                chat._stopped = false;
                chat._epoch = (chat._epoch || 0) + 1;   // 换代：挂起的重试链醒来即退出（不复活成僵尸）
                if (chat.abortController) { try { chat.abortController.abort(); } catch (eCp) { console.debug("[send-status] abort失败(可能已结束)", eCp); } }
                if (chat._poolReconciled && chat._poolSlotId && typeof DB !== 'undefined' && DB.BASE_URL) {
                    try {
                        fetch(DB.BASE_URL + '/api/chat-pool/slot/' + encodeURIComponent(chat._poolSlotId) +
                              '/cancel', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                           body: JSON.stringify({ turn_id: chat._poolTurnId || '' }) })
                            .catch(function () {});
                    } catch (eCp2) {}
                    chat._poolReconciled = false;
                }
                chat.isSending = false;
                try { window._notifyWorkStateChange && window._notifyWorkStateChange(); } catch (eCp3) {}
                if (chat.el) {
                    var _cpTyp = chat.el.querySelectorAll('.msg.typing');
                    _cpTyp.forEach(function (t) { t.remove(); });
                }
                this.addMsg(chat.el, '\u23F8\uFE0F 协作师已转待机（永不停止值守）：当前轮已挂起，同伴插话/义务出现会自动接活；发送 standby:off 可彻底停止。', 'ai');
                try { Store.addLog('info', chat.id, 'collab-standby-pause', '协作窗点停止→转待机续班（v22 三态）'); } catch (eCp4) {}
                this.updateSendButton(chat.el, chat);
                this.updateMinimap();
                return;
            }
            chat._stopped = true;
            chat._epoch = (chat._epoch || 0) + 1;   // 【循环代次 2026-09-10】停止换代：挂起的重试链醒来即退出，不再借"意外中止重试"复活成僵尸
            chat._dgUserStopped = Date.now(); // 标记：用户主动停止（小狗守卫用来区分"人为停"和"异常停"）
            // 【2026-12-04 delta·收口修复③】服务端主环停止通道接线（fire-and-forget）：
            // 此前普通窗点停止只 abort 前端 HTTP，服务端 agent 主环（50轮×6段续命）无感知
            // 继续烧 token。此处通知服务端登记停止意图，主环下一轮顶部检查后安全退出。
            // 协作窗走上方 v22 待机分支不受影响；失败静默（停止通道是尽力而为，不阻塞 UI）。
            try {
                fetch(DB.BASE_URL + '/api/agent_loop/stop', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ session_id: chat.id || '', box_id: '' }),
                    keepalive: true
                }).catch(function () {});
            } catch (eSrv) {}
            if (chat.abortController) {
                try { chat.abortController.abort(); } catch(e) {}
            }
            // 【前后台统一 2026】对账恢复的 sending（重启续跑/断线接管，本地无循环）：
            // 本地 abort 不够，需同步取消池内 Turn，否则服务器侧会继续跑完
            if (chat._poolReconciled && chat._poolSlotId && typeof DB !== 'undefined') {
                try {
                    fetch(DB.BASE_URL + '/api/chat-pool/slot/' + encodeURIComponent(chat._poolSlotId) +
                          '/cancel', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                       body: JSON.stringify({ turn_id: chat._poolTurnId || '' }) })
                        .catch(function() {});
                } catch(e) {}
                chat._poolReconciled = false;
            }
            chat.isSending = false;
            try { window._notifyWorkStateChange && window._notifyWorkStateChange(); } catch (e) {}
            // 移除 typing 指示器
            if (chat.el) {
                var typings = chat.el.querySelectorAll('.msg.typing');
                typings.forEach(function(t) { t.remove(); });
            }
            // 显示停止消息
            this.addMsg(chat.el, '\u23F9\uFE0F 对话已停止。', 'ai');
            Store.addLog('info', chat.id, 'stop', '用户停止对话');
            this.updateSendButton(chat.el, chat);
            this.updateMinimap();
            // 处理排队消息（含防重复调用守卫）
            // 【修复】如果有排队的用户消息，点击停止当前对话后应立刻发送下一条排队消息：
            //         先解除 _stopped 标志再走 _onSendComplete 的队列分支（该分支原本因
            //         防残留死循环守卫 !chat._stopped 而被跳过），发送后按钮自然回到
            //         「发送中（点击停止当前对话）」状态；期间若用户再次点停止（_stopped
            //         又置 true），则放弃本次队列续发。
            if (chat.queue && chat.queue.length > 0) {
                var self = this;
                chat._stopped = false;
                // 【修复】停止时中止请求会先触发一次 _onSendComplete（置 _sendCompleteCalled=true，
                // 占住收尾守卫约 1 秒）。若在这里同步复位，300ms 等待间隙内旧循环的 catch 错误路径
                // 会再次把它置 true，导致定时器里的续发调用被 `if (_sendCompleteCalled) return` 拦下
                // → 停止后排队消息永远发不出去。故把复位挪进 setTimeout 内部，保证续发必然生效。
                chat._verifyActive = false;
                chat._verifyRoundActive = false;
                Store.addLog('info', chat.id, 'stop', '停止当前对话，队列中有 ' + chat.queue.length + ' 条排队消息，即将发送下一条');
                setTimeout(function() {
                    // 【2026 修复】停止路径置了 _stopped=true，但此续发链不经过 send()（send 里才有复位），
                    // 若不复位，_onSendComplete 的 !chat._stopped 会被拦下 → 停止后排队消息永远发不出
                    chat._stopped = false;
                    if (!chat._stopped) {
                        // 在定时器内复位守卫，避免间隙被旧循环错误路径重新置 true
                        chat._sendCompleteCalled = false;
                        self._onSendComplete(chat.el, chat);
                    }
                }, 300);
            } else {
                this._onSendComplete(chat.el, chat);
            }
        },


        // ===== 发送完成后的处理（处理排队消息）=====
        _onSendComplete: function(box, chat) {
        if (chat._sendCompleteCalled) return;
            chat._sendCompleteCalled = true;
            // 【静默停止救援 2026-12-04 bravo】本轮正常收尾 → 清零救援计数，
            // 让每次会话/每轮都保有完整 2 次救援额度（防止历史累计耗尽后永久失去救援）。
            chat._sgResumeCount = 0;
            var self = this;
            this.flushQueryPin(box, chat);
            chat.isSending = false;
            try { window._notifyWorkStateChange && window._notifyWorkStateChange(); } catch (e) {}
            chat.abortController = null;
            // 【2026-02 修复】工具动画残留兜底：转圈是 infinite 动画，若某些收尾分支漏删
            // .msg.typing（或多条循环链并发时互相覆盖），会出现「任务已结束动画仍在转/连续多行动画」。
            // 收尾时统一强制清除所有残留的 typing 指示行（含工具球、计时器），后续轮次会重建。
            try {
                if (box) {
                    var _leftTypings = box.querySelectorAll('.msg.typing');
                    _leftTypings.forEach(function(t) {
                        if (t._typingInterval) clearInterval(t._typingInterval);
                        if (t._ttRotate) clearInterval(t._ttRotate);
                        t.remove();
                    });
                }
            } catch (e) {}
            // 不在此处重置 chat._stopped，由 sendToModel() 重置
            this.updateSendButton(box, chat);
            self.updateMinimap();
            // 【2026 修复】验证轮被中途打断（用户停止/守卫超时/异常结束）时，把卡住的「⏳ 验证中…」按钮还原为可点的「验证」
            try {
                if (!chat.isSending) {
                    box.querySelectorAll('button').forEach(function(_b) {
                        if (_b.textContent.indexOf('验证中') >= 0) {
                            _b.textContent = '验证';
                            _b.disabled = false;
                            _b.blur(); // 【修复】还原时同样去掉焦点框
                            _b.style.outline = '';
                            _b.style.borderColor = '';
                            _b.style.color = '';
                            _b.style.background = '';
                            _b.style.cursor = '';
                            _b.title = '验证之前一次的任务：立即与 AI 再通话一轮，要求检查 bug 并确认彻底完成';
                        }
                    });
                }
            } catch (e) {}
            // ===== 显示 token 统计信息 =====
            // 【2026 修复】验证轮/继续轮（_verifyRound）结束时不再重复显示「单条/总共」统计，避免出现四条
            if (chat._verifyActive) {
                try { Store.addLog('info', chat.id, 'token-summary-verify', '验证轮结束，不重复显示统计'); } catch(e){}
            } else if (chat._tokenCount && chat._apiCalls && !chat._statsShown) {
                var tokenDuration = chat._tokenStartTime ? Math.round((Date.now() - chat._tokenStartTime) / 1000) : 0;
                // 累计本次耗时
                chat._sessionTotalDuration += tokenDuration;
                var tokenM = (chat._sessionTotalTokens / 1000000).toFixed(1);
                // 计算缓存命中率（按会话累计）
                var cacheDenominator = chat._sessionTotalCacheHitTokens + chat._sessionTotalCacheMissTokens || chat._sessionTotalPromptTokens;
                var cacheRate = cacheDenominator > 0
                    ? Math.round(chat._sessionTotalCacheHitTokens / cacheDenominator * 100)
                    : 0;
                // 显示「单条」和「总共」两组统计（token / 缓存命中率 / 调用次数 / 耗时）
                // ===== 单条（本次任务） =====
                var curCacheDen = chat._cacheHitTokens + chat._cacheMissTokens;
                var curCacheRate = curCacheDen > 0
                    ? Math.round(chat._cacheHitTokens / curCacheDen * 100)
                    : 0;
                var curM = (chat._tokenCount / 1000000).toFixed(1);
                var formatDuration = function(seconds) {
                    seconds = Math.max(0, Math.round(Number(seconds) || 0));
                    var minutes = Math.floor(seconds / 60);
                    var remainingSeconds = seconds % 60;
                    return minutes > 0 ? minutes + '分' + remainingSeconds + '秒' : remainingSeconds + '秒';
                };
                var _T = function(s){ try { return (window.I18N && window.I18N.t) ? window.I18N.t(s) : s; } catch(e){ return s; } };
                var _fmtUnit = function(n, unitKey){
                    // n=数量 unitKey='次'/'分'/'秒'；英文模式下单位翻译（次→calls）
                    var u = _T(unitKey);
                    if (window.I18N && window.I18N.getLang && window.I18N.getLang() === 'en') return ' ' + n + u;
                    return n + u;
                };
                var formatDuration2 = function(seconds){
                    seconds = Math.max(0, Math.round(Number(seconds) || 0));
                    var m = Math.floor(seconds / 60);
                    var s = seconds % 60;
                    if (window.I18N && window.I18N.getLang && window.I18N.getLang() === 'en') {
                        return m > 0 ? m + 'm ' + s + 's' : s + 's';
                    }
                    return m > 0 ? m + '分' + s + '秒' : s + '秒';
                };
                // ===== 合并为一排紧凑显示：单条/总共 =====
                // 中文示例：1.2/2.2M   13/20%缓存   16/32次   1分16秒/2分32秒
                //（前面为本次任务「单条」，斜杠后为整个会话「总共」）
                var fmtDurMin = function(seconds) {
                    seconds = Math.max(0, Math.round(Number(seconds) || 0));
                    var m = Math.floor(seconds / 60);
                    var s = seconds % 60;
                    if (window.I18N && window.I18N.getLang && window.I18N.getLang() === 'en') {
                        return m > 0 ? m + 'm' : s + 's';
                    }
                    return m > 0 ? m + '分' : s + '秒';
                };
                // 时长取整（无前段带秒）：≥1 分只显示整数分钟，<1 分显示秒数
                var fmtDurMinNum = function(seconds) {
                    seconds = Math.max(0, Math.round(Number(seconds) || 0));
                    var m = Math.floor(seconds / 60);
                    var s = seconds % 60;
                    return m > 0 ? String(m) : String(s);
                };
                var combinedInfo;
                if (window.I18N && window.I18N.getLang && window.I18N.getLang() === 'en') {
                    combinedInfo = _T('Turn/Total: ') + curM + '/' + tokenM + 'M  '
                        + curCacheRate + '/' + cacheRate + '% ' + _T('Cache') + '  '
                        + chat._apiCalls + '/' + chat._sessionTotalApiCalls + _T(' calls') + '  '
                        + fmtDurMinNum(tokenDuration) + '/' + fmtDurMin(chat._sessionTotalDuration);
                } else {
                    combinedInfo = curM + '/' + tokenM + 'M   '
                        + curCacheRate + '/' + cacheRate + '%缓存  '
                        + chat._apiCalls + '/' + chat._sessionTotalApiCalls + '次  '
                        + fmtDurMinNum(tokenDuration) + '/' + formatDuration2(chat._sessionTotalDuration);
                }
                // 彩色排版：前缀「统计:」，数字与单位微差配色（数字亮、单位柔和、标签更柔）
                var _isLight = false;
                try { _isLight = (document.documentElement.getAttribute('data-theme') === 'light' || document.body.getAttribute('data-theme') === 'light'); } catch(e){}
                var _stNum = _isLight ? 'color:#1e3a5f;' : 'color:#a8c7f0;',   // shu zi
                    _stUnit = _isLight ? 'color:#3d5a80;' : 'color:#7e93ad;',  // dan wei
                    _stLabel = (_isLight ? 'color:#4a6076;opacity:.9;' : 'color:#6b7d94;opacity:.85;'),
                    _stLabel2 = (_isLight ? 'color:#4a6076;opacity:.85;' : 'color:#6b7d94;opacity:.8;');
                var _stSeg = function(num, unit) {
                    return '<span style="' + _stNum + '">' + num + '</span><span style="' + _stUnit + '">' + unit + '</span>';
                };
                var combinedHtml;
                if (window.I18N && window.I18N.getLang && window.I18N.getLang() === 'en') {
                    combinedHtml = '<span style="' + _stLabel2 + '">' + _T('Turn/Total: ') + '</span>'
                        + _stSeg(curM, '') + '<span style="' + _stUnit + '">/</span>' + _stSeg(tokenM, 'M') + '  '
                        + _stSeg(curCacheRate, '') + '<span style="' + _stUnit + '">/</span>' + _stSeg(cacheRate, '% ') + '<span style="' + _stLabel + '">' + _T('Cache') + '</span>  '
                        + _stSeg(chat._apiCalls, '') + '<span style="' + _stUnit + '">/</span>' + _stSeg(chat._sessionTotalApiCalls, '') + '<span style="' + _stLabel + '">' + _T(' calls') + '</span>  '
                        + '<span style="' + _stNum + '">' + fmtDurMinNum(tokenDuration) + '</span><span style="' + _stUnit + '">/</span><span style="' + _stNum + '">' + fmtDurMin(chat._sessionTotalDuration) + '</span>';
                } else {
                    combinedHtml = '<span style="' + _stLabel2 + '">统计:</span>'
                        + _stSeg(curM, '') + '<span style="' + _stUnit + '">/</span>' + _stSeg(tokenM, 'M') + '  '
                        + _stSeg(curCacheRate, '') + '<span style="' + _stUnit + '">/</span>' + _stSeg(cacheRate, '%') + '<span style="' + _stLabel + '">缓存</span>  '
                        + _stSeg(chat._apiCalls, '') + '<span style="' + _stUnit + '">/</span>' + _stSeg(chat._sessionTotalApiCalls, '') + '<span style="' + _stLabel + '">次</span>  '
                        + '<span style="' + _stNum + '">' + fmtDurMinNum(tokenDuration) + '</span><span style="' + _stUnit + '">/</span><span style="' + _stNum + '">' + formatDuration2(chat._sessionTotalDuration) + '</span>';
                }
                try {
                    // 统计行居中：仍走 addMsg（保留欢迎清理/滚底/消息持久化），仅对返回的 div 加右对齐样式
                    var sdiv = self.addMsg(box, combinedInfo, 'info');
                    if (sdiv) {
                        // 统计行强制居中（兼容 flex 容器justify-content等布局，避免被父级对齐规则覆盖）
                        sdiv.style.setProperty('display', 'block', 'important');
                        sdiv.style.setProperty('width', '100%', 'important');
                        sdiv.style.setProperty('text-align', 'center', 'important');
                        sdiv.style.setProperty('margin', '0 auto', 'important');
                        sdiv.style.setProperty('float', 'none', 'important');
                        sdiv.style.setProperty('align-self', 'stretch', 'important');
                        sdiv.style.boxSizing = 'border-box';
                        sdiv.innerHTML = combinedHtml;
                    }
                } catch(eParse){ console.debug("[send-status] 统计信息组装失败(降级为info消息)", eParse); try { self.addMsg(box, combinedInfo, 'info'); } catch(e2){} }
                chat._statsShown = true; // 标记本轮已显示，验证轮/后续完成不再重复
                try { Store.addLog('info', chat.id, 'token-summary', combinedInfo); } catch(e){}
                // 保存到数据库（会话累计 → nodes 表持久化，跨刷新保留）
                try {
                    if (typeof Store !== 'undefined' && Store.saveChatBox) {
                        Store.saveChatBox(chat);
                    }
                } catch(e) {
                    console.warn('[Agent] session totals persistence to node failed:', e);
                }
                try {
                    // 任务完成率仅在 task_complete 的终止处记录；此处只保留会话累计数据在节点中，
                    // 避免每次模型请求被误计为一条 success=0 的失败任务。
                } catch(e) {
                    console.warn('[Agent] token stats persistence failed:', e);
                }
            }
            // 【中途插话不停止】终局残留同步消费：残留插话先转排队补发（📌可见性标注），再走下方排队续发
            if (typeof InjectBus !== 'undefined' && InjectBus.size(chat) > 0) {
                try { InjectBus.drainToQueueOnFinish(chat, box); } catch (e) {}
            }
            // 如果有排队消息，处理下一条
            // 【2026 修复】用户刚点过"停止"时不自动发送排队消息，防止残留死循环被再次拉起
            // 【v6.3 修复②】停止后插话补发被吞根因：无队列的停止分支遗留 _stopped=true，
            // 本守卫把 InjectBus.drainToQueueOnFinish 转出的插话补发（📌插话补发）永久拦截
            // → 协作 wait 打断时用户插话石沉大海。放行规则：队首是插话补发
            // （_injectRelay=用户插话 / _guardInject=守卫注入，均为「必须响应」指令）
            // 时即使 _stopped 也放行；普通排队消息仍不自动发（防残留死循环语义不变）
            var _qHeadInject = !!(chat.queue[0] && (chat.queue[0]._injectRelay || chat.queue[0]._guardInject));
            if (chat.queue.length > 0 && (!chat._stopped || _qHeadInject)) {
                var nextItem = chat.queue.shift();
                this.renderQueue(box, chat);
                // 【修复】取出排队消息后立即恢复「发送中」状态：
                // 避免在 300ms 延迟间隙内，发送按钮闪回空闲（发送图标）、
                // 导航小地图方框脱离工作状态。sendToModel 会重新接管状态。
                chat.isSending = true;
                try { window._notifyWorkStateChange && window._notifyWorkStateChange(); } catch (e) {}
                chat.abortController = null;
                this.updateSendButton(box, chat);
                self.updateMinimap();
                // 延迟一点再发送，避免动画冲突
                setTimeout(function() {
                    // 【修复】排队消息出队发送时注入最新项目上下文（入队时只存了纯文本）
                    var _qText = nextItem.text;
                    try {
                        if (typeof self._buildContextPrefix === 'function') {
                            var _qp = self._buildContextPrefix(chat, nextItem.text);
                            if (_qp) _qText = _qText + '\n\n' + _qp; // 【修复 2026-11-22】与主发送路径后置格式统一（原前置拼接会导致剥离器漏剥）
                        }
                    } catch (e) {}
                    self.addMsg(box, _qText, 'user', chat.modelId);
                    // 【增强】排队消息带图：出队后把图片渲染进用户气泡并附到 history
                    var _qUserContent = _qText;
                    if (nextItem.images && nextItem.images.length) {
                        try {
                            var _qBody = box.querySelector('.chatbox-body');
                            var _qLastUser = _qBody ? _qBody.lastElementChild : null;
                            if (_qLastUser && _qLastUser.classList.contains('user')) {
                                var _qImgWrap = document.createElement('span');
                                _qImgWrap.className = 'msg-user-imgs';
                                _qImgWrap.style.cssText = 'display:flex;flex-wrap:wrap;gap:6px;margin-top:6px;';
                                for (var _qi = 0; _qi < nextItem.images.length; _qi++) {
                                    (function(_url) {
                                        var _im = document.createElement('img');
                                        _im.src = _url;
                                        _im.alt = '图片';
                                        _im.style.cssText = 'max-width:180px;max-height:180px;width:auto;height:auto;border-radius:8px;cursor:zoom-in;object-fit:contain;border:1px solid rgba(255,255,255,.15);';
                                        _im.addEventListener('click', function(e) {
                                            e.stopPropagation();
                                            if (typeof App._openImageLightbox === 'function') App._openImageLightbox(_url);
                                        });
                                        _qImgWrap.appendChild(_im);
                                    })(nextItem.images[_qi].dataUrl);
                                }
                                _qLastUser.insertBefore(_qImgWrap, _qLastUser.querySelector('.msg-copy-btn') || _qLastUser.firstChild.nextSibling);
                            }
                        } catch (e) {}
                        var _qParts = [];
                        for (var _qj = 0; _qj < nextItem.images.length; _qj++) {
                            _qParts.push({ type: 'image_url', image_url: { url: nextItem.images[_qj].dataUrl } });
                        }
                        if (nextItem.audio) _qParts.push(nextItem.audio);
                        if (_qText) _qParts.push({ type: 'text', text: _qText });
                        _qUserContent = _qParts;
                    } else if (nextItem.audio) {
                        var _qAparts = [nextItem.audio];
                        if (_qText) _qAparts.push({ type: 'text', text: _qText });
                        _qUserContent = _qAparts;
                    }
                    self.showQueryPin(box, nextItem.text);
                    self.updateChatTitle(box, nextItem.text);
                    chat.history.push({ role: 'user', content: _qUserContent, _guardInject: !!nextItem._guardInject, _verifyRound: !!nextItem._multiVerify, _mvRound: nextItem._mvRound || 0, _mvFinal: !!nextItem._mvFinal });
                    Store.addLog('info', chat.id, 'queue-send', '排队消息已发送: ' + nextItem.text.substring(0, 80));
                    self.sendToModel(box, chat);
                }, 300);
                // 【多轮验证·终审轮】终审总结发出后，在本对话追加一条用户消息 + 开新对话独立终审
                try {
                    if (nextItem._multiVerify && nextItem._mvRound >= 3 && typeof self._mvFinalize === 'function') {
                        self._mvFinalize(box, chat);
                    }
                } catch (e) { console.warn('[multi-verify] finalize fail:', e); }
            }
            // 【2026 修复】任务终结（完成/失败/停止/异常）时清除验证轮标记：
            // 残留的 _verifyActive/_verifyRoundActive 会让下一次「自检 / 审核员 / 继续」
            // 被误判为"当前对话正在运行"而拒绝发起（明明空闲却报错的根因之一）。
            // 注意：放在 token 统计之后，避免影响上方"验证轮结束不重复显示统计"的判定。
            chat._verifyActive = false;
            chat._verifyRoundActive = false;
            chat._verifyBubbleShown = false;
            // 【已移除自动验证】不再自动触发二次/三次验证轮，验证改为用户手动点击按钮发起
            // 延迟重置守卫标志，允许下次发送完成时再次调用
            setTimeout(function() {
                chat._sendCompleteCalled = false;
            }, 1000);
        },

        // ===== 渲染排队区域 =====
        renderQueue: function(box, chat) {
            var self = this;
            var queueEl = box.querySelector('.chatbox-queue');
            if (!queueEl) return;
            if (chat.queue.length === 0) {
                queueEl.style.display = 'none';
                queueEl.innerHTML = '';
                return;
            }
            queueEl.style.display = 'block';
            var html = '<div class="queue-header">\u{1F4DD} 排队消息 (' + chat.queue.length + ')</div>';
            for (var i = 0; i < chat.queue.length; i++) {
                var item = chat.queue[i];
                var preview = item.text.length > 60 ? item.text.substring(0, 60) + '…' : item.text;
                var _qImgTag = (item.images && item.images.length) ? ' <span style="opacity:.8">🖼️×' + item.images.length + '</span>' : '';
                html += '<div class="queue-item" draggable="true" data-qid="' + item.id + '">' +
                    '<span class="queue-num">' + (i + 1) + '</span>' +
                    '<span class="queue-text" title="点击编辑">' + self.escapeHtmlQueue(preview) + _qImgTag + '</span>' +
                    '<button class="queue-inject" data-qid="' + item.id + '" title="直接插入：不新建对话，消息立即进入当前对话（对话空闲时马上发送；运行中则在下一次工具调用边界作为插话注入）"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 8v8M8 12h8"/></svg></button>' +
                    '<button class="queue-relay" data-qid="' + item.id + '" title="立即接力：新建对话处理这条消息"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M13 2 4.5 13.5h6L11 22l8.5-11.5h-6L13 2z"/></svg></button>' +
                    '<button class="queue-edit" data-qid="' + item.id + '" title="编辑"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 3l4 4L8 20l-5 1 1-5L17 3z"/></svg></button>' +
                    '<button class="queue-delete" data-qid="' + item.id + '" title="删除"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14"/></svg></button>' +
                    '</div>';
            }
            queueEl.innerHTML = html;

            // 绑定编辑按钮
            queueEl.querySelectorAll('.queue-edit').forEach(function(btn) {
                btn.addEventListener('click', function(e) {
                    e.stopPropagation();
                    var qid = this.getAttribute('data-qid');
                    self.editQueueItem(box, chat, qid);
                });
            });
            // ⚡接力按钮：新建对话处理这条排队消息
            queueEl.querySelectorAll('.queue-relay').forEach(function(btn) {
                btn.addEventListener('click', function(e) {
                    e.stopPropagation();
                    var qid = this.getAttribute('data-qid');
                    self.queueRelayItem(box, chat, qid);
                });
            });
            // ⊕直接插入按钮：经 InjectBus 入当前对话插话队列（下一次工具调用边界注入，不新建对话）
            queueEl.querySelectorAll('.queue-inject').forEach(function(btn) {
                btn.addEventListener('click', function(e) {
                    e.stopPropagation();
                    var qid = this.getAttribute('data-qid');
                    self.queueInjectItem(box, chat, qid);
                });
            });
            // 绑定删除按钮
            queueEl.querySelectorAll('.queue-delete').forEach(function(btn) {
                btn.addEventListener('click', function(e) {
                    e.stopPropagation();
                    var qid = this.getAttribute('data-qid');
                    self.deleteQueueItem(box, chat, qid);
                });
            });
            // 绑定文本点击编辑
            queueEl.querySelectorAll('.queue-text').forEach(function(span) {
                span.addEventListener('click', function(e) {
                    e.stopPropagation();
                    var qid = this.parentNode.getAttribute('data-qid');
                    self.editQueueItem(box, chat, qid);
                });
            });
        },

        /* 【直接插入 2026-12-02·charlie】排队消息 → 当前对话：不新建对话。
           【2026-12-03 修复"点击没效果"】原版无论对话是否在跑都只入 InjectBus（chat._injectQueue），
           而该队列的唯一消费者在 agent-02-loop-core 的工具边界（仅运行中对话会经过）——
           空闲对话永远无人消费，点击后既无气泡也无模型调用，用户视角=没效果。
           现改为三态：
           ① chat.isSending=true（运行中）→ InjectBus.enqueue（下一次工具调用边界注入，不打断运行），
              并在对话流加一条可见提示气泡，用户能立刻看到插入成功；
           ② 空闲对话 → 出队 + 气泡 + push history + sendToModel，作为普通消息立即发送（等价手动发送）；
           ③ 同窗注入成功后先 splice 出队再渲染（防排队区留复制件造成一次点击双发）。 */
        queueInjectItem: function(box, chat, qid) {
            var self = this;
            var idx = -1;
            for (var i = 0; i < chat.queue.length; i++) {
                if (chat.queue[i].id === qid) { idx = i; break; }
            }
            if (idx < 0) { self.toastQueueOper('未找到该排队消息', false); return; }
            var item = chat.queue[idx];
            var text = String(item.text || '').trim();
            if (!text && !(item.images && item.images.length)) { self.toastQueueOper('排队消息为空，无法插入', false); return; }
            /* 【插话支持粘贴图片 2026-12-03·delta】排队消息带图时图片随插话入队（旧版只留文字提示，图片被丢弃）。
               InjectBus.enqueue 第三参 {images}，消费点以 image_url 分节注入模型 */
            var _injImgs = (item.images && item.images.length) ? item.images.slice() : [];
            /* 【2026-12-03 修复·bravo】出队时机改造（先入队成功再出队，防静默丢失；alpha 交叉审查发现）：
               旧版两路径开头先 splice 出队，运行中路径若 InjectBus.enqueue 失败（异常/false），
               消息已从排队区消失但从未进插话队列=静默丢失。现改为：运行中先 enqueue、成功才出队，
               失败则排队项原位保留可重试；空闲路径出队后照旧直接发送。 */
            if (chat.isSending) {
                /* ① 运行中：经 InjectBus 入插话队列，下一次工具调用边界由 agent-02-loop-core 注入 */
                var ok = false;
                try {
                    ok = !!(typeof InjectBus !== 'undefined' && InjectBus.enqueue(chat, text, { images: _injImgs }));
                } catch (e) { ok = false; }
                if (!ok) {
                    /* 入队失败：排队队列未动、消息原位保留可重试（enqueue 未消费任何东西） */
                    self.toastQueueOper('插入失败：InjectBus 不可用（排队消息已保留）', false);
                    return;
                }
                /* 入队成功，此时才出队+持久化+重渲染（防排队区留复制件造成一次点击双发） */
                chat.queue.splice(idx, 1);
                try { if (typeof Store !== 'undefined' && Store.saveChatBox) Store.saveChatBox(chat, true); } catch (eS) {}
                self.renderQueue(box, chat);
                /* 可见反馈：对话流提示气泡 + toast（保持 2026-12-03 修复的运行中反馈不回退） */
                try {
                    var _visText = '⚡ 已插入：' + (text || '[图片 x' + _injImgs.length + ']');
                    if (typeof App !== 'undefined' && App.addMsg) App.addMsg(box, _visText, 'info', chat.modelId);
                } catch (e) {}
                self.toastQueueOper('已直接插入当前对话，将在下一次工具调用时注入', true);
                try { Store.addLog('info', chat.id, 'queue-inject', '排队消息直接插入插话队列(运行中): ' + text.substring(0, 80)); } catch (e) {}
            } else {
                /* ② 空闲：先出队再直接发送（立即进入对话，等价手动发送，不再依赖运行边界） */
                chat.queue.splice(idx, 1);
                try { if (typeof Store !== 'undefined' && Store.saveChatBox) Store.saveChatBox(chat, true); } catch (eQ) {}
                self.renderQueue(box, chat);
                try {
                    chat.isSending = true;
                    try { window._notifyWorkStateChange && window._notifyWorkStateChange(); } catch (eN) {}
                    try { self.updateSendButton(box, chat); } catch (eU) {}
                    setTimeout(function() {
                        try {
                            var _raw = text;
                            try {
                                if (typeof App !== 'undefined' && App._buildContextPrefix) {
                                    var _qp = App._buildContextPrefix(chat, text);
                                    if (_qp) _raw = _raw + '\n\n' + _qp;
                                }
                            } catch (eC) {}
                            if (text) self.addMsg(box, _raw, 'user', chat.modelId);
                            var _userContent = _raw;
                            if (_injImgs.length) {
                                var _parts = [];
                                for (var _pi = 0; _pi < _injImgs.length; _pi++) _parts.push({ type: 'image_url', image_url: { url: _injImgs[_pi].dataUrl } });
                                if (item.audio) _parts.push(item.audio);
                                if (_raw) _parts.push({ type: 'text', text: _raw });
                                _userContent = _parts;
                            } else if (item.audio) {
                                var _aparts = [item.audio];
                                if (_raw) _aparts.push({ type: 'text', text: _raw });
                                _userContent = _aparts;
                            }
                            chat.history.push({ role: 'user', content: _userContent });
                            self.showQueryPin(box, text);
                            self.updateChatTitle(box, text);
                            try { Store.addLog('info', chat.id, 'queue-inject', '排队消息直接插入并发送(空闲): ' + text.substring(0, 80)); } catch (eL) {}
                            self.sendToModel(box, chat);
                        } catch (eS) {
                            try { chat.isSending = false; self.updateSendButton(box, chat); } catch (eI) {}
                            self.toastQueueOper('插入失败：' + (eS && eS.message ? eS.message : '发送异常'), false);
                        }
                    }, 300);
                } catch (eO) {
                    try { chat.isSending = false; } catch (eI2) {}
                    self.toastQueueOper('插入失败：' + (eO && eO.message ? eO.message : '异常'), false);
                }
            }
        },


        // ===== 编辑排队消息 =====
        editQueueItem: function(box, chat, qid) {
            var self = this;
            var item = null;
            for (var i = 0; i < chat.queue.length; i++) {
                if (chat.queue[i].id === qid) { item = chat.queue[i]; break; }
            }
            if (!item) return;
            var queueEl = box.querySelector('.chatbox-queue');
            var itemEl = queueEl.querySelector('[data-qid="' + qid + '"]');
            if (!itemEl) return;
            // 替换为编辑模式
            itemEl.innerHTML =
                '<span class="queue-num">\u270F\uFE0F</span>' +
                '<input class="queue-edit-input" type="text" value="' + self.escapeHtmlQueue(item.text).replace(/"/g, '&quot;') + '" />' +
                '<button class="queue-save" data-qid="' + qid + '" title="保存">\u2713</button>' +
                '<button class="queue-cancel" data-qid="' + qid + '" title="取消">\u2715</button>';
            var inputEl = itemEl.querySelector('.queue-edit-input');
            if (inputEl) {
                inputEl.focus();
                inputEl.select();
                // Enter 保存
                inputEl.addEventListener('keydown', function(e) {
                    if (e.key === 'Enter') {
                        e.preventDefault();
                        var newText = inputEl.value.trim();
                        if (newText) {
                            item.text = newText;
                        }
                        self.renderQueue(box, chat);
                    } else if (e.key === 'Escape') {
                        self.renderQueue(box, chat);
                    }
                });
            }
            // 保存按钮
            var saveBtn = itemEl.querySelector('.queue-save');
            if (saveBtn) {
                saveBtn.addEventListener('click', function(e) {
                    e.stopPropagation();
                    var newText = inputEl.value.trim();
                    if (newText) {
                        item.text = newText;
                    }
                    self.renderQueue(box, chat);
                });
            }
            // 取消按钮
            var cancelBtn = itemEl.querySelector('.queue-cancel');
            if (cancelBtn) {
                cancelBtn.addEventListener('click', function(e) {
                    e.stopPropagation();
                    self.renderQueue(box, chat);
                });
            }
        },

        // ===== ⚡排队消息接力：新建对话处理这条排队消息 =====
        // 点击后弹自绘确认提示（非 Windows confirm），确认后：
        //   立刻新建对话框 → 注入原对话全部历史 + 该条排队内容 → 立即发送 → 删除该排队任务
        queueRelayItem: function(box, chat, qid) {
            var self = this;
            var item = null;
            for (var i = 0; i < chat.queue.length; i++) {
                if (chat.queue[i].id === qid) { item = chat.queue[i]; break; }
            }
            if (!item) return;

            var preview = item.text.length > 60 ? item.text.substring(0, 60) + '…' : item.text;
            var overlay = document.createElement('div');
            overlay.style.cssText = 'position:fixed;inset:0;z-index:100001;background:rgba(0,0,0,.45);display:flex;align-items:center;justify-content:center;font-family:system-ui,sans-serif;';
            var _esc = function(s) { return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'); };
            overlay.innerHTML =
                '<div style="background:var(--panel,#1e1e2e);color:var(--text,#e8e8f0);border:1px solid var(--border,#3a3a4a);border-radius:12px;box-shadow:0 12px 40px rgba(0,0,0,.5);padding:20px 22px;min-width:340px;max-width:460px;">' +
                '<div style="font-size:15px;font-weight:600;margin-bottom:6px;">\u26A1 接力排队消息到新对话</div>' +
                '<div style="font-size:13px;opacity:.8;margin-bottom:10px;">消息：' + _esc(preview) + '</div>' +
                '<div style="font-size:12px;opacity:.65;margin-bottom:14px;line-height:1.6;">将立刻新建一个对话框，把本对话之前的内容（全部历史）发给它，这条排队消息作为新问题交给它处理；确认后该排队任务会从队列中删除，本对话不受影响。</div>' +
                '<div style="display:flex;gap:10px;justify-content:flex-end;">' +
                '<button data-act="cancel" style="padding:8px 16px;border-radius:8px;border:1px solid var(--border,#3a3a4a);background:transparent;color:inherit;font-size:13px;cursor:pointer;">取消</button>' +
                '<button data-act="ok" style="padding:8px 16px;border-radius:8px;border:1px solid var(--border,#3a3a4a);background:var(--accent,#4a6cf7);color:#fff;font-size:13px;cursor:pointer;">\u26A1 确认接力</button>' +
                '</div></div>';
            function close() { try { overlay.remove(); } catch (e) {} }
            overlay.addEventListener('click', function(e) {
                var btn = e.target.closest ? e.target.closest('button[data-act]') : null;
                if (!btn) { if (e.target === overlay) close(); return; }
                close();
                if (btn.dataset.act !== 'ok') return;

                // 1. 立刻新建对话框（继承模型，位置偏移）
                var srcModelId = chat.modelId;
                var r = box.getBoundingClientRect();
                var newBox = null;
                try { newBox = App.createChatBox(Math.round(r.right + 50), Math.round(r.top + 50), srcModelId); } catch (err) {} /* 【2026-11-30 用户令「并排至少50px」原重叠+46 → 源窗右缘外50px */
                if (!newBox) { self._showQueueRelayToast(box, '新建对话失败（可能达到画布上限）'); return; }
                try {
                    if (chat._modelIdOverride) newBox._modelIdOverride = chat._modelIdOverride;
                    if (chat._reasoningEffort) newBox._reasoningEffort = chat._reasoningEffort;
                } catch (e2) {}
                if (newBox.el) newBox = newBox.el;

                // 2. 构建 prompt：之前的内容（全部历史）+ 新问题（排队消息）
                var h = (chat && Array.isArray(chat.history)) ? chat.history : [];
                var lines = [];
                lines.push('===== \u{1F504} 排队接力（你继承原对话全部上下文）=====');
                lines.push('以下【原对话完整记录】是此前全部沟通内容，请视为你自己经历过的对话：');
                lines.push('');
                for (var j = 0; j < h.length; j++) {
                    var m = h[j];
                    if (!m || !m.role) continue;
                    if (m.role === 'tool' || m.role === '_thinking') continue;
                    var who = m.role === 'user' ? '用户' : 'AI';
                    var t = (typeof m.content === 'string') ? m.content : (m.content ? JSON.stringify(m.content) : '');
                    if (!t) continue;
                    if (t.length > 4000) t = t.substring(0, 4000) + '…[已截断]';
                    lines.push('【' + who + '】' + t);
                    lines.push('');
                }
                lines.push('===== 接力记录结束 =====');
                lines.push('');
                lines.push('【本次新问题】（请直接处理，不要重复已完成的工作）：');
                lines.push(item.text);
                var prompt = lines.join('\n');

                // 3. 等新对话就绪后立即发送
                var attempts = 0;
                (function trySend() {
                    attempts++;
                    var newChat = null;
                    for (var k = 0; k < (App.chatBoxes || []).length; k++) {
                        if (App.chatBoxes[k].id === newBox.id) { newChat = App.chatBoxes[k]; break; }
                    }
                    if (newChat && !newChat.isSending && attempts < 20) {
                        try {
                            App.addMsg(newBox, item.text, 'user', newChat.modelId);
                        } catch (e3) {}
                        newChat.history.push({ role: 'user', content: prompt });
                        try { App.updateChatTitle(newBox, '\u26A1 ' + (chat.el && chat.el.querySelector('.title') ? chat.el.querySelector('.title').textContent : '排队接力') + ' · 接力'); } catch (e5) {}
                        App.sendToModel(newBox, newChat);
                        try { App.activate(newBox); } catch (e6) {}

                        // 4. 从排队队列删除该任务
                        for (var d = 0; d < chat.queue.length; d++) {
                            if (chat.queue[d].id === qid) { chat.queue.splice(d, 1); break; }
                        }
                        self.renderQueue(box, chat);
                        try { Store.addLog('info', chat.id, 'queue-relay', '排队消息已接力到新对话 [' + newBox.id + ']: ' + item.text.substring(0, 80)); } catch (e7) {}
                        self._showQueueRelayToast(box, '\u26A1 已接力到新对话：历史内容 + 该条消息已发送，排队任务已删除');
                    } else if (attempts < 20) {
                        setTimeout(trySend, 300);
                    } else {
                        self._showQueueRelayToast(box, '接力启动超时，排队任务保留，可重试');
                    }
                })();
            });
            document.body.appendChild(overlay);
        },

        // ⚡接力用的轻提示（自绘，不用 Windows confirm/alert）
        _showQueueRelayToast: function(box, msg) {
            try {
                var t = document.createElement('div');
                t.textContent = msg;
                t.style.cssText = 'position:fixed;top:18px;left:50%;transform:translateX(-50%);z-index:100002;background:var(--panel,#1e1e2e);color:var(--text,#e8e8f0);border:1px solid var(--border,#3a3a4a);border-radius:8px;padding:10px 18px;font-size:13px;box-shadow:0 8px 24px rgba(0,0,0,.4);font-family:system-ui,sans-serif;';
                document.body.appendChild(t);
                setTimeout(function() { try { t.remove(); } catch (e) {} }, 3000);
            } catch (e) { console.log('[QueueRelay]', msg); }
        },

        // ===== 删除排队消息 =====
        deleteQueueItem: function(box, chat, qid) {
            for (var i = 0; i < chat.queue.length; i++) {
                if (chat.queue[i].id === qid) {
                    chat.queue.splice(i, 1);
                    break;
                }
            }
            this.renderQueue(box, chat);
            Store.addLog('info', chat.id, 'queue-delete', '排队消息已删除');
        },

        // ===== HTML 转义（排队用）=====
        escapeHtmlQueue: function(text) {
            if (!text) return '';
            var div = document.createElement('div');
            div.textContent = text;
            return div.innerHTML;
        },

        /**
     * 构建发送给大模型的上下文（本地 history 保留全部，这里只取精简版）
     * 1. 过滤掉 _thinking 消息（思考过程不发给模型）
     * 2. 过滤掉 tool role（工具结果不发给模型）
     * 3. 只保留最近3轮（3个user + 对应assistant回复）
     */
    // ===== 获取项目记忆（用于首条消息注入，给 AI 快速背景） =====
    _getProjectMemory: function(pid) {
        if (!pid) return '';
        try {
            var mem = '';
            // 1. 从 App._projAllProjects 读取（远程加载的项目数据，含 memory_text）
            if (typeof App !== 'undefined' && App._projAllProjects && App._projAllProjects.length) {
                for (var i = 0; i < App._projAllProjects.length; i++) {
                    if (String(App._projAllProjects[i].id) === String(pid)) {
                        mem = App._projAllProjects[i].memory_text || '';
                        break;
                    }
                }
            }
            // 2. 兜底：从 Store.data.projects 读取（本地离线数据）
            if (!mem && typeof Store !== 'undefined' && Store.data && Store.data.projects) {
                for (var j = 0; j < Store.data.projects.length; j++) {
                    if (String(Store.data.projects[j].id) === String(pid)) {
                        mem = Store.data.projects[j].memory_text || '';
                        break;
                    }
                }
            }
            // 【缓存优化】去掉"生成时间"等易变行：时间戳一旦刷新会导致 system 前缀逐字节变化，
            // 使其后所有消息的 prompt cache 全部失效。时间只在存储端记录，不再注入请求。
            return mem ? String(mem).trim()
                .replace(/^\s*生成时间[:：].*$/gm, '')
                .replace(/\n{3,}/g, '\n\n')
                .trim() : '';
        } catch (e) {
            return '';
        }
    },
});
;

/* ==== app-queue-drag.js ==== */
/* ============================================================
   队列拖拽排序 & 跨对话队列转移（chatbox-queue）
   - 同一对话队列内：拖拽排队项重新排序（改变下一步任务分配顺序）
   - 跨对话：拖到另一个对话窗口上方 → 目标队列追加到队尾
   - 动画：拖起倾斜浮起、飞入幽灵卡、目标对话呼吸描边、落位闪光、收到项划入
   ============================================================ */
(function () {
    'use strict';

    var state = {
        chat: null,        // 拖拽起点对话对象
        box: null,         // 拖拽起点 .chatbox
        qid: null,
        item: null,
        fromIndex: -1,
        targetBox: null,   // 当前悬停的目标对话（跨对话时）
        targetChat: null,
        ghost: null,
        ghostTick: 0,
        sourceEl: null,    // 源排队项元素
        overQueueEl: null, // 当前悬停的队列容器（同队列排序用）
        dropIndex: -1      // 同队列排序落点
    };

    function findChatByBox(box) {
        if (!window.App || !App.chatBoxes) return null;
        for (var i = 0; i < App.chatBoxes.length; i++) {
            if (App.chatBoxes[i] && App.chatBoxes[i].el === box) return App.chatBoxes[i];
        }
        return null;
    }

    function toast(msg) {
        try { if (window.App && typeof App.toast === 'function') { App.toast(msg); return; } } catch (e) {}
        try { if (typeof App !== 'undefined' && App._showQueueRelayToast) { App._showQueueRelayToast(null, msg); return; } } catch (e2) {}
        try { console.log('[QueueDrag]', msg); } catch (e3) {}
    }

    function persistChat(chat) {
        try {
            if (window.API && typeof API.updateChat === 'function') API.updateChat(chat);
            else if (typeof Store !== 'undefined' && typeof Store.addLog === 'function') Store.addLog('info', chat.id, 'queue-reorder', '队列变更(拖拽)');
        } catch (e) {}
    }

    function refreshStatusDot(chat) {
        try { if (typeof App.updateStatusDot === 'function') App.updateStatusDot(chat); } catch (e) {}
    }

    /* ================= 动画工具 ================= */

    // 飞行幽灵卡：拖拽时跟随光标的小卡片
    function makeGhost(item) {
        var preview = (item && item.text ? String(item.text) : '').substring(0, 48);
        var g = document.createElement('div');
        g.className = 'qdrag-ghost';
        var num = document.createElement('span');
        num.className = 'qdrag-ghost-num';
        num.textContent = '\u{1F4E8}';
        var txt = document.createElement('span');
        txt.className = 'qdrag-ghost-text';
        txt.textContent = preview;
        g.appendChild(num);
        g.appendChild(txt);
        document.body.appendChild(g);
        return g;
    }

    function moveGhost(x, y) {
        if (!state.ghost) return;
        // 隔帧更新（~30fps）足够顺滑且省性能
        state.ghostTick = (state.ghostTick + 1) % 2;
        if (state.ghostTick !== 0) return;
        state.ghost.style.left = x + 'px';
        state.ghost.style.top = y + 'px';
        var tilt = Math.max(-8, Math.min(8, (x - (state._lx == null ? x : state._lx)) * 0.6));
        state.ghost.style.transform = 'translate(-50%,-110%) rotate(' + tilt + 'deg)';
        state._lx = x;
    }

    function clearGhost() {
        if (!state.ghost) return;
        var g = state.ghost;
        state.ghost = null;
        state._lx = null;
        try {
            g.classList.add('qdrag-ghost-out');
            setTimeout(function () { try { g.remove(); } catch (e) {} }, 240);
        } catch (e) {}
    }

    // 目标对话呼吸描边 + 顶部横幅提示
    function markDropTarget(box, chat, on) {
        if (!box) return;
        try {
            box.classList.toggle('qdrag-drop-target', !!on);
            var bar = box.querySelector('.qdrag-target-bar');
            if (on) {
                if (!bar) {
                    bar = document.createElement('div');
                    bar.className = 'qdrag-target-bar';
                    box.appendChild(bar);
                }
                var cnt = chat && chat.queue ? chat.queue.length : 0;
                bar.textContent = '\u{1F4E8} 松手放入该队友的排队 · 当前 ' + cnt + ' 条 · 落入队尾';
            } else if (bar) {
                bar.remove();
            }
        } catch (e) {}
    }

    function clearDropTarget() {
        if (state.targetBox) {
            markDropTarget(state.targetBox, null, false);
            state.targetBox = null;
            state.targetChat = null;
        }
    }

    // 排队项落位闪光
    function flashItem(itemEl) {
        if (!itemEl) return;
        try {
            itemEl.classList.add('qdrag-land');
            setTimeout(function () { try { itemEl.classList.remove('qdrag-land'); } catch (e) {} }, 650);
        } catch (e) {}
    }

    // 跨对话落位：目标队列里新增项做划入动画（按 qid 找到 DOM）
    function animateIncoming(qid) {
        try {
            var el = document.querySelector('.chatbox-queue .queue-item[data-qid="' + qid + '"]');
            if (el) {
                el.classList.add('qdrag-incoming');
                setTimeout(function () { try { el.classList.remove('qdrag-incoming'); } catch (e) {} }, 700);
            }
        } catch (e) {}
    }

    // 对话框整体脉冲（表示接收成功）
    function pulseBox(box) {
        if (!box) return;
        try {
            box.classList.add('qdrag-pulse');
            setTimeout(function () { try { box.classList.remove('qdrag-pulse'); } catch (e) {} }, 500);
        } catch (e) {}
    }

    /* ================= 同队列排序 ================= */

    function reorderSameQueue(dragEvt) {
        var chat = state.chat, box = state.box;
        if (!chat || !box) return;
        var queueEl = box.querySelector('.chatbox-queue');
        if (!queueEl) return;
        var itemEls = queueEl.querySelectorAll('.queue-item');
        var insertBefore = null;
        for (var i = 0; i < itemEls.length; i++) {
            var r = itemEls[i].getBoundingClientRect();
            var cy = r.top + r.height / 2;
            if (dragEvt.clientY < cy) { insertBefore = itemEls[i]; break; }
        }
        var newIndex = insertBefore
            ? Array.prototype.indexOf.call(itemEls, insertBefore)
            : itemEls.length;
        // 跳过源项自身占位（源项在 DOM 中仍存在时，索引需修正）
        if (state.fromIndex > -1 && newIndex > state.fromIndex) newIndex--;
        if (newIndex === state.fromIndex || newIndex < 0) {
            // 位置没变也要重渲染（还原拖拽态样式）
            App.renderQueue(box, chat);
            return;
        }
        var moved = chat.queue.splice(state.fromIndex, 1)[0];
        chat.queue.splice(newIndex, 0, moved);
        App.renderQueue(box, chat);
        // 找到落位元素闪光
        try {
            var landed = queueEl.querySelector('.queue-item[data-qid="' + moved.id + '"]');
            flashItem(landed);
        } catch (e) {}
        persistChat(chat);
        Store.addLog('info', chat.id, 'queue-reorder', '排队顺序调整: ' + (state.fromIndex + 1) + ' -> ' + (newIndex + 1));
    }

    /* ================= 跨对话转移 ================= */

    function moveToTargetChat() {
        var srcChat = state.chat, tgtChat = state.targetChat, tgtBox = state.targetBox;
        if (!srcChat || !tgtChat || srcChat === tgtChat) return;
        var item = state.item;
        if (!item) return;

        // 1. 从源队列移除
        var idx = -1;
        for (var i = 0; i < srcChat.queue.length; i++) {
            if (srcChat.queue[i].id === item.id) { idx = i; break; }
        }
        if (idx < 0) return;
        srcChat.queue.splice(idx, 1);

        // 2. 加入目标队列队尾
        tgtChat.queue.push(item);

        // 3. 双侧重渲染
        try { App.renderQueue(state.box, srcChat); } catch (e) {}
        try { App.renderQueue(tgtBox, tgtChat); } catch (e) {}
        refreshStatusDot(srcChat);
        refreshStatusDot(tgtChat);

        // 4. 动画：目标框脉冲 + 新项划入
        pulseBox(tgtBox);
        animateIncoming(item.id);

        // 5. 持久化 + 日志 + 提示
        persistChat(srcChat);
        persistChat(tgtChat);
        try {
            Store.addLog('info', srcChat.id, 'queue-move-out', '排队消息转移至其他对话: ' + String(item.text || '').substring(0, 30));
            Store.addLog('info', tgtChat.id, 'queue-move-in', '收到来自其他对话的排队消息: ' + String(item.text || '').substring(0, 30));
        } catch (e) {}
        var tgtName = '';
        try {
            var t = tgtBox.querySelector('.chatbox-header .title');
            tgtName = t ? t.textContent.trim() : '';
        } catch (e) {}
        toast('\u{1F4E8} 已把排队任务移交给「' + (tgtName || '目标队友') + '」的队列（第 ' + tgtChat.queue.length + ' 位）');

        // 6. 目标对话空闲且没在发送 → 提示它会在当前任务完成后自动消费队列（无需打断）
    }

    // 同队列排序插入指示线
    function updateInsertIndicator(queueEl, e) {
        var ind = queueEl.querySelector('.qdrag-insert-indicator');
        if (!ind) {
            ind = document.createElement('div');
            ind.className = 'qdrag-insert-indicator';
            queueEl.appendChild(ind);
        }
        var itemEls = queueEl.querySelectorAll('.queue-item');
        var y = null;
        for (var i = 0; i < itemEls.length; i++) {
            var r = itemEls[i].getBoundingClientRect();
            if (e.clientY < r.top + r.height / 2) {
                y = (itemEls[i].offsetTop - 2) + 'px';
                break;
            }
        }
        if (y === null) {
            var last = itemEls[itemEls.length - 1];
            y = last ? (last.offsetTop + last.offsetHeight - 1) + 'px' : '14px';
        }
        ind.style.top = y;
        ind.classList.add('qdrag-ind-show');
    }

    function removeInsertIndicator() {
        document.querySelectorAll('.qdrag-insert-indicator').forEach(function (ind) {
            ind.classList.remove('qdrag-ind-show');
            setTimeout(function () { try { ind.remove(); } catch (e) {} }, 200);
        });
    }

    /* ================= DnD 事件绑定（事件委托，全局一次） ================= */

    function queueItemFromEvent(e) {
        var t = e.target;
        if (!t || !t.closest) return null;
        // 按钮不作为拖拽把手（防误触编辑/删除/接力）
        if (t.closest('.queue-edit, .queue-delete, .queue-relay, .queue-inject, .queue-save, .queue-cancel')) return null;
        var itemEl = t.closest('.queue-item');
        // 编辑态（输入框展开中）禁止拖拽，防拖丢正在编辑的内容
        if (itemEl && itemEl.querySelector('.queue-edit-input')) return null;
        return itemEl;
    }

    function onDragStart(e) {
        /* 【统一拖拽 2026-12-02·bravo 用户令】数字圆抓手专属 pointer 拖拽已移除，序号随整条
           .queue-item 走本模块原生 HTML5 拖拽（同队列排序 / 跨对话框转移），与身体行为一致。 */
        var itemEl = queueItemFromEvent(e);
        if (!itemEl) { e.preventDefault(); return; }
        var queueEl = itemEl.closest('.chatbox-queue');
        var box = itemEl.closest('.chatbox');
        if (!queueEl || !box) { e.preventDefault(); return; }
        var chat = findChatByBox(box);
        if (!chat || !chat.queue || !chat.queue.length) { e.preventDefault(); return; }

        var qid = itemEl.getAttribute('data-qid');
        var item = null, idx = -1;
        for (var i = 0; i < chat.queue.length; i++) {
            if (String(chat.queue[i].id) === String(qid)) { item = chat.queue[i]; idx = i; break; }
        }
        if (!item) { e.preventDefault(); return; }

        state.chat = chat;
        state.box = box;
        state.qid = qid;
        state.item = item;
        state.fromIndex = idx;
        state.sourceEl = itemEl;

        // 拖起动画：源项倾斜半透明（先截原生拖影，下一帧再进入拖拽态视觉）
        try {
            e.dataTransfer.setData('text/plain', 'qdrag:' + qid);
            e.dataTransfer.effectAllowed = 'move';
            e.dataTransfer.setDragImage(itemEl, 20, 12);
        } catch (err) {}
        requestAnimationFrame(function () {
            try { itemEl.classList.add('qdrag-src'); } catch (err) {}
        });
        state.ghost = makeGhost(item);
        state.ghostTick = 1; // 让紧随的 moveGhost 立即生效定位
        moveGhost(e.clientX, e.clientY);
    }

    function onDragOver(e) {
        if (!state.item) return;
        var box = e.target.closest ? e.target.closest('.chatbox') : null;
        if (!box) return;
        var isSourceBox = (box === state.box);
        var chat = findChatByBox(box);
        if (!chat) return;

        // 命中目标队列容器 → 允许同队列排序
        var queueEl = e.target.closest ? e.target.closest('.chatbox-queue') : null;
        if (queueEl && queueEl.style.display !== 'none' && isSourceBox) {
            e.preventDefault();
            e.dataTransfer.dropEffect = 'move';
            state.overQueueEl = queueEl;
            queueEl.classList.add('qdrag-over');
            updateInsertIndicator(queueEl, e);
            return;
        }

        // 跨对话：悬停在其他对话窗口上
        if (!isSourceBox) {
            e.preventDefault();
            e.dataTransfer.dropEffect = 'move';
            if (state.targetBox !== box) {
                clearDropTarget();
                state.targetBox = box;
                state.targetChat = chat;
                markDropTarget(box, chat, true);
            }
        }
    }

    function onDragLeave(e) {
        try {
            var q = e.target.closest && e.target.closest('.chatbox-queue');
            if (q && !q.contains(e.relatedTarget)) q.classList.remove('qdrag-over');
            var box = e.target.closest && e.target.closest('.chatbox');
            if (box && box === state.targetBox && !box.contains(e.relatedTarget)) {
                clearDropTarget();
            }
        } catch (err) {}
    }

    function finishDrag() {
        try {
            if (state.sourceEl) state.sourceEl.classList.remove('qdrag-src');
            document.querySelectorAll('.chatbox-queue.qdrag-over').forEach(function (q) { q.classList.remove('qdrag-over'); });
            removeInsertIndicator();
            clearDropTarget();
            clearGhost();
        } catch (e) {}
        state.chat = null;
        state.box = null;
        state.qid = null;
        state.item = null;
        state.fromIndex = -1;
        state.sourceEl = null;
        state.overQueueEl = null;
        state.dropIndex = -1;
    }

    function onDrop(e) {
        if (!state.item) return;
        var box = e.target.closest ? e.target.closest('.chatbox') : null;
        if (!box) { finishDrag(); return; }

        if (box === state.box) {
            // 同队列排序
            var queueEl = box.querySelector('.chatbox-queue');
            if (queueEl) {
                e.preventDefault();
                reorderSameQueue(e);
            }
        } else if (state.targetChat && box === state.targetBox) {
            // 跨对话转移
            e.preventDefault();
            moveToTargetChat();
        }
        finishDrag();
    }

    function onDragEnd() {
        // 拖拽被取消/落在无效区域时也要清理
        finishDrag();
    }

    function onMouseMove(e) {
        if (state.ghost) moveGhost(e.clientX, e.clientY);
    }

    function injectStyle() {
        if (document.getElementById('qdrag-style')) return;
        var st = document.createElement('style');
        st.id = 'qdrag-style';
        st.textContent = [
            '/* queue drag animations */',
            '.queue-item{transition:transform .18s ease, opacity .18s ease, box-shadow .18s ease;cursor:grab;}',
            '.queue-item:active{cursor:grabbing;}',
            '.queue-item.qdrag-src{opacity:.35;transform:scale(.96);filter:saturate(.6);}',
            '.qdrag-ghost{position:fixed;z-index:99999;display:flex;align-items:center;gap:6px;max-width:300px;',
            '  padding:6px 12px;border-radius:8px;background:linear-gradient(135deg,var(--accent,#6c8cff),#8a6cff);',
            '  color:#fff;font-size:12px;pointer-events:none;box-shadow:0 10px 30px rgba(80,100,255,.45);',
            '  transform:translate(-50%,-110%);transition:transform .08s ease-out;will-change:left,top,transform;}',
            '.qdrag-ghost-text{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}',
            '.qdrag-ghost-out{opacity:0;transform:translate(-50%,-110%) scale(.7);transition:opacity .22s ease,transform .22s ease;}',
            '.chatbox-queue.qdrag-over{outline:2px dashed var(--accent,#6c8cff);outline-offset:-2px;border-radius:8px;background:color-mix(in srgb,var(--accent,#6c8cff) 6%,transparent);}',
            '.chatbox.qdrag-drop-target{animation:qdragBreath 1.1s ease-in-out infinite;}',
            '@keyframes qdragBreath{0%,100%{box-shadow:0 0 0 0 rgba(108,140,255,0);}50%{box-shadow:0 0 0 4px rgba(108,140,255,.55),0 0 18px rgba(108,140,255,.35);}}',
            '.qdrag-target-bar{position:absolute;top:0;left:0;right:0;z-index:5;padding:5px 10px;font-size:11px;text-align:center;',
            '  background:linear-gradient(90deg,var(--accent,#6c8cff),#8a6cff);color:#fff;border-radius:8px 8px 0 0;',
            '  animation:qdragBarIn .22s ease;}',
            '@keyframes qdragBarIn{from{transform:translateY(-100%);opacity:0;}to{transform:translateY(0);opacity:1;}}',
            '.queue-item.qdrag-land{animation:qdragLand .6s ease;}',
            '@keyframes qdragLand{0%{transform:scale(1.06);box-shadow:0 0 0 3px rgba(140,255,180,.7);}60%{box-shadow:0 0 0 1px rgba(140,255,180,.4);}100%{transform:scale(1);box-shadow:none;}}',
            '.queue-item.qdrag-incoming{animation:qdragIncoming .65s cubic-bezier(.22,1,.36,1);}',
            '@keyframes qdragIncoming{0%{transform:translateX(70px);opacity:0;}55%{transform:translateX(-4px);opacity:1;}100%{transform:translateX(0);}}',
            '.chatbox.qdrag-pulse{animation:qdragPulse .5s ease;}',
            '@keyframes qdragPulse{0%{transform:scale(1);}40%{transform:scale(1.02);}100%{transform:scale(1);}}',
            '.chatbox-queue{position:relative;}',
            '.qdrag-insert-indicator{position:absolute;left:4px;right:4px;height:3px;border-radius:2px;pointer-events:none;opacity:0;',
            '  background:linear-gradient(90deg,transparent,var(--accent,#6c8cff),transparent);box-shadow:0 0 8px rgba(108,140,255,.8);transition:top .1s ease-out,opacity .15s ease;}',
            '.qdrag-insert-indicator.qdrag-ind-show{opacity:1;}'
        ].join('\n');
        document.head.appendChild(st);
    }

    function boot(retries) {
        if (document.readyState === 'loading') {
            if ((retries || 0) < 100) setTimeout(function () { boot((retries || 0) + 1); }, 200);
            return;
        }
        injectStyle();
        document.addEventListener('dragstart', onDragStart, true);
        document.addEventListener('dragover', onDragOver, true);
        document.addEventListener('dragleave', onDragLeave, true);
        document.addEventListener('drop', onDrop, true);
        document.addEventListener('dragend', onDragEnd, true);
        document.addEventListener('mousemove', onMouseMove, { passive: true });
    }

    boot(0);
})();
;
