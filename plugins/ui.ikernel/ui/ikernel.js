/* ============================================================
 * ui.ikernel —— i内核 Dock 图标与管理窗口（charlie 2026-12-03）
 * 用户夜令四要素：图标可见 / 可以使用 / 可派多个干活。
 * 经 window.ZFDockBridge {register, createAppWindow} 与主文件解耦；
 * 必须在 zf-app-dock.js 之后加载（依赖 ZFDockBridge）。
 * 业务走 /api/ikernel/*（server/routes/domain_ikernel.py 进程管理器）。
 * ============================================================ */
(function () {
    'use strict';
    var bridge = window.ZFDockBridge;
    if (!bridge || !bridge.register || !bridge.createAppWindow) { console.warn('[ui.ikernel] ZFDockBridge 未就绪，跳过'); return; }
    var register = bridge.register, createAppWindow = bridge.createAppWindow;

    /* ---------- 图标：齿轮+内核芯（与 Dock 图标家族同风格 34x34 白描线） ---------- */
    var ICON = '<svg viewBox="0 0 24 24" width="34" height="34" fill="none" stroke="#fff" stroke-width="1.1" stroke-linecap="round" stroke-linejoin="round">'
        + '<circle cx="12" cy="12" r="3.2"/>'
        + '<path d="M12 2.8v3M12 18.2v3M2.8 12h3M18.2 12h3M5.5 5.5l2.1 2.1M16.4 16.4l2.1 2.1M18.5 5.5l-2.1 2.1M7.6 16.4l-2.1 2.1"/>'
        + '<circle cx="12" cy="12" r="8.6" stroke-dasharray="2.6 2.2"/></svg>';

    /* ---------- 小工具 ---------- */
    function $(sel, root) { return (root || document).querySelector(sel); }
    function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
        });
    }
    function api(method, url, body) {
        return fetch(url, {
            method: method,
            headers: body ? { 'Content-Type': 'application/json' } : undefined,
            body: body ? JSON.stringify(body) : undefined
        }).then(function (r) { return r.json(); });
    }

    var win = null, logBox = null, listBox = null, toolSel = null, argInput = null, instSel = null;

    function logLine(msg, cls) {
        if (!logBox) return;
        var div = document.createElement('div');
        div.style.cssText = 'padding:2px 0;border-bottom:1px dashed rgba(255,255,255,.06);white-space:pre-wrap;word-break:break-all;';
        if (cls) div.style.color = cls;
        div.textContent = '[' + new Date().toLocaleTimeString() + '] ' + msg;
        logBox.appendChild(div);
        logBox.scrollTop = logBox.scrollHeight;
    }

    function refreshInstances() {
        return api('GET', '/api/ikernel/list').then(function (r) {
            if (!r || !r.ok) { logLine('实例列表失败：' + ((r && r.error) || '?'), '#ff9x9x'); return; }
            listBox.innerHTML = '';
            instSel.innerHTML = '';
            if (!r.instances.length) {
                listBox.innerHTML = '<div style="opacity:.55;padding:8px 2px;">暂无内核实例 — 点「派生新实例」启动第一个</div>';
            }
            r.instances.forEach(function (it) {
                var alive = it.alive;
                var row = document.createElement('div');
                row.style.cssText = 'display:flex;align-items:center;gap:8px;padding:6px 2px;border-bottom:1px solid rgba(255,255,255,.06);';
                row.innerHTML =
                    '<span style="width:9px;height:9px;border-radius:50%;flex:none;background:' + (alive ? '#4cd964' : '#ff5b5b') + '"></span>'
                    + '<span style="flex:1;min-width:0;"><b>' + esc(it.label) + '</b>'
                    + ' <span style="opacity:.6;font-size:12px;">' + esc(it.instance) + ' · pid ' + it.pid + ' · ' + it.uptime_s + 's · 调用 ' + (it.calls == null ? '-' : it.calls) + '</span></span>'
                    + '<button data-stop="' + esc(it.instance) + '" style="flex:none;">停</button>';
                listBox.appendChild(row);
                var opt = document.createElement('option');
                opt.value = it.instance; opt.textContent = it.label + (alive ? '' : '（已死）');
                if (!alive) opt.disabled = true;
                instSel.appendChild(opt);
            });
            var stopBtns = listBox.querySelectorAll('[data-stop]');
            for (var i = 0; i < stopBtns.length; i++) {
                (function (btn) {
                    btn.onclick = function () {
                        btn.disabled = true;
                        api('POST', '/api/ikernel/stop', { instance: btn.getAttribute('data-stop') }).then(function (r2) {
                            logLine(r2 && r2.ok ? '已停止 ' + r2.stopped : ('停止失败：' + (r2 && r2.error)), r2 && r2.ok ? null : '#ff5b5b');
                            refreshInstances();
                        });
                    };
                })(stopBtns[i]);
            }
        }).catch(function (e) { logLine('网络错误：' + e, '#ff5b5b'); });
    }

    function spawnOne() {
        logLine('派生新内核实例…');
        api('POST', '/api/ikernel/spawn', {}).then(function (r) {
            if (r && r.ok) {
                logLine('实例已就绪：' + r.instance + '（' + r.label + '，pid ' + r.pid + '，协议 ' + ((r.data && r.data.protocol) || '?') + '，工具 ' + ((r.data && r.data.tools_count) || '?') + ' 件）');
            } else {
                logLine('派生失败：' + (r && r.error), '#ff5b5b');
            }
            refreshInstances();
        }).catch(function (e) { logLine('网络错误：' + e, '#ff5b5b'); });
    }

    function loadTools() {
        var iid = instSel.value;
        if (!iid) { logLine('先派生一个内核实例', '#ffcc00'); return; }
        api('GET', '/api/ikernel/tools?instance=' + encodeURIComponent(iid)).then(function (r) {
            if (!(r && r.ok)) { logLine('取工具清单失败：' + (r && r.error), '#ff5b5b'); return; }
            var tools = (r.resp && r.resp.data && r.resp.data.tools) || [];
            toolSel.innerHTML = '';
            tools.forEach(function (t) {
                var o = document.createElement('option');
                o.value = t.name; o.textContent = t.name + ' — ' + t.desc;
                toolSel.appendChild(o);
            });
            logLine('工具清单已载入（' + tools.length + ' 件）');
        }).catch(function (e) { logLine('网络错误：' + e, '#ff5b5b'); });
    }

    function callTool() {
        var iid = instSel.value;
        var name = toolSel.value;
        if (!iid) { logLine('先派生一个内核实例', '#ffcc00'); return; }
        if (!name) { logLine('先载入工具清单', '#ffcc00'); return; }
        var args = {};
        var raw = (argInput.value || '').trim();
        if (raw) {
            try { args = JSON.parse(raw); }
            catch (e) { logLine('参数不是合法 JSON：' + e.message, '#ff5b5b'); return; }
        }
        logLine('→ ' + name + ' ' + raw);
        api('POST', '/api/ikernel/call', { instance: iid, type: 'tools/call', params: { name: name, args: args } }).then(function (r) {
            if (r && r.ok) {
                var resp = r.resp || {};
                logLine('← ' + (resp.ok ? JSON.stringify(resp.data) : ('错误 ' + (resp.error && resp.error.code) + '：' + (resp.error && resp.error.message))), resp.ok ? null : '#ff5b5b');
            } else {
                logLine('调用失败：' + (r && r.error), '#ff5b5b');
            }
            refreshInstances();
        }).catch(function (e) { logLine('网络错误：' + e, '#ff5b5b'); });
    }

    function pingAll() {
        var iid = instSel.value;
        if (!iid) { logLine('先派生一个内核实例', '#ffcc00'); return; }
        var t0 = performance.now();
        api('POST', '/api/ikernel/call', { instance: iid, type: 'tools/call', params: { name: 'kernel.ping', args: {} } }).then(function (r) {
            var ms = Math.round(performance.now() - t0);
            if (r && r.ok && r.resp && r.resp.ok) {
                logLine('pong ' + ms + 'ms（' + iid + '）');
            } else {
                logLine('ping 失败：' + ((r && r.error) || (r && r.resp && r.resp.error && r.resp.error.message)), '#ff5b5b');
            }
        }).catch(function (e) { logLine('网络错误：' + e, '#ff5b5b'); });
    }

    function openIkernel() {
        if (!win) {
            var btnCss = 'background:rgba(255,255,255,.12);color:#fff;border:none;border-radius:6px;padding:5px 12px;cursor:pointer;font-size:12px;';
            win = createAppWindow({
                id: 'zfIkernelWin',
                title: 'i内核（Rust 实例管理器）',
                icon: ICON,
                bodyHtml:
                    '<div id="zfIkernelBody" style="flex:1;overflow:auto;padding:12px 14px;display:flex;flex-direction:column;gap:10px;color:#eee;font-size:13px;">'
                    + '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">'
                    + '<button id="ikSpawn" style="' + btnCss + '">⚡ 派生新实例</button>'
                    + '<button id="ikRefresh" style="' + btnCss + '">刷新</button>'
                    + '<span style="opacity:.55;font-size:12px;">多实例并行，互不干扰</span>'
                    + '</div>'
                    + '<div id="ikList" style="min-height:40px;"></div>'
                    + '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">'
                    + '<select id="ikInst" style="flex:1;min-width:160px;background:rgba(255,255,255,.08);color:#eee;border:none;border-radius:6px;padding:5px 8px;"></select>'
                    + '<button id="ikTools" style="' + btnCss + '">载入工具</button>'
                    + '<button id="ikPing" style="' + btnCss + '">ping</button>'
                    + '</div>'
                    + '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">'
                    + '<select id="ikTool" style="flex:1;min-width:150px;background:rgba(255,255,255,.08);color:#eee;border:none;border-radius:6px;padding:5px 8px;"></select>'
                    + '<input id="ikArg" placeholder=\'参数 JSON，如 {"text":"你好"}\' style="flex:1.4;min-width:170px;background:rgba(255,255,255,.08);color:#eee;border:none;border-radius:6px;padding:5px 8px;font-size:12px;"/>'
                    + '<button id="ikCall" style="' + btnCss + '">调用</button>'
                    + '</div>'
                    + '<div id="ikLog" style="flex:1;min-height:120px;overflow:auto;background:rgba(0,0,0,.25);border-radius:8px;padding:8px 10px;font-family:Consolas,monospace;font-size:12px;"></div>'
                    + '</div>',
                onClose: function (w) { w.classList.remove('open'); }
            });
            document.body.appendChild(win);
            logBox = $('#ikLog', win); listBox = $('#ikList', win);
            instSel = $('#ikInst', win); toolSel = $('#ikTool', win); argInput = $('#ikArg', win);
            $('#ikSpawn', win).onclick = spawnOne;
            $('#ikRefresh', win).onclick = function () { refreshInstances(); };
            $('#ikTools', win).onclick = loadTools;
            $('#ikPing', win).onclick = pingAll;
            $('#ikCall', win).onclick = callTool;
            argInput.addEventListener('keydown', function (ev) { if (ev.key === 'Enter') callTool(); });
        }
        win.classList.add('open');
        refreshInstances();
    }

    register({
        id: 'ikernel-rust-app',
        name: 'i内核·实例',
        icon: ICON,
        onClick: function () {
            if (win && win.classList.contains('open')) { win.classList.remove('open'); } else { openIkernel(); }
        }
    });
    console.log('[ui.ikernel] i内核 dock app registered');
})();
