/* ===== 自 agent-01-project-memory.js 巨石拆分（2026-12-02，步骤4 前端巨石治理）=====
 * 本件区间：原 L886-1457 ｜ 功能域：技能保存流与派出角标体系：_saveSkillFlow/_askTeamMode/_askCount/_spawn* 角标
 * 形态：Object.assign(App,{{...}}) 追加挂载，方法名不变，与 base(agent-01-project-memory.js) 等价分体；
 * 依赖：base 的 _msgText（同页全局）与 App 方法互调，加载须在 base 之后、agent-01b-crew-actions.js 之前。
 */
Object.assign(App, {
    // ===== 保存技能：收集信息 → 调用后端 save_skill 工具 =====
    _saveSkillFlow: function(box, chat) {
        var self = this;
        var _pid = chat && chat.projectId || (Store.data && Store.data.activeProjectId) || '';
        var defaultPrompt = '';
        // 取最近一条 AI 回复作为默认提示词内容（可自行修改）
        try {
            for (var i = chat.history.length - 1; i >= 0; i--) {
                var h = chat.history[i];
                if (h && h.role === 'assistant' && !h._meta && h.content) { defaultPrompt = h.content; break; }
            }
        } catch (e) {}
        var sid = _dlgPrompt('技能英文标识（id，如 code_review）：');
        if (!sid) return;
        sid = String(sid).trim().replace(/\s+/g, '_');
        var name = _dlgPrompt('技能显示名：', sid);
        if (name === null) return;
        var desc = _dlgPrompt('一句话描述（可留空）：', '');
        if (desc === null) return;
        var trg = _dlgPrompt('触发关键词（逗号分隔，可留空）：', name || sid);
        if (trg === null) return;
        var promptText = _dlgPrompt('技能提示词正文（prompt.md 内容）：', defaultPrompt.slice(0, 4000));
        if (!promptText) return;
        var triggers = trg.split(/[,，]/).map(function(s) { return s.trim(); }).filter(Boolean);
        self._postStepAction(box, chat, 'save_skill', {
            id: sid, name: name, description: desc, prompt: promptText, triggers: triggers
        }, '保存技能');
        try { Store.addLog('info', _pid, 'save-skill', '保存技能: ' + sid); } catch (e) {}
    },

    // ===== 自定义 Toast 提示（不用 window.alert）=====
    _stepToast: function(text, ok) {
        try {
            // 提示音（WebAudio 生成，无需音频文件）
            try {
                var AC = window.AudioContext || window.webkitAudioContext;
                if (AC) {
                    var ac = _stepToast._ac || (_stepToast._ac = new AC());
                    var notes = ok ? [880, 1174] : [440, 330]; // 成功上行两音 / 失败下行
                    notes.forEach(function(freq, i) {
                        var osc = ac.createOscillator(), g = ac.createGain();
                        osc.type = 'sine'; osc.frequency.value = freq;
                        g.gain.setValueAtTime(0.0001, ac.currentTime + i * 0.12);
                        g.gain.exponentialRampToValueAtTime(0.18, ac.currentTime + i * 0.12 + 0.02);
                        g.gain.exponentialRampToValueAtTime(0.0001, ac.currentTime + i * 0.12 + 0.18);
                        osc.connect(g); g.connect(ac.destination);
                        osc.start(ac.currentTime + i * 0.12); osc.stop(ac.currentTime + i * 0.12 + 0.2);
                    });
                }
            } catch (e) {}
            var el = document.createElement('div');
            el.className = 'toast-item';
            el.textContent = text;
            // v5：直接传纯文本，由 ToastStack.show 统一套底板/图标（传裸 el 会丢失背景色）
            if (window.ToastStack) ToastStack.show(String(text || ''), { type: ok ? 'ok' : 'error', duration: ok ? 3500 : 5000 });
            else document.body.appendChild(el);
        } catch (e) { console.warn('[step-action] toast失败', e); }
    },

    // ===== 保存git成功后：让大模型总结本步工作，追加写入项目 MD 日志 =====
    _aiSummarizeStep: function(chat, saveRes) {
        var self = this;
        try {
            var _pid = chat && chat.projectId || (Store.data && Store.data.activeProjectId) || '';
            // 找项目路径
            var _projPath = '';
            var _projSrc = (typeof App !== 'undefined' && App._projAllProjects) ? App._projAllProjects : (Store.data && Store.data.projects ? Store.data.projects : []);
            if (_projSrc && _pid) {
                for (var i = 0; i < _projSrc.length; i++) {
                    if (String(_projSrc[i].id) === String(_pid)) { _projPath = _projSrc[i].path || _projSrc[i].folder || ''; break; }
                }
            }
            // 取最近一条 AI 回复作为总结素材
            var _lastAi = '';
            if (chat && chat.history) {
                for (var j = chat.history.length - 1; j >= 0; j--) {
                    if (chat.history[j].role === 'assistant' && chat.history[j].content) { _lastAi = chat.history[j].content; break; }
                }
            }
            // 找当前对话模型
            var model = null;
            try { model = Models.get(chat.modelId); } catch (e) {}
            if (!model || !model.endpoint || !_lastAi) {
                Store.addLog('warn', chat.id, 'step-log', '大模型日志总结跳过：缺少模型配置或无AI回复');
                return;
            }
            var prompt = '你是项目日志管理员。以下是刚刚完成的本次工作内容（AI回复）和git提交信息。\n' +
                '请用中文总结本次做了什么：改动内容、涉及文件、结果。要求简洁（200字内）、避免冗余。\n' +
                '不要输出任何多余解释，只输出日志正文（Markdown 格式，以二级标题开头，标题含日期时间）。\n\n' +
                'git提交：' + (saveRes.commit || '') + '，步骤号：' + (saveRes.step || '') + '\n\n' +
                '本次AI回复内容：\n' + _lastAi.slice(0, 6000);
            var payload = {
                model: model.modelId || model.model || model.id || '',
                messages: [{ role: 'user', content: prompt }],
                stream: false, temperature: 0.3, max_tokens: 800
            };
            var headers = { 'Content-Type': 'application/json' };
            try { var _k = model.apiKey || model.key; if (_k) headers['Authorization'] = 'Bearer ' + _k; } catch (e) {}
            var useProxy = false;
            try { useProxy = /^https?:/.test(model.endpoint || '') && model.endpoint.indexOf(location.origin) !== 0; } catch (e) { useProxy = true; }
            var url = useProxy ? '/api/proxy' : model.endpoint;
            if (useProxy) payload = { _target_url: model.endpoint, _method: 'POST', _headers: headers, _body: payload };
            var xhr = new XMLHttpRequest();
            xhr.open('POST', url, true);
            xhr.setRequestHeader('Content-Type', 'application/json');
            xhr.timeout = 120000;
            xhr.onload = function() {
                var summary = '';
                try {
                    var r = JSON.parse(xhr.responseText || '{}');
                    summary = (r.choices && r.choices[0] && r.choices[0].message && r.choices[0].message.content) || r.content || '';
                } catch (e) {}
                summary = String(summary || '').replace(/<think>[\s\S]*?<\/think>/gi, '').trim();
                if (!summary) { Store.addLog('warn', chat.id, 'step-log', '日志总结失败：模型返回为空'); return; }
                // 交给后端追加写入 MD 日志（有则追加、无则创建，不替换）
                try {
                    var x2 = new XMLHttpRequest();
                    x2.open('POST', '/api/tools/append_worklog_md', true);
                    x2.setRequestHeader('Content-Type', 'application/json');
                    x2.onload = function() {
                        var ok2 = false, info = '';
                        try { var r2 = JSON.parse(x2.responseText || '{}'); ok2 = !!r2.ok; info = r2.log_file || r2.error || ''; } catch (e) {}
                        Store.addLog(ok2 ? 'info' : 'error', chat.id, 'step-log', ok2 ? '工作日志已沉淀: ' + info : '工作日志写入失败: ' + info);
                    };
                    x2.send(JSON.stringify({ path: _projPath, summary: summary, step: saveRes.step || '', commit: saveRes.commit || '' }));
                } catch (e) { Store.addLog('error', chat.id, 'step-log', '日志写入请求异常: ' + e.message); }
            };
            xhr.onerror = function() { Store.addLog('warn', chat.id, 'step-log', '日志总结请求失败（网络错误）'); };
            xhr.send(JSON.stringify(payload));
        } catch (e) { console.warn('[step-action] 日志总结异常', e); }
    },

    // ===== 保存/撤销：调用后端工具接口 =====
    _postStepAction: function(box, chat, toolName, extraBody, label) {
        var self = this;
        var _pid = chat && chat.projectId || (Store.data && Store.data.activeProjectId) || '';
        var body = extraBody || {};
        // 【并发隔离】保存 git 时记录本对话 chatId，撤销时按对话过滤
        if (toolName === 'git_save_step' && !body.chatId) body.chatId = String(chat && chat.id || '');
        if (_pid) body.path = '';
        try {
            var xhr = new XMLHttpRequest();
            xhr.open('POST', '/api/tools/' + toolName, true);
            xhr.setRequestHeader('Content-Type', 'application/json');
            xhr.timeout = 60000;
            xhr.onload = function() {
                var res = {};
                try { res = JSON.parse(xhr.responseText || '{}'); } catch (e) { console.warn('[组队生成] 响应非 JSON status=' + xhr.status); } // 【fix2#234】空 catch 收敛：解析失败有迹可循
                if (xhr.status === 200 && res.ok) {
                    var msg = label + '成功';
                    if (toolName === 'git_save_step') {
                        msg += (res.nothing_to_commit ? '（无文件改动，已记录步骤 ' + res.step + '）' : '，提交 ' + (res.commit || '') + '，步骤 ' + res.step);
                    } else if (toolName === 'undo_step') {
                        msg += '：已撤销步骤 ' + res.undone_step + '（' + (res.undone_message || '') + '），当前 HEAD ' + (res.head_now || '');
                    }
                    Store.addLog('info', chat.id, 'step-action', msg);
                    self._stepToast(msg, true);
                    // 保存git成功后：让大模型总结本步工作并沉淀 MD 日志
                    if (toolName === 'git_save_step') self._aiSummarizeStep(chat, res);
                } else {
                    var err = label + '失败: ' + (res.error || ('HTTP ' + xhr.status));
                    Store.addLog('error', chat.id, 'step-action', err);
                    self._stepToast(err, false);
                }
                try { self._onSendComplete && self._onSendComplete(box, chat); } catch (e) {}
            };
            xhr.onerror = function() {
                var err = label + '请求失败（网络错误）';
                Store.addLog('error', chat.id, 'step-action', err);
                self._stepToast(err, false);
            };
            // 点击保存时主动刷写所有待存数据（含流式动画中未落库的 AI 消息），确保消息不丢
            try { if (typeof Store !== 'undefined' && Store.flush) Store.flush(); } catch (e) {}
            xhr.send(JSON.stringify(body));
        } catch (e) {
            Store.addLog('error', chat.id, 'step-action', label + '异常: ' + e.message);
        }
    },

    // ===== 策划师：新开对话 + 任务扩展素材包（多轮扩展追问，结论回注原对话） =====
    // 与审核员同套路：新对话独立运行 + 完全继承原对话配置 + 箭头连接。
    // 区别：目的不是验证而是「任务扩展」——用户表达不够清晰时，给出扩展方向与澄清问题；
    // 结论以「【策划师结论】」开头输出，紫色箭头可点击把结论回注原对话。位置默认在原对话左上方。
    /* ==================== 施工队统一入口：双选模式弹窗 ==================== */
    /* 点「施工队」先弹双选：① 赛马开工（单开项目、独立 worktree 各干各的）② 协作开工（同项目共享现场分片共干一活） */
    _askTeamMode: function(box, chat) {
        var self = this;
        if (document.querySelector('._askteam-mask')) return; // 防重复弹窗
        var mask = document.createElement('div');
        mask.className = '_askteam-mask';
        mask.style.cssText = 'position:fixed;inset:0;z-index:100200;background:rgba(0,0,0,.45);display:flex;align-items:center;justify-content:center;';
        mask.innerHTML =
            '<div style="background:var(--bg1,#1e1e2e);color:var(--text,#eee);border:1px solid rgba(255,255,255,.15);border-radius:12px;min-width:420px;max-width:520px;padding:18px 20px;box-shadow:0 8px 30px rgba(0,0,0,.5);">' +
            '<div style="font-size:14px;font-weight:bold;margin-bottom:12px;">🚧 施工队开工模式</div>' +
            '<div style="display:flex;flex-direction:column;gap:10px;">' +
            '<button data-mode="crew" style="text-align:left;padding:12px 14px;cursor:pointer;border-radius:8px;border:1px solid rgba(255,255,255,.25);background:transparent;color:inherit;font-size:13px;">' +
            '<b>🐝 协作开工（同项目协作）</b><br><span style="font-size:12px;opacity:.75;">多窗共处同一共享现场，黑板分片认领、认领即锁文件，通过总线互相沟通共干一活</span></button>' +
            '<button data-mode="race" style="text-align:left;padding:12px 14px;cursor:pointer;border-radius:8px;border:1px solid rgba(255,255,255,.25);background:transparent;color:inherit;font-size:13px;">' +
            '<b>🏁 赛马开工（单开项目）</b><br><span style="font-size:12px;opacity:.75;">每队独立对话窗 + 物理隔离工作目录，互不干扰各干各的，完成后回收汇总对比择优</span></button>' +
            '</div>' +
            '<div style="text-align:right;margin-top:10px;"><button class="_askteam-cancel" style="padding:4px 12px;cursor:pointer;border-radius:6px;border:1px solid rgba(255,255,255,.2);background:transparent;color:inherit;font-size:12px;">取消</button></div>' +
            '</div>';
        var done = false;
        function fire(mode) {
            if (done) return; done = true;
            mask.remove();
            if (mode === 'race') {
                /* 赛马：保持原流程，先弹数量选择再逐队派出 */
                self._askCount('施工队', function (n) {
                    if (!window.ZFRace || typeof ZFRace.spawnTeam !== 'function') { self._stepToast('施工队模块未加载（chatbox-race.js）', false); return; }
                    for (var i = 0; i < n; i++) { (function (i) { setTimeout(function () { ZFRace.spawnTeam({ srcChatId: chat.id }); }, i * 800); })(i); }
                }, chat);
            } else if (mode === 'crew') {
                /* 协作：走 ZFCrew 派单（建黑板 → 注入协作协议 → 开协作窗 + 黑板面板） */
                if (!window.ZFCrew || typeof ZFCrew.dispatchCrew !== 'function') { self._stepToast('协作施工队模块未加载（chatbox-crew.js）', false); return; }
                /* 【零输入开工 v3】与赛马一致：先弹数量选择（1/2/3 或任意数字），选中即直接开工，不再二次确认 */
                self._askCount('施工队', function (n) {
                    ZFCrew.dispatchCrew(chat, n);
                }, chat);
            }
        }
        mask.querySelectorAll('button[data-mode]').forEach(function (b) {
            b.onclick = function () { fire(b.getAttribute('data-mode')); };
        });
        mask.querySelector('._askteam-cancel').onclick = function () { done = true; mask.remove(); };
        mask.addEventListener('mousedown', function (e) { if (e.target === mask) { done = true; mask.remove(); } });
        mask.addEventListener('keydown', function (e) { if (e.key === 'Escape') { done = true; mask.remove(); } });
        document.body.appendChild(mask);
    },

    /* ==================== 数量选择弹窗（防误点）：1/2/3 快捷键 + 任意数字输入 ==================== */
    /* 与「多角色选分组」同款的确认步骤：点击按钮后先弹数量选择，用户确认后才真正派单。 */
    /* 【派出角标】确认后把数量累加到 chat._spawnCount[roleKey]，按钮行重建时读取渲染徽标 */
    _askCount: function(roleLabel, cb, chat, opts) {
        var self = this;
        opts = opts || {};
        if (document.querySelector('._askcount-mask')) return; // 已有弹窗时忽略重复点击，防连开多个弹窗
        var mask = document.createElement('div');
        mask.className = '_askcount-mask';
        mask.style.cssText = 'position:fixed;inset:0;z-index:100200;background:rgba(0,0,0,.45);display:flex;align-items:center;justify-content:center;';
        /* 【弹窗级样式】hover/active 态（内联样式做不到）*/
        var st = document.createElement('style');
        st.textContent =
            '._askcount-mask ._askcount-quick{border:1px solid rgba(255,255,255,.25);background:transparent;color:inherit;transition:border-color .15s,background .15s;}' +
            '._askcount-mask ._askcount-quick:hover{border-color:#4da3ff;background:rgba(77,163,255,.15);}' +
            '._askcount-mask ._askcount-quick:active{background:rgba(77,163,255,.3);}' +
            '._askcount-mask ._askcount-go{background:#4da3ff;color:#fff;border:none;transition:background .15s;}' +
            '._askcount-mask ._askcount-go:hover{background:#66b2ff;}' +
            '._askcount-mask ._askcount-go:active{background:#3a8fe6;}' +
            '._askcount-mask ._askcount-cancel{transition:border-color .15s,color .15s;}' +
            '._askcount-mask ._askcount-cancel:hover{border-color:rgba(255,255,255,.5);color:#fff;}' +
            /* 【白色主题适配】light 主题下覆盖深色系硬编码边框/文字 */
            'html[data-theme="light"] ._askcount-mask ._askcount-quick{border-color:rgba(0,0,0,.2);}' +
            'html[data-theme="light"] ._askcount-mask ._askcount-cancel:hover{border-color:rgba(0,0,0,.45);color:#333;}' +
            'html[data-theme="light"] ._askcount-mask ._askcount-num,' +
            'html[data-theme="light"] ._askcount-mask ._askcount-note{border-color:rgba(0,0,0,.25);}' +
            'html[data-theme="light"] ._askcount-mask [style*="border:1px solid rgba(255,255,255,.1)"]{border-color:rgba(0,0,0,.12)!important;}';
        mask.appendChild(st);
        var card = document.createElement('div');
        card.style.cssText = 'background:var(--bg1,#1e1e2e);color:var(--text,#eee);border:1px solid rgba(255,255,255,.15);border-radius:12px;min-width:320px;max-width:380px;padding:16px 18px;box-shadow:0 8px 30px rgba(0,0,0,.5);';
        /* 【记忆上次数量】zf_last_spawn_count，读失败用默认 2 */
        var _lastN = 2;
        try { var _ln = parseInt(localStorage.getItem('zf_last_spawn_count'), 10); if (_ln >= 1 && _ln <= 20) _lastN = _ln; } catch (eN) {}
        card.innerHTML =
            '<div style="font-size:14px;font-weight:bold;margin-bottom:12px;">🚀 派出几名「' + roleLabel + '」？</div>' +
            /* ── 组0：自定义角色专属——一句话叮嘱输入框（置顶，先写叮嘱再选数量） ── */
            (opts.noteEnabled
                ? '<div style="border:1px solid rgba(255,163,77,.35);border-radius:8px;padding:10px 12px;margin-bottom:10px;">' +
                  '<div style="font-size:11px;opacity:.55;margin-bottom:8px;">🎭 用户叮嘱（可粘贴图片/大段文字）</div>' +
                  '<input type="text" class="_askcount-note" placeholder="如：帮我写五首诗 / 帮我审核一下（可 Ctrl+V 粘贴）" style="width:100%;padding:7px 10px;border-radius:6px;border:1px solid rgba(255,255,255,.25);background:transparent;color:inherit;font-size:12px;box-sizing:border-box;">' +
                  '<div class="_askcount-note-attach-bar" style="display:none;flex-wrap:wrap;gap:6px;align-items:center;margin-top:8px;"></div>' +
                  '<div style="font-size:10px;opacity:.45;margin-top:6px;">不预设职业；图片/长文本以 @卡片 引用，随素材包发给角色</div>' +
                  '</div>'
                : '') +
            /* ── 组1：选择数量 ── */
            '<div style="border:1px solid rgba(255,255,255,.1);border-radius:8px;padding:10px 12px;margin-bottom:10px;">' +
            '<div style="font-size:11px;opacity:.55;margin-bottom:8px;">数量</div>' +
            '<div style="display:flex;gap:8px;margin-bottom:8px;">' +
            '<button data-n="1" title="1 人独立完成" class="_askcount-quick" style="flex:1;padding:8px 0;cursor:pointer;border-radius:8px;font-size:15px;"><b>1</b><span style="display:block;font-size:10px;opacity:.6;">单人</span></button>' +
            '<button data-n="2" title="2 人双方案对照" class="_askcount-quick" style="flex:1;padding:8px 0;cursor:pointer;border-radius:8px;font-size:15px;"><b>2</b><span style="display:block;font-size:10px;opacity:.6;">双视角</span></button>' +
            '<button data-n="3" title="3 人集思广益" class="_askcount-quick" style="flex:1;padding:8px 0;cursor:pointer;border-radius:8px;font-size:15px;"><b>3</b><span style="display:block;font-size:10px;opacity:.6;">智囊团</span></button>' +
            '</div>' +
            '<div style="display:flex;gap:8px;align-items:center;">' +
            '<span style="font-size:12px;opacity:.7;">自定义：</span>' +
            '<input type="number" class="_askcount-num" min="1" max="20" value="' + _lastN + '" style="padding:6px 8px;border-radius:6px;border:1px solid rgba(255,255,255,.25);background:transparent;color:inherit;width:70px;">' +
            '<span style="font-size:11px;opacity:.45;">回车即派</span>' +
            '</div>' +
            '</div>' +
            /* ── 组2：回收方式 ── 【2026-11-01 彻底移除自动返回】自动回收勾选框本版本隐藏（功能已停用，展示即误导）；逻辑保留 */
            /* ('<div style="border:1px solid rgba(255,255,255,.1);border-radius:8px;padding:10px 12px;margin-bottom:12px;">' +
             '<div style="font-size:11px;opacity:.55;margin-bottom:8px;">回收</div>' +
             '<label style="display:flex;align-items:center;gap:6px;font-size:12px;color:#ffe0b2;cursor:pointer;margin-bottom:4px;">' +
             '<input type="checkbox" class="_askcount-auto" style="cursor:pointer;">♻ ' + (roleLabel === '审核员' ? '自动回收重审核（有问题自动二审，直至合格）' : '自动回收（全员答完自动回注一次）') + '</label>' +
             '</div>') + */
            ('') +
            /* ── 组2.5：策划师专属——【v5.5.0】施工队相关选项本版本隐藏，以后再开发；逻辑保留不受影响 ── */
            /* (roleLabel === '策划师'
                ? '<div style="border:1px solid rgba(255,255,255,.1);border-radius:8px;padding:10px 12px;margin-bottom:12px;">' +
                  '<div style="display:flex;justify-content:space-between;align-items:center;cursor:pointer;" class="_zfexec-toggle">' +
                  '<span style="font-size:12px;opacity:.75;">🔧 分组施工（默认关）</span>' +
                  '<span class="_zfexec-arrow" style="font-size:11px;opacity:.5;">展开 ▾</span></div>' +
                  '<div class="_zfexec-panel" style="display:none;margin-top:10px;">' +
                  '<div style="font-size:11px;opacity:.55;margin-bottom:8px;">任务需拆给多个施工组时才用，策划师会按份数提前拆好任务书。</div>' +
                  '<div style="display:flex;gap:8px;align-items:center;">' +
                  '<span style="font-size:12px;opacity:.7;">🐝 分成几份：</span>' +
                  '<input type="number" class="_zfexec-split" min="2" max="20" value="3" style="padding:6px 8px;border-radius:6px;border:1px solid rgba(255,255,255,.25);background:transparent;color:inherit;width:70px;">' +
                  '<span style="font-size:11px;opacity:.45;">不填=不启用</span>' +
                  '</div>' +
                  '</div></div>'
                : '') + */
            ('') +
            /* ── 组3：行动条（取消靠左弱化，派出主按钮靠右） ── */
            '<div style="display:flex;justify-content:space-between;align-items:center;">' +
            (opts.extraMode === 'multi'
                ? '<span class="_askcount-multi" style="font-size:12px;color:#ffce7a;cursor:pointer;text-decoration:underline;">🎭 多角色探讨</span>'
                : '<span></span>') +
            '<div style="display:flex;gap:8px;">' +
            '<button class="_askcount-cancel" style="padding:6px 14px;cursor:pointer;border-radius:6px;border:1px solid rgba(255,255,255,.2);background:transparent;color:inherit;font-size:12px;">取消</button>' +
            '<button class="_askcount-go" style="padding:6px 20px;cursor:pointer;border-radius:6px;font-size:13px;font-weight:bold;">🚀 派出</button>' +
            '</div>' +
            '</div>';
        mask.appendChild(card);
        var done = false;
        /* 【自动回收模式】开关状态持久化：优先 UserSettings（服务器文件，跨重启不丢），localStorage 兜底 */
        var autoChk = null;
        var _readAutoGather = function () {
            try {
                if (window.UserSettings && typeof UserSettings.get === 'function') {
                    var v = UserSettings.get('zf_auto_gather', null);
                    if (v === '1' || v === 1 || v === true) return true;
                    if (v === '0' || v === 0 || v === false) return false;
                }
            } catch (eU) {}
            try { return localStorage.getItem('zf_auto_gather') === '1'; } catch (eL) { return false; }
        };
        var _writeAutoGather = function (on) {
            try { localStorage.setItem('zf_auto_gather', on ? '1' : '0'); } catch (eL) {}
            try { if (window.UserSettings && typeof UserSettings.set === 'function') UserSettings.set('zf_auto_gather', on ? '1' : '0'); } catch (eU) {}
        };
        try {
          autoChk = mask.querySelector('._askcount-auto');
          autoChk.checked = _readAutoGather();
          autoChk.addEventListener('change', function () {
            _writeAutoGather(autoChk.checked);
          });
        } catch (eAuto) {}
        /* 【高级分组施工】默认收起，点击展开/收起 */
        try {
            var _tg = mask.querySelector('._zfexec-toggle');
            if (_tg) _tg.addEventListener('click', function () {
                var panel = mask.querySelector('._zfexec-panel');
                var arrow = mask.querySelector('._zfexec-arrow');
                var open = panel.style.display !== 'none';
                panel.style.display = open ? 'none' : 'block';
                arrow.textContent = open ? '展开 ▾' : '收起 ▴';
            });
        } catch (eTg) {}
        function fire(n) {
            if (done) return; done = true;
            /* 【2026-11-01 彻底移除自动返回】凭证永不写入；存储键 zf_auto_gather 保留仅作历史痕迹 */
            try { window._zfAutoGatherNext = 0; window._zfGatherExpireWarned = false; } catch (e) {}
            n = Math.max(1, Math.min(20, parseInt(n, 10) || 1));
            /* 【执行方式】策划师弹窗里选的“后期归谁干”，存一次性标志供 _thinkerExpandSend 消费（60秒有效） */
            try {
                var _splitEl = mask.querySelector('._zfexec-split');
                var _splitN = _splitEl ? Math.max(0, Math.min(20, parseInt(_splitEl.value, 10) || 0)) : 0;
                /* 份数>2 才算启用分组施工；不填/收起=默认单AI直接干 */
                var _panel = mask.querySelector('._zfexec-panel');
                var _opened = _panel && _panel.style.display !== 'none';
                window._zfPlannerExecNext = (roleLabel === '策划师' && _opened && _splitN >= 2) ? { mode: 'crew', n: _splitN, ts: Date.now() } : null;
            } catch (eExec) {}
            /* 【用户叮嘱】自定义角色弹窗：读取叮嘱输入框，非空则存一次性全局标志供 _customExpand 消费（60秒有效） */
            try {
                var _att0;
                var _noteEl = mask.querySelector('._askcount-note');
                var _note = _noteEl ? String(_noteEl.value || '').trim() : '';
                window._zfCustomNoteNext = (_noteEl && _note) ? { note: _note.slice(0, 500), ts: Date.now(), imgs: ((_att0 = mask._noteAttachments) ? _att0.imgs.slice() : []), pastes: ((_att0 = mask._noteAttachments) ? _att0.pastes.slice() : []) } : null;
            } catch (eNote) {}
            mask.remove(); cb(n);
        }
        function fireCount(n) {
            n = Math.max(1, Math.min(20, parseInt(n, 10) || 1));
            try { localStorage.setItem('zf_last_spawn_count', String(n)); } catch (e) {}
            try { self._bumpSpawnCount(roleLabel, n, chat); } catch (e) {}
            fire(n);
        }
        mask.querySelectorAll('button[data-n]').forEach(function (b) {
            b.onclick = function () { fireCount(b.getAttribute('data-n')); };
        });
        mask.querySelector('._askcount-go').onclick = function () { fireCount(mask.querySelector('._askcount-num').value); };
        var inp0 = mask.querySelector('._askcount-num');
        inp0.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); fireCount(inp0.value); } });
        mask.querySelector('._askcount-cancel').onclick = function () { done = true; mask.remove(); };
        var multiLink = mask.querySelector('._askcount-multi');
        if (multiLink) {
            multiLink.onclick = function () {
                done = true; mask.remove();
                self._multiRole(opts.box, chat);
            };
        }
        mask.addEventListener('mousedown', function (e) { if (e.target === mask) { done = true; mask.remove(); } });
        mask.addEventListener('keydown', function (e) { if (e.key === 'Escape') { done = true; mask.remove(); } });
        document.body.appendChild(mask);
        /* 【粘贴附件】自定义角色叮嘱框支持 Ctrl+V 粘贴图片/大段文字 → 卡片化（@图N / @粘贴N） */
        setTimeout(function () {
            try {
                var _noteEl2 = mask.querySelector('._askcount-note');
                var _bar = mask.querySelector('._askcount-note-attach-bar');
                if (!_noteEl2 || !_bar) return;
                var _att = { imgs: [], pastes: [] };
                mask._noteAttachments = _att;
                var _render = function () {
                    var html = '';
                    _att.imgs.forEach(function (m) {
                        html += '<span style="position:relative;display:inline-flex;align-items:center;" title="@图' + m.n + '">'
                            + '<img src="' + m.dataUrl + '" style="width:44px;height:44px;object-fit:cover;border-radius:6px;border:1px solid rgba(255,255,255,.2);">'
                            + '<span style="position:absolute;top:-6px;left:-6px;background:#4a90d9;color:#fff;font-size:10px;padding:2px 4px;border-radius:8px;">@图' + m.n + '</span>'
                            + '<button type="button" data-del-img="' + m.n + '" style="position:absolute;top:-6px;right:-6px;border:none;background:rgba(0,0,0,.6);color:#fff;border-radius:50%;width:16px;height:16px;font-size:11px;cursor:pointer;line-height:1;">×</button></span>';
                    });
                    _att.pastes.forEach(function (m) {
                        var _prev = String(m.text).replace(/\s+/g, ' ').trim().substring(0, 24) + (String(m.text).length > 24 ? '…' : '');
                        html += '<span style="display:inline-flex;align-items:center;gap:4px;padding:3px 8px;border:1px solid var(--border,#4a4a5a);border-radius:10px;background:var(--bg-soft,#2a2a3a);font-size:11px;max-width:220px;" title="粘贴内容(' + String(m.text).length + '字符)">'
                            + '<b style="color:#7aa2ff;">@粘贴' + m.n + '</b><span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">📋 ' + _prev + '</span>'
                            + '<button type="button" data-del-paste="' + m.n + '" style="border:none;background:none;color:#888;cursor:pointer;font-size:13px;padding:0 2px;">×</button></span>';
                    });
                    _bar.innerHTML = html;
                    _bar.style.display = (_att.imgs.length || _att.pastes.length) ? 'flex' : 'none';
                    _bar.querySelectorAll('[data-del-img]').forEach(function (b) {
                        b.onclick = function (ev) { ev.stopPropagation(); var n = parseInt(this.getAttribute('data-del-img'), 10); _att.imgs = _att.imgs.filter(function (m) { return m.n !== n; }); _render(); };
                    });
                    _bar.querySelectorAll('[data-del-paste]').forEach(function (b) {
                        b.onclick = function (ev) { ev.stopPropagation(); var n = parseInt(this.getAttribute('data-del-paste'), 10); _att.pastes = _att.pastes.filter(function (m) { return m.n !== n; }); _render(); };
                    });
                };
                _noteEl2.addEventListener('paste', function (e) {
                    try {
                        var items = (e.clipboardData && e.clipboardData.items) || [];
                        var files = [];
                        for (var i = 0; i < items.length; i++) {
                            if (items[i].kind === 'file' && /^image\//.test(items[i].type || '')) { var f = items[i].getAsFile(); if (f) files.push(f); }
                        }
                        if (files.length) {
                            e.preventDefault();
                            var _seqI = (_att.imgs.length ? Math.max.apply(null, _att.imgs.map(function (m) { return m.n; })) : 0);
                            files.forEach(function (f) {
                                var fr = new FileReader();
                                fr.onload = function () { _seqI++; _att.imgs.push({ n: _seqI, dataUrl: fr.result }); _render(); };
                                fr.readAsDataURL(f);
                            });
                            return;
                        }
                        var ptext = e.clipboardData.getData('text/plain');
                        if (ptext && (ptext.length > 80 || /\r?\n/.test(ptext))) {
                            e.preventDefault();
                            var _seqP = (_att.pastes.length ? Math.max.apply(null, _att.pastes.map(function (m) { return m.n; })) : 0) + 1;
                            _att.pastes.push({ n: _seqP, text: ptext });
                            _render();
                            var _tok = ' @粘贴' + _seqP + ' ';
                            var _st = _noteEl2.selectionStart || _noteEl2.value.length;
                            _noteEl2.value = _noteEl2.value.slice(0, _st) + _tok + _noteEl2.value.slice(_noteEl2.selectionEnd || _st);
                        }
                    } catch (eP) {}
                });
            } catch (eAtt) {}
        }, 0);
    },

    /* ==================== 派出数量累计（按钮右上角徽标数据源） ==================== */
    /* 按角色名累加到当前对话 chat._spawnCount；存 chat 对象而非全局，切换对话各自独立 */
    _spawnRoleKey: function(roleLabel) {
        var s = String(roleLabel || '');
        if (s.indexOf('审核') >= 0 || s.indexOf('质检') >= 0) return '审核员';
        if (s.indexOf('策划') >= 0) return '策划师';
        if (s.indexOf('施工') >= 0) return '施工队';
        return s;
    },
    _bumpSpawnCount: function(roleLabel, n, chat) {
        try {
            var self = this;
            if (!chat) return;
            if (!chat._spawnCount) chat._spawnCount = {};
            var key = self._spawnRoleKey(roleLabel);
            chat._spawnCount[key] = (chat._spawnCount[key] || 0) + n;
            // 徽标刷新：【只刷本对话】只在 chat 自己的弹窗范围内找按钮，严禁 document 全局刷（会串到别的对话）
            self._refreshSpawnBadges(chat);
        } catch (e) {}
    },
    /* 【存活口径】实时统计本对话派出的、当前仍存活的子对话数量：
       策划师=_isThinkerChat+_thinkerSrcId / 审核员=_isQcChat+_qcSrcId / 施工队=_raceSrcId（派出时回填）。
       子对话关闭后自动减一，全部关闭返回 0（角标消失）。返回 -1 表示统计失败（调用方回退累计口径）。 */
    _aliveSpawnCount: function(chat, key) {
        try {
            var n = 0;
            var boxes = (typeof App !== 'undefined' && App.chatBoxes) || [];
            boxes.forEach(function(c) {
                var el = c && c.el;
                if (!el) return;
                /* 【单一真源】唯一路径走 ZFChildRel（chatbox-child-rels.js L305 先于本文件 L360 加载，
                   顺序由 index.html 保证，2026-11-09 回退分支已按挂账删除） */
                var rel = window.ZFChildRel.childKeyOf(el);
                if (rel && String(rel.key) === String(key) && String(rel.srcId) === String(chat.id)) n++;
            });
            return n;
        } catch (e) { return -1; }
    },
    /* 只刷新本对话弹窗内的派出角标按钮 */
    _refreshSpawnBadges: function(chat) {
        try {
            if (!chat || !chat.el) return;
            var self = this;
            Array.prototype.forEach.call(chat.el.querySelectorAll('button[data-spawn-role]'), function(b) {
                self._renderSpawnBadge(b, chat);
            });
        } catch (e) {}
    },
    _renderSpawnBadge: function(btn, chat) {
        try {
            var key = btn.getAttribute('data-spawn-role');
            /* 【存活口径优先】优先实时统计存活子窗口数；统计失败再回退历史累计数 */
            var alive = this._aliveSpawnCount(chat, key);
            var n = (alive >= 0) ? alive : ((chat && chat._spawnCount && chat._spawnCount[key]) || 0);
            var badge = btn.querySelector('._spawn-badge');
            if (n > 0) {
                if (!badge) {
                    badge = document.createElement('span');
                    badge.className = '_spawn-badge';
                    badge.style.cssText = 'position:absolute;top:-6px;right:-4px;min-width:15px;height:15px;line-height:15px;padding:0 4px;border-radius:8px;background:#e53935;color:#fff;font-size:10px;font-weight:bold;text-align:center;box-shadow:0 1px 3px rgba(0,0,0,.5);pointer-events:none;';
                    btn.appendChild(badge);
                }
                badge.textContent = n;
                badge.title = key + '：本对话当前存活 ' + n + ' 名子对话（关闭一个减一，全部关闭消失）';
                btn.style.position = 'relative';
            } else if (badge) {
                badge.remove();
            }
        } catch (e) {}
    },
    /* 【关窗联动】子对话（策划师/审核员/施工队）关闭时，刷新其来源对话的角标数字。
       存活口径下无需手动减数——关窗后 App.chatBoxes 里少一个，重刷即自动减一/归零消失。 */
    _installSpawnBadgeCloseHook: function() {
        try {
            if (typeof App === 'undefined' || typeof App.closeChatBox !== 'function') return;
            if (App._zfSpawnBadgeHooked) return;
            App._zfSpawnBadgeHooked = true;
            var self = this;
            var _origClose = App.closeChatBox;
            App.closeChatBox = function (chat) {
                /* 【P6 关闭语义正式版】_minimizedToTitle=最小化，对话仍存活，不触发角标减一刷新 */
                /* P6 timing fix: call chain first, flag is set inside, then decide. */
                var r = _origClose.apply(this, arguments);
                if (chat && chat._minimizedToTitle) return r;
                try {
                    var el = chat && chat.el;
                    if (el) {
                        var srcId = el._thinkerSrcId || el._qcSrcId || el._raceSrcId || el._customSrcId || null;
                        if (srcId != null) {
                            setTimeout(function () {
                                try {
                                    var boxes = (typeof App !== 'undefined' && App.chatBoxes) || [];
                                    for (var i = 0; i < boxes.length; i++) {
                                        if (String(boxes[i].id) === String(srcId)) { self._refreshSpawnBadges(boxes[i]); break; }
                                    }
                                } catch (e2) {}
                            }, 300); /* 等关窗动画/chatBoxes 移除完成后再刷 */
                        }
                    }
                } catch (e) {}
                return r;
            };
        } catch (e) {}
    },

});

