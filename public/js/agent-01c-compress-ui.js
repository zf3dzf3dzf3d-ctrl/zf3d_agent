/* ===== 自 agent-01-project-memory.js 巨石拆分（2026-12-02，步骤4 前端巨石治理）=====
 * 本件区间：原 L559-885 ｜ 功能域：压缩档位选择器 UI：renderCompressSelector 及压缩/历史答案档位存取（+5 处下方小助手）
 * 形态：Object.assign(App,{{...}}) 追加挂载，方法名不变，与 base(agent-01-project-memory.js) 等价分体；
 * 依赖：base 的 _msgText（同页全局）与 App 方法互调，加载须在 base 之后、agent-01b-crew-actions.js 之前。
 */
Object.assign(App, {
    // 两组选项：A) 上一轮工具结果压缩(1截断/2极简保留/3全保留)  B) 历史答案压缩(1截断/2极简保留/3全保留)
    renderCompressSelector: function(box, chat) {
        try {
            var self = this;
            var body = box.querySelector('.chatbox-body');
            if (!body || !chat) return;
            // 【v5.5.5 面板置底】移除旧的按钮面板（避免重复堆叠），并清掉其状态栏轮询定时器
            try {
                Array.prototype.forEach.call(body.children, function(el) {
                    if (el && el.classList && el.classList.contains('compress-selector')) {
                        try { if (el._statusTimer) { clearInterval(el._statusTimer); el._statusTimer = null; } } catch (e2) {}
                        el.remove();
                    }
                });
            } catch (e) {}
            if (!chat._compressMode) chat._compressMode = self._loadCompressMode();
            if (!chat._historyMode) chat._historyMode = self._loadHistoryMode();
            var wrap = document.createElement('div');
            wrap.className = 'msg compress-selector';
            /* 【v5.5.5 调整】取消 sticky 浮动吸附，改为普通文档流显示（跟在消息后面，不遮挡内容） */
            wrap.style.cssText = 'padding:6px 10px;margin:4px 0;font-size:12px;background:transparent;box-shadow:0 2px 8px rgba(0,0,0,.12);border-radius:8px;'; /* 【透明化】钉住用户提问的压缩选择器按钮行去底色 */

            /* 【v5.5.5 对话状态栏】实时显示 AI 是否已回答完成，完成后明确提示可以增加审核员/策划师等角色 */
            try {
                var statusBar = document.createElement('div');
                statusBar.className = 'zf-role-status';
                statusBar.style.cssText = 'display:none;margin:0;padding:0;font-size:11px;';
                wrap.insertBefore(statusBar, wrap.firstChild);
                var _updateStatus = function() {
                    try {
                        if (chat.isSending) {
                            statusBar.textContent = '';
                            statusBar.style.background = 'transparent';
                            statusBar.style.color = 'transparent';
                        } else {
                            statusBar.textContent = '';
                            statusBar.style.background = 'transparent';
                            statusBar.style.color = '#8fe3a8';
                        }
                    } catch (e2) {}
                };
                _updateStatus();
                if (wrap._statusTimer) clearInterval(wrap._statusTimer);
                wrap._statusTimer = setInterval(function () {
                    if (!wrap.isConnected) { clearInterval(wrap._statusTimer); wrap._statusTimer = null; return; }
                    _updateStatus();
                }, 1000);
            } catch (e) {}

            function buildRow(labelText, curVal, opts, onPick) {
                var row = document.createElement('div');
                row.style.cssText = 'display:flex;gap:8px;align-items:center;margin:3px 0;justify-content:flex-start;';
                var label = document.createElement('span');
                label.textContent = labelText;
                /* 【列对齐】与「派团队」排共用固定标签宽度 + 相同按钮内边距，保证 截断↔策划、简洁↔审核、中等↔总结、完全↔自定 逐列垂直对齐 */
                label.style.cssText = 'opacity:.75;white-space:nowrap;flex:0 0 auto;width:64px;text-align:left;';
                row.appendChild(label);
                var btns = document.createElement('span');
                btns.style.cssText = 'display:inline-flex;gap:6px;align-items:center;flex:0 0 auto;justify-content:flex-start;';
                row.appendChild(btns);
                opts.forEach(function(o) {
                    var btn = document.createElement('button');
                    btn.textContent = o.name;
                    btn.title = o.tip;
                    btn.style.cssText = 'cursor:pointer;min-width:48px;text-align:center;padding:3px 12px;border-radius:12px;border:1px solid ' +
                        (curVal === o.id ? 'var(--accent,#4f9cff)' : 'rgba(255,255,255,.18)') + ';background:' +
                        (curVal === o.id ? 'rgba(79,156,255,.18)' : 'transparent') + ';color:inherit;white-space:nowrap;font-size:11px;';
                    btn.addEventListener('click', function() {
                        onPick(o.id);
                        row.querySelectorAll('button').forEach(function(b) {
                            b.style.borderColor = 'rgba(255,255,255,.18)';
                            b.style.background = 'transparent';
                        });
                        btn.style.borderColor = 'var(--accent,#4f9cff)';
                        btn.style.background = 'rgba(79,156,255,.18)';
                    });
                    btns.appendChild(btn);
                });
                row._btns = btns;
                return row;
            }

            // A: 上下文处理排已移入顶栏「⋯更多」菜单（优先级下方，悬停出选项，见 chatbox-03-chat-interaction.js _openCtxMenu）



            // A2: 监督师开关已移至「结果增强」排、总结师右侧（见 actions 数组 supervisor-toggle）

// C+D: 三个操作按钮：验证 / 保存git / 撤销本步
            (function() {
                var row = document.createElement('div');
                /* 【v5.6.1】去掉「派团队：」标签，按钮组整排居中并轻微提亮（低调但不寡淡） */
                row.style.cssText = 'display:flex;gap:8px;align-items:center;margin:4px 0;justify-content:center;';
                var btns = document.createElement('span');
                btns.style.cssText = 'display:inline-flex;gap:8px;align-items:center;flex:0 0 auto;justify-content:center;min-width:0;flex-wrap:wrap;';
                row.appendChild(btns);
                var actions = [
                    { id: 'thinker-expand', name: '策划', tip: '新开对话帮你把问题想清楚、扩展成完整方案，可一键回注执行' },
                    { id: 'race-team', name: '施工队', tip: '多窗口分工协作，把计划拆给多个 AI 一起干' },
                    { id: 'objector-expand', name: '反驳', tip: '新开对话做红队反驳：攻击前提假设/隐藏风险/可行性漏洞，可一键回注' },
                    { id: 'evolutionist-expand', name: '进化', tip: '新开对话生成《进化建议书》：对项目给出一条或多条真正的进化建议（对象/改什么/为什么/预期收益/落地方式），可一键回注' },
                    { id: 'obj-verify', name: '审核', tip: '新开对话独立检查结果、找 bug 并给出修复建议' },
                    { id: 'verifier-expand', name: '验证', tip: '新开对话做终验：只看结果是否真正解决用户原始问题，输出【验证评分】（角色库：验证师）' },
                    { id: 'summarizer', name: '总结', tip: '把任务经验和结论沉淀成记录文件，方便以后复用' },
                    { id: 'custom-role', name: '自定', tip: '自定义角色：说一句叮嘱，AI 就按你的要求角色干活' },
                    { id: 'supervisor-toggle', name: '监督', tip: '开关：实时监督 AI 施工（乱改/乱删/空转就报警），再点一次关闭' },
                    { id: 'verify', name: '自检', tip: '让 AI 再查一轮，确认上个任务没有 bug、彻底完成' }
                ];
                // 【撤销收边】撤销使用频率低，不再占常驻位：收进尾部「⋯」更多按钮
                actions.forEach(function(o) {
                    // 【自检隐藏】verify 按钮不再展示（审核员/自动轻量自检已覆盖其职责），减少用户选项；
                    // 验证轮内部逻辑（_markVerifyButton 等）保留不受影响
                    if (o.id === 'verify' && !(chat && chat._activeAction === 'verify')) return;
                    /* 【v5.5.0】施工队按钮本版本隐藏，以后再开发；点击逻辑（race-team 分支）保留不受影响 */
                    if (o.id === 'race-team') return;
                    /* 【v5.5.5】监督师已改为默认常开，按钮隐藏（后端逻辑保留不受影响） */
                    if (o.id === 'supervisor-toggle') return;
                    /* 【派出团队收口】七个角色入口统一收进对话区下方的「🐝 派出团队」面板
                       （chatbox-crew-panel.js：点卡通小人加数量 + 一句话 + 大派出按钮）；
                       此处只隐藏旧按钮，点击逻辑（下方 onclick 分支）与 _askCount 等全部保留，可随时回切 */
                    if (['thinker-expand', 'objector-expand', 'evolutionist-expand', 'obj-verify', 'verifier-expand', 'summarizer', 'custom-role'].indexOf(o.id) !== -1) return;
                    var btn = document.createElement('button');
                    btn.textContent = o.name;
                    btn.title = o.tip;
                    /* 【派出角标修复】挂角色 key 后立即设 position:relative（角标 absolute 锚点），
                       并在下方每次重写 cssText 时保留它，否则角标会飘到外层容器右上角 */
                    if (o.id === 'thinker-expand' || o.id === 'obj-verify' || o.id === 'race-team' || o.id === 'custom-role' || o.id === 'objector-expand' || o.id === 'evolutionist-expand') {
                        btn.setAttribute('data-spawn-role', ({ 'thinker-expand': '策划师', 'obj-verify': '审核员', 'race-team': '施工队', 'custom-role': '自定义', 'objector-expand': '反驳师', 'evolutionist-expand': '进化师' })[o.id]);
                        self._renderSpawnBadge(btn, chat);
                    }
                    var _normalCss = 'position:relative;cursor:pointer;padding:4px 14px;border-radius:12px;border:1px solid var(--zfp-btn-line, rgba(255,255,255,.32));background:var(--zfp-btn-bg, rgba(255,255,255,.05));color:var(--zfp-btn-text, rgba(255,255,255,.88));font-size:11.5px;white-space:nowrap;flex:0 0 auto;text-align:center;min-width:48px;';
                    var _activeCss = 'position:relative;cursor:pointer;padding:3px 12px;border-radius:12px;border:1px solid #4da3ff;background:rgba(77,163,255,.25);color:#7fc0ff;font-size:11px;font-weight:bold;box-shadow:0 0 6px rgba(77,163,255,.5);white-space:nowrap;flex:0 0 auto;text-align:center;min-width:48px;';
                    if (chat && chat._activeAction === o.id) btn.style.cssText = _activeCss;
                    else btn.style.cssText = _normalCss;
                    if (o.disabled) {
                        btn.disabled = true;
                        btn.style.cssText = 'position:relative;cursor:not-allowed;padding:3px 12px;border-radius:12px;border:1px solid var(--zfp-btn-line, rgba(255,255,255,.15));background:transparent;color:var(--zfp-btn-disabled, rgba(255,255,255,.35));font-size:11px;white-space:nowrap;flex:0 0 auto;text-align:center;min-width:48px;';
                        btns.appendChild(btn);
                        return;
                    }
                    btn.style.cssText = 'position:relative;cursor:pointer;padding:4px 14px;border-radius:12px;border:1px solid var(--zfp-btn-line, rgba(255,255,255,.32));background:var(--zfp-btn-bg, rgba(255,255,255,.05));color:var(--zfp-btn-text, rgba(255,255,255,.88));font-size:11.5px;white-space:nowrap;flex:0 0 auto;text-align:center;min-width:48px;';
                    /* ===== 监督师开关：审核员前隐形切换按钮，状态存服务端全局 ===== */
                    if (o.id === 'supervisor-toggle') {
                        var _normalCss = btn.style.cssText;
                        var _svOnCss = 'position:relative;cursor:pointer;padding:2px 9px;border-radius:10px;border:1px solid #f5a623;background:rgba(245,166,35,.25);color:#ffd28a;font-size:11px;font-weight:bold;box-shadow:0 0 6px rgba(245,166,35,.5);white-space:nowrap;flex:0 0 auto;text-align:center;';
                        var _svOn = false; // 当前状态标志（避免解析计算样式失败导致无法关闭）
                        fetch('/api/supervisor').then(function(r){return r.json();}).then(function(j){
                            /* 【race 守卫·时间窗】点击后 5 秒内屏蔽迟到的恢复回调，防止覆盖乐观更新；
                               5 秒后自动失效，保证按钮重建/外部改状态时新 GET 仍能回显最新状态（页级变量，勿挪回按钮作用域） */
                            if (self.__svTouched && (Date.now() - self.__svTouchedAt < 5000)) return;
                            if (j && j.ok && j.enabled) { _svOn = true; btn.style.cssText = _svOnCss; }
                        }).catch(function(){});
                        btn.onclick = function() {
                            /* 【防失灵】渲染重建会重置 _svOn 且状态靠异步 fetch 恢复，点击瞬间状态可能是旧的；
                               同时防抖：POST 未返回前忽略再次点击，避免两次相反请求导致「点了没反应」 */
                            /* busy 锁提升到组件级：即使按钮被重建，新按钮也会读到旧锁，防连点穿透 */
                            if (self.__svBusy) return;
                            self.__svBusy = true;
                            self.__svTouched = true;  // 标记已手动操作（配合 __svTouchedAt 做 5 秒时间窗 race 守卫）
                            self.__svTouchedAt = Date.now();
                            var turnOn = !_svOn;
                            _svOn = turnOn;                       // 乐观更新，立即生效
                            btn.style.cssText = turnOn ? _svOnCss : _normalCss;
                            fetch('/api/supervisor', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({enabled: turnOn}) })
                                .then(function(r){return r.json();})
                                .then(function(j){
                                    if (j && j.ok) {
                                        btn.style.cssText = turnOn ? _svOnCss : _normalCss;
                                        try { self._stepToast(turnOn ? '🛡 监督师已开启：下轮对话起生效（只警报、不打断）' : '🛡 监督师已关闭：下轮起不再监督', turnOn); } catch(e) {}
                                    } else {
                                        _svOn = !turnOn;          // 服务端失败则回滚
                                        btn.style.cssText = _svOn ? _svOnCss : _normalCss;
                                    }
                                }).catch(function(){
                                    _svOn = !turnOn;              // 网络失败回滚
                                    btn.style.cssText = _svOn ? _svOnCss : _normalCss;
                                }).finally(function(){ self.__svBusy = false; });
                        };
                        btns.appendChild(btn);
                        return;
                    }
                    btn.onclick = function() {
                        if (o.id === 'thinker-expand') {
                            // 策划师：与审核员一致，仅空闲时强制收尾；新对话独立运行
                            try { if (!chat.isSending && self._onSendComplete) self._onSendComplete(box, chat); } catch (e) {}
                            // 【简化 v2】多角色使用率低，不再单独占一个双选面板：
                            // 直接弹数量选择，「多角色探讨」降级为数量弹窗底部的小入口
                            self._askCount('策划师', function (n) {
                                for (var i = 0; i < n; i++) { (function (i) { setTimeout(function () { self._thinkerExpand(box, chat); }, i * 500); })(i); }
                            }, chat, { extraMode: 'multi', box: box });
                        } else if (o.id === 'custom-role') {
                            // 🎭 自定义万能角色：与策划师一致，仅空闲时强制收尾；新对话独立运行
                            try { if (!chat.isSending && self._onSendComplete) self._onSendComplete(box, chat); } catch (e) {}
                            // 弹数量选择 + 叮嘱输入框（noteEnabled），叮嘱作为一次性标志供 _customExpand 消费
                            self._askCount('自定义', function (n) {
                                for (var i = 0; i < n; i++) { (function (i) { setTimeout(function () { self._customExpand(box, chat); }, i * 500); })(i); }
                            }, chat, { noteEnabled: true });
                        } else if (o.id === 'summarizer') {
                            // 总结师：与策划师一致，仅空闲时强制收尾；新对话独立运行
                            try { if (!chat.isSending && self._onSendComplete) self._onSendComplete(box, chat); } catch (e) {}
                            self._summarizerPickMenu(btn, box, chat);
                        } else if (o.id === 'obj-verify') {
                            /* 【防双触发】双击/监听器重复绑定会连开多个审核员新窗，表现为页面闪动、多窗齐弹；
                               1.2s 内只允许触发一次 */
                            if (btn.__qcvLock) return;
                            btn.__qcvLock = true;
                            setTimeout(function () { btn.__qcvLock = false; }, 1200);
                            // 【2026 修复】仅在空闲时才做强制收尾（_onSendComplete）：
                            // 运行中强制收尾会打断正在进行的 Agent 循环、弄丢发送状态，
                            // 造成"点了审核员，原对话看似空闲却卡住/状态错乱"的怪象。
                            // 审核员本身开新对话独立运行，不需要原对话先收尾。
                            try { if (!chat.isSending && self._onSendComplete) self._onSendComplete(box, chat); } catch (e) {}
                            // 【防误点】先弹数量选择（1/2/3 或任意数字），再按数量派出（多路=多个审核视角）
                            self._askCount('审核员', function (n) {
                                for (var i = 0; i < n; i++) { (function (i) { setTimeout(function () { self._objectiveVerify(box, chat); }, i * 500); })(i); }
                            }, chat);
                        } else if (o.id === 'objector-expand') {
                            // 🔴 反驳师：与策划师/审核员一致，仅空闲时强制收尾；新开对话独立做红队反驳
                            try { if (!chat.isSending && self._onSendComplete) self._onSendComplete(box, chat); } catch (e) {}
                            self._askCount('反驳师', function (n) {
                                for (var i = 0; i < n; i++) { (function (i) { setTimeout(function () { self._objectorExpand(box, chat); }, i * 500); })(i); }
                            }, chat);
                        } else if (o.id === 'evolutionist-expand') {
                            // 🧬 进化师：与反驳师同链路，仅换角色配置；新开对话对项目给出一条或多条真正的进化建议（《进化建议书》）
                            try { if (!chat.isSending && self._onSendComplete) self._onSendComplete(box, chat); } catch (e) {}
                            self._askCount('进化师', function (n) {
                                for (var i = 0; i < n; i++) { (function (i) { setTimeout(function () { self._evolutionistExpand(box, chat); }, i * 500); })(i); }
                            }, chat);
                        } else if (o.id === 'verifier-expand') {
                            // 🧪 验证师：与反驳师/进化师同链路，仅换角色配置（角色库 r1793051038878，流水线：…→审核→【验证】）
                            try { if (!chat.isSending && self._onSendComplete) self._onSendComplete(box, chat); } catch (e) {}
                            self._askCount('验证师', function (n) {
                                for (var i = 0; i < n; i++) { (function (i) { setTimeout(function () { self._verifierExpand(box, chat); }, i * 500); })(i); }
                            }, chat);
                        } else if (o.id === 'race-team') {
                            /* 【v5.5.0】赛马模式暂不开放，点击施工队直接走协作开工（不再弹双选） */
                            try { if (!chat.isSending && self._onSendComplete) self._onSendComplete(box, chat); } catch (e) {}
                            if (!window.ZFCrew || typeof ZFCrew.dispatchCrew !== 'function') { self._stepToast('协作施工队模块未加载（chatbox-crew.js）', false); return; }
                            self._askCount('施工队', function (n) { ZFCrew.dispatchCrew(chat, n); }, chat);
                        } else if (o.id === 'verify') {
                            // 取最近一条 AI 回复作为"上一次的工作内容"
                            var _lastAssistant = '';
                            var _lastRealUserQ = '';
                            for (var _vi = chat.history.length - 1; _vi >= 0; _vi--) {
                                var _vh = chat.history[_vi];
                                if (!_vh) continue;
                                if (_vh.role === 'assistant' && !_vh._meta && !_lastAssistant) _lastAssistant = _vh.content || '';
                                if (_vh.role === 'user' && !_vh._guardInject && !_vh._verifyRound && !_vh._continueRound && !_lastRealUserQ) {
                                    _lastRealUserQ = _vh.content || '';
                                }
                                if (_lastAssistant && _lastRealUserQ) break;
                            }
                            // 【修复】AI 上次回复如果是守卫提示触发的，把真实用户提问拼进验证内容，保证验证有据可依
                            if (_lastRealUserQ) {
                                _lastAssistant = '用户的问题是：' + String(_lastRealUserQ).replace(/\s+/g, ' ').trim().slice(0, 400) + '\n\nAI 上次回复：' + _lastAssistant;
                            }
                            if (_lastAssistant) {
                                // 【2026 修复】与审核员一致：仅空闲时才强制收尾，运行中不破坏发送状态
                                try { if (!chat.isSending && self._onSendComplete) self._onSendComplete(box, chat); } catch (e) {}
                                self.triggerVerifyRound(box, chat, _lastAssistant);
                            } else {
                                Store.addLog('warn', chat.id, 'verify-round', '没有可验证的 AI 回复');
                                // 【改】使用系统自定义提示弹窗替代浏览器原生 alert
                                if (window.App && typeof App._confirmDialog === 'function') {
                                    App._confirmDialog({
                                        title: '无法验证',
                                        icon: 'ℹ️',
                                        confirmText: '知道了',
                                        cancelText: '',
                                        html: '<p>没有可验证的 AI 回复，请先让 AI 完成一轮工作。</p>'
                                    });
                                } else {
                                    _dlgAlert('没有可验证的 AI 回复，请先让 AI 完成一轮工作。');
                                }
                                return;
                            }
                        }
                        Store.addLog('info', chat.id, 'step-action', '用户点击按钮: ' + o.id);
                        // 高亮当前点击的按钮（记录到 chat，切换对话后仍保留）
                        try {
                            if (chat) chat._activeAction = o.id;
                            Array.prototype.forEach.call(btns.children, function(b) {
                                if (b._actionId === o.id) b.style.cssText = _activeCss;
                                else b.style.cssText = _normalCss;
                            });
                        } catch (e) {}
                    };
                    btn._actionId = o.id;
                    btns.appendChild(btn);
                });
                    // 【简化】「⋯」更多菜单已移除；撤销改为「本任务总耗时」行尾的小按钮（agent-02-loop-core.js 任务完成时插入）
                wrap.appendChild(row);
                /* 【空白条修复】旧角色按钮（策划/审核/验证/总结/自定/监督）已全部收进
                   「🐝 派出团队」面板并在此隐藏，若一排按钮全空则整行 display:none，
                   否则会留一条带背景色的空白条挂在派出团队面板下面 */
                try { if (!btns.children.length) { row.style.display = 'none'; /* wrap 自身有 padding+背景，内部全空时会渲染成空白条，必须一并隐藏 */ wrap.style.display = 'none'; } } catch (_he) {}
            })();

            // 二次验证成功过的任务：重建按钮行后补回「✓ 已验证」+ 第二排「查看验证」按钮
            // （此前该按钮只在验证轮成功那一刻动态插入，刷新/重开对话后 renderCompressSelector 重建按钮行就丢了）
            try {
                var _lastAssistant = null;
                var _hist = (chat && Array.isArray(chat.history)) ? chat.history : [];
                for (var _hi = _hist.length - 1; _hi >= 0; _hi--) {
                    if (_hist[_hi] && _hist[_hi].role === 'assistant') { _lastAssistant = _hist[_hi]; break; }
                }
                if ((_lastAssistant && typeof _lastAssistant.content === 'string' &&
                    _lastAssistant.content.indexOf('二次验证成功') >= 0 ||
                    chat._verifiedOnce) &&
                    typeof self._markVerifyButton === 'function') {
                    wrap.style.display = ''; // 841行在按钮全空时隐藏了wrap，此路径必须恢复显示，否则验证按钮被连带隐藏
                    body.appendChild(wrap);
                    self._markVerifyButton(box);
                    return;
                }
            } catch (_ve) {
                // 【修复】不再静默吞错：之前任何异常都会导致整排按钮不渲染且无任何提示
                try { console.warn('[compress-selector] 重建按钮行异常:', _ve); } catch (_e2) {}
            }

            body.appendChild(wrap);
        } catch (e) {
            // 【修复】不再静默吞错：任何异常导致按钮行不渲染时必须在控制台可见
            try { console.warn('[compress-selector] 渲染失败（按钮行未显示）:', e && e.stack || e); } catch (_e2) {}
        }
    },

});

