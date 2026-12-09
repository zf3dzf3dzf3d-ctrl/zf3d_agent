/* ============================================================
 * app-workbench-viewer.js —— 工作台「文件」面板：多标签文本/代码/Markdown 查看编辑
 * - md 用 marked 渲染；代码用 highlight.js（VSCode Dark+ 配色，见 highlight-theme.min.css）
 * - 复用后端 /api/fs/text（读）与 /api/fs/text-save（写，GBK 兼容）
 * - 挂在工作台抽屉 data-wbwork="files" 面板内，多文件标签切换
 * ============================================================ */
(function () {
    'use strict';
    if (window.WBFileViewer) return;

    var MAX_TABS = 10;
    var LANG_MAP = {
        js: 'javascript', mjs: 'javascript', ts: 'typescript', jsx: 'javascript', tsx: 'javascript',
        py: 'python', html: 'xml', htm: 'xml', vue: 'xml', xml: 'xml', svg: 'xml',
        css: 'css', scss: 'scss', less: 'less', json: 'json', md: 'markdown', markdown: 'markdown',
        sh: 'bash', bat: 'bat', cmd: 'bat', ps1: 'powershell', yml: 'yaml', yaml: 'yaml',
        java: 'java', c: 'c', h: 'c', cpp: 'cpp', hpp: 'cpp', cs: 'csharp', go: 'go',
        rs: 'rust', rb: 'ruby', php: 'php', sql: 'sql', lua: 'lua', ini: 'ini', toml: 'ini',
        txt: 'plaintext', log: 'plaintext'
    };
    var tabs = [];          // {path, name, text, orig, dirty, mode: 'view'|'edit'}
    var activePath = null;
    var rootBuilt = false, tabBar, content;
    var loadingPaths = {};  // 【2026-11-23】防同路径并发 fetch 造成重复标签（卡片「打开」连点/懒构建延迟重试场景）
    // 【对话独立】每个对话各自维护文件标签状态，切换对话互不串台
    var convStore = {};     // cid -> {tabs, activePath}
    var curCid = null;
    function curConvId() {
        try { if (window.Tools && Tools.currentChatId) return 'c:' + Tools.currentChatId; } catch (e) {}
        try { if (window.App && App.curSlot) return 's:' + App.curSlot; } catch (e) {}
        return 'default';
    }
    function ensureConv() {
        var cid = curConvId();
        if (cid === curCid) return;
        if (curCid !== null) convStore[curCid] = { tabs: tabs, activePath: activePath };
        var st = convStore[cid];
        if (!st) { st = { tabs: [], activePath: null }; convStore[cid] = st; }
        curCid = cid;
        tabs = st.tabs; activePath = st.activePath;
        rootBuilt = false;   // 重建面板 DOM，渲染本对话自己的标签
        buildRoot();
    }
    // 切到「📝 文本」页签时检查对话是否已切换（防串台）。
    // 【2026-11-23 多对话】手动点页签同样按被点击抽屉所属聊天框刷新宿主（preferredBox）：
    // 否则卡片上次打开留下的旧宿主会把内容重建进错误抽屉，表现为点了页签却是空的。
    document.addEventListener('click', function (e) {
        var b = e.target && e.target.closest && e.target.closest('.wb-tab[data-wbtab="files"]');
        if (!b) return;
        try { preferredBox = b.closest('.chatbox, .chat-box, .chat-node') || preferredBox; } catch (e2) {}
        ensureConv();
    }, true);

    function esq(s) { var d = document.createElement('div'); d.textContent = s == null ? '' : String(s); return d.innerHTML; }
    function ext(name) { var m = /\.([a-z0-9]+)$/i.exec(name || ''); return m ? m[1].toLowerCase() : ''; }
    function isMd(name) { return ext(name) === 'md' || ext(name) === 'markdown'; }

    var preferredBox = null;   // 【2026-11-23】本次 open 的目标抽屉宿主（卡片传入；调用级，不串其他入口）
    /* 多聊天框场景：open(hostBox) 指定时优先取该聊天框内部的抽屉，避免文件渲染进
       DOM 首个聊天框的抽屉；未指定（文件树/工具卡等旧调用）回退全局首个，行为不变。 */
    function drawerEl() {
        try {
            if (preferredBox && preferredBox.querySelector) {
                var d = preferredBox.querySelector('.wb-drawer');
                if (d) return d;
            }
        } catch (e) {}
        return document.querySelector('.wb-drawer');
    }
    function paneEl() {
        var d = drawerEl(); if (!d) return null;
        return d.querySelector('.wb-workbench[data-wbwork="files"]');
    }
    function activateFilesTab() {
        var d = drawerEl(); if (!d) return;
        var btn = d.querySelector('.wb-tab[data-wbtab="files"]');
        if (btn && !btn.classList.contains('active')) btn.click();
    }

    function buildRoot() {
        if (rootBuilt) return;
        var pane = paneEl(); if (!pane) return;
        pane.innerHTML = '';
        pane.style.cssText = 'display:none;flex-direction:column;height:100%;min-height:0;background:#1e1e1e';
        tabBar = document.createElement('div');
        tabBar.className = 'wfv-tabbar';
        content = document.createElement('div');
        content.className = 'wfv-content';
        var empty = document.createElement('div');
        empty.className = 'wfv-empty';
        empty.innerHTML = '📄 在左侧文件树中双击 md / 代码 / 文本文件，即在此打开标签<br>支持 Markdown 渲染与代码高亮（VSCode Dark+）';
        content.appendChild(empty);
        pane.appendChild(tabBar);
        pane.appendChild(content);
        rootBuilt = true;
    }

    function renderTabBar() {
        tabBar.innerHTML = '';
        tabs.forEach(function (t) {
            var b = document.createElement('div');
            b.className = 'wfv-tab' + (t.path === activePath ? ' active' : '');
            /* 【v2.1 打开动画】新开标签挂入场类；动画结束后摘类，保证二次渲染不重播 */
            if (t._justOpened) {
                t._justOpened = false;
                b.classList.add('wfv-tab-enter');
                b.addEventListener('animationend', function h(ev) {
                    if (ev.animationName === 'wfvTabIn') { b.classList.remove('wfv-tab-enter'); b.removeEventListener('animationend', h); }
                });
            }
            b.title = t.path;
            var icon = isMd(t.name) ? '📝' : '📄';
            b.innerHTML = '<span class="wfv-tab-ico">' + icon + '</span><span class="wfv-tab-name">' + esq(t.name) +
                (t.dirty ? '<i class="wfv-dot" title="未保存">●</i>' : '') +
                '</span><span class="wfv-tab-close" title="关闭">×</span>';
            b.querySelector('.wfv-tab-close').addEventListener('click', function (e) { e.stopPropagation(); closeTab(t.path); });
            b.addEventListener('click', function () { activePath = t.path; renderTabBar(); renderContent(); });
            tabBar.appendChild(b);
        });
    }

    function findTab(p) { for (var i = 0; i < tabs.length; i++) if (tabs[i].path === p) return tabs[i]; return null; }

    function closeTab(p) {
        var t = findTab(p); if (!t) return;
        if (t.dirty) {
            var ask = (typeof ConfirmDialog !== 'undefined' && ConfirmDialog.confirm)
                ? ConfirmDialog.confirm({ title: '关闭标签', message: '「' + t.name + '」有未保存修改，确定关闭？', okText: '关闭', danger: true })
                : (typeof _dlgConfirm === 'function' ? _dlgConfirm('「' + t.name + '」有未保存修改，确定关闭？') : null);
            if (!ask) return;
            ask.then(function (ok) { if (ok) _closeTabNow(p); });
            return;
        }
        _closeTabNow(p);
    }

    function _closeTabNow(p) {
        var t = findTab(p); if (!t) return;
        tabs.splice(tabs.indexOf(t), 1);
        if (activePath === p) activePath = tabs.length ? tabs[tabs.length - 1].path : null;
        renderTabBar(); renderContent();
    }

    function sanitizeMd(container) {
        container.querySelectorAll('script,iframe,object,embed,form').forEach(function (n) { n.remove(); });
        container.querySelectorAll('*').forEach(function (n) {
            Array.prototype.slice.call(n.attributes).forEach(function (a) {
                if (/^on/i.test(a.name) || (a.name === 'href' && /^\s*javascript:/i.test(a.value))) n.removeAttribute(a.name);
            });
        });
    }

    function renderContent() {
        Array.prototype.forEach.call(content.childNodes, function (n) { if (!n.classList || !n.classList.contains('wfv-empty')) n.remove(); });
        var empty = content.querySelector('.wfv-empty');
        if (empty) empty.style.display = tabs.length ? 'none' : '';
        var t = findTab(activePath);
        if (!t) return;
        var view = document.createElement('div');
        view.className = 'wfv-view';
        view.dataset.wfvpath = t.path;
        // 工具栏
        var bar = document.createElement('div');
        bar.className = 'wfv-toolbar';
        var modeBtn = document.createElement('button');
        modeBtn.className = 'wfv-btn';
        if (isMd(t.name)) modeBtn.textContent = t.mode === 'edit' ? '📖 预览' : '✏️ 编辑源码';
        else modeBtn.textContent = t.mode === 'edit' ? '👁 高亮预览' : '✏️ 编辑';
        modeBtn.addEventListener('click', function () { t.mode = t.mode === 'edit' ? 'view' : 'edit'; renderContent(); });
        var status = document.createElement('span');
        status.className = 'wfv-status';
        if (t.dirty) { status.textContent = '● 未保存'; status.style.color = '#e2c08d'; }
        var saveBtn = document.createElement('button');
        saveBtn.className = 'wfv-btn wfv-save';
        saveBtn.textContent = '💾 保存 (Ctrl+S)';
        saveBtn.addEventListener('click', function () { doSave(t); });
        bar.appendChild(modeBtn); bar.appendChild(status); bar.appendChild(saveBtn);
        view.appendChild(bar);
        // 内容区
        var body = document.createElement('div');
        body.className = 'wfv-body';
        if (t.mode === 'edit') {
            var ta = document.createElement('textarea');
            ta.className = 'wfv-editor';
            ta.value = t.text; ta.spellcheck = false; ta.wrap = 'off';
            ta.addEventListener('input', function () {
                t.text = ta.value;
                var d = t.text !== t.orig;
                if (d !== t.dirty) { t.dirty = d; renderTabBar(); status.textContent = d ? '● 未保存' : ''; status.style.color = d ? '#e2c08d' : ''; }
            });
            ta.addEventListener('keydown', function (e) {
                if (e.key === 'Tab') {
                    e.preventDefault();
                    var s = ta.selectionStart, en = ta.selectionEnd, v = ta.value;
                    ta.value = v.slice(0, s) + '    ' + v.slice(en);
                    ta.selectionStart = ta.selectionEnd = s + 4;
                    ta.dispatchEvent(new Event('input'));
                }
            });
            body.appendChild(ta);
            setTimeout(function () { ta.focus(); }, 30);
        } else if (t.diffMode) {
                /* 【2026-12-02 用户令】diff 视图：只渲染有差异的行（- 旧行 / + 新行 / @@ 区块），非全文 */
                var dhead = document.createElement('div');
                dhead.className = 'wfv-diff-head';
                dhead.textContent = t.diffHead || '';
                body.appendChild(dhead);
                var dpre = document.createElement('pre');
                dpre.className = 'wfv-code wfv-diff';
                var lines = String(t.text || '').split('\n');
                var dmax = 2000;
                var frag = document.createDocumentFragment();
                for (var li = 0; li < lines.length && li < dmax; li++) {
                    var ln = lines[li];
                    var dln = document.createElement('div');
                    dln.className = 'wfv-diff-line ' + (ln.indexOf('--- ') === 0 ? 'd-file' : (ln.indexOf('+++ ') === 0 ? 'd-file' : (ln.indexOf('@@') === 0 ? 'd-hunk' : (ln.indexOf('-') === 0 ? 'd-del' : (ln.indexOf('+') === 0 ? 'd-add' : '')))));
                    dln.textContent = ln.length > 500 ? ln.slice(0, 500) + '…' : ln;
                    frag.appendChild(dln);
                }
                if (lines.length > dmax) {
                    var dmore = document.createElement('div');
                    dmore.className = 'wfv-diff-line d-hunk';
                    dmore.textContent = '……（超出 2000 行已截断，共 ' + lines.length + ' 行差异）';
                    frag.appendChild(dmore);
                }
                dpre.appendChild(frag);
                body.appendChild(dpre);
        } else if (isMd(t.name) && (window.ZFMD || window.marked)) {
            var md = document.createElement('div');
            md.className = 'wfv-markdown';
            // 统一渲染层 ZFMD（表格/序号/###标题/*** ** * 全套）；下方 sanitizeMd 仍做二次净化
            try {
                md.innerHTML = window.ZFMD
                    ? ZFMD.render(t.text, { wrap: 'zfmd' })
                    : (window.marked.parse ? window.marked.parse(t.text) : window.marked(t.text));
            } catch (e) { md.textContent = t.text; }
            sanitizeMd(md);
            body.appendChild(md);
        } else {
            var pre = document.createElement('pre');
            pre.className = 'wfv-code hljs';
            var code = document.createElement('code');
            var lang = LANG_MAP[ext(t.name)];
            var ok = false;
            try {
                if (window.hljs && lang && window.hljs.getLanguage(lang)) {
                    code.innerHTML = window.hljs.highlight(t.text, { language: lang, ignoreIllegals: true }).value;
                    ok = true;
                } else if (window.hljs) {
                    var r = window.hljs.highlightAuto(t.text);
                    code.innerHTML = r.value; ok = true;
                }
            } catch (e) { ok = false; }
            if (!ok) code.textContent = t.text;
            pre.appendChild(code);
            body.appendChild(pre);
        }
        view.appendChild(body);
        content.appendChild(view);
    }

    function doSave(t) {
        if (!t) return;
        fetch('/api/fs/text-save', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ path: t.path, text: t.text })
        }).then(function (r) { return r.json(); }).then(function (d) {
            if (d && d.ok) {
                t.orig = t.text; t.dirty = false;
                renderTabBar(); renderContent();
                if (window.ToastStack && ToastStack.show) ToastStack.show('已保存: ' + t.name, 'ok');
                try { document.dispatchEvent(new CustomEvent('fttextsaved', { detail: { path: t.path } })); } catch (e) {}
            } else if (window.ToastStack && ToastStack.show) ToastStack.show('保存失败: ' + ((d && d.error) || ''), 'error');
        }).catch(function (err) {
            if (window.ToastStack && ToastStack.show) ToastStack.show('保存失败: ' + err.message, 'error');
        });
    }

    // Ctrl+S：当「文件」面板处于激活且当前标签有改动时保存
    document.addEventListener('keydown', function (e) {
        if (!((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's')) return;
        var pane = paneEl();
        if (!pane || !pane.classList.contains('active')) return;
        var t = findTab(activePath);
        if (t && t.dirty) { e.preventDefault(); doSave(t); }
    });

    function open(path, name, hostBox) {
        preferredBox = hostBox || null;   // 本次打开的目标抽屉宿主（调用级，未传=旧行为全局首个）
        var pane = paneEl();
        if (!pane) return false;   // 抽屉未就绪，调用方回退旧预览
        ensureConv();
        buildRoot();
        var exist = findTab(path);
        if (exist) { activePath = path; renderTabBar(); renderContent(); }
        else {
            if (tabs.length >= MAX_TABS) {
                if (window.ToastStack && ToastStack.show) ToastStack.show('最多同时打开 ' + MAX_TABS + ' 个文件标签', 'info');
                return true;
            }
            /* 【2026-11-23】同路径 fetch 在途时不再重复发起（只重新激活页签），防连点/延迟重试双开 */
            if (loadingPaths[path]) { activateFilesTab(); return true; }
            loadingPaths[path] = 1;
            fetch('/api/fs/text?path=' + encodeURIComponent(path)).then(function (r) {
                if (!r.ok) throw new Error('HTTP ' + r.status);
                return r.json();
            }).then(function (j) {
                delete loadingPaths[path];
                var text = (j && j.text) || '';
                tabs.push({
                    path: (j && j.path) || path,
                    name: name || (String(path).split(/[\\/]/).pop() || path),
                    text: text, orig: text, dirty: false,
                    mode: isMd(name) ? 'view' : 'view'
                });
                activePath = tabs[tabs.length - 1].path;
                /* 【v2.1 打开动画】新标签打 _justOpened 标记 → renderTabBar 挂 .wfv-tab-enter */
                tabs[tabs.length - 1]._justOpened = true;
                renderTabBar(); renderContent();
                /* 【v2.1】内容面板淡入+上移入场（wfv-body-enter，含 md 渲染/代码高亮容器） */
                var bodyEl = document.querySelector('.wfv-pane .wfv-body:not(.wfv-diff)');
                if (bodyEl) {
                    bodyEl.classList.add('wfv-body-enter');
                    bodyEl.addEventListener('animationend', function h(ev) {
                        if (ev.animationName === 'wfvBodyIn') { bodyEl.classList.remove('wfv-body-enter'); bodyEl.removeEventListener('animationend', h); }
                    });
                }
                /* 内容到位后再次确保「文本」页签处于激活——保证打开后界面直接定位到该文件 */
                activateFilesTab();
            }).catch(function (err) {
                delete loadingPaths[path];
                if (window.ToastStack && ToastStack.show) ToastStack.show('无法打开文件: ' + err.message, 'error');
            });
        }
        activateFilesTab();
        return true;
    }

    /* 【2026-12-02 用户令】diff 视图打开：拉取该文件在「本对话自验收起点→终点」的 git diff，
       只渲染有差异的行（- 旧行红 / + 新行绿 / @@ 区块蓝），不显示全文。
       数据源 POST /api/self-check/view-diff {chatId, file}（后端白名单校验文件名）。 */
    function openDiff(path, name, chatId) {
        preferredBox = preferredBox || null;
        var pane = paneEl();
        if (!pane) return false;
        ensureConv();
        buildRoot();
        var key = 'diff::' + path + '::' + (chatId || '');
        var exist = findTab(key);
        if (exist) { activePath = key; renderTabBar(); renderContent(); activateFilesTab(); return true; }
        if (tabs.length >= MAX_TABS) {
            if (window.ToastStack && ToastStack.show) ToastStack.show('最多同时打开 ' + MAX_TABS + ' 个文件标签', 'info');
            return true;
        }
        var tabName = (name || (String(path).split(/[\\/]/).pop() || path));
        var loading = document.createElement('div');
        loading.style.cssText = 'padding:14px;opacity:.6;';
        loading.textContent = '加载 diff 中…';
        var conv = activeConv && activeConv.querySelector('.wfv-content');
        if (conv) conv.appendChild(loading);
        fetch('/api/self-check/view-diff', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ chatId: chatId || '', file: path })
        }).then(function (r) { return r.json(); }).then(function (d) {
            if (loading.parentNode) loading.parentNode.removeChild(loading);
            if (!d || d.ok === false) {
                var msg = (d && d.message) || '无法获取 diff';
                if (window.ToastStack && ToastStack.show) ToastStack.show(msg, 'error');
                return;
            }
            var head = '#' + String(d.startCommit || '?') + ' → #' + String(d.endCommit || '?')
                + '  +' + (d.insertions || 0) + ' -' + (d.deletions || 0);
            var t = {
                path: key,
                name: tabName + '（本次改动 diff）',
                text: (d.diff || '').replace(/\r/g, ''),
                orig: '', dirty: false,
                mode: 'view', diffMode: true, diffHead: head
            };
            tabs.push(t);
            activePath = key;
            renderTabBar();
            renderContent();
            activateFilesTab();
        }).catch(function (err) {
            if (loading.parentNode) loading.parentNode.removeChild(loading);
            if (window.ToastStack && ToastStack.show) ToastStack.show('diff 拉取失败: ' + err.message, 'error');
        });
        return true;
    }

    window.WBFileViewer = { open: open, openDiff: openDiff };
})();
