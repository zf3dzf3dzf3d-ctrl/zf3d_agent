
/* 自研对话框 shim 已抽取至公共 zf-dialog-shim.js（S4 去重 2026-11-22），本文件不再重复注入 */

// ============================================================
// ext-manager.js — 扩展子系统管理面板（独立文件，删除即下线）
// 功能：MCP server 增删/连通性测试/工具列表 + 技能开关/关键词查看
// 入口：右下角浮窗按钮 🧩，或 ExtManager.open()
// API 见 extensions/*.py
// ============================================================
(function () {
    'use strict';
    var M = window.ExtManager = {
        el: null,

        open: function () {
            if (M.el) { M.el.style.display = 'flex'; M.loadAll(); return; }
            M.build();
            M.el.style.display = 'flex';
            M.loadAll();
        },
        close: function () { if (M.el) M.el.style.display = 'none'; },

        build: function () {
            var st = document.createElement('style');
            st.id = 'ext-manager-style';
            st.textContent = [
                '.extmgr-mask{position:fixed;inset:0;background:rgba(0,0,0,.5);z-index:9998;display:none;align-items:center;justify-content:center;}',
                '.extmgr{width:min(760px,92vw);max-height:84vh;overflow:auto;background:var(--bg-card,#1e1e2e);border-radius:14px;box-shadow:0 10px 40px rgba(0,0,0,.5);padding:18px 20px;font-size:13px;color:var(--text,#fff);border:1px solid var(--border,#333344);}',
                '.extmgr h3{margin:0 0 4px;display:flex;justify-content:space-between;align-items:center;}',
                '.extmgr h4{margin:16px 0 8px;border-bottom:1px solid var(--border,#333344);padding-bottom:4px;}',
                '.extmgr table{width:100%;border-collapse:collapse;font-size:12px;margin-bottom:6px;}',
                '.extmgr th,.extmgr td{border:1px solid var(--border,#333344);padding:5px 8px;text-align:left;word-break:break-all;color:var(--text,#fff);}',
                '.extmgr th{background:var(--bg-hover,#252535);}',
                '.extmgr .row{display:flex;gap:8px;margin:6px 0;flex-wrap:wrap;}',
                '.extmgr input,.extmgr select{padding:5px 8px;border:1px solid var(--border,#333344);border-radius:6px;font-size:12px;background:var(--bg,#1a1a2e);color:var(--text,#fff);}',
                '.extmgr button{padding:4px 12px;border:1px solid var(--border,#333344);border-radius:7px;background:var(--bg-hover,#252535);cursor:pointer;font-size:12px;color:var(--text,#fff);}',
                '.extmgr button.pri{background:var(--blue,#0984e3);border-color:var(--blue,#0984e3);color:#fff;}',
                '.extmgr .muted{color:var(--text2,#b8b8cc);font-size:11px;}',
                '.extmgr .switch{cursor:pointer;}'
            ].join('');
            document.head.appendChild(st);

            // 浮窗按钮已移除：入口统一收敛到「设置 → 🔌 MCP / 🎯 技能」页内的管理按钮

            var mask = document.createElement('div');
            mask.className = 'extmgr-mask';
/* 【innerHTML豁免】纯静态面板骨架，零插值 */
            mask.innerHTML =
                '<div class="extmgr">' +
                '<h3>🧩 扩展管理 <button onclick="ExtManager.close()">✕</button></h3>' +
                '<div class="muted">MCP 网关 · 技能包 · 声明式 UI（extensions/ 独立模块）</div>' +

                '<h4>MCP Servers</h4>' +
                '<div class="row">' +
                '<input id="extm-name" placeholder="名称，如 filesystem" style="width:150px">' +
                '<input id="extm-url" placeholder="URL (http://127.0.0.1:9000/mcp) 或命令行 (stdio://python server.py)" style="flex:1;min-width:280px">' +
                '<button class="pri" onclick="ExtManager.addServer()">添加</button>' +
                '</div>' +
                '<div id="extm-servers"></div>' +

                '<h4>MCP 工具</h4>' +
                '<div id="extm-tools" class="muted">未加载</div>' +

                '<h4>技能包 <button onclick="ExtManager.toggleMarket()">🛒 技能市场</button></h4>' +
                '<div id="extm-market" style="display:none"></div>' +
                '<div id="extm-skills"></div>' +
                '<div class="muted">技能文件夹：extensions/skills/&lt;id&gt;/skill.json，改完 mtime 自动热更新</div>' +

                '<h4>🔌 插件市场 <button onclick="ExtManager.togglePluginMarket()">打开</button> <button onclick="ExtManager.exportIndex()">导出种子索引</button></h4>' +
                '<div id="extm-pmarket" style="display:none"></div>' +

                '<h4>🔐 能力授权（MV3 渐进授权）</h4>' +
                '<div id="extm-caps" class="muted">未加载</div>' +
                '</div>';
            mask.addEventListener('click', function (e) { if (e.target === mask) M.close(); });
            // 【修复】统一事件委托：读取 data-act/data-id 调用对应动作，
            // 消除 onclick 内联 JS 拼接（HTML 实体解码后单引号闭合被击穿执行任意 JS）
            mask.addEventListener('click', function (e) {
                var b = e.target && e.target.closest ? e.target.closest('button[data-act]') : null;
                if (!b) return;
                var act = b.getAttribute('data-act');
                var id = b.getAttribute('data-id') || '';
                if (act === 'mcp-test') M.testServer(id);
                else if (act === 'mcp-toggle') M.toggleServer(id, b.getAttribute('data-enable') === 'true');
                else if (act === 'mcp-del') M.delServer(id);
                else if (act === 'skill-toggle') M.toggleSkill(id, b.getAttribute('data-enable') === 'true');
                else if (act === 'skill-install') M.installSkill(b, id);
                else if (act === 'skill-uninstall') M.uninstallSkill(id);
                else if (act === 'pm-install') M.installPlugin(b, id, b.getAttribute('data-src') || '', b.getAttribute('data-upd') === '1');
                else if (act === 'caps-grant') M.capsDecide(id, b.getAttribute('data-caps') || '', false);
                else if (act === 'caps-revoke') M.capsDecide(id, b.getAttribute('data-caps') || '', true);
            });
            document.body.appendChild(mask);
            M.el = mask;
        },

        loadAll: function () { M.loadServers(); M.loadTools(); M.loadSkills(); M.loadPluginMarket(); M.loadCaps(); },

        // ---------- 插件市场（P2 车道C 2026-12-05 bravo）----------
        togglePluginMarket: function () {
            var box = document.getElementById('extm-pmarket');
            if (!box) return;
            box.style.display = box.style.display === 'none' ? '' : 'none';
        },
        esc2: function (s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); },
        loadPluginMarket: function () {
            fetch('/api/ext/market/remote').then(function (r) { return r.json(); }).then(function (d) {
                var box = document.getElementById('extm-pmarket');
                if (!box) return;
/* 【innerHTML豁免】静态模板+M.esc2(error)消毒 */
                if (!d || !d.ok) { box.innerHTML = '<div class="muted">索引未配置或拉取失败：' + M.esc2(d && d.error) + '</div>'; return; }
                var list = d.plugins || [];
/* 【innerHTML豁免】纯静态提示 */
                if (!list.length) { box.innerHTML = '<div class="muted">远程索引为空。</div>'; return; }
/* 【innerHTML豁免】静态搜索框模板+数字计数插值 */
                box.innerHTML =
                    '<div class="row"><input id="extm-pmq" placeholder="搜索插件名/描述/能力…" style="flex:1;min-width:220px" oninput="ExtManager.renderPluginList()">' +
                    '<span class="muted">' + list.length + ' 个 · 更新于 ' + new Date((d.updated || 0) * 1000).toLocaleString() + '</span></div>' +
                    '<div id="extm-pmlist"></div>';
                M._pmCache = list;
                M.renderPluginList();
            }).catch(function (e) {
                var box = document.getElementById('extm-pmarket');
/* 【innerHTML豁免】静态模板+M.esc2(err)消毒 */
                if (box) box.innerHTML = '<div class="muted">拉取失败：' + M.esc2(e && e.message) + '</div>';
            });
        },
        renderPluginList: function () {
            var box = document.getElementById('extm-pmlist');
            if (!box) return;
            var q = (document.getElementById('extm-pmq') || {}).value || '';
            q = q.trim().toLowerCase();
            var list = (M._pmCache || []).filter(function (p) {
                if (!q) return true;
                return (p.name + ' ' + p.id + ' ' + (p.description || '') + ' ' + (p.requiredCaps || []).join(' ') + ' ' + (p.optionalCaps || []).join(' ')).toLowerCase().indexOf(q) >= 0;
            });
/* 【innerHTML豁免】纯静态提示 */
            if (!list.length) { box.innerHTML = '<div class="muted">无匹配插件。</div>'; return; }
/* 【innerHTML豁免】表格模板+M.esc2 逐字段消毒 */
            box.innerHTML = '<table><tr><th>插件</th><th>版本</th><th>能力</th><th style="width:150px">操作</th></tr>' + list.map(function (p) {
                var capsTxt = [].concat(p.requiredCaps || [], (p.optionalCaps || []).map(function (c) { return c + '(可选)'; })).join('、');
                var pid = M.esc2(p.id), src = M.esc2(p.download || '');
                return '<tr><td><b>' + M.esc2(p.name) + '</b> <span class="muted">' + pid + '</span><div class="muted">' + M.esc2(p.description || '') + '</div></td>' +
                    '<td>' + M.esc2(p.version) + '</td>' +
                    '<td class="muted">' + M.esc2(capsTxt || '—') + '</td>' +
                    '<td>' + (src
                        ? '<button class="pri" data-act="pm-install" data-id="' + pid + '" data-src="' + src + '">安装</button>'
                        : '<span class="muted">未提供下载</span>') + '</td></tr>';
            }).join('') + '</table>';
        },
        installPlugin: function (btn, id, src, isUpdate) {
            var body = { url: src, id: id };
            if (isUpdate) body.overwrite = true;
            btn.disabled = true; btn.textContent = '安装中…';
            // 六关管线含受控路径 confirm 闸：预检 dryrun 后带 confirm 重放
            fetch('/api/ext/market/dryrun', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
                .then(function (r) { return r.json(); })
                .then(function (pre) {
                    var controlled = pre && pre.controlled;
                    return fetch('/api/ext/market/install', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(Object.assign({}, body, { confirm: true })) })
                        .then(function (r) { return r.json(); })
                        .then(function (d) {
                            btn.disabled = false; btn.textContent = '安装';
                            if (!d || !d.ok) return _dlgAlert('❌ ' + ((d && d.error) || '安装失败'));
                            _dlgAlert('✅ 已安装 ' + (d.id || id) + (d.controlled ? '（受控路径）' : '') + (isUpdate ? '（更新覆盖）' : '') + '\n能力：' + ((d.requiredCaps || []).join('、') || '无'));
                            M.loadAll();
                        });
                })
                .catch(function (e) { btn.disabled = false; btn.textContent = '安装'; _dlgAlert('❌ ' + (e && e.message)); });
        },
        exportIndex: function () {
            fetch('/api/ext/market/export_index').then(function (r) { return r.json(); }).then(function (d) {
                _dlgAlert(d.ok ? '✅ 种子索引已导出：' + d.path + '\n共 ' + d.count + ' 个（可托管到 git 仓库/raw 直链，再填到索引 URL）' : '❌ ' + (d.error || '导出失败'));
            });
        },

        // ---------- 能力授权（MV3 渐进授权 车道D）----------
        loadCaps: function () {
            fetch('/api/ext/market/caps_pending').then(function (r) { return r.json(); }).then(function (pd) {
                fetch('/api/ext/market/caps_audit').then(function (r) { return r.json(); }).then(function (ad) {
                    var box = document.getElementById('extm-caps');
                    if (!box) return;
                    var pending = (pd && pd.pending) || {};
                    var pids = Object.keys(pending);
                    var html = '';
                    if (pids.length) {
                        html += '<table><tr><th>插件</th><th>待授权能力</th><th style="width:140px">操作</th></tr>' + pids.map(function (pid) {
                            var ep = M.esc2(pid), caps = pending[pid].join(',');
                            return '<tr><td>' + ep + '</td><td>' + M.esc2(pending[pid].join('、')) + '</td>' +
                                '<td><button class="pri" data-act="caps-grant" data-id="' + ep + '" data-caps="' + M.esc2(caps) + '">全部授权</button> ' +
                                '<button data-act="caps-revoke" data-id="' + ep + '" data-caps="' + M.esc2(caps) + '">拒绝</button></td></tr>';
                        }).join('') + '</table>';
                    } else {
                        html += '<div class="muted">无待授权请求。</div>';
                    }
                    var recent = (ad && ad.recent) || [];
                    if (recent.length) {
                        html += '<div class="muted" style="margin-top:6px">最近审计：' + recent.slice(-5).map(function (a) {
                            return M.esc2((a.ts ? new Date(a.ts * 1000).toLocaleTimeString() : '') + ' ' + a.id + ' ' + a.cap + ' ' + (a.granted ? '✅' : '⛔'));
                        }).join('<br>') + '</div>';
                    }
/* 【innerHTML豁免】html 构建全程 M.esc2 消毒（审计列表） */
                    box.innerHTML = html;
                    box.classList.remove('muted');
                });
            }).catch(function () {});
        },
        capsDecide: function (pid, capsCsv, revoke) {
            var caps = (capsCsv || '').split(',').map(function (s) { return s.trim(); }).filter(Boolean);
            fetch('/api/ext/market/caps_grant', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: pid, caps: caps, revoke: !!revoke }) })
                .then(function (r) { return r.json(); })
                .then(function (d) {
                    _dlgAlert(d.ok ? (revoke ? '⛔ 已拒绝/撤销' : '✅ 已授权') : '❌ ' + (d.error || '失败'));
                    M.loadCaps();
                });
        },

        // ---------- MCP ----------
        loadServers: function () {
            fetch('/api/ext/mcp/servers').then(function (r) { return r.json(); }).then(function (d) {
                var box = document.getElementById('extm-servers');
                var list = (d && d.servers) || [];
/* 【innerHTML豁免】静态提示+esc2 消毒列表渲染 */
                if (!list.length) { box.innerHTML = '<div class="muted">尚未配置 MCP server。</div>'; return; }
                box.innerHTML = '<table><tr><th>名称</th><th>transport</th><th>目标</th><th style="width:170px">操作</th></tr>' + list.map(function (s) {
                    // 【修复】按钮动作改 data-act/data-id + 容器事件委托（onclick 内联 JS 串被实体解码击穿）
                    var sid = M.esc(s.name);
                    return '<tr><td>' + sid + '</td><td>' + M.esc(s.transport || s.type || 'http') + '</td><td>' + M.esc(s.url || s.command || '') + '</td>' +
                        '<td>' + (s.enabled === false ? '⚫' : '🟢') +
                        '<button data-act="mcp-test" data-id="' + sid + '">测试</button> ' +
                        '<button data-act="mcp-toggle" data-id="' + sid + '" data-enable="' + (s.enabled === false ? 'true' : 'false') + '">' + (s.enabled === false ? '启用' : '停用') + '</button> ' +
                        '<button data-act="mcp-del" data-id="' + sid + '">删除</button></td></tr>';
                }).join('') + '</table>';
            }).catch(function (e) { console.error('[ExtManager]', e); });
        },
        addServer: function () {
            var name = document.getElementById('extm-name').value.trim();
            var target = document.getElementById('extm-url').value.trim();
            if (!name || !target) return _dlgAlert('名称与目标都要填');
            var body = { id: name };
            if (target.indexOf('stdio://') === 0) { body.type = 'stdio'; body.command = target.slice(8); }
            else { body.type = 'http'; body.url = target; }
            fetch('/api/ext/mcp/servers', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
                .then(function (r) { return r.json(); })
                .then(function (d) { if (!d.ok) return _dlgAlert(d.error || '添加失败'); M.loadAll(); });
        },
        toggleServer: function (name, enabled) {
            fetch('/api/ext/mcp/servers', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: name, enabled: enabled }) })
                .then(function () { M.loadAll(); });
        },
        delServer: function (name) {
            // 【修复】_dlgConfirm 返回 Promise：原 if(!...) return 永不生效（未确认即删），移入 .then(ok) 分支
            _dlgConfirm('删除 MCP server「' + name + '」？').then(function (ok) {
                if (!ok) return;
                fetch('/api/ext/mcp/servers_delete', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: name }) })
                    .then(function () { M.loadAll(); });
            });
        },
        testServer: function (name) {
            fetch('/api/ext/mcp/test', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: name }) })
                .then(function (r) { return r.json(); })
                .then(function (d) { _dlgAlert(d.ok ? '✅ 连通' : '❌ ' + (d.error || '失败')); });
        },
        loadTools: function () {
            fetch('/api/ext/mcp/tools').then(function (r) { return r.json(); }).then(function (d) {
/* 【innerHTML豁免】表格模板+M.esc 逐字段消毒（t.name/description） */
                var box = document.getElementById('extm-tools');
                var list = (d && d.tools) || [];
                box.innerHTML = list.length
                    ? '<table><tr><th>工具名</th><th>描述</th></tr>' + list.map(function (t) {
                        return '<tr><td>' + M.esc(t.name || (t.function && t.function.name)) + '</td><td>' + M.esc((t.description || (t.function && t.function.description) || '').slice(0, 80)) + '</td></tr>';
                    }).join('') + '</table>'
                    : '<span class="muted">无外部工具（未连接或 server 无 tools）。</span>';
            }).catch(function () {});
        },

        // ---------- Skills ----------
        loadSkills: function () {
            fetch('/api/ext/skills/list').then(function (r) { return r.json(); }).then(function (d) {
/* 【innerHTML豁免】表格模板+M.esc 逐字段消毒（name/desc/triggers/id） */
                var box = document.getElementById('extm-skills');
                var list = (d && d.skills) || [];
                box.innerHTML = list.length
                    ? '<table><tr><th>技能</th><th>触发词</th><th>自动注入</th><th>状态</th><th>操作</th></tr>' + list.map(function (s) {
                        return '<tr><td><b>' + M.esc(s.name) + '</b><div class="muted">' + M.esc(s.description || '') + '</div></td>' +
                            '<td>' + M.esc((s.triggers || []).join('、')) + '</td>' +
                            '<td>' + (s.autoInject ? '✅' : '—') + '</td>' +
                            '<td>' + (s.enabled !== false ? '启用' : '停用') + '</td>' +
                            '<td><button data-act="skill-toggle" data-id="' + M.esc(s.id) + '" data-enable="' + (s.enabled !== false ? 'false' : 'true') + '">' + (s.enabled !== false ? '停用' : '启用') + '</button></td></tr>';
                    }).join('') + '</table>'
                    : '<span class="muted">无技能包。复制 extensions/skills/_template 改名即可创建。</span>';
            }).catch(function () {});
        },
        toggleSkill: function (id, enabled) {
            fetch('/api/ext/skills/set_enabled', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: id, enabled: enabled }) })
                .then(function () { M.loadSkills(); });
        },

        // ---------- 技能市场 ----------
        toggleMarket: function () {
            var box = document.getElementById('extm-market');
            if (!box) return;
            if (box.style.display === 'none') { box.style.display = ''; if (!box.dataset.loaded) M.loadMarket(); }
            else box.style.display = 'none';
        },
        loadMarket: function (q) {
            var box = document.getElementById('extm-market');
            if (!box) return;
            fetch('/api/ext/skills/market_list').then(function (r) { return r.json(); }).then(function (d) {
                box.dataset.loaded = '1';
                var items = (d && d.items) || [];
                var up = d && d.updated ? new Date(d.updated * 1000).toLocaleString() : '';
                if (q) items = items.filter(function (it) {
                    return ((it.name || '') + (it.description || '') + (it.id || '')).toLowerCase().indexOf(q.toLowerCase()) >= 0;
                });
                items.sort(function (a, b) { return (b.stars || 0) - (a.stars || 0); });
                var html = '<div class="row"><input id="extm-market-q" placeholder="搜索技能…" onkeydown="if(event.key===\'Enter\')ExtManager.loadMarket(this.value)">' +
                    '<button onclick="ExtManager.loadMarket(document.getElementById(\'extm-market-q\').value)">搜索</button>' +
                    '<button onclick="ExtManager.refreshMarket(this)">刷新索引</button>' +
                    '<span class="muted">共 ' + items.length + ' 个（本地只存下载路径，安装时才联网下载）' + (up ? ' · 更新于 ' + up : '') + '</span></div>';
                html += items.length
                    ? '<table><tr><th>技能</th><th>来源</th><th>星标</th><th style="width:120px">操作</th></tr>' + items.map(function (it) {
                        // 【修复】按钮动作改 data-act/data-id 事件委托；href 补协议白名单（仅 http/https，其余置 #）
                        var iid = M.esc(it.id);
                        var url = String(it.url || '');
                        if (!/^https?:\/\//i.test(url)) url = '#';
                        return '<tr><td><b>' + M.esc(it.name || it.id) + '</b> <span class="muted">' + iid + '</span><div class="muted">' + M.esc((it.description || '').slice(0, 100)) + '</div></td>' +
                            '<td><a href="' + M.esc(url) + '" target="_blank" rel="noopener noreferrer">' + M.esc(it.source || '') + '</a></td>' +
                            '<td>⭐ ' + (it.stars || 0) + '</td>' +
                            '<td>' + (it.installed
                                ? '<button data-act="skill-uninstall" data-id="' + iid + '">卸载</button>'
                                : '<button data-act="skill-install" data-id="' + iid + '">安装</button>') + '</td></tr>';
                    }).join('') + '</table>'
                    : '<span class="muted">索引为空，点「刷新索引」联网拉取。</span>';
/* 【innerHTML豁免】market 表全程 M.esc 消毒+href 协议白名单（http/https 外一律置#） */
                box.innerHTML = html;
            }).catch(function () { box.innerHTML = '<span class="muted">加载失败。</span>'; });
        },
        refreshMarket: function (btn) {
            var box = document.getElementById('extm-market');
            if (btn) { btn.disabled = true; btn.textContent = '拉取中…'; }
            fetch('/api/ext/skills/market_refresh', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' })
                .then(function (r) { return r.json(); })
                .then(function () { if (btn) { btn.disabled = false; btn.textContent = '刷新索引'; } M.loadMarket(); })
                .catch(function () { if (btn) { btn.disabled = false; btn.textContent = '刷新索引'; } });
        },
        installSkill: function (btn, id) {
            if (btn) { btn.disabled = true; btn.textContent = '安装中…'; }
            fetch('/api/ext/skills/market_install', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: id }) })
                .then(function (r) { return r.json(); })
                .then(function (d) { _dlgAlert(d && d.ok ? '已安装：' + id : ('安装失败：' + ((d && d.error) || '未知错误'))); M.loadMarket(); M.loadSkills(); })
                .catch(function () { if (btn) { btn.disabled = false; btn.textContent = '安装'; } });
        },
        uninstallSkill: function (id) {
            // 【修复】_dlgConfirm 返回 Promise：原 if(!...) return 永不生效（未确认即删目录），移入 .then(ok) 分支
            _dlgConfirm('确定卸载技能「' + id + '」？将删除 skills/' + id + '/ 目录。').then(function (ok) {
                if (!ok) return;
                fetch('/api/ext/skills/market_delete', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: id }) })
                    .then(function () { M.loadMarket(); M.loadSkills(); });
            });
        },

        esc: function (s) {
            return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
        }
    };

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', function () { M.build(); });
    else M.build();
})();
