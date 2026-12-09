/* ===== 自 agent-01-project-memory.js 巨石拆分（2026-12-02，步骤4 前端巨石治理）=====
 * 本件区间：原 L2482-3288 ｜ 功能域：自定义角色 _customExpand + 思维者 _thinkerExpand/_thinkerExpandSend + _resolveChatProjPath
 * 形态：Object.assign(App,{{...}}) 追加挂载，方法名不变，与 base(agent-01-project-memory.js) 等价分体；
 * 依赖：base 的 _msgText（同页全局）与 App 方法互调，加载须在 base 之后、agent-01b-crew-actions.js 之前。
 */
Object.assign(App, {
    _customExpand: function(box, chat) {
        var self = this;
        // 消费一次性叮嘱标志（_askCount fire 时写入，60 秒有效；多窗派出共享同一叮嘱）
        var _note = '';
        var _cnAtt = { imgs: [], pastes: [] };
        try {
            var _cn = window._zfCustomNoteNext;
            if (_cn && _cn.note && (Date.now() - (_cn.ts || 0) < 60000)) {
                _note = String(_cn.note).trim();
                _cnAtt.imgs = (_cn.imgs || []).slice();
                _cnAtt.pastes = (_cn.pastes || []).slice();
            }
            if (_note) window._zfCustomNoteNext = null; // 首窗消费
        } catch (eN) {}
        if (!_note) { _note = String(localStorage.getItem('zf_last_custom_note') || ''); }
        /* 【Bug五师 v2 2026-11-16】消费 _zfBugRoleNext（crew-panel 的 _openBugRole 写入）：指定专属角色+叮嘱。
           60 秒有效；有专属角色但无叮嘱时放行（角色 prompt 即任务来源），无角色无叮嘱才拦截。 */
        var _bugRole = null;
        try {
            var _br = window._zfBugRoleNext;
            if (_br && _br.role && (Date.now() - (_br.ts || 0) < 60000)) {
                _bugRole = _br.role;
                if (_br.note) { _note = String(_br.note).trim(); try { localStorage.setItem('zf_last_custom_note', _note); } catch (eBN) {} }
                window._zfBugRoleNext = null;
            }
        } catch (eBug) {}
        /* 【Bug五师 v2 修复】有专属角色但无叮嘱时放行（角色 prompt 即任务来源），无角色无叮嘱才拦截 */
        if (!_note && !_bugRole) {
            Store.addLog('warn', chat.id, 'custom', '自定义角色失败：用户叮嘱为空');
            self._stepToast('自定义角色失败：请在弹窗中输入一句话叮嘱', false);
            return;
        }
        try { localStorage.setItem('zf_last_custom_note', _note); } catch (e) {}
        // 收集原对话上下文（与策划师同口径：全量问答、跳过各类素材包消息）
        var _firstQ = '';
        var _allPairs = [];
        var _cur = null;
        for (var _i = 0; _i < chat.history.length; _i++) {
            var _h = chat.history[_i];
            if (!_h) continue;
            if (_h.role === 'assistant' && !_h._meta) {
                if (_cur) { _cur.a = (_cur.a ? _cur.a + '\n' : '') + (_h.content || ''); }
                continue;
            }
            var _tc = _msgText(_h);
            if (_h.role === 'user' && !_h._guardInject && !_h._verifyRound && !_h._continueRound && !_h._thinkerRound && !_h._summarizerRound && !_h._customRound && _tc.indexOf('（策划师素材包') !== 0 && _tc.indexOf('（总结师素材包') !== 0 && _tc.indexOf('（审核员素材包') !== 0 && _tc.indexOf('（自定义素材包') !== 0) {
                _cur = { q: _tc, a: '' };
                _allPairs.push(_cur);
                if (!_firstQ) _firstQ = _tc;
            }
        }
        if (!_allPairs.length) {
            /* 【空对话放行 2026-10-31】派出团队允许空对话+一句叮嘱直接派出（叮嘱即任务来源）；
               下游 firstQ/完整对话记录均为条件注入，无内容时自动省略，不再拦截 */
            Store.addLog('info', chat.id, 'custom', '自定义角色：原对话无消息，以一句话叮嘱为任务直接派出');
        }
        var _srcRoleName = '';
        try {
            var _sr = JSON.parse(localStorage.getItem('zf_role_chat_' + chat.id) || 'null');
            if (_sr && _sr.name) _srcRoleName = String(_sr.name);
        } catch (e) {}
        var _projPath = '';
        var _projName = '';
        var _pid = chat.projectId || (typeof Store !== 'undefined' && Store.data && Store.data.activeProjectId) || (typeof App !== 'undefined' && App._activeProjectId) || '';
        var _projSrc = (typeof App !== 'undefined' && App._projAllProjects) ? App._projAllProjects : (typeof Store !== 'undefined' && Store.data && Store.data.projects ? Store.data.projects : []);
        if (_projSrc && _pid) {
            for (var _pi = 0; _pi < _projSrc.length; _pi++) {
                if (String(_projSrc[_pi].id) === String(_pid)) { _projName = _projSrc[_pi].name || _projSrc[_pi].title || ''; _projPath = _projSrc[_pi].folder_path || _projSrc[_pi].path || _projSrc[_pi].folder || ''; break; }
            }
        }
        /* 【四要素溯源】项目名/对话主题/时间/所属智能体——结论回注时必须全部带上 */
        var _chatTitle = String(chat.title || '');
        try { if (!_chatTitle && chat.el) { var _te0 = chat.el.querySelector('.title'); if (_te0) _chatTitle = String(_te0.textContent || '').trim(); } } catch (eT2) {}
        var _nowStr = (function () { var _d = new Date(); function _p2(n) { return (n < 10 ? '0' : '') + n; } return _d.getFullYear() + '-' + _p2(_d.getMonth() + 1) + '-' + _p2(_d.getDate()) + ' ' + _p2(_d.getHours()) + ':' + _p2(_d.getMinutes()); })();
        // ===== 组装素材包 =====
        var lines = [];
        lines.push('【自定义任务】你是一个自定义角色：不预设职业，职责完全由下方「用户叮嘱」决定——叮嘱是写诗就当写手，叮嘱是审核就当审核员，叮嘱是翻译就当翻译。请严格按叮嘱行事，不要越界做叮嘱之外的事。');
        lines.push('');
        lines.push('== 用户叮嘱（你的职责） ==');
        lines.push(_note);
        /* 【粘贴附件】把 @图N / @粘贴N 卡片对应的实际素材追加进素材包 */
        try {
            if (_cnAtt.imgs && _cnAtt.imgs.length) {
                lines.push('');
                lines.push('== 叮嘱附带图片 ==');
                _cnAtt.imgs.forEach(function (m) { lines.push('@图' + m.n + '：(见本条消息附带的第 ' + m.n + ' 张图片)'); });
            }
            if (_cnAtt.pastes && _cnAtt.pastes.length) {
                lines.push('');
                lines.push('== 叮嘱附带粘贴内容 ==');
                _cnAtt.pastes.forEach(function (m) {
                    lines.push('@粘贴' + m.n + ' 开始 >>>');
                    lines.push(String(m.text));
                    lines.push('<<< @粘贴' + m.n + ' 结束');
                });
            }
        } catch (eAtt2) {}
        lines.push('');
        lines.push('== 项目路径 ==');
        lines.push(_projPath || '（未提供）');
        if (_srcRoleName) lines.push('原对话角色：' + _srcRoleName + '（新对话已继承该角色人设与口吻，请以同一角色身份行事）');
        if (_firstQ) lines.push('任务最初的问题（源头）：' + String(_firstQ).replace(/\s+/g, ' ').trim().slice(0, 800));
        var _pairs = _allPairs;
        if (_pairs.length) {
            lines.push('');
            lines.push('== 完整对话记录（原对话全部用户提问与 AI 回答，按时间正序） ==');
            var _PAIR_Q_MAX = 2000, _PAIR_A_HEAD = 1200, _PAIR_A_TAIL = 1200;
            var _PAIR_TOTAL_BUDGET = 80000;
            var _est = 0;
            _pairs.forEach(function (p) { _est += Math.min(String(p.q || '').length, _PAIR_Q_MAX) + Math.min(String(p.a || '').length, _PAIR_A_HEAD + _PAIR_A_TAIL); });
            var _overBudget = _est > _PAIR_TOTAL_BUDGET;
            if (_overBudget) lines.push('（注：原对话轮次极多，已按预算压缩——较近轮次保留完整内容，更早轮次仅保留摘要）');
            var _half = Math.floor(_pairs.length / 2);
            _pairs.forEach(function (p, i) {
                var _q = String(p.q || '').replace(/\s+/g, ' ').trim();
                var _a = String(p.a || '').trim();
                var _over = false;
                if (_overBudget && i < _half) {
                    _over = true;
                    _q = _q.slice(0, 300) + (_q.length > 300 ? '…（截断）' : '');
                    _a = _a.slice(0, 200) + (_a.length > 200 ? '…（摘要）' : '');
                }
                if (!_over && _q.length > _PAIR_Q_MAX) _q = _q.slice(0, _PAIR_Q_MAX) + '…（截断）';
                lines.push('');
                lines.push('【第 ' + (i + 1) + ' 轮 · 用户】' + _q);
                if (_a) {
                    var _cut = _over ? _a : (_a.length > (_PAIR_A_HEAD + _PAIR_A_TAIL) ? (_a.slice(0, _PAIR_A_HEAD) + '\n……（中间省略）……\n' + _a.slice(-_PAIR_A_TAIL)) : _a);
                    lines.push('【第 ' + (i + 1) + ' 轮 · AI】' + _cut);
                } else {
                    lines.push('【第 ' + (i + 1) + ' 轮 · AI】（该问题尚未被回答）');
                }
            });
            lines.push('');
            lines.push('（共 ' + _pairs.length + ' 轮问答，以上为原对话完整脉络）');
        }
        lines.push('');
        lines.push('== 你的任务 ==');
        lines.push('1. 先读懂「用户叮嘱」，明确自己此刻的职业与职责；若叮嘱需要结合上下文理解，从上方完整对话记录中提取所需信息；');
        lines.push('2. 若项目路径有效且叮嘱与项目相关，允许使用工具（read_file/search_in_files/run_code 等）先调查再干活；叮嘱与项目无关（如写诗）则忽略项目噪音，直接按叮嘱输出；');
        lines.push('3. 若任务需要修改代码文件，修改完成后执行 git 保存：cd 到「== 项目路径 ==」目录，git add -A 后按「[答] 改动摘要(涉及文件名)」格式提交（20字内）；不需要改代码的任务跳过本条；');
        lines.push('4. 多名自定义角色并行时，你是其中之一，输出保持独立判断，不要假设能看到其他角色的结论；');
        lines.push('5. 【调查黑板规范】多名自定义角色的调查结论统一落盘共享黑板，防止各查各的乱套：');
        lines.push('   - 开工前先用 project_record 的 list/search 查看「调查黑板」目录是否已有同类调查，避免重复劳动；');
        lines.push('   - 你的调查结论/产出用 project_record append 追加到「调查黑板」下按任务命名的板子（文件名格式：调查-<任务主题>-<日期YYYYMMDD>，如 调查-根目录垃圾文件-20261015）；');
        lines.push('   - 板子内只追加不修改已有内容（append-only），每条结论一行，格式：【结论】<编号> <一句话结论>（涉及文件/证据简注）；');
        lines.push('   - 完成时在「_索引.md」板追加一行索引：| <日期时间> | <板子名> | <一句话查了什么> |，供后来者快速了解已查内容；');
        lines.push('   - 黑板是共享读+受约束写：读自由（任何人可 list/read 全部板子），写只许 append 到自己的板子和索引行，严禁改写/删除他人条目。');
        lines.push('6. 完成后，最后必须单独一行以「【自定义·结论】」开头，用 3~5 条编号行动项/成果摘要输出你的核心产出（单行内完成），供主对话一键回收。');
        lines.push('   格式示例：【自定义·结论】① 成果X；② 成果Y；③ 建议Z（这条会通过统一前缀回注原对话）');
        var _prompt = lines.join('\n');
        /* 【Bug五师 v2】专属角色注入：素材包首行改为专项任务声明 + 角色设定，钉死该师的职责红线 */
        if (_bugRole) {
            var _brHead = '【' + (_bugRole.name || 'Bug专项') + '专项任务】你本次以「' + (_bugRole.name || 'Bug专项') + '」身份行事，职责与红线以下方角色设定为准，严格按其行事不要越界。\n\n== 角色设定（职责与红线） ==\n' + String(_bugRole.prompt || '') + '\n\n';
            if (_prompt.indexOf('【自定义任务】') === 0) _prompt = _brHead + _prompt.slice('【自定义任务】'.length + 1);
            else _prompt = _brHead + _prompt;
        }
        // ===== 新开对话（复刻策划师链路：定位/继承/箭头/发送） =====
        var selfApp = (typeof App !== 'undefined') ? App : null;
        if (!selfApp || typeof selfApp.createChatBox !== 'function') {
            Store.addLog('error', chat.id, 'custom', '自定义角色失败：无法创建新对话');
            self._stepToast('自定义角色失败：无法创建新对话', false);
            return;
        }
        var canvasArea = document.getElementById('canvasArea');
        var _srcL = NaN, _srcT = NaN;
        /* 【2026-11-26 派出不再踢出专注模式】改为取 host 前真实坐标快照，无快照回退 rect 反算（见下） */
        try { if (window._zfFocusActive && window.zfFocusMode && typeof window.zfFocusMode.realPos === 'function') { var _fp = window.zfFocusMode.realPos(chat.id); if (_fp) { _srcL = Math.round(_fp.left); _srcT = Math.round(_fp.top); } } } catch (eZF) {}
        try {
            var _sc0 = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1;
            if (!(_sc0 > 0)) _sc0 = 1;
            var _cv0 = (window.App && typeof App.canvasGetView === 'function') ? (App.canvasGetView() || { x: 0, y: 0 }) : { x: 0, y: 0 };
            var _r0 = chat.el.getBoundingClientRect();
            var _caR0 = canvasArea ? canvasArea.getBoundingClientRect() : { left: 0, top: 0 };
            if (isNaN(_srcL) || isNaN(_srcT)) {
              _srcL = Math.round((_r0.left - _caR0.left - (_cv0.x || 0)) / _sc0);
              _srcT = Math.round((_r0.top - _caR0.top - (_cv0.y || 0)) / _sc0);
            }
        } catch (eSrc0) {}
        var _stL = parseFloat(chat.el && chat.el.style.left), _stT = parseFloat(chat.el && chat.el.style.top);
        if (isFinite(_stL) && isFinite(_stT) && (isNaN(_srcL) || isNaN(_srcT) || Math.abs(_srcL - _stL) + Math.abs(_srcT - _stT) > 1500)) { _srcL = _stL; _srcT = _stT; }
        if (isNaN(_srcL)) _srcL = parseInt(chat.el && chat.el.style.left, 10) || 0;
        if (isNaN(_srcT)) _srcT = parseInt(chat.el && chat.el.style.top, 10) || 0;
        var _srcW = (chat.el && chat.el.offsetWidth) || 420;
        var _srcH = 520;
        try {
            var _sc = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1;
            if (!(_sc > 0)) _sc = 1;
            if (chat && chat.el && chat.el.offsetHeight) _srcH = chat.el.offsetHeight; /* 【位置偏下修复】offsetHeight 是布局像素，不受 transform 缩放影响，除以 scale 反而把源窗高度放大 1/scale 倍，scale<1（缩小视图）时新窗被推到视口外很远 → 看不见+位置特别靠下 */
        } catch (e) {}
        var _cIdx = 0;
        try { _cIdx = Math.max(0, ((window.ZFSwarm && window.ZFSwarm.nextIdxFor) ? window.ZFSwarm.nextIdxFor(chat.id, 'custom') : 1) - 1); } catch (eIdx) {}
                /* 【专注模式修复2026-11-26】源窗被 host 进专注舞台时 offsetWidth/Height 是全屏值，
           改用 zfFocusMode.realPos 快照里的 host 前真实宽高，避免新窗飞到老远 */
        try { if (window._zfFocusActive && window.zfFocusMode && zfFocusMode.realPos) { var _frsz = zfFocusMode.realPos(chat.id); if (_frsz && _frsz.w > 0) _srcW = _frsz.w; if (_frsz && _frsz.h > 0) _srcH = _frsz.h; } } catch (eFSz) {}
        var _cX = _srcL + _srcW + 50 + _cIdx * 50, _cY = _srcT + _srcH + 50 + _cIdx * 50; /* 【2026-11-30 用户令「并排至少50px」】贴靠与级联间距 10/20 → 50/50 */
        if (!isFinite(_cX)) _cX = 120;
        if (!isFinite(_cY)) _cY = 120;
        var _srcMid = '';
        try {
            _srcMid = (typeof App !== 'undefined' && typeof App._toolMasterResolveModelId === 'function') ? (App._toolMasterResolveModelId(chat) || '') : '';
        } catch (e) {}
        if (!_srcMid) _srcMid = chat.modelId || '';
        var newChat = selfApp.createChatBox(_cX, _cY, _srcMid || null, true);
        if (!newChat) {
            self._stepToast('自定义角色失败：新对话创建被拦截（窗口数量限制）', false);
            return;
        }
        try {
            var _pinFn = function () {
                try {
                    if (!newChat.el || !document.body.contains(newChat.el)) return;
                    var _curL = parseFloat(newChat.el.style.left), _curT = parseFloat(newChat.el.style.top);
                    var _dL = Math.abs(_curL - _cX), _dT = Math.abs(_curT - _cY);
                    if ((_dL > 1 || _dT > 1) && Math.max(_dL, _dT) < 400) {
                        newChat.el.style.left = _cX + 'px';
                        newChat.el.style.top = _cY + 'px';
                    }
                } catch (ePin) {}
            };
            _pinFn();
            [0, 60, 200, 450, 800].forEach(function (ms) { setTimeout(_pinFn, ms); });
        } catch (ePin0) {}
        // 定位/存活标记（存活口径：_isCustomChat + _customSrcId）
        try {
            newChat.el._isCustomChat = true;
            newChat.el._customSrcId = chat.id;
            // 【收口箭头】自定义角色也进蜂群注册表：≥2 个自定义角色时自动出现总收口箭头
            try { window.ZFSwarm && window.ZFSwarm.register(newChat.id, 'custom', chat.id, 0); } catch (eRegC) {}
        } catch (e) {}
        // 配置完全继承（角色/项目/引擎/模型/思考强度/压缩/工具分类），与策划师同款
        try {
            var _srcRole = null;
            try { _srcRole = JSON.parse(localStorage.getItem('zf_role_chat_' + chat.id) || 'null'); } catch (e) {}
            var _inheritPid = chat.projectId || null; /* 【圣旨令 2026-12-05】删除活动项目兜底：新窗归属只继承源对话自身绑定 */
            if (_inheritPid) {
                newChat.projectId = _inheritPid;
                for (var i = 0; i < Store.data.chatBoxes.length; i++) {
                    if (Store.data.chatBoxes[i].id === newChat.id) { Store.data.chatBoxes[i].projectId = _inheritPid; break; }
                }
                try { if (typeof DB !== 'undefined' && DB.setNodeProject) DB.setNodeProject(newChat.id, _inheritPid).catch(function () {}); } catch (e) {}
                try { if (typeof selfApp._updateProjectBtn === 'function') selfApp._updateProjectBtn(newChat); } catch (e) {}
            }
            try {
                if (chat._engine) newChat._engine = String(chat._engine);
                if (chat.modelId && typeof Models !== 'undefined' && Models.get && Models.get(chat.modelId)) newChat.modelId = chat.modelId;
                if (chat._modelIdOverride) newChat._modelIdOverride = String(chat._modelIdOverride);
                if (chat._reasoningEffort !== undefined && chat._reasoningEffort !== null) newChat._reasoningEffort = String(chat._reasoningEffort || '');
                if (chat._compressMode) newChat._compressMode = chat._compressMode;
                if (chat._historyMode) newChat._historyMode = chat._historyMode;
                if (typeof Tools !== 'undefined' && Tools.chatCategories && Tools.chatCategories[chat.id]) Tools.chatCategories[newChat.id] = Tools.chatCategories[chat.id];
                try { if (typeof newChat._refreshModelPickerBtn === 'function') newChat._refreshModelPickerBtn(); } catch (e2) {}
                Store.saveChatBox(newChat, true);
            } catch (e2) {}
            // 继承原对话角色（不指定专属角色分组；自定义=角色由叮嘱决定，人设口吻继承原对话即可）
            if (_srcRole && _srcRole.id) {
                try {
                    localStorage.setItem('zf_role_chat_' + newChat.id, JSON.stringify(_srcRole));
                    try { if (typeof selfApp._refreshRoleBadge === 'function') selfApp._refreshRoleBadge(newChat.el); } catch (e3) {}
                    try {
                        var _titleEl = newChat.el && newChat.el.querySelector('.title');
                        if (_titleEl) { _titleEl.textContent = '🎭 ' + (_srcRole.name || '自定义'); _titleEl.title = '自定义角色对话（叮嘱：' + _note.slice(0, 40) + '）'; }
                    } catch (e3) {}
                    try { if (typeof Theme !== 'undefined' && Theme.applyToBox && newChat.el) Theme.applyToBox(newChat.el, _srcRole.chat_skin || ''); } catch (e3) {}
                } catch (e3) {}
            }
        } catch (e) {}
        /* 【Bug五师 v2】专属角色落窗：角色卡写入新对话 + 标题改为师名（箭头/定位由上方内核统一完成） */
        if (_bugRole) {
            try {
                localStorage.setItem('zf_role_chat_' + newChat.id, JSON.stringify(_bugRole));
                try { if (typeof selfApp._refreshRoleBadge === 'function') selfApp._refreshRoleBadge(newChat.el); } catch (eBR1) {}
                var _btEl = newChat.el && newChat.el.querySelector('.title');
                if (_btEl) { _btEl.textContent = (_bugRole.avatar || '🔧') + ' ' + (_bugRole.name || 'Bug专项'); _btEl.title = 'Bug五师派出（源自对话：' + chat.id + '）'; }
                try { if (typeof Theme !== 'undefined' && Theme.applyToBox && newChat.el) Theme.applyToBox(newChat.el, _bugRole.chat_skin || ''); } catch (eBR2) {}
            } catch (eBR0) {}
        }
        Store.addLog('info', chat.id, 'custom', '自定义角色已发起：新对话 ' + newChat.id + '，叮嘱「' + _note.slice(0, 50) + '」，素材包 ' + _prompt.length + ' 字');
        self._stepToast('🎭 自定义角色已发起：叮嘱「' + _note.slice(0, 24) + '」', true);
        // 方向箭头（复用紫色回注通道）
        try {
            if (window.ZFThinkerArrow && typeof window.ZFThinkerArrow.create === 'function') window.ZFThinkerArrow.create(chat, newChat);
        } catch (e) {}
        setTimeout(function () {
            try {
                if (typeof selfApp.addMsg === 'function') selfApp.addMsg(newChat.el, '（自定义素材包，共 ' + _prompt.length + ' 字' + ((_cnAtt.imgs && _cnAtt.imgs.length) ? '，附图片x' + _cnAtt.imgs.length : '') + '）', 'user', newChat.modelId);
                var _cMsg;
                if (_cnAtt.imgs && _cnAtt.imgs.length) {
                    var _cParts = [];
                    _cnAtt.imgs.forEach(function (m) { _cParts.push({ type: 'image_url', image_url: { url: m.dataUrl } }); });
                    _cParts.push({ type: 'text', text: _prompt });
                    _cMsg = { role: 'user', content: _cParts, _customRound: true };
                } else {
                    _cMsg = { role: 'user', content: _prompt, _customRound: true };
                }
                newChat.history.push(_cMsg);
                Store.addLog('info', newChat.id, 'custom', '自定义素材包已注入并发送');
                selfApp.sendToModel(newChat.el, newChat);
            } catch (e) {
                Store.addLog('error', newChat.id, 'custom', '自定义素材包发送异常: ' + e.message);
            }
        }, 400);
    },

    _thinkerExpand: function(box, chat) {
        var self = this;
        // 收集原对话上下文：完整对话全量问答（首问标记为源头，问答按时间正序全量保留）
        // 【死代码清理】旧版同时收集 _lastAssistant/_lastRealUserQ 组装 aiReply/userQ 字段，
        // 经核实 _thinkerExpandSend 已不消费这两个字段，现已移除。
        var _firstQ = '';
        var _allPairs = []; // 全量问答对 {q, a}（a 可能为空：问题还没被回答）
        var _cur = null; // 顺序遍历，构建全量问答序列
        for (var _i = 0; _i < chat.history.length; _i++) {
            var _h = chat.history[_i];
            if (!_h) continue;
            if (_h.role === 'assistant' && !_h._meta) {
                if (_cur) { _cur.a = (_cur.a ? _cur.a + '\n' : '') + (_h.content || ''); }
                continue;
            }
            if (_h.role === 'user' && !_h._guardInject && !_h._verifyRound && !_h._continueRound && !_h._thinkerRound && !_h._summarizerRound && _msgText(_h).indexOf('（策划师素材包') !== 0 && _msgText(_h).indexOf('（总结师素材包') !== 0) {
                _cur = { q: _msgText(_h), a: '' };
                _allPairs.push(_cur);
                _firstQ = _allPairs[0].q; // 第一条真实用户提问就是首问
            }
        }
        /* 【空对话放行】允许没有任何历史问答的对话直接派出策划师：
           素材包会自动省略「完整对话记录」章节，策划师以项目上下文+叮嘱为准，可先向用户追问澄清 */
        if (!_allPairs.length) {
            Store.addLog('info', chat.id, 'thinker', '策划师：原对话暂无用户问题，以空对话模式派出（由策划师先追问澄清）');
        }
        var _srcRoleName = '';
        try {
            var _sr = JSON.parse(localStorage.getItem('zf_role_chat_' + chat.id) || 'null');
            if (_sr && _sr.name) _srcRoleName = String(_sr.name);
        } catch (e) {}
        var _projPath = '';
        var _projName = '';
        var _pid = chat.projectId || (typeof Store !== 'undefined' && Store.data && Store.data.activeProjectId) || (typeof App !== 'undefined' && App._activeProjectId) || '';
        var _projSrc = (typeof App !== 'undefined' && App._projAllProjects) ? App._projAllProjects : (typeof Store !== 'undefined' && Store.data && Store.data.projects ? Store.data.projects : []);
        if (_projSrc && _pid) {
            for (var _pi = 0; _pi < _projSrc.length; _pi++) {
                if (String(_projSrc[_pi].id) === String(_pid)) { _projName = _projSrc[_pi].name || _projSrc[_pi].title || ''; _projPath = _projSrc[_pi].folder_path || _projSrc[_pi].path || _projSrc[_pi].folder || ''; break; }
            }
        }
        /* 【四要素溯源】项目名/对话主题/时间/所属智能体——结论回注时必须全部带上 */
        var _chatTitle = String(chat.title || '');
        try { if (!_chatTitle && chat.el) { var _te0 = chat.el.querySelector('.title'); if (_te0) _chatTitle = String(_te0.textContent || '').trim(); } } catch (eT2) {}
        var _nowStr = (function () { var _d = new Date(); function _p2(n) { return (n < 10 ? '0' : '') + n; } return _d.getFullYear() + '-' + _p2(_d.getMonth() + 1) + '-' + _p2(_d.getDate()) + ' ' + _p2(_d.getHours()) + ':' + _p2(_d.getMinutes()); })();
        // 素材加厚：异步拉取项目目录浅层树 + 最近修改文件前 20（策划师先调查后策划）
        // 【审核补齐】第三项：原对话任务清单状态
        var _projTree = '', _recentFiles = '', _taskListInfo = '';
        // 【改进①】收集历史策划师结论：从原对话历史中提取「策划师给你的扩展结论/扩展思考」
        // 类回注消息体（均为 user 消息），作为已确认参数锚点注入新素材包，防止跨轮重复追问。
        var _thinkerConcls = [];
        for (var _ti2 = 0; _ti2 < chat.history.length; _ti2++) {
            var _th = chat.history[_ti2];
            if (!_th || !_th.content) continue;
            var _tc = _msgText(_th);
            if (_th.role === 'user' && _tc.indexOf('这是策划师给你的扩展结论') !== -1) {
                // 回注消息体：首个空行之后的全部内容即为结论原文
                var _body = _tc.slice(_tc.indexOf('\n\n') !== -1 ? _tc.indexOf('\n\n') + 2 : 0);
                if (_body.trim()) _thinkerConcls.push(_body.trim());
            } else if (_th.role === 'user' && _tc.indexOf('这是策划师的扩展思考') !== -1) {
                var _body2 = _tc.slice(_tc.indexOf('\n\n') !== -1 ? _tc.indexOf('\n\n') + 2 : 0);
                if (_body2.trim()) _thinkerConcls.push(_body2.trim());
            }
        }
        // 去重（同一结论可能被多次回注）并限制最多保留最近 3 条
        var _seen = {};
        _thinkerConcls = _thinkerConcls.filter(function (c) { var k = c.slice(0, 80); if (_seen[k]) return false; _seen[k] = 1; return true; }).slice(-3);
        var _finishSend = function () {
            self._thinkerExpandSend(box, chat, {
                projPath: _projPath, firstQ: _firstQ,
                allPairs: _allPairs, roleName: _srcRoleName,
                projTree: _projTree, recentFiles: _recentFiles, taskListInfo: _taskListInfo,
                thinkerConcls: _thinkerConcls
            });
        };
        var _pending = 0, _sent = false;
        var _trySend = function () { if (!_sent && _pending <= 0) { _sent = true; _finishSend(); } };
        // 兜底哨兵：任一素材请求挂起超 10s 强制放行，防止新对话框卡死
        var _done = false;
        var _doneGuard = function () { if (!_done) { _done = true; _pending = 0; _trySend(); } };
        setTimeout(_doneGuard, 10000);
        // 原对话任务清单状态（Tools.execute 异步，失败静默降级为空）
        if (typeof Tools !== 'undefined' && Tools.execute) {
            _pending++;
            try {
                Tools.execute('task_list', { action: 'show' }, { chatId: String(chat.id) })
                    .then(function (r) {
                        try {
                            var _d = (r && r.data) ? r.data : r;
                            var _lists = (_d && (_d.list || _d.lists)) || null;
                            if (_lists) {
                                var _arr = Array.isArray(_lists) ? _lists : [_lists];
                                var _out = [];
                                for (var _li = 0; _li < _arr.length; _li++) {
                                    var _lst = _arr[_li] || {};
                                    var _tasks = _lst.tasks || [];
                                    _out.push('清单「' + (_lst.title || _lst.id || ('#' + (_li + 1))) + '」（' + _tasks.length + ' 项）：');
                                    for (var _ti = 0; _ti < _tasks.length && _ti < 20; _ti++) {
                                        var _tk = _tasks[_ti] || {};
                                        var _st = { pending: '待办', in_progress: '进行中', completed: '已完成', skipped: '已跳过' }[_tk.status] || (_tk.status || '未知');
                                        _out.push('  ' + (_ti + 1) + '. [' + _st + '] ' + (_tk.title || ''));
                                    }
                                    if (_tasks.length > 20) _out.push('  …（共 ' + _tasks.length + ' 项，仅列前 20）');
                                }
                                _taskListInfo = _out.join('\n');
                            }
                        } catch (eTl) {}
                    })
                    .catch(function () {})
                    .then(function () { _pending--; _trySend(); });
            } catch (eTl2) { _pending--; _trySend(); }
        }
        if (_projPath) {
            _pending++;
            try {
                fetch('/api/fs/browse?path=' + encodeURIComponent(_projPath) + '&limit=2000')
                    .then(function (r) { return r.json(); })
                    .then(function (j) {
                        if (j && j.ok && ((j.files && j.files.length) || (j.dirs && j.dirs.length))) {
                            var _ds = (j.dirs || []).slice(0, 40).map(function (d) { return '[目录] ' + (d.name || '') + '/'; });
                            var _fs = (j.files || []).slice(0, 300).map(function (f) { return { name: f.name || '', size: f.size, mt: f.mtime || f.mtimeMs || f.modified || 0 }; });
                            _projTree = _ds.concat(_fs.map(function (f) { return '[文件] ' + f.name + (f.size ? ' (' + f.size + 'B)' : ''); })).join('\n');
                            _recentFiles = _fs.slice().sort(function (a, b) { return (b.mt || 0) - (a.mt || 0); }).slice(0, 20).map(function (f) {
                                var _t = '';
                                try { if (f.mt) _t = new Date(f.mt > 1e12 ? f.mt : f.mt * 1000).toISOString().slice(0, 16).replace('T', ' '); } catch (eT) {}
                                return _t + '  ' + f.name;
                            }).join('\n');
                        }
                    })
                    .catch(function () {})
                    .then(function () { _pending--; _trySend(); });
            } catch (eFs) { _pending--; _trySend(); }
        } else {
            _trySend();
        }
    },

    _thinkerExpandSend: function(box, chat, ctxData) {
        var self = this;
        var lines = [];
        lines.push('【策划师任务】你是一个独立的策划师。用户在另一个对话中提出了一个任务/问题，你的职责是先调查（阅读项目文件/上下文，弄清现状），再为这个任务做出完整策划。策划内容包括：① 结构化的任务计划（拆解成清晰的步骤/阶段，标注先后依赖）；② 实现方法（每个步骤怎么做、用什么工具/技术、注意什么坑）；③ 愿景（这个任务做完后理想中的最终形态是什么样）；④ 可行性把关（指出风险点与备选方案）；⑤ 反驳项（列出 1~3 条对自己方案的最强自我质疑：为什么可能失败/最易被审核员攻击的点/对应备选预案，每条一行「反N：质疑 → 应对」，审核员会逐条核验）。本对话允许使用工具：迭代策划案时优先 read_file 读取已落盘文件，确认定稿后按规则 2.5② 用 write_file 落盘，其余情况不修改文件。');
        lines.push('');
        lines.push('== 任务背景 ==');
        lines.push('项目路径：' + (ctxData.projPath || '（未提供）'));
        if (ctxData.roleName) lines.push('原对话角色：' + ctxData.roleName + '（新对话已继承该角色人设与口吻，请以同一角色身份思考）');
        if (ctxData.firstQ) lines.push('任务最初的问题（源头）：' + String(ctxData.firstQ).replace(/\s+/g, ' ').trim().slice(0, 800));
        var _pairs = ctxData.allPairs || [];
        if (_pairs.length) {
            lines.push('');
            lines.push('== 完整对话记录（原对话全部用户提问与 AI 回答，按时间正序） ==');
            var _PAIR_Q_MAX = 2000, _PAIR_A_HEAD = 1200, _PAIR_A_TAIL = 1200;
            // 【超长对话总预算】全量注入约每轮 3200 字，50+ 轮可能撑爆新对话上下文。
            // 总预算 80000 字：从最新一往前保留完整轮次，更早的轮次只保留用户问题（各截 300 字）+ AI 回答 200 字摘要。
            var _PAIR_TOTAL_BUDGET = 80000;
            var _est = 0;
            _pairs.forEach(function (p) { _est += Math.min(String(p.q || '').length, _PAIR_Q_MAX) + Math.min(String(p.a || '').length, _PAIR_A_HEAD + _PAIR_A_TAIL); });
            var _overBudget = _est > _PAIR_TOTAL_BUDGET;
            if (_overBudget) lines.push('（注：原对话轮次极多，已按预算压缩——较近轮次保留完整内容，更早轮次仅保留摘要）');
            // 【C-04 修复 2026-12-03 bravo】预算真实执行：从最新轮往前分配 8 万字预算，
            // 超出预算的更早轮次压 300/200 摘要（原「前一半」压缩与预算无关，
            // 100 轮对话可能一轮都不压）
            var _keepFlags = new Array(_pairs.length);
            (function () {
                var _usedB = 0;
                for (var _bi = _pairs.length - 1; _bi >= 0; _bi--) {
                    var _pq = String(_pairs[_bi].q || '').replace(/\s+/g, ' ').trim().length;
                    var _pa = String(_pairs[_bi].a || '').trim().length;
                    var _cst = Math.min(_pq, _PAIR_Q_MAX) + Math.min(_pa, _PAIR_A_HEAD + _PAIR_A_TAIL);
                    if (_usedB + _cst <= _PAIR_TOTAL_BUDGET) { _usedB += _cst; _keepFlags[_bi] = true; }
                    else { _keepFlags[_bi] = false; }
                }
            })();
            _pairs.forEach(function(p, i) {
                var _q = String(p.q || '').replace(/\s+/g, ' ').trim();
                var _a = String(p.a || '').trim();
                var _over = _overBudget ? !_keepFlags[i] : false;
                if (_over) {
                    _q = _q.slice(0, 300) + (_q.length > 300 ? '…（截断）' : '');
                    _a = _a.slice(0, 200) + (_a.length > 200 ? '…（摘要）' : '');
                }
                if (!_over && _q.length > _PAIR_Q_MAX) _q = _q.slice(0, _PAIR_Q_MAX) + '…（截断）';
                lines.push('');
                lines.push('【第 ' + (i + 1) + ' 轮 · 用户】' + _q);
                if (_a) {
                    var _cut = _over ? _a : (_a.length > (_PAIR_A_HEAD + _PAIR_A_TAIL) ? (_a.slice(0, _PAIR_A_HEAD) + '\n……（中间省略）……\n' + _a.slice(-_PAIR_A_TAIL)) : _a);
                    lines.push('【第 ' + (i + 1) + ' 轮 · AI】' + _cut);
                } else {
                    lines.push('【第 ' + (i + 1) + ' 轮 · AI】（该问题尚未被回答）');
                }
            });
            lines.push('');
            lines.push('（共 ' + _pairs.length + ' 轮问答，以上为原对话完整脉络，请结合它理解任务演进过程）');
        }
        if (ctxData.thinkerConcls && ctxData.thinkerConcls.length) {
            lines.push('');
            lines.push('== 历史策划师结论（此前策划师已给出并经用户带回原对话的确认口径） ==');
            ctxData.thinkerConcls.forEach(function (c, ci) {
                lines.push('【历史结论 ' + (ci + 1) + '】' + String(c).slice(0, 6000));
            });
            lines.push('（重要：以上结论中已确认的参数/口径视为锁定。严禁重复追问已确认过的信息；本轮只补新的关键缺口或在结论上做增量收敛。若需要修订口径，必须明确说明「覆盖哪条历史结论」。）');
        }
        if (ctxData.projTree) {
            lines.push('');
            lines.push('== 项目目录概览（浅层，节选） ==');
            lines.push(ctxData.projTree);
        }
        if (ctxData.taskListInfo) {
            lines.push('');
            lines.push('== 原对话任务清单状态 ==');
            lines.push(ctxData.taskListInfo);
        }
        if (ctxData.recentFiles) {
            lines.push('');
            lines.push('== 最近修改的文件（前 20，新→旧） ==');
            lines.push(ctxData.recentFiles);
        }
        lines.push('');
        lines.push('== 你的任务 ==');
        lines.push('1. 先调查：阅读项目文件/上下文弄清现状，必要时可向用户追问补充关键信息；');
        lines.push('2. 如果任务存在关键信息缺口（范围、技术选型、验收标准、约束条件等），第一轮回复必须先列出 3 个编号澄清问题（格式：① …… ② …… ③ ……），等用户回答后再出策划案；信息已足够时可跳过澄清直接出案；');
        lines.push('2.5 硬性规则——参数记忆与收敛：①素材包「历史策划师结论」中已确认的参数（规模/预算/周期/形态/城市等）视为锁定，严禁再次向用户追问；②确认过的最终策划必须落盘：调用 write_file 写入 private/记忆/ 目录（如 private/记忆/策划案-<主题>.md），文件开头声明版本号与「覆盖此前版本」；③后续修订只做增量，引用一律以最新落盘文件为准；④若素材包中的项目上下文与用户任务无关（如生活类任务附带软件项目目录），声明一次判定后忽略该噪音，不要反复声明。');
        lines.push('3. 输出完整策划案，必须包含以下几部分：');
        lines.push('   【任务计划】结构化拆解：分阶段/分步骤列出，标注先后顺序与依赖关系；');
        lines.push('   【实现方法】每一步具体怎么做：用什么工具/技术、关键实现思路、注意的坑；');
        lines.push('   【愿景】任务完成后理想中的最终形态：效果、体验、可扩展方向；');
        lines.push('   【风险与备选】主要风险点及应对/备选方案；');
        lines.push('   【推荐度评分】对策划方案中每个「待实现功能」给一个 0-100 推荐度。这是决策型评分（回答"几十个功能先做哪个"），不是审核那种对错评判。');
        lines.push('   【推荐度算分·强制】推荐度必须由四维加权算出，权重在同一次策划内固定（各功能用同一权重，否则分数不可比）：影响度×0.40 + 低成本×0.25 + 低风险×0.20 + 亮点×0.15（四项各 0-100；低成本＝实现越省事分越高，低风险＝越不引入风险/改动面越小分越高）。档位：S≥90 优先做 / A 75-89 建议做 / B 60-74 可做 / C＜60 暂缓。');
        lines.push('【推荐度输出协议·强制】每个功能单独一行，格式：【推荐度】<功能名> NN/100（影响a·低成本b·低风险c·亮点d）｜档位X。NN 必须等于四项加权算出的整数（收口/校验会按权重重算，与四分明细偏差＞5分时以重算值为准）。文案克制：只说"建议优先做"，不说"强烈推荐必做"。纯概念型、无功能清单的策划可整体给一条方案级推荐度。');
        lines.push('4. 用户可能在本对话中继续回答你的追问，请根据回答迭代策划案；本对话允许使用工具（read_file/write_file/ask_user/task_list 等），迭代时优先 read_file 读取已落盘文件，规则 2.5② 的 write_file 落盘为强制要求；');
        lines.push('5. 当策划案足够完整后，最后必须单独一行以「【策划师结论】」开头，输出 3~5 条带优先级的编号行动项（① 最高优先级），单行内完成，供用户一键带回原对话执行。');
        lines.push('   格式示例：【策划师结论】① 先做X（改A文件）；② 再做Y；③ 最后验证Z【策划案路径：private/记忆/策划案-<主题>.md】（这条会被紫色箭头一键带回原对话执行）');
        lines.push('5.5 硬性规则——策划案路径标记：结论行末尾必须附「【策划案路径：<你已 write_file 落盘的 md 完整路径>】」，且该路径必须是本对话真实落盘过的文件（先 write_file 再写结论）；施工队与主对话以此标记定位唯一任务真源 md，缺失或路径未落盘视为策划未完成。');
        /* 【执行规划】用户在数量弹窗选了“后期归谁干”，策划案必须预写对应执行规划章节 */
        try {
            var _pe = window._zfPlannerExecNext;
            /* 只有“分组施工·协作分片”才需要预写执行规划；单AI直接干、赛马对比均无需规划 */
            if (_pe && _pe.mode === 'crew' && (Date.now() - (_pe.ts || 0) < 60000)) {
                window._zfPlannerExecNext = null; // 一次性消费
                lines.push('');
                lines.push('== 强制要求：策划案必须包含【执行规划】章节 ==');
                lines.push('用户已指定本任务后期由 🐝 分组施工·协作分片 执行（将派 ' + _pe.n + ' 名 worker 同项目共干一活）。');
                lines.push('因此策划案定稿时，除上述标准部分外，必须额外写一个【执行规划】章节，按队数拆成 ' + _pe.n + ' 个分片任务书，每个分片严格按以下格式：');
                lines.push('  ### 分片N：<一句话职责>');
                lines.push('  - 允许改动的文件：<明确文件路径清单，分片之间严禁重叠>');
                lines.push('  - 具体任务：<这个 worker 要做的所有事，写清步骤>');
                lines.push('  - 验收标准：<怎样算干完，可检查>');
                lines.push('  - 禁止事项：<不许碰什么、不许越界改什么>');
                lines.push('拆分原则：按文件/模块边界切，两个分片不允许改同一个文件；公共文件（如入口js/配置）只分给其中一个分片，或留给你在结论中标注由主对话统一处理。');
                lines.push('该章节会被施工队直接读取用于派单/施工，务必写成 worker 能独立照办的施工图，不要写抽象描述。');
            }
        } catch (ePE) {}
        var _prompt = lines.join('\n');
        // 【多视角蜂群】第2窗起注入专属视角，要求差异化输出
        var _qSwarmNo = 1;
        try {
            var _qBoxes = (window.App && App.chatBoxes) || [];
            for (var _qi = 0; _qi < _qBoxes.length; _qi++) {
                if (_qBoxes[_qi] && _qBoxes[_qi].el && _qBoxes[_qi].el._isQcChat && String(_qBoxes[_qi].el._qcSrcId) === String(chat.id)) _qSwarmNo++;
            }
        } catch (eQ) {}
        if (_qSwarmNo >= 2) {
            var _QVIEWS = ['严谨性核对（逐条对照需求，专抓口径不一致与遗漏）', '性能视角（性能/内存/卡顿隐患优先）', '安全视角（注入/XSS/权限/敏感信息优先）', '边界情况（空值/极端输入/异常路径优先）', '用户体验视角（交互反馈/提示文案/可恢复性优先）'];
            var _qView = _QVIEWS[(_qSwarmNo - 2) % _QVIEWS.length];
            lines.push('');
            lines.push('== 你的专属视角（多视角蜂群） ==');
            lines.push('你是「审核员#' + _qSwarmNo + '」，同任务已有其他审核员窗并行工作。本窗专属视角：' + _qView + '。');
            lines.push('请优先从这个视角复核，问题必须与其他审核员差异化，不要重复通用检查项。');
        }
        // 【多视角蜂群】第2窗起注入专属视角，要求差异化输出
        var _swarmNo = 1;
        try {
            var _boxes = (window.App && App.chatBoxes) || [];
            for (var _si = 0; _si < _boxes.length; _si++) {
                if (_boxes[_si] && _boxes[_si].el && _boxes[_si].el._isThinkerChat && String(_boxes[_si].el._thinkerSrcId) === String(chat.id)) _swarmNo++;
            }
        } catch (eS) {}
        if (_swarmNo >= 2) {
            var _TVIEWS = ['技术可行性（方案能否真实落地、技术选型的风险与依赖）', '成本与效率（工作量/时间/维护成本最优的路径）', '用户体验导向（以终端体验为最高优先级的方案）', '风险与备选（假设主流方案失败时的Plan B与降级路线）'];
            var _tView = _TVIEWS[(_swarmNo - 2) % _TVIEWS.length];
            lines.push('');
            lines.push('== 你的专属视角（多视角蜂群） ==');
            lines.push('你是「策划师#' + _swarmNo + '」，同任务已有其他策划师窗并行工作。本窗专属视角：' + _tView + '。');
            lines.push('请优先从这个视角策划，观点必须与其他策划师差异化，不要复述通用套话；仍按【策划师结论】格式输出，但在结论中标注你的视角名。');
        }
        var selfApp = (typeof App !== 'undefined') ? App : null;
        if (!selfApp || typeof selfApp.createChatBox !== 'function') {
            Store.addLog('error', chat.id, 'thinker', '策划师失败：无法创建新对话');
            self._stepToast('策划师失败：无法创建新对话', false);
            return;
        }
        var canvasArea = document.getElementById('canvasArea');
        var _cw = canvasArea ? canvasArea.clientWidth : window.innerWidth;
        var _ch = canvasArea ? canvasArea.clientHeight : window.innerHeight;
        var _T_MAX_OFF = 500;
        var _caOff = { left: 0, top: 0 };
        try { if (canvasArea) { var _caR = canvasArea.getBoundingClientRect(); _caOff = { left: _caR.left, top: _caR.top }; } } catch (eCa) {}
        /* 【源坐标修复】不再信任 style.left（可能被历史钉回逻辑写入屏幕像素值如95358导致新窗飞到±20000钳制边缘），
           优先用 getBoundingClientRect 反算画布逻辑坐标：(rect-画布区原点-视图偏移)/缩放，style.left 仅作兜底 */
        var _srcL = NaN, _srcT = NaN;
        // 【专注模式防飞窗】源窗若正被搬进专注舞台（left:0,top:0 基准），反算坐标必然全错导致新窗飞到老远；
        // 检测到专注模式激活时先同步退出（unhost 会恢复真实 style，getBoundingClientRect 随后强制重排即可取到正确坐标）
        /* 【2026-11-26 派出不再踢出专注模式】专注模式下源窗被 host 进舞台（left:0,top:0 基准），
           rect 反算坐标必然全错。原做法是强制退出专注模式（用户反馈：派出团队会莫名弹出/退出专注模式，不对）。
           现改为：从 zfFocusMode.realPos 快照取 host 前真实画布坐标；无快照（未被 host）时回退 rect 反算。 */
        try { if (window._zfFocusActive && window.zfFocusMode && typeof window.zfFocusMode.realPos === 'function') { var _fp = window.zfFocusMode.realPos(chat.id); if (_fp) { _srcL = Math.round(_fp.left); _srcT = Math.round(_fp.top); } } } catch (eZF) {}
        try {
            var _sc0 = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1;
            if (!(_sc0 > 0)) _sc0 = 1;
            var _cv0 = (window.App && typeof App.canvasGetView === 'function') ? (App.canvasGetView() || { x: 0, y: 0 }) : { x: 0, y: 0 };
            var _r0 = chat.el.getBoundingClientRect();
            var _caEl0 = document.getElementById('canvasArea');
            var _caR0 = _caEl0 ? _caEl0.getBoundingClientRect() : { left: 0, top: 0 };
            if (isNaN(_srcL) || isNaN(_srcT)) {
            _srcL = Math.round((_r0.left - _caR0.left - (_cv0.x || 0)) / _sc0);
            _srcT = Math.round((_r0.top - _caR0.top - (_cv0.y || 0)) / _sc0);
            }
        } catch (eSrc0) {}
        /* 【v6 交叉校验】rect 反算依赖 canvasGetView 坐标系一致，实测会得出 95350 类垃圾值把新窗钉飞；
           style.left 由拖拽模块直接写入，最可靠。两源相差 >1500 时以 style.left 为准 */
        var _stL = parseFloat(chat.el && chat.el.style.left), _stT = parseFloat(chat.el && chat.el.style.top);
        if (isFinite(_stL) && isFinite(_stT) && (isNaN(_srcL) || isNaN(_srcT) || Math.abs(_srcL - _stL) + Math.abs(_srcT - _stT) > 1500)) {
            console.info('[定位交叉校验] rect反算与 style.left 偏差>1500px，采用 style.left');
            _srcL = _stL; _srcT = _stT;
        }
        if (isNaN(_srcL) || isNaN(_srcT)) {
            _srcL = parseInt(chat.el && chat.el.style.left, 10);
            _srcT = parseInt(chat.el && chat.el.style.top, 10);
        }
        if (isNaN(_srcL) || isNaN(_srcT)) {
            try {
                var _srcR = chat.el.getBoundingClientRect();
                var _sc = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1;
                var _cv = (window.App && typeof App.canvasGetView === 'function') ? (App.canvasGetView() || { x: 0, y: 0 }) : { x: 0, y: 0 };
                _srcL = Math.round((_srcR.left - _caOff.left - (_cv.x || 0)) / _sc);
                _srcT = Math.round((_srcR.top - _caOff.top - (_cv.y || 0)) / _sc);
            } catch (eR) { _srcL = 0; _srcT = 0; }
        }
        if (isNaN(_srcL)) _srcL = 0;
        if (isNaN(_srcT)) _srcT = 0;
        var _srcW = (chat.el && chat.el.offsetWidth) || 420;
        /* 【坐标同系】offsetHeight 是布局像素，不受 transform 缩放影响，直接与 style.left/top 同系使用（旧「需除以 scale」说法有误，见下方修复注释） */
        var _srcH = 520;
        try {
            var _sc = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1;
            if (!(_sc > 0)) _sc = 1;
            if (chat && chat.el && chat.el.offsetHeight) _srcH = chat.el.offsetHeight; /* 【位置偏下修复】offsetHeight 是布局像素，不受 transform 缩放影响，除以 scale 反而把源窗高度放大 1/scale 倍，scale<1（缩小视图）时新窗被推到视口外很远 → 看不见+位置特别靠下 */
        } catch (e) {}
        /* 【定位·习惯优先】策划师新窗优先放回用户上次拖拽到的位置（SpawnHabit 习惯记忆），
           无习惯记录才用源窗右下 50px 默认，同批多窗依次 +50px 阶梯错开【2026-11-30 用户令「并排至少50px」原60px/+42改50px/+50】 */
        var _tIdx = 0;
        try { _tIdx = Math.max(0, ((window.ZFSwarm && window.ZFSwarm.nextIdxFor) ? window.ZFSwarm.nextIdxFor(chat.id, 'thinker') : 1) - 1); } catch (eIdx) {}
        var _tX, _tY;
        /* 【定位统一·右下角50,50】【2026-11-30 用户令「并排至少50px」】弃用习惯记忆（脏数据会致飞窗）：新窗固定在源窗右下角外50px，同批+50级联 */
                /* 【专注模式修复2026-11-26】源窗被 host 进专注舞台时 offsetWidth/Height 是全屏值，
           改用 zfFocusMode.realPos 快照里的 host 前真实宽高，避免新窗飞到老远 */
        try { if (window._zfFocusActive && window.zfFocusMode && zfFocusMode.realPos) { var _frsz = zfFocusMode.realPos(chat.id); if (_frsz && _frsz.w > 0) _srcW = _frsz.w; if (_frsz && _frsz.h > 0) _srcH = _frsz.h; } } catch (eFSz) {}
        var _tX = _srcL + _srcW + 50 + _tIdx * 50;
        var _tY = _srcT + _srcH + 50 + _tIdx * 50;
        if (typeof _tX !== 'number' || isNaN(_tX)) _tX = 120;
        if (typeof _tY !== 'number' || isNaN(_tY)) _tY = 120;
        // 【修复】画布逻辑坐标可无限平移，钳制±20000会把新窗强行拉离源窗，只防 NaN
        if (!isFinite(_tX)) _tX = 120;
        if (!isFinite(_tY)) _tY = 120;
        /* 【调试打印】策划师新窗定位参数，F12 控制台可见 */
        console.debug('[策划师定位] _srcL(源left)=', _srcL, '_srcT(源top)=', _srcT, '_tIdx(批次序号)=', _tIdx, '→ 新窗位置 _tX=', _tX, '_tY=', _tY); // 【fix2#231】debug 级（生产折叠，保留排查开关）
        // 【模型继承】与审核员一致
        var _srcMid = '';
        try {
            _srcMid = (typeof App !== 'undefined' && typeof App._toolMasterResolveModelId === 'function')
                ? (App._toolMasterResolveModelId(chat) || '') : '';
        } catch (e) {}
        if (!_srcMid) _srcMid = chat.modelId || '';
        var newChat = selfApp.createChatBox(_tX, _tY, _srcMid || null, true);
        /* 【定位最终重申·v5】无论中间有多少层包装改动位置，创建后多拍强制钉回目标坐标 */
        try {
            var _pinFn = function () {
                try {
                    if (!newChat.el || !document.body.contains(newChat.el)) return;
                    var _curL = parseFloat(newChat.el.style.left), _curT = parseFloat(newChat.el.style.top);
                    var _dL = Math.abs(_curL - _tX), _dT = Math.abs(_curT - _tY);
                    /* 【v6 只微调不传送】偏差 >400px 说明是其他模块有意放置或目标坐标本身有误，
                       强行钉回就是"飞到很远"的元凶，此时放弃钉回只打日志 */
                    if ((_dL > 1 || _dT > 1) && Math.max(_dL, _dT) < 400) {
                        newChat.el.style.left = _tX + 'px';
                        newChat.el.style.top = _tY + 'px';
                    } else if (_dL > 1 || _dT > 1) {
                        console.log('[策划师定位·放弃钉回] 偏差过大(', _curL, _curT, 'vs', _tX, _tY, ')，尊表现有位置');
                    }
                } catch (ePin) {}
            };
            _pinFn();
            [0, 60, 200, 450, 800].forEach(function (ms) { setTimeout(_pinFn, ms); });
        } catch (ePin0) {}
        if (!newChat) {
            self._stepToast('策划师失败：新对话创建被拦截（窗口数量限制）', false);
            return;
        }
        // 【定位标记】记录源对话，蜂群注册表用于视角固化（不再做位置记忆）
        try {
            newChat.el._isThinkerChat = true;
            newChat.el._thinkerSrcId = chat.id; // 【多视角蜂群】记录源对话
            try { window.ZFSwarm && window.ZFSwarm.register(newChat.id, 'thinker', chat.id, Math.max(0, window.ZFSwarm.thinkerCountFor(chat.id) - 2) % 4); } catch (eReg) {} // 【蜂群持久化】注册表兜底（含视角固化），刷新后可恢复
        } catch (e) {}

        // ===== 配置完全继承（角色/项目/引擎/模型/思考强度/压缩/工具分类），与审核员同款 =====
        try {
            var _srcRole = null;
            try { _srcRole = JSON.parse(localStorage.getItem('zf_role_chat_' + chat.id) || 'null'); } catch (e) {}
            
        // 【角色指定】优先绑定角色分组里名为「策划师」的角色；找不到则回退继承原对话角色
        var _applyRoleNamed = function (roleName, tag, fallbackRole, logTag) {
            var _doApply = function (role, how) {
                if (!role || !role.id) return false;
                try {
                    localStorage.setItem('zf_role_chat_' + newChat.id, JSON.stringify({
                        id: role.id, name: role.name, avatar: role.avatar, prompt: role.prompt || '',
                        chat_skin: role.chat_skin || ''
                    }));
                    try { if (typeof selfApp._refreshRoleBadge === 'function') selfApp._refreshRoleBadge(newChat.el); } catch (e) {}
                    // 【标题同步】把新对话标题改成「头像 角色名」，否则肉眼看不出角色已切换
                    try {
                        var _titleEl = newChat.el && newChat.el.querySelector('.title');
                        if (_titleEl) {
                            var _tLabel = (role.name || '策划师') + ' · 策划';
                            try { if (window.ZFSwarm && window.ZFSwarm.thinkerCountFor(chat.id) >= 2) _tLabel = (role.name || '策划师') + '#' + window.ZFSwarm.thinkerCountFor(chat.id) + ' · ' + window.ZFSwarm.thinkerViewName(chat.id, newChat.id); } catch (eL) {}
                            _titleEl.textContent = _tLabel;
                            _titleEl.title = '策划扩展对话（角色：' + (role.name || '') + '）';
                        }
                    } catch (e) {}
                    try { if (typeof Theme !== 'undefined' && Theme.applyToBox && newChat.el) Theme.applyToBox(newChat.el, role.chat_skin || ''); } catch (e) {}
                    try {
                        fetch('/api/roles', {
                            method: 'POST',
                            headers: { 'Content-Type': 'application/json' },
                            body: JSON.stringify({ action: 'select', box: newChat.id, role_id: role.id })
                        }).catch(function () {});
                    } catch (e) {}
                    Store.addLog('info', newChat.id, logTag, '已绑定角色（' + how + '）：' + (role.name || role.id));
                    return true;
                } catch (e) { return false; }
            };
            /* 【派单竞态修复】绑定改同步直写 + 错峰（仿 _multiRoleStart）：
               1) 立即同步写兜底角色，抢占 zf_role_chat_<id> 绑定权，防第三窗退化成无角色；
               2) 打 _zfRoleDirect 信任标记，chatbox-roles 包装器只做复选、不做继承/沿用覆盖；
               3) 指定角色在 200ms 错峰后再查列表覆盖绑定，最终一致。 */
            try { newChat._zfRoleDirect = true; } catch (eZF) {}
            if (fallbackRole && fallbackRole.id) _doApply(fallbackRole, '继承·' + (fallbackRole.name || ''));
            setTimeout(function () {
                try {
                    fetch('/api/roles?box=' + encodeURIComponent(newChat.id))
                        .then(function (r) { return r.json(); })
                        .then(function (res) {
                            var _hit = null;
                            ((res && res.roles) || []).forEach(function (r) {
                                if (String(r.name || '').trim() === roleName) _hit = r;
                            });
                            if (_hit && _hit.id) { _doApply(_hit, '指定·' + roleName); return; }
                            /* 未命中且无兜底才清空；有兜底时上面已同步写入，保留 */
                        }).catch(function () {});
                } catch (e) {}
            }, 200);
        };

            _applyRoleNamed('策划师', 'thinker', _srcRole, 'thinker');
        } catch (e) {}
        var _inheritPid = chat.projectId || null; /* 【圣旨令 2026-12-05】删除活动项目兜底：新窗归属只继承源对话自身绑定 */
        if (_inheritPid) {
            newChat.projectId = _inheritPid;
            for (var i = 0; i < Store.data.chatBoxes.length; i++) {
                if (Store.data.chatBoxes[i].id === newChat.id) { Store.data.chatBoxes[i].projectId = _inheritPid; break; }
            }
            try { if (typeof DB !== 'undefined' && DB.setNodeProject) DB.setNodeProject(newChat.id, _inheritPid).catch(function () {}); } catch (e) {}
            try { if (typeof selfApp._updateProjectBtn === 'function') selfApp._updateProjectBtn(newChat); } catch (e) {}
            Store.addLog('info', newChat.id, 'thinker', '已继承原对话项目：' + _inheritPid);
        }
        try {
            if (chat._engine) newChat._engine = String(chat._engine);
            if (chat.modelId && typeof Models !== 'undefined' && Models.get && Models.get(chat.modelId)) {
                newChat.modelId = chat.modelId;
            }
            if (chat._modelIdOverride) newChat._modelIdOverride = String(chat._modelIdOverride);
            if (chat._reasoningEffort !== undefined && chat._reasoningEffort !== null) {
                newChat._reasoningEffort = String(chat._reasoningEffort || '');
            }
            if (chat._compressMode) newChat._compressMode = chat._compressMode;
            if (chat._historyMode) newChat._historyMode = chat._historyMode;
            if (typeof Tools !== 'undefined' && Tools.chatCategories && Tools.chatCategories[chat.id]) {
                Tools.chatCategories[newChat.id] = Tools.chatCategories[chat.id];
            }
            try { if (typeof newChat._refreshModelPickerBtn === 'function') newChat._refreshModelPickerBtn(); } catch (e) {}
            Store.saveChatBox(newChat, true);
        } catch (e) {}
        Store.addLog('info', chat.id, 'thinker', '策划师已发起：新对话 ' + newChat.id + '，素材包 ' + _prompt.length + ' 字');
        self._stepToast('策划师已发起：新对话已创建并发送扩展素材包', true);
        // 【紫色方向箭头】原始对话 ↔ 策划师对话（结论回注通道）
        try {
            if (window.ZFThinkerArrow && typeof window.ZFThinkerArrow.create === 'function') {
                window.ZFThinkerArrow.create(chat, newChat);
            }
        } catch (e) {}
        setTimeout(function() {
            try {
                if (typeof selfApp.addMsg === 'function') selfApp.addMsg(newChat.el, '（策划师素材包，共 ' + _prompt.length + ' 字）', 'user', newChat.modelId);
                newChat.history.push({ role: 'user', content: _prompt, _thinkerRound: true });
                Store.addLog('info', newChat.id, 'thinker', '扩展素材包已注入并发送');
                selfApp.sendToModel(newChat.el, newChat);
            } catch (e) {
                Store.addLog('error', newChat.id, 'thinker', '素材包发送异常: ' + e.message);
            }
        }, 400);
    },
    // 【修复】批量开始/验证轮的项目路径必须取「该对话自己关联的项目」，
    // 不能回退到全局活动项目——每个对话有自己的项目归属，全局路径对其他对话是错的。
});

