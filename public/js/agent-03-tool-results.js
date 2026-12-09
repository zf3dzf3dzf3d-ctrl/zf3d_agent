// ==== 拆分自 app-agent.js：工具结果管理（每次循环都执行）_上下文 toke_仅截断超长工具结_上下文自动压缩（_添加工具卡片消息 ====
Object.assign(App, {
        // ===== 工具结果管理（每次循环都执行）=====
        // 【分层上下文优化】不砍信息量、只重组结构：
        //  - 早期 tool 结果原文存入 toolResultArchive（可 get_tool_result 按 id 取回）
        //  - 上下文中替换为紧凑指针行（保留 toolName + 内容首行摘要，脉络不丢）
        //  - 最近 keepRecent 条保留原文，保证当前推理不受影响
        _manageToolResults: function(messages, chatId) {
            var self = this;
            if (!messages || messages.length < 2) return;
            var cfg = (typeof Tools !== 'undefined' && Tools.toolResultConfig) ? Tools.toolResultConfig : {};
            var keepRecent = parseInt(cfg.keepRecent, 10);
            if (isNaN(keepRecent) || keepRecent < 1) keepRecent = 20;

            // 收集全部 tool 消息下标
            var toolIdx = [];
            for (var i = 0; i < messages.length; i++) {
                if (messages[i] && messages[i].role === 'tool') toolIdx.push(i);
            }
            if (toolIdx.length <= keepRecent) return;

            // 按 tool_call_id 反查 toolName（指针行需要）
            var callNameMap = {};
            for (var j = 0; j < messages.length; j++) {
                var m = messages[j];
                if (m && m.role === 'assistant' && m.tool_calls) {
                    for (var k = 0; k < m.tool_calls.length; k++) {
                        var tc = m.tool_calls[k];
                        if (tc && tc.id && tc.function && tc.function.name) callNameMap[tc.id] = tc.function.name;
                    }
                }
            }

            // 【缓存优化·批量滞回 2026-11-22】指针化会原地改写历史消息，前缀缓存的发散点
            // 就卡在被改写的那条上——旧滚动行为每轮改写 1 条，发散段（约最近 keepRecent 条
            // 工具结果+assistant 交错）每轮全价重算。改为：越界够格的消息攒满
            // pointerHysteresis 条才一次性批量指针化，两次批处理之间绝不改写历史，
            // 发散重算从"每轮一次"降为"每 N 轮一次"。
            var hyst = parseInt(cfg.pointerHysteresis, 10);
            if (isNaN(hyst) || hyst < 0) hyst = 8;
            if (hyst <= 1) hyst = 1;   // 0/1 = 回退旧的滚动改写行为

            var overflow = toolIdx.length - keepRecent;
            var eligible = [];   // 越界区里够格指针化的消息下标
            for (var t0 = 0; t0 < overflow; t0++) {
                var m0 = messages[toolIdx[t0]];
                if (!m0) continue;
                var c0 = m0.content ? String(m0.content) : '';
                // 已是指针行或空内容：不占滞回名额（幂等）
                if (!c0 || c0.indexOf('[存档#') === 0) continue;
                // 短结果永不指针化（同下：收益极低且切碎关键产出）
                if (c0.length < 500) continue;
                // 【蜂群保护】swarm 工具结果永不指针化
                var _tn0 = callNameMap[m0.tool_call_id] || '';
                if (/[Ss]warm/.test(_tn0)) continue;
                eligible.push(toolIdx[t0]);
            }
            if (eligible.length < hyst) return;

            // 存档容器（复用现有 get_tool_result 机制）
            var archive = null, counter = null;
            if (typeof Tools !== 'undefined' && Tools.toolResultArchive) {
                var cid = chatId || Tools.currentChatId;
                // 无可用 chatId 时退回 '_default'，但在任务收口/新对话时会被清理（chatbox-00-toast.js）
                if (!cid) cid = '_default';
                archive = Tools.toolResultArchive[cid] || (Tools.toolResultArchive[cid] = []);
                counter = Tools;
                // maxKeep 上限安全阀：超出时丢弃最旧条目，防止存档无界增长
                var _mk = parseInt(cfg.maxKeep, 10);
                if (!isNaN(_mk) && _mk > 0 && archive.length > _mk) {
                    archive.splice(0, archive.length - _mk);
                }
            }

            var pointerized = 0;
            for (var t = 0; t < eligible.length; t++) {
                var msg = messages[eligible[t]];
                var c = msg.content ? String(msg.content) : '';

                var toolName = callNameMap[msg.tool_call_id] || 'tool';
                var isFail = /"ok":false|"success":false|运行失败|❌/.test(c.substring(0, 200));

                // 【bravo#6 修复 2026-12-03】指针行保底状态：头部 600 字符提取 exit_code/ok。
                // 命令成败是 AI 延续任务的关键——原指针行只留首行摘要（且首行过滤 {
                // 开头的 JSON 行），run_code 等 JSON 包装结果的 exit_code 完全丢失，
                // AI 只见 [存档#N tool] 无法判断命令成败 → 只能盲捞存档。头部 600 字符
                // 内必含 run_code/net 等包装层的 ok/exit_code 字段，提取后随指针行注入。
                var head600 = c.substring(0, 600);
                var ecMatch = head600.match(/"exit_code"\s*:\s*(-?\d+)/);
                if (!ecMatch) {
                    // 兜底1：run_code 结果头部自带横幅「（exit_code=N）」（长 stdout 时 JSON
                    // 末字段会超出 600 字符，但横幅必在头部）
                    var _bm = head600.match(/[（(]exit_code=(-?\d+)[)）]/);
                    if (_bm) ecMatch = _bm;
                }
                if (!ecMatch) {
                    // 兜底2：物理单行 JSON 且 stdout 超长时 exit_code 在 JSON 尾部（超出
                    // 头部窗口）——包装层约定 exit_code 恒在近尾字段，取尾 200 字符补捞
                    var _tl = c.slice(-200).match(/"exit_code"\s*:\s*(-?\d+)/);
                    if (_tl) ecMatch = _tl;
                }
                var okMatch = head600.match(/"ok"\s*:\s*(true|false)|"success"\s*:\s*(true|false)/);
                var statusTag = '';
                if (ecMatch) statusTag += ' exit_code=' + ecMatch[1];
                if (okMatch) {
                    var ov = okMatch[1] || okMatch[2];
                    if (ov === 'false') statusTag += ' ok=false';
                }

                var aid = null;
                if (archive && counter) {
                    counter._archiveCounter = (counter._archiveCounter || 0) + 1;
                    aid = counter._archiveCounter;
                    archive.push({ id: aid, toolName: toolName, content: c, archivedAt: Date.now() });
                }

                // 紧凑指针：摘要取首个可读行，截 200 字符（【bravo#6】原 100 字符太短，
                // 中文正文 100 字几乎无信息量；放宽到 200 且头部状态由 statusTag 保底）
                var firstLine = c.split('\n').map(function(s){ return s.trim(); })
                    .filter(function(s){ return s && s.indexOf('{') !== 0 && s.indexOf('"') !== 0; })[0] || '';
                if (!firstLine) firstLine = c.replace(/\s+/g, ' ').trim();
                if (firstLine.length > 200) firstLine = firstLine.substring(0, 200) + '…';

                var ptr = aid != null
                    ? '[存档#' + aid + ' ' + toolName + statusTag + (isFail ? ' 失败' : '') + '] ' + firstLine
                    : '[已省略 ' + toolName + statusTag + (isFail ? ' 失败' : '') + '] ' + firstLine;
                ptr += '\n(原文已存档，需要详情用 get_tool_result action=get id=' + aid + ' 取回)';
                msg.content = ptr;
                pointerized++;
            }
            if (pointerized > 0) {
                try { Store.addLog('info', chatId, 'context-structure',
                    '上下文指针化 | ' + pointerized + ' 条早期 tool 结果转为指针（原文已存档）'); } catch(e){}
            }
        },

        // ===== 上下文 token 估算 =====
        // 【C-01 修复 2026-12-03 bravo】按字符类别计：CJK/全角 ≈1 token/字（原统一 /3
        // 对中文低估约3倍，护栏失效→靠上游400兜底），ASCII 等 ≈0.25 token/字，结构开销 10%。
        _estimateTokens: function(messages) {
            if (!messages || !messages.length) return 0;
            var totalTokens = 0;
            for (var i = 0; i < messages.length; i++) {
                var msg = messages[i];
                // role 等结构开销
                totalTokens += 4;
                if (msg.content) {
                    var _s = String(msg.content);
                    var _cjk = 0;
                    try { _cjk = (_s.match(/[\u2E80-\u9FFF\u3000-\u303F\uF900-\uFAFF\uFF00-\uFFEF]/g) || []).length; } catch (eCJK) { _cjk = _s.length; }
                    totalTokens += Math.ceil(_cjk + (_s.length - _cjk) * 0.25);
                }
                if (msg.tool_calls) {
                    // tool_calls 的 JSON 序列化
                    try {
                        totalTokens += Math.ceil(JSON.stringify(msg.tool_calls).length * 0.35);
                    } catch(e) {}
                }
                if (msg.tool_call_id) {
                    totalTokens += Math.ceil(String(msg.tool_call_id).length * 0.25) + 1;
                }
            }
            // 【C-01 修复】按字符类别加权（CJK 1 token、其他 0.25），再加 10% 结构开销
            return Math.ceil(totalTokens * 1.1);
        },

        // ===== 仅截断超长工具结果（不删除消息、不做摘要，避免失忆→重复搜索→恶性循环） =====
        _truncateToolResultsOnly: function(messages, model, depth, loopConfig, cachePolicy) {
            var self = this;
            var result = { compressed: false, beforeTokens: self._estimateTokens(messages), afterTokens: 0, removedCount: 0 };
            var policy = cachePolicy || self._getModelCachePolicy(model, loopConfig);
            var MAX_TOOL_CONTENT_CHARS = parseInt(policy.toolResultMaxChars, 10);
            if (!MAX_TOOL_CONTENT_CHARS || MAX_TOOL_CONTENT_CHARS < 100) MAX_TOOL_CONTENT_CHARS = 3000;
            MAX_TOOL_CONTENT_CHARS = Math.min(50000, MAX_TOOL_CONTENT_CHARS);

            var truncatedCount = 0;
            for (var i = 1; i < messages.length; i++) {
                var msg = messages[i];
                // tool 结果不再在此截断：入口处已有 exitLimits 6000 字符限额（源头一次截断、
                // 前缀稳定），此处截断属中途改写历史、只破坏缓存无收益（原 if(false) 死代码已删）
                if (msg.role === 'assistant' && msg.content) {
                    var ac = String(msg.content);
                    if (ac.length > MAX_TOOL_CONTENT_CHARS * 2) {
                        msg.content = ac.substring(0, MAX_TOOL_CONTENT_CHARS) + '\n\n...[已截断，原始' + ac.length + '字符]...';
                        truncatedCount++;
                    }
                }
            }
            result.afterTokens = self._estimateTokens(messages);
            result.removedCount = truncatedCount;
            result.compressed = truncatedCount > 0;
            return result;
        },

        // ===== 上下文自动压缩（已禁用，保留代码备用） =====
        // 原策略会移除中间消息并用摘要替代，导致智能体失忆→重复搜索→上下文膨胀→再次压缩的恶性循环。
        // 现已替换为 _truncateToolResultsOnly，仅截断超长工具结果，不删除任何消息。
        _compressContext: function(messages, model, depth, loopConfig) {
            var self = this;
            var result = { compressed: false, beforeTokens: 0, afterTokens: 0, removedCount: 0 };

            // 模型上下文窗口（默认 64000，DeepSeek=64000，GLM=128000）
            var contextWindow = 64000;
            if (model && model.contextWindow) {
                contextWindow = model.contextWindow;
            } else if (model && model.modelId) {
                var mid = model.modelId.toLowerCase();
                if (mid.indexOf('glm') >= 0 || mid.indexOf('4-flash') >= 0) contextWindow = 128000;
                else if (mid.indexOf('deepseek') >= 0) contextWindow = 64000;
                else if (mid.indexOf('gpt-4') >= 0) contextWindow = 128000;
                else if (mid.indexOf('gpt-3.5') >= 0) contextWindow = 16000;
                else if (mid.indexOf('claude') >= 0) contextWindow = 200000;
            }
            // ===== 省钱模式：单次请求上下文 token 预算 =====
            // 默认预算按模型窗口自适应（放大：让 AI 每步吃得更多、步数更少）；模型配置可显式覆盖。
            var defaultTokenBudget = contextWindow >= 128000 ? 90000 : (contextWindow >= 64000 ? 45000 : 16000);
            // 设置面板中的 0 表示继续使用模型自适应预算。
            var configuredTokenBudget = loopConfig && parseInt(loopConfig.contextTokenBudget, 10);
            var tokenBudget = configuredTokenBudget > 0
                ? configuredTokenBudget
                : ((model && model.tokenBudget) ? model.tokenBudget : defaultTokenBudget);
            // 硬上限：模型窗口的 85%（保留输出空间），与预算取较小者
            var threshold = Math.min(Math.floor(contextWindow * 0.85), tokenBudget);
            // 单条 tool 结果的最大字符数（超过则截断）
            var MAX_TOOL_CONTENT_CHARS = loopConfig && parseInt(loopConfig.toolResultMaxChars, 10);
            if (!MAX_TOOL_CONTENT_CHARS || MAX_TOOL_CONTENT_CHARS < 100) MAX_TOOL_CONTENT_CHARS = 3000;
            MAX_TOOL_CONTENT_CHARS = Math.min(50000, MAX_TOOL_CONTENT_CHARS);

            var beforeTokens = self._estimateTokens(messages);
            result.beforeTokens = beforeTokens;

            if (beforeTokens <= threshold) {
                result.afterTokens = beforeTokens;
                return result;
            }

            // ===== 第一轮：截断超长的 tool 结果 =====
            // 降低激进度：读取类工具（read_file/read_lines）的结果往往是后续写文件所需的关键代码，
            // 必须保留更多内容，否则 AI 刚读完就被压缩丢掉，会反复重读导致死循环。
            var truncatedCount = 0;
            var recentReadGuard = 0; // 统计"刚读取过的代码"保留条数（最多保留最近2次读取）
            for (var i = 1; i < messages.length; i++) {
                var msg = messages[i];
                if (msg.role === 'tool' && msg.content) {
                    var c = String(msg.content);
                    // 识别读取类工具结果（tool_call_id 对应的工具名在前面 assistant 的 tool_calls 里）
                    var isReadTool = false;
                    for (var ri = i - 1; ri >= 0 && ri >= i - 4; ri--) {
                        var pm = messages[ri];
                        if (pm && pm.role === 'assistant' && pm.tool_calls) {
                            for (var rc = 0; rc < pm.tool_calls.length; rc++) {
                                var tcall = pm.tool_calls[rc];
                                if (tcall && tcall.id === msg.tool_call_id && tcall.function) {
                                    var tn = tcall.function.name || '';
                                    if (tn.indexOf('read_') === 0 || tn === 'read' || tn.indexOf('search_') === 0 || tn === 'find_files' || tn === 'list_dir' || tn === 'tree_dir' || tn === 'file_info') {
                                        isReadTool = true;
                                    }
                                    break;
                                }
                            }
                            break;
                        }
                    }
                    // 读取类工具：放宽到 3 倍上限，且保留中间完整内容（不截断为头尾省略）
                    var cap = isReadTool ? Math.min(50000, MAX_TOOL_CONTENT_CHARS * 3) : MAX_TOOL_CONTENT_CHARS;
                    if (isReadTool && recentReadGuard < 2) recentReadGuard++;
                    if (c.length > cap) {
                        // 原始结果先归档，供 get_tool_result 在当前任务中按需取回。
                        if (typeof Tools !== 'undefined' && Tools.toolResultArchive && Tools.currentChatId) {
                            var archive = Tools.toolResultArchive[Tools.currentChatId] || (Tools.toolResultArchive[Tools.currentChatId] = []);
                            if (!archive.some(function(item) { return item && item.content === c; })) {
                                archive.push({ toolCallId: msg.tool_call_id || '', content: c });
                            }
                        }
                        if (isReadTool && recentReadGuard <= 2) {
                            // 最近读取的代码：保留中间 60% 完整内容，只裁掉最头尾
                            var rdHead = c.substring(0, cap * 0.35);
                            var rdTail = c.substring(c.length - cap * 0.15);
                            var rdMid = c.substring(Math.floor(c.length * 0.3), Math.min(c.length, Math.floor(c.length * 0.3) + cap * 0.5));
                            msg.content = rdHead + '\n\n...[保留代码片段，原始' + c.length + '字符]...\n\n' + rdMid + '\n\n...[尾部省略]...\n\n' + rdTail;
                        } else {
                            // 保留头部 + 尾部，中间省略
                            var head = c.substring(0, cap * 0.7);
                            var tail = c.substring(c.length - cap * 0.2);
                            msg.content = head + '\n\n...[已截断，原始' + c.length + '字符]...\n\n' + tail;
                        }
                        truncatedCount++;
                    }
                }
                // 也截断超长的 assistant content
                if (msg.role === 'assistant' && msg.content) {
                    var ac = String(msg.content);
                    if (ac.length > MAX_TOOL_CONTENT_CHARS * 2) {
                        msg.content = ac.substring(0, MAX_TOOL_CONTENT_CHARS) + '\n\n...[已截断，原始' + ac.length + '字符]...';
                        truncatedCount++;
                    }
                }
            }

            var afterTruncTokens = self._estimateTokens(messages);

            if (afterTruncTokens <= threshold) {
                result.compressed = true;
                result.afterTokens = afterTruncTokens;
                result.removedCount = truncatedCount;
                return result;
            }

            // ===== 第二轮：移除中间旧消息，用摘要替代 =====
            // 保留：messages[0]（system）+ 最近N条（自适应：仍超预算则递减）
            var keepRecent = loopConfig && loopConfig.keepRecentMessages ? loopConfig.keepRecentMessages : 20;
            var _initKeepRecent = keepRecent;
            var _compressIter = 0;
            while (true) {
                _compressIter++;
                if (_compressIter > 50) {
                    result.afterTokens = self._estimateTokens(messages);
                    return result;
                }
                if (messages.length <= keepRecent + 1) {
                    result.afterTokens = self._estimateTokens(messages);
                    return result; // 太少，没法再压
                }

                // 找到需要保留的最近 N 条（确保 tool/assistant 配对完整）
                var keepStart = messages.length - keepRecent;
                // 向前调整：不要让保留区从一组 tool 结果或其 tool_calls assistant 中间开始。
                while (keepStart > 1 && messages[keepStart] && messages[keepStart].role === 'tool') {
                    keepStart--;
                }
                if (keepStart > 1 && messages[keepStart] && messages[keepStart].role === 'assistant' &&
                    messages[keepStart].tool_calls && messages[keepStart].tool_calls.length > 0) {
                    keepStart++;
                    while (keepStart < messages.length && messages[keepStart].role === 'tool') keepStart++;
                }
                // ===== 降低激进度：若中间区含"最近的读取类工具结果"，前移 keepStart 保留它 =====
                // 场景：AI 刚 read_file 拿到代码，准备 write_file，此时压缩若把读取结果丢进摘要，
                // AI 就失去代码内容 → 反复重读 → 死循环。所以最多额外保留最近 1 组读取结果。
                (function protectRecentRead() {
                    var extraKeep = 0;
                    var inReadTool = false;
                    // 从 keepStart-1 往前找最近的读取类工具调用（至多向前 30 条）
                    for (var scan = keepStart - 1; scan > 1 && scan > keepStart - 30; scan--) {
                        var sm = messages[scan];
                        if (!sm) break;
                        if (sm.role === 'tool') {
                            // 该 tool 对应的调用是否为读取类
                            var isRd = false;
                            for (var sk = scan - 1; sk >= 0 && sk >= scan - 4; sk--) {
                                var pm2 = messages[sk];
                                if (pm2 && pm2.role === 'assistant' && pm2.tool_calls) {
                                    for (var tc2 = 0; tc2 < pm2.tool_calls.length; tc2++) {
                                        var tcN = pm2.tool_calls[tc2];
                                        if (tcN && tcN.id === sm.tool_call_id && tcN.function) {
                                            var tn2 = tcN.function.name || '';
                                            if (tn2.indexOf('read_') === 0 || tn2 === 'read' || tn2 === 'file_info') isRd = true;
                                            break;
                                        }
                                    }
                                    break;
                                }
                            }
                            if (isRd) {
                                // 遇到最近的读取结果：计算它及配对 assistant 需保留的条数
                                var pairStart = scan;
                                while (pairStart > 1 && messages[pairStart].role === 'tool') pairStart--;
                                if (messages[pairStart] && messages[pairStart].role === 'assistant' &&
                                    messages[pairStart].tool_calls && messages[pairStart].tool_calls.length > 0) pairStart--;
                                // 前移 keepStart 保留这组读取
                                if (pairStart < keepStart) {
                                    extraKeep = keepStart - pairStart;
                                    keepStart = pairStart;
                                }
                                break; // 只保留最近一组读取
                            }
                        }
                    }
                    if (extraKeep > 0) {
                        keepRecent = Math.min(_initKeepRecent + extraKeep, keepRecent + extraKeep);
                    }
                })();

                // 中间部分（1 ~ keepStart-1）用摘要替代
                var middleMessages = messages.slice(1, keepStart);
                var summaryParts = [];
                var removedCount = 0;
                var toolNameByCallId = {};

                for (var j = 0; j < middleMessages.length; j++) {
                    var mm = middleMessages[j];
                    if (mm.role === 'assistant') {
                        if (mm.tool_calls && mm.tool_calls.length > 0) {
                            var toolNames = mm.tool_calls.map(function(tc) {
                                if (tc.id) toolNameByCallId[tc.id] = tc.function ? tc.function.name : 'unknown';
                                return tc.function ? tc.function.name : 'unknown';
                            }).join(', ');
                            summaryParts.push('[assistant调用工具: ' + toolNames + ']');
                        } else if (mm.content) {
                            var preview = String(mm.content).substring(0, 80);
                            summaryParts.push('[assistant: ' + preview + '…]');
                        }
                        removedCount++;
                    } else if (mm.role === 'tool') {
                        // 尝试提取工具名和成功/失败
                        var tc = String(mm.content || '');
                        var isSuccess = tc.indexOf('"success":true') >= 0 || tc.indexOf('"success": true') >= 0;
                        var isFail = tc.indexOf('"success":false') >= 0 || tc.indexOf('"success": false') >= 0;
                        var status = isSuccess ? '成功' : (isFail ? '失败' : '完成');
                        var toolName = toolNameByCallId[mm.tool_call_id] || 'unknown';
                        // ===== 降低激进度：被压缩的读取类工具结果，摘要里保留内容预览 =====
                        // 否则 AI 刚读过的代码被摘要成"[工具 read_file: 成功]"后完全丢失，
                        // 只能反复重读 → 死循环。这里对读取类结果保留 200 字预览供后续参考。
                        var isReadLike = toolName.indexOf('read_') === 0 || toolName === 'read' ||
                            toolName === 'file_info' || toolName === 'search_in_files' ||
                            toolName === 'regex_search' || toolName === 'search';
                        if (isReadLike && tc.length > 20) {
                            var cleanTc = tc.replace(/\\n/g, '\n').substring(0, 200);
                            summaryParts.push('[工具 ' + toolName + ': ' + status + '，内容预览: ' + cleanTc + '…]');
                        } else {
                            summaryParts.push('[工具 ' + toolName + ': ' + status + ']');
                        }
                        removedCount++;
                    } else if (mm.role === 'user') {
                        var userPreview = String(mm.content || '').substring(0, 100);
                        summaryParts.push('[用户: ' + userPreview + '…]');
                        removedCount++;
                    }
                }

                // 构建压缩后的 messages
                var compressedMessages = [Object.assign({}, messages[0])]; // system
                if (summaryParts.length > 0) {
                    compressedMessages[0].content = String(compressedMessages[0].content || '') +
                        '\n\n【上下文摘要】以下是之前' + removedCount + '条对话的压缩摘要：\n' + summaryParts.join('\n');
                }
                // 保留最近的消息
                for (var k = keepStart; k < messages.length; k++) {
                    compressedMessages.push(messages[k]);
                }

                // ===== 自适应检查：压缩后是否仍在预算内 =====
                var afterTokens = self._estimateTokens(compressedMessages);
                if (afterTokens <= threshold || keepRecent <= 2) {
                    // 已达标（或已到下限），提交压缩结果
                    messages.length = 0;
                    for (var m = 0; m < compressedMessages.length; m++) {
                        messages.push(compressedMessages[m]);
                    }
                    result.compressed = true;
                    result.afterTokens = afterTokens;
                    result.removedCount = removedCount + truncatedCount;
                    return result;
                }
                // 仍超预算：减少保留条数，再压一轮
                keepRecent = Math.max(2, keepRecent - 2);
            }
        },

        // ===== 添加工具卡片消息（平铺模式：无折叠组，一行一个工具，面板可滚动） =====
        addToolCard: function(box, html) {
            var body = box.querySelector('.chatbox-toolpanel-body') || box.querySelector('.chatbox-body');

            // 【审计#190 2026-12-04】html 契约校验：工具卡片 HTML 属半可信输入（可能携带上游返回的
            // 外部内容），此前直通 innerHTML 无任何防线。现统一外科消毒——只移除活动内容
            // （script/iframe 等标签、on* 内联事件、javascript:/vbscript:/data:text 协议），
            // 保留卡片正常结构与样式：
            //  ① DOMPurify 在字符串层消毒（不进 DOM，杜绝解析期 img onerror 直接触发的风险）；
            //  ② DOMPurify 缺位时正则兜底（剥危险标签、on* 改写为 data-zf-blocked-evt 保留可见性、危险协议置空）。
            var safeHtml = String(html == null ? '' : html);
            try {
                if (window.DOMPurify && typeof window.DOMPurify.sanitize === 'function') {
                    safeHtml = window.DOMPurify.sanitize(safeHtml, { USE_PROFILES: { html: true, svg: true }, FORBID_TAGS: ['style', 'form'], ADD_ATTR: ['target', 'rel'] });
                } else {
                    safeHtml = safeHtml
                        .replace(/<\s*(script|iframe|object|embed|link|meta|base)\b[\s\S]*?<\s*\/\s*\1\s*>/gi, '')
                        .replace(/<\s*\/?\s*(script|iframe|object|embed|link|meta|base)\b[^>]*>/gi, '')
                        .replace(/\son\w+\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)/gi, ' data-zf-blocked-evt=$1')
                        .replace(/(href|src|action|formaction)\s*=\s*(["']?)\s*(javascript|vbscript|data\s*:\s*text)[^"'>\s]*/gi, '$1="#"');
                }
            } catch (eSan) {}
            html = safeHtml;

            // 直接将工具卡片追加到面板（不再套 tool-group 折叠层）
            var tempDiv = document.createElement('div');
            tempDiv.innerHTML = html;
            var cardEl = tempDiv.firstElementChild;
            // 移除「暂无工具执行记录」空提示（有真实卡片插入时）
            var _emptyTip = body.querySelector('.toolpanel-empty');
            if (_emptyTip) _emptyTip.remove();
            body.appendChild(cardEl);

            // 【2026 修复】工具面板 DOM 裁剪：工具卡片只增不减，长会话中面板越来越卡
            // 【v4】双重限制（条数 + 节点总数）+ 增量计数：
            // 旧版只按 .tool-wrap 条数裁，单张大卡片（大表格/长日志）或卡片根缺
            // tool-wrap 类时完全不触发 → 面板 DOM 无限扩大。
            try {
                var _countN = function(el) { return el.getElementsByTagName('*').length + 1; };
                if (body._tcnc == null) { body._tcnc = _countN(body); body._tcTick = 0; }
                else {
                    body._tcnc += _countN(cardEl);
                    if (++body._tcTick >= 50) { body._tcnc = _countN(body); body._tcTick = 0; }
                }
                var _cards = body.querySelectorAll('.tool-wrap');
                if (_cards.length > 100 || body._tcnc > 3000) {
                    var _removedN = 0;
                    for (var _ci = 0; _ci < _cards.length && (_cards.length - _removedN > 90 || body._tcnc > 2000); _ci++) {
                        var _oldCard = _cards[_ci];
                        if (!_oldCard || !_oldCard.parentNode) continue;
                        body._tcnc -= (_oldCard.getElementsByTagName ? _countN(_oldCard) : 1);
                        _oldCard.parentNode.removeChild(_oldCard);
                        _removedN++;
                    }
                    // 兜底：没有 .tool-wrap 可裁但节点数仍超限 → 裁最旧的直接子元素
                    while (body._tcnc > 2000 && body.firstElementChild) {
                        var _oldEl = body.firstElementChild;
                        if (_oldEl === cardEl && body.children.length <= 1) break; // 不删刚插入的这张
                        body._tcnc -= _countN(_oldEl);
                        _oldEl.parentNode.removeChild(_oldEl);
                    }
                    body._tcnc = _countN(body);
                    body._tcTick = 0;
                }
            } catch (e) {}

            // 自动滚动到底部（RAF 合帧：同一帧多个工具结果只读一次 scrollHeight/滚一次）
            var _tc = this.chatBoxes.find(function(c) { return c.el === box; });
            if (!_tc || _tc.autoFollowBottom) {
                if (!body._scrollRafPending) {
                    body._scrollRafPending = true;
                    requestAnimationFrame(function() {
                        body._scrollRafPending = false;
                        body.scrollTop = body.scrollHeight;
                    });
                }
            }

            // 绑定单个工具卡片的折叠/展开事件
            var wrap = (cardEl.classList && cardEl.classList.contains('tool-wrap')) ? cardEl : cardEl.querySelector('.tool-wrap');
            var noCollapse = wrap && wrap.classList.contains('tool-wrap--nocollapse');
            var cardHeader = cardEl.querySelector('.tool-wrap__header');
            if (cardHeader && !noCollapse) {
                cardHeader.addEventListener('click', function(e) {
                    e.stopPropagation();
                    if (wrap) wrap.classList.toggle('tool-wrap--collapsed');
                });
            }

            // 更新工具按钮徽章
            var _badge = box.querySelector('.tool-badge');
            if (_badge) {
                var _totalCount = body.querySelectorAll('.tool-wrap').length;
                var _prevCount = parseInt(_badge.textContent, 10) || 0;
                _badge.textContent = _totalCount;
                _badge.style.display = _totalCount > 0 ? '' : 'none';
                // 徽章/脉冲/飘字都锚定到「⋯」明面 more-btn（菜单内 tool-panel-btn 隐藏不可见）
                var _hdBtn = box.querySelector('.more-btn');
                if (_hdBtn) {
                    _hdBtn.classList.add('tool-panel-btn--pulse');
                    setTimeout(function() { _hdBtn.classList.remove('tool-panel-btn--pulse'); }, 700);
                }
                // 【+1 飘字动画】计数增长时在徽章旁弹出「+1」并淡出
                if (_totalCount > _prevCount && _badge.style.display !== 'none') {
                    var _float = document.createElement('span');
                    _float.className = 'tool-badge-float';
                    _float.textContent = '+' + (_totalCount - _prevCount);
                    // _badge 现为「⋯」明面徽章（querySelector 文档序第一个），rect 可见，飘字定位正确
                    var _anchor = _badge || _hdBtn;
                    if (_anchor) {
                        // 挂到 body + fixed 定位，避免被对话框/按钮 overflow 裁剪
                        var _r = _anchor.getBoundingClientRect();
                        _float.style.left = (_r.right - 6) + 'px';
                        _float.style.top = (_r.top - 4) + 'px';
                        document.body.appendChild(_float);
                        setTimeout(function() { _float.remove(); }, 900);
                        // 水滴音效：随 +1 动画播放
                        // 水滴音效（工具+1 播放声音）：按对话远近分级 + 每个对话音色微差
                        try {
                            var _sndDist = 'mid';
                            if (Tools.currentChatId) {
                                _sndDist = (_tc && _tc.chat && _tc.chat.id === Tools.currentChatId) ? 'near' : 'mid';
                            } else if (_tc && _tc.chat && _tc.chat._thinking) {
                                _sndDist = 'near';
                            }
                            if (_tc && !_tc.autoFollowBottom) _sndDist = 'far';
                            if (window._zfPlayDropSound) window._zfPlayDropSound(_totalCount - _prevCount, { distance: _sndDist, chatId: (_tc && _tc.chat && _tc.chat.id) || '' });
                        } catch (e) { if (window._zfPlayDropSound) window._zfPlayDropSound(_totalCount - _prevCount); }
                    }
                }
            }

            // ===== 工具统计面板实时刷新（面板已注入统计区时才刷新，避免无谓开销）=====
            try { if (box.querySelector('.chatbox-toolstats') && this.renderToolStats) this.renderToolStats(box); } catch (e) {}

            return cardEl;
        },
});
