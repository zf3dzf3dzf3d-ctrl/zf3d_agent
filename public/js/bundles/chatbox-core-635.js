/* bundle_assets.py 生成（fix4 白屏税治理）：勿手改，改源文件后重跑 --apply */
/* ==== chatbox-04-message-render.js ==== */
﻿// ==== 拆分自 app-chatbox.js：设置消息内容（AI 用 Markdown + 代码高亮 + 复制按钮 + 选项按钮，其他用纯文本）_工具：查找本条用_刷新「查看答案」_标题 hover_新增 AI 回复_滚动到上一条/下_更新导航按钮 d_开始编辑用户消息 ====
Object.assign(App, {
        // ===== 设置消息内容（AI 用 Markdown + 代码高亮 + 复制按钮 + 选项按钮，其他用纯文本） =====
        // ===== 自验收表格兜底：DOM 级补 title（路径列 hover 显示完整文件名） =====
        _fixSelfCheckTableTitles: function(div) {
            try {
                div.querySelectorAll('table.sc-table').forEach(function(tb) {
                    var row = tb.querySelector('tbody tr');
                    if (!row) return;
                    var first = (row.querySelectorAll('td') || [])[0];
                    if (!first) return;
                    var txt = (first.textContent || '').trim();
                    // 含路径特征（/ 或 \ 或 .）才补，避免误伤普通表格
                    if (txt && /[\/\\.]/.test(txt)) {
                        first.setAttribute('title', txt);
                        if (!first.querySelector('.sc-path-txt')) {
                            var sp = document.createElement('span');
                            sp.className = 'sc-path-txt';
                            sp.textContent = txt;
                            first.textContent = '';
                            first.appendChild(sp);
                        }
                    }
                });
            } catch (e) { /* 忽略，不影响正常渲染 */ }
        },

        // ===== 审核报告折叠卡片（2026-10 展示优化：结论给人看，审证过程折叠收起） =====
        // 识别完成消息中的「—— 审核报告 ——」标记，报告区装进默认收起的 <details> 卡片；
        // 找不到标记 → 不做任何处理（与现状 100% 一致，零风险兜底）。
        // 解析在原始文本 text 上做（div 内已是 marked 渲染后的 HTML，按标记切原始文本最稳）；
        // 折叠卡片内文本一律先转义再包装，防 XSS。
        _foldSelfGateReport: function(div, text) {
            try {
                if (!text || typeof text !== 'string') return;
                var MARKS = ['—— 审核报告 ——', '—— 审官报告 ——', '【逐条核验清单】', '① 逐条核验清单']; // 兼容新旧标记及 AI 变体写法（历史消息可能是旧文案「审官报告」）
                var idx = -1;
                for (var mi = 0; mi < MARKS.length; mi++) { var t = text.indexOf(MARKS[mi]); if (t !== -1 && (idx === -1 || t < idx)) idx = t; }
                if (idx === -1) return; // 无标记：不动，走原渲染
                if (div.querySelector('.zf-sg-report')) return; // 防重复执行
                var reportTxt = text.slice(idx); // 报告区（含标记行到末尾）
                // 统计摘要：核验条数（数「→ 通过/不通过」），是否含待整改项
                var passN = (reportTxt.match(/→\s*通过/g) || []).length;
                var failN = (reportTxt.match(/→\s*不通过|未放行/g) || []).length;
                var hasIssue = failN > 0 || /【④ 问题定位】[\s\S]*?(?=\n【⑤|—— 改动摘要 ——|$)/.test(reportTxt) && !/【④ 问题定位】\s*\n?\s*无/.test(reportTxt);
                var badge = hasIssue
                    ? '<span class="zf-sg-badge zf-sg-warn">⚠ 含待整改项</span>'
                    : '<span class="zf-sg-badge zf-sg-ok">✓ 全部通过</span>';
                var summaryTxt = '审核报告（' + passN + ' 项核验' + (failN ? ' · ' + failN + ' 项不通过' : '') + '）';
                // 转义统一走 ZFMD.escapeHtml（全站唯一实现），ZFMD 未加载时才用本地兜底
                var esc = (window.ZFMD && ZFMD.escapeHtml) ? ZFMD.escapeHtml : (this._escapeHtml || function(s) { return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); });
                var card = document.createElement('details');
                card.className = 'zf-sg-report';
                var bodyDiv = document.createElement('div');
                bodyDiv.className = 'zf-sg-body md-body';
                // 报告内容用 marked 完整渲染（表格/粗体/列表均生效）；marked 不可用时兜底为转义纯文本
                // 报告内容统一走 App.renderMarkdown（内部即 ZFMD 全站唯一渲染：表格/粗体/列表全套）
                // 原「else if marked.parse 直调」分支已删除——那是第二套渲染实现，与统一方案冲突
                if (typeof this.renderMarkdown === 'function') {
                    var _rh = this.renderMarkdown(reportTxt);
                    bodyDiv.innerHTML = (_rh || '<pre>' + esc(reportTxt) + '</pre>');
                } else if (window.ZFMD) {
                    bodyDiv.innerHTML = ZFMD.render(reportTxt, { wrap: 'zfmd' }) || ('<pre>' + esc(reportTxt) + '</pre>');
                } else {
                    bodyDiv.innerHTML = '<pre>' + esc(reportTxt) + '</pre>';
                }
                card.innerHTML =
                    '<summary>' + esc('🛡️ ' + summaryTxt) + badge +
                    '<span class="zf-sg-copy" title="复制审核报告全文">📋</span></summary>';
                card.appendChild(bodyDiv);
                // 【v104 一键打开工作台】报告卡加橙色按钮（落盘为 md 后 WBFileViewer 打开）
                if (window.ZFWbOpen && ZFWbOpen.enhanceReport) ZFWbOpen.enhanceReport(reportTxt, card);
                // 复制按钮：复制报告原文（阻止 details 折叠切换）
                var copyEl = card.querySelector('.zf-sg-copy');
                copyEl.addEventListener('click', function(e) {
                    e.stopPropagation(); e.preventDefault();
                    var done = function() { copyEl.textContent = '✓'; setTimeout(function() { copyEl.textContent = '📋'; }, 1500); };
                    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(reportTxt).then(done, function() {});
                    else {
                        var ta = document.createElement('textarea'); ta.value = reportTxt;
                        ta.style.position = 'fixed'; ta.style.opacity = '0'; document.body.appendChild(ta);
                        ta.select(); try { document.execCommand('copy'); done(); } catch (err) {}
                        document.body.removeChild(ta);
                    }
                });
                // 关键一步：删掉 div 内「—— 审核报告 ——」及其之后的所有渲染内容（含该标记行本身，
                // 在原始 HTML 上按文本定位截断——marked 渲染后标记行通常是独立 <p>，取其前兄弟+自身全部移除）
                var html = div.innerHTML;
                var cut = -1, cs = ['审核报告', '审官报告'];
                for (var ci = 0; ci < cs.length; ci++) { var c = html.indexOf(cs[ci]); if (c !== -1 && (cut === -1 || c < cut)) cut = c; } // 兼容新旧标记
                if (cut === -1) return;
                // 向前找到包含它的块级元素起点，向后直接截断
                var before = html.slice(0, cut);
                var lastOpen = Math.max(before.lastIndexOf('<p'), before.lastIndexOf('<div'), before.lastIndexOf('<li'), before.lastIndexOf('<h'), before.lastIndexOf('<ul'), before.lastIndexOf('<ol'));
                if (lastOpen === -1) return;
                div.innerHTML = html.slice(0, lastOpen);
                div.appendChild(card);
                // 一次性注入样式（幂等）
                if (!document.getElementById('zf-sg-report-style')) {
                    var st = document.createElement('style');
                    st.id = 'zf-sg-report-style';
                    st.textContent = '.zf-sg-report{margin:8px 0;border:1px solid rgba(255,255,255,.06);border-radius:8px;background:rgba(8,10,14,.28);font-size:12px}' +
                        '.zf-sg-report summary{cursor:pointer;padding:6px 10px;user-select:none;color:#8fa3b8;font-weight:600;list-style:none}' +
                        '.zf-sg-report summary::before{content:"▸ ";}.zf-sg-report[open] summary::before{content:"▾ ";}' +
                        '.zf-sg-badge{margin-left:8px;font-weight:400;font-size:11px;padding:1px 8px;border-radius:10px}' +
                        '.zf-sg-ok{color:#6fe8a0;background:rgba(60,180,110,.15)}' +
                        '.zf-sg-warn{color:#f0a860;background:rgba(220,140,60,.15)}' +
                        '.zf-sg-copy{float:right;cursor:pointer;opacity:.6}.zf-sg-copy:hover{opacity:1}' +
                        '.zf-sg-body{margin:0;padding:8px 12px;max-height:420px;overflow:auto;word-break:break-word;color:#9aa8b8;line-height:1.6;font-family:inherit}' +
                        '.zf-sg-body table{border-collapse:collapse;margin:6px 0;max-width:100%}.zf-sg-body th,.zf-sg-body td{border:1px solid rgba(255,255,255,.12);padding:4px 8px;font-size:12px;text-align:left}.zf-sg-body th{background:rgba(255,255,255,.05)}';
                    document.head.appendChild(st);
                }
            } catch (e) { /* 解析失败兜底：保持原渲染不动 */ }
        },

        // 【v9 修复】剥掉注入的「当前项目上下文」包装块：
        // v8 后置格式：正文在前 + "\n\n【当前项目上下文】...\n---上下文结束---"
        // 旧版前置格式："【当前项目上下文】...\n---上下文结束---\n\n" + 正文
        _stripContextWrapper: function(text) {
            if (!text || typeof text !== 'string') return text || '';
            var t = text;
            var re = /\n*【当前项目上下文】[\s\S]*?-{2,}\s*上下文结束\s*-{2,}\n*/;
            if (t.indexOf('【当前项目上下文】') === 0) {
                // 前置包装：剥掉头部，保留正文
                t = t.replace(/^【当前项目上下文】[\s\S]*?---上下文结束---\s*/, '');
            } else {
                // 后置包装：剥掉尾部
                t = t.replace(re, '\n');
            }
            return t.trim() || text.trim();
        },

        // ===== 用户消息轻量行内 Markdown 渲染 =====
        // 统一走全站唯一渲染层 ZFMD.inline（行内码/*** / ** / * / ~~ / __ / _ 全套，
        // 内部先整体转义防 XSS，行内码先抽占位防代码内星号被误渲染），
        // 不解析链接/图片（用户提问里点链接风险大、收益小），与 AI 气泡同一套实现。
        _renderUserInlineMd: function(text) {
            if (!text) return '';
            if (window.ZFMD && ZFMD.inline) {
                try { return ZFMD.inline(String(text), { breaks: false }); } catch (e) {}
            }
            // 极端兜底：ZFMD 未加载时退回纯转义 + 换行
            var esc = this._escapeHtml || function(s) { return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); };
            return esc(String(text)).replace(/\n/g, '<br>');
        },

        setMsgContent: function(div, text, who) {
            if (who === 'ai' || who === 'ai-final') {
                // 【不降级】marked 未就绪 → 暂不渲染，记入队列等脚本恢复后一次性渲染完整样式（避免纯文本闪现）
                if (typeof marked === 'undefined') {
                    if (App._degradedMsgs) App._degradedMsgs.push({ el: div, text: text, who: who });
                    div.dataset.originalText = text;
                    if (App._armDegradedTimeout) App._armDegradedTimeout(); // 超时兜底：仅提示，不降级
                    return;
                }
                div.innerHTML = this.renderMarkdown(text);
                div.classList.add('md-body');
                this.enhanceCodeBlocks(div);
                this._fixSelfCheckTableTitles(div);
                this._foldSelfGateReport(div, text);
                this.renderClickableOptions(div);
                div.dataset.originalText = text;
                // 【v104 对话产出一键打开工作台】围栏代码块注入「打开工作台」按钮（md/txt/html 分流）
                if (window.ZFWbOpen && ZFWbOpen.enhance) ZFWbOpen.enhance(div, div.dataset.originalText);
                var aiCopyBtn = document.createElement('button');
                aiCopyBtn.className = 'msg-copy-btn msg-ai-copy-btn';
                aiCopyBtn.title = '复制答案';
                aiCopyBtn.setAttribute('aria-label', '复制答案');
                aiCopyBtn.innerHTML = '📋';
                aiCopyBtn.addEventListener('click', function(e) {
                    e.stopPropagation();
                    var copyText = div.dataset.originalText || text || '';
                    var copied = function() {
                        aiCopyBtn.innerHTML = '✓';
                        aiCopyBtn.classList.add('copied');
                        setTimeout(function() { aiCopyBtn.innerHTML = '📋'; aiCopyBtn.classList.remove('copied'); }, 1500);
                    };
                    var fallback = function() {
                        var ta = document.createElement('textarea'); ta.value = copyText;
                        ta.style.position = 'fixed'; ta.style.opacity = '0'; document.body.appendChild(ta);
                        ta.select(); try { document.execCommand('copy'); copied(); } catch (err) {}
                        document.body.removeChild(ta);
                    };
                    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(copyText).then(copied, fallback);
                    else fallback();
                });
                div.appendChild(aiCopyBtn);
            } else if (who === 'user') {
                // 用户消息：文本 + 复制按钮 + 编辑按钮（hover 时显示）
                // 【v9 修复】渲染前剥掉注入的「当前项目上下文」包装块（v8后置/旧版前置两种格式），
                // 防止排队出队/历史恢复/队列合并等路径把包装文本原样显示在用户气泡里。
                text = this._stripContextWrapper(text);
                div.dataset.originalText = text;
                div.dataset.msgTs = new Date().toTimeString().slice(0, 5); // 提问时间 HH:MM，供标题面板用
                div.innerHTML = '';
                var textSpan = document.createElement('span');
                textSpan.className = 'msg-user-text';
                textSpan.innerHTML = this._renderUserInlineMd(text);
                div.appendChild(textSpan);
                var copyBtn = document.createElement('button');
                copyBtn.className = 'msg-copy-btn';
                copyBtn.title = '复制消息（含图片）';
                copyBtn.innerHTML = '📋';
                copyBtn.addEventListener('click', function(e) {
                    e.stopPropagation();
                    var copyText = div.dataset.originalText || textSpan.textContent || '';
                    // 【带图复制】若本条气泡带图片缩略图，把原图 dataUrl 一起写入剪贴板
                    var imgs = div.querySelectorAll('.msg-user-imgs img');
                    var doFallback = function() {
                        var ta = document.createElement('textarea');
                        ta.value = copyText;
                        document.body.appendChild(ta);
                        ta.select();
                        document.execCommand('copy');
                        document.body.removeChild(ta);
                        copyBtn.innerHTML = '✓';
                        copyBtn.classList.add('copied');
                        setTimeout(function() {
                            copyBtn.innerHTML = '📋';
                            copyBtn.classList.remove('copied');
                        }, 1500);
                    };
                    if (imgs && imgs.length) {
                        var writeImgs = function() {
                            var chain = Promise.resolve();
                            imgs.forEach(function(im) {
                                chain = chain.then(function() {
                                    // 把 dataUrl 转成 PNG 位图写入剪贴板（粘贴后即是图片本身）
                                    return new Promise(function(resolve) {
                                        try {
                                            var i = new Image();
                                            i.onload = function() {
                                                try {
                                                    var cv = document.createElement('canvas');
                                                    cv.width = i.naturalWidth; cv.height = i.naturalHeight;
                                                    cv.getContext('2d').drawImage(i, 0, 0);
                                                    cv.toBlob(function(blob) {
                                                        if (blob && navigator.clipboard && window.ClipboardItem) {
                                                            navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })]).then(resolve, resolve);
                                                        } else resolve();
                                                    }, 'image/png');
                                                } catch (err2) { resolve(); }
                                            };
                                            i.onerror = resolve;
                                            i.src = im.src;
                                        } catch (err) { resolve(); }
                                    });
                                });
                            });
                            return chain;
                        };
                        var writeTextThenImgs = function() {
                            // 先写文本，再依次写图片（后者覆盖剪贴板，最终剪贴板为图片；文本优先级低于图片时保底有文本）
                            if (navigator.clipboard && navigator.clipboard.writeText) {
                                return navigator.clipboard.writeText(copyText).then(writeImgs).catch(writeImgs);
                            }
                            doFallback(); return Promise.resolve();
                        };
                        // 文本+图片一起复制：写入 (text/html + image/png)，粘贴时两者都有
                        (function() {
                            try {
                                if (navigator.clipboard && window.ClipboardItem) {
                                    writeImgs().then(function() {
                                        // 图片写入完成后再补一次「文本+图片」合并写入（若支持）
                                        try {
                                            var items = {};
                                            items['text/plain'] = new Blob([copyText], { type: 'text/plain' });
                                            // 保留最后一张图 png
                                            var last = imgs[imgs.length - 1];
                                            var i = new Image();
                                            i.onload = function() {
                                                try {
                                                    var cv = document.createElement('canvas');
                                                    cv.width = i.naturalWidth; cv.height = i.naturalHeight;
                                                    cv.getContext('2d').drawImage(i, 0, 0);
                                                    cv.toBlob(function(blob) {
                                                        if (blob) items['image/png'] = blob;
                                                        navigator.clipboard.write([new ClipboardItem(items)]).then(function() {
                                                            copyBtn.innerHTML = '✓';
                                                            copyBtn.classList.add('copied');
                                                            setTimeout(function() { copyBtn.innerHTML = '📋'; copyBtn.classList.remove('copied'); }, 1500);
                                                        }, function() {
                                                            // 合并写入失败 → 回退：文本+逐张图片
                                                            writeTextThenImgs().then(function() {
                                                                copyBtn.innerHTML = '✓'; copyBtn.classList.add('copied');
                                                                setTimeout(function() { copyBtn.innerHTML = '📋'; copyBtn.classList.remove('copied'); }, 1500);
                                                            });
                                                        });
                                                    }, 'image/png');
                                                } catch (err3) { writeTextThenImgs(); }
                                            };
                                            i.onerror = function() { writeTextThenImgs(); };
                                            i.src = last.src;
                                        } catch (err2) { writeTextThenImgs(); }
                                    });
                                } else {
                                    // 不支持 ClipboardItem → 至少把图片链接和文本一起复制
                                    var parts = [copyText];
                                    imgs.forEach(function(im) { parts.push(im.src); });
                                    copyText = parts.join('\n\n');
                                    doFallback();
                                }
                            } catch (err) { doFallback(); }
                        })();
                        return;
                    }
                    if (navigator.clipboard && navigator.clipboard.writeText) {
                        navigator.clipboard.writeText(copyText).then(function() {
                            copyBtn.innerHTML = '✓';
                            copyBtn.classList.add('copied');
                            setTimeout(function() {
                                copyBtn.innerHTML = '📋';
                                copyBtn.classList.remove('copied');
                            }, 1500);
                        });
                    } else {
                        doFallback();
                    }
                });
                div.appendChild(copyBtn);
                var editBtn = document.createElement('button');
                editBtn.className = 'msg-edit-btn';
                editBtn.title = '编辑消息';
                editBtn.innerHTML = '✏️';
                var self = this;
                editBtn.addEventListener('click', function(e) {
                    e.stopPropagation();
                    self.startEditUserMessage(div);
                });
                                div.appendChild(editBtn);

                // 删除按钮 - 回退到这一步（删除本条及之后所有消息/工具结果）
                var delBtn = document.createElement('button');
                delBtn.className = 'msg-del-btn';
                delBtn.title = '删除此消息及之后所有内容（回退）';
                delBtn.innerHTML = '🗑️';
                delBtn.addEventListener('click', function(e) {
                    e.stopPropagation();
                    self.deleteUserMessageFrom(div);
                });
                div.appendChild(delBtn);
                // 上下导航按钮 - hover 时显示
                var self2 = this;
                var prevBtn = document.createElement('button');
                prevBtn.className = 'msg-nav-prev';
                prevBtn.title = '上一条用户消息';
                prevBtn.innerHTML = '▲';
                prevBtn.style.transform = 'none';
                prevBtn.addEventListener('click', function(e) {
                    e.stopPropagation();
                    self2.scrollToUserMsg(div, -1);
                });
                div.appendChild(prevBtn);

                var nextBtn = document.createElement('button');
                nextBtn.className = 'msg-nav-next';
                nextBtn.title = '下一条用户消息';
                nextBtn.innerHTML = '▼';
                nextBtn.style.transform = 'none';
                nextBtn.addEventListener('click', function(e) {
                    e.stopPropagation();
                    self2.scrollToUserMsg(div, 1);
                });
                div.appendChild(nextBtn);

                // 初始化导航按钮 disabled 状态
                self2.updateNavBtnState(div);

                // 查看答案按钮 - 精确定位本条用户问题自己对应的 final 答案
                var vaBtn = document.createElement('button');
                vaBtn.className = 'view-answer-btn visible';
                vaBtn.innerHTML = '📄 查看答案';
                vaBtn.addEventListener('click', function(e) {
                    e.stopPropagation();
                    var body = div.closest('.chatbox-body');
                    if (!body) return;
                    var finalEl = self._findFinalAnswer(div);
                    if (finalEl) {
                        // 往上多留 90px，确保能看到答案开头
                        // 注意：offsetTop 相对 offsetParent 而非滚动容器，会滚偏；
                        // 用 getBoundingClientRect 换算出相对 .chatbox-body 的真实位置。
                        // 【2026-09 修复】定位前先等一帧并强制目标完成布局（读 offsetHeight
                        // 触发同步 reflow），防止目标在视口外/刚插入时高度为估算值，
                        // 导致定位到最后一个答案时滚动位置偏移。
                        requestAnimationFrame(function() {
                            try { void finalEl.offsetHeight; void body.scrollHeight; } catch (e) {}
                            var bTop = body.getBoundingClientRect().top;
                            var targetTop = finalEl.getBoundingClientRect().top - bTop + body.scrollTop - 90;
                            if (targetTop < 0) targetTop = 0;
                            var maxTop = body.scrollHeight - body.clientHeight;
                            if (targetTop > maxTop) targetTop = maxTop;
                            body.scrollTo({ top: targetTop, behavior: 'smooth' });
                        });
                    } else {
                        // 兜底：答案尚未生成
                        var oldHtml = vaBtn.innerHTML;
                        vaBtn.innerHTML = '⏳ 未出答案';
                        vaBtn.disabled = true;
                        setTimeout(function() {
                            vaBtn.innerHTML = oldHtml;
                            vaBtn.disabled = false;
                        }, 1500);
                    }
                });
                div._vaBtn = vaBtn;
                div.appendChild(vaBtn);
                self._refreshViewAnswerBtn(div);
            } else {
                div.textContent = text;
            }
        },

        // ===== 工具：查找本条用户问题自己对应的 final 答案 =====
        // 注意：普通 AI 回复只有 'ai' 类，'ai-final' 只加在整个对话最后一条总结上，
        // 所以不能只认 ai-final，否则会滚到最后一条答案去。
        // 正确做法：向下遍历到下一条用户消息为止，返回其中最后一条 AI 回复。
        _findFinalAnswer: function(userDiv) {
            var node = userDiv.nextElementSibling;
            var lastAi = null;
            while (node) {
                if (node.classList && node.classList.contains('msg')) {
                    if (node.classList.contains('user')) break; // 到下一条提问，结束
                    if (node.classList.contains('query-reminder')) break;
                    if (node.classList.contains('ai') || node.classList.contains('ai-final') || node.classList.contains('error')) {
                        lastAi = node; // 记住最后一条 AI 回复（跳过中间的工具/typing消息）
                    }
                }
                node = node.nextElementSibling;
            }
            return lastAi;
        },

        // ===== 刷新「查看答案」按钮显示状态：已出答案才显示 =====
        _refreshViewAnswerBtn: function(div) {
            var self = this;
            var btn = div._vaBtn;
            if (!btn) return;
            var hasAns = !!self._findFinalAnswer(div);
            if (hasAns) {
                btn.classList.add('visible');
                btn.disabled = false;
            } else {
                btn.classList.remove('visible');
                btn.disabled = true;
            }
        },

        // ===== 判断某条提问的任务状态：success / fail / replied / pending =====
        _getMsgTaskStatus: function(um, body) {
            // 从该提问向后扫到下一条提问之间，找 AI final 回复判断
            var node = um.nextElementSibling;
            var finalText = null, hasError = false;
            while (node) {
                if (node.classList && node.classList.contains('msg')) {
                    if (node.classList.contains('user')) break; // 下一条提问，结束
                    if ((node.classList.contains('ai') || node.classList.contains('ai-final'))) {
                        if (node.classList.contains('error') || node.dataset.error === '1') hasError = true;
                        var t = node.textContent || '';
                        if (t.trim()) finalText = t;
                    }
                }
                node = node.nextElementSibling;
            }
            if (hasError) return 'fail';
            if (finalText) {
                var head = finalText.replace(/^\s*[#*\s]*/, '').slice(0, 30);
                if (/^(✅|任务完成|任务成功)/.test(head)) return 'success';
                if (/^(❌|任务失败|运行失败)/.test(head)) return 'fail';
                return 'replied';
            }
            return 'pending';
        },

        // ===== 标题 hover/点击 面板：展示本对话所有用户提问，点击跳转 =====
        _showQuestionsPanel: function(box, titleEl, pinned) {
            var self = this;
            // 拖拽中不弹出面板
            if (self._boxDragging) return;
            self._hideQuestionsPanel(null);
            var body = box.querySelector('.chatbox-body');
            if (!body) return;
            /* 【懒渲染适配 2026-11-23】"全部提问"语义=全对话所有用户提问，真源在数据层。
               原实现 DOM 优先：懒渲染只渲尾部 100 条，超长对话面板列表残缺（只列窗口内的）。
               反转为 history 全量优先（fake 节点，状态数据层算），DOM 仅在 history 空时兜底。 */
            var chatRef = (self.chatBoxes || []).filter(function(c) { return c.el === box || (c.el && c.el.contains(box)); })[0]
                       || (self.chatBoxes || []).filter(function(c) { return box.__chatId && c.id === box.__chatId; })[0];
            var hist = chatRef && chatRef.history || [];
            var users = [];
            var stOverride = null; // fake 节点的数据层状态（_getMsgTaskStatus 依赖 nextElementSibling，fake 不适用）
            var qs = hist.filter(function(h) { return h.role === 'user' && String(h.content || '').trim(); });
            if (qs.length) {
                // 数据层状态：每条提问其后到下一条提问之间的第一条 assistant 回复文本前缀判态
                var _stOf = function(qIdx) {
                    var qi = hist.indexOf(qs[qIdx]);
                    for (var k = qi + 1; k < hist.length; k++) {
                        var h2 = hist[k];
                        if (h2.role === 'user') break;
                        if (h2.role === 'assistant') {
                            var t = String(h2.content || '').replace(/^\s*[#*\s]*/, '').slice(0, 30);
                            if (!t.trim()) continue;
                            if (/^(✅|任务完成|任务成功)/.test(t)) return 'success';
                            if (/^(❌|任务失败|运行失败)/.test(t)) return 'fail';
                            return 'replied';
                        }
                    }
                    return 'pending';
                };
                stOverride = {};
                users = qs.map(function(h, qi) {
                    var fake = document.createElement('div');
                    fake.className = 'msg user';
                    fake.dataset.originalText = h.content;
                    stOverride[qi] = _stOf(qi);
                    return fake;
                });
            } else {
                users = Array.prototype.slice.call(body.querySelectorAll('.msg.user'));
            }
            if (!users.length) return;
            var panel = document.createElement('div');
            panel.className = 'cbq-panel' + (pinned ? ' cbq-pinned' : '');
            // 兜底：应用主题为暗色时同步暗色样式（正常由 CSS html[data-theme="dark"] 生效）
            try {
                /* v30: Theme.current 已改为风格id，用 data-mode 判断明暗 */ if (window.Theme && document.documentElement.getAttribute('data-theme') === 'dark') panel.classList.add('cbq-dark');
                else if (document.documentElement.getAttribute('data-theme') === 'dark') panel.classList.add('cbq-dark');
            } catch (e) {}
            /* v31: 监听主题切换，实时同步 cbq-dark class（修复切换黑白主题已打开面板不跟随的问题） */
            try {
                document.addEventListener('themechange', panel.__zfThemeSync = function() {
                    var dark = document.documentElement.getAttribute('data-theme') === 'dark';
                    panel.classList.toggle('cbq-dark', dark);
                });
            } catch (e) {}
            panel.__pinned = !!pinned;
            var head = document.createElement('div');
            head.className = 'cbq-head';
            var headTitle = document.createElement('span');
            headTitle.textContent = '全部提问（' + users.length + '条）';
            // 统计完成率：✅成功 ❌失败 💬已回复 ⏳无结果
            var stats = { success: 0, fail: 0, replied: 0, pending: 0 };
            var STATUS_META = {
                success: { icon: '✅', label: '任务成功' },
                fail:    { icon: '❌', label: '任务失败' },
                replied: { icon: '💬', label: '已回复（非任务结果）' },
                pending: { icon: '⏳', label: '暂无结果' }
            };
            for (var s = 0; s < users.length; s++) {
                var _stS = stOverride ? stOverride[s] : self._getMsgTaskStatus(users[s], body);
                stats[_stS]++;
            }
            headTitle.title = '✅成功 ' + stats.success + '　❌失败 ' + stats.fail + '　💬已回复 ' + stats.replied + '　⏳无结果 ' + stats.pending;
            headTitle.textContent = '全部提问（' + users.length + '条 · ✅' + stats.success + ' ❌' + stats.fail +
                ' 💬' + stats.replied + ' ⏳' + stats.pending + '）';
            var closeBtn = document.createElement('button');
            closeBtn.className = 'cbq-close';
            closeBtn.textContent = '×';
            closeBtn.title = '收起';
            closeBtn.addEventListener('click', function(e) { e.stopPropagation(); self._hideQuestionsPanel(); });
            head.appendChild(headTitle);
            head.appendChild(closeBtn);
            panel.appendChild(head);
            for (var i = 0; i < users.length; i++) {
                (function(idx, um) {
                    var textNode = um.querySelector('.msg-user-text') || um;
                    var txt = (um.dataset.originalText || textNode.textContent || '').replace(/\s+/g, ' ').trim();
                    var item = document.createElement('div');
                    item.className = 'cbq-item';
                    var num = document.createElement('span');
                    num.className = 'cbq-num';
                    num.textContent = (idx + 1);
                    var txtEl = document.createElement('span');
                    txtEl.className = 'cbq-text';
                    // 标题面板正文：同样剥离上下文前缀，短截断
                    var clean = txt.replace(/【当前项目上下文】[\s\S]*?(?=【用户划选的文本】|$)/g, '')
                                   .replace(/【用户划选的文本】[\s\S]*?(?=[^【\n]|\n[^【]|$)/g, '')
                                   .replace(/\n{2,}/g, '\n').trim() || txt;
                    clean = clean.replace(/\n/g, ' ').replace(/\s+/g, ' ').trim();
                    txtEl.textContent = clean.length > 46 ? clean.slice(0, 46) + '…' : clean;
                    txtEl.title = txt;
                    // 任务状态图标（fake 节点用数据层预算状态）
                    var st = stOverride ? stOverride[idx] : self._getMsgTaskStatus(um, body);
                    var meta = STATUS_META[st] || STATUS_META.pending;
                    var stEl = document.createElement('span');
                    stEl.className = 'cbq-status st-' + st;
                    stEl.textContent = meta.icon;
                    stEl.title = meta.label;
                    item.appendChild(stEl);
                    // 提问时间（时:分）
                    if (um.dataset.msgTs) {
                        var timeEl = document.createElement('span');
                        timeEl.className = 'cbq-time';
                        timeEl.textContent = um.dataset.msgTs;
                        item.appendChild(timeEl);
                    }
                    var va = document.createElement('button');
                    va.className = 'cbq-va-btn';
                    va.textContent = '查看答案';
                    /* 【懒渲染适配 2026-11-23】fake 节点（数据层列表）不在 DOM，直接 _scrollToMsg
                       会因 getBoundingClientRect 全 0 滚到顶。先 ensureMsgVisible 按文本补载定位
                       到真实气泡，找不到（消息被彻底删除等）才退回原节点。 */
                    var _resolveUser = function() {
                        if (body.contains(um)) return um;
                        var key = String(um.dataset.originalText || '').replace(/\s+/g, '').slice(0, 24);
                        if (key && typeof App.ensureMsgVisible === 'function') {
                            var found = App.ensureMsgVisible(body, function(node) {
                                try {
                                    if (!node.classList || !node.classList.contains('user')) return false;
                                    return String(node.dataset.originalText || node.textContent || '').replace(/\s+/g, '').indexOf(key) !== -1;
                                } catch (eM) { return false; }
                            });
                            if (found) return found;
                        }
                        return um;
                    };
                    item.addEventListener('click', function(e) {
                        if (e.target === va) return;
                        self._scrollToMsg(body, _resolveUser());
                        self._hideQuestionsPanel(null);
                    });
                    va.addEventListener('click', function(e) {
                        e.stopPropagation();
                        var target = body.contains(um)
                            ? ((um._vaBtn && um._vaBtn.__answerEl) ? um._vaBtn.__answerEl : self._findNextFinalAnswer(um))
                            : null; // fake 节点无 DOM 后继可找，定位到提问本身
                        // 「查看答案」多往上偏移 90px，确保答案开头可见
                        self._scrollToMsg(body, target || _resolveUser(), 90);
                        self._hideQuestionsPanel(null);
                    });
                    item.appendChild(num);
                    item.appendChild(txtEl);
                    item.appendChild(va);
                    panel.appendChild(item);
                })(i, users[i]);
            }
            document.body.appendChild(panel);
            var rect = titleEl.getBoundingClientRect();
            var pw = panel.offsetWidth, ph = panel.offsetHeight;
            var left = Math.min(Math.max(8, rect.left), window.innerWidth - pw - 8);
            var top = rect.bottom + 6;
            if (top + ph > window.innerHeight - 8) {
                top = Math.max(8, window.innerHeight - 8 - ph);
            }
            panel.style.left = left + 'px';
            panel.style.top = top + 'px';
            this._cbqPanel = panel;
            panel.__titleEl = titleEl;
            var _p = panel;
            if (pinned) {
                // 固定面板：点击空白处关闭
                var onDocClick = function(e) {
                    if (_p.contains(e.target)) return;
                    if (titleEl.contains(e.target)) return;
                    self._hideQuestionsPanel();
                };
                setTimeout(function() { document.addEventListener('click', onDocClick, true); }, 0);
                panel.__docClickHandler = onDocClick;
            } else {
                panel.addEventListener('mouseenter', function() { self._cancelHidePanel(); });
                panel.addEventListener('mouseleave', function() {
                    if (self._cbqPanel === _p) self._scheduleHidePanel();
                });
            }
        },

        _findNextFinalAnswer: function(userMsg) {
            if (!userMsg || !userMsg.parentNode) return null;
            var el = userMsg.nextElementSibling;
            while (el) {
                if (el.classList.contains('ai-final')) return el;
                el = el.nextElementSibling;
            }
            return null;
        },

        _scrollToMsg: function(body, msgEl, extraOffset) {
            if (!msgEl || !body) return;
            var extra = extraOffset || 0; // 「查看答案」时传 90，往上多留一段
            // offsetTop 相对 offsetParent 而非滚动容器，嵌套时会滚偏；
            // 用 getBoundingClientRect 换算出相对 .chatbox-body 的真实位置
            var bTop = body.getBoundingClientRect().top;
            var targetTop = msgEl.getBoundingClientRect().top - bTop + body.scrollTop - 40 - extra;
            if (targetTop < 0) targetTop = 0;
            // 钳制到可滚动范围，保证最后一条答案也能完整聚焦到底
            var maxTop = body.scrollHeight - body.clientHeight;
            if (targetTop > maxTop) targetTop = maxTop;
            if (body.scrollTo) {
                body.scrollTo({ top: targetTop, behavior: 'smooth' });
            } else {
                body.scrollTop = targetTop;
            }
            msgEl.classList.remove('msg-nav-highlight');
            void msgEl.offsetWidth;
            msgEl.classList.add('msg-nav-highlight');
            setTimeout(function() { msgEl.classList.remove('msg-nav-highlight'); }, 2200);
        },

        _hideQuestionsPanel: function() {
            this._cancelHidePanel();
            var p = document.querySelector('.cbq-panel');
            if (p) {
                if (p.__docClickHandler) {
                    document.removeEventListener('click', p.__docClickHandler, true);
                }
                /* 【监听器泄漏收口 2026-11-23】面板注册的 themechange 同步监听一并移除；
                   原先只移除 docClickHandler，每次开关面板都在 document 上泄漏一个 themechange 监听 */
                if (p.__zfThemeSync) {
                    document.removeEventListener('themechange', p.__zfThemeSync);
                }
                p.remove();
            }
            this._cbqPanel = null;
        },

        _setQuestionsPanelDragging: function(dragging) {
            var panel = document.querySelector('.cbq-panel');
            if (!panel) return;
            if (dragging) {
                // 拖拽中：隐藏面板
                panel.style.visibility = 'hidden';
                panel.classList.remove('cbq-drag-hidden');
                panel.__dragHidden = true;
                return;
            }
            // 拖拽结束：
            // 1) 悬停面板（非固定）：直接收起，鼠标搭上标题才会重新弹出
            if (!panel.__pinned) {
                this._hideQuestionsPanel();
                return;
            }
            // 2) 固定面板：保持隐藏并重新定位跟随标题，鼠标搭上标题才恢复显示
            panel.classList.add('cbq-drag-hidden');
            panel.__dragHidden = true;
            if (panel.__titleEl) {
                var rect = panel.__titleEl.getBoundingClientRect();
                var pw = panel.offsetWidth, ph = panel.offsetHeight;
                var left = Math.min(Math.max(8, rect.left), window.innerWidth - pw - 8);
                var top = rect.bottom + 6;
                if (top + ph > window.innerHeight - 8) {
                    top = Math.max(8, window.innerHeight - 8 - ph);
                }
                panel.style.left = left + 'px';
                panel.style.top = top + 'px';
            }
        },

        _scheduleHidePanel: function() {
            var self = this;
            this._cancelHidePanel();
            this._cbqHideTimer = setTimeout(function() { self._hideQuestionsPanel(); }, 300);
        },

        _cancelHidePanel: function() {
            if (this._cbqHideTimer) { clearTimeout(this._cbqHideTimer); this._cbqHideTimer = null; }
        },

        // ===== 新增 AI 回复时刷新本用户消息的按钮状态 =====
        _refreshUserMsgBtns: function(container) {
            var self = this;
            var users = container.querySelectorAll('.msg.user');
            for (var i = 0; i < users.length; i++) {
                if (users[i]._vaBtn) self._refreshViewAnswerBtn(users[i]);
            }
        },
        // ===== 滚动到上一条/下一条用户消息 =====
        scrollToUserMsg: function(currentMsg, dir) {
            var self = this;
            var body = currentMsg.closest('.chatbox-body');
            if (!body) return;
            var userMsgs = Array.prototype.slice.call(body.querySelectorAll('.msg.user:not(.msg-editing)'));
            var idx = userMsgs.indexOf(currentMsg);
            if (idx === -1) {
                userMsgs = Array.prototype.slice.call(body.querySelectorAll('.msg.user'));
                idx = userMsgs.indexOf(currentMsg);
                if (idx === -1) return;
            }
            var targetIdx = idx + dir;
            if (targetIdx < 0 || targetIdx >= userMsgs.length) {
                // 【懒渲染兜底】目标可能仍在未渲染区间（早期消息未渲出）：dir<0 时用 ensureMsgVisible 补载定位
                if (dir < 0 && typeof App.ensureMsgVisible === 'function') {
                    var st = body._lazyHist;
                    if (st && st.renderable && st.head > 0) {
                        // renderable 序列中已渲染起点之前、最后一条 user 消息（即"上一条"的真实目标）
                        var _t = null, _tText = '';
                        for (var _r = st.head - 1; _r >= 0; _r--) {
                            if (st.renderable[_r].m.role === 'user') { _t = st.renderable[_r].m; break; }
                        }
                        if (_t) {
                            _tText = String(Array.isArray(_t.content) ? (_t.content[0] && _t.content[0].text || '') : (_t.content || ''));
                            st._via = 'nav\u00b7scrollToUserMsg';
                            var found = App.ensureMsgVisible(body, function(el) {
                                return el.classList.contains('user') && String(el.textContent || '').indexOf(_tText.substring(0, 30)) !== -1;
                            });
                            if (found) {
                                found.scrollIntoView({ behavior: 'smooth', block: 'center' });
                                self.updateNavBtnState(found);
                                found.classList.add('msg-nav-highlight');
                                setTimeout(function() { found.classList.remove('msg-nav-highlight'); }, 1200);
                                return;
                            }
                        }
                    }
                }
                return;
            }
            var target = userMsgs[targetIdx];
            target.scrollIntoView({ behavior: 'smooth', block: 'center' });
            self.updateNavBtnState(target);
            target.classList.add('msg-nav-highlight');
            setTimeout(function() {
                target.classList.remove('msg-nav-highlight');
            }, 1200);
        },

        // ===== 更新导航按钮 disabled 状态 =====
        updateNavBtnState: function(msgDiv) {
            var body = msgDiv.closest(".chatbox-body");
            if (!body) return;
            var userMsgs = Array.prototype.slice.call(body.querySelectorAll(".msg.user:not(.msg-editing)"));
            var idx = userMsgs.indexOf(msgDiv);
            if (idx === -1) {
                userMsgs = Array.prototype.slice.call(body.querySelectorAll(".msg.user"));
                idx = userMsgs.indexOf(msgDiv);
                if (idx === -1) return;
            }
            var prevBtn = msgDiv.querySelector(".msg-nav-prev");
            var nextBtn = msgDiv.querySelector(".msg-nav-next");
            if (prevBtn) prevBtn.disabled = (idx <= 0);
            if (nextBtn) nextBtn.disabled = (idx >= userMsgs.length - 1);
        },

        // ===== 开始编辑用户消息 =====
        startEditUserMessage: function(msgDiv) {
            var self = this;
            var originalText = msgDiv.dataset.originalText || msgDiv.textContent || '';
            if (msgDiv.classList.contains('msg-editing')) return;
            msgDiv.classList.add('msg-editing');
            msgDiv.dataset.savedHtml = msgDiv.innerHTML;
            msgDiv.innerHTML = '';
            var textarea = document.createElement('textarea');
            textarea.className = 'msg-edit-textarea';
            textarea.value = originalText;
            msgDiv.appendChild(textarea);
            var btnRow = document.createElement('div');
            btnRow.className = 'msg-edit-btnrow';
            var saveBtn = document.createElement('button');
            saveBtn.className = 'msg-edit-save';
            saveBtn.textContent = '发送';
            saveBtn.title = '保存并重新发送';
            var cancelBtn = document.createElement('button');
            cancelBtn.className = 'msg-edit-cancel';
            cancelBtn.textContent = '取消';
            cancelBtn.title = '取消编辑';
            btnRow.appendChild(saveBtn);
            btnRow.appendChild(cancelBtn);
            msgDiv.appendChild(btnRow);
            textarea.focus();
            textarea.style.height = 'auto';
            textarea.style.height = Math.min(textarea.scrollHeight, 200) + 'px';
            textarea.addEventListener('input', function() {
                textarea.style.height = 'auto';
                textarea.style.height = Math.min(textarea.scrollHeight, 200) + 'px';
            });
            textarea.addEventListener('keydown', function(e) {
                if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault();
                    saveBtn.click();
                } else if (e.key === 'Escape') {
                    e.preventDefault();
                    cancelBtn.click();
                }
            });
            saveBtn.addEventListener('click', function(e) {
                e.stopPropagation();
                var newText = textarea.value.trim();
                if (!newText) return;
                self.saveEditedUserMessage(msgDiv, newText);
            });
            cancelBtn.addEventListener('click', function(e) {
                e.stopPropagation();
                self.cancelEditUserMessage(msgDiv);
            });
        },

        // ===== 全局图片查看层：点击缩略图弹出原图大图（右上角 × 关闭；主对话/快速创建/批量对话输入框缩略图共用） =====
        _openImageLightbox: function(src) {
            var old = document.getElementById('app-image-lightbox');
            if (old) {
                var _oc = old.__lbClose;   // 走旧层自带的 close：连带解绑旧 Esc 监听，重开不残留
                if (typeof _oc === 'function') _oc(); else old.remove();
            }
            var overlay = document.createElement('div');
            overlay.id = 'app-image-lightbox';
            // 【层级】999995：压过批量问题面板(999990)/快速创建条(100000)/项目记忆弹窗(100200)，
            // 但低于 toast 通知(999999)——看大图时通知仍可见
            overlay.style.cssText = 'position:fixed;inset:0;z-index:999995;background:rgba(0,0,0,.82);display:flex;align-items:center;justify-content:center;cursor:zoom-out;';
            var img = document.createElement('img');
            img.src = src;
            img.alt = '图片预览';
            img.style.cssText = 'max-width:92vw;max-height:92vh;border-radius:8px;box-shadow:0 8px 40px rgba(0,0,0,.6);';
            overlay.appendChild(img);
            var closeBtn = document.createElement('button');
            closeBtn.type = 'button';
            closeBtn.textContent = '×';
            closeBtn.title = '关闭 (Esc)';
            closeBtn.style.cssText = 'position:absolute;top:14px;right:18px;width:38px;height:38px;border:none;border-radius:50%;background:rgba(255,255,255,.14);color:#fff;font-size:24px;line-height:1;cursor:pointer;z-index:1;';
            closeBtn.addEventListener('mouseenter', function() { closeBtn.style.background = 'rgba(255,255,255,.32)'; });
            closeBtn.addEventListener('mouseleave', function() { closeBtn.style.background = 'rgba(255,255,255,.14)'; });
            overlay.appendChild(closeBtn);
            var onKey = function(e) { if (e.key === 'Escape') close(); };
            var close = function() {
                if (overlay.parentNode) overlay.remove();
                document.removeEventListener('keydown', onKey);
            };
            overlay.__lbClose = close;
            overlay.addEventListener('click', close);
            closeBtn.addEventListener('click', function(e) { e.stopPropagation(); close(); });
            document.addEventListener('keydown', onKey);
            document.body.appendChild(overlay);
        },
});
;

/* ==== chatbox-wb-open.js ==== */
// ==== 对话产出一键打开工作台（v2.0 施工 S1+S2 → 2026-11-23 生成物卡片化）====
// 职责：AI 消息里的代码围栏（md/txt/html）注入「生成物卡片」（对齐外部编码智能体的 artifact 卡）：
//        卡片 = 图标 + 展示文件名(html取<title>/md取首个#标题) + 类型标签 + 「打开」主按钮 + ▾更多菜单；
//        代码块本体保留在卡片下方（透明可查），自验收审核报告卡仍为橙色小按钮。
// 点击「打开」：md/txt → 落盘 public/canvas/文档/对话导出/ 后 WBFileViewer.open 打开
//               （抽屉懒构建：没开过工作台时先 __KiteNS.workbench.open() 建抽屉再重试）；
//        html 完整页 → 落盘 public/canvas/演示/ 后沙箱预览弹窗渲染（allow-scripts 无 same-origin，
//                       opaque origin 下调本地 API 被 CORS 拦截——代码师①缺口封死，禁新标签回退）；
//        html 片段 → 沙箱 iframe srcdoc 预览（sandbox 无 same-origin，AI 生成 JS 无法调本地 API）。
// ▾ 菜单：html → 「📄 在工作台查看源码」（查看器源码视图只看不改，不执行）；全部 → 「📋 复制全部内容」「📎 复制文件路径」。
// 审核报告：无按钮无整卡点击，报告表格首列的【具体文件路径】自动 linkify（.tool-path-link 委托），点路径即在工作台打开该真实文件。
// 颜色区分：data-filetype CSS 钩子（md=蓝 txt=灰 html=绿 report=橙），双主题适配。
(function () {
    'use strict';

    var EXPORT_DIR = 'public/canvas/文档/对话导出/';
    var DEMO_DIR = 'public/canvas/演示/';

    function esc(s) {
        return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    // 毫秒级时间戳 + 随机尾巴：防同秒撞名（反驳师⑤）
    function genName(ext) {
        var d = new Date();
        var pad = function (n) { return (n < 10 ? '0' : '') + n; };
        var ts = d.getFullYear() + pad(d.getMonth() + 1) + pad(d.getDate()) + '-' + pad(d.getHours()) + pad(d.getMinutes()) + pad(d.getSeconds()) + d.getMilliseconds();
        var rid = Math.random().toString(36).slice(2, 6);
        return 'chat-' + ts + '-' + rid + '.' + ext;
    }

    function ensureStyles() {
        if (document.getElementById('zf-wb-open-style')) return;
        var st = document.createElement('style');
        st.id = 'zf-wb-open-style';
        st.textContent =
            '.zf-wb-open-btn{display:inline-flex;align-items:center;gap:4px;margin:4px 0 0 8px;padding:2px 10px;font-size:11px;border-radius:12px;cursor:pointer;border:1px solid transparent;background:rgba(255,255,255,.06);color:#cdd8e4;vertical-align:middle;transition:background .15s}' +
            '.zf-wb-open-btn:hover{background:rgba(255,255,255,.14)}' +
            /* 颜色区分（S2.3）：md=蓝 txt=灰 html=绿 report=橙，暗色主题 */
            '.zf-wb-open-btn[data-filetype="md"]{color:#7ab8ff;border-color:rgba(90,150,255,.35);background:rgba(70,130,255,.10)}' +
            '.zf-wb-open-btn[data-filetype="md"]:hover{background:rgba(70,130,255,.22)}' +
            '.zf-wb-open-btn[data-filetype="txt"]{color:#b8c2cc;border-color:rgba(180,190,200,.30);background:rgba(180,190,200,.08)}' +
            '.zf-wb-open-btn[data-filetype="txt"]:hover{background:rgba(180,190,200,.18)}' +
            '.zf-wb-open-btn[data-filetype="html"]{color:#6fe8a0;border-color:rgba(60,180,110,.35);background:rgba(60,180,110,.10)}' +
            '.zf-wb-open-btn[data-filetype="html"]:hover{background:rgba(60,180,110,.22)}' +
            '.zf-wb-open-btn[data-filetype="report"]{color:#f0a860;border-color:rgba(220,140,60,.35);background:rgba(220,140,60,.10)}' +
            '.zf-wb-open-btn[data-filetype="report"]:hover{background:rgba(220,140,60,.22)}' +
            /* 浅色主题·旧小按钮（自验收报告卡 report 橙仍走此样式） */
            '.light .zf-wb-open-btn{background:rgba(0,0,0,.05);color:#445}' +
            '.light .zf-wb-open-btn[data-filetype="md"]{color:#1d5fd0;border-color:rgba(29,95,208,.35);background:rgba(29,95,208,.07)}' +
            '.light .zf-wb-open-btn[data-filetype="txt"]{color:#556;border-color:rgba(90,100,110,.35);background:rgba(90,100,110,.06)}' +
            '.light .zf-wb-open-btn[data-filetype="html"]{color:#0a8a4a;border-color:rgba(10,138,74,.35);background:rgba(10,138,74,.07)}' +
            '.light .zf-wb-open-btn[data-filetype="report"]{color:#c07010;border-color:rgba(192,112,16,.35);background:rgba(192,112,16,.07)}' +
            /* 生成物卡片（artifact card，2026-11-23）：图标+文件名+类型+打开+▾菜单，颜色沿用 md=蓝 txt=灰 html=绿 */
            '.zf-artifact-card{display:flex;align-items:center;gap:10px;margin:0 0 2px;padding:8px 10px;border:1px solid rgba(255,255,255,.08);border-bottom:none;border-radius:10px 10px 0 0;background:rgba(255,255,255,.045);min-width:0}' +
            '.zf-artifact-card[data-filetype="md"]{border-color:rgba(90,150,255,.30);background:rgba(70,130,255,.06)}' +
            '.zf-artifact-card[data-filetype="html"]{border-color:rgba(60,180,110,.30);background:rgba(60,180,110,.06)}' +
            '.zf-artifact-card[data-filetype="txt"]{border-color:rgba(180,190,200,.25);background:rgba(180,190,200,.05)}' +
            '.zf-artifact-ico{flex:none;width:32px;height:32px;border-radius:8px;display:flex;align-items:center;justify-content:center;background:rgba(255,255,255,.07);color:#cdd8e4}' +
            '.zf-artifact-ico svg{width:18px;height:18px}' +
            '.zf-artifact-card[data-filetype="md"] .zf-artifact-ico{color:#7ab8ff;background:rgba(70,130,255,.12)}' +
            '.zf-artifact-card[data-filetype="html"] .zf-artifact-ico{color:#6fe8a0;background:rgba(60,180,110,.12)}' +
            '.zf-artifact-card[data-filetype="txt"] .zf-artifact-ico{color:#b8c2cc;background:rgba(180,190,200,.10)}' +
            '.zf-artifact-meta{flex:1;min-width:0}' +
            '.zf-artifact-name{font-size:13px;font-weight:600;color:#e8eef5;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}' +
            '.zf-artifact-sub{font-size:11px;color:#8fa3b8;margin-top:1px}' +
            '.zf-artifact-actions{flex:none;position:relative;display:flex;align-items:center;gap:0}' +
            /* 分段胶囊「打开 ▾」（2026-11-23 再设计）：主段渐变色按文件类型，副段▾带分隔缝 */
            '.zf-artifact-openbtn{cursor:pointer;border:none;color:#fff;font-size:12px;font-weight:600;line-height:1;padding:8px 14px;border-radius:8px 0 0 8px;background:linear-gradient(135deg,#6b7686,#4a5563);transition:filter .15s,box-shadow .15s}' +
            '.zf-artifact-more{cursor:pointer;border:none;border-left:1px solid rgba(255,255,255,.28);color:rgba(255,255,255,.92);font-size:10px;width:24px;height:29px;border-radius:0 8px 8px 0;display:inline-flex;align-items:center;justify-content:center;background:#4a5563;transition:filter .15s}' +
            '.zf-artifact-openbtn:hover,.zf-artifact-more:hover{filter:brightness(1.18)}' +
            '.zf-artifact-openbtn:active,.zf-artifact-more:active{filter:brightness(.9)}' +
            '.zf-artifact-card[data-filetype="md"] .zf-artifact-openbtn{background:linear-gradient(135deg,#3d7bff,#1e56c8)}' +
            '.zf-artifact-card[data-filetype="md"] .zf-artifact-more{background:#1e56c8}' +
            '.zf-artifact-card[data-filetype="html"] .zf-artifact-openbtn{background:linear-gradient(135deg,#2fbf6f,#0d8a4d)}' +
            '.zf-artifact-card[data-filetype="html"] .zf-artifact-more{background:#0d8a4d}' +
            '.zf-artifact-card[data-filetype="txt"] .zf-artifact-openbtn{background:linear-gradient(135deg,#77828f,#525d6b)}' +
            '.zf-artifact-card[data-filetype="txt"] .zf-artifact-more{background:#525d6b}' +
            '.zf-artifact-menu{display:none;position:absolute;right:0;top:calc(100% + 6px);z-index:99998;min-width:170px;background:#1a2230;border:1px solid #2c3644;border-radius:8px;box-shadow:0 8px 24px rgba(0,0,0,.5);padding:4px;flex-direction:column}' +
            '.zf-artifact-menu.open{display:flex}' +
            '.zf-artifact-menu button{cursor:pointer;border:none;background:none;color:#cdd8e4;font-size:12px;text-align:left;padding:6px 10px;border-radius:6px;white-space:nowrap}' +
            '.zf-artifact-menu button:hover{background:rgba(255,255,255,.08)}' +
            /* 浅色主题（body.light / html.light 任一钩子命中即生效） */
            '.light .zf-artifact-card{border-color:rgba(0,0,0,.10);background:rgba(0,0,0,.03)}' +
            '.light .zf-artifact-card[data-filetype="md"]{border-color:rgba(29,95,208,.30);background:rgba(29,95,208,.05)}' +
            '.light .zf-artifact-card[data-filetype="html"]{border-color:rgba(10,138,74,.30);background:rgba(10,138,74,.05)}' +
            '.light .zf-artifact-card[data-filetype="txt"]{border-color:rgba(90,100,110,.25);background:rgba(90,100,110,.04)}' +
            '.light .zf-artifact-name{color:#2a3542}' +
            '.light .zf-artifact-sub{color:#6b7a8c}' +
            '.light .zf-artifact-ico{background:rgba(0,0,0,.06);color:#445}' +
            '.light .zf-artifact-card[data-filetype="md"] .zf-artifact-ico{color:#1d5fd0;background:rgba(29,95,208,.08)}' +
            '.light .zf-artifact-card[data-filetype="html"] .zf-artifact-ico{color:#0a8a4a;background:rgba(10,138,74,.08)}' +
            '.light .zf-artifact-card[data-filetype="txt"] .zf-artifact-ico{color:#556;background:rgba(90,100,110,.08)}' +
            '.light .zf-artifact-openbtn{border-color:rgba(0,0,0,.15);background:rgba(0,0,0,.04);color:#2a3542}' +
            '.light .zf-artifact-openbtn:hover{background:rgba(0,0,0,.08)}' +
            '.light .zf-artifact-menu{background:#fff;border-color:#d6dde5;box-shadow:0 8px 24px rgba(0,0,0,.18)}' +
            '.light .zf-artifact-menu button{color:#2a3542}' +
            '.light .zf-artifact-menu button:hover{background:rgba(0,0,0,.06)}' +
            /* 审核报告表格文件路径链接：吃 style-chatbox 的 .tool-path-link 主题样式，无需内联 */
            /* HTML 片段沙箱预览弹窗 */
            '.zf-wb-preview-mask{position:fixed;inset:0;z-index:100000;background:rgba(0,0,0,.55);display:flex;align-items:center;justify-content:center}' +
            '.zf-wb-preview-box{width:min(860px,92vw);height:min(640px,86vh);background:#fff;border-radius:10px;display:flex;flex-direction:column;overflow:hidden;box-shadow:0 8px 40px rgba(0,0,0,.5)}' +
            '.zf-wb-preview-head{display:flex;align-items:center;justify-content:space-between;padding:6px 12px;background:#1a2230;color:#cdd8e4;font-size:12px}' +
            '.zf-wb-preview-head button{cursor:pointer;background:none;border:none;color:#cdd8e4;font-size:14px}' +
            '.zf-wb-preview-box iframe{flex:1;border:none;width:100%}';
        document.head.appendChild(st);
    }

    // 【2026-11-23 丝滑打开】内容哈希稳定路径：同一内容永远同一落盘文件。
    // 输出完成 → 渲染即落盘（幂等，已存在不覆盖）→ 文件有稳定路径 → 点击只做"打开"这一件事。
    function hash8(str) {
        var s = String(str), h = 5381;
        for (var i = 0; i < s.length; i++) h = ((h << 5) + h + s.charCodeAt(i)) | 0;
        return (h >>> 0).toString(16).slice(0, 8);
    }
    // 稳定相对路径（不含 public/ 前缀）：canvas/文档/对话导出/chat-<hash8>.md
    function stableRel(dir, ext, text) {
        return dir.slice('public/'.length) + 'chat-' + hash8(text) + '.' + ext;
    }
    // 幂等落盘：先 GET 探测，已存在则免写（幂等省一次 IO）；404 才创建
    function ensureSaved(rel, text) {
        var full = 'public/' + rel;
        return fetch('/api/fs/text?path=' + encodeURIComponent(full)).then(function (r) {
            if (r.ok) return rel;               // 已有真实文件：保留现状（尊重用户编辑）
            return fetch('/api/fs/text-save', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ path: full, text: text })
            }).then(function (r2) { return r2.json().then(function (j) { return { ok: r2.ok, j: j }; }); }).then(function (res) {
                if (!res.ok || !res.j.ok) throw new Error((res.j && res.j.error) || ('HTTP 失败'));
                return rel;
            });
        });
    }
    // 一次性落盘（自验收报告卡等旧路径仍走这里）
    function persist(text, ext, dir) {
        var path = dir + genName(ext);
        return fetch('/api/fs/text-save', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ path: path, text: text })
        }).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); }).then(function (res) {
            if (!res.ok || !res.j.ok) throw new Error((res.j && res.j.error) || ('HTTP 失败'));
            var saved = res.j.path || path;
            // 归一为相对项目根的 posix 路径供 viewer/静态服务使用
            // 【修复 2026-11-23】接口实测返回绝对路径（如 E:\...\public\canvas\...），
            // 旧逻辑只处理「public/ 开头」的相对路径，绝对路径会原样透传，
            // 下游拼出 public/E:/... 导致 404。这里统一截取最后一个 /public/ 段。
            var rel = saved.replace(/\\/g, '/');
            var pubIdx = rel.lastIndexOf('/public/');
            if (pubIdx >= 0) rel = rel.slice(pubIdx + '/public/'.length);
            if (rel.indexOf('public/') === 0) rel = rel.slice('public/'.length);
            return rel;
        });
    }

    // 打开工作台「文本」页签（抽屉懒构建重试）；返回 false = 组件不可用
    // 【2026-11-23 对齐】box=卡片所在聊天框：与工作台按钮同款定位（workbenchActiveNode+显式 box），
    // 抽屉从此挂进同一聊天框，不再落到 DOM 第一个聊天框导致「打开位置不一致」。
    function openInWorkbench(rel, box) {
        /* 【对齐】首次尝试前就设置激活聊天框——查看器 drawerEl 按 workbenchActiveNode
           解析抽屉归属，多聊天框时文件必然渲染进卡片所在聊天框的工作台。 */
        try { if (box && window.__KiteNS) window.__KiteNS.workbenchActiveNode = box; } catch (e) {}
        var viewerReady = window.WBFileViewer && typeof WBFileViewer.open === 'function';
        /* 【修复 2026-11-23 多对话】目标聊天框还没有自己的抽屉时，viewer.open 会误回退到
           全局首个抽屉并返回 true——懒构建被跳过、文件渲染进别人的抽屉（乙对话打不开）。
           此时必须先走 __KiteNS.workbench.open(box) 懒构建，再延迟重试打开。 */
        var needBuild = !!box && !(box.querySelector && box.querySelector('.wb-drawer'));
        if (!needBuild && viewerReady) {
            if (WBFileViewer.open('public/' + rel, null, box)) return true;
        }
        var _wb = (window.__KiteNS && window.__KiteNS.workbench) || null;
        if (_wb && typeof _wb.open === 'function') {
            try { _wb.open(box); } catch (e) {}
            if (viewerReady) {
                /* 刚构建的抽屉页签委托可能尚未就绪，同步 activateFilesTab 点不进去——
                   对齐 openBrowserAt 的 120ms 延迟模式，稍后再调一次打开（查看器幂等，
                   loadingPaths 防同路径并发 fetch），保证「打开后界面直接定位到这个文件」。 */
                setTimeout(function () {
                    try { if (window.WBFileViewer && WBFileViewer.open) WBFileViewer.open('public/' + rel, null, box); } catch (e) {}
                }, 120);
            }
            return true;
        }
        return false;
    }

    function wbErrToast(msg) {
        if (window.ToastStack && ToastStack.show) ToastStack.show(msg, 'error');
        else _dlgAlert(msg);
    }

    // 落盘 + 打开（md/txt/html 完整页共用）：html 走沙箱预览弹窗，md/txt 进工作台文本页签。
    // 【2026-11-23 多次打开】savedRef 同卡片复用首次落盘路径：重复点击=重新调起同一文件
    // （查看器聚焦同一标签 / html 重开预览弹窗），不再另存副本、不再显示「✓ 已打开」死态。
    function saveAndOpen(text, ext, filetype, btn, box, savedRef) {
        var dir = (filetype === 'html') ? DEMO_DIR : EXPORT_DIR;
        var setOk = function () {
            if (!btn) return;
            var old = btn.innerHTML;
            btn.innerHTML = '✓';
            setTimeout(function () { btn.innerHTML = old; }, 900);
        };
        var doOpen = function (rel) {
            if (filetype === 'html') {
                // 完整页：落盘后走沙箱预览弹窗（iframe.src + allow-scripts 无 same-origin，
                // opaque origin 下同源 API 调用被 CORS 拦截——代码师①缺口封死）。
                // 【整改 2026-11-23】html 禁走 window.open 新标签回退（同源直开会让 AI 生成的脚本
                // 以同源身份访问本地 API，绕过沙箱），无论组件是否就绪都不回退。
                openPreview('/' + rel, true, '网页预览（沙箱运行，无法访问本地 API）', true);
            } else if (!openInWorkbench(rel, box)) {
                // 兜底：无工作台 API 时才退新标签（静态服务直开，md 无样式但内容可见）
                window.open('/' + rel, '_blank');
            }
        };
        if (savedRef && savedRef.rel) {
            /* 【2026-11-23 丝滑打开】渲染期已按稳定路径落盘：文件在 → 直接打开零等待；
               未确认（渲染期落盘失败/未完成）→ 点击时补一次幂等落盘再开 */
            if (savedRef.saved) { doOpen(savedRef.rel); return; }
            ensureSaved(savedRef.rel, text).then(function () {
                savedRef.saved = true;
                doOpen(savedRef.rel);
                setOk();
            }).catch(function (err) {
                wbErrToast('打开工作台失败: ' + err.message);
            });
            return;
        }
        persist(text, ext, dir).then(function (rel) {
            if (savedRef) savedRef.rel = rel;
            doOpen(rel);
            setOk();
        }).catch(function (err) {
            wbErrToast('打开工作台失败: ' + err.message);
        });
    }

    // 卡片菜单「在工作台编辑源码」：落盘后仅打开查看器（html 也是源码视图不执行），不弹沙箱预览
    function workbenchEdit(text, ext, filetype, btn, box, savedRef) {
        var dir = (filetype === 'html') ? DEMO_DIR : EXPORT_DIR;
        var setOk = function () {
            if (!btn) return;
            var old = btn.innerHTML;
            btn.innerHTML = '✓';
            setTimeout(function () { btn.innerHTML = old; }, 900);
        };
        var doOpen = function (rel) {
            if (!openInWorkbench(rel, box)) {
                wbErrToast('工作台组件未就绪，无法打开');
                return;
            }
            setOk();
        };
        if (savedRef && savedRef.rel) {
            if (savedRef.saved) { doOpen(savedRef.rel); return; }
            ensureSaved(savedRef.rel, text).then(function () {
                savedRef.saved = true;
                doOpen(savedRef.rel);
            }).catch(function (err) {
                wbErrToast('打开工作台失败: ' + err.message);
            });
            return;
        }
        persist(text, ext, dir).then(function (rel) {
            if (savedRef) savedRef.rel = rel;
            doOpen(rel);
        }).catch(function (err) {
            wbErrToast('打开工作台失败: ' + err.message);
        });
    }

    // 复制全部内容（按钮 ✓ 反馈）
    function copyText(text, feedbackBtn) {
        var done = function () {
            if (!feedbackBtn) return;
            var old = feedbackBtn.textContent;
            feedbackBtn.textContent = '✓ 已复制';
            setTimeout(function () { feedbackBtn.textContent = old; }, 1200);
        };
        var fallback = function () {
            try {
                var ta = document.createElement('textarea');
                ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
                document.body.appendChild(ta); ta.select();
                document.execCommand('copy');
                document.body.removeChild(ta);
            } catch (e) {}
        };
        if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(done, function () { fallback(); done(); });
        else { fallback(); done(); }
    }

    // 收起全部展开中的卡片菜单
    function closeAllMenus() {
        Array.prototype.forEach.call(document.querySelectorAll('.zf-artifact-menu.open'), function (m) { m.classList.remove('open'); });
    }
    // 文档级一次性委托：点击卡片操作区之外任意处收起菜单（capture 先行，菜单内点击由自身 stopPropagation 保留）
    document.addEventListener('click', function (e) {
        if (e.target && e.target.closest && e.target.closest('.zf-artifact-actions')) return;
        closeAllMenus();
    }, true);

    var TXT_MIN_LEN = 500; // 纯文本触发阈值（策划案口径 500 字）

    // 沙箱预览弹窗：srcOrHtml 为 URL 时 iframe.src 加载（完整页），否则 srcdoc（片段）
    // sandbox 策略：allow-scripts 保留 JS 运行效果，但**无 allow-same-origin** →
    // 文档处于 opaque origin，对本地 API 的 JSON POST 会因 CORS 预检被浏览器拦截，
    // AI 生成脚本无法读写项目文件（反驳师②/代码师① 同源执行缺口封死）。
    function openPreview(srcOrHtml, isUrl, title, allowScripts) {
        var mask = document.createElement('div');
        mask.className = 'zf-wb-preview-mask';
        mask.innerHTML =
            '<div class="zf-wb-preview-box">' +
            '<div class="zf-wb-preview-head"><span>' + esc(title) + '</span><button title="关闭">✕</button></div>' +
            '<iframe sandbox="' + (allowScripts ? 'allow-scripts' : '') + '" referrerpolicy="no-referrer"></iframe></div>';
        var frame = mask.querySelector('iframe');
        if (isUrl) frame.src = srcOrHtml; else frame.srcdoc = srcOrHtml;
        var close = function () { mask.remove(); };
        mask.querySelector('button').addEventListener('click', close);
        mask.addEventListener('click', function (e) { if (e.target === mask) close(); });
        document.body.appendChild(mask);
    }

    // HTML 片段：沙箱 srcdoc 预览（无 same-origin、无脚本）
    function previewFragment(html, btn) {
        openPreview(html, false, 'HTML 片段预览（沙箱，不执行脚本）', false);
    }

    function isCompleteHtml(t) {
        return /^\s*(<!doctype\s+html|<html[\s>])/i.test(t);
    }

    // ---- 【2026-11-23 生成物卡片】图标 + 展示名 + 类型标签 + 打开 + ▾更多（对齐外部编码智能体 artifact 卡）----
    var ARTIFACT_ICONS = {
        html: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.8 2.6 4.2 5.6 4.2 9S14.8 18.4 12 21c-2.8-2.6-4.2-5.6-4.2-9S9.2 5.6 12 3z"/></svg>',
        md: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="3.5" y="5" width="17" height="14" rx="2"/><path d="M7 14.5v-5l2.5 3 2.5-3v5M17.5 9.5v5M15.5 12.5l2 2 2-2"/></svg>',
        txt: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4M9 12h6M9 15.5h6"/></svg>'
    };

    // 展示名：html 取 <title>，md 取首个 # 标题，统一去危险字符并截断防超长；取不到用默认名
    function artifactName(filetype, code) {
        var t = '';
        if (filetype === 'html') {
            var m = /<title[^>]*>([^<]*)<\/title>/i.exec(code);
            t = m ? m[1].replace(/[<>"]/g, '').trim() : '';
            if (!t) t = '网页';
            return t.slice(0, 24) + '.html';
        }
        if (filetype === 'md') {
            var h = /^\s*#\s+(.+?)\s*$/m.exec(code);
            t = h ? h[1].replace(/[<>`*\[\]#]/g, '').trim() : '';
            if (!t) t = '文档';
            return t.slice(0, 24) + '.md';
        }
        return '文本.txt';
    }

    function artifactSub(filetype, code) {
        if (filetype === 'html') return isCompleteHtml(code) ? '网站 · HTML' : '网页片段 · HTML';
        if (filetype === 'md') return '文档 · Markdown';
        return '文本 · 纯文本';
    }

    function buildArtifactCard(filetype, code, box) {
        var card = document.createElement('div');
        card.className = 'zf-artifact-card';
        card.setAttribute('data-filetype', filetype);
        var htmlComplete = filetype === 'html' && isCompleteHtml(code);
        card.innerHTML =
            '<div class="zf-artifact-ico">' + (ARTIFACT_ICONS[filetype] || ARTIFACT_ICONS.txt) + '</div>' +
            '<div class="zf-artifact-meta">' +
                '<div class="zf-artifact-name">' + esc(artifactName(filetype, code)) + '</div>' +
                '<div class="zf-artifact-sub">' + esc(artifactSub(filetype, code)) + '</div>' +
            '</div>' +
            '<div class="zf-artifact-actions">' +
                '<button type="button" class="zf-artifact-openbtn">打开</button>' +
                '<button type="button" class="zf-artifact-more" title="更多操作">▾</button>' +
                '<div class="zf-artifact-menu">' +
                    (filetype === 'html' ? '<button type="button" data-act="edit">📄 在工作台查看源码</button>' : '') +
                    '<button type="button" data-act="copy">📋 复制全部内容</button>' +
                    '<button type="button" data-act="copypath">📎 复制文件路径</button>' +
                '</div>' +
            '</div>';
        /* 【2026-11-23 丝滑打开】渲染即定路径+落盘：输出完成 → 真实文件即刻存在（幂等，
           已存在免写）→ 点击零落盘直达。工作台只看（用户口径），不做手动编辑。
           html 片段不落盘（无独立文件语义），点击时临时沙箱预览。 */
        var savedRef = { rel: null, saved: false };
        if (!(filetype === 'html' && !htmlComplete)) {
            var dir = (filetype === 'html') ? DEMO_DIR : EXPORT_DIR;
            savedRef.rel = stableRel(dir, filetype, code);
            card.setAttribute('title', 'public/' + savedRef.rel);
            ensureSaved(savedRef.rel, code).then(function () {
                savedRef.saved = true;
            }).catch(function () { /* 点击时兜底重存（saveAndOpen 内 ensureSaved） */ });
        }
        var openBtn = card.querySelector('.zf-artifact-openbtn');
        openBtn.addEventListener('click', function (e) {
            e.stopPropagation(); e.preventDefault();
            if (filetype === 'html' && !isCompleteHtml(code)) { previewFragment(code, openBtn); return; }
            saveAndOpen(code, filetype, filetype, openBtn, box, savedRef);
        });
        var moreBtn = card.querySelector('.zf-artifact-more');
        var menu = card.querySelector('.zf-artifact-menu');
        moreBtn.addEventListener('click', function (e) {
            e.stopPropagation(); e.preventDefault();
            var willOpen = !menu.classList.contains('open');
            closeAllMenus();
            if (willOpen) menu.classList.add('open');
        });
        menu.addEventListener('click', function (e) {
            var item = e.target && e.target.closest && e.target.closest('button[data-act]');
            if (!item) return;
            e.stopPropagation();
            var act = item.getAttribute('data-act');
            closeAllMenus();
            if (act === 'copy') { copyText(code, moreBtn); return; }
            if (act === 'copypath') { copyText(savedRef.rel ? 'public/' + savedRef.rel : '', moreBtn); return; }
            if (act === 'edit') { workbenchEdit(code, filetype, filetype, openBtn, box, savedRef); return; }
        });
        return card;
    }


    // 给单个代码围栏挂按钮；rawCode = 从 message 原始文本切片出的围栏原文（优先用，
    // 因高亮后 DOM textContent 与原文可能不一致——策划案最大坑；取不到时回退 DOM）
    function attachToCode(block, rawCode) {
        var pre = block.parentElement;
        if (!pre || (pre.parentElement && (pre.parentElement.querySelector('.zf-artifact-card') || pre.parentElement.querySelector('.zf-wb-open-btn')))) return; // 显式括号（代码师⑤）
        /* 【修复 2026-11-23】hljs 对 html 围栏会同时挂 language-html 与 language-xml（html 按 xml 语法高亮），
           原写法单变量「后写覆盖」最终取到 'xml' → html 围栏永远判不上、不注入按钮（用户反馈：生成的 html 点不了工作台）。
           改为收集全部 language-* 别名，命中任一即判定。 */
        var langs = [];
        (block.classList || []).forEach(function (c) { if (c.indexOf('language-') === 0) langs.push(c.slice(9).toLowerCase()); });
        var code = (typeof rawCode === 'string' && rawCode.trim()) ? rawCode : (block.textContent || '');
        if (!code.trim()) return;
        var filetype = null;
        if (langs.indexOf('html') >= 0 || langs.indexOf('htm') >= 0) {
            filetype = 'html';
        } else if (langs.indexOf('md') >= 0 || langs.indexOf('markdown') >= 0) {
            filetype = 'md';
        } else if (!langs.length && code.length > TXT_MIN_LEN && !/[{};=]/.test(code.slice(0, 80)) ) {
            // 无语言围栏且不像代码 → 视为纯文本（反驳师④：不按长度误触发代码块）
            filetype = 'txt';
        } else { return; }
        var wrap = pre.parentElement;
        if (!wrap || !wrap.classList.contains('code-wrap')) {
            wrap = document.createElement('div');
            wrap.className = 'code-wrap';
            pre.parentNode.insertBefore(wrap, pre);
            wrap.appendChild(pre);
        }
        // 【2026-11-23 卡片化】小按钮升级为生成物卡片（图标+文件名+类型+打开+▾菜单），置于代码块上方；
        // .zf-wb-open-btn 旧类查重保留（防旧消息残留双入口）。
        // box=宿主聊天框：传给工作台做同位挂载（与工作台按钮打开位置一致）
        if (wrap.querySelector('.zf-artifact-card') || wrap.querySelector('.zf-wb-open-btn')) return;
        var box = null;
        try { box = pre.closest('.chatbox, .chat-box, .chat-node'); } catch (e) {}
        wrap.insertBefore(buildArtifactCard(filetype, code, box), wrap.firstChild);
    }

    // 从消息原始文本按出现顺序提取 ```lang 代码围栏原文（S2：不依赖高亮后 DOM）
    function extractFences(rawText) {
        var out = [];
        if (typeof rawText !== 'string' || !rawText) return out;
        var re = /```([^\n`]*)\n([\s\S]*?)```/g, m;
        while ((m = re.exec(rawText)) !== null) out.push(m[2]);
        return out;
    }

    // 对外入口：增强一条 AI 消息（div=已渲染 DOM，rawText=消息原始文本）
    function enhance(div, rawText) {
        try {
            ensureStyles();
            if (!div) return;
            // 常规代码围栏：原始文本切片序号与 DOM 围栏序号一一对齐，优先用原文
            var fences = extractFences(rawText);
            var idx = 0;
            div.querySelectorAll('pre code').forEach(function (b) {
                attachToCode(b, fences[idx++] || null);
            });
        } catch (e) { /* 静默兜底，不影响消息渲染 */ }
    }

    /* 【v2.1 全文路径 linkify（2026-12-05 alpha）】用户令：报告正文里所有 md/js/txt 等文本
       文件路径都可点击打开工作台，不只表格首列。扩展名白名单防误伤普通句子（e.g.、v2.0 不命中），
       已在链接/已链容器内的文本跳过防二次包裹。点击仍走 tools-06 文档级 .tool-path-link 委托。 */
    var _zfExtRe = /\.(?:md|txt|js|py|json|css|html|htm|csv|log|yml|yaml|ini|toml|sh|bat|xml|svg|ts|jsx|tsx|java|c|cpp|h|go|rs|sql)$/i;
    var _zfPathTokenRe = /(?:[A-Za-z0-9][A-Za-z0-9_.\-]*|[一-龥][一-龥0-9\-]*)(?:[\\/](?:[A-Za-z0-9][A-Za-z0-9_.\-]*|[一-龥][一-龥0-9\-]*))*\.(?:jsx|tsx|json|yaml|toml|html|java|xml|yml|csv|svg|ini|bat|css|cpp|txt|log|md|py|js|ts|htm|sh|c|h|go|rs)(?![A-Za-z0-9])/g;
    function _zfLooksLikePath(s, text, start) {
        if (!s || s.length > 300 || !_zfExtRe.test(s)) return false;
        /* 前向粘连检查：命中前一位是标识符/CJK/路径符 → 是更长 token 的一部分（如「和bar.js」、URL），不链 */
        if (start > 0 && /[一-龥A-Za-z0-9_./]/.test(text.charAt(start - 1))) return false;
        return true;
    }
    function _zfLinkifyTextNode(node) {
        var text = node.nodeValue || '';
        if (!text || text.length < 4) return;
        if (!(text.indexOf('/') >= 0 || text.indexOf('\\') >= 0 || /\.(?:md|txt|js|py|json|css|html|htm|csv|log|yml|yaml|ini|toml|sh|bat|xml|svg|ts|jsx|tsx|java|c|cpp|h|go|rs|sql)/.test(text))) return;
        _zfPathTokenRe.lastIndex = 0;
        var m, last = 0, hits = [];
        while ((m = _zfPathTokenRe.exec(text)) !== null) {
            if (_zfLooksLikePath(m[0], text, m.index)) hits.push({ s: m.index, e: m.index + m[0].length, p: m[0] });
            if (m[0].length === 0) _zfPathTokenRe.lastIndex++;
        }
        if (!hits.length) return;
        var frag = document.createDocumentFragment();
        hits.forEach(function (h) {
            if (h.s > last) frag.appendChild(document.createTextNode(text.slice(last, h.s)));
            var span = document.createElement('span');
            span.className = 'tool-path-link';
            span.setAttribute('data-ftpath', h.p);
            span.setAttribute('title', '点击在工作台查看该文件');
            span.textContent = h.p;
            frag.appendChild(span);
            last = h.e;
        });
        if (last < text.length) frag.appendChild(document.createTextNode(text.slice(last)));
        node.parentNode.replaceChild(frag, node);
    }
    // 【2026-11-23 按用户口径二次修正】工作台的入口是自验收表格里的【具体文件路径】，
    // 不是审核报告本身：报告渲染后把表格首列的文件路径 linkify 成 .tool-path-link
    // （复用 tools-06 的文档级委托：点击 → FileTree._openTextPreview / WBFileViewer
    // 打开真实文件，失败回退文件树定位）。报告摘要本身只做原生展开/收起，无任何按钮。
    function enhanceReport(reportTxt, card) {
        try {
            if (!card) return;
            var bodies = card.querySelectorAll('.zf-sg-body');
            Array.prototype.forEach.call(bodies, function (body) {
                if (body.classList.contains('zf-paths-linked')) return;
                body.classList.add('zf-paths-linked');
                Array.prototype.forEach.call(body.querySelectorAll('table tbody tr'), function (tr) {
                    var td = tr.querySelector('td');
                    if (!td || td.querySelector('.tool-path-link')) return;
                    var raw = (td.textContent || '').replace(/\s+/g, '');
                    if (!raw || raw.length > 160) return;
                    // 像路径/文件名：含路径分隔符，或带扩展名（纯文字如“合计”不命中）
                    if (!(/[\/]/.test(raw) || /\.[A-Za-z0-9]{1,8}$/.test(raw))) return;
                    var span = document.createElement('span');
                    span.className = 'tool-path-link';
                    span.setAttribute('data-ftpath', raw);
                    span.setAttribute('title', '点击在工作台查看该文件');
                    span.textContent = raw;
                    td.textContent = '';
                    td.appendChild(span);
                });
                /* 策略2（v2.1）：正文自由文本+行内码（code 内也是文本节点，TreeWalker 一并覆盖），
                   跳过已链容器（.tool-path-link / a）内部防二次包裹 */
                try {
                    var walker = document.createTreeWalker(body, NodeFilter.SHOW_TEXT, {
                        acceptNode: function (n) {
                            var p = n.parentNode;
                            while (p && p !== body) {
                                if (p.classList && (p.classList.contains('tool-path-link') || p.tagName === 'A')) return NodeFilter.FILTER_REJECT;
                                p = p.parentNode;
                            }
                            return NodeFilter.FILTER_ACCEPT;
                        }
                    });
                    var twNodes = [];
                    while (walker.nextNode()) twNodes.push(walker.currentNode);
                    twNodes.forEach(_zfLinkifyTextNode);
                } catch (eW) { /* 无 TreeWalker 时静默降级为仅表格模式 */ }
            });
        } catch (e) { /* 静默兜底 */ }
    }

    /* 【2026-12-02 用户令】自验收表格文件名可点击：self-check-inline 表格首列路径 linkify，
       点击 → POST /api/self-check/view-diff 取本对话该文件 git diff → 工作台查看器 diff
       视图打开（只看不同，非全文）。MutationObserver 兜底覆盖三种渲染路径：
       实时流（agent-02-loop-core）/ 重启恢复（app.js）/ 历史补载（chatbox-11-lazy-history）。 */
    function enhanceSelfCheckTables(root) {
        try {
            var scope = root || document;
            var tables = scope.querySelectorAll('.self-check-inline:not([data-sc-linked]) table tbody tr');
            Array.prototype.forEach.call(tables, function (tr) {
                var tb = tr.closest ? tr.closest('.self-check-inline') : null;
                if (!tb) return;
                tb.setAttribute('data-sc-linked', '1');
                var td = tr.querySelector('td');
                if (!td || td.querySelector('.tool-path-link')) return;
                var raw = (td.textContent || '').replace(/\s+/g, '');
                if (!raw || raw.length > 160) return;
                if (!(/[\\/]/.test(raw) || /\.[A-Za-z0-9]{1,8}$/.test(raw))) return;
                var span = document.createElement('span');
                span.className = 'tool-path-link self-check-diff-link';
                span.setAttribute('data-scfile', raw);
                span.setAttribute('title', '点击在工作台查看该文件本次改动（只看不同）');
                span.textContent = raw;
                td.textContent = '';
                td.appendChild(span);
            });
        } catch (e) { /* 静默兜底，不影响消息渲染 */ }
    }

    // 文档级委托：点击自验收表格内的 diff 链接 → 查看器 openDiff（与 ZFWbOpen 的整文件打开互不影响）
    document.addEventListener('click', function (e) {
        var el = e.target && e.target.closest ? e.target.closest('.self-check-diff-link') : null;
        if (!el) return;
        e.stopPropagation();
        var file = el.getAttribute('data-scfile');
        if (!file) return;
        var chatId = '';
        try {
            var box = el.closest('.chatbox');
            chatId = (box && box.dataset && box.dataset.chatId) || (window.App && App.getChatId && App.getChatId(box)) || '';
        } catch (eC) {}
        if (window.WBFileViewer && typeof window.WBFileViewer.openDiff === 'function') {
            window.WBFileViewer.openDiff(file, file, chatId);
        }
    });

    // MutationObserver：自验收表格可能晚于本轮脚本渲染（实时/恢复/补载三条路径），统一监听
    (function _watchSelfCheckTables() {
        var tick = function () { enhanceSelfCheckTables(document); };
        tick();
        try {
            var mo = new MutationObserver(function (muts) {
                for (var i = 0; i < muts.length; i++) {
                    if (muts[i].addedNodes && muts[i].addedNodes.length) { tick(); break; }
                }
            });
            mo.observe(document.body, { childList: true, subtree: true });
        } catch (eO) {}
    })();

    window.ZFWbOpen = { enhance: enhance, enhanceReport: enhanceReport, saveAndOpen: saveAndOpen };
})();
;

/* ==== chatbox-05-message-edit.js ==== */

/* 自研对话框 shim 已抽取至公共 zf-dialog-shim.js（S4 去重 2026-11-22），本文件不再重复注入 */

﻿// ==== 拆分自 app-chatbox.js：保存编辑后的用户消息：截断历史 + 删除后续消息 + 重新发送_取消编辑用户消息_HTML 转义辅_根据用户第一条提_显示复制提示 t_显示复制成功状态_代码块增强：语法_自动检测AI回复_添加消息_用户问题置顶条_会话结束时：先展 ====
Object.assign(App, {
        // ===== 保存编辑后的用户消息：截断历史 + 删除后续消息 + 重新发送 =====
        saveEditedUserMessage: function(msgDiv, newText) {
            var self = this;
            var box = msgDiv.closest('.chatbox');
            if (!box) return;
            var chat = this.chatBoxes.find(function(c) { return c.el === box; });
            if (!chat) return;

            // 如果正在发送中，不允许编辑
            if (chat.isSending) {
                self.addMsg(box, '⏳ 当前正在对话中，请等待完成后再编辑消息。', 'ai');
                self.cancelEditUserMessage(msgDiv);
                return;
            }

            var body = box.querySelector('.chatbox-body');
            if (!body) return;
            var allMsgs = body.querySelectorAll('.msg');
            var msgList = Array.from(allMsgs);
            var editIndex = msgList.indexOf(msgDiv);
            if (editIndex === -1) return;

            /* 【懒渲染数据破坏修复 2026-11-23】原实现从窗口内 DOM 重建 keptHistory 再整体替换
               chat.history——懒渲染只渲尾部 100 条，头部未渲染区间的历史（含 TASKMETA/任务总结）
               全部蒸发，且 Store.clearMessages 后重写，不可逆丢数据。
               修法：定位截断点后直接 slice 全量 history——头部完整保留，AI 内容不再从 DOM 反推。 */
            var keptHistory = chat.history.slice(0, this._historyCutBefore(body, chat, editIndex, msgList));
            // 添加新的用户消息
            keptHistory.push({ role: 'user', content: newText });

            // 删除该消息之后的所有消息
            for (var j = msgList.length - 1; j > editIndex; j--) {
                msgList[j].remove();
            }

            // 更新当前消息为新文本
            msgDiv.classList.remove('msg-editing');
            self.setMsgContent(msgDiv, newText, 'user');

            // 更新 chat.history
            chat.history = keptHistory;

            // 更新 query-pin 和标题
            self.showQueryPin(box, newText);
            self.updateChatTitle(box, newText);

            // 重建 Store 消息（串行 await 确保 parent_id 追踪正确）
            Store.clearMessages(chat.id);
            (async function() {
                for (var h = 0; h < chat.history.length; h++) {
                    var role = chat.history[h].role === 'user' ? 'user' : 'assistant';
                    await Store.addMessage(chat.id, role, chat.history[h].content, 'text', chat.modelId);
                }
                Store.addLog('info', chat.id, 'edit-resend', '用户编辑消息并重新发送: ' + newText.substring(0, 80));
                // 重新发送给模型
                self.sendToModel(box, chat);
            })();
        },

        // ===== 取消编辑用户消息 =====
        cancelEditUserMessage: function(msgDiv) {
            msgDiv.classList.remove('msg-editing');
            if (msgDiv.dataset.savedHtml) {
                msgDiv.innerHTML = msgDiv.dataset.savedHtml;
                delete msgDiv.dataset.savedHtml;
                var editBtn = msgDiv.querySelector('.msg-edit-btn');
                if (editBtn) {
                    var self = this;
                    editBtn.addEventListener('click', function(e) {
                        e.stopPropagation();
                        self.startEditUserMessage(msgDiv);
                    });
                }
            } else {
                var originalText = msgDiv.dataset.originalText || '';
                this.setMsgContent(msgDiv, originalText, 'user');
            }
        },

        // ===== 删除用户消息：回退到这一步（删除本条及之后所有消息/工具结果） =====
        deleteUserMessageFrom: function(msgDiv) {
            var self = this;
            var box = msgDiv.closest('.chatbox');
            if (!box) return;
            var chat = this.chatBoxes.find(function(c) { return c.el === box; });
            if (!chat) return;

            if (chat.isSending) {
                self.addMsg(box, '⏳ 当前正在对话中，请等待完成后再删除消息。', 'ai');
                return;
            }

            // 二次确认
            if (!_dlgConfirm('确定删除这条消息及其之后的所有内容（包括 AI 回复和工具结果）吗？此操作不可恢复。')) return;

            var body = box.querySelector('.chatbox-body');
            if (!body) return;
            var msgList = Array.from(body.querySelectorAll('.msg'));
            var delIndex = msgList.indexOf(msgDiv);
            if (delIndex === -1) return;

            // 收集该消息之前的 user/ai 历史（与编辑回退逻辑一致）
            /* 【懒渲染数据破坏修复 2026-11-23】同 saveEditedUserMessage：不再从窗口内 DOM 重建
               （会丢头部未渲染区间），改为定位截断点 slice 全量 history，头部完整保留。 */
            var keptHistory = chat.history.slice(0, this._historyCutBefore(body, chat, delIndex, msgList));

            // 删除该消息及其之后的所有 DOM（包括工具结果卡片等）
            for (var j = msgList.length - 1; j >= delIndex; j--) {
                msgList[j].remove();
            }

            // 清空工具面板中的所有工具卡片（工具面板属于整个对话，回退后一并清除）
            var tp = box.querySelector('.chatbox-toolpanel-body');
            if (tp) tp.innerHTML = '';
            var badge = box.querySelector('.tool-badge');
            if (badge) {
                badge.textContent = '0';
                badge.style.display = 'none';
            }

            // 更新 chat.history
            chat.history = keptHistory;

            // 更新 query-pin 和标题（若删光了则显示占位）
            var firstQ = keptHistory.filter(function(h) { return h.role === 'user'; })[0];
            if (firstQ) {
                self.showQueryPin(box, firstQ.content);
            } else {
                var pin = box.querySelector('.query-pin');
                if (pin) pin.remove();
            }

            // 重建 Store 消息（串行 await 确保 parent_id 追踪正确）
            Store.clearMessages(chat.id);
            (async function() {
                for (var h = 0; h < chat.history.length; h++) {
                    var role = chat.history[h].role === 'user' ? 'user' : 'assistant';
                    await Store.addMessage(chat.id, role, chat.history[h].content, 'text', chat.modelId);
                }
                Store.addLog('info', chat.id, 'delete-msg', '用户删除消息并回退对话: 已删除第 ' + (delIndex + 1) + ' 条之后的所有内容');
                self.updateNavBtnState && self.updateNavBtnState(box);
            })();
        },

        // ===== 【懒渲染适配】定位目标消息在全量 chat.history 中的截断点 =====
        // 目标消息（窗口内索引 windowIdx）之前的全量前缀长度 = history 中直到
        // "第 (头部未渲染user数 + 窗口内其前user数) 条 user" 之前。
        // 口径：懒渲染 _lazyHist.renderable[0..head) 是未渲染头部（与 DOM user 序列同序），
        // user 消息全渲染无过滤，计数可与 DOM 对齐；history 里的 TASKMETA/system/任务总结
        // 随 slice 完整保留（原实现会丢）。
        // 兜底铁律：任何异常都返回 history.length（全保不截）——宁可截断失败重试，不可丢数据。
        _historyCutBefore: function(body, chat, windowIdx, msgList) {
            var hist = (chat && chat.history) || [];
            try {
                var _preUsers = 0;
                var _lh = body && body._lazyHist;
                if (_lh && _lh.head > 0 && _lh.renderable) {
                    for (var pi = 0; pi < _lh.head; pi++) {
                        var pe = _lh.renderable[pi];
                        if (pe && pe.m && pe.m.role === 'user') _preUsers++;
                    }
                }
                if (msgList) {
                    for (var qi = 0; qi < windowIdx; qi++) {
                        var qm = msgList[qi];
                        if (qm && qm.classList && qm.classList.contains('user')) _preUsers++;
                    }
                }
                var seen = 0;
                for (var hi = 0; hi < hist.length; hi++) {
                    if (hist[hi] && hist[hi].role === 'user') {
                        if (seen === _preUsers) return hi;
                        seen++;
                    }
                }
                return hist.length;
            } catch (eCut) { return hist.length; }
        },

        // ===== HTML 转义辅助 =====
        /* 【XSS 整改 2026-11-23】补引号转义（&quot; &#39;）：本函数输出除了文本上下文
           （innerHTML 兜底：chatbox-03 自验收表格 title、chatbox-11/app.js 的 md 兜底等），
           还有属性上下文（chatbox-03:1850 title="..." 拼接），必须覆盖引号防属性逃逸。
           与全站唯一实现 ZFMD.escapeHtml（md-render.js）同口径。 */
        _escapeHtml: function(s) {
            return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')
                .replace(/"/g,'&quot;').replace(/'/g,'&#39;');
        },

        // ===== 根据用户第一条提问更新对话标题（标题固定显示第一句）=====
        updateChatTitle: function(box, text) {
            var titleEl = box.querySelector('.chatbox-header .title') || box.querySelector('.chatbox-header-row1 .title');
            if (!titleEl) return;
            // 标题只取第一条用户提问的「正文」：剥离【当前项目上下文】/【用户划选的文本】等注入前缀
            var firstQ = '';
            var body = box.querySelector('.chatbox-body');
            /* 【懒渲染/裁剪口径修正 2026-11-23】标题语义 = 全对话第一句用户提问，真源在数据层。
               原实现从 DOM 取第一条 .msg.user：懒渲染恢复只渲尾部 100 条、实时裁剪窗口保 100 条，
               超长对话里 DOM 第一条是"可见窗口第一条"而非全对话第一条，恢复/撤销/发新消息时
               标题文本与 hover 全文(titleEl.title)会被污染成中间某条提问。
               修法：Store.getMessages 全量 → chat.history 全量 → DOM 兜底（覆盖克隆等无数据层场景）。 */
            var chat = this.chatBoxes.find(function(c) { return c.el === box; });
            var _pickUserText = function(m) {
                if (!m || m.role !== 'user') return null;
                var c = m.content;
                if (typeof c === 'string') return c;
                if (Array.isArray(c)) { // 图片等多模态消息：只拼文本部分
                    var parts = [];
                    for (var i = 0; i < c.length; i++) {
                        if (c[i] && c[i].type === 'text' && c[i].text) parts.push(String(c[i].text));
                    }
                    return parts.join('\n');
                }
                return null;
            };
            try {
                var _msgs = (chat && chat.id && typeof Store.getMessages === 'function') ? Store.getMessages(chat.id) : null;
                if (_msgs && _msgs.length) {
                    for (var mi = 0; mi < _msgs.length; mi++) {
                        var _t = _pickUserText(_msgs[mi]);
                        if (_t && String(_t).trim()) { firstQ = String(_t); break; }
                    }
                }
            } catch (eStore) {}
            if (!firstQ && chat && Array.isArray(chat.history)) {
                for (var hi = 0; hi < chat.history.length; hi++) {
                    var _ht = _pickUserText(chat.history[hi]);
                    if (_ht && String(_ht).trim()) { firstQ = String(_ht); break; }
                }
            }
            if (!firstQ && body) {
                var firstUser = body.querySelector('.msg.user');
                if (firstUser) {
                    var tn = firstUser.querySelector('.msg-user-text') || firstUser;
                    firstQ = (firstUser.dataset.originalText || tn.textContent || '');
                }
            }
            var src = firstQ || text || '';
            if (src) {
                src = src.replace(/【当前项目上下文】[\s\S]*?(?=【用户划选的文本】|$)/g, '')
                         .replace(/【用户划选的文本】[\s\S]*?(?=[^【\n]|\n[^【]|$)/g, '');
                src = src.replace(/\n{2,}/g, '\n').trim();
            }
            // 清理换行、多余空白
            var preview = src.replace(/\n/g, ' ').replace(/\s+/g, ' ').trim();
            // 截断到 30 字符
            if (preview.length > 30) preview = preview.substring(0, 30) + '…';
            titleEl.textContent = preview;
            titleEl.title = src;  // 鼠标悬停看全文
            // 保存到内存 + SQLite（chat 已在上方数据层取数时查找过）
            if (chat) {
                // 【用户重命名保护】用户手动改过名的对话，AI 不再自动覆盖标题（策划案 P2 提前收割项）
                if ((chat.userRenamed === true) || (titleEl.dataset && titleEl.dataset.userRenamed === '1')) return;
                Store.saveChatBox(chat);
            }
        },

        // ===== 用户重命名对话（双击标题触发，持久 + 不被 AI 覆盖）=====
        renameChatTitle: function(box) {
            var titleEl = box.querySelector('.chatbox-header .title') || box.querySelector('.chatbox-header-row1 .title');
            if (!titleEl || titleEl.querySelector('input')) return;
            var oldName = titleEl.textContent;
            var input = document.createElement('input');
            input.className = 'cbx-rename-input';
            input.value = oldName;
            input.style.cssText = 'width:100%;background:transparent;border:none;outline:none;font:inherit;color:inherit;padding:0;';
            titleEl.textContent = '';
            titleEl.appendChild(input);
            input.focus(); input.select();
            var chat = this.chatBoxes.find(function(c) { return c.el === box; });
            var commit = function() {
                var name = input.value.replace(/\s+/g, ' ').trim() || oldName;
                titleEl.textContent = name;
                titleEl.title = name;
                titleEl.dataset.userRenamed = '1';          // DOM 级标记（会话内防覆盖）
                if (chat) { chat.userRenamed = true; Store.saveChatBox(chat); } // 数据级标记 + 落库
            };
            input.addEventListener('blur', commit);
            input.addEventListener('keydown', function(ev) {
                if (ev.key === 'Enter') { ev.preventDefault(); input.blur(); }
                if (ev.key === 'Escape') { input.value = oldName; input.blur(); }
                ev.stopPropagation();
            });
            input.addEventListener('click', function(ev) { ev.stopPropagation(); });
        },

        // ===== batchSetTitle：批量把全部对话降级为标题档（收起正文，仅保留标题条+状态）=====
        // 提前收割项（策划案 v3.5 执行卡）：B 模式整理态雏形。exceptBox=豁免（如中心主角）。
        // 复用现有 .collapsed 档位（store.js 已持久化 collapsed），零新数据结构。
        batchSetTitle: function(exceptBox) {
            var n = 0;
            this.chatBoxes.forEach(function(chat) {
                if (!chat.el || chat.el === exceptBox) return;
                if (!chat.el.classList.contains('collapsed')) {
                    chat.el.classList.add('collapsed');
                    n++;
                }
                Store.saveChatBox(chat);
            });
            if (window.ToastStack && typeof window.ToastStack.show === 'function') {
                var t = document.createElement('div');
                t.textContent = '已批量收起 ' + n + ' 个对话为标题档';
                window.ToastStack.show(t, 1500);
            }
            return n;
        },

        // batchSetTitle 反向：全部展开
        batchRestoreAll: function() {
            var n = 0;
            this.chatBoxes.forEach(function(chat) {
                if (!chat.el) return;
                if (chat.el.classList.contains('collapsed')) {
                    chat.el.classList.remove('collapsed');
                    n++;
                }
                Store.saveChatBox(chat);
            });
            return n;
        },

        // ===== 显示复制提示 toast =====
        _copyToast: null,
        _showCopyToast: function(text) {
            var toast = document.createElement('div');
            toast.textContent = '✓ ' + (text || '已复制');
            // 适配深色/浅色主题
            var isLight = document.documentElement.getAttribute('data-theme') === 'light';
            if (isLight) {
                toast.style.cssText =
                    'background:#fff;color:var(--blue);border:1px solid var(--border,#ddd);' +
                    'border-radius:6px;padding:8px 18px;font-size:13px;' +
                    'box-shadow:0 4px 16px rgba(0,0,0,0.15);';
            } else {
                toast.style.cssText =
                    'background:#1a1a2e;color:#4EC9B0;border:1px solid #2a2a44;' +
                    'border-radius:6px;padding:8px 18px;font-size:13px;' +
                    'box-shadow:0 4px 12px rgba(0,0,0,.3);';
            }
            // 使用全局 ToastStack（左下角堆叠排列）
            if (window.ToastStack) {
                window.ToastStack.show(toast, 1500);
            } else {
                toast.className = 'copy-toast';
                document.body.appendChild(toast);
                toast.classList.add('copy-toast-in');
                setTimeout(function() {
                    toast.classList.remove('copy-toast-in');
                    toast.classList.add('copy-toast-out');
                    // 【2026-09 修复】兜底分支 ToastStack 不存在时，动画结束后必须移除节点，
                    // 否则每次提示都在 body 永久残留一个 .copy-toast，DOM 总数持续上涨
                    setTimeout(function() { if (toast.parentNode) toast.parentNode.removeChild(toast); }, 300);
                }, 1500);
            }
        },

        // ===== 显示复制成功状态（按钮上 ✓ 反馈） =====
        _showCopySuccess: function(btn, ms) {
            if (!btn) return;
            ms = ms || 1500;
            if (!btn._origLabel) btn._origLabel = btn.textContent;
            if (btn._restoreTimer) clearTimeout(btn._restoreTimer);
            btn.textContent = '✓';
            btn._restoreTimer = setTimeout(function() {
                btn.textContent = btn._origLabel || '⧉';
                delete btn._restoreTimer;
            }, ms);
        },

        // ===== 代码块增强：语法高亮 + Mermaid 流程图 + 复制按钮 =====
        enhanceCodeBlocks: function(container) {
            if (!container) return;
            var self = this;

            // Mermaid 流程图渲染（按需加载：首次遇到 mermaid 代码块才拉 3.5MB 库）
            var mermaidBlocks = container.querySelectorAll('pre code.language-mermaid');
            if (mermaidBlocks.length > 0) {
                LazyLoader.load('mermaid', function (err) {
                    if (err || typeof mermaid === 'undefined') { console.warn('Mermaid 未加载:', err); return; }
                    var toRender = [];
                    mermaidBlocks.forEach(function(block) {
                        var code = block.textContent;
                        var pre = block.parentElement;
                        var div = document.createElement('div');
                        div.className = 'mermaid';
                        div.textContent = code;
                        pre.replaceWith(div);
                        toRender.push(div);
                    });
                    try {
                        mermaid.initialize({ startOnLoad: false, securityLevel: 'strict', theme: 'dark' });
                        mermaid.run({ nodes: toRender }).catch(function(e) {
                            console.warn('Mermaid 渲染失败:', e);
                        });
                    } catch(e) { console.warn('Mermaid init error:', e); }
                });
            }

            // 像素显示器：拦截 pxl 代码块，渲染为 Canvas 图片
            if (typeof PixelDisplay !== 'undefined') {
                try { PixelDisplay.scanAndRender(container); } catch(e) { console.warn('[PixelDisplay] error:', e); }
            }

            // 语法高亮 + 复制按钮
            container.querySelectorAll('pre code').forEach(function(block) {
                if (typeof hljs !== 'undefined' && !block.dataset.highlighted) {
                    var langClass = Array.from(block.classList || []).find(function(c) { return c.startsWith('language-'); });
                    var lang = langClass ? langClass.slice('language-'.length).trim() : '';
                    if (!lang || hljs.getLanguage(lang)) {
                        // 高亮前清理未转义的 HTML 子节点，避免 highlight.js 报安全警告
                        if (block.querySelector('*')) {
                            block.textContent = block.textContent;
                        }
                        try { hljs.highlightElement(block); block.dataset.highlighted = '1'; } catch(e) { block.dataset.highlighted = '1'; }
                    } else {
                        block.classList.add('no-highlight');
                        block.dataset.highlighted = '1';
                    }
                }
                var pre = block.parentElement;
                if (pre && !pre.querySelector('.code-copy-btn')) {
                    // 按钮挂到外层 code-wrap 上，横向滚动 pre 时按钮位置不动
                    var wrap = pre.parentElement;
                    if (!wrap || !wrap.classList.contains('code-wrap')) {
                        wrap = document.createElement('div');
                        wrap.className = 'code-wrap';
                        pre.parentNode.insertBefore(wrap, pre);
                        wrap.appendChild(pre);
                    }
                    var btn = document.createElement('button');
                    btn.className = 'code-copy-btn';
                    btn.textContent = '⧉';
                    btn.title = '复制代码';
                    btn.addEventListener('click', function() {
                        var code = block.textContent;
                        if (navigator.clipboard) {
                            navigator.clipboard.writeText(code).then(function() {
                                self._showCopySuccess(btn);
                                self._showCopyToast('已复制代码');
                            });
                        } else {
                            var ta = document.createElement('textarea');
                            ta.value = code;
                            document.body.appendChild(ta);
                            ta.select();
                            document.execCommand('copy');
                            document.body.removeChild(ta);
                            self._showCopySuccess(btn);
                            self._showCopyToast('已复制代码');
                        }
                    });
                    wrap.appendChild(btn);
                }
            });
        },

        // ===== 自动检测AI回复中的选项列表，渲染为可点击按钮 =====
        renderClickableOptions: function(container) {
            if (!container) return;
            var self = this;
            var text = container.textContent || '';
            var keywords = ['请告诉我', '请选择', '您想做什么', '您的具体需求', '请确认', '您想让我', '请说明'];
            var hasAsk = keywords.some(function(w) { return text.indexOf(w) >= 0; });
            if (!hasAsk) return;
            var items = container.querySelectorAll('li');
            if (!items || items.length < 2) return;
            if (items.length > 6) return;
            var options = [];
            items.forEach(function(li) {
                var t = li.textContent.trim();
                if (t && t.length < 100) options.push(t);
            });
            if (options.length < 2) return;

            /* 【BUG修复】重复渲染时会重复追加选项按钮容器导致 DOM 无限增长——先移除旧的再建 */
            var _oldOpt = container.querySelector('.auto-option-container');
            if (_oldOpt) _oldOpt.remove();

            // 找到所属的 chatbox
            var box = container.closest('.chatbox');
            var chat = null;
            if (box) {
                for (var i = 0; i < self.chatBoxes.length; i++) {
                    if (self.chatBoxes[i].el === box) { chat = self.chatBoxes[i]; break; }
                }
            }

            var btnContainer = document.createElement('div');
            btnContainer.className = 'auto-option-container';
            options.forEach(function(opt) {
                var btn = document.createElement('button');
                btn.className = 'auto-option-btn';
                btn.textContent = opt;
                btn.addEventListener('click', function() {
                    if (box && chat) {
                        var input = box.querySelector('textarea');
                        var sendBtn = box.querySelector('.send-btn');
                        if (input) {
                            input.value = opt;
                            input.focus();
                            if (sendBtn) sendBtn.click();
                        }
                    }
                });
                btnContainer.appendChild(btn);
            });
            container.appendChild(btnContainer);
        },

        // ===== 添加消息 =====
        // ===== 智能精简预览：策划陈列等长内容优先保留结构行 =====
        _smartPreview: function(text, maxLen) {
            try {
                var s = String(text || '');
                // 按行拆分，过滤纯空行
                var lines = s.split(/\n+/).map(function (l) { return l.replace(/\s+/g, ' ').trim(); }).filter(function (l) { return l; });
                if (!lines.length) return '';
                // 关键行：标题/结论/方案标记/plan_id/涉及文件/风险等结构信息
                var keyRe = /(【|plan_id|lp-[a-z0-9]|方案|结论|目标|风险|涉及文件|采纳|不采纳|✅|⚠️|❌|①|②|③)/;
                var keys = lines.filter(function (l) { return keyRe.test(l); });
                var rest = lines.filter(function (l) { return !keyRe.test(l); });
                var picked = [];
                // 先取关键行（各截 80 字），再补普通行，凑满 maxLen
                function push(l, cap) {
                    if (l.length > cap) l = l.slice(0, cap) + '…';
                    if (picked.join(' ').length + l.length <= maxLen) { picked.push(l); return true; }
                    return false;
                }
                for (var i = 0; i < keys.length; i++) if (!push(keys[i], 80)) break;
                for (var j = 0; j < rest.length && picked.join(' ').length < maxLen; j++) if (!push(rest[j], 60)) break;
                var out = picked.join(' ｜ ');
                if (out.length > maxLen) out = out.slice(0, maxLen) + '…';
                return out || lines[0].slice(0, maxLen);
            } catch (e) {
                return String(text || '').slice(0, maxLen || 60);
            }
        },

        // ===== 用户问题置顶条 =====
        showQueryPin: function(box, text) {
            // 移除旧的 pin（如果有）
            var oldPin = box.querySelector('.query-pin');
            if (oldPin) oldPin.remove();
            var body = box.querySelector('.chatbox-body');
            if (!body) return;
            var pin = document.createElement('div');
            pin.className = 'query-pin';
            pin.dataset.fullText = text;
            // 【精简不裁剪 2026-10-12】智能精简：优先保留关键行（方案/标题/结论/plan_id），
            // 压缩空白后最多 200 字（CSS 限 2 行），全文写入 tooltip 悬停可看，内容不丢失
            var preview = this._smartPreview(text, 200);
            var _full = String(text);
            pin.innerHTML =
                '<span class="query-pin__icon">📌</span>' +
                '<span class="query-pin__text">' + this._escapeHtml(preview) + '</span>' +
                '<span class="query-pin__tooltip">' + this._escapeHtml(_full) + '</span>';
            // 插入到 body 最前面
            body.insertBefore(pin, body.firstChild);
        },

        // ===== 会话结束时：先展示全文到对话中，再移除 pin =====
        flushQueryPin: function(box, chat) {
            var pin = box.querySelector('.query-pin');
            if (!pin) return;
            var fullText = pin.dataset.fullText || '';
            // 在对话中再次展示用户问题（作为提醒）
            if (fullText) {
                var body = box.querySelector('.chatbox-body');
                if (body) {
                    var reminder = document.createElement('div');
                    reminder.className = 'msg query-reminder';
                    // 在本次提问右上角添加“查看答案”按钮
                    var vaBtn = document.createElement('button');
                    vaBtn.className = 'view-answer-btn visible';
                    vaBtn.title = '查看答案';
                    vaBtn.innerHTML = '📄 查看答案';
                    vaBtn.addEventListener('click', function(e) {
                        e.stopPropagation();
                        // 往上找本条提醒之前最近的 AI 回复（遇到第一条就停，它才是离本提醒最近的答案；
                        // 不能一路往上覆盖，否则会拿到这条提问区段最上面那条旧回复）
                        var prev = reminder.previousElementSibling;
                        var found = null;
                        while (prev) {
                            if (prev.classList && prev.classList.contains('msg')) {
                                if (prev.classList.contains('user') || prev.classList.contains('query-reminder')) break;
                                if (prev.classList.contains('ai') || prev.classList.contains('ai-final') || prev.classList.contains('error')) {
                                    found = prev;
                                    break;
                                }
                            }
                            prev = prev.previousElementSibling;
                        }
                        if (found) {
                            // 往上多留 90px，确保能看到答案开头（offsetTop 相对 offsetParent 不可靠，用 getBoundingClientRect 换算）
                            // 【2026-09 修复】先等一帧并强制目标完成布局再定位，防止视口外/估算高度导致滚偏
                            requestAnimationFrame(function() {
                                try { void found.offsetHeight; void body.scrollHeight; } catch (e) {}
                                var targetTop = found.getBoundingClientRect().top - body.getBoundingClientRect().top + body.scrollTop - 90;
                                if (targetTop < 0) targetTop = 0;
                                var maxTop2 = body.scrollHeight - body.clientHeight;
                                if (targetTop > maxTop2) targetTop = maxTop2;
                                body.scrollTo({ top: targetTop, behavior: 'smooth' });
                            });
                        } else {
                            // 未找到对应 AI 回复 → 提示未出答案
                            var oldHtml2 = vaBtn.innerHTML;
                            vaBtn.innerHTML = '⏳ 未出答案';
                            vaBtn.disabled = true;
                            setTimeout(function() {
                                vaBtn.innerHTML = oldHtml2;
                                vaBtn.disabled = false;
                            }, 1500);
                        }
                    });
                    reminder.innerHTML =
                        '<span style="opacity:0.85;font-size:11px;">📎 本次提问：</span><br>' +
                        this.renderMarkdown(fullText);
                    reminder.appendChild(vaBtn);
                    body.appendChild(reminder);
                    if (chat.autoFollowBottom) {
                        body.scrollTop = body.scrollHeight;
                    }
                }
            }
            // 移除 pin（带淡出动画）
            pin.classList.add('query-pin--out');
            setTimeout(function() {
                if (pin.parentNode) pin.remove();
            }, 300);
        },
});
;

/* ==== chatbox-06-chat-actions.js ==== */
// ==== 拆分自 app-chatbox.js：格式化耗时_关闭对话框_更新右键菜单中"_恢复最后一个关闭 ====
Object.assign(App, {
        // ===== 格式化耗时 =====
        _formatDuration: function(ms) {
            if (!ms || ms < 0) ms = 0;
            var totalSec = Math.floor(ms / 1000);
            if (totalSec < 1) return ms + 'ms';
            if (totalSec < 60) return totalSec + 's';
            var m = Math.floor(totalSec / 60);
            var s = totalSec % 60;
            if (m < 60) return m + 'm' + (s > 0 ? s + 's' : '');
            var h = Math.floor(m / 60);
            m = m % 60;
            return h + 'h' + (m > 0 ? m + 'm' : '') + (s > 0 ? s + 's' : '');
        },

        addMsgStreaming: function(box, text, who, modelId, isFinal, onDone) {
            var self = this;
            text = String(text == null ? '' : text);
            // 【修复：最后一条消息重启后丢失】流式打字动画期间消息未持久化（skipSave），
            // 若用户在动画完成前关闭页面/重启，这条消息就永久丢失。
            // 先把待存消息挂到 chat._pendingStreamSave，Store.flush（beforeunload）检测到后用 sendBeacon 立即补写。
            var _streamChat = this.chatBoxes && this.chatBoxes.find ? this.chatBoxes.find(function(c) { return c.el === box; }) : null;
            var _streamRole = who === 'user' ? 'user' : (who === 'error' ? 'error' : 'assistant');
            if (_streamChat && box.id) {
                _streamChat._pendingStreamSave = {
                    role: _streamRole,
                    content: text,
                    modelId: modelId || '',
                    msgType: isFinal ? 'final' : 'text'
                };
            }
            // skipSave=true：流式内容尚未完整，先不持久化（避免把空内容写入数据库导致重启后回复空白）
            var div = this.addMsg(box, '', who, modelId, isFinal, true);
            if (who !== 'ai' || !text) {
                if (onDone) onDone(div);
                return div;
            }
            var body = box.querySelector('.chatbox-body');
            var index = 0;
            var step = Math.max(1, Math.ceil(text.length / 20)); // 提速：每次tick显示更多字符（较原/30快1.5倍）
            var lastTick = 0;   // 上次 tick 时间戳（检测后台节流用）
            var tick = function() {
                // 页面切到后台时浏览器会节流 setTimeout（后台标签约1秒/次），打字动画会积压；
                // 切回页面后所有工具说明文本会集中"流式重放"，观感异常。
                // 因此：页面不可见 或 两次 tick 间隔异常大（经历后台节流）时，
                // 跳过打字动画直接显示完整内容，切回后看到的就是工具执行完毕的最终结果。
                var now = Date.now();
                if (document.hidden || (lastTick > 0 && now - lastTick > 800)) {
                    index = text.length;
                    self._setMsgContent(div, text);
                    // 【CV 强制布局守卫】窗口已被屏外剔除时滚底是对隐藏子树的强排 → 记账延后到回屏补滚（zfScrollBottom）
                    if (body && window.zfScrollBottom) window.zfScrollBottom(body); else if (body) body.scrollTop = body.scrollHeight;
                    // 动画完成：用完整内容持久化，保证重启后回复可见
                    try {
                        if (box.id && typeof Store !== 'undefined') {
                            var role = who === 'user' ? 'user' : (who === 'error' ? 'error' : 'assistant');
                            var msgType = isFinal ? 'final' : 'text';
                            var msgParentId = null;
                            if (role === 'assistant' && Store._lastUserMsgIds && Store._lastUserMsgIds[box.id]) {
                                msgParentId = Store._lastUserMsgIds[box.id];
                            }
                            Store.addMessage(box.id, role, text, msgType, modelId, msgParentId);
                            // 动画完成（或后台节流跳过），清掉待存标记
                            var _scDone = self.chatBoxes && self.chatBoxes.find && self.chatBoxes.find(function(c) { return c.el === box; });
                            if (_scDone) _scDone._pendingStreamSave = null;
                        }
                    } catch (e) {}
                    if (onDone) onDone(div);
                    return;
                }
                lastTick = now;
                // 【60对话优化·第二轮】离屏休眠窗口（content-visibility:auto 未渲染）跳过打字动画逐帧 DOM 写：
                // 浏览器根本不渲染它，每 18ms 写 textContent 纯浪费；直接让动画瞬时走完，
                // 最后一帧仍走完整 markdown 管道（下方 _streamMd 分支），滚回视口即见完整内容。
                // 聚焦窗口（无 zf-offscreen）零改动，与 2026-09 消息级回退问题无交集。
                if (box.classList && box.classList.contains('zf-offscreen')) { index = text.length; div._streamMd = true; }
                index = Math.min(text.length, index + step);
                // [Fix 2026-01-12] 流式阶段严禁重跑 markdown 渲染。
                // 半截 HTML（未闭合的 <table>/<li>/<code> 等）经 marked 反复解析会
                // 产生损坏的 DOM 树，浏览器自动补全闭合标签时会把表格/列表/代码块
                // 搬出原父容器，导致"表格飞走""代码块错位"等渲染 bug。
                // 改为：打字机阶段只更新 textContent，最后一帧才走完整 markdown 管道。
                if (div._streamMd) {
                    self.setMsgContent(div, text, who);
                    div._streamMd = false;
                } else {
                    div.textContent = text.slice(0, index);
                }
                // 【性能优化】仅在用户跟随底部时才滚动，避免每 18ms 读写 scrollHeight 强制重排
                var _chat = self.chatBoxes && self.chatBoxes.find(function(c) { return c.el === box; });
                if (body && !box.classList.contains('zf-offscreen') && (!_chat || _chat.autoFollowBottom)) body.scrollTop = body.scrollHeight;
                if (index < text.length) {
                    if (text.length - index <= step) div._streamMd = true;
                    setTimeout(tick, 18);
                } else {
                    // 动画完成：用完整内容持久化，保证重启后回复可见
                    try {
                        if (box.id && typeof Store !== 'undefined') {
                            var role = who === 'user' ? 'user' : (who === 'error' ? 'error' : 'assistant');
                            var msgType = isFinal ? 'final' : 'text';
                            var msgParentId = null;
                            if (role === 'assistant' && Store._lastUserMsgIds && Store._lastUserMsgIds[box.id]) {
                                msgParentId = Store._lastUserMsgIds[box.id];
                            }
                            Store.addMessage(box.id, role, text, msgType, modelId, msgParentId);
                            // 动画完成，清掉待存标记
                            var _scDone2 = self.chatBoxes && self.chatBoxes.find && self.chatBoxes.find(function(c) { return c.el === box; });
                            if (_scDone2) _scDone2._pendingStreamSave = null;
                        }
                    } catch (e) {}
                    if (onDone) onDone(div);
                }
            };
            setTimeout(tick, 18);
            return div;
        },

        _setMsgContent: function(div, text) {
            // 与正常路径 setMsgContent 保持一致（AI 消息走 markdown 渲染）。
            // 旧实现找 .msg-content 子元素，但 AI 消息并无该子元素，
            // 导致后台节流分支直接 textContent 显示原始 markdown（**星号残留）。
            if (!div) return;
            var who = /(^|\s)ai(-final)?(\s|$)/.test(div.className) ? 'ai' : (/\buser\b/.test(div.className) ? 'user' : div.className.replace(/\bmsg\b/, '').trim());
            this.setMsgContent(div, text, who);
        },

        // ===== 最近使用的工具名列表（按时间正序排列，供 thinking 工具字圆圈排队展示） =====
        _recentToolNames: function(box) {
            var names = [];
            try {
                var _chat = this.chatBoxes ? (this.chatBoxes.find(function(c) { return c.el === box; }) || this.chatBoxes.find(function(c) { return c.id === box.id; })) : null;
                var _id = _chat ? _chat.id : box.id;
                var _logs = (typeof Store !== 'undefined' && Store.getMessages && _id) ? (Store.getMessages(_id) || []) : [];
                // 正序收集所有工具调用名（每次调用一个，允许重复），最多保留最近 50 条
                for (var i = 0; i < _logs.length && names.length < 50; i++) {
                    var m = _logs[i];
                    if ((m.type === 'tool_call' || m.role === 'tool_call') && m.content) {
                        var n = String(m.content).split(':')[0].trim();
                        if (n) names.push(n);
                    }
                }
            } catch (e) {}
            return names;
        },

                addMsg: function(box, text, who, modelId, isFinal, skipSave) {
            var self = this;
            var body = box.querySelector('.chatbox-body');
            self._dismissWelcome(box);
            var div = document.createElement('div');
            div.className = 'msg ' + who + (isFinal && who === 'ai' ? ' ai-final' : '');
            if (who === 'typing') {
                // 增强型 typing 指示器：旋转图标 + 文字 + 实时计时器（每秒更新）
                // 【2026-09 修复 0s bug】起始时间挂在 box 上（跨轮/重建不重置），更新交给全局计时器——
                // 旧方案用闭包 interval，typing 行被删重建/克隆后闭包指向已脱离 DOM 的旧节点，秒数永远停在 0s。
                var _typingStart = box._typingStart || Date.now();
                if (!box._typingStart) box._typingStart = _typingStart;
                div.innerHTML =
                    '<span class="typing-text">' + this._escapeHtml(text) + '</span>' +
                    '<span class="typing-spinner"></span>' +
                    '<span class="thinking-tools" title="最近使用的工具"></span>' +
                    '<span class="typing-timer">0s</span>' +
                    '<span class="whip-hint" title="插话催促：让 AI 尽快收尾（下一个工具请求生效）">' +
                    '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
                    '<path d="M5 19 L12 12"/>' +
                    '<path d="M12 12 C15 9 18.5 10 18.8 6 C19.1 2.5 15.6 1.6 14.2 4.4"/>' +
                    '</svg></span>';
                var _timerEl = div.querySelector('.typing-timer');
                if (_timerEl) _timerEl.setAttribute('data-start', String(_typingStart));
                // 鞭子按钮：点击后给当前对话打「尽快收尾」标记，下一个模型请求携带该插话
                var _whipEl = div.querySelector('.whip-hint');
                if (_whipEl) {
                    _whipEl.addEventListener('click', function(ev) {
                        ev.stopPropagation();
                        var _wc = null;
                        try {
                            _wc = self.chatBoxes && self.chatBoxes.find && self.chatBoxes.find(function(c) { return c.el === box || c.id === box.id; });
                        } catch (e) {}
                        if (!_wc) return;
                        _wc._whipRequested = !_wc._whipRequested;
                        _whipEl.classList.toggle('whip-on', !!_wc._whipRequested);
                    });
                    // 若标记已生效（typing 行跨轮重建），回显高亮
                    try {
                        var _wc0 = self.chatBoxes && self.chatBoxes.find && self.chatBoxes.find(function(c) { return c.el === box || c.id === box.id; });
                        if (_wc0 && _wc0._whipRequested) _whipEl.classList.add('whip-on');
                    } catch (e) {}
                }
                // 全局计时器：每 500ms 扫描页面上所有 typing 行的计时器统一更新
                if (!self._typingTimerGlobal) {
                    self._typingTimerGlobal = setInterval(function() {
                        try {
                            document.querySelectorAll('.msg.typing .typing-timer').forEach(function(t) {
                                var st = parseInt(t.getAttribute('data-start') || '0', 10);
                                if (!st) return;
                                var secs = Math.floor((Date.now() - st) / 1000);
                                t.textContent = secs < 60 ? secs + 's' : Math.floor(secs / 60) + 'm' + (secs % 60) + 's';
                            });
                        } catch (e) {}
                    }, 500);
                }
                // ===== 工具球：直连模式。agent-02-loop-core 每次执行工具时直接调 div._ttPush(工具名) 塞一颗球，
                // 不再依赖 Store 消息库基线（旧方案链路脆弱，基线错位导致一颗球都看不到）。从 0 开始，满 10 颗被转圈吸走清零。
                var _ttCount = 0;
                var _ttRound = 0;
                div._ttPush = function(toolName) {
                    var el = div.querySelector('.thinking-tools');
                    if (!el) {
                        // 防御：容器被外层逻辑清掉时现场重建，插到小圈右侧
                        el = document.createElement('span');
                        el.className = 'thinking-tools';
                        el.title = '最近使用的工具';
                        var _hole0 = div.querySelector('.typing-spinner');
                        if (_hole0 && _hole0.parentNode) _hole0.parentNode.insertBefore(el, _hole0.nextSibling);
                        else div.appendChild(el);
                    }
                    // 进洞动画期间：忽略新球（防计数错乱导致永远清空、看不到球）
                    var _holeGuard = div.querySelector('.typing-spinner');
                    if (_holeGuard && _holeGuard.classList.contains('tt-burst')) return;
                    _ttCount++;
                    var _hole = div.querySelector('.typing-spinner');
                    var ch = String(toolName || '?').charAt(0).toUpperCase();
                    var sp = document.createElement('span');
                    // 【2026-09 修复】回放上一轮的球时（div._replaying）静态放置：
                    // 不加 tt-fly-in（飞入动画）/ tt-new（发光高亮），左侧旧球保持静止，
                    // 否则每轮回放集体重新飞入+发光，看起来像"消失/隐藏/集体发光"。
                    var _isReplay = !!div._replaying;
                    sp.className = _isReplay ? 'tt-circle' : 'tt-circle tt-fly-in tt-new';
                    sp.setAttribute('data-tip', toolName);
                    sp.setAttribute('title', toolName);
                    sp.textContent = ch; /* 球内显示工具名首字母 */
                    el.appendChild(sp); // 从右侧滑入，挨着前面的排队
                    // 撞球效果：新球撞一下左边紧挨的球（回放的球不撞）
                    var prev = sp.previousElementSibling;
                    if (!_isReplay && prev && prev.classList.contains('tt-circle')) {
                        prev.classList.remove('tt-hit');
                        void prev.offsetWidth;
                        prev.classList.add('tt-hit');
                        setTimeout(function() { prev.classList.remove('tt-hit'); }, 600);
                    }
                    // 已有的球摘掉“最新”高亮
                    el.querySelectorAll('.tt-circle').forEach(function(c, idx, arr) {
                        if (idx < arr.length - 1) c.classList.remove('tt-new');
                    });
                    if (_ttCount >= 10) {
                        // 凑够 10 颗：转圈漩涡爆发吞没全部，清零重来
                        try { if (_hole) _hole.classList.add('tt-burst'); } catch (e) {}
                        el.classList.add('tt-potting');
                        // 累计轮次：每凑满 10 颗，在洞口弹一次 +N 浮动提示（一次性，不长期停留）
                        _ttRound++;
                        var _plus = document.createElement('span');
                        _plus.className = 'tt-plus-pop';
                        _plus.textContent = '+' + _ttRound;
                        if (_hole && _hole.parentNode) _hole.parentNode.insertBefore(_plus, _hole);
                        setTimeout(function() { try { if (_plus.parentNode) _plus.remove(); } catch (e) {} }, 1200);
                        setTimeout(function() {
                            el.classList.remove('tt-potting');
                            el.innerHTML = '';
                            _ttCount = 0;
                            try { if (_hole) _hole.classList.remove('tt-burst'); } catch (e) {}
                        }, 700);
                    }
                };
            } else if (who === 'ai' && typeof text === 'object' && text && text.type === 'pipeline_animation' && window.PipelineAnimation) {
                // 协作流水线动画卡片：结构化消息走专用渲染器（策划案 v1.1 P1-1 分发机制）
                window.PipelineAnimation.render(div, text);
            } else {
                this.setMsgContent(div, text, who);
            }
            // 【空消息过滤】历史里可能残留文字被清空的节点（如旧版策划审核条），
            // 空的 .msg 会占一行高度形成"空行"，这里直接不插入（统计行等有内容的 info 不受影响）
            if (who === 'info' && !String(text == null ? '' : text).trim()) {
                return div;
            }
            // 【v7.5 消息时间戳】用户/AI/错误消息附日期时间（用户令 2026-11-25：协作对话流加日期方便后期调试）
            if (who === 'user' || who === 'ai' || who === 'error') {
                try {
                    var _d = new Date();
                    var _p2 = function(n) { return (n < 10 ? '0' : '') + n; };
                    var _ts = _d.getFullYear() + '-' + _p2(_d.getMonth() + 1) + '-' + _p2(_d.getDate()) + ' ' +
                        _p2(_d.getHours()) + ':' + _p2(_d.getMinutes()) + ':' + _p2(_d.getSeconds());
                    var _tm = document.createElement('span');
                    _tm.className = 'msg-time';
                    _tm.textContent = _ts;
                    _tm.title = _ts;
                    div.appendChild(_tm);
                } catch (eTs) {}
            }
            // 工具组默认折叠为紧凑条，用户点击展开查看详情
            body.appendChild(div);
            // 【2026 修复】DOM 裁剪：对话越长 DOM 节点越多，渲染/滚动越来越卡。
            // 消息+工具卡片超过 120 条时，移除最旧的非 AI 最终回复节点（最终答案始终保留）。
            // 【2026-09 修复】旧实现遇到第一个受保护节点（ai-final）就 break，
            // 而最终回复通常在消息流前段，导致裁剪从未生效、超过 10 轮明显卡顿。
            // 改为：跳过保护节点继续向后裁剪（保护节点本身不删除）。
            // 【DOM 裁剪 v3】双重限制：条数 + 节点总数。
            // 每条消息内部可能有几十上百个子节点（工具卡片/代码块/图片），
            // 只按条数裁会导致单条巨消息撑爆 DOM。节点总数超过 3000 时，
            // 从最旧开始裁（跳过 ai-final 保护节点），直到降到 1800 以下。
            try {
                var _countNodes = function(el) { return el.getElementsByTagName('*').length + 1; };
                // 【DOM 裁剪 v4】增量节点计数：新增消息只数新增子树，每 50 条全量校准一次，
                // 避免旧版每次 addMsg 都全树扫描（长会话下 O(n) 越滚越卡）。
                if (body._nc == null) { body._nc = _countNodes(body); body._ncTick = 0; }
                else {
                    body._nc += _countNodes(div);
                    if (++body._ncTick >= 50) { body._nc = _countNodes(body); body._ncTick = 0; }
                }
                // 【v4 核心修复】ai-final 不再无限保护：只保留最近 25 条最终回复，
                // 更旧的 ai-final 同样可裁。旧版遇到 ai-final 永远跳过不删，而每轮
                // AI 回复都是 ai-final，长会话里它们只增不减 → 裁剪形同虚设、DOM 无限扩大。
                // 【2026-11-23 口径升级】显示窗口 60→100 条（用户拍板"对话框显示100条"）：
                // 触发 160条/4000节点 → 裁到 100条/2500节点，单次上限 60→200（窗口变宽后单次要裁得够）。
                // 【_histExpanded 守卫】用户在懒渲染上翻按钮点过"显示更早的全部"（chatbox-11 expandAllHistory
                // 打标 body._histExpanded）= 显式要求看全部历史，自动裁剪对该对话跳过，
                // 避免刚展开的历史被新消息触发裁掉；刷新/关开窗口自然复位。
                var _MAX_KEEP_FINAL = 20;
                if (body._histExpanded) {
                    // 用户显式展开全部历史：跳过自动裁剪（保留用户正在查看的完整上下文）
                    // 【v2.1 实时顶掉闭环】每条新消息重置展开态自动降级倒计时（chatbox-11）：
                    // 正在聊的展开窗保持展开；停下 90s 后 collapseExpandedHistory 自动收回到 100 条窗口，
                    // _histExpanded 复位后本裁剪分支自然恢复生效——堵住 v2.0 "展开一次永久停裁"泄漏。
                    try { if (App.bumpExpandedTimer) App.bumpExpandedTimer(body); } catch (_eBump) {}
                } else if (body.childNodes.length > 160 || body._nc > 4000) {
                    var _removed = 0;
                    // 统计 body 直接子级中 ai-final 总数：从旧往新遍历时，
                    // 只有排进"最新 25 条"区间的才保护，更旧的最终回复放行可裁
                    var _finalTotal = 0;
                    for (var _fe = body.firstElementChild; _fe; _fe = _fe.nextElementSibling) {
                        if (_fe.classList && _fe.classList.contains('ai-final')) _finalTotal++;
                    }
                    var _finalSeen = 0;
                    var _node = body.firstChild;
                    while ((body.childNodes.length > 100 || body._nc > 2500) && _removed < 200 && _node) {
                        var _next = _node.nextSibling;
                        if (_node.classList && _node.classList.contains('compress-selector')) {
                            _node = _next; // 压缩选择器：始终保护
                            continue;
                        }
                        if (_node.classList && _node.classList.contains('ai-final')) {
                            _finalSeen++;
                            if (_finalSeen > _finalTotal - _MAX_KEEP_FINAL) {
                                _node = _next; // 属于最新 25 条最终回复：保护
                                continue;
                            }
                            // 更旧的最终回复：放行，落入下方删除逻辑
                        }
                        if (_node._typingInterval) clearInterval(_node._typingInterval);
                        if (_node._ttRotate) clearInterval(_node._ttRotate);
                        body._nc -= (_node.getElementsByTagName ? _countNodes(_node) : 1);
                        body.removeChild(_node);
                        _removed++;
                        _node = _next;
                    }
                    body._nc = _countNodes(body); // 裁完全量校准，保证计数准确
                    body._ncTick = 0;
                }
            } catch (e) {}
            // 记录最后活跃时间：小狗守卫用这个判断"空闲太久没动静"的对话
            // 【2026-09 修复】所有消息（含 AI 回复）都打点，等 AI 回复期间不再累积空闲时长
            var _dgChat = this.chatBoxes.find(function(c) { return c.el === box; });
            if (_dgChat && who !== 'typing') _dgChat._dogGuardLastActivity = Date.now();
            self._refreshUserMsgBtns(body);
            var _chat = this.chatBoxes.find(function(c) { return c.el === box; }) || self.chatBoxes.find(function(c) { return c.id === box.id; });
            /* 【CV 强制布局守卫 2026-11】改走 zfScrollBottom：窗口已被屏外剔除（content-visibility:hidden）时，滚底是对
               隐藏子树的强排（每条消息刷 2 条 Chrome "Rendering was performed…"——派团队给屏外对话发任务即走此路径）
               → 记账延后到回屏补滚；窗口可见时与原写法完全等价 */
            var _toBottom = window.zfScrollBottom || function (b) { b.scrollTop = b.scrollHeight; };
            if (_chat && _chat.autoFollowBottom) {
                _toBottom(body);
            } else if (!_chat) {
                _toBottom(body);
            }
            var sbb = box.querySelector('.scroll-bottom-btn');
            if (sbb && (!_chat || _chat.autoFollowBottom)) sbb.classList.remove('visible');
            // 持久化（typing 类型是临时的，不保存）
            if (!skipSave && who !== 'typing' && box.id) {
                var role = who === 'user' ? 'user' : (who === 'error' ? 'error' : 'assistant');
            var msgType = isFinal ? 'final' : 'text';
                var msgParentId = null;
                if (role === 'assistant' && Store._lastUserMsgIds && Store._lastUserMsgIds[box.id]) {
                    msgParentId = Store._lastUserMsgIds[box.id];
                }
                Store.addMessage(box.id, role, text, msgType, modelId, msgParentId);
                if (who === 'error' && self.updateMinimap) self.updateMinimap();
            }
            return div;
        },

        // ===== 关闭对话框 =====
        closeChatBox: function(chat) {
            /* 【P1 止血·hide-to-title】（策划案 v3.5 P1/P6）默认"关闭"改为最小化到标题：
               数据与画布节点一律保留，只折叠到标题条（title 档），点击标题即可展开。
               3000 节点愿景下用户几乎不需要真关对话；真删必须显式 chat._realDeleteConfirmed=true。
               注意：本守卫写在函数本体而非 App.closeChatBox patch，因为内部调用点
               （app-chatmgr/chatbox-03/级联子对话）都走 self.closeChatBox，patch 层拦不住。 */
            if (chat && chat.id && !chat._realDeleteConfirmed && !chat._closed) {
            /* 【依赖扫描 20261115】chatbox-race.js L275/L308 收队时传伪对象 { el: b }（无 id），
               这类调用本意就是真移除（用户已确认收队），守卫必须放行走原链，故加 chat.id 前置。 */
                try {
                    // 与真删同样的在途收尾：abort 在途请求，防后续回写
                    try { if (chat.abortController) chat.abortController.abort(); } catch (e0) {}
                    if (typeof ZFDisplayModes !== 'undefined' && ZFDisplayModes.setMinimal) ZFDisplayModes.setMinimal(chat); /* 【S2】setTitle 已废，归一化极简档 */
                    if (chat.el) {
                        chat.el.classList.add('collapsed');
                        if (typeof Store !== 'undefined' && Store.saveChatBox) Store.saveChatBox(chat);
                        if (typeof Store !== 'undefined' && Store.save) Store.save();
                    }
                    this.updateMinimap && this.updateMinimap();
                    try {
                        var _msg = (chat.id || '对话') + ' 已最小化到标题（内容未删除，点击标题展开；真删需程序通道 confirmRealDelete）';
                        if (window.ToastStack && ToastStack.show) ToastStack.show(_msg, 'info');
                        else if (window.App && App.showToast) App.showToast(_msg);
                    } catch (eT) {}
                    Store.addLog('info', chat.id, 'close', '已最小化到标题（P1 守卫：未删除数据）');
                    try { chat._minimizedToTitle = true; } catch (eM) {}
                    return; // 禁真删：不走下方 DB.deleteNode / 墓碑 / 级联删除链
                } catch (eGuard) { /* 守卫异常则落入原真删链，不阻塞 */ }
            }
            // 通知收尾：关闭对话框时收起底层引擎/工具分类下拉菜单
            try { window.dispatchEvent(new CustomEvent('zf-chatbox-closing', { detail: { chatId: chat && chat.id } })); } catch (e) {}
            // 清理 bindChatBox 注册的监听器和定时器（替代 monkey-patch 方案）
            if (chat._cleanup) {
                if (chat._cleanup.scrollBtnTimer) { clearTimeout(chat._cleanup.scrollBtnTimer); }
                if (chat._cleanup.navArrowTimer) clearInterval(chat._cleanup.navArrowTimer);
                chat._cleanup.listeners.forEach(function(item) {
                    /* 【监听器泄漏收口 2026-11-23】补传 capture 标记：捕获阶段注册的监听
                       （如模型选择器的 window scroll capture）不带第三参 removeEventListener 移不掉，
                       旧登记无 capture 字段时 undefined === false，行为不变 */
                    item.target.removeEventListener(item.event, item.handler, item.capture);
                });
                // 【5.7.0】执行各模块登记的自定义清理钩子（如模型选择器浮层需从
                // document.body 搬回原位、断开 MutationObserver），避免节点残留
                if (Array.isArray(chat._cleanup.hooks)) {
                    chat._cleanup.hooks.forEach(function(fn) {
                        try { if (typeof fn === 'function') fn(); } catch (e) {}
                    });
                }
                chat._cleanup = null;
            }
            if (chat.el) this.flushQueryPin(chat.el, chat);
            // 【防重启复活】先 abort 在途请求/打关闭标志，再拍快照：
            // abort 阻断 token 统计等异步回调继续执行；_closed 标志让 Store.saveChatBox 守卫拒绝
            // 后续任何在途回调的落库（根治关闭后异步回写把 DB 记录复活的问题）。
            // 注意顺序：快照在打 _closed 之前构建，避免快照对象带上 _closed 标志，
            // 否则「恢复已关闭」经 Store.saveChatBox 重新落库时会被守卫拦截。
            try { if (chat.abortController) chat.abortController.abort(); } catch (e0) {}
            var el = chat.el;
            var snapshot = {
                id: chat.id,
                modelId: chat.modelId || '',
                modelIdOverride: chat._modelIdOverride || '',
                reasoningEffort: chat._reasoningEffort || '',
                x: el ? parseInt(el.style.left) || 0 : 0,
                y: el ? parseInt(el.style.top) || 0 : 0,
                w: el ? el.offsetWidth || 360 : 360,
                h: el ? el.offsetHeight || 480 : 480,
                z: el ? parseInt(el.style.zIndex) || 50 : 50,
                collapsed: el ? el.classList.contains('collapsed') : false,
                title: el && el.querySelector('.title') ? el.querySelector('.title').textContent : '',
                createdAt: chat.createdAt || Date.now(),
                chatNum: chat.chatNum || 0,
                messages: Store.getMessages(chat.id).slice(),
                projectId: chat.projectId || null
            };
            this._closedStack.push(snapshot);
            if (this._closedStack.length > 20) this._closedStack.shift();
            // 快照已构建完毕，现在才打关闭标志（守卫从此刻起生效，且快照不带标志）
            try { chat._closed = true; } catch (eC) {}
            // 更新右键菜单显示
            this._updateRestoreMenu();

            var idx = this.chatBoxes.indexOf(chat);
            if (idx >= 0) this.chatBoxes.splice(idx, 1);
            // 【关闭动画】缩放淡出后再移除，快照已在上方保存，不影响恢复
            if (chat.el) {
                var _closeEl = chat.el;
                if (_closeEl._zfClosing) {
                    _closeEl = null;
                } else {
                    /* 注意：_zfClosing 标记被 app-minimap-organize.js（collectBoxes/addEl 兜底过滤 + onKey Delete 剔除）依赖，勿删，否则整理面板会把关闭中的框重新收集画回 */
                    _closeEl._zfClosing = true;
                    try {
                        _closeEl.classList.add('zf-box-close');
                        setTimeout(function() {
                            try { if (_closeEl && _closeEl.parentNode) _closeEl.remove(); } catch (e) {}
                        }, 220);
                    } catch (e) {
                        if (_closeEl.parentNode) _closeEl.remove();
                    }
                }
            }
            // 清理随手标题连线绑定：对话已关闭，绑定关系必须断裂。
            // （对话 id 为 cb+编号会复用，不清理的话新对话会被旧标题残留的绑定"自动关联"）
            // QuickNoteLinks 系统已移除，此联动功能废弃
            // 关闭的对话 id 永不复用：把编号写入持久化计数器（防刷新后 nextBoxId 复用旧 id，
            // 导致随手标题残留绑定自动关联到新对话）
            try {
                var _closedNum = parseInt(String(chat.id || '').replace(/^cb/, ''), 10);
                if (_closedNum) {
                    var _cnt = parseInt(localStorage.getItem('zf3d_cb_counter') || '0', 10) || 0;
                    if (_closedNum >= _cnt) localStorage.setItem('zf3d_cb_counter', String(_closedNum));
                }
            } catch (e2) {}
            // 【防复活 v2】本地关闭清单：与墓碑/revive 令牌互为冗余防线。
            // 即使服务端墓碑被历史遗留路径清掉，重启后 restoreSession 看到清单也拒绝重建该窗口。
            try {
                var _cl = JSON.parse(localStorage.getItem('zf3d_closed_chats') || '{}');
                _cl[chat.id] = Date.now();
                // 清单只留最近 200 条，防无限膨胀
                var _keys = Object.keys(_cl);
                if (_keys.length > 200) { _keys.sort(function(a, b) { return _cl[a] - _cl[b]; }); _keys.slice(0, _keys.length - 200).forEach(function(k) { delete _cl[k]; }); }
                localStorage.setItem('zf3d_closed_chats', JSON.stringify(_cl));
            } catch (eCL2) {}
            // 快照保存在 _closedStack 中，可通过右键菜单"恢复已关闭"还原
            var self2 = this;
            Store.data.chatBoxes = Store.data.chatBoxes.filter(function(b) { return b.id !== chat.id; });
            // 取消防抖定时器
            if (Store._timers['box_' + chat.id]) {
                clearTimeout(Store._timers['box_' + chat.id]);
                Store._timers['box_' + chat.id] = null;
            }
            // 立即清理 DB（不再延迟 3 秒，避免页面关闭后 DB 残留导致重启后重新打开已关闭面板）
            // 快照仍保存在 _closedStack 中用于"恢复已关闭"功能；
            // 恢复时 restoreLastClosed 会通过 Store.saveChatBox + DB.addChatMessage 重新写入 DB
            if (Store.dbOnline && typeof DB !== 'undefined') {
                DB.deleteNode(snapshot.id).catch(function(e) {
                    console.warn('[Chatbox] node delete failed:', e);
                    // 【防重启复活】删除失败（如服务器正在重启）时挂起，下次启动先补删再读节点，
                    // 否则 canvas_nodes 残留会导致重启后已关闭的审核员/策划师等窗口被恢复出来
                    try {
                        // 【fix2#172】读改写改原子读改写：读-解析-改-写之间无锁，双窗并发关闭时
                        // 后写者会覆盖前写者刚 push 的待删 id → 已关窗口重启复活。Web Locks 串行化
                        // 同源标签页的关键区；浏览器不支持时退回原逻辑（单标签页场景本就无并发）。
                        var _qwrite = function (arr) { localStorage.setItem('zf_pending_node_deletes', JSON.stringify(arr)); };
                        var _qpush = function () {
                            var q = JSON.parse(localStorage.getItem('zf_pending_node_deletes') || '[]');
                            if (q.indexOf(snapshot.id) < 0) q.push(snapshot.id);
                            _qwrite(q);
                        };
                        if (navigator.locks && navigator.locks.request) {
                            navigator.locks.request('zf_pending_node_deletes', function () {
                                _qpush();
                                return Promise.resolve();
                            }).catch(_qpush);
                        } else {
                            _qpush();
                        }
                    } catch (e2) {}
                });
                DB.clearChatHistory(snapshot.id).catch(function() {});
            } else {
                // DB 离线时同样挂起，等下次在线启动补删
                // 【fix2#172】同 L533：原子读改写（Web Locks 关键区），防双窗并发覆盖丢 id
                try {
                    var _q2write = function (arr) { localStorage.setItem('zf_pending_node_deletes', JSON.stringify(arr)); };
                    var _q2push = function () {
                        var q2 = JSON.parse(localStorage.getItem('zf_pending_node_deletes') || '[]');
                        if (q2.indexOf(snapshot.id) < 0) q2.push(snapshot.id);
                        _q2write(q2);
                    };
                    if (navigator.locks && navigator.locks.request) {
                        navigator.locks.request('zf_pending_node_deletes', function () {
                            _q2push();
                            return Promise.resolve();
                        }).catch(_q2push);
                    } else {
                        _q2push();
                    }
                } catch (e3) {}
            }
            Store.addLog('info', chat.id, 'close', '关闭对话框');
            // 联动清理：删除该对话关联的任务清单，并刷新任务面板
            if (typeof App !== 'undefined' && App._cleanupTaskListsForChat) {
                App._cleanupTaskListsForChat(chat.id);
            }
            // 【师徒联动】主对话关闭 → 级联关闭其派生的各师子对话
            // （策划/审核/总结/验证/反驳/进化/施工/协作，识别口径与 chatbox-role-trace.js 一致）
            // 子对话关闭时会递归走本函数，孙级（如总结师再派生的对话）也会被一并关闭；
            // 源标记指向的是各自的父对话 id，不会形成回环。
            var _selfClose = this;
            var _childChats = [];
            this.chatBoxes.forEach(function (_c) {
                var _e = _c && _c.el; if (!_e) return;
                var _src = null;
                if (_e._isThinkerChat && _e._thinkerSrcId != null) _src = String(_e._thinkerSrcId);
                else if (_e._isQcChat && _e._qcSrcId != null) _src = String(_e._qcSrcId);
                else if (_e._isSummarizerChat && _e._summarizerSrcId != null) _src = String(_e._summarizerSrcId);
                else if ((_e._isVerifierChat || _e._isObjectorChat) && _e._customSrcId != null) _src = String(_e._customSrcId);
                else if (_e._raceSrcId != null) _src = String(_e._raceSrcId);
                if (_src && _src === String(chat.id)) _childChats.push(_c);
            });
            _childChats.forEach(function (_child) {
                try {
                    if (!_child || _child._closed || _selfClose.chatBoxes.indexOf(_child) < 0) return;
                    Store.addLog('info', _child.id, 'close', '主对话已关闭，联动关闭子对话');
                    _selfClose.closeChatBox(_child);
                } catch (eCL) {}
            });
            // 【跨重启持久化】对话已关闭 → 清理其待发附件暂存（否则重启后会恢复出幽灵附件）
            if (typeof App !== 'undefined' && typeof App.persistChatAttachments === 'function') {
                var _fakeBox = { id: chat.id };
                App._pendingImages = App._pendingImages || {};
                App._pendingPastes = App._pendingPastes || {};
                delete App._pendingImages[chat.id];
                delete App._pendingPastes[chat.id];
                App.persistChatAttachments(_fakeBox);
            }
            this.updateStatus();
            this.updateMinimap();
            // 【赛道释放+池擦除】对话已关闭 → discard 该对话的池槽位：
            // 取消未完成 Turn + 立即清事件缓冲 + 移除槽位，
            // 避免"幽灵车"残留赛道、缓冲内存滞留 30 分钟才回收
            try {
                fetch((typeof DB !== 'undefined' ? DB.BASE_URL : '') + '/api/chat-pool/slot/' + encodeURIComponent(chat.id) + '/discard', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: '{}'
                }).catch(function () {});
            } catch (e3) {}
            // 刷新所有剩余对话框的导航箭头
            this._updateAllNavArrows();
            // 如果所有对话框都已关闭，重新显示画布提示
            if (this.chatBoxes.length === 0) {
                this.showHint();
            }
        },

        /* ===== 【P1 止血】显式真删通道 =====
           默认关闭已被守卫改为"最小化到标题"；只有确认要永久删除（含 DB 节点+历史+墓碑+级联子对话）
           时才通过本方法放行。用法：App.confirmRealDelete(chat 或 chatId) */
        confirmRealDelete: function(chatOrId) {
            var chat = (typeof chatOrId === 'string')
                ? this.chatBoxes.find(function (c) { return c.id === chatOrId; })
                : chatOrId;
            if (!chat || chat._closed) return { success: false, message: '对话不存在或已关闭' };
            chat._realDeleteConfirmed = true;
            try {
                this.closeChatBox(chat); // 守卫检测到 _realDeleteConfirmed=true，直接放行原真删链
            } finally {
                chat._realDeleteConfirmed = false;
            }
            return { success: true, message: '对话 [' + chat.id + '] 已确认真删（DB 节点/历史/墓碑均已处理）' };
        },

            /* ===== 【B组性能修复】全局消息 DOM 裁剪（供各恢复路径调用）====
       实时 addMsg 内已有裁剪 v4，但三条恢复路径（app.js 重启恢复 / chatbox-06 恢复已关闭 / chatbox-00 克隆对话）
       分块渲染绕过 addMsg，重启后 DOM 仍会堆到 7 万节点。此函数与 addMsg 同口径：只摘 DOM 不删数据。
       注意：这是全局函数（window.trimMsgDom），挂在对象字面量之外，此处闭合并回到对象成员上下文。 */
        trimMsgDomGlobal: (function () {
            try {
                window.trimMsgDom = function (body) {
                    if (!body || !body.getElementsByTagName) return;
                    // 【_histExpanded 守卫】与实时裁剪 v4 同口径：用户显式展开全部历史后跳过自动裁剪
                    if (body._histExpanded) return;
                    var _countNodes = function (el) { return el.getElementsByTagName('*').length + 1; };
                    body._nc = _countNodes(body); body._ncTick = 0;
                    var _MAX_KEEP_FINAL = 20;
                    // 【2026-11-23 口径升级】显示窗口 60→100 条（用户拍板"对话框显示100条"）：
                    // 触发 160条/4000节点 → 裁到 100条/2500节点。懒渲染主路径尾部 100 条不再被误裁，
                    // 该函数保留消费方为模块缺失时的全量渲染兜底分支止血。
                    if (body.childNodes.length > 160 || body._nc > 4000) {
                        var _removed = 0;
                        var _finalTotal = 0;
                        for (var _fe = body.firstElementChild; _fe; _fe = _fe.nextElementSibling) {
                            if (_fe.classList && _fe.classList.contains('ai-final')) _finalTotal++;
                        }
                        var _finalSeen = 0;
                        var _node = body.firstChild;
                        // 注：单次裁剪上限 200 与实时路径 v4 同口径（2026-11-23 口径升级后两处一致）；
                        // 恢复兜底一次性灌入整段历史，需更大单次预算避免反复触发（2026-11-12 结构审查补注）
                        while ((body.childNodes.length > 100 || body._nc > 2500) && _removed < 200 && _node) {
                            var _next = _node.nextSibling;
                            if (_node.classList && _node.classList.contains('compress-selector')) { _node = _next; continue; }
                            if (_node.classList && _node.classList.contains('ai-final')) {
                                _finalSeen++;
                                if (_finalSeen > _finalTotal - _MAX_KEEP_FINAL) { _node = _next; continue; }
                            }
                            if (_node._typingInterval) clearInterval(_node._typingInterval);
                            if (_node._ttRotate) clearInterval(_node._ttRotate);
                            body._nc -= (_node.getElementsByTagName ? _countNodes(_node) : 1);
                            body.removeChild(_node);
                            _removed++;
                            _node = _next;
                        }
                    }
                };
            } catch (e) {}
            return true;
        })(),

        // ===== 更新右键菜单中"恢复已关闭"项的显示 =====
        _updateRestoreMenu: function() {
            var item = document.getElementById('ctxRestoreClosed');
            var sep = document.getElementById('ctxSepRestore');
            if (!item || !sep) return;
            var has = this._closedStack.length > 0;
            sep.style.display = has ? '' : 'none';
            item.style.display = has ? '' : 'none';
            if (has) {
                var last = this._closedStack[this._closedStack.length - 1];
                var label = last.title || ('对话' + (last.chatNum || ''));
                if (label.length > 12) label = label.substring(0, 12) + '…';
                /* 【XSS 整改 2026-11-23】label 为用户首问标题（用户可控文本），esc 后再拼 innerHTML。
                   统一走 ZFMD.escapeHtml（全站唯一实现），缺失时回退 App._escapeHtml / 原样。 */
                var _escLabel = (window.ZFMD && ZFMD.escapeHtml) ? ZFMD.escapeHtml
                    : (typeof this._escapeHtml === 'function' ? this._escapeHtml : function (s) { return String(s == null ? '' : s); });
                item.innerHTML = '<span class="ctx-icon">\u267b\ufe0f</span> 恢复: ' + _escLabel(label);
            }
        },

        // ===== 恢复最后一个关闭的会话 =====
        restoreLastClosed: function() {
            if (this._closedStack.length === 0) return;
            var snapshot = this._closedStack.pop();
            this._updateRestoreMenu();

            var self = this;
            var canvas = document.getElementById('canvasContent') || document.getElementById('canvasArea');
            // 若该 id 的旧窗口还在关闭动画中（220ms 内恢复），先立刻移除，防 id 重复/新窗口被动画残留覆盖
            try {
                var _old = document.getElementById(snapshot.id);
                if (_old && _old._zfClosing) _old.remove();
            } catch (e) {}
            var box = document.createElement('div');
            box.className = 'chatbox' + (snapshot.collapsed ? ' collapsed' : '');
            box.id = snapshot.id;
            box.style.left = snapshot.x + 'px';
            box.style.top = snapshot.y + 'px';
            box.style.width = (snapshot.w || 360) + 'px';
            box.style.height = (snapshot.h || 480) + 'px';
            /* 【z序规则 2026-12-01】协作窗恢复 z 不得高于顶栏时间天气弹层(1000)，超带则钳回 900~939 */
            box.style.zIndex = (window.App && App.clampCollabZ) ? App.clampCollabZ(box, ++this.zCounter) : (++this.zCounter);

            var modelId = snapshot.modelId || '';
            var model = modelId ? Models.get(modelId) : null;
            var boxName = model ? model.name : '未选择模型';
            var title = snapshot.title || ('对话' + (snapshot.chatNum || ''));
            if (title.indexOf('\ud83d\udcac') === 0) title = title.substring(2).trim();
            var _restoredCatName = Tools.chatCategories[snapshot.id] || snapshot.toolCategory || Tools.activeCategory;
            if (!Tools.categories[_restoredCatName]) _restoredCatName = '极简';
            Tools.chatCategories[snapshot.id] = _restoredCatName;
            box.innerHTML =
                App.buildChatboxPanels({
                    header: App.buildChatboxHeader({
                        title: title,
                        headerTitleAttr: '拖拽移动对话；Shift+左键拖拽：按下即在鼠标处复制一个一模一样的对话并跟随拖动',
                        extraBeforeButtons:
                            '<span class="proj-name" style="display:none"></span>' +
                            '<button class="hd-btn" data-act="starmap" title="星空知识图谱：本对话项目文件 3D 星图">🌌</button>'
                    })
                });
            // 底部配置区控件（引擎菜单/分类菜单）统一填充
            App.fillChatboxConfigWidgets(box, { engineId: snapshot._engine || snapshot.engine || '', categoryName: _restoredCatName });

            canvas.appendChild(box);

            var chat = {
                id: box.id,
                el: box,
                modelId: modelId,
                chatNum: snapshot.chatNum || this.chatCounter,
                history: [],
                createdAt: snapshot.createdAt,
                isSending: false,
                abortController: null,
                queue: [],
                _stopped: false,
                projectId: snapshot.projectId || null,
                // ===== 底部选择器覆盖字段（模型ID / 思考强度） =====
                _modelIdOverride: snapshot.modelIdOverride || '',
                _reasoningEffort: snapshot.reasoningEffort || '',
                _engine: snapshot._engine || snapshot.engine || '',
                // 【压缩档位恢复】从用户习惯 JSON 恢复本对话的保留状态（跨刷新/恢复会话仍生效）
                _compressMode: (function(){ try { return (window.UserSettings && UserSettings.getChatCompressionModes(snapshot.id).toolResults) || 'minimal'; } catch(e) { return 'minimal'; } })(),
                _historyMode: (function(){ try { return (window.UserSettings && UserSettings.getChatCompressionModes(snapshot.id).historyAnswers) || 'minimal'; } catch(e) { return 'minimal'; } })()
            };
            this.chatBoxes.push(chat);
            this._updateProjectBtn(chat);

            // 【防墓碑拦恢复】关闭时服务端写了墓碑（node_tombstone），本路径与 app-canvas.restoreLastClosed
            // 是两条独立恢复入口，恢复前必须先显式 revive 清墓碑，否则后续 saveChatBox 落库会被
            // 服务端墓碑拦截（tombstoned:true 静默丢弃），重启后手动恢复的窗口又会消失。
            if (Store.dbOnline && typeof DB !== 'undefined' && DB._request) {
                try {
                    DB._request('POST', '/nodes/' + encodeURIComponent(snapshot.id) + '/revive', {})
                        .catch(function () {}).then(function () {
                            if (typeof Store.saveChatBox === 'function') Store.saveChatBox(chat, true);
                        });
                    // 【防复活 v2】显式恢复时把该节点从本地关闭清单移除（清单与两端墓碑/令牌机制互为冗余防线）
                    try {
                        var _cl = JSON.parse(localStorage.getItem('zf3d_closed_chats') || '{}');
                        if (_cl[snapshot.id]) { delete _cl[snapshot.id]; localStorage.setItem('zf3d_closed_chats', JSON.stringify(_cl)); }
                    } catch (eCL) {}
                } catch (eRv) {}
            }

            // （原 _dbCleanupTimer 已移除，DB 在关闭时立即清理，恢复时重新写入）

            // 恢复消息到 Store 内存
            Store.data.messages[snapshot.id] = snapshot.messages ? snapshot.messages.slice() : [];

            // 重新写入 DB：先清空旧消息（防竞态残留），再逐条写入
            // 传入原始 ts，保持时间一致性（服务端按原始时间归档，避免伪重复）
            if (snapshot.messages && snapshot.messages.length && Store.dbOnline && typeof DB !== 'undefined') {
                var sid = snapshot.id;
                DB.clearChatHistory(sid).then(function() {
                    snapshot.messages.forEach(function(m) {
                        DB.addChatMessage(sid, m.role, m.content, m.modelId || '', null, m.ts).catch(function() {});
                    });
                }).catch(function() {});
            }

            // 渲染消息到 DOM —— 懒渲染：尾部渲染+上翻补载；模块缺失时降级为原分块异步渲染
            var body = box.querySelector('.chatbox-body');
            var msgs = Store.getMessages(snapshot.id);
            if (msgs.length && typeof App.renderChatTail === 'function') {
                App.renderChatTail(box, chat, msgs, {
                    source: 'chatbox-06\u6062\u590d',
                    hideTaskSummary: true, // 原口径：✅/❌ 任务总结不显示本体，history 保留
                    onBubble: function(m, div) {
                        // 【增强】历史消息含图片时渲染缩略图（点击看原图）
                        if (m.role === 'user' && Array.isArray(m.content)) {
                            try {
                                var _imgUrls = [];
                                for (var _cp = 0; _cp < m.content.length; _cp++) {
                                    if (m.content[_cp] && m.content[_cp].type === 'image_url' && m.content[_cp].image_url && m.content[_cp].image_url.url) _imgUrls.push(m.content[_cp].image_url.url);
                                }
                                if (_imgUrls.length) {
                                    var _imgWrap = document.createElement('span');
                                    _imgWrap.className = 'msg-user-imgs';
                                    _imgWrap.style.cssText = 'display:flex;flex-wrap:wrap;gap:6px;margin-top:6px;';
                                    for (var _iu = 0; _iu < _imgUrls.length; _iu++) {
                                        (function(_url) {
                                            var _im = document.createElement('img');
                                            _im.src = _url;
                                            _im.style.cssText = 'max-width:180px;max-height:180px;width:auto;height:auto;border-radius:8px;cursor:zoom-in;object-fit:contain;border:1px solid rgba(255,255,255,.15);';
                                            _im.addEventListener('click', function(e) {
                                                e.stopPropagation();
                                                if (typeof App._openImageLightbox === 'function') App._openImageLightbox(_url);
                                            });
                                            _imgWrap.appendChild(_im);
                                        })(_imgUrls[_iu]);
                                    }
                                    div.appendChild(_imgWrap);
                                }
                            } catch (e) {}
                        }
                    },
                    onDone: function() {
                        try { self._refreshUserMsgBtns(body); } catch (eR) {}
                        // 渲染完成：标题显示第一句用户提问
                        var fu = body.querySelector('.msg.user');
                        if (fu) self.updateChatTitle(box, '');
                        // 恢复任务耗时行+撤销按钮
                        if (self._restoreTaskMetaRow) self._restoreTaskMetaRow(box, chat, msgs);
                    }
                });
            } else if (msgs.length) {
                var msgIdx = 0;
                var CHUNK_SIZE = 8;
                    (function renderChunk() {
                        var end = Math.min(msgIdx + CHUNK_SIZE, msgs.length);
                        var frag = document.createDocumentFragment();
                    for (; msgIdx < end; msgIdx++) {
                        var m = msgs[msgIdx];
                        if (m.type === 'typing' || m.type === 'tool_call') continue;
                        // 任务 meta 消息（⏱__TASKMETA__ 前缀）不渲染本体，由 _restoreTaskMetaRow 统一重绘耗时行+撤销按钮
                        if (m.role === 'assistant' && String(m.content || '').indexOf('\u23F1__TASKMETA__') === 0) {
                            if (m.role === 'user' || m.role === 'assistant' || m.role === 'system') chat.history.push({ role: m.role, content: m.content });
                            continue;
                        }
                        // 【v7.6 协议头隐形化】协作派单协议包（【协作协议· 前缀）恢复时只渲染轻量摘要，不渲染大坨本体
                        if (m.role === 'user' && String(m.content || '').indexOf('\u3010\u534f\u4f5c\u534f\u8bae\u00b7') === 0) {
                            if (m.role === 'user' || m.role === 'assistant' || m.role === 'system') chat.history.push({ role: m.role, content: m.content });
                            var _cbSum = document.createElement('div');
                            _cbSum.className = 'msg user';
                            _cbSum.textContent = '（协作派单协议包，共 ' + String(m.content || '').length + ' 字，已注入）';
                            frag.appendChild(_cbSum);
                            continue;
                        }
                        var div = document.createElement('div');
                        var whoCls = (m.role === 'user' ? 'user' : (m.role === 'error' ? 'error' : 'ai'));
                        div.className = 'msg ' + whoCls + (m.type === 'final' ? ' ai-final' : '');
                        var restoredContent = String(m.content || '');
                        // 任务结束总结（✅ 任务完成/❌ 任务失败 开头）不显示给用户，仅保留进 history 供大模型使用
                        var isTaskSummary = m.role === 'assistant' && (restoredContent.indexOf('\u2705 \u4efb\u52a1\u5b8c\u6210') === 0 || restoredContent.indexOf('\u274c \u4efb\u52a1\u5931\u8d25') === 0 || restoredContent.indexOf('\u274C \u4efb\u52a1\u5931\u8d25') === 0);
                        if (!isTaskSummary) {
                            if (m.role === 'assistant' && restoredContent.indexOf('\u2705 \u4efb\u52a1\u5b8c\u6210') === 0) div.classList.add('task-result-success');
                            if (m.role === 'assistant' && (restoredContent.indexOf('\u274c \u4efb\u52a1\u5931\u8d25') === 0 || restoredContent.indexOf('\u274C \u4efb\u52a1\u5931\u8d25') === 0)) div.classList.add('task-result-fail');
                            self.setMsgContent(div, m.content, whoCls);
                            // 【增强】历史消息含图片时渲染缩略图（点击看原图）
                            if (m.role === 'user' && Array.isArray(m.content)) {
                                try {
                                    var _imgUrls = [];
                                    for (var _cp = 0; _cp < m.content.length; _cp++) {
                                        if (m.content[_cp] && m.content[_cp].type === 'image_url' && m.content[_cp].image_url && m.content[_cp].image_url.url) _imgUrls.push(m.content[_cp].image_url.url);
                                    }
                                    if (_imgUrls.length) {
                                        var _imgWrap = document.createElement('span');
                                        _imgWrap.className = 'msg-user-imgs';
                                        _imgWrap.style.cssText = 'display:flex;flex-wrap:wrap;gap:6px;margin-top:6px;';
                                        for (var _iu = 0; _iu < _imgUrls.length; _iu++) {
                                            (function(_url) {
                                                var _im = document.createElement('img');
                                                _im.src = _url;
                                                _im.style.cssText = 'max-width:180px;max-height:180px;width:auto;height:auto;border-radius:8px;cursor:zoom-in;object-fit:contain;border:1px solid rgba(255,255,255,.15);';
                                                _im.addEventListener('click', function(e) {
                                                    e.stopPropagation();
                                                    if (typeof App._openImageLightbox === 'function') App._openImageLightbox(_url);
                                                });
                                                _imgWrap.appendChild(_im);
                                            })(_imgUrls[_iu]);
                                        }
                                        div.appendChild(_imgWrap);
                                    }
                                } catch (e) {}
                            }
                            frag.appendChild(div);
                        }
                        if (m.role === 'user' || m.role === 'assistant' || m.role === 'system') chat.history.push({ role: m.role, content: m.content });
                    }
                    body.appendChild(frag);
                    if (msgIdx < msgs.length) {
                        requestAnimationFrame(renderChunk);
                    } else {
                        /* 【B组性能修复】恢复渲染完成后统一裁剪 DOM（与实时 addMsg 裁剪 v4 同口径，只摘 DOM 不删数据） */
                        try { if (window.trimMsgDom) window.trimMsgDom(body); } catch (eT) {}
                        /* 【CV 强制布局守卫】恢复收尾滚底：窗口若已被屏外剔除则记账延后到回屏补滚（同 app.js 恢复路径） */
                        if (window.zfScrollBottom) window.zfScrollBottom(body); else body.scrollTop = body.scrollHeight;
                        // 渲染完成：标题显示第一句用户提问
                        var fu = body.querySelector('.msg.user');
                        if (fu) self.updateChatTitle(box, '');
                        // 恢复任务耗时行+撤销按钮
                        if (self._restoreTaskMetaRow) self._restoreTaskMetaRow(box, chat, msgs);
                    }
                        self._refreshUserMsgBtns(body);
                })();
            } else {
                if (window.zfScrollBottom) window.zfScrollBottom(body); else body.scrollTop = body.scrollHeight; // 【CV 强制布局守卫】同上：隐藏窗口延后补滚
            }

            this.syncChatCounter();
            this.activate(box);
            this.bindChatBox(box, chat);
            // 【修复】恢复已关闭对话后补挂角色头像/角色属性
            try { if (window.App && typeof App._refreshRoleBadge === 'function') App._refreshRoleBadge(box); } catch (e) {}
            this._updateProjectBtn(chat);
            Store.saveChatBox(chat);
            Store.addLog('info', chat.id, 'restore', '恢复已关闭的对话: ' + boxName);
            this.updateStatus();
            this.hideHint();
            this.updateMinimap();
        },

});
;

/* ==== chatbox-lazy-offscreen.js ==== */
// ==== 【FPS 优化】离屏对话框懒渲染（content-visibility:auto）====
// 原理：多窗口画布上大量对话窗口在视口外，浏览器仍对其做 layout/paint。
// 给离屏窗口加 content-visibility:auto 后，浏览器跳过其渲染，DOM 数据完整保留，
// 滚回视口时自动恢复渲染 —— 零功能风险、零 DOM 结构改动，仅省渲染开销。
(function () {
    try {
        var style = document.createElement('style');
        style.textContent =
            '.chatbox.zf-offscreen { content-visibility: auto; contain-intrinsic-size: 360px 480px; }' +
            '.chatbox.collapsed.zf-offscreen { contain-intrinsic-size: auto 40px; }' +
            /* 【多对话60帧优化①】窗口级布局隔离：contain 把每个对话窗的内部布局/样式计算圈在自身子树内，
               任一对话消息更新不再触发全画布样式重算（60 对话场景收益最大）。
               不用 paint（会裁掉下拉菜单/气泡溢出），layout+style 已覆盖主要开销 */
            '#canvasContent .chatbox { contain: layout style; }' +
            /* 【多对话60帧优化②】平移拖拽期间：暂停子树动画/过渡 + 简化重阴影（合成层重建开销大头），
               松手（.dragging 移除）自动恢复原样式，视觉无损 */
            '#canvasContent.dragging .chatbox *, #canvasContent.dragging .fg-node *, ' +
            '#canvasContent.dragging .browser-node *, #canvasContent.dragging .pres-node * ' +
            '{ transition: none !important; animation-play-state: paused !important; }' +
            '#canvasContent.dragging .chatbox { box-shadow: 0 0 0 1px rgba(0,0,0,.3) !important; }';
        document.head.appendChild(style);

        // 【历史教训·勿回退消息级方案】2026-09 曾在 .msg 层用过 content-visibility:auto，
        // 因 Windows 高 DPI 文字栅格化发虚 + getBoundingClientRect 定位不准被回退
        // （见 style-chatbox.css:1293 注释与 :3906 的 .msg 强制 visible 兜底）。
        // 本脚本只在【窗口层】(.chatbox) 启用：离屏窗口整窗跳过渲染无文字可虚，
        // 回屏后 .msg 仍按 3906 行强制 visible 正常渲染，两层互不冲突。
        // 守卫：程序化 scrollIntoView 前先唤醒目标窗口，防止定位到 360x480 占位盒。
        var _siv = Element.prototype.scrollIntoView;
        // 守卫失效保护：若 chatbox DOM 结构将来变动导致 closest 找不到窗口，
        // 这里不能静默——只告警一次，避免刷屏，但保证定位 bug 可排查
        Element.prototype.scrollIntoView = function () {
            try {
                var box = this.closest && this.closest('.chatbox');
                if (box) { box.classList.remove('zf-offscreen'); }
                else if (!Element._zfSivWarned) {
                    Element._zfSivWarned = true;
                    console.warn('[zf-lazy-offscreen] scrollIntoView 守卫未找到 .chatbox（DOM 结构可能已变动，休眠窗口不会被唤醒）');
                }
            } catch (e) {}
            return _siv.apply(this, arguments);
        };

        var io = new IntersectionObserver(function (entries) {
            entries.forEach(function (en) {
                if (en.intersectionRatio > 0) {
                    en.target.classList.remove('zf-offscreen');
                } else {
                    // 离屏且非正在拖拽 → 进入休眠渲染
                    if (!en.target._zfDragging) en.target.classList.add('zf-offscreen');
                }
            });
        }, { root: null, rootMargin: '120px 0px', threshold: 0 });

        window._zfObserveChatbox = function (box) {
            if (box && box.classList && box.classList.contains('chatbox')) io.observe(box);
        };
        window._zfUnobserveChatbox = function (box) {
            try { if (box) io.unobserve(box); } catch (e) {}
        };

        /* 【CV 强制布局守卫 2026-11】窗口被 content-visibility:hidden 跳过渲染期间（app-canvas.js _cullNodes 屏外剔除的
           内联样式、.qn-gone 关闭态等），对它【子孙节点】的任何按节点读取——offsetHeight / getBoundingClientRect /
           scrollTop / getComputedStyle(子孙).xxx / innerText / focus——都会逼浏览器强行排版这棵隐藏子树，
           并每次刷一条 Chrome 的 "Rendering was performed in a subtree hidden by content-visibility."。
           轮询/动画在读取几何前先问本谓词：true → 本轮跳过，回屏后下一轮自然追上。
           实测口径（Chrome 157 逐项验证）：读【隐藏根自身】的几何、content-visibility:auto、整文档级布局均不触发。
           实现必须【自顶向下】沿路径逐级判（html → … → el）：每一步取计算样式的元素，其祖先都已确认未隐藏，
           必不在任何隐藏子树内；一旦遇到隐藏根立即返回，绝不触碰其内部。反过来【自底向上】是错的——el 的父元素
           往往仍在隐藏窗口里，对它取 getComputedStyle 本身就是一次"读子孙"（首版自底向上实测：谓词自身反成刷屏源）。 */
        window.zfRenderHidden = function (el) {
            try {
                if (!el || el.nodeType !== 1) return false;
                if (el.style.contentVisibility === 'hidden') return true; // 剔除态快捷路径：零计算样式
                var path = [];
                for (var n = el; n && n.nodeType === 1; n = n.parentElement) path.push(n);
                for (var i = path.length - 1; i >= 0; i--) {
                    if (getComputedStyle(path[i]).contentVisibility === 'hidden') return true;
                }
                return false;
            } catch (e) { return false; }
        };

        /* 【CV 强制布局守卫·延后滚底 2026-11】"滚到聊天底部"（body.scrollTop = body.scrollHeight）落在被隐藏剔除的窗口上时，
           scrollHeight 读取 + scrollTop 写入各是一次强排隐藏子树（各刷一条 Chrome 警告）。启动恢复历史即典型：
           每次加载，屏外对话窗恢复后双 rAF 滚底，恰逢已被剔除 → 每窗 4 条。隐藏期间滚动本就无人看见 →
           先记账，窗口回屏的【同一任务内】补滚：_cullNodes 解除隐藏后同步派发 zf-render-show（先于绘制，肉眼无跳动）；
           非剔除类隐藏（如 i整理关闭态重开）无人派发事件 → 低频兜底扫描追上（仅有待办时才启动，不常驻轮询）。 */
        var _pendingBottom = [];   // 待补滚的 .chatbox-body
        var _bottomSweepTimer = 0;
        function _sweepPendingBottom() {
            if (_bottomSweepTimer) { clearTimeout(_bottomSweepTimer); _bottomSweepTimer = 0; }
            var rest = [];
            for (var i = 0; i < _pendingBottom.length; i++) {
                var pb = _pendingBottom[i];
                if (!pb.isConnected) continue; // 窗口已关闭 → 丢弃
                if (window.zfRenderHidden(pb)) { rest.push(pb); continue; }
                pb.scrollTop = pb.scrollHeight;
            }
            _pendingBottom = rest;
            if (rest.length) _bottomSweepTimer = setTimeout(_sweepPendingBottom, 1500);
        }
        document.addEventListener('zf-render-show', function () { if (_pendingBottom.length) _sweepPendingBottom(); });
        /* 对话滚动区"滚到底部"的统一入口：窗口可见时与原写法完全等价；被隐藏剔除时记账延后（见上） */
        window.zfScrollBottom = function (body) {
            if (!body) return;
            if (!window.zfRenderHidden(body)) { body.scrollTop = body.scrollHeight; return; }
            if (_pendingBottom.indexOf(body) < 0) _pendingBottom.push(body);
            if (!_bottomSweepTimer) _bottomSweepTimer = setTimeout(_sweepPendingBottom, 1500);
        };

        // 观察现有 + 未来新增的对话窗口（MutationObserver 兜底，防各创建路径漏挂）
        function scan() {
            document.querySelectorAll('.chatbox:not([data-zf-lazy])').forEach(function (box) {
                box.setAttribute('data-zf-lazy', '1');
                io.observe(box);
            });
        }
        scan();
        var mo = new MutationObserver(function () { scan(); });
        try { mo.observe(document.getElementById('canvasContent') || document.getElementById('canvasArea') || document.body, { childList: true, subtree: false }); }
        catch (e) { mo.observe(document.body, { childList: true, subtree: true }); }

        // 拖拽中的窗口临时摘掉休眠标记（拖拽预览需要真实渲染）；
        // pointerup 后重新回观察队列
        document.addEventListener('pointerdown', function (ev) {
            var box = ev.target.closest && ev.target.closest('.chatbox');
            if (box) { box._zfDragging = true; box.classList.remove('zf-offscreen'); }
        }, true);
        document.addEventListener('pointerup', function (ev) {
            var box = ev.target.closest && ev.target.closest('.chatbox');
            if (box) { box._zfDragging = false; }
        }, true);
    } catch (e) { console.warn('[zf-lazy-offscreen] init failed', e); }
})();
;
