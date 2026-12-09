// ==== 拆分自 tools.js：调用后端 /api/tools/*（异步）_判断是否为终止型_默认展开的工具白_工具显示名称映射 ====
Object.assign(Tools, {
        // ===== 调用后端 /api/tools/*（异步） =====
        // ===== 改动记账：包装工具 Promise，把成功改动记入 ledger，供"撤销本步"回滚 =====
        _ledgerWrap: function(promise, chatId, collectFn) {
            var self = this;
            if (!self._taskLedgers) self._taskLedgers = {};
            var key = chatId || '_default_';
            var ledger = self._taskLedgers[key] || (self._taskLedgers[key] = []);
            return Promise.resolve(promise).then(function(result) {
                try {
                    if (result && result.success) {
                        collectFn(result.data || {}, ledger);
                        self._ledgerPersist(key, ledger); // 落盘持久化
                    }
                } catch (e) { console.warn('[LedgerWrap] 记账失败:', e); }
                return result;
            });
        },
        _clearTaskLedger: function(chatId) {
            if (this._taskLedgers) delete this._taskLedgers[chatId || '_default_'];
            // 同步清除落盘账本标记（恢复起点），旁路失败静默
            try {
                var k = 'undo_ledger_done_' + (chatId || '_default_');
                try { localStorage.removeItem(k); } catch (e) {}
                fetch('/api/tools/read_lines', { method: 'OPTIONS' }).catch(function() {});
            } catch (e) {}
        },
        // ===== 账本落盘：改动同步写 KV（跨刷新持久化）=====
        _ledgerPersist: function(chatId, ledger) {
            try {
                var key = 'undo_ledger_' + (chatId || '_default_');
                var arr = ledger || [];
                // 【防膨胀护栏】账本最多保留最近 50 条，超出截头（撤销回滚按倒序取，截头不影响）
                if (arr.length > 50) arr = arr.slice(arr.length - 50);
                try { localStorage.setItem(key, JSON.stringify(arr)); } catch (e) {}
            } catch (e) {}
        },
        // ===== 账本恢复：刷新页面后从落盘账本读回未撤销的改动 =====
        _ledgerRestore: function(chatId) {
            var key = 'undo_ledger_' + (chatId || '_default_');
            if (!this._taskLedgers) this._taskLedgers = {};
            var key2 = chatId || '_default_';
            if (this._taskLedgers[key2] && this._taskLedgers[key2].length) return this._taskLedgers[key2];
            try {
                var raw = localStorage.getItem(key);
                if (raw) {
                    var arr = JSON.parse(raw);
                    if (Array.isArray(arr) && arr.length) this._taskLedgers[key2] = arr;
                }
            } catch (e) {}
            return this._taskLedgers[key2] || (this._taskLedgers[key2] = []);
        },
        // ===== 撤销本步任务所有文件改动（写文件→还原/删除；移动→移回） =====
        _undoTaskChanges: function(chatId) {
            var self = this;
            var key = chatId || '_default_';
            var ledger = self._ledgerRestore(chatId);
            if (!ledger.length) {
                return Promise.resolve({ success: true, message: '本步没有可撤销的文件改动。' });
            }
            // 倒序撤销，后发生的改动先回滚
            var changes = ledger.slice().reverse().map(function(op) {
                return { op: op.op || 'write', path: op.path || '', backup_path: op.backup_path || '', src: op.src || '', dst: op.dst || '' };
            }).filter(function(op) {
                return (op.op === 'write' && op.path) || (op.op === 'move' && op.src && op.dst);
            });
            return fetch('/api/tools/undo_changes', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ _chat_id: chatId, changes: changes })
            }).then(function(r) { return r.json(); }).then(function(data) {
                self._clearTaskLedger(chatId);
                self._ledgerPersist(chatId, []); // 撤销后清空落盘账本
                if (data && data.ok) {
                    return { success: true, message: '已撤销 ' + (data.undone !== undefined ? data.undone : changes.length) + '/' + changes.length + ' 项改动。' };
                }
                return { success: false, message: '撤销失败：' + ((data && data.error) || '未知错误') };
            }).catch(function(err) {
                return { success: false, message: '撤销请求失败：' + err.message };
            });
        },
        _callToolApi: function(tool, payload, label) {
        // 【停顿期优化 v1.0·阶段B】只读工具优先消费预取缓存（TTL+mtime 防脏读）；未命中走原逻辑
        var self = this;
        try {
            if (window.DB && typeof window.DB._zfTryCache === 'function') {
                var _cached = window.DB._zfTryCache(tool, payload);
                if (_cached && _cached.__zfPrefetchHit) {
                    return Promise.resolve(_cached.data);
                }
            }
        } catch (e) { /* 缓存未就绪则走原路 */ }
            if (!payload._chat_id) payload._chat_id = self.currentChatId || '';
            // 宽松超时：run_code 20 分钟（可能跑长任务），browser_control 10 分钟（网页加载慢），其余 8 分钟。
            // 用 AbortController 真正断开请求，而不是无限等；超时仅中断本工具，不影响对话主流程。
            var _TOOL_FETCH_TIMEOUTS = { run_code: 20 * 60 * 1000, browser_control: 10 * 60 * 1000 };
            var _timeoutMs = _TOOL_FETCH_TIMEOUTS[tool] || 8 * 60 * 1000;
            var _ctrl = new AbortController();
            var _timer = setTimeout(function() { try { _ctrl.abort(); } catch (e) {} }, _timeoutMs);
            return fetch('/api/tools/' + tool, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
                signal: _ctrl.signal
            }).then(function(res) {
                clearTimeout(_timer);
                // 【2026-10-15 修复】res.json() 偶发报 "res.json is not a function"（服务端非标准响应/代理层注入）：
                // 改为先读文本再解析，解析失败抛出带状态码的可读错误，被上层重试逻辑当作网络异常处理。
                return res.text().then(function(_t) {
                    try { return JSON.parse(_t); }
                    catch (e) {
                        throw new Error('工具接口响应格式异常(HTTP ' + res.status + ')：' + String(_t || '').replace(/\s+/g, ' ').slice(0, 120));
                    }
                });
            }).then(function(data) {
                if (data && data.ok) {
                    var msg = '';
                    // ===== zf_toolkit：把工具返回的图片路径渲染为 <img>（走 /api/fs/file 通道，实时展示过程图） =====
                    if (tool === 'zf_toolkit') {
                        var imgs = data.images || (data.image ? [data.image] : (data.thumbnail ? [data.thumbnail] : []));
                        var zkHtml = '';
                        for (var zi = 0; zi < imgs.length; zi++) {
                            var zPath = imgs[zi];
                            if (!zPath) continue;
                            var zUrl = '/api/fs/file?path=' + encodeURIComponent(zPath) + '&t=' + Date.now();
                            // 【XSS 修复 issue#7】zPath 不再拼进 onclick/title/onerror 属性字符串，
                            // 改为zkHtml 占位 + data-zpath 属性（encodeURIComponent 已转义），事件后续委托绑定
                            zkHtml += '<div class="zk-proc-img" style="margin:6px 0;" data-zpath="' + encodeURIComponent(zPath) + '"><img src="' + zUrl + '" style="max-width:100%;max-height:260px;border-radius:8px;border:1px solid rgba(255,255,255,.15);cursor:zoom-in;" title=""><div class="zk-err" style="display:none;opacity:.6;font-size:12px"></div></div>';
                        }
                        if (zkHtml) {
                            // 【S-05 审计第⑤处修复 2026-12-03】data.message 由上游工具拼装、可能含外部可控内容，
                            // 此前未转义直插卡片 html（XSS 入口）。现统一 escapeHtml 后再拼入。
                            var _zkMsg = self.escapeHtml(String(data.message || data.status || '工具已执行'));
                            var html = zkHtml + '<div style="opacity:.75;font-size:12px;margin-top:4px;">🖼 ' + _zkMsg + '</div>';
                            data.html = html;
                            // DOM 插入后回填 title / 点击放大 / 加载失败处理（动态值全部走 textContent / encodeURIComponent）
                            setTimeout(function() {
                                var nodes = document.querySelectorAll('.zk-proc-img[data-zpath]');
                                for (var k = 0; k < nodes.length; k++) {
                                    (function(node) {
                                        var zp = decodeURIComponent(node.getAttribute('data-zpath') || '');
                                        var img = node.querySelector('img');
                                        if (img) {
                                            img.title = zp;
                                            img.addEventListener('click', function() {
                                                window.open('/api/fs/file?path=' + encodeURIComponent(zp));
                                            });
                                            img.addEventListener('error', function() {
                                                var err = node.querySelector('.zk-err');
                                                if (err) { err.style.display = 'block'; err.textContent = '图片加载失败: ' + zp; }
                                                if (img.parentNode === node) node.removeChild(img);
                                            });
                                        }
                                    })(nodes[k]);
                                }
                            }, 0);
                        }
                    }
                    if (tool === 'read') {
                        if (data.multi && data.files) {
                            // 多文件读取
                            var lines = [];
                            for (var fi = 0; fi < data.files.length; fi++) {
                                var fr = data.files[fi];
                                if (fr.error) {
                                    lines.push('❌ ' + fr.path + '：' + fr.error);
                                } else if (fr.cached) {
                                    // 【重复读拦截】文件未变更且已读过：不回正文，提示模型复用上下文
                                    lines.push('🔁 ' + fr.path + '：' + (fr.note || '【重复读拦截】该文件已读过且未变更，请直接使用上下文中已有内容；确需重读请传 force: true。'));
                                } else {
                                    lines.push('📄 ' + fr.path + '（' + fr.meta.size + ' 字节）' + (fr.truncated ? '，内容过长已截断' : '') + '\n' + fr.content);
                                }
                            }
                            msg = '已读取 ' + data.files.length + ' 个文件：\n\n' + lines.join('\n\n---\n\n');
                        } else if (data.cached) {
                            msg = '🔁 ' + data.path + '：' + (data.note || '【重复读拦截】该文件已读过且未变更，请直接使用上下文中已有内容；确需重读请传 force: true。');
                        } else {
                            msg = '已读取 ' + data.path + '（' + data.meta.size + ' 字节）' + (data.truncated ? '，内容过长已截断' : '') + '\n' + (data.content || '');
                        }
                    } else if (tool === 'write') {
                        if (data.multi && data.files) {
                            // 多文件写入
                            var wlines = [];
                            for (var wi = 0; wi < data.files.length; wi++) {
                                var wr = data.files[wi];
                                if (wr.error) {
                                    wlines.push('❌ ' + wr.path + '：' + wr.error);
                                } else {
                                    wlines.push('✅ ' + wr.path + '（' + wr.size + ' 字节）' + (wr.backup ? '，已备份原文件' : ''));
                                }
                            }
                            msg = '已写入 ' + data.files.length + ' 个文件：\n' + wlines.join('\n');
                        } else {
                            msg = '已写入 ' + data.path + '（' + data.size + ' 字节）' + (data.backup ? '，已备份原文件' : '');
                        }
                    } else if (tool === 'run') {
                        // 【2026-12-02 bravo#2 语义结构化】run_code 渲染去情感化（课题池 bravo#2/锐评P0表#2）：
                        // ① 删除「✅运行成功/❌运行失败」形容词——外层 success:true 表示「执行层成功」（命令
                        //    已执行完、结果已回传），与命令业务退出码无必然联系（findstr 无命中 exit 1 属正常
                        //    业务结果），旧版「success:true + ❌运行失败」同框自相矛盾；成功与否由 exit_code 说话。
                        // ② 失败分支不再只渲染 stderr 丢 stdout：stdout 与 stderr 同为命令产物（如 LOCK_EXISTS
                        //    检查 stdout 有证据、exit 1，旧渲染把证据整段吞掉），两者按有则输出。
                        if (data.multi && data.runs) {
                            // 多段运行
                            var rlines = [];
                            for (var ri = 0; ri < data.runs.length; ri++) {
                                var rr = data.runs[ri];
                                var rOut = (rr.stdout || '').trim();
                                var rErr = (rr.stderr || '').trim();
                                if (rr.timeout) {
                                    rlines.push('⏱️ 第' + (ri + 1) + '段超时' + (rErr ? '\n错误：\n' + rErr : ''));
                                } else {
                                    rlines.push('第' + (ri + 1) + '段（exit_code=' + rr.exit_code + '）'
                                        + (rOut ? '\nstdout：\n' + rOut : '')
                                        + (rErr ? '\nstderr：\n' + rErr : ''));
                                }
                            }
                            msg = '已运行 ' + data.runs.length + ' 段代码：\n\n' + rlines.join('\n\n---\n\n');
                        } else {
                            var out = (data.stdout || '').trim();
                            var err = (data.stderr || '').trim();
                            if (data.timeout) {
                                msg = '⏱️ 超时' + (err ? '\n错误：\n' + err : '');
                            } else {
                                msg = '（exit_code=' + data.exit_code + '）'
                                    + (out ? '\nstdout：\n' + out : '')
                                    + (err ? '\nstderr：\n' + err : '');
                            }
                        }
                    } else if (tool === 'read_lines') {
                        // 后端返回: lines 为字符串数组("12: 内容"), total_lines, start/end
                        // num_only 模式: 只有 total_lines, 无 lines 字段
                        if (data.multi && data.files) {
                            var rlLines = [];
                            for (var rli = 0; rli < data.files.length; rli++) {
                                var rf = data.files[rli];
                                if (rf.error) {
                                    rlLines.push('❌ ' + rf.path + '：' + rf.error);
                                } else if (rf.cached) {
                                    // 【重复读拦截】文件未变更且已读过
                                    rlLines.push('🔁 ' + rf.path + '：' + (rf.note || '【重复读拦截】该文件已读过且未变更，请直接使用上下文中已有内容；确需重读请传 force: true。'));
                                } else if (rf.lines) {
                                    rlLines.push('📄 ' + rf.path + '（共 ' + rf.total_lines + ' 行）\n  ' + rf.lines.join('\n  '));
                                } else {
                                    rlLines.push('📄 ' + rf.path + '（共 ' + rf.total_lines + ' 行）');
                                }
                            }
                            msg = '已读取 ' + data.files.length + ' 个文件：\n\n' + rlLines.join('\n\n---\n\n');
                        } else if (data.cached) {
                            msg = '🔁 ' + data.path + '：' + (data.note || '【重复读拦截】该文件已读过且未变更，请直接使用上下文中已有内容；确需重读请传 force: true。');
                        } else {
                            var base = '📄 ' + data.path + '（共 ' + data.total_lines + ' 行）';
                            if (data.lines) {
                                msg = base + '，第 ' + data.start + '–' + data.end + ' 行：\n  ' + data.lines.join('\n  ');
                            } else {
                                msg = base;
                            }
                        }
                        // 【缓存优化】已读清单不再附加到工具结果（历史消息保持稳定，见 _getTrackedHintsTail）
                    } else if (tool === 'net') {
                        if (data.multi && data.pages) {
                            var nlines = [];
                            for (var pi = 0; pi < data.pages.length; pi++) {
                                var pr = data.pages[pi];
                                if (pr.error) {
                                    nlines.push('❌ ' + pr.url + '：' + pr.error);
                                } else {
                                    nlines.push('🌐 ' + pr.url + (pr.final_url && pr.final_url !== pr.url ? '（→' + pr.final_url + '）' : '') + (pr.title ? '｜' + pr.title : '') + (pr.truncated ? '，内容过长已截断' : '') + '\n' + pr.content);
                                }
                            }
                            msg = '已抓取 ' + data.pages.length + ' 个网页：\n\n' + nlines.join('\n\n---\n\n');
                        } else {
                            if (data.error) {
                                msg = '❌ ' + data.url + '：' + data.error;
                            } else {
                                msg = '🌐 ' + data.url + (data.final_url && data.final_url !== data.url ? '（→' + data.final_url + '）' : '') + (data.title ? '｜' + data.title : '') + (data.truncated ? '，内容过长已截断' : '') + '\n' + (data.content || '');
                            }
                        }
                    }
                    if (tool === 'git_save') {
                        var steps = data.steps || [];
                        var sLines = [];
                        for (var si = 0; si < steps.length; si++) {
                            var st = steps[si];
                            var sIcon = st.exit_code === 0 ? '✅' : '❌';
                            var sDetail = st.stdout || st.stderr || '';
                            sLines.push(sIcon + ' ' + st.step + (sDetail ? '：' + sDetail : ''));
                        }
                        var gIcon = data.nothing_to_commit ? 'ℹ️' : '📦';
                        msg = gIcon + ' Git保存完成' + (data.nothing_to_commit ? '（没有变更需要提交）' : '') + '\n' +
                              '提交信息：' + data.message + '\n' +
                              (data.last_commit ? '最近提交：' + data.last_commit + '\n' : '') +
                              (data.status ? '变更摘要：\n' + data.status + '\n' : '') +
                              '\n步骤详情：\n' + sLines.join('\n');
                    }
                    if (tool === 'project_record') {
                        // 后端返回: list/search 返回 records(纯名字数组), read 返回 records 或单条 name+content,
                        // write 返回 name+size, append 只返回 name, delete 只返回 name
                        var action = data.action;
                        // A3 消息层缺陷修复：后端缺 action 字段时按返回数据字段推断，防止误落 list 分支报「记录为空」
                        if (!action) {
                            if (data.bytes_written !== undefined) action = 'append';
                            else if (data.size !== undefined) action = 'write';
                            else if (data.content !== undefined || data.multi) action = 'read';
                            else action = 'list';
                        }
                        if (action === 'list') {
                            var recs = data.records || [];
                            if (recs.length === 0) {
                                msg = '📝 项目记录为空（暂无记录）';
                            } else {
                                var rLines = [];
                                for (var ri = 0; ri < recs.length; ri++) {
                                    rLines.push((ri+1) + '. ' + recs[ri]);
                                }
                                msg = '📝 项目记录（共 ' + recs.length + ' 条）：\n' + rLines.join('\n');
                            }
                        } else if (action === 'read') {
                            if (data.multi && data.records) {
                                var fLines = [];
                                for (var fi = 0; fi < data.records.length; fi++) {
                                    var fr = data.records[fi];
                                    if (fr.error) {
                                        fLines.push('❌ ' + fr.name + '：' + fr.error);
                                    } else {
                                        fLines.push('📄 ' + fr.name + '\n' + fr.content);
                                    }
                                }
                                msg = '已读取 ' + data.records.length + ' 条记录：\n\n' + fLines.join('\n\n---\n\n');
                            } else {
                                msg = '📄 ' + data.name + '\n' + (data.content || '');
                            }
                        } else if (action === 'write') {
                            msg = '✅ 已写入记录「' + data.name + '」（' + data.size + ' 字节）';
                        } else if (action === 'append') {
                            msg = '✅ 已追加内容到记录「' + data.name + '」';
                        } else if (action === 'search') {
                            var matches = data.records || [];
                            if (matches.length === 0) {
                                msg = '🔍 未找到包含「' + data.keyword + '」的记录';
                            } else {
                                msg = '🔍 搜索「' + data.keyword + '」找到 ' + matches.length + ' 条记录：\n' + matches.map(function(m, i) { return (i+1) + '. ' + m; }).join('\n');
                            }
                        } else if (action === 'delete') {
                            msg = '🗑️ 已删除记录「' + data.name + '」';
                        }
                    }
                    if (tool === 'wait') {
                        msg = '⏳ 已等待 ' + data.actual + ' 秒（请求 ' + data.seconds + ' 秒）';
                    }
                    if (tool === 'schedule') {
                        msg = data.message || '定时任务操作完成';
                    }
                    if (tool === 'search_chat') {
                        var results = data.results || [];
                        if (results.length === 0) {
                            msg = '🔍 搜索「' + (data.keywords || []).join(', ') + '」未找到匹配结果（搜索了 ' + data.sessions_searched + ' 个窗口）';
                        } else {
                            var sLines = [];
                            for (var si = 0; si < results.length; si++) {
                                var sr = results[si];
                                sLines.push('📌 [' + sr.session_id + '] ' + sr.title + '（' + sr.match_count + ' 处匹配）');
                                for (var mi = 0; mi < sr.matches.length; mi++) {
                                    var m = sr.matches[mi];
                                    var roleLabel = m.role === 'user' ? '👤' : (m.role === 'assistant' ? '🤖' : '⚙️');
                                    sLines.push('  ' + roleLabel + ' ' + (m.snippet || ''));
                                }
                            }
                            var roleFilter = data.role ? '，角色=' + data.role : '';
                            msg = '🔍 搜索「' + (data.keywords || []).join(', ') + '」（' + data.match_mode + '模式' + roleFilter + '）找到 ' + data.total_matches + ' 处匹配，涉及 ' + data.sessions_matched + '/' + data.sessions_searched + ' 个窗口：\n\n' + sLines.join('\n');
                        }
                    }
                    if (tool === 'recent_questions') {
                        var qList = data.questions || [];
                        var kwLabel = '';
                        if (data.keyword) {
                            kwLabel = '，关键字: 「' + data.keyword + '」' + (data.regex ? '(正则)' : '');
                        }
                        if (qList.length === 0) {
                            msg = '🔍 近期没有找到有效的用户问题（共搜索 ' + data.sessions_searched + ' 个窗口，过滤噪音: ' + data.filter_noise + kwLabel + '）';
                        } else {
                            var qLines = [];
                            for (var qi = 0; qi < qList.length; qi++) {
                                var q = qList[qi];
                                qLines.push((qi+1) + '. [' + q.session_id + '] ' + q.session_title + '\n   ' + (q.content || '').substring(0, 300));
                            }
                            var pageMsg = '';
                            if (data.has_more) { pageMsg = '\n\n👉 还有更多，使用 offset=' + data.next_offset + ' 查看下一页'; }
                            msg = '🔍 近期 ' + data.returned + ' 条用户问题（共 ' + data.total_found + ' 条，过滤噪音: ' + data.filter_noise + kwLabel + '）：\n\n' + qLines.join('\n\n') + pageMsg;
                        }
                    }

                    if (tool === 'query_answers') {
                        var aList = data.results || [];
                        var kwLabel2 = '';
                        if (data.keyword) {
                            kwLabel2 = '，关键字: 「' + data.keyword + '」' + (data.regex ? '(正则)' : '');
                        }
                        if (aList.length === 0) {
                            msg = '🔍 未找到匹配「' + data.keyword + '」的问答记录' + kwLabel2;
                        } else {
                            var aLines = [];
                            for (var ai = 0; ai < aList.length; ai++) {
                                var a = aList[ai];
                                var qText = a.question ? '\n   📝 问: ' + (a.question || '').substring(0, 200) : '';
                                var aText = (a.answer || '').substring(0, 500);
                                aLines.push((ai+1) + '. [' + a.session_id + '] ' + a.session_title + qText + '\n   💬 答: ' + aText);
                            }
                            var aPageMsg = '';
                            if (data.has_more) { aPageMsg = '\n\n👉 还有更多，使用 offset=' + data.next_offset + ' 查看下一页'; }
                            msg = '🔍 查询到 ' + data.returned + ' 条问答（共 ' + data.total_found + ' 条' + kwLabel2 + '）：\n\n' + aLines.join('\n\n') + aPageMsg;
                        }
                    }

                    if (tool === 'chat_context') {
                        var cAction = data.action || 'read';
                        if (cAction === 'read') {
                            var cResults = data.results || [];
                            var cLines = [];
                            for (var ci = 0; ci < cResults.length; ci++) {
                                var cr = cResults[ci];
                                cLines.push('📌 [' + cr.session_id + '] ' + cr.title + '（' + cr.count + ' 条消息）');
                                for (var cj = 0; cj < cr.messages.length; cj++) {
                                    var cm = cr.messages[cj];
                                    var cLabel = cm.role === 'user' ? '👤' : (cm.role === 'assistant' ? '🤖' : '⚙️');
                                    cLines.push('  ' + cLabel + ' [' + cm.id + '] ' + (cm.content || '').substring(0, 200));
                                }
                            }
                            msg = '📋 读取 ' + data.sessions + ' 个窗口的上下文：\n\n' + cLines.join('\n');
                        } else if (cAction === 'insert' || cAction === 'append') {
                            var iResults = data.results || [];
                            var iLines = [];
                            for (var ii = 0; ii < iResults.length; ii++) {
                                var ir = iResults[ii];
                                iLines.push('✅ [' + ir.session_id + '] 插入了 ' + ir.count + ' 条消息');
                            }
                            msg = '✅ 向 ' + data.sessions + ' 个窗口插入了消息：\n' + iLines.join('\n');
                        } else if (cAction === 'update') {
                            msg = '✅ 已更新消息 [id=' + data.message_id + ']，影响 ' + data.updated + ' 行';
                        } else if (cAction === 'delete') {
                            msg = '🗑️ 已删除：' + (typeof data.deleted === 'string' ? data.deleted : (data.deleted + ' 条消息'));
                        }
                    }
                    if (tool === 'chat_summary') {
                        var sumAction = data.action || 'generate';
                        if (sumAction === 'generate') {
                            var gResults = data.results || [];
                            var gLines = [];
                            for (var gi = 0; gi < gResults.length; gi++) {
                                var gr = gResults[gi];
                                gLines.push('📌 [' + gr.session_id + '] ' + gr.title + '（模型: ' + gr.model_id + '）');
                                gLines.push('  消息数: ' + gr.total_messages + '（用户 ' + gr.user_messages + ' / 助手 ' + gr.assistant_messages + '）');
                                if (gr.existing_summary) {
                                    var es = gr.existing_summary;
                                    gLines.push('  已有摘要: ' + (es.summary || es).substring(0, 150) + '...');
                                } else {
                                    gLines.push('  已有摘要: 无');
                                }
                                for (var gj = 0; gj < gr.messages.length; gj++) {
                                    var gm = gr.messages[gj];
                                    var gLabel = gm.role === 'user' ? '👤' : (gm.role === 'assistant' ? '🤖' : '⚙️');
                                    gLines.push('  ' + gLabel + ' ' + (gm.content || '').substring(0, 300));
                                }
                            }
                            msg = '📝 获取 ' + data.sessions + ' 个窗口的对话内容（供生成摘要）：\n\n' + gLines.join('\n') + '\n\n💡 提示: ' + (data.hint || '');
                        } else if (sumAction === 'save') {
                            var sResults = data.results || [];
                            msg = '✅ 已保存 ' + data.saved_count + ' 个窗口的摘要';
                        } else if (sumAction === 'read') {
                            var rResults = data.results || [];
                            var rLines = [];
                            for (var ri = 0; ri < rResults.length; ri++) {
                                var rr = rResults[ri];
                                if (rr.summary) {
                                    rLines.push('📌 [' + rr.session_id + '] ' + (rr.title || '') + '\n' + rr.summary);
                                } else {
                                    rLines.push('📌 [' + rr.session_id + '] 无摘要');
                                }
                            }
                            msg = '📋 已保存的摘要：\n\n' + rLines.join('\n\n---\n\n');
                        } else if (sumAction === 'list') {
                            var lSummaries = data.summaries || [];
                            if (lSummaries.length === 0) {
                                msg = '📝 暂无已保存的摘要';
                            } else {
                                var lLines = [];
                                for (var li = 0; li < lSummaries.length; li++) {
                                    var ls = lSummaries[li];
                                    lLines.push((li+1) + '. [' + ls.session_id + '] ' + ls.title + '：' + ls.summary_preview + '...');
                                }
                                msg = '📝 已保存的摘要（共 ' + data.count + ' 条）：\n' + lLines.join('\n');
                            }
                        } else if (sumAction === 'delete') {
                            msg = '🗑️ 已删除 ' + data.deleted + ' 个摘要';
                        }
                    }
                    if (tool === 'task_list') {
                        msg = data.message || '任务清单操作完成';
                        // Build rich HTML if we have list data
                        if (data.list || (data.lists && data.lists.length > 0)) {
                            var html = self._renderTaskListHtml(data);
                            if (html) {
                                return { success: true, message: msg, html: html, tool: tool, data: data };
                            }
                        }
                    }
                    if (tool === 'monitor') {
                        msg = data.message || '监控操作完成';
                    }
                    if (tool === 'diff_preview') {
                        if (data.diff) {
                            msg = '📝 Git 差异' + (data.staged ? '（暂存区）' : '（工作区）') + (data.file ? '｜文件: ' + data.file : '') + '\n' +
                                  '变更统计: ' + data.stats + '\n\n' + data.diff;
                        } else {
                            msg = '✅ 没有未提交的变更' + (data.staged ? '（暂存区干净）' : '（工作区干净）');
                        }
                    }
                    if (tool === 'git_log') {
                        var commits = data.commits || [];
                        if (commits.length === 0) {
                            msg = '📝 没有提交记录';
                        } else {
                            msg = '📝 Git 提交历史（最近 ' + commits.length + ' 条）：\n\n' + data.formatted;
                        }
                    }
                    if (tool === 'code_outline') {
                        var outlines = data.outlines || [];
                        if (outlines.length === 0) {
                            msg = '📋 未能提取代码结构';
                        } else {
                            msg = data.formatted || '📋 代码结构分析完成';
                        }
                    }
                    if (tool === 'move_file') {
                        var mResults = data.results || [];
                        var mLines = [];
                        for (var mi = 0; mi < mResults.length; mi++) {
                            var mr = mResults[mi];
                            if (mr.ok) {
                                mLines.push('  ✅ ' + mr.src + ' → ' + mr.dst);
                            } else {
                                mLines.push('  ❌ ' + mr.src + ' → ' + (mr.error || '失败'));
                            }
                        }
                        msg = '📦 移动完成：' + data.ok_count + '/' + data.total + ' 成功\n' + mLines.join('\n');
                    }
                    if (tool === 'switch_port') {
                        msg = data.message || '端口切换完成';
                    }
                    // ===== 生图/生视频完成：自动上 Kite 画布节点 =====
                    if (data && data.ok) {
                        var canvasApi = (typeof window !== 'undefined' && window.KiteCanvas) ? window.KiteCanvas : null;
                        // 图片（文生图/图生图）
                        if (tool === 'image_gen' && canvasApi && canvasApi.addImageNode) {
                            var imgUrl = data.url || (data.result && data.result.url) || (data.data && data.data.url) || '';
                            if (imgUrl) {
                                try {
                                    canvasApi.addImageNode({
                                        url: imgUrl,
                                        prompt: (payload && (payload.prompt || payload.desc)) || '',
                                        connectToChat: payload._chat_id || self.currentChatId || null
                                    });
                                } catch (e) { /* 画布异常不影响主流程 */ }
                            }
                        }
                        // 3D 模型：自动加载到工作台查看器
                        if (tool === 'model_3d_gen') {
                            var _m3d = data.model_url || data.url || (data.result && (data.result.model_url || data.result.url)) || (data.data && data.data.url) || '';
                            if (_m3d && window.WB3DViewer) {
                                try { window.WB3DViewer.load(_m3d); } catch (e) { /* 查看器异常不影响主流程 */ }
                            }
                        }
                        // 视频（文生视频）
                        if (tool === 'video_gen' && canvasApi && canvasApi.addVideoNode) {
                            var vArr = data.videos || (data.result && data.result.videos) || [];
                            if (vArr && vArr.length) {
                                for (var _vi = 0; _vi < vArr.length; _vi++) {
                                    try {
                                        canvasApi.addVideoNode({
                                            url: vArr[_vi].url || vArr[_vi],
                                            prompt: (payload && payload.prompt) || '',
                                            connectToChat: payload._chat_id || self.currentChatId || null
                                        });
                                    } catch (e2) { /* 忽略 */ }
                                }
                            }
                        }
                    }
                    // ===== 内置浏览器：截图回读并内嵌展示（file 动作读 base64 → data URL） =====
                    if (tool === 'browser_control') {
                        var _shot = data.screenshot || '';
                        var _shotErr = data.shot_error || '';
                        var _bUrl = data.url || '';
                        var _bTitle = data.title || '';
                        var _buildShotHtml = function (_b64) {
                            var _h = '';
                            if (_bUrl) _h += '<div class="tool-bc-meta" style="margin-bottom:6px;font-size:12px;opacity:.75;">🌐 ' + self.escapeHtml(_bTitle) + ' — ' + self.escapeHtml(_bUrl) + '</div>';
                            if (_b64) {
                                _h += '<img src="data:image/png;base64,' + _b64 + '" style="max-width:100%;border-radius:6px;border:1px solid rgba(128,128,128,.35);display:block;" alt="页面截图">';
                            } else if (_shotErr) {
                                _h += '<div style="color:#e8a13a;">⚠️ 截图失败：' + self.escapeHtml(_shotErr) + '</div>';
                            }
                            return _h;
                        };
                        if (_shot) {
                            return fetch('/api/tools/browser_control', {
                                method: 'POST',
                                headers: { 'Content-Type': 'application/json' },
                                body: JSON.stringify({ action: 'file', path: _shot, _chat_id: payload._chat_id })
                            }).then(function (r) { return r.json(); }).then(function (_d) {
                                return {
                                    success: true,
                                    message: (_bTitle ? _bTitle + ' — ' : '') + _bUrl,
                                    html: _buildShotHtml((_d && _d.b64) || ''),
                                    tool: tool,
                                    data: data
                                };
                            }).catch(function () {
                                // file 回读失败时降级为纯文本，不让整条结果报错
                                return { success: true, message: (_bTitle ? _bTitle + ' — ' : '') + _bUrl, tool: tool, data: data };
                            });
                        }
                        // 无截图的动作（content/eval/tabs/close 等）
                        var _bcMsg = data.message || '';
                        if (data.text) _bcMsg = (_bTitle ? _bTitle + ' — ' : '') + _bUrl + '\n\n' + data.text;
                        if (data.tabs) {
                            var _tLines = [];
                            for (var _ti = 0; _ti < data.tabs.length; _ti++) _tLines.push((_ti + 1) + '. ' + data.tabs[_ti].title + ' — ' + data.tabs[_ti].url);
                            _bcMsg = '已打开 ' + data.tabs.length + ' 个标签页：\n' + _tLines.join('\n');
                        }
                        if (data.result !== undefined) _bcMsg = String(data.result);
                        msg = _bcMsg || (_bTitle ? _bTitle + ' — ' : '') + _bUrl;
                        // ===== 浏览器面板：tabs / close 等动作以卡片形式展示当前标签状态 =====
                        // ===== 帖子跟踪：track_save / track_note 结果卡片 =====
                        if (data.record) {
                            var _tk = '<div class="tool-bc-panel" style="border:1px solid rgba(128,128,128,.3);border-radius:8px;padding:10px;margin-top:4px;">';
                            _tk += '<div style="font-weight:600;font-size:13px;margin-bottom:6px;">📌 已沉淀长期跟踪记录</div>';
                            _tk += '<div style="font-size:12px;opacity:.85;">记录文件：' + self.escapeHtml(String(data.record).split(/[\\\\/]/).pop()) + '</div>';
                            if (_bUrl) _tk += '<div style="font-size:12px;opacity:.75;">URL：' + self.escapeHtml(_bUrl) + '</div>';
                            if (data.title) _tk += '<div style="font-size:12px;opacity:.75;">标题：' + self.escapeHtml(data.title) + '</div>';
                            _tk += '<div style="font-size:12px;opacity:.6;margin-top:4px;">后续对话可通过 project_record 读取该记录，对比帖子变化。</div></div>';
                            return { success: true, message: msg, html: _tk, tool: tool, data: data };
                        }
                        if (data.tabs) {
                            var _panel = '<div class="tool-bc-panel" style="border:1px solid rgba(128,128,128,.3);border-radius:8px;padding:10px;margin-top:4px;">';
                            _panel += '<div style="font-weight:600;font-size:13px;margin-bottom:6px;">🖥️ 内置浏览器 · ' + data.tabs.length + ' 个标签页</div>';
                            for (var _pj = 0; _pj < data.tabs.length; _pj++) {
                                var _t = data.tabs[_pj];
                                _panel += '<div style="font-size:12px;padding:4px 6px;border-radius:5px;' + (_t.active ? 'background:rgba(80,150,255,.15);font-weight:600;' : 'opacity:.8;') + '">'
                                    + (_t.active ? '📍 ' : '　 ') + (_pj + 1) + '. ' + self.escapeHtml(_t.title || '(无标题)')
                                    + '<br><span style="opacity:.7;margin-left:1.4em;">' + self.escapeHtml(_t.url) + '</span></div>';
                            }
                            _panel += '</div>';
                            return { success: true, message: msg, html: _panel, tool: tool, data: data };
                        }
                    }
                    return { success: true, message: msg, tool: tool, data: data };
                }
                return { success: false, message: (data && data.error) ? (label + '失败：' + data.error) : (label + '失败'), tool: tool, data: data || {} };
            }).catch(function(err) {
                clearTimeout(_timer);
                if (err && err.name === 'AbortError') {
                    return { success: false, message: label + '执行超过 ' + Math.round(_timeoutMs / 60000) + ' 分钟未返回，前端已断开等待（后端可能仍在执行）。建议把大任务拆小分步推进。', tool: tool };
                }
                return { success: false, message: label + '请求失败：' + err.message, tool: tool };
            });
        },

        // ===== 判断是否为终止型工具（调用后结束循环） =====
        isTerminal: function(name) {
            return name === 'task_complete';
        },

        // ===== 默认展开的工具白名单 =====
        // 只有此列表中的工具渲染时自动展开，其余默认折叠
        // task_complete 始终不可折叠（走单独渲染路径），无需列入
        _defaultExpanded: {
            'ask_user': true,
            'task_list': true,
            'browser_control': true
        },

        // ===== 工具显示名称映射 =====
        _toolLabels: {
            'task_complete': '任务结束',
            'read_file': '读取文件',
            'write_file': '写入文件',
            'run_code': '运行代码',
            'read_lines': '按行读取',
            'ask_user': '询问用户',
            'net': '联网',
            'git_save': 'Git保存',
            'project_record': '项目记录',
            'chat_manage': '对话管理',
            'wait': '等待',
            'schedule': '定时任务',
            'search_chat': '搜索对话',
            'recent_questions': '近期问题',
            'query_answers': '查询答案',
            'chat_context': '上下文管理',
            'chat_summary': '对话摘要',
            'monitor': '监控队列',
            'task_list': '任务清单',
            'replace_text': '替换文本',
            'tree_dir': '目录树',
            'list_dir': '列出目录',
            'find_files': '查找文件',
            'search_in_files': '搜索内容',
            'file_info': '文件信息',
            'diff_preview': '差异预览',
            'git_log': '提交历史',
            'code_outline': '代码结构',
            'move_file': '移动文件',
                        'send_email': '发送邮件',
            'regex_search': '正则搜索',
            'code_search': '代码检索',
            'work_order': '工单清单',
            'switch_port': '切换端口',
            'switch_tool_category': '切换分类',
            'browser_control': '内置浏览器',
            'get_tool_result': '取回存档',
            'long_plan': '长程计划',
            'plan_batch': '计划分批',
            'dispatch_swarm': '蜂群调度',
            'edit_file': '编辑文件',
            'append_file': '追加文件',
            'delete_file': '删除文件',
            'web_search': '网页搜索',
            'http_request': '网络请求',
            'unknown': '未知工具'
        },

        _toolLabel: function(name) {
            return this._toolLabels[name] || ('工具·' + name);
        },
});
