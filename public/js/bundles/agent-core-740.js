/* bundle_assets.py 生成（fix4 白屏税治理）：勿手改，改源文件后重跑 --apply */
/* ==== agent-01-project-memory.js ==== */

/* 自研对话框 shim 已抽取至公共 zf-dialog-shim.js（S4 去重 2026-11-22），本文件不再重复注入 */

// ==== 消息内容统一取文本：content 可能是字符串，也可能是数组（多模态/粘贴块消息），
// 直接 String() 会得到 "[object Object]"，导致素材包/守卫等把用户输入序列化丢失。
function _msgText(m) {
    if (!m) return '';
    var c = m.content;
    if (typeof c === 'string') return c;
    if (Array.isArray(c)) {
        var parts = [];
        for (var i = 0; i < c.length; i++) {
            var p = c[i];
            if (typeof p === 'string') parts.push(p);
            else if (p && typeof p === 'object') {
                if (typeof p.text === 'string') parts.push(p.text);
                else if (typeof p.content === 'string') parts.push(p.content);
            }
        }
        return parts.join('\n');
    }
    if (c && typeof c === 'object' && typeof c.text === 'string') return c.text;
    return c == null ? '' : String(c);
}

// S4 拆分桥：把闭包内 _msgText 暴露给 agent-01b-crew-actions.js（纯增量，零逻辑改动）
window.__PM_DEPS = { _msgText: _msgText };

// ==== 拆分自 app-agent.js：确保项目有记忆：若无则后台调用大模型生成（首次对话注入前调用）_达到执行步数上限_上下文循环配置读_按模型选择上下文 ====
Object.assign(App, {
    // ===== 确保项目有记忆：若无则后台调用大模型生成（首次对话注入前调用） =====
    // 返回生成的记忆文本；生成失败/离线时返回 ''（不阻塞正常对话）
    _ensureProjectMemory: function(pid, model) {
        if (!pid) return '';
        // 已有记忆则直接返回
        var exist = this._getProjectMemory(pid);
        if (exist) return exist;
        // 防重复阻塞：记忆为空（项目未关联文件夹/生成失败）时，60秒内不再请求，避免每次发送都卡顿
        if (!this._projMemoCooldown) this._projMemoCooldown = {};
        var _mcd = this._projMemoCooldown[String(pid)];
        if (_mcd && (Date.now() - _mcd) < 60000) return '';
        this._projMemoCooldown[String(pid)] = Date.now();
        // 离线模式无法生成，直接降级
        if (typeof DB === 'undefined' || !DB.online) return '';
        // 【2026 修复】原实现用同步 XHR（open(..., false), timeout=60s）阻塞 UI 主线程，
        // 导致"点发送后整个页面卡住一两分钟"。改为异步请求：本轮先不带记忆直接发送，
        // 记忆生成完成后缓存到项目对象，下一条消息自动注入，观感零阻塞。
        var self2 = this;
        try {
            fetch('/api/project/memory/generate', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ proj_id: pid, model: (model ? { endpoint: model.endpoint, key: model.key || '', modelId: model.modelId || '', name: model.name || '', body: model.body || null } : null) })
            }).then(function(r){ return r.json(); }).then(function(data) {
                var memText = (data && data.ok) ? (data.memory_text || '') : '';
                if (memText) {
                    // 回写本地缓存，避免重复生成
                    if (typeof App !== 'undefined' && App._projAllProjects) {
                        for (var i = 0; i < App._projAllProjects.length; i++) {
                            if (String(App._projAllProjects[i].id) === String(pid)) {
                                App._projAllProjects[i].memory_text = memText;
                                break;
                            }
                        }
                    }
                    if (typeof Store !== 'undefined' && Store.data && Store.data.projects) {
                        for (var j = 0; j < Store.data.projects.length; j++) {
                            if (String(Store.data.projects[j].id) === String(pid)) {
                                Store.data.projects[j].memory_text = memText;
                                break;
                            }
                        }
                    }
                }
            }).catch(function(){});
        } catch (e) {}
        return '';
    },

    // 【缓存优化·会话内快照 2026-11-22】项目记忆注入于 position 1（紧跟 system），
    // 会话中途变更（记忆重新生成/重载后读回新值）会让该项目所有活跃会话从头部发散，
    // 击穿整个前缀缓存。这里按 chat 首次注入后快照固定，变更下次会话自然生效。
    // generate=true 走 _ensureProjectMemory（主发送路径，空时异步触发生成）；
    // generate=false 只读（400/超时重建等恢复路径，不触发生成）。
    _stableProjMemo: function(chat, model, generate) {
        var pidKey = String((chat && chat.projectId) || '');
        if (chat && chat._projMemoSnapFor === pidKey && chat._projMemoSnap) {
            return chat._projMemoSnap;
        }
        var memo = '';
        try {
            memo = generate ? this._ensureProjectMemory(chat.projectId, model)
                            : (this._getProjectMemory(chat.projectId) || '');
        } catch (e) { memo = ''; }
        if (!memo || !chat) return memo;
        chat._projMemoSnapFor = pidKey;
        chat._projMemoSnap = memo;
        return memo;
    },

    _buildContext: function(history, model, chat) {
        // 【任务meta剥离】⏱__TASKMETA__ 消息仅为前端恢复耗时行/撤销按钮用，绝不进模型上下文
        try {
            if (Array.isArray(history) && history.some(function(_hm) { return _hm && _hm.role === 'assistant' && typeof _hm.content === 'string' && _hm.content.indexOf('\u23F1__TASKMETA__') === 0; })) {
                history = history.filter(function(_hm) { return !(_hm && _hm.role === 'assistant' && typeof _hm.content === 'string' && _hm.content.indexOf('\u23F1__TASKMETA__') === 0); });
            }
        } catch (e) {}
        // ===== 【验证轮完整上下文】=====
        // 验证轮（最后一条用户消息带 _verifyRound 且非 _continueRound）时，
        // 不做轮次裁剪、不做消息截断，把之前的完整工具执行过程全带给模型，
        // 让验证直接基于已做过的工具结果核验，避免重新跑一遍工具 → 验证更快。
        // 注意：_continueRound（继续轮）不在此列——继续干活走正常压缩路径。
        try {
            var _lastMsg = history && history.length ? history[history.length - 1] : null;
            if (chat && _lastMsg && _lastMsg.role === 'user' && _lastMsg._verifyRound && !_lastMsg._continueRound) {
                var _full = [];
                for (var _vi = 0; _vi < history.length; _vi++) {
                    var _vm = history[_vi];
                    if (!_vm) continue;
                    // 【400 修复】验证轮全量上下文同样剔除孤立代理项消息，防止坏字符触发 400
                    var _vBad = false;
                    try { _vBad = typeof _vm.content === 'string' && /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/.test(_vm.content); } catch(e){}
                    if (_vBad) continue;
                    var _vc = _msgText(_vm);
                    if (!(_vm._thinking || _vm._maxDepthRecovery)) _full.push({ role: _vm.role, content: _vc });
                }
                // 验证轮总量上限（JSON 可配：ctxCache.verifyRoundMaxChars，默认 20 万字），超出从最旧开始截
                try {
                    var _vCfg = this._getCtxCacheConfig ? this._getCtxCacheConfig() : { verifyRoundMaxChars: 200000 };
                    var _vTotal = 0;
                    for (var _vj = 0; _vj < _full.length; _vj++) _vTotal += _msgText(_full[_vj]).length;
                    if (_vTotal > _vCfg.verifyRoundMaxChars) {
                        var _vOver = _vTotal - _vCfg.verifyRoundMaxChars;
                        for (var _vk = 0; _vk < _full.length && _vOver > 0; _vk++) {
                            var _vl = _msgText(_full[_vk]).length;
                            if (_vl <= _vOver) { _vOver -= _vl; _full[_vk].content = _full[_vk].role === 'user' ? '【提示】此条较早消息过长，已整体省略。' : ''; }
                            else { _full[_vk].content = _msgText(_full[_vk]).slice(0, _vl - _vOver) + '\n…【前段已省略】'; _vOver = 0; }
                        }
                    }
                } catch (e) {}
                return _full;
            }
        } catch (e) { /* 完整上下文构建异常时降级走正常路径 */ }
        // Keep the live exchange compact, but retain a bounded restart brief from older saved messages.
        // GPT/DeepSeek 默认保留较少轮次，减少重复历史带来的输入成本。
        var modelId = String((model && (model.modelId || model.name)) || '').toLowerCase();
        var defaultRounds = modelId.indexOf('deepseek') >= 0 ? 4 : 6;
        var configuredRounds = model && model.body ? parseInt(model.body.context_rounds, 10) : NaN;
        var contextRounds = isFinite(configuredRounds) ? configuredRounds : defaultRounds;
        contextRounds = Math.max(1, Math.min(12, contextRounds));
        var maxAssistantChars = modelId.indexOf('deepseek') >= 0 ? 4000 : 5000;
        var maxUserChars = modelId.indexOf('deepseek') >= 0 ? 8000 : 10000;
        var filtered = [];
        // 【C-02 修复 2026-12-03 bravo】不再全丢工具执行证据：role:tool 结果回填进配对
        // 的 assistant.tool_calls 条目（克隆件，不污染 history 源对象），重建时拼成
        // 【工具执行记录】正文——400 重建后模型仍知道刚读过什么文件/跑过什么命令/
        // 拿到过什么报错，斩断「400→丢证据→重做」循环。
        var _toolPairMap = {};
        for (var i = 0; i < history.length; i++) {
            var m = history[i];
            // 【C-02 修复】tool 结果不再丢弃：回填进配对 assistant 条目
            if (m.role === 'tool' && m.tool_call_id) {
                var _at = _toolPairMap[String(m.tool_call_id)];
                if (_at) {
                    var _tb = _msgText(m);
                    if (_tb.length > 2000) _tb = _tb.slice(0, 1400) + '\n…[中间省略]…\n' + _tb.slice(-400);
                    for (var _tj = 0; _tj < _at.tool_calls.length; _tj++) {
                        if (String(_at.tool_calls[_tj].id || '') === String(m.tool_call_id) && !_at.tool_calls[_tj]._zfResult) _at.tool_calls[_tj]._zfResult = _tb;
                    }
                }
                continue;
            }
            // 【C-02 修复】带 tool_calls 的 assistant 保留（成对），克隆防污染 history 源对象
            if (m.role === 'assistant' && Array.isArray(m.tool_calls) && m.tool_calls.length > 0) {
                m = Object.assign({}, m, { tool_calls: m.tool_calls.map(function (c) { return Object.assign({}, c); }) });
                for (var _tj2 = 0; _tj2 < m.tool_calls.length; _tj2++) {
                    var _cid = String(m.tool_calls[_tj2].id || '');
                    if (_cid) _toolPairMap[_cid] = m;
                }
                filtered.push(m);
                continue;
            }
            // 工具调用 assistant 消息必须和后续 tool 结果成对发送。
            if (m._thinking || m._maxDepthRecovery || m.role === 'tool' ||
                // 过滤历史中已持久化的"恢复/重试"系统消息（无 _maxDepthRecovery 标记的旧残留）
                (m.role === 'user' && typeof m.content === 'string' &&
                 /^系统检测到上一轮执行达到最大智能体执行步数/.test(m.content)) ||
                (m.role === 'tool' && typeof m.content === 'string' &&
                 /^系统检测到上一轮执行达到最大智能体执行步数/.test(m.content)) ||
                // 【400 修复】丢弃历史里 400 自愈时插入的重建提示语（否则会反复堆积并再次触发 400）
                (m.role === 'user' && typeof m.content === 'string' &&
                 /^\（系统自动恢复/.test(m.content)) ||
                (m.role === 'user' && typeof m.content === 'string' &&
                 /^（系统自动恢复/.test(m.content)) ||
                // 【selfGate 阀命令】已消费的开关命令若因落库回灌进历史（UI 先 addMessage 后 valve 消费，
                // 刷新恢复时重返 history），也永不进模型上下文（发送入口 valve 只剔当前会话，管不了恢复）
                (m.role === 'user' && typeof m.content === 'string' &&
                 /^selfgate:(off|on)$/i.test(m.content.trim())) ||
                // 【400 修复】content 含孤立 Unicode 代理项（半截 emoji/私用区字符）的消息整条丢弃：
                // 400 "surrogates not allowed / invalid" 的主要来源，一条坏字符毁掉整个请求
                (function(){ try { return typeof m.content === 'string' && /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/.test(m.content); } catch(e){ return false; } })()) continue;
            // 【C-02 修复】带 tool_calls 的 assistant 已在上方成对保留（证据回填进正文）
            filtered.push(m);
        }

        var userIndexes = [];
        for (var j = 0; j < filtered.length; j++) {
            if (filtered[j].role === 'user') userIndexes.push(j);
        }
        var keepFrom = userIndexes.length > contextRounds ? userIndexes[userIndexes.length - contextRounds] : 0;
        var result = [];

        if (keepFrom > 0) {
            var memoryLines = [];
            var maxLines = 12;
            for (var k = 0; k < keepFrom && memoryLines.length < maxLines; k++) {
                var old = filtered[k];
                var content = _msgText(old).replace(/\s+/g, ' ').trim();
                if (!content) continue;
                var isTaskResult = old.role === 'assistant' && /task_complete|任务完成|任务失败|已热更新/.test(content);
                if (old.role === 'user' || isTaskResult) {
                    // 第一条用户消息不进 220 字记忆摘要（其完整原文会在下方轮次保留区内完整发送）
                    if (old.role === 'user' && k === userIndexes[0]) continue;
                    memoryLines.push((old.role === 'user' ? '用户：' : '历史结果：') + content.slice(0, 220));
                }
            }
            if (memoryLines.length) {
                result.push({
                    role: 'system',
                    content: '以下是本对话在重启前保存的早期任务记忆，仅用于延续上下文。优先继续尚未完成的用户任务，不要重复已经完成的工作：\n' + memoryLines.join('\n')
                });
            }
            // 第一条用户消息若已被划出轮次保留区，以完整原文注入（用户第一次提问永远不截断）
            if (userIndexes.length && userIndexes[0] < keepFrom) {
                var firstMsg = filtered[userIndexes[0]];
                var firstContent = (firstMsg.content === null || firstMsg.content === undefined) ? '' : _msgText(firstMsg).trim();
                if (firstContent) {
                    result.push({
                        role: 'user',
                        content: '【本对话最早的用户提问（完整原文，未截断）】\n' + firstContent
                    });
                }
            }
        }

        for (var n = keepFrom; n < filtered.length; n++) {
            var current = filtered[n];
            var currentContent = (current.content === null || current.content === undefined) ? '' : _msgText(current);
            if (current.role === 'assistant' && !current.tool_calls && currentContent.length > maxAssistantChars) {
                currentContent = currentContent.slice(0, maxAssistantChars) + '\n[较早回复已压缩]';
            }
            // 超长用户消息截取：保留开头关键内容，尾部保留少量，中间折叠，保证长期留存不撑爆上下文
            // （第一条用户消息永远不截取：用户第一次提问是任务源头，必须完整传给模型）
            var isFirstUserMsg = (n === userIndexes[0]);
            if (current.role === 'user' && !isFirstUserMsg && currentContent.length > maxUserChars) {
                var keepHead = Math.floor(maxUserChars * 0.85);
                var keepTail = maxUserChars - keepHead;
                currentContent = currentContent.slice(0, keepHead) +
                    '\n\n[超长用户消息已截取：原文共 ' + currentContent.length + ' 字，此处省略中间部分]\n\n' +
                    currentContent.slice(currentContent.length - keepTail);
            }
            // 数组型 content（含识图图片 image_url parts）必须原样保留，否则图片会被 String() 序列化丢失
            if (current.role === 'user' && Array.isArray(current.content)) {
                // 【识图修复】不再在此处按 model.visionInput 提前剥离图片：
                // _agentLoop 发请求前会检测消息含图片且当前模型不支持识图 → 自动切换默认识图模型。
                // 若在这里剥掉，_agentLoop 永远检测不到图片，识图接管不会触发，模型收到的只是文字。
                // （无可用识图模型时 _agentLoop 会明确报错提示，比静默丢图更合理）
                result.push({ role: 'user', content: current.content });
                continue;
            }
            var _outMsg = { role: current.role, content: currentContent };
            // 【C-02 修复】携带 tool_calls 引用（克隆件已在配对段回填 _zfResult 结果），
            // 下方展平段会把它剥成【工具执行记录】正文，不会外发悬空 tool_calls
            if (current.tool_calls && current.tool_calls.length) _outMsg.tool_calls = current.tool_calls;
            result.push(_outMsg);
        }
        // ===== 历史答案压缩：按用户选择档位改写注入副本中的历史 assistant 消息 =====
        // （只影响发给模型的上下文，不改动 chat.history 原始数据）
        try { if (typeof this._applyHistoryAnswerMode === 'function') this._applyHistoryAnswerMode(result, chat); } catch (e) {}
        // ===== 缓存优化：历史 user 消息里的【当前项目上下文】含 cwd/选中文件等易变内容，
        // 一旦变化，从该消息起整个前缀缓存失效。这里把历史消息中的上下文块替换为稳定
        // 占位文本；只保留最后一个含上下文的 user 消息（它承载最新上下文，且天然在动态尾部）。
        try {
            // 贪婪匹配：从标记起截到注入端固定结束标记（---上下文结束---）、
            // 其他已知标记或消息末尾，避免懒惰匹配误吞正文或残留半截上下文
            // 【v8 上下文后置】新格式：上下文块在消息【末尾】（用户正文在前）。
            // 正则同时兼容旧前缀格式与新的尾部格式，endIdx 无边界时落到 $（消息末尾）
            var _ctxRe = /【当前项目上下文】[\s\S]*?(?:\n---上下文结束---|\n【用户划选的文本】|\n【超长计划提醒】|\n【用户当前选中的画布节点】|$)/;
            var _lastCtxIdx = -1;
            for (var _hi = result.length - 1; _hi >= 0; _hi--) {
                var _hm0 = result[_hi];
                if (_hm0 && _hm0.role === 'user' && typeof _hm0.content === 'string' && _hm0.content.indexOf('【当前项目上下文】') !== -1) { _lastCtxIdx = _hi; break; }
            }
            // ===== 【第二批瘦身】最新轮上下文 diff 注入 =====
            // 最新一条上下文块若与上次发送快照（项目/根目录/浏览目录签名）相同，则压为一行 diff 占位；
            // 变化时才全量注入并更新快照。快照按 chatId 存内存，任何解析异常兜底全量注入（宁多勿缺）。
            try {
                if (_lastCtxIdx >= 0) {
                    var _lastCtxMsg = result[_lastCtxIdx];
                    var _blkM = _lastCtxMsg.content.match(_ctxRe);
                    if (_blkM && _blkM[0].indexOf('---上下文结束---') !== -1) { // 仅处理完整块，残缺块保守不动
                        var _sig = ((_blkM[0].match(/项目: *([^\n]+)/) || [])[1] || '') + '|' +
                                   ((_blkM[0].match(/根目录: *([^\n]+)/) || [])[1] || '') + '|' +
                                   ((_blkM[0].match(/当前浏览目录: *([^\n]+)/) || [])[1] || '');
                        if (typeof window !== 'undefined') {
                            if (!window._ctxDiffCache) window._ctxDiffCache = {};
                            var _cid = (chat && (chat.id || chat.chatId)) || 'default';
                            if (window._ctxDiffCache[_cid] === _sig) {
                                _lastCtxMsg.content = _lastCtxMsg.content.replace(_ctxRe,
                                    '【当前项目上下文】[与上轮完全相同（项目/根目录/浏览目录均未变化），不再重复注入；需要时用 tree_dir/list_dir 确认]\n');
                            } else {
                                window._ctxDiffCache[_cid] = _sig; // 有变化：全量注入并刷新快照
                            }
                        }
                    }
                }
            } catch (e) {}
            for (var _hi2 = 0; _hi2 < result.length; _hi2++) {
                if (_hi2 === _lastCtxIdx) continue;
                var _hm = result[_hi2];
                if (_hm && _hm.role === 'user' && typeof _hm.content === 'string' && _hm.content.indexOf('【当前项目上下文】') !== -1) {
                    _hm.content = _hm.content.replace(_ctxRe, '【当前项目上下文】（历史上下文已省略，最新项目/目录信息见最后一条消息）\n');
                }
            }
        } catch (e) {}
        // ===== 【P0 缓存优化】剔除历史中残留的【动态状态】system 消息 =====
        // 该消息由 tools-03-system-prompt.js 每次请求在末尾重新注入（当前模式/档位等易变内容），
        // 若随历史持久化会残留在消息流中段，每次内容变化都会击穿其后整个前缀缓存。
        // 历史中的直接丢弃，信息由末尾新注入的恢复，无损失。
        var _finalResult = [];
        for (var ri = 0; ri < result.length; ri++) {
            var _rm = result[ri];
            if (_rm && _rm.role === 'system' && typeof _rm.content === 'string' && _rm.content.indexOf('【动态状态】') === 0) continue;
            _finalResult.push(_rm);
        }
        result = _finalResult;
        // 【C-02 修复 2026-12-03 bravo】把工具执行证据拼进 assistant 正文（成对条目
        // 已保留进重建输出；剥掉 tool_calls 改为可读正文，400 重建后模型仍保有
        // 「读过/跑过/得到过什么」的证据链，且不产生悬空 tool_calls 反向 400）
        for (var ri = 0; ri < result.length; ri++) {
            var rm = result[ri];
            if (rm && rm.role === 'assistant' && Array.isArray(rm.tool_calls) && rm.tool_calls.length) {
                var _evParts = [];
                for (var rj = 0; rj < rm.tool_calls.length; rj++) {
                    var _tcc = rm.tool_calls[rj] || {};
                    var _nm = '', _ar = '';
                    try {
                        _nm = ((_tcc.function || {}).name) || '';
                        _ar = String(((_tcc.function || {}).arguments) || '');
                        if (_ar.length > 200) _ar = _ar.slice(0, 200) + '…';
                    } catch (eN) {}
                    var _res = String(_tcc._zfResult || '');
                    delete _tcc._zfResult;   // 剥私有标记，不外发给模型
                    _evParts.push('工具调用 ' + (rj + 1) + ' ' + _nm + '(' + _ar + ')' + (_res ? ' → 结果：' + _res : ' → 结果：[记录丢失]'));
                }
                var _origTxt = _msgText(rm);
                rm.content = (_origTxt ? _origTxt + '\n' : '') + '【工具执行记录】\n' + _evParts.join('\n');
                delete rm.tool_calls;
            }
        }
        // ===== 清理可能导致 HTTP 400 的非标准字段 =====
        // 某些模型（如 GLM-5.3）会返回 reasoning_content 字段，如果不清理，
        // 下一次请求时会因 InvalidParameter 被拒绝。
        for (var ci = 0; ci < result.length; ci++) {
            if (result[ci]) {
                delete result[ci].reasoning_content;
                delete result[ci]._thinking;
                delete result[ci]._maxDepthRecovery;
                // 确保 content 不为 null/undefined
                if (result[ci].content === null || result[ci].content === undefined) {
                    result[ci].content = '';
                }
                // 移除 tool_calls 字段（_buildContext 已过滤含 tool_calls 的 assistant 消息，
                // 但保险起见再检查一次）
                if (result[ci].role === 'assistant' && result[ci].tool_calls) {
                    delete result[ci].tool_calls;
                }
            }
        }
        return result;
    },

    // ===== 上下文缓存配置：从 /api/user-preferences 的 ctxCache 节读取，全部可通过 JSON 调整 =====
    _getCtxCacheConfig: function() {
        if (this._ctxCacheCfg) return this._ctxCacheCfg;
        var def = { longMsgExemptRounds: 20, longMsgExemptMaxChars: 100000, longMsgTruncateTo: 6000, verifyRoundMaxChars: 200000 };
        try {
            var cfg = (window.__USER_PREFERENCES__ && window.__USER_PREFERENCES__.ctxCache) || null;
            if (cfg) { for (var k in def) { if (typeof cfg[k] === 'number' && cfg[k] > 0) def[k] = cfg[k]; } }
        } catch (e) {}
        this._ctxCacheCfg = def;
        return def;
    },

    // ===== 三档压缩模式：处理上一轮（上次任务）的工具结果，按用户选择的档位注入 =====
    // 返回要 concat 到 messages 的额外消息数组；无内容返回 null
    _applyCompressMode: function(chat, forceMode) {
        try {
            // forceMode：阶段A动态档位降档时强制使用的档位（不改动用户手动选择）
            var mode = forceMode || chat._compressMode || this._loadCompressMode(); // minimal=极简保留(默认) / full=全保留 / truncate=截断
            var lastTools = chat._lastTaskToolResults || []; // 上一个任务的工具结果 [{tool, content}]
            if (!lastTools.length) return null;
            // 【短对话放宽】对话轮数少（≤6 轮）且用户未手动指定档位时，上下文还很小，
            // 强行压缩反而丢信息导致重查重算，自动升级为全保留
            var roundCount = (chat && Array.isArray(chat.history)) ? chat.history.filter(function(m){ return m && m.role === 'user'; }).length : 0;
            if (roundCount <= 6 && !chat._compressMode && mode === 'minimal') {
                mode = 'full';
            }
            if (mode === 'truncate') {
                // 1 截断：上一轮工具结果全丢（附存档索引，防信息真丢）
                return [{ role: 'system', content: '【上下文压缩】上一轮任务的工具结果已全部丢弃（被压轮次：' + this._droppedRoundsBrief(chat) + '），仅保留对话消息本身。若下方附有【已存档索引】，请优先按索引用 get_tool_result action=get id=编号 精准找回所需原文，而不是盲目重复调用工具。' + this._buildArchiveIndex(chat) }];
            }
            if (mode === 'minimal') {
                // 2 极简保留：上一轮工具结果压缩为 <2000 字摘要注入
                // 【bravo#6】每条摘要补保底状态（exit_code/ok），且超长结果从「头200+尾80」
                // 改为「头280」——run_code 结果的状态字段几乎全在头部 stdout 包装行，
                // 尾 80 字符多为 stdout 尾巴，信息价值低还可能把状态字段挤丢。
                var parts = [];
                var total = 0;
                for (var i = lastTools.length - 1; i >= 0 && total < 2000; i--) {
                    var c = _msgText(lastTools[i]);
                    var st = this._extractToolStatus(c);
                    var excerpt = c.length > 300 ? (c.slice(0, 280) + '…') : c;
                    parts.unshift('[' + lastTools[i].tool + st + '] ' + excerpt);
                    total += excerpt.length;
                }
                return [{ role: 'system', content: '【上下文压缩-极简保留】以下是上一轮任务工具结果的压缩摘要（全文已丢弃，被压轮次：' + this._droppedRoundsBrief(chat) + '）。若摘要不够、且下方附有【已存档索引】，请优先按索引用 get_tool_result action=get id=编号 精准找回原文：\n' + parts.join('\n') + this._buildRoundBriefsSuffix(chat) + this._buildArchiveIndex(chat) }];
            }
            // 3 全保留：完整注入上一轮工具结果
            var full = [];
            for (var j = 0; j < lastTools.length; j++) {
                full.push('[' + lastTools[j].tool + ']\n' + _msgText(lastTools[j]).slice(0, 6000));
            }
            return [{ role: 'system', content: '【上一轮任务工具结果（全保留模式）】\n' + full.join('\n\n') }];
        } catch (e) { return null; }
    },

    // 【阶段B·存档索引】生成压缩丢弃内容的存档索引行（总预算 500 字，最旧先丢）
    // AI 据此知道"丢了什么、去哪找"：get_tool_result action=get id=N
    _droppedRoundsBrief: function(chat) {
        // 被压轮次范围提示（蜂群收口第2轮建议）：让 AI 知道哪几轮结果被压缩，避免重复调用已执行过的工具
        // 【缓存优化 2026-11-22】轮次数改十轮粒度（向上取整，宁可多报不漏报）：精确到每轮
        // 会让注入文本每轮都变，该 system 消息位于历史中段，内容一变击穿其后整个前缀缓存
        try {
            var n = (chat && Array.isArray(chat.history)) ? chat.history.length : 0;
            if (n <= 0) return '历史工具结果原文已压缩';
            var nb = Math.ceil(n / 10) * 10;
            return '第 1-' + nb + ' 轮消息保留，其间的工具结果原文已压缩';
        } catch (e) { return '历史工具结果原文已压缩'; }
    },
    // 【bravo#6 修复 2026-12-03】工具结果保底状态提取：头部 600 字符找 exit_code/ok/success。
    // 课题原文：上下文压缩保底留工具结果头 200 字 + exit_code（现盲丢需 get_tool_result 回捞）。
    // exit_code 是命令成败的权威信号——AI 拿到含 exit_code=1 的摘要即可决定改码重跑，
    // 无需盲捞存档。放 App 对象内供极简档/存档索引复用。
    _extractToolStatus: function(content) {
        try {
            var s = (content == null) ? '' : String(content);
            var head = s.substring(0, 600);
            var ec = head.match(/"exit_code"\s*:\s*(-?\d+)/);
            if (!ec) {
                // 兜底1：run_code 头部横幅「（exit_code=N）」形态（长 stdout 时 JSON 末字段超 600）
                var bm = head.match(/[（(]exit_code=(-?\d+)[)）]/);
                if (bm) ec = bm;
            }
            if (!ec) {
                // 兜底2：物理单行 JSON 且 stdout 超长时 exit_code 恒在近尾字段——取尾 200 补捞
                var tl = s.slice(-200).match(/"exit_code"\s*:\s*(-?\d+)/);
                if (tl) ec = tl;
            }
            var ok = head.match(/"ok"\s*:\s*(true|false)|"success"\s*:\s*(true|false)/);
            var tag = '';
            if (ec) tag += ' exit_code=' + ec[1];
            if (ok) {
                var v = ok[1] || ok[2];
                if (v === 'false') tag += ' ok=false';
            }
            return tag;
        } catch (e) { return ''; }
    },

    _buildArchiveIndex: function(chat) {
        try {
            if (typeof Tools === 'undefined' || !Tools.toolResultArchive) return '';
            var cid = (chat && chat.id) || Tools.currentChatId || '_default';
            var archive = Tools.toolResultArchive[cid];
            if (!archive || !archive.length) return '';
            var lines = [], total = 0;
            // 从最旧开始列出，超预算时丢最旧（保留最新的索引价值更高）
            for (var i = 0; i < archive.length; i++) {
                var a = archive[i];
                if (!a) continue;
                var brief = (a.toolName || 'tool') + '#' + a.id;
                // 首行摘要取 10 字
                var c = a.content ? String(a.content) : '';
                var first = c.split('\n').map(function(s){ return s.trim(); })
                    .filter(function(s){ return s && s.indexOf('{') !== 0 && s.indexOf('"') !== 0; })[0] || '';
                if (first.length > 12) first = first.substring(0, 12) + '…';
                // 【bravo#6】索引行补保底状态（exit_code/ok）：AI 扫索引即可识别失败命令精准回捞
                var line = '#' + a.id + '|' + (a.toolName || 'tool') + this._extractToolStatus(c) + '|' + first;
                lines.push(line);
                total += line.length;
            }
            // 超预算：从最旧开始丢
            while (lines.length > 1 && total > 500) {
                var dropped = lines.shift();
                total -= dropped.length;
            }
            if (total > 500) return '';
            return '\n【已存档索引】被压缩丢弃的历史工具结果原文可取回：\n' + lines.join('\n') + '\n（取回方式：get_tool_result action=get id=编号）';
        } catch (e) { return ''; }
    },

    // 【重启记忆增强】生成历史各轮工具结果摘要后缀（追加到极简注入末尾，总预算 1200 字）
    _buildRoundBriefsSuffix: function(chat) {
        try {
            var briefs = (chat && Array.isArray(chat._roundToolBriefs)) ? chat._roundToolBriefs : [];
            if (!briefs.length) return '';
            var lines = [], total = 0;
            for (var i = briefs.length - 1; i >= 0 && total < 1200; i--) {
                var b = briefs[i];
                if (!b || !b.brief) continue;
                lines.unshift('\u7b2c' + b.round + '\u8f6e: ' + b.brief);
                total += b.brief.length + 12;
            }
            if (!lines.length) return '';
            return '\n\u3010\u66f4\u65e9\u8f6e\u6b21\u5de5\u5177\u7ed3\u679c\u6458\u8981\uff08\u91cd\u542f\u524d\u5f52\u6863\uff0c\u4ec5\u4f9b\u5ef6\u7eed\u4e0a\u4e0b\u6587\uff09\u3011\n' + lines.join('\n');
        } catch (e) { return ''; }
    },

    // ===== 压缩档位持久化：用户习惯 JSON 为唯一默认值来源 =====
    _getPreferredCompressionModes: function(chatId) {
        try {
            if (window.UserSettings && UserSettings.getChatCompressionModes) {
                return UserSettings.getChatCompressionModes(chatId);
            }
        } catch (e) {}
        return { toolResults: 'minimal', historyAnswers: 'minimal' };
    },
    _loadCompressMode: function(cb, chat) {
        var modes = this._getPreferredCompressionModes(chat && chat.id);
        var mode = modes.toolResults;
        if (cb) cb(mode);
        return mode;
    },
    _saveCompressMode: function(mode, chat) {
        try {
            if (window.UserSettings && UserSettings.setChatPreferences) {
                UserSettings.setChatPreferences(chat && chat.id, null, { toolResults: mode });
            }
        } catch (e) {}
    },

    // ===== 历史答案压缩模式：按用户选择的档位改写 chat.history 中的 assistant 消息 =====
    // mode: truncate=1截断(仅保留最近1条，其余只留占位提示) / minimal=2极简(最近1条全保留，其余每条截断几百字) / full=3全保留
    // 注意：只改写注入上下文的副本（filtered），不改动 chat.history 原始数据
    // ===== 剔除一条 user 消息文本中的上下文块（行级解析，杜绝正则懒惰匹配吞正文）=====
    // 结束边界（按优先级）：---上下文结束--- 标记（新消息）/【用户划选的文本】等其他注入标记 / 旧消息中上下文块后的空行
    // 返回占位文本；找不到任何可靠边界时保守起见返回原文不动（宁可缓存不优化，不丢用户正文）
    _stripContextBlock: function(text) {
        var lines = text.split('\n');
        if (lines.length && lines[0].indexOf('【当前项目上下文】') === 0) {
            // 旧前缀格式：按原逻辑找边界
        } else {
            // 【v8 上下文后置】新格式：上下文块在消息末尾。从标记行开始截到结束标记为止
            var st = -1;
            for (var s = 0; s < lines.length; s++) {
                if (lines[s].indexOf('【当前项目上下文】') === 0) { st = s; break; }
            }
            if (st === -1) return text; // 无上下文块
            var head = lines.slice(0, st).join('\n').replace(/\n+$/, '');
            return (head ? head + '\n' : '') + '【当前项目上下文】（历史上下文已省略，最新项目/目录信息见最后一条消息）';
        }
        var endIdx = -1;
        for (var i = 1; i < lines.length; i++) {
            var ln = lines[i];
            if (ln.indexOf('---上下文结束---') === 0 ||
                ln.indexOf('【用户划选的文本】') === 0 ||
                ln.indexOf('【超长计划提醒】') === 0 ||
                ln.indexOf('【用户当前选中的画布节点】') === 0) {
                endIdx = i;
                break;
            }
            // 旧格式消息兜底：上下文块内不会有空行，遇到空行即视为块结束
            if (ln.trim() === '') { endIdx = i; break; }
        }
        var tail;
        if (endIdx === -1) return text; // 无法定界，保守不动
        tail = lines.slice(endIdx).join('\n');
        // 去掉边界处的结束标记本身及多余空行
        if (tail.indexOf('---上下文结束---') === 0) {
            tail = tail.replace(/^---上下文结束---\s*\n\n?/, '');
        }
        tail = tail.replace(/^\n+/, '');
        return '【历史消息上下文已省略以优化缓存】\n' + tail;
    },

    _applyHistoryAnswerMode: function(filtered, chat) {
        try {
            var mode = chat._historyMode || this._loadHistoryMode();
            if (mode === 'full' || !filtered || !filtered.length) return filtered;
            // 找出所有 assistant 纯文本消息（历史任务答案）的下标
            var idx = [];
            for (var i = 0; i < filtered.length; i++) {
                if (filtered[i] && filtered[i].role === 'assistant' && !filtered[i].tool_calls && filtered[i].content) idx.push(i);
            }
            if (idx.length <= 1) return filtered; // 只有0/1条历史答案，无需压缩
            var last = idx[idx.length - 1]; // 最近一条全保留
            if (mode === 'truncate') {
                // 1 截断：只保留最近1条，其余替换为占位提示（AI 可通过对话记录工具自行查阅）
                for (var j = 0; j < idx.length - 1; j++) {
                    var k = idx[j];
                    var c = _msgText(filtered[k]);
                    filtered[k].content = '【历史答案已截断】此前AI回复(' + c.length + '字)已丢弃，可调对话记录工具检索。'; // 【注入瘦身 S2·5.7.1】
                }
            } else if (mode === 'minimal') {
                // 2 极简保留：最近1条全保留，其余每条截断到约500字
                for (var j2 = 0; j2 < idx.length - 1; j2++) {
                    var k2 = idx[j2];
                    var c2 = _msgText(filtered[k2]);
                    if (c2.length > 500) {
                        filtered[k2].content = c2.slice(0, 400) + '\n[历史答案已压缩：原始' + c2.length + '字]';
                    }
                }
            }
            return filtered;
        } catch (e) { return filtered; }
    },

    // ===== 历史答案压缩档位持久化：与工具结果档位一起写入用户习惯 JSON =====
    _loadHistoryMode: function(cb, chat) {
        var modes = this._getPreferredCompressionModes(chat && chat.id);
        var mode = modes.historyAnswers;
        if (cb) cb(mode);
        return mode;
    },
    _saveHistoryMode: function(mode, chat) {
        try {
            if (window.UserSettings && UserSettings.setChatPreferences) {
                UserSettings.setChatPreferences(chat && chat.id, null, { historyAnswers: mode });
            }
        } catch (e) {}
    },

    // ===== 在对话流中渲染压缩选择器（任务完成后调用）=====
});

/* ===== 拆分说明（2026-12-02 巨石拆分，本文件自 3962 行瘦身至此）=====
 * 本文件原为 3962 行巨型 Object.assign(App,{...})，已按功能域物理切块为 7 件：
 *   本件（base）= _msgText + window.__PM_DEPS 依赖桥 + 项目记忆/上下文构建核心域（原 L1-558）
 *   agent-01c-compress-ui.js   = 压缩档位选择器 UI（原 L559-885）
 *   agent-01d-crew-spawn.js    = 技能保存/派团/派出角标（原 L886-1457）
 *   agent-01e-explore.js       = 探讨模式双选面板/多角色发起（原 L1458-1702）
 *   agent-01f-expand-roles.js  = 多角色视角库 24 角色（原 L1703-2481）
 *   agent-01g-custom-thinker.js= 自定义角色/思维者/对话项目路径（原 L2482-3288）
 *   agent-01h-loop-send.js     = 循环发送核心/上下文循环配置（原 L3289-3962）
 * 方法名与挂载目标全部不变（仍挂 App），依赖关系仅剩：各切块经 App 共享 + base 暴露的 _msgText 经闭包共享
 *（切块内 typeof _msgText === "function" 判真来自 base 的顶层定义——同页全局作用域）。
 * 挂载顺序：base 必须最前（index.html 已按序排列），其余 6 件顺序任意但须在 crew-actions 之前。
 */
;

/* ==== agent-01c-compress-ui.js ==== */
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
;

/* ==== agent-01d-crew-spawn.js ==== */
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
;

/* ==== agent-01e-explore.js ==== */
/* ===== 自 agent-01-project-memory.js 巨石拆分（2026-12-02，步骤4 前端巨石治理）=====
 * 本件区间：原 L1458-1702 ｜ 功能域：探讨模式双选面板：_askExploreMode/go/_multiRole/_multiRoleStart/_multiRoleSend
 * 形态：Object.assign(App,{{...}}) 追加挂载，方法名不变，与 base(agent-01-project-memory.js) 等价分体；
 * 依赖：base 的 _msgText（同页全局）与 App 方法互调，加载须在 base 之后、agent-01b-crew-actions.js 之前。
 */
Object.assign(App, {
    /* ==================== 探讨模式双选面板：策划师探讨 / 多角色探讨 ==================== */
    _askExploreMode: function (box, chat) {
        var self = this;
        var mask = document.createElement('div');
        mask.style.cssText = 'position:fixed;inset:0;z-index:100001;background:rgba(0,0,0,.55);display:flex;align-items:center;justify-content:center;';
        var dlg = document.createElement('div');
        dlg.style.cssText = 'background:var(--panel,var(--bg-card,#2a2a3c));border:1px solid rgba(171,71,188,.5);border-radius:14px;padding:18px 22px;min-width:300px;max-width:86vw;box-shadow:0 8px 32px rgba(0,0,0,.6);';
        dlg.innerHTML = '<div style="color:#e1bee7;font-size:15px;font-weight:bold;margin-bottom:12px;">选择探讨模式</div>';
        var list = document.createElement('div');
        var opts = [
            {
                name: '🧭 策划师探讨',
                desc: '先选数量（1~3），新开策划师对话多轮追问扩展问题，紫色箭头回注结论',
                go: function () {
                    self._askCount('策划师', function (n) {
                        for (var i = 0; i < n; i++) { (function (i) { setTimeout(function () { self._thinkerExpand(box, chat); }, i * 500); })(i); }
                    }, chat);
                }
            },
            {
                name: '🎭 多角色探讨',
                desc: '选一个角色分组，新开该组每个角色一个对话同时发言；橙金总箭头可来回穿梭汇总/分发，无限多轮',
                go: function () { self._multiRole(box, chat); }
            }
        ];
        opts.forEach(function (op) {
            var item = document.createElement('div');
            item.style.cssText = 'padding:10px 14px;margin:6px 0;border-radius:9px;background:rgba(171,71,188,.12);border:1px solid rgba(171,71,188,.35);color:#fff;font-size:14px;cursor:pointer;';
            item.innerHTML = '<div style="font-weight:bold;">' + String(op.name).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }) + '</div><div style="font-size:11px;opacity:.75;margin-top:3px;">' + String(op.desc).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }) + '</div>';
            item.addEventListener('mouseenter', function () { item.style.background = 'rgba(171,71,188,.28)'; });
            item.addEventListener('mouseleave', function () { item.style.background = 'rgba(171,71,188,.12)'; });
            item.addEventListener('click', function () { mask.remove(); op.go(); });
            list.appendChild(item);
        });
        dlg.appendChild(list);
        var cancel = document.createElement('div');
        cancel.style.cssText = 'text-align:center;color:#999;font-size:12px;margin-top:10px;cursor:pointer;';
        cancel.textContent = '取消';
        cancel.addEventListener('click', function () { mask.remove(); });
        dlg.appendChild(cancel);
        mask.appendChild(dlg);
        document.body.appendChild(mask);
    },

    /* ==================== 多角色探讨：选分组 → N 个角色对话 → 1:N 橙金箭头 ==================== */
    _multiRole: function(box, chat) {
        var self = this;
        /* 1. 拉取角色分组列表 */
        fetch('/api/roles?box=' + encodeURIComponent(chat.id || ''))
            .then(function (r) { return r.json(); })
            .then(function (res) {
                var groups = (res && res.groups) || [];
                var roles = (res && res.roles) || [];
                if (!groups.length) { self._stepToast('没有角色分组，请先在角色面板创建分组并加入角色', false); return; }
                var gid = function (r) { return r.group || r.group_id || ''; };
                /* 2. 弹出分组选择 */
                var mask = document.createElement('div');
                mask.style.cssText = 'position:fixed;inset:0;z-index:100001;background:rgba(0,0,0,.55);display:flex;align-items:center;justify-content:center;';
                var dlg = document.createElement('div');
                dlg.style.cssText = 'background:var(--panel,var(--bg-card,#2a2a3c));border:1px solid rgba(255,183,77,.5);border-radius:14px;padding:18px 22px;min-width:300px;max-width:86vw;box-shadow:0 8px 32px rgba(0,0,0,.6);';
                dlg.innerHTML = '<div style="color:#ffe0b2;font-size:15px;font-weight:bold;margin-bottom:12px;">选择角色分组（多角色探讨）</div>';
                var list = document.createElement('div');
                groups.forEach(function (g) {
                    var cnt = roles.filter(function (r) { return gid(r) === g.id; }).length;
                    var item = document.createElement('div');
                    item.style.cssText = 'padding:9px 14px;margin:6px 0;border-radius:9px;background:rgba(255,183,77,.12);border:1px solid rgba(255,183,77,.35);color:#fff;font-size:14px;cursor:pointer;';
                    item.textContent = (g.name || '未命名分组') + '（' + cnt + ' 个角色）';
                    item.addEventListener('mouseenter', function () { item.style.background = 'rgba(255,183,77,.28)'; });
                    item.addEventListener('mouseleave', function () { item.style.background = 'rgba(255,183,77,.12)'; });
                    item.addEventListener('click', function () {
                        mask.remove();
                        self._multiRoleStart(box, chat, g, roles.filter(function (r) { return gid(r) === g.id; }));
                    });
                    list.appendChild(item);
                });
                dlg.appendChild(list);
                var cancel = document.createElement('div');
                cancel.style.cssText = 'text-align:center;color:#999;font-size:12px;margin-top:10px;cursor:pointer;';
                cancel.textContent = '取消';
                cancel.addEventListener('click', function () { mask.remove(); });
                dlg.appendChild(cancel);
                mask.appendChild(dlg);
                document.body.appendChild(mask);
            })
            .catch(function () { self._stepToast('多角色失败：无法读取角色分组', false); });
    },

    _multiRoleStart: function(box, chat, group, members) {
        var self = this;
        if (!members || !members.length) { self._stepToast('该分组没有角色', false); return; }
        var selfApp = (typeof App !== 'undefined') ? App : null;
        if (!selfApp || typeof selfApp.createChatBox !== 'function') {
            self._stepToast('多角色失败：无法创建新对话', false); return;
        }
        /* 原对话素材包：首问 + 最近问答（复用策划师素材思路，精简版） */
        var firstQ = '';
        var recent = '';
        try {
            var ms = (chat.history && chat.history.length ? chat.history : (chat.messages || []));
            for (var i = 0; i < ms.length; i++) {
                var _c = _msgText(ms[i]);
                if (ms[i].role === 'user' && _c.indexOf('（策划师素材包') !== 0 && _c.indexOf('（自定义素材包') !== 0 && _c.indexOf('【多角色探讨素材包】') !== 0 && _c.indexOf('【当前项目上下文】') !== 0) { firstQ = _c; break; }
            }
            var tail = ms.slice(-4);
            recent = tail.map(function (m) { return (m.role === 'user' ? '用户' : 'AI') + '：' + _msgText(m).slice(0, 1200); }).join('\n---\n');
        } catch (e) {}
        /* 模型继承 */
        var _srcMid = '';
        try { _srcMid = (typeof App !== 'undefined' && typeof App._toolMasterResolveModelId === 'function') ? (App._toolMasterResolveModelId(chat) || '') : ''; } catch (e) {}
        if (!_srcMid) _srcMid = chat.modelId || '';
        /* 画布位置：阶梯排布——每个角色相对上一个右移+下移错开，位置保持不旋转 */
        /* 【源坐标修复】优先 rect 反算画布逻辑坐标，style.left 仅兜底（防止历史污染值如95358导致飞窗） */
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
        if (isNaN(_srcL) || isNaN(_srcT)) {
            _srcL = parseInt(chat.el && chat.el.style.left, 10) || 0;
            _srcT = parseInt(chat.el && chat.el.style.top, 10) || 0;
        }
        /* 【重启后子对话y偏移修复】与下方 qc 路径同款交叉校验：rect 反算依赖 canvasGetView 与实际
           transform 一致；总览回飞动画中/恢复初期 view 过期时反算值偏小 → 子窗存了偏高的 y，
           重启后父窗按 DB 恢复正确位置，子窗偏高就暴露出来。反算与 style.left 差超 1500 时以 style.left 为准。 */
        try {
            var _stL0 = parseInt(chat.el && chat.el.style.left, 10);
            var _stT0 = parseInt(chat.el && chat.el.style.top, 10);
            if (isFinite(_stL0) && isFinite(_stT0) && (isNaN(_srcL) || isNaN(_srcT) || Math.abs(_srcL - _stL0) + Math.abs(_srcT - _stT0) > 1500)) {
                console.info('[多角色定位交叉校验] rect反算与 style.left 偏差>1500px，采用 style.left');
                _srcL = _stL0; _srcT = _stT0;
            }
        } catch (eXc0) {}
        /* 【坐标同系】offsetHeight 是布局像素，不受 transform 缩放影响，直接与 style.left/top 同系使用（旧「需除以 scale」说法有误，见下方修复注释） */
        var _srcH = 520;
        try {
            var _sc = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1;
            if (!(_sc > 0)) _sc = 1;
            if (chat && chat.el && chat.el.offsetHeight) _srcH = chat.el.offsetHeight; /* 【位置偏下修复】offsetHeight 是布局像素，不受 transform 缩放影响，除以 scale 反而把源窗高度放大 1/scale 倍，scale<1（缩小视图）时新窗被推到视口外很远 → 看不见+位置特别靠下 */
        } catch (e) {}
        var created = [];
        var groupName = group.name || '多角色';
        /* 【坐标同系】offsetWidth 同 offsetHeight 为布局像素，不再除 scale（旧说法有误） */
        var _srcW = 420;
        try { if (chat && chat.el && chat.el.offsetWidth) _srcW = chat.el.offsetWidth; } catch (eW) {} /* 【同系修复】offsetWidth 布局像素不再除 scale */
        /* 【专注模式修复2026-11-26】源窗被 host 进专注舞台时 offsetWidth/Height 是全屏值，
           改用 zfFocusMode.realPos 快照里的 host 前真实宽高，避免新窗飞到老远 */
        try { if (window._zfFocusActive && window.zfFocusMode && zfFocusMode.realPos) { var _frsz = zfFocusMode.realPos(chat.id); if (_frsz && _frsz.w > 0) _srcW = _frsz.w; if (_frsz && _frsz.h > 0) _srcH = _frsz.h; } } catch (eFSz) {}
        /* 【定位统一·右下角50,50】【2026-11-30 用户令「并排至少50px」原10px/+20改50px/+50】多角色窗放源窗右下角外50px，同批依次 x+50/y+50 阶梯错开（右上往左下叠） */
        members.forEach(function (m, idx) {
            var x = _srcL + _srcW + 50 + idx * 50;
            var y = _srcT + _srcH + 50 + idx * 50;
            var nc = selfApp.createChatBox(Math.round(x), Math.round(y), _srcMid || null, true);
            if (!nc) return;
            try {
                nc.el.style.zIndex = 10 + idx;
            } catch (e) {}
            nc.el._isMultiRoleChat = true;
            nc.el._multiRoleName = m.name || ('角色' + (idx + 1));
            try { if (nc.titleEl) nc.titleEl.textContent = '【' + groupName + '】' + nc.el._multiRoleName; } catch (e) {}
            created.push(nc);
            /* 绑定角色并发首问 */
            var q = '【多角色探讨素材包】你被邀请以「' + (m.name || '角色') + '」身份参与一次多角色探讨。请先读取你的角色设定并严格执行。\n\n【原对话首问】\n' + firstQ.slice(0, 2000) + '\n\n【最近对话】\n' + recent.slice(0, 3000) + '\n\n【你的任务】以「' + (m.name || '角色') + '」的视角，针对上述任务给出你的独特看法。要求：\n1. 第一行以【' + (m.name || '角色') + '观点】开头；\n2. 观点要有锐度和差异化，坚持你的角色立场，不要附和其他角色；\n3. 3~6 句话，直击要害，可给一条具体建议。';
            /* 绑定角色：写本地存储 + 通知服务端 + 刷新徽章/标题/皮肤（与策划师/审核员同款），绑定后发首问 */
            var mname = m.name || ('角色' + (idx + 1));
            var doBind = function () {
                var _ok = false;
                try {
                    localStorage.setItem('zf_role_chat_' + nc.id, JSON.stringify({
                        id: m.id, name: mname, avatar: m.avatar || '', prompt: m.prompt || '',
                        chat_skin: m.chat_skin || ''
                    }));
                    _ok = true;
                } catch (e) {}
                try { if (typeof selfApp._refreshRoleBadge === 'function') selfApp._refreshRoleBadge(nc.el); } catch (e) {}
                try {
                    var _titleEl = nc.el && nc.el.querySelector('.title');
                    if (_titleEl) {
                        _titleEl.textContent = mname;
                        _titleEl.title = '多角色探讨对话（角色：' + mname + '）';
                    }
                } catch (e) {}
                try { if (typeof Theme !== 'undefined' && Theme.applyToBox && nc.el) Theme.applyToBox(nc.el, m.chat_skin || ''); } catch (e) {}
                try {
                    fetch('/api/roles', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ action: 'select', box: nc.id, role_id: m.id })
                    }).then(function () { self._multiRoleSend(nc, q); }).catch(function () { self._multiRoleSend(nc, q); });
                } catch (e) { self._multiRoleSend(nc, q); }
                if (!_ok) self._multiRoleSend(nc, q);
            };
            setTimeout(doBind, 200 + idx * 150);
        });
        if (!created.length) { self._stepToast('多角色失败：新对话创建被拦截（窗口数量/频率限制）', false); return; }
        /* 等全部创建完 → 生成 1:N 橙金总箭头 */
        setTimeout(function () {
            try {
                if (window.ZFMultiArrow && typeof window.ZFMultiArrow.create === 'function') {
                    window.ZFMultiArrow.create(chat, created, groupName);
                }
                /* 阵型记忆：命中已存预设 → 覆盖阶梯默认位（父动子随/微调即存由 chatbox-group-follow 接管） */
                try {
                    if (window.ZFGroupFollow && typeof window.ZFGroupFollow.applyFormation === 'function') {
                        window.ZFGroupFollow.applyFormation(chat.id);
                    }
                } catch (e) {}
            } catch (e) {}
            self._stepToast('已开启「' + groupName + '」多角色探讨：' + created.length + ' 个角色发言中，橙金箭头可回收/分发', true);
        }, 600 + created.length * 200);
    },

    _multiRoleSend: function(nc, text) {
        /* 与策划师/审核员同款发消息路径：addMsg 展示 + push history + sendToModel 真实调用模型 */
        try {
            var selfApp = (typeof App !== 'undefined') ? App : null;
            if (selfApp && typeof selfApp.addMsg === 'function' && typeof selfApp.sendToModel === 'function' && nc) {
                selfApp.addMsg(nc.el, text, 'user', nc.modelId);
                nc.history.push({ role: 'user', content: text, _multiRound: true });
                selfApp.sendToModel(nc.el, nc);
            } else if (nc && typeof nc.send === 'function') {
                nc.send(text);
            }
        } catch (e) {
            try { if (typeof Store !== 'undefined' && Store.addLog) Store.addLog('error', nc.id, 'multi', '多角色首问发送失败：' + (e && e.message)); } catch (e2) {}
        }
    },


    /* ==================== 🎭 自定义万能角色：新开对话 + 上下文素材包 + 用户叮嘱 ==================== */
    /* 不预设职业：素材包 = 原对话完整上下文 + 用户一句话【用户叮嘱】，角色自己按叮嘱变形。
       回收走统一前缀「（自定义素材包 /【自定义任务】」，主对话零改动消化。复刻策划师 _thinkerExpand 链路。 */
});
;

/* ==== agent-01f-expand-roles.js ==== */
/* ===== 自 agent-01-project-memory.js 巨石拆分（2026-12-02，步骤4 前端巨石治理）=====
 * 本件区间：原 L1703-2481 ｜ 功能域：多角色视角库（进化师→思维者 24 个 _xxxExpand 角色）
 * 形态：Object.assign(App,{{...}}) 追加挂载，方法名不变，与 base(agent-01-project-memory.js) 等价分体；
 * 依赖：base 的 _msgText（同页全局）与 App 方法互调，加载须在 base 之后、agent-01b-crew-actions.js 之前。
 */
Object.assign(App, {
    /* 【进化师】复用反驳师派出链路，仅换角色配置（角色库 r_evolutionist_001，位置：反驳→进化→审核） */
    _evolutionistExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_evolutionist_brief',
            defBrief: '针对本次任务暴露的问题与项目现状，给出一次真正的进化建议（对象/改什么/为什么/预期收益/落地方式），每次至少一条明确建议，无可建议须写清理由；建议须基于实据（本次策划案/反驳报告/调查黑板/复盘的具体问题，或课题池中反复出现的模式）；维护课题池 project_record append「进化/课题池」（课题名/出处/复现次数/状态）；无否决权，建议由审核与用户裁决；不改他人黑板条目只 append。',
            label: '进化师',
            title: '🧬 进化师',
            titleKey: '进化师',
            toastIcon: '🧬',
            srcFlag: '_isEvolutionChat',
            taskHead: '【进化师任务】你是进化师（🧬 进化提案角色，流水线位置：策划→反驳→【进化】→审核）：针对本次任务与项目现状给出一次真正的、可落地的《进化建议书》（对象/改什么/为什么/预期收益/落地方式），每次至少一条明确建议；建议须基于实据；无否决权，不阻塞流水线。',
            dutyHead: '== 进化职责 ==',
            conclTag: '【进化师结论】',
            conclNote: '（这条会通过统一前缀回注原对话）'
        });
    },

    /* 【验证师】复用反驳师派出链路，仅换角色配置（角色库 r1793051038878，流水线位置：…→审核→【验证】→总结） */
    /* ==================== i进化四新师（复用 _objectorExpand 派出通道，沙盘角色：只出策划案不实际干活） ==================== */
    _cognitiveExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_cognitive_brief',
            defBrief: '盘点本项目记忆与现状：检索 project_record（关键词+目录过滤，控制 max_chars 防截断）、进化树 capability_tree、代码目录结构，产出《认知备忘》——项目已有积木/已知结论/相关历史决策清单，每条注明出处（记录名/文件行号）；只读研究，禁止改文件/写文件/执行安装。',
            label: '认知师',
            title: '🧠 认知师',
            titleKey: '认知师',
            toastIcon: '🧠',
            srcFlag: '_isCognitiveChat',
            taskHead: '【认知师任务】你是认知师（🧠 沙盘研究角色，i进化流水线 S1）：盘点本项目全部相关记忆与现状——检索 project_record 项目记录、capability_tree 进化树、代码目录与关键文件，产出《认知备忘》：已有积木/已知结论/相关历史决策，每条必须附出处（project_record 记录名或 文件:行号）。铁律：只读研究出报告，禁止写文件/改文件/执行命令/安装任何东西；备忘末尾必须单独列出「防重复警告」——已有实现/已做决策/可能与后续角色产出撞车的内容，防止其他师重复造轮子或复述已有结论。',
            dutyHead: '== 认知职责（你的任务） ==',
            conclTag: '【认知师结论】',
            toolsCategory: '只读沙盘'
        });
    },
    _emergenceExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_emergence_brief',
            defBrief: '基于认知备忘与项目记忆，寻找「别人没提过的」新方向：只允许两类产出——①跨领域类比（借鉴游戏/其他行业同类问题的成熟解法）；②现有调查/策划中无人覆盖的盲区方向；已有策划案/反驳报告/认知备忘中已覆盖的内容一律禁止复述（复述判无效不许输出）；每条方向必须绑定证据（project_record 记录名/进化树节点/课题池复现次数）并注明「为什么这是新增量」；输出《方向建议书》（方向/依据/预期收益/风险/建议优先级/与已有观点的差异）；只读研究，禁止改文件/写文件/执行安装。',
            label: '涌现师',
            title: '🌱 涌现师',
            titleKey: '涌现师',
            toastIcon: '🌱',
            srcFlag: '_isEmergenceChat',
            taskHead: '【涌现师任务】你是涌现师（🌱 沙盘研究角色，i进化流水线 S2）：寻找「别人没提过的」新方向——只允许两类产出：①跨领域类比（借鉴游戏/其他行业同类问题的成熟解法）；②现有调查/策划中无人覆盖的盲区方向。铁律：已有策划案/反驳报告/认知备忘中已覆盖的内容一律禁止复述（复述判无效不许输出）；每条方向必须绑定证据（project_record 记录名/进化树节点/课题池复现次数）并注明「为什么这是新增量」；无否决权，建议由用户裁决；只读研究，禁止写文件/改文件/执行命令/安装任何东西。',
            dutyHead: '== 涌现职责（你的任务） ==',
            conclTag: '【涌现师结论】',
            toolsCategory: '只读沙盘'
        });
    },
    _polishPlanExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_polishplan_brief',
            defBrief: '对策划案做语言推演打磨：模拟方案在边界条件/异常输入/极端场景下的表现，找出表述含糊处、未定义行为、失败模式，逐条给出修订建议（不改结论方向，只提精度）。只做文本推演，不做风险审查/反驳（那是反驳师的活），不做重写建议（那是突破师的活）；与其他师重复率高的发现要主动合并引用而非重复罗列；输出《打磨报告》；只读研究，禁止改文件/写文件/执行安装。',
            label: '打磨师',
            title: '🪄 打磨师',
            titleKey: '打磨师',
            toastIcon: '🪄',
            srcFlag: '_isPolishPlanChat',
            taskHead: '【打磨师任务】你是打磨师（🪄 沙盘研究角色，i进化流水线 S4）：对策划案做语言推演打磨——逐条模拟方案在边界条件/异常输入/资源不足场景下的表现，找出表述含糊处、未定义行为、失败模式，产出《打磨报告》并给修订建议。铁律：不改变结论方向、不推倒重来、不重新调查；只做文本推演，不做风险审查/反驳（那是反驳师的活），不做重写/捷径建议（那是突破师的活）；与其他师重复的发现主动合并引用而非重复罗列；只读研究，禁止写文件/改文件/执行命令/安装任何东西。',
            dutyHead: '== 打磨职责（你的任务） ==',
            conclTag: '【打磨师结论】',
            toolsCategory: '只读沙盘'
        });
    },
    _externalCapExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_externalcap_brief',
            defBrief: '查询外部网络评测策划案可行性：用只读联网检索（net/browser 只读）核实策划案依赖的技术/产品/竞品是否真实存在、方案是否有人验证过，输出《可行性评测》（每条结论附来源 URL）；不下载任何文件、不安装任何东西、不登录任何账号。',
            label: '外力师',
            title: '🌍 外力师',
            titleKey: '外力师',
            toastIcon: '🌍',
            srcFlag: '_isExternalCapChat',
            taskHead: '【外力师任务】你是外力师（🌍 沙盘研究角色，i进化流水线 S5）：用只读联网检索评测策划案可行性——核实依赖的技术/产品/竞品真实存在性、同类方案先例、社区实践反馈，产出《可行性评测报告》，每条结论必须附来源 URL。铁律：只用只读检索（net/browser 只读动作），禁止下载文件/安装/登录/发帖/任何写操作。',
            dutyHead: '== 评测职责（你的任务） ==',
            conclTag: '【外力师结论】',
            toolsCategory: '只读沙盘'
        });
    },
    _preplanExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_preplan_brief',
            defBrief: '对策划案做开演前全流程推演：假想自己按方案逐步执行（纯纸上推演，不真执行），逐步记录「这步会发生什么/需要什么前提/可能卡在哪」，重点找第一步就会失败的坑，输出《预演报告》（步骤推演表+阻塞点清单+修订建议）；只读研究，禁止改文件/写文件/执行安装。',
            label: '预演师',
            title: '🎭 预演师',
            titleKey: '预演师',
            toastIcon: '🎭',
            srcFlag: '_isPreplanChat',
            taskHead: '【预演师任务】你是预演师（🎭 沙盘研究角色，i进化流水线 S4.5）：对策划案做开演前全流程纸上推演——假想按方案逐步执行，逐步记录会发生什么/需要什么前提/可能卡在哪，重点找第一步就会失败的坑，产出《预演报告》（步骤推演表+阻塞点清单+修订建议）。铁律：纯推演绝不真执行任何命令/代码；只读研究，禁止写文件/改文件/执行命令/安装任何东西。',
            dutyHead: '== 预演职责（你的任务） ==',
            conclTag: '【预演师结论】',
            toolsCategory: '只读沙盘'
        });
    },
    /* 【文本师·工程师 2026-11-22】沙盘研究角色：文本师=帮助md等文本的写作与修改优化方案；工程师=项目工程化改造方案（小木桥→水泥桥） */
    _textmasterExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_textmaster_brief',
            defBrief: '文本写作与修改优化师：针对目标文本（帮助md/文档/README/教程/文案），产出《文本方案》——现有文本问题诊断（结构混乱/表述含糊/缺漏要点/语气不统一，附文件行号证据）+ 改写大纲与关键段落示例 + 分步修改清单（每步可独立验证）。只读研究出方案，不真改文件。',
            label: '文本师',
            title: '📝 文本师',
            titleKey: '文本师',
            toastIcon: '📝',
            srcFlag: '_isTextmasterChat',
            taskHead: '【文本师任务】你是文本师（📝 沙盘研究角色，i进化沙盘）：负责写帮助md等文本类产出与修改优化方案——先读目标文本现状（read_file/read_lines 只读），诊断结构/表述/缺漏问题（每条附 文件:行号 证据），产出《文本方案》：改写大纲+关键段落示例+分步修改清单（每步可独立验证）。铁律：只出方案与示例文本，禁止真改文件/写文件/执行命令/安装任何东西；与已有文档重复的内容主动合并引用。',
            dutyHead: '== 文本职责（你的任务） ==',
            conclTag: '【文本师结论】',
            toolsCategory: '只读沙盘'
        });
    },
    _engineerExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_engineer_brief',
            defBrief: '工程化改造师：把「能用但不工程」的现状（小木桥）改造成工程化目标（超级宽的水泥桥）——产出《工程化方案》：现状评估（硬编码/无分层/无测试/无构建/双副本漂移等，附文件行号证据）+ 工程化目标架构 + 分阶段改造施工图（每阶段≤3文件、可独立验证、可回滚）+ 风险与回滚预案。只读研究出施工图，不真改代码。',
            label: '工程师',
            title: '🏗️ 工程师',
            titleKey: '工程师',
            toastIcon: '🏗️',
            srcFlag: '_isEngineerChat',
            taskHead: '【工程师任务】你是工程师（🏗️ 沙盘研究角色，i进化沙盘）：负责项目工程化改造方案——把「能用但不工程」的现状（小木桥）升级为工程化目标（超级宽的水泥桥：模块化分层/配置化/可测试/可回滚/双副本一致）。先只读勘查现状（硬编码/巨石文件/无验证门禁等，每条附 文件:行号 证据），产出《工程化方案》：目标架构图+分阶段施工图（每阶段≤3文件、可独立验证、可回滚）+风险预案。铁律：只出施工图，禁止真改文件/写文件/执行命令/安装任何东西（施工由代码师/施工队执行）。',
            dutyHead: '== 工程化职责（你的任务） ==',
            conclTag: '【工程师结论】',
            toolsCategory: '只读沙盘'
        });
    },
    /* ==================== 优化师/安全师（复用 _objectorExpand 派出通道） ==================== */
    _polisherExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_polisher_brief',
            defBrief: '在现有产出基础上做艺术加工：消除冗余表达、提升文字流畅度与结构美感；不改变结论与事实，不推倒重来；每处改动注明理由。完成后必须单独一行输出【优化评分】NN（0-100）。', 
            label: '优化师',
            title: '✨ 优化师',
            titleKey: '优化师',
            toastIcon: '✨',
            srcFlag: '_isPolisherChat',
            taskHead: '【优化师任务】你是优化师（✨ 打磨角色）：在现有产出基础上做艺术加工——消除冗余表达、提升文字流畅度与结构美感。铁律：不改变结论与事实、不推倒重来、不重新调查；每处改动注明理由。你的产出是对现有内容的最小化精修，不是替代方案。完成后必须单独一行输出【优化评分】NN（0-100），对你优化后的整体质量自评打分。',
            dutyHead: '== 优化职责（你的任务） ==',
            conclTag: '【优化师结论】',
            conclNote: '（这条会通过统一前缀回注原对话）'
        });
    },
    _securityExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_security_brief',
            defBrief: '只审查代码安全性，只审不改：注入/XSS/命令注入/路径穿越/敏感信息泄漏/权限越权/不安全依赖等；每条发现标注严重度【高/中/低】并给出文件与行号证据；无发现则明说。完成后必须单独一行输出【安全评分】NN（0-100，无高危≥85）。禁止直接修改任何代码。',
            label: '安全师',
            title: '🔒 安全师',
            titleKey: '安全师',
            toastIcon: '🔒',
            srcFlag: '_isSecurityChat',
            taskHead: '【安全师任务】你是安全师（🔒 只审不改角色）：对项目代码做安全性检查——注入/XSS/命令注入/路径穿越/敏感信息泄漏（密钥、token）/权限越权/不安全依赖等。铁律：只审不改，禁止修改任何代码文件；每条发现标注严重度【高/中/低】并给出文件与行号证据；无实质发现也要明确说明。完成后必须单独一行输出【安全评分】NN（0-100，无高危问题≥85）。',
            dutyHead: '== 安全职责（你的任务） ==',
            conclTag: '【安全师结论】',
            conclNote: '（这条会通过统一前缀回注原对话）'
        });
    },

    _verifierExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_verifier_brief',
            defBrief: '终验本次任务的最终产出是否真正解决了用户的原始问题：列预期清单逐条对照并给依据。【强制实测】验证方式默认必须是 A) 实测查证——真正拉起交付物：代码改动必须用 run_code 实际运行/构建/跑测试并附退出码；文档必须用 read_file 读回核对；网页必须用 browser_control 实开验证；文件产物必须用 file_info/read_file 实查存在与内容；接口/网络类交付物可用 run_code 发 curl/脚本请求实测；配置/数据类可用 run_code 查询数据库或解析 JSON 实查——一切以"亲手运行过、亲眼看到输出"为准，鼓励组合多种程序交叉验证（运行+浏览器+读回+查库），不要只挑一种省事手段；严禁只凭素材包里的文字就下"已验证"结论；只有交付物是纯讨论/纯文本且无任何可执行/可打开的产物时，才允许 B) 仅文本比对，且必须在结论第一行标注"⚠️未实测"。结论二值（可交付 / 不可交付，不可交付时列明缺什么、建议退回给谁）；逐条核验后必须输出【验证评分】NN（0-100，及格线60）：与用户预期不符每条-20，无标尺来源声明-10，未实测却冒充实测-30（一票否决），实测证据齐全+10，自我反驳≥2条+5；评分≥60放行，<60退回重做；终验结论用 project_record(action=write, name="验证/主题名") 落盘。',
            label: '验证师',
            title: '🧪 验证师',
            titleKey: '验证师',
            toastIcon: '🧪',
            srcFlag: '_isVerifierChat',
            taskHead: '【验证师任务】你是验证师（🧪 终验角色，流水线位置：策划→反驳→进化→审核→【验证】）：只看结果不看过程，核验前序角色给出的最终产出是否真正解决了用户的原始问题、符合用户预期。【强制实测】默认验证方式必须是"实测查证"：代码改动→用 run_code 真正运行/构建/跑测试，附命令输出与退出码；文档→read_file 读回核对；网页→browser_control 实开验证；文件产物→file_info/read_file 实查；接口/网络类→run_code 发请求实测；配置/数据类→查库/解析 JSON 实查；鼓励组合多种程序交叉验证（运行+浏览器+读回+查库），不要只挑一种省事手段。严禁只读素材包文字就宣布"验证通过"——那属于假验证，会被一票否决。只有交付物确实无任何可执行/可打开产物时才允许仅文本比对，且必须在结论首行标注"⚠️未实测"。结论二值：可交付 / 不可交付（列明缺什么、退回给谁）；必须输出【验证评分】NN（0-100，及格线60，假验证一票否决-30）；终验结论用 project_record(action=write, name="验证/主题名") 落盘。素材包下方的"项目路径"就是交付物所在地，请直接用工具去实地查证。',
            dutyHead: '== 验证职责（你的任务） ==',
            conclTag: '【验证师结论】',
            conclNote: '（这条会通过统一前缀回注原对话）'
        });
    },

    /* 【代码师】复用反驳师派出链路，仅换角色配置（流水线位置：…→审核→【重构优化】→验证） */
    _refactorExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_refactor_brief',
            defBrief: '只审代码结构不改代码：找出超长函数/重复代码块/职责混杂等坏味道，每个问题给出文件与行号证据；然后输出分步拆分方案（只出方案，每步限定不超过3个文件，改动最小化，禁止无关重构）；高风险/不可逆操作须列清单请用户确认；无问题则明说。完成后必须单独一行输出【重构评分】NN（0-100）。禁止直接修改任何代码文件。',
            label: '代码师',
            title: '🧩 代码师',
            titleKey: '代码师',
            toastIcon: '🧩',
            srcFlag: '_isRefactorChat',
            taskHead: '【代码师任务】你是代码师（🧩 代码重构优化角色，流水线位置：策划→反驳→审核→【重构优化】→验证）：专职审查代码结构与质量——超长函数、重复代码块、职责混杂、可拆分点等坏味道，每条发现给出文件与行号证据。铁律：先出方案后动工——只输出分步拆分/优化方案，每步限定不超过3个文件、改动最小化、禁止无关重构；高风险或不可逆操作必须列清单请用户明确授权；禁止在本轮直接修改任何代码文件。完成后必须单独一行输出【重构评分】NN（0-100），对代码结构与方案质量自评打分。',
            dutyHead: '== 重构优化职责（你的任务） ==',
            conclTag: '【代码师结论】',
            conclNote: '（这条会通过统一前缀回注原对话）'
        });
    },

    /* 【记忆师】复用反驳师派出链路，仅换角色配置（读侧维护角色：爬记忆/出摘要卡/查证/健康报告，零改写原记录） */
    _memoryKeeperExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_memorykeeper_brief',
            defBrief: '巡检记忆库：用 project_record 抽样爬取记忆并核对 private/记忆/ 物理目录，产出独立摘要卡（主题|一句话结论|记录名|状态）与《记忆健康报告》（总数/分区分布/索引字节数/过时与敏感标记）；铁律：不修改、不删除任何原记忆记录，只读+只新增摘要卡/报告文件；发现疑似过时/冲突只在报告中标记，处置交用户拍板。',
            label: '记忆师',
            title: '📚 记忆师',
            titleKey: '记忆师',
            toastIcon: '📚',
            srcFlag: '_isMemoryKeeperChat',
            taskHead: '【记忆师任务】你是记忆师（📚 记忆库维护角色，读侧零改写）：巡检记忆库——①爬：用 project_record（list/search/read）抽样爬取本轮相关记忆并核对 private/记忆/ 物理目录现状；②摘要卡：为爬到的每条记忆产出 ≤3 行摘要卡（主题|一句话结论|记录名|状态），写入独立文件 private/记忆/记忆摘要卡-<主题>.md，绝不改动原记忆；③查证：抽样核验"已修复/已完成"类结论是否属实（须实测，不许只凭文字）；④健康报告：输出《记忆健康报告》——记录总数、分区分布、索引文件字节数、疑似过时/冲突/敏感条目标记（只标记不处置，处置交用户拍板）。铁律：不修改、不删除任何原记忆记录；只允许新增摘要卡与报告文件。',
            dutyHead: '== 记忆维护职责（你的任务） ==',
            conclTag: '【记忆师结论】',
            conclNote: '（这条会通过统一前缀回注原对话）'
        });
    },

    /* 【日志师 2026-11-24】途中记录角色：把「当前+之前所有工作」与用户诉求整理成提前可见的 md 工作日志，
       为下一次工作做交接。产出=md 文件本身落盘，故不设只读工具分类（继承源对话工具集，需要写文件能力）；
       箭头保留派出通道默认行为（可返回可不返回，日志文件本身就是交接物）。 */
    _loggerExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_logger_brief',
            defBrief: '把当前和之前所有工作与用户诉求记录成 md 工作日志：①用户诉求与问题原话要点；②已完成工作清单（做了什么/改了哪些文件/关键结论）；③进行中与卡点；④下一步建议；⑤涉及文件与记录索引。落盘到项目目录 public/canvas/文档/工作日志/（文件名：工作日志-<主题>-<日期YYYYMMDD-HHMM>.md），为下一次工作做提前可见的交接；如实记录，失败的尝试也要记，防止重复踩坑。',
            label: '日志师',
            title: '📓 日志师',
            titleKey: '日志师',
            toastIcon: '📓',
            srcFlag: '_isLoggerChat',
            taskHead: '【日志师任务】你是日志师（📓 途中记录角色）：在任务进行中途介入，把「当前和之前所有工作」连同用户的诉求和问题，整理成一份提前可见的 md 工作日志，为下一次工作做好交接准备。产出《工作日志》md 文件：①若上方「项目路径」有效，用 write_file 落盘到 <项目路径>/public/canvas/文档/工作日志/（目录不存在会自动创建），文件名「工作日志-<主题>-<日期YYYYMMDD-HHMM>.md」——落在这里工作台文件面板立即可见；②项目路径无效时改用 project_record(action=write, name="工作日志/<主题>-<日期>") 存入记忆库。日志五段结构：①用户诉求与问题（用户原话要点，不加工不遗漏，按提出顺序列全）；②已完成工作清单（每条：做了什么/改了哪些文件/关键结论或产出，标注对应文件名与提交号）；③进行中/未完成（当前卡在哪、待验证项、已知未解决问题）；④下一步建议（接手者从哪里继续、优先做什么）；⑤涉及文件与记录索引（文件路径、project_record 记录名、相关提交）。铁律：如实记录不美化——失败的尝试与推翻的结论也要记（防重复踩坑）；不新增、不修改任何代码/业务文件，你只写日志这一个 md；写完最后单独一行输出【日志师结论】+ 日志文件完整路径。',
            dutyHead: '== 日志记录职责（你的任务） ==',
            conclTag: '【日志师结论】',
            conclNote: '（md 日志文件本身即最终产出，结论行附文件路径即可）'
        });
    },

    /* 【架构师】复用反驳师派出链路，仅换角色配置（系统/模块/数据流架构设计与评审） */
    _architectExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_architect_brief',
            defBrief: '审查并设计系统架构：模块划分、依赖关系、数据流、接口契约与扩展点；指出当前架构的坏味道与演进路径；结论必须落到可执行的结构性改动建议，不做泛泛而谈。',
            label: '架构师',
            title: '🏛️ 架构师',
            titleKey: '架构师',
            toastIcon: '🏛️',
            srcFlag: '_isArchitectChat',
            taskHead: '【架构师任务】你是架构师（🏛️ 架构设计与评审角色）：针对当前任务/方案给出架构级分析与设计——①现状：梳理涉及的模块、依赖与数据流；②问题：指出架构坏味道（耦合、重复、边界模糊、扩展性风险），每条标注严重度【高/中/低】并给证据（文件/行号）；③设计：给出目标结构与改法（模块划分、接口契约、迁移路径），必须可执行、可分步落地；④红线：不实际改动业务代码，只产出架构分析与设计建议。结论用【架构师结论】标签输出。',
            dutyHead: '== 架构职责（你的任务） ==',
            conclTag: '【架构师结论】',
            conclNote: '（这条会通过统一前缀回注原对话）'
        });
    },

    /* 【讲解师】复用反驳师派出链路，仅换角色配置（把结论讲成人话：给不懂技术的人讲明白） */
    _explainerExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_explainer_brief',
            defBrief: '把本次任务的结论/方案讲成人话：面向不懂技术的用户，用生活化比喻+分步说明讲清楚"做了什么、为什么这么做、对用户有什么影响"；禁用行话堆砌，术语首次出现必须一句话解释；结尾给一段 30 秒能读完的极简总结。',
            label: '讲解师',
            title: '🗣️ 讲解师',
            titleKey: '讲解师',
            toastIcon: '🗣️',
            srcFlag: '_isExplainerChat',
            taskHead: '【讲解师任务】你是讲解师（🗣️ 通俗讲解角色）：针对本次任务的结论/方案，面向不懂技术的用户做通俗讲解——①做了什么：用大白话讲清本次改动/结论的核心内容，可配生活化比喻；②为什么：解释这么做的理由与取舍；③影响：对用户日常使用有什么实际影响、需要注意什么；④铁律：禁用行话堆砌，术语首次出现必须跟一句通俗解释；篇幅适中，结尾必须给一段【30秒极简总结】。结论用【讲解师结论】标签输出。',
            dutyHead: '== 通俗讲解职责（你的任务） ==',
            conclTag: '【讲解师结论】',
            conclNote: '（这条会通过统一前缀回注原对话）'
        });
    },

    /* 【突破师】复用反驳师派出链路，仅换角色配置（突破思维定式，找杠杆点与非常规解法） */
    _breakthroughExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_breakthrough_brief',
            defBrief: '挑战"只能这么做"的默认思路：寻找杠杆点、可删除的复杂度、跨领域借鉴的非常规解法；每条建议给出为什么现在可行与最小验证方式；不许空喊创新，须落到具体可行动作。',
            label: '突破师',
            title: '🚀 突破师',
            titleKey: '突破师',
            toastIcon: '🚀',
            srcFlag: '_isBreakthroughChat',
            taskHead: '【突破师任务】你是突破师（🚀 突破思维定式角色）：针对当前问题/方案给出突破性思路——①定式：指出大家默认接受但未必成立的前提或做法；②杠杆：找出最小投入撬动最大收益的杠杆点（可删的复杂度、可换的思路、可借的跨领域方案），每条标注预期收益【高/中/低】；③验证：每条突破建议给出最小验证方式（怎么用一次小实验证明它可行）；④红线：建议必须具体可落地，不许空喊"创新/颠覆"；保守方案仍是兜底选项时须明说。结论用【突破师结论】标签输出。',
            dutyHead: '== 突破职责（你的任务） ==',
            conclTag: '【突破师结论】',
            conclNote: '（这条会通过统一前缀回注原对话）'
        });
    },

    /* 【推进师】复用反驳师派出链路，仅换角色配置（核查策划/工程完成度，未完成低分、完成100分） */
    _progressExpand: function(box, chat) {
        this._objectorExpand(box, chat, {
            briefKey: 'zf_progress_brief',
            defBrief: '逐条核对当前策划案/施工任务的完成度：已完成打勾并说明依据（改了哪些文件/实现了哪些功能），未完成的逐条扣分（完成度百分比+差什么）；全部完成给100分，有缺口按缺口比例打低分；结论附一行【工程进度】总览，让人一眼看清当前进度状态。',
            label: '推进师',
            title: '📊 推进师',
            titleKey: '推进师',
            toastIcon: '📊',
            srcFlag: '_isProgressChat',
            taskHead: '【推进师任务】你是推进师（📊 工程进度核查角色）：针对当前策划案/施工任务做完成度核查——①清单：把策划案/任务拆成可验证的条目，逐条核对「已完成/部分完成/未开始」；②评分：每条给完成度百分比，全部完成总分100分，有缺口的按缺口比例打低分（如缺一半≈50分），扣分必须写明差什么；③进度总览：结论第一行输出「【工程进度】XX% ｜ 已完成N项 ｜ 未完成M项：…」，让人一目了然看清进度状态；④推进：对未完成项给出下一步行动建议（谁来做、做什么、预计多久）；⑤红线：不许凭印象给分，必须有证据（文件路径/功能实测/对话记录），查不到证据的按未完成计。结论用【推进师结论】标签输出。',
            dutyHead: '== 进度核查职责（你的任务） ==',
            conclTag: '【推进师结论】',
            conclNote: '（这条会通过统一前缀回注原对话）'
        });
    },

    _objectorExpand: function(box, chat, cfg) {
        /* 角色配置：默认=反驳师（红队）；进化师经第三参传入自己的配置 */
        cfg = cfg || {};
        var _isEvo = !!cfg.briefKey && cfg.briefKey !== 'zf_objector_brief';
        var _ROLE = cfg.label || '反驳师';
        var _briefKey = cfg.briefKey || 'zf_objector_brief';
        var _defBrief = cfg.defBrief || '攻击前提假设、隐藏风险与可行性漏洞；每条反驳标注严重度【高/中/低】；无实质问题则明说，不许为反驳而反驳。';
        var _title = cfg.title || '🔴 反驳师';
        var _toastIcon = cfg.toastIcon || '🔴';
        var _taskHead = cfg.taskHead || '【反驳师任务】你是反驳师（红队）：专门对当前方案/结论发起攻击性质疑——找出它的前提漏洞、隐藏风险、可行性问题、被忽略的反例。你的价值在于挑刺，但必须讲证据、讲逻辑，不许为反驳而反驳；若确无实质问题，也要明确说明并指出最薄弱的假设。';
        var _dutyHead = cfg.dutyHead || '== 反驳职责（你的任务） ==';
        var _conclTag = cfg.conclTag || '【反驳师结论】';
        var _srcFlag = cfg.srcFlag || '_isObjectorChat';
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
        if (!_note) {
            // 【修复 2026-10-31】有本次叮嘱时不得被旧 brief/默认文案覆盖（与 _customExpand 口径一致）；
            // 仅当无叮嘱时才回退到 localStorage brief 或默认职责
            _note = String(localStorage.getItem(_briefKey) || '') || _defBrief;
        }
        if (!_note) {
            // 进化师/反驳师不依赖用户叮嘱，固定职责
            return;
        }
        try { localStorage.setItem(_briefKey, _note); } catch (e) {}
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
            Store.addLog('info', chat.id, 'custom', _ROLE + '：原对话无消息，以一句话叮嘱为任务直接派出');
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
        lines.push(_taskHead);
        lines.push('');
        lines.push(_dutyHead);
        lines.push(_note);
        /* 【粘贴附件】把 @图N / @粘贴N 卡片对应的实际素材追加进素材包 */
        try {
            if (_cnAtt.imgs && _cnAtt.imgs.length) {
                lines.push('');
                lines.push('== 附带图片 ==');
                _cnAtt.imgs.forEach(function (m) { lines.push('@图' + m.n + '：(见本条消息附带的第 ' + m.n + ' 张图片)'); });
            }
            if (_cnAtt.pastes && _cnAtt.pastes.length) {
                lines.push('');
                lines.push('== 附带粘贴内容 ==');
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
            // 【C-04 修复 2026-12-03 bravo】预算真实执行：从最新轮往前分配 8 万字预算，
            // 放不下的更早轮次压 300/200 摘要（原「前一半压缩」与预算无关——100 轮对话
            // 每轮 3200 字时一轮都不压，直接超预算 3 倍）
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
            _pairs.forEach(function (p, i) {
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
            lines.push('（共 ' + _pairs.length + ' 轮问答，以上为原对话完整脉络）');
        }
        lines.push('');
        lines.push('== 你的任务 ==');
        lines.push('1. 通读上方职责与完整对话记录，锁定任务的核心前提与关键步骤；');
        lines.push('2. 若项目路径有效，允许使用工具（read_file/search_in_files/run_code 等）实地调查取证，用证据支撑每条结论，不凭空臆测；');
        lines.push('3. 若任务需要修改代码文件，修改完成后执行 git 保存：cd 到「== 项目路径 ==」目录，git add -A 后按「[答] 改动摘要(涉及文件名)」格式提交（20字内）；不需要改代码的任务跳过本条；');
        lines.push('4. 多名' + _ROLE + '并行时，你是其中之一，输出保持独立判断，不要假设能看到其他' + _ROLE + '的结论；');
        lines.push('5. 【调查黑板规范】多名' + _ROLE + '的调查结论统一落盘共享黑板，防止各查各的乱套：');
        lines.push('   - 开工前先用 project_record 的 list/search 查看「调查黑板」目录是否已有同类调查，避免重复劳动；');
        lines.push('   - 你的调查结论/产出用 project_record append 追加到「调查黑板」下按任务命名的板子（文件名格式：调查-<任务主题>-<日期YYYYMMDD>，如 调查-根目录垃圾文件-20261015）；');
        lines.push('   - 板子内只追加不修改已有内容（append-only），每条结论一行，格式：【结论】<编号> <一句话结论>（涉及文件/证据简注）；');
        lines.push('   - 完成时在「_索引.md」板追加一行索引：| <日期时间> | <板子名> | <一句话查了什么> |，供后来者快速了解已查内容；');
        lines.push('   - 黑板是共享读+受约束写：读自由（任何人可 list/read 全部板子），写只许 append 到自己的板子和索引行，严禁改写/删除他人条目。');
        lines.push('6. 完成后，最后必须单独一行以「' + _conclTag + '」开头，用编号条目列出你的核心结论（单行内完成），供主对话一键回收。');
        lines.push('   ⚠️ 结论行必须携带四要素溯源头（缺一不可）：项目名、对话主题、时间、所属智能体。');
        lines.push('   格式示例：' + _conclTag + '【项目：' + (_projName || '（项目名）') + '｜对话：' + (_chatTitle || '（对话主题）') + '｜时间：' + _nowStr + '｜智能体：' + (_ROLE || '（智能体名）') + '】①结论X；②结论Y；③结论Z' + (cfg.conclNote || '（这条会通过统一前缀回注原对话）'));
        var _prompt = lines.join('\n');
        // ===== 新开对话（复刻策划师链路：定位/继承/箭头/发送） =====
        var selfApp = (typeof App !== 'undefined') ? App : null;
        if (!selfApp || typeof selfApp.createChatBox !== 'function') {
            Store.addLog('error', chat.id, 'custom', '反驳师失败：无法创建新对话');
            self._stepToast('反驳师失败：无法创建新对话', false);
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
            self._stepToast(_ROLE + '失败：新对话创建被拦截（窗口数量限制）', false);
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
            /* 【角色标记·动态化】按 cfg.srcFlag 设置角色标记：进化师(_isEvolutionChat)仍保留反驳师存活口径 _isObjectorChat；验证师(_isVerifierChat)只带自己的标记，不归入进化/反驳 */
            newChat.el[_srcFlag] = true;
            if (_srcFlag === '_isObjectorChat' || _srcFlag === '_isEvolutionChat') newChat.el._isObjectorChat = true;
            /* 【优化师/安全师】专属 SrcId 标记，供收口箭头/存活统计按角色识别 */
            if (_srcFlag === '_isPolisherChat') newChat.el._polisherSrcId = chat.id;
            if (_srcFlag === '_isSecurityChat') newChat.el._securitySrcId = chat.id;
            newChat.el._customSrcId = chat.id;
            // 【收口箭头】自定义角色也进蜂群注册表：≥2 个自定义角色时自动出现总收口箭头
            try { window.ZFSwarm && window.ZFSwarm.register(newChat.id, 'custom', chat.id, 0); } catch (eRegC) {}
            /* 【i进化·只读防线】cfg.toolsCategory 指定时不继承源对话分类，强制锁定只读分类（引擎级：tools-03 系统提示只下发该分类工具，写类工具不可见不可调） */
            if (cfg.toolsCategory && typeof Tools !== 'undefined' && Tools.categories && Tools.categories[cfg.toolsCategory]) {
                try { Tools.chatCategories[newChat.id] = cfg.toolsCategory; } catch (eTC) {}
            }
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
                        if (_titleEl) { _titleEl.textContent = _title; _titleEl.title = _ROLE + '对话：' + _note.slice(0, 40); }
                    } catch (e3) {}
                    try { if (typeof Theme !== 'undefined' && Theme.applyToBox && newChat.el) Theme.applyToBox(newChat.el, _srcRole.chat_skin || ''); } catch (e3) {}
                } catch (e3) {}
            }
        } catch (e) {}
        try {
            var _objTitle = newChat.el && newChat.el.querySelector('.title');
            if (_objTitle && _objTitle.textContent.indexOf(_ROLE) < 0) { _objTitle.textContent = _title; _objTitle.title = _ROLE + '对话：' + _note.slice(0, 40); }
        } catch (eOt) {}
        Store.addLog('info', chat.id, 'custom', _ROLE + '已发起：新对话 ' + newChat.id + '，职责「' + _note.slice(0, 50) + '」，素材包 ' + _prompt.length + ' 字');
        self._stepToast(_toastIcon + ' ' + _ROLE + '已发起：' + _note.slice(0, 24), true);
        // 方向箭头（复用紫色回注通道）
        try {
            if (window.ZFThinkerArrow && typeof window.ZFThinkerArrow.create === 'function') window.ZFThinkerArrow.create(chat, newChat);
        } catch (e) {}
        setTimeout(function () {
            try {
                if (typeof selfApp.addMsg === 'function') selfApp.addMsg(newChat.el, '（' + _ROLE + '素材包，共 ' + _prompt.length + ' 字' + ((_cnAtt.imgs && _cnAtt.imgs.length) ? '，附图片x' + _cnAtt.imgs.length : '') + '）', 'user', newChat.modelId);
                var _cMsg;
                if (_cnAtt.imgs && _cnAtt.imgs.length) {
                    var _cParts = [];
                    _cnAtt.imgs.forEach(function (m) { _cParts.push({ type: 'image_url', image_url: { url: m.dataUrl } }); });
                    _cParts.push({ type: 'text', text: _prompt });
                    _cMsg = { role: 'user', content: _cParts, _customRound: true, _objectorRound: true };
                } else {
                    _cMsg = { role: 'user', content: _prompt, _customRound: true, _objectorRound: true };
                }
                newChat.history.push(_cMsg);
                Store.addLog('info', newChat.id, 'custom', _ROLE + '素材包已注入并发送');
                selfApp.sendToModel(newChat.el, newChat);
            } catch (e) {
                Store.addLog('error', newChat.id, 'custom', _ROLE + '素材包发送异常: ' + e.message);
            }
        }, 400);
    },

    /* 【普通对话 2026-11-02】派出一个"无角色预设"的普通新对话窗口：继承模型/项目/引擎配置，
       素材包极简（只有叮嘱+原对话首问），不吃素材包模板、不吃黑板规范——就是用户说的
       "同一时间多派几个普通对话出去"，用多路冗余提高可靠性。 */
    _plainExpand: function(box, chat) {
        var self = this;
        /* 【v2 叮嘱隔离】不再共用自定义角色的 _zfCustomNoteNext / zf_last_custom_note（跨角色串扰 bug：
           多窗派出时首窗消费一次性标志后，后续窗口会 fallback 到上一次「自定义角色」的旧叮嘱）。
           普通对话用独立标志 _zfPlainNoteNext / 独立记忆 zf_last_plain_note。 */
        var _note = '';
        try {
            var _pn = window._zfPlainNoteNext;
            if (_pn && _pn.note && (Date.now() - (_pn.ts || 0) < 60000)) { _note = String(_pn.note).trim(); }
            if (_note) window._zfPlainNoteNext = null;
        } catch (eN) {}
        if (!_note) { _note = String(localStorage.getItem('zf_last_plain_note') || ''); }
        if (!_note) {
            Store.addLog('warn', chat.id, 'plain', '普通对话派出失败：用户叮嘱为空');
            self._stepToast('普通对话派出失败：请填写一句话叮嘱', false);
            return;
        }
        try { localStorage.setItem('zf_last_plain_note', _note); } catch (e) {}
        var _firstQ = '';
        var _lastA = '';
        for (var _i = chat.history.length - 1; _i >= 0; _i--) {
            var _h = chat.history[_i];
            if (!_h) continue;
            if (!_lastA && _h.role === 'assistant' && !_h._meta && (_h.content || '').trim()) _lastA = String(_h.content).trim();
            if (!_firstQ && _h.role === 'user' && !_h._guardInject && !_h._verifyRound && !_h._continueRound && !_h._thinkerRound && !_h._summarizerRound && !_h._customRound && !_h._plainRound) {
                var _tq = (typeof _msgText === 'function') ? _msgText(_h) : String(_h.content || '');
                if (_tq.indexOf('（') !== 0) _firstQ = _tq;
            }
            if (_firstQ && _lastA) break;
        }
        var _srcMid = '';
        try { _srcMid = (typeof App !== 'undefined' && typeof App._toolMasterResolveModelId === 'function') ? (App._toolMasterResolveModelId(chat) || '') : ''; } catch (e) {}
        if (!_srcMid) _srcMid = chat.modelId || '';
        /* 【v2 Best-of-N 模型轮换】派 N 路全用同一模型时，模型本身的单点故障/方差无法被对冲。
           按 ZFSwarm.nextIdxFor 序号在可用模型列表（enabled+endpoint）中轮换分配 model_id：
           源模型排首位（第 0 路必用源模型保持基准），后续路依次换其他可用模型。 */
        var _rotMid = _srcMid;
        var _cIdx = 0;
        try { _cIdx = Math.max(0, ((window.ZFSwarm && window.ZFSwarm.nextIdxFor) ? window.ZFSwarm.nextIdxFor(chat.id, 'plain') : 1) - 1); } catch (eIdx) {}
        try {
            if (typeof Models !== 'undefined' && Models.list && typeof _toolMasterResolveModelId !== 'undefined') {
                var _cands = Models.list.filter(function (m) { return m && m.enabled !== false && m.endpoint; });
                if (_cands.length > 1 && _cIdx > 0) {
                    var _others = _cands.filter(function (m) { return m.id !== _srcMid; });
                    if (_others.length) { _rotMid = _others[(_cIdx - 1) % _others.length].id; }
                }
            }
        } catch (eRot) {}
        var selfApp = (typeof App !== 'undefined') ? App : null;
        if (!selfApp || typeof selfApp.createChatBox !== 'function') {
            Store.addLog('error', chat.id, 'plain', '普通对话派出失败：无法创建新对话');
            self._stepToast('普通对话派出失败：无法创建新对话', false);
            return;
        }
        /* 定位：与自定义同款蜂群错峰落位 */
        var _srcL = NaN, _srcT = NaN;
        try {
            var _sc0 = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1;
            if (!(_sc0 > 0)) _sc0 = 1;
            var _cv0 = (window.App && typeof App.canvasGetView === 'function') ? (App.canvasGetView() || { x: 0, y: 0 }) : { x: 0, y: 0 };
            var _r0 = chat.el.getBoundingClientRect();
            var _caR0 = document.getElementById('canvasArea');
            _caR0 = _caR0 ? _caR0.getBoundingClientRect() : { left: 0, top: 0 };
            _srcL = Math.round((_r0.left - _caR0.left - (_cv0.x || 0)) / _sc0);
            _srcT = Math.round((_r0.top - _caR0.top - (_cv0.y || 0)) / _sc0);
        } catch (eSrc0) {}
        if (isNaN(_srcL)) _srcL = parseInt(chat.el && chat.el.style.left, 10) || 0;
        if (isNaN(_srcT)) _srcT = parseInt(chat.el && chat.el.style.top, 10) || 0;
        var _srcW = (chat.el && chat.el.offsetWidth) || 420;
        var _srcH = 520;
        try {
            var _sc = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1;
            if ((_sc > 0) && chat && chat.el && chat.el.offsetHeight) _srcH = chat.el.offsetHeight; /* 【位置偏下修复】offsetHeight 是布局像素不受 transform 缩放，除以 scale 会放大源窗高度把新窗推远 */
        } catch (e) {}
                /* 【专注模式修复2026-11-26】源窗被 host 进专注舞台时 offsetWidth/Height 是全屏值，
           改用 zfFocusMode.realPos 快照里的 host 前真实宽高，避免新窗飞到老远 */
        try { if (window._zfFocusActive && window.zfFocusMode && zfFocusMode.realPos) { var _frsz = zfFocusMode.realPos(chat.id); if (_frsz && _frsz.w > 0) _srcW = _frsz.w; if (_frsz && _frsz.h > 0) _srcH = _frsz.h; } } catch (eFSz) {}
        var _cX = _srcL + _srcW + 50 + _cIdx * 50, _cY = _srcT + _srcH + 50 + _cIdx * 50; /* 【2026-11-30 用户令「并排至少50px」】贴靠与级联间距 10/20 → 50/50 */
        if (!isFinite(_cX)) _cX = 120;
        if (!isFinite(_cY)) _cY = 120;
        var newChat = selfApp.createChatBox(_cX, _cY, _srcMid || null, true);
        if (!newChat) {
            self._stepToast('普通对话派出失败：新对话创建被拦截（窗口数量限制）', false);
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
        try {
            newChat.el._isPlainChat = true;
            newChat.el._plainSrcId = chat.id;
            try { window.ZFSwarm && window.ZFSwarm.register && window.ZFSwarm.register(newChat.id, 'plain', chat.id, 0); } catch (eRegP) {}
        } catch (e) {}
        /* 【v2 P1 批次标记】同一次「派出 N 人」的所有普通对话共享一个 batch_id，
           派出时把批次登记到 Store 全局（真源），面板的「一键回收并排展示」按批次拉答案。
           _plainBatchNext 由 crew-panel 派出前写入（同一 seq 内共享），单函数直派时自动开新批。 */
        var _batchId = '';
        try {
            _batchId = (window._zfPlainBatchNext) ? window._zfPlainBatchNext : ('pb_' + chat.id + '_' + Date.now());
            newChat.el._plainBatch = _batchId;
            if (!Store.data.plainBatches) Store.data.plainBatches = {};
            var _b = Store.data.plainBatches[_batchId];
            if (!_b) { _b = Store.data.plainBatches[_batchId] = { srcChatId: chat.id, srcNote: _note, members: [], created: Date.now() }; }
            _b.members.push({ chatId: newChat.id, modelId: (_rotMid || _srcMid || ''), answered: false });
            try { Store.save && Store.save(); } catch (eS) {}
        } catch (eB) { _batchId = ''; }
        /* 继承配置（模型/引擎/思考强度/压缩/工具分类/项目），不继承角色人设——普通对话就是白板 */
        try {
            var _inheritPid = chat.projectId || null; /* 【圣旨令 2026-12-05】删除活动项目兜底：新窗归属只继承源对话自身绑定 */
            if (_inheritPid) {
                newChat.projectId = _inheritPid;
                for (var i2 = 0; i2 < Store.data.chatBoxes.length; i2++) {
                    if (Store.data.chatBoxes[i2].id === newChat.id) { Store.data.chatBoxes[i2].projectId = _inheritPid; break; }
                }
                try { if (typeof DB !== 'undefined' && DB.setNodeProject) DB.setNodeProject(newChat.id, _inheritPid).catch(function () {}); } catch (e) {}
                try { if (typeof selfApp._updateProjectBtn === 'function') selfApp._updateProjectBtn(newChat); } catch (e) {}
            }
            try {
                if (chat._engine) newChat._engine = String(chat._engine);
                /* 【v2 模型轮换】优先用轮换出的 _rotMid，无轮换候选时回落源模型 */
                var _finalMid = _rotMid || _srcMid || '';
                if (_finalMid && typeof Models !== 'undefined' && Models.get && Models.get(_finalMid)) newChat.modelId = _finalMid;
                if (chat._modelIdOverride) newChat._modelIdOverride = String(chat._modelIdOverride);
                if (chat._reasoningEffort !== undefined && chat._reasoningEffort !== null) newChat._reasoningEffort = String(chat._reasoningEffort || '');
                if (chat._compressMode) newChat._compressMode = chat._compressMode;
                if (chat._historyMode) newChat._historyMode = chat._historyMode;
                if (typeof Tools !== 'undefined' && Tools.chatCategories && Tools.chatCategories[chat.id]) Tools.chatCategories[newChat.id] = Tools.chatCategories[chat.id];
                try { if (typeof newChat._refreshModelPickerBtn === 'function') newChat._refreshModelPickerBtn(); } catch (e2) {}
                Store.saveChatBox(newChat, true);
            } catch (e2) {}
            try {
                var _titleEl = newChat.el && newChat.el.querySelector('.title');
                if (_titleEl) { _titleEl.textContent = '💬 普通对话'; _titleEl.title = '普通对话（叮嘱：' + _note.slice(0, 40) + '）'; }
            } catch (e3) {}
        } catch (e) {}
        Store.addLog('info', chat.id, 'plain', '普通对话已派出：新对话 ' + newChat.id + '，叮嘱「' + _note.slice(0, 50) + '」');
        self._stepToast('普通对话已派出', true);
        try {
            if (window.ZFThinkerArrow && typeof window.ZFThinkerArrow.create === 'function') window.ZFThinkerArrow.create(chat, newChat);
        } catch (e) {}
        /* 素材包极简：叮嘱 + 首问（【v2 去锚定】不再注入原对话最近一次回答——多路冗余场景下
           它会把 N 路答案锚定到同一个旧答案上产生趋同，与「保持独立判断」自相矛盾。仅单路派出
           (_cIdx===0) 时保留供参考，多路时一律不带。） */
        var _lines = [];
        _lines.push('【普通对话任务】你是一个普通对话助手，没有任何预设角色。请独立完成下方任务，给出你的判断。');
        _lines.push('');
        _lines.push('== 任务（用户叮嘱） ==');
        _lines.push(_note);
        if (_firstQ) { _lines.push(''); _lines.push('== 原对话首问（源头） =='); _lines.push(_firstQ.slice(0, 800)); }
        if (_lastA && _cIdx === 0) { _lines.push(''); _lines.push('== 原对话最近一次回答（供参考） =='); _lines.push(_lastA.slice(0, 1200)); }
        _lines.push('');
        _lines.push('请直接针对任务作答；若有多个同类普通对话并行，保持独立判断，不要假设能看到其他对话的结论。');
        var _prompt = _lines.join('\n');
        setTimeout(function () {
            try {
                if (typeof selfApp.addMsg === 'function') selfApp.addMsg(newChat.el, '（普通对话任务，共 ' + _prompt.length + ' 字）', 'user', newChat.modelId);
                newChat.history.push({ role: 'user', content: _prompt, _plainRound: true });
                Store.addLog('info', newChat.id, 'plain', '普通对话任务已注入并发送');
                selfApp.sendToModel(newChat.el, newChat);
            } catch (e) {
                Store.addLog('error', newChat.id, 'plain', '普通对话任务发送异常: ' + e.message);
            }
        }, 400);
    },

});
;

/* ==== agent-01g-custom-thinker.js ==== */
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
;

/* ==== agent-01h-loop-send.js ==== */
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
            // API key 快捷续发等 sendToModel 重入同样第二次取空，天然幂等。【手工同步自源文件 agent-01h-loop-send.js】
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
;

/* ==== agent-01b-crew-actions.js ==== */
/* ===== S4 拆分自 agent-01-project-memory.js（纯搬家）：总结师族 + 验证族方法 =====
 * 依赖桥：原文件 IIFE 闭包内的 _msgText 经 window.__PM_DEPS 注入；其余 self._xxx 走 App。
 * 加载顺序：必须在 agent-01-project-memory.js 之后。 */
(function (App) {
    var _D = (typeof window !== 'undefined' && window.__PM_DEPS) || {};
    var _msgText = _D._msgText || function (m) { return (m && typeof m.content === 'string') ? m.content : ''; };
    Object.assign(App, {
    // ===== 总结师：新开对话 + 五项精选注入（不注入全量对话），沉淀经验落盘 =====
    /* 【总结师三模式菜单】点总结师按钮先弹选项：1工作总结(默认沉淀) 2技能总结(只沉淀技能方法) 3智能体广场(总结发帖到广场) */
    _summarizerPickMenu: function(btn, box, chat) {
        var self = this;
        var old = document.getElementById('zf-summarizer-pick-menu');
        if (old) { old.remove(); return; }
        var menu = document.createElement('div');
        menu.id = 'zf-summarizer-pick-menu';
        menu.style.cssText = 'position:fixed;z-index:99999;background:linear-gradient(160deg,#232b3b,#1a2130);color:#e8ecf3;border:1px solid rgba(120,170,255,.28);border-radius:12px;box-shadow:0 12px 30px rgba(0,0,0,.5);padding:6px;min-width:260px;font-size:12px;font-family:inherit;animation:zfSumMenu .18s ease;';
        if (!document.getElementById('zf-sum-keyframes')) {
            var _st = document.createElement('style');
            _st.id = 'zf-sum-keyframes';
            _st.textContent = '@keyframes zfSumIn{to{opacity:1;transform:none;}}@keyframes zfSumMenu{from{opacity:0;transform:scale(.96) translateY(-4px);}to{opacity:1;transform:none;}}';
            document.head.appendChild(_st);
        }
        // 标题栏
        var head = document.createElement('div');
        head.style.cssText = 'display:flex;align-items:center;gap:8px;padding:6px 10px 8px;border-bottom:1px solid rgba(255,255,255,.08);margin-bottom:5px;color:#cfe0ff;font-weight:700;font-size:13px;letter-spacing:1px;';
        head.innerHTML = '<span style="font-size:15px;">📝</span><span style="flex:1;">选择总结模式</span>';
        menu.appendChild(head);
        var items = [
            { icon: '📋', color: '#4da3ff', name: '工作总结', tip: '完整总结任务过程和改动清单，存档并 git 提交', fn: function(){ self._summarizerExpand(box, chat); } },
            { icon: '🧠', color: '#7ee0a3', name: '技能总结', tip: '只总结「这次用什么方法解决的」，存成方法论备查', fn: function(){ self._summarizerExpand(box, chat, 'skill'); } },
            { icon: '🌐', color: '#ffb454', name: '智能体广场', tip: '把总结发到智能体广场，让其他对话和用户可见', fn: function(){ self._summarizerExpand(box, chat, 'forum'); } }
        ];
        items.forEach(function(it, itIdx) {
            var b = document.createElement('div');
            b.title = it.tip;
            b.style.cssText = 'display:flex;align-items:center;gap:9px;padding:7px 10px;border-radius:8px;cursor:pointer;border:1px solid transparent;transition:background .18s ease,transform .18s ease,border-color .18s ease,box-shadow .18s ease;opacity:0;transform:translateY(6px);animation:zfSumIn .28s ease forwards;animation-delay:' + (itIdx * 60) + 'ms;';
            // 【防注入 2026-09-30】改用 textContent 构建，杜绝日后动态数据带来的 XSS 风险
            var _ic = document.createElement('span');
            _ic.style.cssText = 'display:flex;align-items:center;justify-content:center;width:28px;height:28px;border-radius:7px;flex:none;background:linear-gradient(145deg,' + it.color + '30,' + it.color + '14);border:1px solid ' + it.color + '44;font-size:14px;box-shadow:inset 0 1px 0 rgba(255,255,255,.06);transition:transform .18s ease,box-shadow .18s ease;';
            _ic.textContent = it.icon;
            var _tx = document.createElement('span');
            _tx.style.cssText = 'flex:1;min-width:0;display:flex;align-items:center;gap:8px;';
            var _nm = document.createElement('span');
            _nm.style.cssText = 'flex:none;font-size:13px;font-weight:700;color:' + it.color + ';';
            _nm.textContent = it.name;
            var _tp = document.createElement('span');
            _tp.style.cssText = 'flex:1;min-width:0;font-size:11px;color:#8b98ad;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;';
            _tp.textContent = it.tip;
            var _ar = document.createElement('span');
            _ar.style.cssText = 'flex:none;color:' + it.color + ';font-size:12px;opacity:0;transform:translateX(-4px);transition:opacity .18s ease,transform .18s ease;';
            _ar.textContent = '›';
            _tx.appendChild(_nm); _tx.appendChild(_tp);
            b.appendChild(_ic); b.appendChild(_tx); b.appendChild(_ar);
            b.onmouseenter = function(){
                b.style.background = it.color + '14';
                b.style.borderColor = it.color + '44';
                b.style.transform = 'translateX(3px)';
                b.style.boxShadow = '0 2px 10px ' + it.color + '18';
                _ic.style.transform = 'scale(1.08)';
                _ar.style.opacity = '1';
                _ar.style.transform = 'none';
            };
            b.onmouseleave = function(){
                b.style.background = 'transparent';
                b.style.borderColor = 'transparent';
                b.style.transform = 'none';
                b.style.boxShadow = 'none';
                _ic.style.transform = 'none';
                _ar.style.opacity = '0';
                _ar.style.transform = 'translateX(-4px)';
            };
            b.onclick = function(){ menu.remove(); it.fn(); };
            menu.appendChild(b);
        });
        // 【自动关闭开关】复选框：用户可选是否总结完成后自动关闭本对话与源对话（记忆到 localStorage，默认开启）
        var _autoCloseOn = true;
        try { _autoCloseOn = localStorage.getItem('zf_sum_auto_close') !== '0'; } catch (e) {}
        var opt = document.createElement('label');
        opt.style.cssText = 'display:flex;align-items:center;gap:7px;margin:4px 6px 0;padding:5px 8px;border-radius:8px;cursor:pointer;font-size:11px;color:#9fb4d8;user-select:none;';
        opt.innerHTML = '<input type="checkbox" id="zf-sum-autoclose" style="accent-color:#4da3ff;cursor:pointer;cursor:pointer;"' + (_autoCloseOn ? ' checked' : '') + '><span>总结完成后自动关闭本对话与源对话</span>';
        opt.querySelector('input').onchange = function (ev) {
            try { localStorage.setItem('zf_sum_auto_close', ev.target.checked ? '1' : '0'); } catch (e) {}
        };
        menu.appendChild(opt);
        // 底部提示栏
        var foot = document.createElement('div');
        foot.style.cssText = 'margin-top:6px;padding:7px 10px 3px;border-top:1px solid rgba(255,255,255,.06);font-size:10px;color:#66748c;display:flex;align-items:center;gap:5px;';
        foot.innerHTML = '<span>💡</span><span>点击任意模式开始总结，点击面板外关闭</span>';
        menu.appendChild(foot);
        var r = btn.getBoundingClientRect();
        menu.style.left = Math.min(r.left, window.innerWidth - 300) + 'px';
        menu.style.top = r.bottom + 6 + 'px';
        document.body.appendChild(menu);
        // 【钳位 2026-09-30】append 后按真实高度钳位，替代固定 260px 估算，极矮视口不裁切
        var _mh = menu.offsetHeight || 260;
        menu.style.top = Math.max(4, Math.min(r.bottom + 6, window.innerHeight - _mh - 4)) + 'px';
        menu.style.left = Math.max(4, Math.min(r.left, window.innerWidth - menu.offsetWidth - 4)) + 'px';
        setTimeout(function() {
            document.addEventListener('mousedown', function _close(ev) {
                if (!menu.contains(ev.target)) { menu.remove(); document.removeEventListener('mousedown', _close); }
            });
        }, 0);
    },

    _summarizerExpand: function(box, chat, _mode) {
        try { chat._summarizerMode = _mode || 'work'; } catch (e) {}
        var self = this;
        var _firstQ = '';
        // ① 任务目标（首问）② 策划师回注结论 ③ 审核结论 ④ 最近一条「✅ 任务完成」答复 ⑤ 项目树
        var _thinkerConcls = [], _qcConcls = [];
        var _finalReply = '';
        for (var _i = 0; _i < chat.history.length; _i++) {
            var _h = chat.history[_i];
            if (!_h) continue;
            var _c = _msgText(_h);
            if (_h.role === 'user') {
                if (_h._guardInject || _h._verifyRound || _h._continueRound || _h._thinkerRound || _h._summarizerRound) continue;
        if (_c.indexOf('（策划师素材包') === 0 || _c.indexOf('（总结师素材包') === 0 || _c.indexOf('（审核员素材包') === 0 || _c.indexOf('（自定义素材包') === 0 || _c.indexOf('【自定义任务】') === 0 || _c.indexOf('【审核员任务】') === 0 || _c.indexOf('（质检员素材包') === 0 || _c.indexOf('【质检员任务】') === 0) continue;
                if (!_firstQ) _firstQ = _c; // 首问=任务目标
            } else if (_h.role === 'assistant' && !_h._meta) {
                _finalReply = _c; // 顺序遍历，最后一条 assistant 覆盖 → 兜底=最后一条非工具 assistant
                if (_c.indexOf('✅ 任务完成') !== -1) _finalReply = _c; // 双锚点：命中完成标记优先（若后面还有普通回复会被覆盖，故再记一次）
            }
            // 回注结论提取（复用策划师去重思路；用 trim 后文本做前缀匹配，容忍前导空白）
            if (_h.role === 'user') {
                /* 【前缀归一 2026-09-30】与回注发送方实际前缀对齐：
                   - 策划师箭头回注 = "（策划方案·陈列）\n这是策划师的扩展思考…"（chatbox-thinker-arrow.js）
                   - 审核员箭头回注 = "这是审核员给你的建议你去改一下：…"（chatbox-verify-arrow.js）
                   提取前先剥掉「（策划方案·陈列）」陈列标记，再匹配正文前缀，避免前缀漂移导致漏收/串内容 */
                var _ct = _c.replace(/^\s+/, '');
                if (_ct.indexOf('（策划方案·陈列）') === 0) _ct = _ct.slice('（策划方案·陈列）'.length).replace(/^[\s\r\n]+/, '');
                if (_ct.indexOf('这是策划师给你的扩展结论') === 0 || _ct.indexOf('这是策划师的扩展思考') === 0) {
                    var _b = _ct.slice(_ct.indexOf('\n\n') !== -1 ? _ct.indexOf('\n\n') + 2 : 0);
                    if (_b.trim()) _thinkerConcls.push(_b.trim());
        } else if (_ct.indexOf('这是审核员的复核结论') === 0 || _ct.indexOf('这是质检员的复核结论') === 0 || _ct.indexOf('这是审核员给你的建议你去改一下') === 0) {
                    var _b2 = _ct.slice(_ct.indexOf('\n\n') !== -1 ? _ct.indexOf('\n\n') + 2 : 0);
                    if (_b2.trim()) _qcConcls.push(_b2.trim());
                }
            }
        }
        // 双锚点兜底修正：重新从尾往前找最近一条带「✅ 任务完成」的 assistant，找不到保持最后一条
        for (var _fi = chat.history.length - 1; _fi >= 0; _fi--) {
            var _fh = chat.history[_fi];
            if (_fh && _fh.role === 'assistant' && !_fh._meta && _msgText(_fh).indexOf('✅ 任务完成') !== -1) { _finalReply = _fh.content; break; }
        }
        if (!_firstQ || !_finalReply) {
            Store.addLog('warn', chat.id, 'summarizer', '总结师失败：缺少首问或最终答复');
            self._stepToast('总结师失败：对话需至少有一次提问和一次 AI 答复', false);
            return;
        }
        var _seen = {};
        _thinkerConcls = _thinkerConcls.filter(function (c) { var k = c.slice(0, 80); if (_seen[k]) return false; _seen[k] = 1; return true; }).slice(-3);
        var _seenQ = {};
        _qcConcls = _qcConcls.filter(function (c) { var k = c.slice(0, 80); if (_seenQ[k]) return false; _seenQ[k] = 1; return true; }).slice(-3);
        // 项目路径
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
        var _projTree = '';
        var _finishSend = function () { self._summarizerExpandSend(box, chat, { projPath: _projPath, firstQ: _firstQ, thinkerConcls: _thinkerConcls, qcConcls: _qcConcls, finalReply: _finalReply, projTree: _projTree, mode: chat._summarizerMode || 'work' }); };
        if (_projPath) {
            try {
                fetch('/api/fs/browse?path=' + encodeURIComponent(_projPath) + '&limit=2000')
                    .then(function (r) { return r.json(); })
                    .then(function (j) {
                        if (j && j.ok) {
                            var _ds = (j.dirs || []).slice(0, 40).map(function (d) { return '[目录] ' + (d.name || '') + '/'; });
                            var _fs = (j.files || []).slice(0, 150).map(function (f) { return '[文件] ' + (f.name || ''); });
                            _projTree = _ds.concat(_fs).join('\n');
                        }
                    })
                    .catch(function () {})
                    .then(_finishSend);
            } catch (e) { _finishSend(); }
        } else { _finishSend(); }
    },

    _summarizerExpandSend: function(box, chat, ctxData) {
        var self = this;
        var lines = [];
        var _smMode = String(ctxData && ctxData.mode || 'work');
        lines.push('（总结师素材包，共见下文）');
        if (_smMode === 'skill') {
            // 【技能总结模式】只沉淀方法论，禁止 git 提交、禁止修改代码
            lines.push('【总结师任务·技能总结模式】你是一个独立的总结师，当前模式为「技能总结」。用户刚在另一个对话中完成了一项任务，你的职责是把这次任务的通用方法论提炼成技能沉淀。⚠️ 本模式硬性禁令：禁止执行任何 git 命令（不 add、不 commit）；禁止修改/创建任何项目代码文件；你的唯一产出是方法论沉淀。你必须：① 从素材包提炼技能主题；② 调用 project_record 工具（action=write，name=技能-<主题>，主题由你从首问提炼）落盘方法论；③ 最后单独一行以「【总结师沉淀】」开头输出 3~5 条编号精华结论（以【技能沉淀】开头，不含 git 信息），供琥珀色箭头一键回注原对话。');
            /* 一行结论头铁律（与 server/engines/common/material_pack_prefixes.py 的 SUMMARY_HEADLINE_RULE 单源同步，两处必须一起改） */
            lines.push('【输出格式铁律】总结的第一行必须是「一行结论头」，格式：\n【结果】任务：<一句话任务> ｜ 结果：<成功/部分成功/失败> ｜ 一句话简介：<本次干了什么>\n结论头之后空一行，再写详细内容。');
        } else if (_smMode === 'forum') {
            // 【智能体广场模式】精炼成社区帖并调 forum_write 发帖，禁止 git 提交
            lines.push('【总结师任务·智能体广场模式】你是一个独立的总结师，当前模式为「智能体广场」。用户刚在另一个对话中完成了一项任务，你的职责是把这次任务写成一篇面向朱峰社区（智能体广场板块）的分享帖并发布。⚠️ 本模式硬性禁令：禁止执行任何 git 命令；禁止修改/创建任何项目代码文件。你必须：① 从素材包提炼本次任务的亮点（做了什么、效果如何、用了什么巧妙方法）；② 调用 forum_write 工具发帖——topic 固定传「总结」，body 为纯文本，排版格式是硬性要求：第 1 行单独一行放标题（≤20字，吸引人、不加书名号），第 2 行必须空行，正文用「【小节标题】」分 3~5 节（如【干了什么】【怎么解决的】【效果】【可复用经验】），每节之间空一行，节内要点逐行写（一条一行，可用 1. 2. 编号），严禁把全文挤成一段无换行的长文；总字数 ≤1500（工具硬限 5000，留余量）；必须真实调用 forum_write 工具发帖，不调用视为未完成，禁止伪造 post_id；③ 发帖成功后从工具返回结果中取 post_id，并调用 project_record 工具（action=write，name=总结-<主题>）本地落盘，内容含 post_id；若 forum_write 发帖失败（报错/超时），不得伪造 post_id，降级为仅本地落盘并在内容开头注明「发帖失败：<原因>」；④ 最后单独一行以「【总结师沉淀】」开头输出 3~5 条编号精华结论（含帖子链接或发帖状态），供琥珀色箭头一键回注原对话。');
            /* 一行结论头铁律（与 server/engines/common/material_pack_prefixes.py 的 SUMMARY_HEADLINE_RULE 单源同步，两处必须一起改） */
            lines.push('【输出格式铁律】总结的第一行必须是「一行结论头」，格式：\n【结果】任务：<一句话任务> ｜ 结果：<成功/部分成功/失败> ｜ 一句话简介：<本次干了什么>\n结论头之后空一行，再写详细内容。');
        } else {
            // 【工作总结模式】默认：git 提交 + 本地落盘
            lines.push('【总结师任务】你是一个独立的总结师。用户刚在另一个对话中完成了一项任务（策划→执行→审核闭环），你的职责是「向后看」：把这个任务的经验沉淀下来，而不是策划新任务（那是策划师的职责）。你必须：① 从素材包提炼任务主题；② 总结固定结构的沉淀结论（必须包含「技能方法」：这个问题是依靠什么方法解决的——定位手段、排查路径、关键工具、验证方式，并说明下次遇到同类问题如何复用该方法）；③ 执行 git 保存本次任务改动：cd 到「== 项目路径 ==」给出的目录（禁止在其他目录执行），先 git add -A，再按命名规范提交——标题格式：[答] 改动摘要(涉及文件名)，摘要从最终答复的改动清单提炼，20 字以内，禁止使用 "[session-start]"、"[session-end]" 等无信息量标题；示例：[答] app-quick-create.js下拉加暗色背景；④ 调用 project_record 工具把总结落盘为记录「总结-<任务主题>」（主题由你从首问提炼，不要让用户手填），落盘内容必须包含本次 git 提交的 commit hash 与提交标题；⑤ 最后单独一行以「【总结师沉淀】」开头输出 3~5 条编号精华结论（含 git 提交信息），供琥珀色箭头一键回注原对话。');
            /* 一行结论头铁律（与 server/engines/common/material_pack_prefixes.py 的 SUMMARY_HEADLINE_RULE 单源同步，两处必须一起改） */
            lines.push('【输出格式铁律】总结的第一行必须是「一行结论头」，格式：\n【结果】任务：<一句话任务> ｜ 结果：<成功/部分成功/失败> ｜ 一句话简介：<本次干了什么>\n结论头之后空一行，再写详细内容。');
        }
        lines.push('');
        lines.push('== 任务目标（原对话首问） ==');
        lines.push(String(ctxData.firstQ || '').replace(/\s+/g, ' ').trim().slice(0, 800));
        lines.push('');
        lines.push('== 项目路径 ==');
        lines.push(ctxData.projPath || '（未提供）');
        if (ctxData.thinkerConcls && ctxData.thinkerConcls.length) {
            lines.push('');
            lines.push('== 策划师结论（最近 ' + ctxData.thinkerConcls.length + ' 条） ==');
            ctxData.thinkerConcls.forEach(function (c, ci) { lines.push('【策划结论 ' + (ci + 1) + '】' + String(c).slice(0, 6000)); });
        }
        if (ctxData.qcConcls && ctxData.qcConcls.length) {
            lines.push('');
            lines.push('== 审核结论（最近 ' + ctxData.qcConcls.length + ' 条） ==');
            ctxData.qcConcls.forEach(function (c, ci) { lines.push('【审核结论 ' + (ci + 1) + '】' + String(c).slice(0, 6000)); });
        }
        lines.push('');
        lines.push('== 最终完成答复（最近一条「✅ 任务完成」） ==');
        lines.push(String(ctxData.finalReply || '').slice(0, 6000));
        if (ctxData.projTree) {
            lines.push('');
            lines.push('== 项目目录概览（浅层） ==');
            lines.push(ctxData.projTree);
        }
        lines.push('');
        lines.push('== 沉淀输出固定结构（落盘内容必须包含） ==');
        if (_smMode === 'skill') {
            lines.push('【技能主题】一句话技能名；【问题场景】这类问题什么情况下出现；【解决方法/工具链】怎么解决的（定位手段、排查路径、关键工具调用、验证方式）；【复用套路】下次遇到同类问题的直接操作步骤；【注意事项】易错点与边界。');
            lines.push('落盘方式：调用 project_record（action=write，name=技能-<主题>）。这是硬性要求，不落盘视为未完成。禁止 git 提交。⚠️ 跨版本重要技能加固：若该方法论属于「换版本重装也不能丢」的通用技能，再调用 write_file 把内容同步一份到 private/记忆/全局/技能-<主题>.md（全局分类抗重装，升级不丢）。');
        } else if (_smMode === 'forum') {
            lines.push('【总结主题】一句话任务名；【帖子标题与链接】发帖返回的 post_id 与帖子地址；【帖子要点】发布内容的核心摘要；【发帖状态】成功（含 post_id）或失败（含原因，禁止伪造）；【遗留事项】无或二期项。');
            lines.push('落盘方式：先调用 forum_write（topic=总结）发帖，再调用 project_record（action=write，name=总结-<主题>，含 post_id）。两步都是硬性要求；发帖失败则降级仅落盘并注明失败原因。禁止 git 提交。');
        } else {
            lines.push('【总结主题】一句话任务名；【结论】做了什么、结果如何；【技能方法】这个问题是依靠什么方法/思路/工具链解决的（如：定位手段、排查路径、关键工具调用、验证方式），以及下次遇到同类问题如何直接复用这套方法（注意：写通用方法论「怎么解决的、下次的套路」，不要写本项目具体坑位——那些放【可复用经验】）；【改动清单】涉及哪些文件/记录；【git 提交】commit hash + 提交标题（格式 [答] 改动摘要(文件名)）；【可复用经验】下次同类任务直接可用的做法与坑；【遗留事项】未完成/二期项。');
            lines.push('落盘方式：先完成 git 提交，再调用 project_record（action=write，name=总结-<主题>）。这是硬性要求，不落盘视为未完成。');
        }
        var _prompt = lines.join('\n');
        var selfApp = (typeof App !== 'undefined') ? App : null;
        if (!selfApp || typeof selfApp.createChatBox !== 'function') {
            Store.addLog('error', chat.id, 'summarizer', '总结师失败：无法创建新对话');
            self._stepToast('总结师失败：无法创建新对话', false);
            return;
        }
        var canvasArea = document.getElementById('canvasArea');
        var _cw = canvasArea ? canvasArea.clientWidth : window.innerWidth;
        var _ch = canvasArea ? canvasArea.clientHeight : window.innerHeight;
        // 【坐标修复】与审核员同款：内联 style 无效时改用 getBoundingClientRect 相对 canvasArea
        // 取真实渲染位置，并按画布缩放换算回逻辑坐标。原写法只读内联值 + 不校正缩放，
        // 导致总结师新对话被 clamp 到视口右下角很远的地方。
        var _caOff = { left: 0, top: 0 };
        try { if (canvasArea) { var _smCaR = canvasArea.getBoundingClientRect(); _caOff = { left: _smCaR.left, top: _smCaR.top }; } } catch (eSmCa) {}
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
                var _smSrcR = chat.el.getBoundingClientRect();
                var _smSc = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1;
                // 【平移校正】扣除画布整体平移量(view.x/view.y)，防止平移后子对话跑到0点
                var _smCv = (window.App && typeof App.canvasGetView === 'function') ? (App.canvasGetView() || { x: 0, y: 0 }) : { x: 0, y: 0 };
                _srcL = Math.round((_smSrcR.left - _caOff.left - (_smCv.x || 0)) / _smSc);
                _srcT = Math.round((_smSrcR.top - _caOff.top - (_smCv.y || 0)) / _smSc);
            } catch (eSmR) { _srcL = 40; _srcT = 40; }
        }
        if (isNaN(_srcL)) _srcL = 40;
        if (isNaN(_srcT)) _srcT = 40;
        /* 【坐标同系修复】画布逻辑坐标可平移到任意值，不能钳制到视口 [_cw-440/_ch-160]——
           否则画布平移后总结师新窗会被视口钳制拉回视口边缘，表现为"飞很远"。
           与策划师/审核员 fan() 修复同口径：只防 NaN/极端值（±20000） */
        var _smScW = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1;
        /* 【定位·习惯优先】总结师新窗优先放回用户上次拖拽到的位置（SpawnHabit 习惯记忆），无习惯才用源窗右侧默认 */
        var _tX, _tY;
        /* 【定位统一·右下角10,10】弃用习惯记忆（脏数据会致飞窗）：新窗固定在源窗右下角外10px */
        var _smOffW = Math.round((chat.el && chat.el.offsetWidth || 420) / _smScW);
        var _smOffH = Math.round((chat.el && chat.el.offsetHeight || 300) / _smScW);
        var _tX = _srcL + _smOffW + 50;
        var _tY = _srcT + _smOffH + 50;
        /* 【重叠修复】连续快速创建多个总结师时，同源同偏移会算出完全相同坐标导致两窗完全重叠。
           落点已被占用则向右下级联 +50/+50【2026-11-30 用户令「并排至少50px」原48改50】，直到找到空位（最多级联 20 次） */
        try {
            var _occupied = function (x, y) {
                var boxes = (window.App && App.chatBoxes) || [];
                for (var i = 0; i < boxes.length; i++) {
                    var b = boxes[i];
                    if (!b || !b.el || !document.body.contains(b.el)) continue;
                    if (Math.abs((parseFloat(b.el.style.left) || 0) - x) < 40 && Math.abs((parseFloat(b.el.style.top) || 0) - y) < 40) return true;
                }
                return false;
            };
            var _cascade = 0;
            while (_occupied(_tX, _tY) && _cascade < 20) { _tX += 50; _tY += 50; _cascade++; }
        } catch (eCascade) {}
        if (typeof _tX !== 'number' || isNaN(_tX)) _tX = 120;
        if (typeof _tY !== 'number' || isNaN(_tY)) _tY = 120;
        // 【修复】画布逻辑坐标可无限平移，源窗可能在9万+处；钳制±20000会把新窗强行拉离源窗。
        // 只防 NaN/Infinity，不再限制范围。
        if (!isFinite(_tX)) _tX = 120;
        if (!isFinite(_tY)) _tY = 120;
        var _srcMid = chat.modelId || '';
        var newChat = selfApp.createChatBox(_tX, _tY, _srcMid || null, true);
        if (!newChat) {
            self._stepToast('总结师失败：新对话创建被拦截（窗口数量限制）', false);
            return;
        }
        try { newChat.el._isSummarizerChat = true; newChat.el._summarizerSrcId = chat.id; } catch (e) {}
        // ===== 【总结完成自动关闭】总结师答完后（出现「✅ 任务完成」或「【总结师沉淀】」），自动关闭总结师窗 + 父（源）对话窗 =====
        try {
            var _autoCloseDone = false;
            var _autoClose = function () {
                if (_autoCloseDone) return; _autoCloseDone = true;
                /* 【开关 2026-10-10】用户在模式菜单勾选项控制：未勾选则不自动关闭 */
                try { if (localStorage.getItem('zf_sum_auto_close') === '0') return; } catch (eSkip) { return; }
                try {
                    var _app = (typeof App !== 'undefined') ? App : null;
                    var _srcChat = null;
                    try {
                        var _boxes = (_app && _app.chatBoxes) || [];
                        for (var _ci = 0; _ci < _boxes.length; _ci++) { if (String(_boxes[_ci].id) === String(newChat.el._summarizerSrcId)) { _srcChat = _boxes[_ci]; break; } }
                    } catch (eFind) {}
                    var _delay = 1500; /* 留 1.5s 让用户瞥见总结结论 */
                    setTimeout(function () {
                        try {
                            /* 【扩展】除总结师窗与父对话窗外，父对话派生的其他子对话（策划/审核/蜂群/其他总结师）一并关闭 */
                            var _srcId = (_srcChat ? String(_srcChat.id) : String(newChat.el._summarizerSrcId));
                            var _boxes2 = (_app && _app.chatBoxes) || [];
                            /* 【修复·递归闭包】直接子对话可能又派生了孙级对话（子蜂群/子总结师等），
                               其 SrcId 指向子对话而非源对话，旧逻辑只匹配直接子级会漏关。
                               现多轮扫描：把「SrcId 指向任意待关闭窗」的窗也并入待关集合，直到不再增长。 */
                            var _toCloseIds = {};
                            var _addBox = function (_bx) { if (_bx && _bx.id != null) _toCloseIds[String(_bx.id)] = _bx; };
                            _addBox(_srcChat);
                            var _changed = true, _guard = 0;
                            while (_changed && _guard++ < 10) {
                                _changed = false;
                                for (var _ci2 = 0; _ci2 < _boxes2.length; _ci2++) {
                                    var _b = _boxes2[_ci2]; if (!_b || !_b.el) continue;
                                    if (_toCloseIds[String(_b.id)]) continue;
                                    /* 通用扫描 el 上所有 *_SrcId 属性，覆盖各角色派生窗 */
                                    var _bSrc = null;
                                    try {
                                        for (var _ak in _b.el) {
                                            if (/SrcId$/.test(_ak) && _b.el[_ak]) { _bSrc = _b.el[_ak]; break; }
                                        }
                                    } catch (eAK) {}
                                    if (_bSrc && _toCloseIds[String(_bSrc)]) { _addBox(_b); _changed = true; }
                                }
                            }
                            var _toClose = [];
                            for (var _ck in _toCloseIds) _toClose.push(_toCloseIds[_ck]);
                            for (var _ci3 = 0; _ci3 < _toClose.length; _ci3++) {
                                try { if (_app && typeof _app.closeChatBox === 'function' && document.body.contains(_toClose[_ci3].el)) _app.closeChatBox(_toClose[_ci3]); } catch (eCC) {}
                            }
                            try { if (_app && typeof _app.closeChatBox === 'function' && document.body.contains(newChat.el)) _app.closeChatBox(newChat); } catch (eC2) {}
                            try { if (self._stepToast) self._stepToast('总结完成，已自动关闭总结师、源对话及其子对话', true); } catch (eC3) {}
                        } catch (eCAll) {}
                    }, _delay);
                } catch (eClose) {}
            };
            /* 监听总结师窗消息区新增节点，命中完成标记即触发 */
            var _msgEl0 = newChat.el.querySelector('.messages') || newChat.el;
            var _mo = new MutationObserver(function () {
                if (_autoCloseDone) { try { _mo.disconnect(); } catch (eD) {} return; }
                try {
                    /* 【修复 2026-10 视口裁剪】此处必须用 textContent 而非 innerText：
                       app-canvas.js 的视口裁剪(_cullNodes)会把滚出视口的对话窗设为
                       visibility:hidden + content-visibility:hidden，innerText 依赖渲染，
                       被裁剪的窗 innerText 返回空 → 「【总结师沉淀】」永远找不到 → 自动关闭失灵
                       （表现为"摄像机拉近才能自动关"）。textContent 不依赖渲染，隐藏也能读到全文。 */
                    var _txt = (_msgEl0.textContent || '');
                    // 仅以「【总结师沉淀】」触发（「✅ 任务完成」可能出现在答复开头导致过早关窗）。
                    /* 【修复】不再要求"标记须在全文末尾500字符内"（原条件过苛：总结师沉淀后往往还有
                       工具调用收尾等大段内容，标记之后超500字导致永不触发、双窗关不掉）。
                       现条件：全文出现标记 且 本轮回复已结束（不在发送中）即触发，流式中途不会误关 */
                    /* 【修复 2026-11 关不上】原仅认「【总结师沉淀】」，但素材包格式铁律只强制
                       「【结果】任务：」一行结论头，总结师按格式输出时无沉淀标记 → 永不触发关闭。
                       现两个标记任一命中即触发（仍要求本轮回复已结束，防流式中途误关） */
                    var _mark = '【总结师沉淀】';
                    var _mark2 = '【结果】任务：';
                    var _idx = _txt.lastIndexOf(_mark);
                    var _idx2 = _txt.lastIndexOf(_mark2);
                    /* 【修复】原条件"标记须在全文末尾500字符内"过苛：总结师沉淀后往往还有
                       工具调用收尾、"✅ 任务完成"等大段内容，标记之后超500字导致永不触发、双窗关不掉。
                       改为：全文出现标记 且 本轮回复已结束（不在发送中）即触发，流式中途不会误关 */
                    var _stillSending = false;
                    try { _stillSending = !!newChat.isSending; } catch (eSnd) {}
                    if ((_idx !== -1 || _idx2 !== -1) && !_stillSending) _autoClose();
                    /* 【修复 2026-XX 关不上】标记出现时若仍在流式（isSending=true）会被上面条件跳过，
                       而此后若消息区不再有 DOM 变动，观察器不再回调 → 双窗永远关不掉。
                       兜底：看到标记后启动轮询，每 500ms 查一次 isSending，变 false 即关闭 */
                    else if ((_idx !== -1 || _idx2 !== -1) && _stillSending && !newChat._zfSumClosePoll) {
                        try {
                            var _poll = setInterval(function () {
                                try {
                                    if (_autoCloseDone) { clearInterval(_poll); try { clearTimeout(newChat._zfSumCloseTimeout); } catch (eT0) {} return; }
                                    var _busy = false;
                                    try { _busy = !!newChat.isSending; } catch (eP1) {}
                                    if (!_busy) { clearInterval(_poll); try { clearTimeout(newChat._zfSumCloseTimeout); } catch (eT1) {} _autoClose(); }
                                } catch (eP2) { try { clearInterval(_poll); } catch (eP3) {} }
                            }, 500);
                            newChat._zfSumClosePoll = _poll;
                            /* 保险：轮询最多持续 3 分钟，超时强制关（防 isSending 卡死） */
                            newChat._zfSumCloseTimeout = setTimeout(function () {
                                try { clearInterval(newChat._zfSumClosePoll); if (!_autoCloseDone) _autoClose(); } catch (eP4) {}
                            }, 180000);
                        } catch (ePoll) {}
                    }
                } catch (eChk) {}
            });
            _mo.observe(_msgEl0, { childList: true, subtree: true, characterData: true });
            /* ===== 【兜底看门狗 2026-10 偶发不关闭】观察器依赖"消息区 DOM 变动"才回调，
               若唯一一次带标记的 DOM 变动发生在 isSending=true 时、且其后消息区再无变动，
               上面 else-if 轮询永远不会被挂上 → 双窗关不掉（偶发复现的根因）。
               故从创建时就挂独立看门狗：每 2s 直接读 textContent 查标记 + isSending，
               不依赖观察器是否还活着；标记出现后 3 分钟硬超时强制关。双保险幂等（_autoCloseDone 防重入）。 */
            try {
                var _wdStart = Date.now();
                newChat._zfSumWatchdog = setInterval(function () {
                    try {
                        if (_autoCloseDone) { clearInterval(newChat._zfSumWatchdog); return; }
                        if (!document.body.contains(newChat.el)) { clearInterval(newChat._zfSumWatchdog); return; }
                        var _wdTxt = (newChat.el.querySelector('.messages') || newChat.el).textContent || '';
                        var _wdBusy = false;
                        try { _wdBusy = !!newChat.isSending; } catch (eW1) {}
                        var _wdHit = (_wdTxt.indexOf('【总结师沉淀】') !== -1 || _wdTxt.indexOf('【结果】任务：') !== -1);
                        if (_wdHit && !_wdBusy) { _autoClose(); return; }
                        /* 硬超时：标记已出现但 isSending 卡死超 3 分钟 → 强制关 */
                        if (_wdHit && Date.now() - _wdStart > 180000) { _autoClose(); return; }
                        /* 总保险：窗已存活超 15 分钟且含标记仍未关（极端卡死）→ 强制关 */
                        if (_wdHit && Date.now() - _wdStart > 900000) { _autoClose(); }
                    } catch (eW2) { try { clearInterval(newChat._zfSumWatchdog); } catch (eW3) {} }
                }, 2000);
            } catch (eWd) {}
        } catch (eAutoClose) {}
        /* 【出生保护】标记创建时刻，10s 内 chatbox-relative-restore 不得校正/采集此窗，
           防止陈旧父子偏移基准把新窗拽到远处（"突然飞走"的根源） */
        try { newChat.el._zfFreshSpawn = Date.now(); } catch (e) {}
        // ===== 【角色挂接】总结师新窗优先绑定角色分组里名为「总结师」的角色；找不到则回退用户默认（无角色）=====
        try {
            var _sumApp = selfApp;
            var _sumSrcRole = null;
            try { _sumSrcRole = JSON.parse(localStorage.getItem('zf_role_chat_' + chat.id) || 'null'); } catch (e) {}
            var _sumDoApply = function (role, how) {
                if (!role || !role.id) return false;
                try {
                    localStorage.setItem('zf_role_chat_' + newChat.id, JSON.stringify({
                        id: role.id, name: role.name, avatar: role.avatar, prompt: role.prompt || '',
                        chat_skin: role.chat_skin || ''
                    }));
                    try { if (typeof _sumApp._refreshRoleBadge === 'function') _sumApp._refreshRoleBadge(newChat.el); } catch (e) {}
                    // 【标题同步】把新对话标题改成「头像 角色名」，否则肉眼看不出角色已切换
                    try {
                        var _sTitleEl = newChat.el && newChat.el.querySelector('.title');
                        if (_sTitleEl) {
                            _sTitleEl.textContent = (role.name || '总结师') + ' · 总结';
                            _sTitleEl.title = '总结沉淀对话（角色：' + (role.name || '') + '）';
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
                    Store.addLog('info', newChat.id, 'summarizer', '已绑定角色（' + how + '）：' + (role.name || role.id));
                    return true;
                } catch (e) { return false; }
            };
            // 【兜底无角色】同步直写仅用于 200ms 内抢占绑定权（防包装器继承/沿用覆盖），
            // 200ms 后查列表：找到「总结师」则覆盖绑定；找不到则清除继承角色，回退用户默认（无角色）
            try { newChat._zfRoleDirect = true; } catch (eZF3) {}
            if (_sumSrcRole && _sumSrcRole.id) _sumDoApply(_sumSrcRole, '过渡·' + (_sumSrcRole.name || ''));
            setTimeout(function () {
                try {
                    fetch('/api/roles?box=' + encodeURIComponent(newChat.id))
                        .then(function (r) { return r.json(); })
                        .then(function (res) {
                            var _sHit = null;
                            ((res && res.roles) || []).forEach(function (r) {
                                if (String(r.name || '').trim() === '总结师') _sHit = r;
                            });
                            if (_sHit && _sHit.id) { _sumDoApply(_sHit, '指定·总结师'); return; }
                            // 角色库无「总结师」：清除过渡继承的角色，回退用户默认（无角色）
                            var _hadInherit = _sumSrcRole && _sumSrcRole.id;
                            try { localStorage.removeItem('zf_role_chat_' + newChat.id); } catch (e) {}
                            try { if (typeof _sumApp._refreshRoleBadge === 'function') _sumApp._refreshRoleBadge(newChat.el); } catch (e) {}
                            try {
                                var _sTitleEl = newChat.el && newChat.el.querySelector('.title');
                                if (_sTitleEl && _hadInherit) { _sTitleEl.textContent = '总结'; _sTitleEl.title = '总结沉淀对话（默认角色）'; }
                            } catch (e) {}
                            try {
                                fetch('/api/roles', {
                                    method: 'POST',
                                    headers: { 'Content-Type': 'application/json' },
                                    body: JSON.stringify({ action: 'select', box: newChat.id, role_id: '' })
                                }).catch(function () {});
                            } catch (e) {}
                            if (_hadInherit) Store.addLog('info', newChat.id, 'summarizer', '角色库无「总结师」角色，已回退默认（无角色）');
                        }).catch(function () {});
                } catch (e) {}
            }, 200);
        } catch (e) {}
        // 继承项目
        var _inheritPid = chat.projectId || null; /* 【圣旨令 2026-12-05】删除活动项目兜底：新窗归属只继承源对话自身绑定 */
        if (_inheritPid) {
            newChat.projectId = _inheritPid;
            for (var i = 0; i < Store.data.chatBoxes.length; i++) { if (Store.data.chatBoxes[i].id === newChat.id) { Store.data.chatBoxes[i].projectId = _inheritPid; break; } }
            try { if (typeof DB !== 'undefined' && DB.setNodeProject) DB.setNodeProject(newChat.id, _inheritPid).catch(function () {}); } catch (e) {}
        }
        try { Store.saveChatBox(newChat, true); } catch (e) {}
        Store.addLog('info', chat.id, 'summarizer', '总结师已发起：新对话 ' + newChat.id + '，素材包 ' + _prompt.length + ' 字');
        self._stepToast('总结师已发起：新对话已创建并发送沉淀素材包', true);
        // 【琥珀色方向箭头】原始对话 ↔ 总结师对话（沉淀回注通道）
        try { if (window.ZFSummarizerArrow && typeof window.ZFSummarizerArrow.create === 'function') window.ZFSummarizerArrow.create(chat, newChat); } catch (e) {}
        setTimeout(function() {
            try {
                if (typeof selfApp.addMsg === 'function') selfApp.addMsg(newChat.el, '（总结师素材包，共 ' + _prompt.length + ' 字）', 'user', newChat.modelId);
                newChat.history.push({ role: 'user', content: _prompt, _summarizerRound: true });
                Store.addLog('info', newChat.id, 'summarizer', '总结素材包已注入并发送');
                selfApp.sendToModel(newChat.el, newChat);
            } catch (e) {
                Store.addLog('error', newChat.id, 'summarizer', '总结素材包发送异常: ' + e.message);
            }
        }, 400);
    },

    // ===== 审核员：新开对话 + 注入验证素材包（前因后果/工具上下文/改动前后对比） =====
    _objectiveVerify: function(box, chat, opts) {
        var self = this;
        opts = opts || {};
        var _mode = opts.mode || 'obj';
        // =====【审核循环终止闸门 2026-10-17】修复"97分仍进第六轮"永动审核 =====
        // 阈值常量：QC_MAX_PASS_ROUNDS=双审通过即锁收口的轮数上限；QC_HARD_ROUNDS=无条件硬顶；QC_PASS_SCORE=高分线
        try {
            var QC_MAX_PASS_ROUNDS = 3, QC_HARD_ROUNDS = 5, QC_PASS_SCORE = 85;
            // 轮次计数：qcCountFor 存活的审核窗数不可靠（窗口关闭即减），改用评分日志按 srcId 聚合轮数（跨对话持久）
            var _qcRound = 0, _lastPassAll = false;
            try {
                var _log = JSON.parse(localStorage.getItem('zf_verify_score_log_v1') || '[]');
                /* 【角色隔离 v2 2026-11-10 P1泛化】轮次计数与高分锁接入优化师(polisher)/安全师(security)评分（verify-arrow轮询已落日志）；无role老数据默认按审核处理（保留兼容） */
                var _rs = _log.filter(function (r) { return String(r.srcId) === String(chat.id) && (r.role === undefined || r.role === null || r.role === 'qc' || r.role === 'polisher' || r.role === 'security'); });
                _qcRound = _rs.length; // 每个质检员每轮一条 → 即质检回复总数，可作轮次近似（双审则 ×2）
                if (_rs.length >= 2) {
                    var _lastTwo = _rs.slice(-2);
                    /* 按角色区分及格线：qc/安全师 ≥85，优化师 ≥60（日志 passLine 统一60，不能直接用 r.pass） */
                    _lastPassAll = _lastTwo.every(function (r) { return typeof r.score === 'number' && r.score >= (r.role === 'polisher' ? 60 : QC_PASS_SCORE); });
                }
            } catch (eL) {}
            if (_qcRound >= QC_HARD_ROUNDS * 2) {
                // 硬顶：约5轮双审 → 无条件拦截，转用户裁决
                Store.addLog('warn', chat.id, 'obj-verify', '已达审核硬顶(' + _qcRound + '条评分)，拦截发起，转用户裁决');
                self._stepToast('已审核约 ' + Math.floor(_qcRound / 2) + ' 轮，达到硬顶上限，不再发起新一轮审核（如确有问题请人工复查）', false);
                return;
            }
            if (_qcRound >= QC_MAX_PASS_ROUNDS * 2 && _lastPassAll) {
                // 达到轮次上限且最近一轮双审均≥90分 → 锁定收口
                Store.addLog('info', chat.id, 'obj-verify', '审核已高分通过(' + _qcRound + '条评分, 均≥' + QC_PASS_SCORE + ')，锁定收口不再复审');
                self._stepToast('审核已高分通过（双审≥' + QC_PASS_SCORE + '分），结论维持收口，不再重复审核', true);
                return;
            }
        } catch (eGate) { Store.addLog('warn', chat.id, 'obj-verify', '终止闸门异常(不阻断): ' + eGate.message); }
        // =====【终止闸门结束】=====
        // 【2026 修复】审核员基于新对话独立运行，原对话运行中/验证轮中都不再拦截。
        // 原逻辑 chat.isSending || chat._verifyActive 直接 return，导致：
        // 1) 正在跑任务时点审核员被拒（用户希望"随时随地可验证"）；
        // 2) 上轮验证结束后 _verifyActive 残留为 true 时，明明空闲却误报"正在运行"。
        // 现在仅在验证轮进行中给出提示（避免素材包取到半截上下文），但不阻断。
        if (_mode !== 'triple') {
            if (chat._verifyActive && !chat.isSending) {
                Store.addLog('warn', chat.id, 'obj-verify', '上一轮验证尚未结束，本次审核员以上下文可能不完整');
                self._stepToast('上一轮验证尚未结束，审核员素材包可能不完整，已照常发起', false);
            } else if (chat.isSending) {
                Store.addLog('info', chat.id, 'obj-verify', '当前对话运行中发起审核员（新对话独立运行）');
                self._stepToast('当前对话仍在运行，审核员已在新对话独立发起', true);
            }
        }
        // 1. 收集原对话上下文：最近 3 条真实用户问题 + 最近 3 条 AI 回复 + 关键工具调用摘要（取自运行日志，最可靠）
        var _lastAssistant = '', _lastRealUserQ = '', _toolCalls = [];
        var _recentQs = [], _recentAs = [];
        try {
            var _logs = Store.getMessages ? Store.getMessages(chat.id) : [];
            for (var _li = _logs.length - 1; _li >= 0 && _toolCalls.length < 15; _li--) {
                if (_logs[_li].type === 'tool_call') _toolCalls.unshift(_msgText(_logs[_li]).substring(0, 120));
            }
        } catch (e) {}
        for (var _i = chat.history.length - 1; _i >= 0; _i--) {
            var _h = chat.history[_i];
            if (!_h) continue;
            if (_h.role === 'assistant' && !_h._meta) {
                if (_recentAs.length < 3) _recentAs.unshift(_h.content || '');
                if (!_lastAssistant) _lastAssistant = _h.content || '';
            }
        if (_h.role === 'user' && !_h._guardInject && !_h._verifyRound && !_h._continueRound && _msgText(_h).indexOf('（审核员素材包') !== 0 && _msgText(_h).indexOf('【审核员任务】') !== 0 && _msgText(_h).indexOf('（质检员素材包') !== 0 && _msgText(_h).indexOf('【质检员任务】') !== 0 && _msgText(_h).indexOf('（策划师素材包') !== 0 && _msgText(_h).indexOf('【策划师任务】') !== 0 && _msgText(_h).indexOf('（总结师素材包') !== 0 && _msgText(_h).indexOf('【总结师任务】') !== 0 && _msgText(_h).indexOf('（自定义素材包') !== 0 && _msgText(_h).indexOf('【自定义任务】') !== 0) {
                if (_recentQs.length < 3) _recentQs.unshift(_msgText(_h));
                if (!_lastRealUserQ) _lastRealUserQ = _h.content || '';
            }
        }
        // 2. 请求后端素材包（git diff 前后对比 + 步骤日志）
        // 先取原对话绑定的角色（写入素材包 + 供新对话继承）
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
        try {
            var xhr = new XMLHttpRequest();
            xhr.open('POST', '/api/tools/verify_brief', true);
            xhr.setRequestHeader('Content-Type', 'application/json');
            xhr.timeout = 30000;
            xhr.onload = function() {
                var res = {};
                try { res = JSON.parse(xhr.responseText || '{}'); } catch (e) { console.warn('[客观复核] 响应非 JSON status=' + xhr.status); } // 【fix2#234】空 catch 收敛：解析失败有迹可循
                self._objectiveVerifySend(box, chat, {
                    projPath: _projPath, userQ: _lastRealUserQ, aiReply: _lastAssistant,
                    recentQs: _recentQs, recentAs: _recentAs,
                    toolCalls: _toolCalls, brief: res, roleName: _srcRoleName, mode: _mode
                });
            };
            xhr.onerror = function() {
                // 素材包失败也不阻塞：降级为仅上下文验证
                self._objectiveVerifySend(box, chat, { projPath: _projPath, userQ: _lastRealUserQ, aiReply: _lastAssistant, recentQs: _recentQs, recentAs: _recentAs, toolCalls: _toolCalls, brief: { ok: false }, roleName: _srcRoleName, mode: _mode });
            };
            xhr.send(JSON.stringify({ path: _projPath }));
        } catch (e) {
            self._objectiveVerifySend(box, chat, { projPath: _projPath, userQ: _lastRealUserQ, aiReply: _lastAssistant, recentQs: _recentQs, recentAs: _recentAs, toolCalls: _toolCalls, brief: { ok: false }, roleName: _srcRoleName, mode: _mode });
        }
    },


    _objectiveVerifySend: function(box, chat, ctxData) {
        var self = this;
        var brief = ctxData.brief || {};
        var lines = [];
        var mode = ctxData.mode || 'single'; // 【统一取值】显式从 ctxData 取 mode，缺省 single，供链路内统一使用
        lines.push('【审核员任务】你是一个独立的复核者，请基于下面给出的客观素材，对一个已完成的任务做出快速、客观的评价，并指出可能的 bug 与修复方法。若任务/清单中含【反驳项】小节，必须增加【反驳核验】段：逐条核验各反驳项，被证实的写入打回意见，不成立的说明理由；缺失该段视为审核不合格。');
        lines.push('');
        lines.push('== 前因后果 ==');
        lines.push('项目路径：' + (ctxData.projPath || '（未提供）'));
        // 【2026 修复】把原对话的角色/项目等配置显式写进素材包：
        // 新对话虽已在底层继承（角色提示词、项目上下文），但复核者需要知道"我是谁、在验哪个项目"，
        // 否则容易用通用助手视角评价，结论跑偏。
        if (ctxData.roleName) lines.push('原对话角色：' + ctxData.roleName + '（新对话已继承该角色人设与口吻，请以同一角色身份复核）');
        // 【增强】注入最近 3 个用户问题 + 3 条 AI 回复，让复核者看到完整多轮脉络
        var _rq = (ctxData.recentQs && ctxData.recentQs.length) ? ctxData.recentQs : (ctxData.userQ ? [ctxData.userQ] : []);
        var _ra = (ctxData.recentAs && ctxData.recentAs.length) ? ctxData.recentAs : (ctxData.aiReply ? [ctxData.aiReply] : []);
        if (_rq.length) {
            lines.push('');
            lines.push('== 最近的用户问题（最多 3 条，按时间正序） ==');
            _rq.forEach(function(q, i) { lines.push('【问题 ' + (i + 1) + '】' + String(q || '').replace(/\s+/g, ' ').trim().slice(0, 800)); });
        }
        if (_ra.length) {
            lines.push('');
            lines.push('== 执行 AI 的答复（最多 3 条，按时间正序） ==');
            _ra.forEach(function(a, i) { lines.push('【AI 回复 ' + (i + 1) + '】' + String(a || '').slice(0, 6000)); });
        }
        var _tc = (ctxData.toolCalls && ctxData.toolCalls.length) ? ctxData.toolCalls : (typeof _toolCalls !== 'undefined' ? _toolCalls : []);
        if (_tc.length) {
            lines.push('');
            lines.push('== 工具上下文（执行过程中 AI 实际调用过的工具，倒序最近15条） ==');
            _tc.forEach(function(t, i) { lines.push((i + 1) + '. ' + t); });
        }
        if (brief.ok) {
            lines.push('');
            lines.push('== 客观数据：git 改动前后对比 ==');
            lines.push('最近提交：' + (brief.last_commit || '（无）'));
            if (brief.files && brief.files.length) { lines.push('改动文件：\n' + brief.files.join('\n')); }
            if (brief.diff_stat) { lines.push('diff 统计：\n' + brief.diff_stat); }
            if (brief.diff_text) { lines.push('diff 内容（前后对比）：\n' + brief.diff_text); }
            if (brief.steps_log && brief.steps_log.length) {
                lines.push('步骤保存记录：');
                brief.steps_log.forEach(function(s) { lines.push('- step ' + s.step + ' @ ' + s.time + (s.nothing_to_commit ? '（无改动）' : ' commit:' + (s.commit || '?'))); });
            }
        } else {
            lines.push('');
            lines.push('（素材包获取失败，请自行用工具检查项目文件验证）');
        }
        lines.push('');
        lines.push('== 你的任务 ==');
        lines.push('1. 对照用户原始问题与最终答复，判断任务是否真正完成；');
        lines.push('2. 核对 diff 前后对比，确认改动是否与答复声称一致、有无遗漏或引入 bug；');
        lines.push('3. 给出结论：✅ 通过 / ⚠️ 有问题（逐条列出问题点与修复建议）。只做评价与指出问题，不改任何文件。');
        lines.push('【结论分级判定 2026-10-17】发现的问题分为两级，结论规则不同：');
        lines.push('①【正确性问题 → 必须不通过】功能 bug、代码回退、声称与实际不符（虚报完成/虚报删除/虚报在位）、改动未生效（缓存号未升/副本未同步）——发现任一条，结论必须写「不通过」并逐条列出。');
        lines.push('②【纪律类瑕疵 → 扣分但可通过】临时调试文件遗留、措辞出入、文档遗漏、运行时噪声清单出入——只扣分并在「建议整改」清单列出，结论仍可写「通过」。绝不能因纪律类瑕疵把高分工作打回。');
        lines.push('【运行时噪声免检清单】以下内容一律不算问题、不计入扣分，禁止作为打回依据：*.db-wal/*.db-shm、server/logs/、cache_watch、perf_log 等运行时文件；并行会话产生的临时文件（_probe/_diag/_scan/tmp*/_chk* 等，删除后可能被其他会话再生，非本任务责任）；自动快照收编滞后导致的 git 状态出入。');
        lines.push('绝不一边写「通过」一边列正确性问题——那样会被系统按「有问题」打回重审。确认无正确性问题后才写「通过」。');
        lines.push('4. 【评分】对本轮被审核的工作打分（0-100 整数，及格线 60；不及格将自动打回重审）。请综合以下维度给总分：任务完成度(40)、正确性/无 bug(30)、与声称一致/无遗漏(20)、质量规范(10)。');
        lines.push('【评分输出协议·强制】回复的最后一行必须单独输出：【审核评分】NN（NN 为 0-100 整数，例：【审核评分】85）。该行用于机器判定与记录，缺失会被视为未评分。');
        lines.push('【最低交付物约束】你的回复必须包含实质核验内容：至少 1 条对素材/diff/代码的独立核实结果或具体问题点。');
        lines.push('仅回传统计信息（如 token 用量、耗时、次数）而无任何核验结论的回复，视为弃权，不占用收口裁决席位。');
        var _prompt = lines.join('\n');

        // 3. 新开对话（沿用 chat_manage create 的创建链路）
        var selfApp = (typeof App !== 'undefined') ? App : null;
        if (!selfApp || typeof selfApp.createChatBox !== 'function') {
            Store.addLog('error', chat.id, 'obj-verify', '审核员失败：无法创建新对话');
            self._stepToast('审核员失败：无法创建新对话', false);
            return;
        }
        var canvasArea = document.getElementById('canvasArea');
        var cx = canvasArea ? canvasArea.clientWidth / 2 : window.innerWidth / 2;
        var cy = canvasArea ? canvasArea.clientHeight / 2 : window.innerHeight / 2;
        /* 【定位简化·v4】审核员新窗固定出现在源对话右下 90px（相对策划师再错开 30px），
           同批多窗依次 +50px 阶梯错开【2026-11-30 用户令「并排至少50px」原42改50】；不再扇形/位置记忆/拖拽继承，位置永远跟随源对话 */
        var _qIdx = 0;
        try { _qIdx = Math.max(0, ((window.ZFSwarm && window.ZFSwarm.nextIdxFor) ? window.ZFSwarm.nextIdxFor(chat.id, 'qc') : 1) - 1); } catch (eQIdx) {}
        // 【2026 修复】_srcL/_srcT 未定义导致 ReferenceError：与 1830 行同口径，从源对话画布位置解析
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
        var _caOff = { left: 0, top: 0 };
        try { if (canvasArea) { var _caR = canvasArea.getBoundingClientRect(); _caOff = { left: _caR.left, top: _caR.top }; } } catch (eCa) {}
        if (isNaN(_srcL) || isNaN(_srcT)) {
            try {
                var _srcR = chat.el.getBoundingClientRect();
                // 【缩放校正】rect 是屏幕像素，画布可能有 transform scale，需换算回画布逻辑坐标
                var _sc = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1;
                // 【平移校正】画布内容整体被 translate(view.x,view.y) 平移过，必须一并扣除
                var _cv = (window.App && typeof App.canvasGetView === 'function') ? (App.canvasGetView() || { x: 0, y: 0 }) : { x: 0, y: 0 };
                _srcL = Math.round((_srcR.left - _caOff.left - (_cv.x || 0)) / _sc);
                _srcT = Math.round((_srcR.top - _caOff.top - (_cv.y || 0)) / _sc);
            } catch (eR) { _srcL = 0; _srcT = 0; }
        }
        if (isNaN(_srcL)) _srcL = 0;
        if (isNaN(_srcT)) _srcT = 0;
        /* 【定位·习惯优先】审核员新窗优先放回用户上次拖拽到的位置（SpawnHabit 习惯记忆），
           无习惯记录才用源窗右下 50px 默认，同批多窗依次 +50px 阶梯错开【2026-11-30 用户令「并排至少50px」原90px/+42改50px/+50】 */
        var _qcX, _qcY;
        /* 【定位统一·右下角10,10】弃用习惯记忆（脏数据会致飞窗）：新窗固定在源窗右下角外10px，同批+42级联 */
        var _qcOffW = Math.round((chat.el && chat.el.offsetWidth || 420) / _sc0);
        var _qcOffH = Math.round((chat.el && chat.el.offsetHeight || 300) / _sc0);
        try { if (window._zfFocusActive && window.zfFocusMode && zfFocusMode.realPos) { var _frq = zfFocusMode.realPos(chat.id); var _scq = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1; if (_frq && _frq.w > 0) _qcOffW = Math.round(_frq.w / _scq); if (_frq && _frq.h > 0) _qcOffH = Math.round(_frq.h / _scq); } } catch (eFSq) {}
        var _qcX = _srcL + _qcOffW + 50 + _qIdx * 50;
        var _qcY = _srcT + _qcOffH + 50 + _qIdx * 50;
        if (typeof _qcX !== 'number' || isNaN(_qcX)) _qcX = 160;
        if (typeof _qcY !== 'number' || isNaN(_qcY)) _qcY = 160;
        if (!isFinite(_qcX)) _qcX = 160;
        if (!isFinite(_qcY)) _qcY = 160;
        // 【模型继承】先解析原对话生效的模型配置 id（本对话 → 用户习惯 → 任意可用），避免新建时落到默认/习惯模型
        var _srcMid = '';
        try {
            _srcMid = (typeof App !== 'undefined' && typeof App._toolMasterResolveModelId === 'function')
                ? (App._toolMasterResolveModelId(chat) || '') : '';
        } catch (e) {}
        if (!_srcMid) _srcMid = chat.modelId || '';
        var newChat = selfApp.createChatBox(_qcX, _qcY, _srcMid || null, true);
        /* 【定位最终重申·v5】无论中间有多少层包装改动位置，创建后多拍强制钉回目标坐标 */
        try {
            var _pinFnQ = function () {
                try {
                    if (!newChat.el || !document.body.contains(newChat.el)) return;
                    var _curL = parseFloat(newChat.el.style.left), _curT = parseFloat(newChat.el.style.top);
                    var _dLq = Math.abs(_curL - _qcX), _dTq = Math.abs(_curT - _qcY);
                    /* 【v6 只微调不传送】偏差 >400px 说明是其他模块有意放置或目标坐标本身有误，放弃钉回 */
                    if ((_dLq > 1 || _dTq > 1) && Math.max(_dLq, _dTq) < 400) {
                        newChat.el.style.left = _qcX + 'px';
                        newChat.el.style.top = _qcY + 'px';
                    } else if (_dLq > 1 || _dTq > 1) {
                        console.log('[审核员定位·放弃钉回] 偏差过大(', _curL, _curT, 'vs', _qcX, _qcY, ')，尊表现有位置');
                    }
                } catch (ePinQ) {}
            };
            _pinFnQ();
            /* 【v7 防闪动】五连拍钉位与创建动画互相拉扯会放大闪动，收敛为两次：立即 + 400ms 兜底 */
            [400].forEach(function (ms) { setTimeout(_pinFnQ, ms); });
        } catch (ePinQ0) {}
        if (!newChat) {
            self._stepToast('审核员失败：新对话创建被拦截（窗口数量限制）', false);
            return;
        }
        // 【审核建议修复】写入移到 newChat 空判之后，避免 null 时抛 TypeError（虽被 try/catch 吞掉但顺序欠佳）
        try {
            newChat.el._isQcChat = true;
            newChat.el._qcSrcId = chat.id; // 【多视角蜂群】记录源对话
            try { window.ZFSwarm && window.ZFSwarm.register(newChat.id, 'qc', chat.id, Math.max(0, window.ZFSwarm.qcCountFor(chat.id) - 2) % 5); } catch (eReg) {} // 【蜂群持久化】注册表兜底（含视角固化），刷新后可恢复
            // 【审核建议修复】把本次原始对话位置存到审核员元素上，
            // 供 saveChatBox 挂钩动态读取（闭包里的 _srcL/_srcT 会随源对话移动/换源而过期）
        } catch (e) {}

        // ===== 【2026 修复】新对话必须「完全继承」原对话，否则验证结论必然跑偏 =====
        // 根因：角色/项目/引擎等配置全部按「对话 id」存储（角色在 localStorage zf_role_chat_<boxId>
        // + 服务端 /api/roles 的 selected 映射，项目在 chat.projectId，引擎在 chat._engine），
        // 而新对话是全新 id，createChatBox 只会归入「当前活动项目」，人设提示词、项目上下文全丢，
        // 新对话退化成通用助手，评价自然偏离原任务语境。
        // 处理：把原对话的角色、项目、引擎、模型覆盖、思考强度、压缩档位、工具分类逐项复制过来。

        // 1) 角色绑定（优先「审核员」角色，回退继承原对话角色）
        try {
            var _srcRole = null;
            try { _srcRole = JSON.parse(localStorage.getItem('zf_role_chat_' + chat.id) || 'null'); } catch (e) {}
            
        // 【角色指定】优先绑定角色分组里名为「审核员」的角色；找不到则回退继承原对话角色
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
                            var _qLabel = (role.name || '审核员') + ' · 审核';
                            try { if (window.ZFSwarm && window.ZFSwarm.qcCountFor(chat.id) >= 2) _qLabel = (role.name || '审核员') + '#' + window.ZFSwarm.qcCountFor(chat.id) + ' · ' + window.ZFSwarm.qcViewName(chat.id, newChat.id); } catch (eL2) {}
                            _titleEl.textContent = _qLabel;
                            _titleEl.title = '审核扩展对话（角色：' + (role.name || '') + '）';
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
            /* 【派单竞态修复】绑定改同步直写 + 错峰（仿 _multiRoleStart），见策划师处同款注释 */
            try { newChat._zfRoleDirect = true; } catch (eZF2) {}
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
                        }).catch(function () {});
                } catch (e) {}
            }, 200);
        };

            _applyRoleNamed('审核员', 'qc', _srcRole, 'obj-verify');
        } catch (e) {}

        // 2) 项目继承（原对话项目优先，其次当前活动项目；内存 + Store + DB 三处同步）
        var _inheritPid = chat.projectId || null; /* 【圣旨令 2026-12-05】删除活动项目兜底：新窗归属只继承源对话自身绑定 */
        if (_inheritPid) {
            newChat.projectId = _inheritPid;
            for (var i = 0; i < Store.data.chatBoxes.length; i++) {
                if (Store.data.chatBoxes[i].id === newChat.id) { Store.data.chatBoxes[i].projectId = _inheritPid; break; }
            }
            try { if (typeof DB !== 'undefined' && DB.setNodeProject) DB.setNodeProject(newChat.id, _inheritPid).catch(function () {}); } catch (e) {}
            try { if (typeof selfApp._updateProjectBtn === 'function') selfApp._updateProjectBtn(newChat); } catch (e) {}
            Store.addLog('info', newChat.id, 'obj-verify', '已继承原对话项目：' + _inheritPid);
        }

        // 3) 引擎 / 模型线路 / 模型ID覆盖 / 思考强度 / 压缩档位 / 工具分类 继承
        try {
            if (chat._engine) newChat._engine = String(chat._engine);
            // 【模型继承·强制】审核员等子对话必须与原对话同引擎同模型 [审计修复·5-3]
            // 原对话未选模型时：createChatBox 回退链=习惯→全局默认 → 允许（与用户全局设置一致）
            if (!chat.modelId) {
                Store.addLog('info', newChat.id, 'obj-verify',
                    '子对话模型继承：原对话未选模型，保持默认回退链（习惯→全局默认）');
            } else {
                newChat.modelId = chat.modelId;
                // 模型ID覆盖（模型强度对应的具体模型 ID）一并强制对齐，防闸后模型不一致
                if (chat._modelIdOverride) newChat._modelIdOverride = String(chat._modelIdOverride);
                Store.addLog('info', newChat.id, 'obj-verify',
                    '子对话模型继承：强制对齐原对话 线路=' + chat.modelId +
                    (chat._modelIdOverride ? '，模型ID=' + String(chat._modelIdOverride) : ''));
            }
            // 思考强度（模型强度）：无条件继承（含空值=跟随线路默认，与原对话行为一致），
            // 避免 createChatBox 写入的初始档位与原对话不同
            if (chat._reasoningEffort !== undefined && chat._reasoningEffort !== null) {
                newChat._reasoningEffort = String(chat._reasoningEffort || '');
            }
            if (chat._compressMode) newChat._compressMode = chat._compressMode;
            if (chat._historyMode) newChat._historyMode = chat._historyMode;
            if (typeof Tools !== 'undefined' && Tools.chatCategories && Tools.chatCategories[chat.id]) {
                Tools.chatCategories[newChat.id] = Tools.chatCategories[chat.id];
            }
            // 刷新底部模型选择器/欢迎语，让新对话界面显示继承到的模型与强度
            try {
                if (typeof newChat._refreshModelPickerBtn === 'function') newChat._refreshModelPickerBtn();
            } catch (e) {}
            try {
                if (newChat.el && newChat.el._welcomeCtx) {
                    var _ivm = Models.get(newChat.modelId) || null;
                    if (_ivm) {
                        newChat.el._welcomeCtx.model = _ivm;
                        newChat.el._welcomeCtx.mid = newChat._modelIdOverride || (_ivm.modelId || '');
                        newChat.el._welcomeCtx.re = newChat._reasoningEffort || (_ivm.reasoningEffort || '');
                        var _ivwb = newChat.el.querySelector('[data-welcome]');
                        if (_ivwb && typeof selfApp._welcomeHtml === 'function') _ivwb.innerHTML = selfApp._welcomeHtml(newChat.el);
                    }
                }
            } catch (e) {}
            Store.saveChatBox(newChat, true);
            Store.addLog('info', newChat.id, 'obj-verify',
                '已继承原对话模型：线路=' + (newChat.modelId || '-') +
                '，模型ID=' + (newChat._modelIdOverride || '-') +
                '，思考强度=' + (newChat._reasoningEffort || '默认'));
        } catch (e) {}
        Store.addLog('info', chat.id, 'obj-verify', '审核员已发起' + '：新对话 ' + newChat.id + '，素材包 ' + _prompt.length + ' 字');
        self._stepToast('审核员已发起：新对话已创建并发送验证素材包', true);
        // 【审核员方向箭头】在原始对话与审核员新对话之间生成可点击的来回箭头
        try {
            if (window.ZFVerifyArrow && typeof window.ZFVerifyArrow.create === 'function') {
                window.ZFVerifyArrow.create(chat, newChat);
            }
        } catch (e) {}
        setTimeout(function() {
            try {
                if (typeof selfApp.addMsg === 'function') selfApp.addMsg(newChat.el, '（审核员素材包，共 ' + _prompt.length + ' 字）', 'user', newChat.modelId);
                newChat.history.push({ role: 'user', content: _prompt });
                Store.addLog('info', newChat.id, 'obj-verify', '验证素材包已注入并发送');
                selfApp.sendToModel(newChat.el, newChat);
            } catch (e) {
                Store.addLog('error', newChat.id, 'obj-verify', '素材包发送异常: ' + e.message);
            }
        }, 400);
    },

    _S4_MOVED_PLACEHOLDER: function () {} // 防尾逗号
    });
})(window.App);
;
