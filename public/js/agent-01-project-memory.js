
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
