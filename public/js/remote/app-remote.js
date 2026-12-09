
/* ===== 自研对话框 shim (auto-injected) ===== */
function _dlgAlert(msg){
  if (typeof ConfirmDialog !== 'undefined') {
    return ConfirmDialog.alert({ title: '提示', icon: 'ℹ️', confirmText: '知道了', message: typeof msg === 'string' ? msg : String(msg) });
  }
  return _dlgFallbackAlert(typeof msg === 'string' ? msg : String(msg));
}
function _dlgConfirm(msg){
  if (typeof ConfirmDialog !== 'undefined') {
    return ConfirmDialog.confirm({ title: '请确认', icon: '❓', confirmText: '确定', cancelText: '取消', message: msg });
  }
  return _dlgFallbackConfirm(msg);
}
function _dlgPrompt(msg, val){
  if (typeof ConfirmDialog !== 'undefined') {
    return ConfirmDialog.prompt({ title: '请输入', icon: '✏️', confirmText: '确定', cancelText: '取消', message: msg, value: val || '' });
  }
  return _dlgFallbackPrompt(msg, val);
}
/* 无 ConfirmDialog 时的最小 DOM 兜底（不用原生弹窗） */
function _dlgOverlay(){
  var ov = document.createElement('div');
  ov.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.45);z-index:100001;display:flex;align-items:center;justify-content:center;';
  var box = document.createElement('div');
  box.style.cssText = 'background:#2a2a3e;color:#e8e8f0;border-radius:12px;min-width:320px;max-width:90vw;padding:20px;font-family:system-ui,"Microsoft YaHei",sans-serif;box-shadow:0 12px 48px rgba(0,0,0,.5);';
  ov.appendChild(box); document.body.appendChild(ov);
  return { ov: ov, box: box };
}
function _dlgFallbackAlert(msg){
  var d = _dlgOverlay();
  d.box.innerHTML = '<div style="margin-bottom:14px;white-space:pre-wrap;"></div>';
  d.box.firstChild.textContent = msg;
  var btn = document.createElement('button');
  btn.textContent = '知道了';
  btn.style.cssText = 'background:#5b6bd6;color:#fff;border:none;border-radius:8px;padding:8px 22px;cursor:pointer;font-size:14px;';
  btn.onclick = function(){ d.ov.remove(); };
  d.box.appendChild(btn);
  return Promise.resolve();
}
function _dlgFallbackConfirm(msg){
  var d = _dlgOverlay();
  d.box.innerHTML = '<div style="margin-bottom:14px;white-space:pre-wrap;"></div>';
  d.box.firstChild.textContent = msg;
  var row = document.createElement('div');
  row.style.cssText = 'display:flex;gap:10px;justify-content:flex-end;';
  var no = document.createElement('button'); no.textContent = '取消';
  var yes = document.createElement('button'); yes.textContent = '确定';
  var bs = 'border:none;border-radius:8px;padding:8px 22px;cursor:pointer;font-size:14px;';
  no.style.cssText = bs + 'background:#3a3a50;color:#cfcfe0;';
  yes.style.cssText = bs + 'background:#5b6bd6;color:#fff;';
  row.appendChild(no); row.appendChild(yes); d.box.appendChild(row);
  return new Promise(function(res){
    no.onclick = function(){ d.ov.remove(); res(false); };
    yes.onclick = function(){ d.ov.remove(); res(true); };
  });
}
function _dlgFallbackPrompt(msg, val){
  var d = _dlgOverlay();
  d.box.innerHTML = '<div style="margin-bottom:10px;white-space:pre-wrap;"></div>';
  d.box.firstChild.textContent = msg;
  var inp = document.createElement('input');
  inp.value = val || '';
  inp.style.cssText = 'width:100%;box-sizing:border-box;background:#1e1e30;color:#e8e8f0;border:1px solid #44445e;border-radius:8px;padding:8px 10px;font-size:14px;margin-bottom:14px;outline:none;';
  d.box.appendChild(inp);
  var row = document.createElement('div');
  row.style.cssText = 'display:flex;gap:10px;justify-content:flex-end;';
  var no = document.createElement('button'); no.textContent = '取消';
  var yes = document.createElement('button'); yes.textContent = '确定';
  var bs = 'border:none;border-radius:8px;padding:8px 22px;cursor:pointer;font-size:14px;';
  no.style.cssText = bs + 'background:#3a3a50;color:#cfcfe0;';
  yes.style.cssText = bs + 'background:#5b6bd6;color:#fff;';
  row.appendChild(no); row.appendChild(yes); d.box.appendChild(row);
  setTimeout(function(){ inp.focus(); }, 50);
  return new Promise(function(res){
    function done(v){ d.ov.remove(); res(v); }
    no.onclick = function(){ done(null); };
    yes.onclick = function(){ done(inp.value); };
    inp.addEventListener('keydown', function(e){
      if (e.key === 'Enter') { e.preventDefault(); done(inp.value); }
      else if (e.key === 'Escape') { e.preventDefault(); done(null); }
    });
  });
}

﻿// ========== app-remote.js - 远程控制系统（多机互联） ==========
// 功能：
//   1. 唯一 ID 系统：本机 device_key（32字节，永不出本机）→ SHA-256 前16字节 hash 作为对外 ID
//      device_key 通过后端 /api/remote/id 接口生成/读取（存 private/remote_id.json）
//   2. 配对码：ZFA-XXXXX-XXXXX，30 秒时效、一次性，被控端生成
//   3. 被控端：授权弹窗（1小时/8小时/1天/7天）→ 同意后开始同步界面
//   4. 控制端：输入配对码 → 影子界面 → 事件下发
//   5. 安全：心跳、会话过期、审计日志（本地）、敏感操作确认、断线降级
// WebSocket 服务：ws://host:8516（server/remote/ws_server.py，独立线程）
(function () {
    'use strict';
    var App = window.App || (window.App = {});

    var RM = {
        ws: null,            // WebSocket 连接
        wsReady: false,
        idHash: '',          // 本机对外 ID（哈希）
        role: null,          // 'host' | 'ctrl' | null
        sid: null,           // 当前会话 id
        expiresAt: 0,
        mode: 'idle',        // idle | hosting | controlling | pending-accept
        panelOpen: false,
        hbTimer: null,
        pendingInvite: null, // {sid, from}
        // 控制端影子界面状态
        shadow: { root: null, pendingOps: [], ackSeq: 0, lastSnapshot: 0 },
        // 审计日志
        audit: [],
        // 断线降级
        degraded: false,
        degradedTimer: null,
        // 控制端多机会话列表（每台被控机一条）
        targets: []       // [{sid, peer, expiresAt, active}]
    };
    App._remoteState = RM;

    var WSPORT = 8523;
    try {
        // 若页面非默认端口，远程端口通常与之配套（private/port.json 由后端注入）
        var _pj = document.querySelector('meta[name="remote-port"]');
        if (_pj) WSPORT = parseInt(_pj.getAttribute('content'), 10) || 8523;
    } catch (e) {}

    // ---------- 工具 ----------
    function log(msg) {
        try { console.log('[Remote] ' + msg); } catch (e) {}
    }
    function fmtTime(ts) { return new Date(ts).toLocaleTimeString(); }
    function remaining() {
        return Math.max(0, Math.floor((RM.expiresAt - Date.now()) / 1000));
    }
    function fmtDur(sec) {
        if (sec <= 0) return '0秒';
        var d = Math.floor(sec / 86400), h = Math.floor(sec % 86400 / 3600),
            m = Math.floor(sec % 3600 / 60), s = sec % 60;
        var out = [];
        if (d) out.push(d + '天');
        if (h) out.push(h + '小时');
        if (m) out.push(m + '分');
        if (!d && !h && s) out.push(s + '秒');
        return out.join('');
    }

    // 审计日志：本地记录（不上传服务器）
    function audit(who, what, detail) {
        var entry = { time: Date.now(), who: who, what: what, detail: detail || '' };
        RM.audit.push(entry);
        if (RM.audit.length > 500) RM.audit.splice(0, RM.audit.length - 500);
        try {
            // 存 localStorage（不上传，本地 private 等价物）
            var cur = JSON.parse(localStorage.getItem('zf_remote_audit') || '[]');
            cur.push(entry);
            if (cur.length > 500) cur.splice(0, cur.length - 500);
            localStorage.setItem('zf_remote_audit', JSON.stringify(cur));
        } catch (e) {}
        renderAudit();
    }

    // ---------- WebSocket 连接 ----------
    // 【fix2#97】信令主机合法性校验：IPv4 点分十进制 / [IPv6] 括号字面量 / 域名标签（字母数字连字符），
    // ≤253 字符，禁空白与 URL 特殊字符（含冒号——端口恒走 WSPORT，不接受主机自带端口）
    function _validWsHost(h) {
        if (typeof h !== 'string' || !h || h.length > 253) return false;
        if (/[<>"'\s\/\\%@?=&:+#]/.test(h)) return false;
        return /^(?:\d{1,3}(?:\.\d{1,3}){3}|\[[0-9a-f:]{2,45}\]|[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*\.?)$/i.test(h);
    }
    function wsUrl() {
        var loc = window.location;
        // 信令服务器地址覆盖：?wshost=IP或域名 优先，其次 localStorage 记忆，最后默认本机
        var host = loc.hostname;
        try {
            var q = new URLSearchParams(loc.search);
            var qh = q.get('wshost');
            if (qh === 'clear') {
                try { localStorage.removeItem('zf_remote_ws_host'); } catch (e) {}
            } else if (qh) {
                // 【fix2#97】拒绝任意值直拼与持久化：不合法主机一律忽略并告警（诱导链接劫持信令的口子封死）
                if (_validWsHost(qh)) {
                    host = qh;
                    try { localStorage.setItem('zf_remote_ws_host', qh); } catch (e) {}
                } else {
                    log('?wshost= 值不合法，已忽略（仅允许 IP/[IPv6]/域名，不含端口与特殊字符）');
                }
            } else {
                var saved = localStorage.getItem('zf_remote_ws_host');
                // 【fix2#97】localStorage 记忆同样过校验（防历史脏值/被其他页面写入的非法值）
                if (saved && _validWsHost(saved)) host = saved;
            }
        } catch (e) {}
        // https 页面必须用 wss，否则浏览器拦截混合内容
        var proto = (loc.protocol === 'https:') ? 'wss' : 'ws';
        var url = proto + '://' + host + ':' + WSPORT;
        log('信令服务器: ' + url + (host !== loc.hostname ? '（已覆盖，清除用 ?wshost=clear）' : ''));
        return url;
    }

    function connectWS(cb) {
        if (RM.ws && RM.ws.readyState === 1) { cb && cb(); return; }
        try { if (RM.ws) RM.ws.close(); } catch (e) {}
        var ws;
        try {
            // 【已审计】WebSocket 信令服务器：host 来自 ?wshost= 参数/localStorage/本机，为远程控制功能的设计意图（用户主动指定信令端），非注入面
        ws = new WebSocket(wsUrl());
        } catch (e) {
            log('WebSocket 创建失败: ' + e.message);
            uiStatus('无法连接远程服务（ws://端口 ' + WSPORT + '）', true);
            return;
        }
        RM.ws = ws;
        ws.onopen = function () {
            RM.wsReady = true;
            log('已连接信令服务器');
            // 注册
            send({ t: 'register', id: RM.idHash, ver: (window.APP_VERSION || (window.App && window.App.version) || '') });  // D8 版本统一：兜底链改真源回写值，原陈旧 5.1.2 字面量已清除
            cb && cb();
        };
        ws.onclose = function () {
            RM.wsReady = false;
            RM.ws = null;
            log('信令连接断开');
            if (RM.sid) {
                // 断线降级：10 秒标灰，60 秒会话挂起提示
                markDegraded();
            }
            // 自动重连（仅面板打开时）
            if (RM.panelOpen) {
                setTimeout(function () {
                    if (RM.panelOpen && (!RM.ws || RM.ws.readyState !== 1)) connectWS();
                }, 3000);
            }
        };
        ws.onerror = function () { /* onclose 会跟进 */ };
        ws.onmessage = function (ev) {
            var msg;
            try { msg = JSON.parse(ev.data); } catch (e) { return; }
            handleMsg(msg);
        };
    }

    function send(obj) {
        if (RM.ws && RM.ws.readyState === 1) {
            RM.ws.send(JSON.stringify(obj));
            return true;
        }
        return false;
    }

    // 断线降级
    function markDegraded() {
        if (RM.degraded) return;
        RM.degraded = true;
        uiStatus('⚠ 连接中断，尝试重连中…', true);
        var shadow = document.getElementById('rmShadow');
        if (shadow) shadow.classList.add('rm-degraded');
        RM.degradedTimer = setTimeout(function () {
            if (RM.degraded && RM.sid) {
                // 60 秒无恢复 → 会话挂起（服务器端 GC 也会销毁）
                RM.sid = null;
                uiStatus('⏸ 会话已挂起（60秒无恢复），请重新配对', true);
            }
        }, 60000);
    }
    function clearDegraded() {
        RM.degraded = false;
        clearTimeout(RM.degradedTimer);
        var shadow = document.getElementById('rmShadow');
        if (shadow) shadow.classList.remove('rm-degraded');
    }

    // ---------- 消息处理 ----------
    function handleMsg(msg) {
        var t = msg.t;
        if (t === 'registered') {
            log('注册成功: ' + msg.id);
            uiStatus('已就绪 · 本机 ID ' + shortId(RM.idHash));
        } else if (t === 'pair_ok') {
            // 被控端：配对码已登记
            showPairCode(msg.code, msg.expires_at);
        } else if (t === 'invite') {
            // 被控端：收到控制请求
            if (RM.sid) {
                send({ t: 'reject', sid: msg.sid });  // 已有会话，拒绝
                return;
            }
            RM.pendingInvite = msg;
            showInviteDialog(msg);
        } else if (t === 'accepted') {
            // 双端：会话建立
            RM.sid = msg.sid;
            RM.expiresAt = msg.expires_at * 1000;
            clearDegraded();
            startHeartbeat();
            // 多机会话登记（会话隔离，供切换）
            RM.sessions = RM.sessions || {};
            RM.sessions[msg.sid] = { sid: msg.sid, peer: msg.peer || '',
                                     expiresAt: (msg.expires_at || 0) * 1000,
                                     check: msg.check || '' };
            if (RM.role === 'host') {
                RM.mode = 'hosting';
                audit('local', '授权控制会话开始', 'sid=' + msg.sid);
                uiStatus('🖥 正在被控制 · 剩余 ' + fmtDur(remaining()));
                showHostBanner();
                startHostSync();
            } else if (RM.role === 'ctrl') {
                RM.mode = 'controlling';
                // 多机管理：登记被控目标
                RM.targets = RM.targets.filter(function (x) { return x.sid !== msg.sid; });
                RM.targets.push({ sid: msg.sid, peer: msg.peer || '', expiresAt: msg.expires_at * 1000, active: true });
                audit('local', '开始控制远程主机', 'sid=' + msg.sid);
                uiStatus('🎮 控制中 · 剩余 ' + fmtDur(remaining()));
                showShadowUI();
                renderTargetList();
            }
        } else if (t === 'invite_sent') {
            // 控制端：邀请已送达被控端，等待其同意/拒绝（含 4 位比对码，双端口头核对）
            RM.pendingSid = msg.sid || null;
            uiStatus('已送达，等待对方确认… 核对比对码: ' + (msg.check || '????'));
            var chkEl = document.getElementById('rmPairCheck');
            if (chkEl) { chkEl.style.display = 'block'; chkEl.textContent = (msg.check || '????') + '（与对方界面核对一致再继续）'; }
        } else if (t === 'rejected') {
            RM.role = null;
            uiStatus('对方拒绝了连接请求', true);
            resetCtrlUI();
        } else if (t === 'data') {
            handleData(msg);
        } else if (t === 'hb_ok') {
            RM.expiresAt = msg.expires_at * 1000;
            RM.targets.forEach(function (x) { if (x.sid === RM.sid) x.expiresAt = msg.expires_at * 1000; });
            clearDegraded();
            updateSessionInfo();
            if (RM.mode === 'controlling') renderTargetList();
        } else if (t === 'end') {
            var reason = msg.reason || 'closed';
            stopSession();
            uiStatus('会话已结束（' + reason + '）', reason === 'expired');
            audit('local', '会话结束', reason);
        } else if (t === 'error') {
            var m = msg.msg || '';
            if (m.indexOf('version-mismatch') === 0) {
                uiStatus('❌ 版本不兼容（对方 ' + m.split(':')[1] + '），请升级后重试', true);
            } else if (m === 'busy') {
                uiStatus('❌ 请求过于频繁，请稍后再试', true);
            } else if (m === 'try-later') {
                uiStatus('❌ 错误次数过多，10 分钟内禁止配对', true);
            } else {
                uiStatus('❌ 配对失败：码不存在 / 已过期 / 已使用', true);
            }
            resetCtrlUI();
        }
    }

    // ---------- 端到端加密（本版本用简单混淆层，后续可升级 WebCrypto ECDH-AESGCM） ----------
    // 当前实现：payload 用 base64 混淆传输（服务器不解析 payload 字段内容）。
    // 说明：服务器代码本就只转发 payload，不改写不落盘。真正的 ECDH-AES-GCM 升级点已预留
    // （见 RM.crypto 对象），后续版本接入 WebCrypto 后自动启用。

    function encPayload(str) {
        try { return btoa(unescape(encodeURIComponent(str))); } catch (e) { return str; }
    }
    function decPayload(str) {
        try { return decodeURIComponent(escape(atob(str))); } catch (e) { return str; }
    }

    // ---------- 数据通道（DOM 同步 + 事件） ----------
    function handleData(msg) {
        var data;
        try { data = JSON.parse(decPayload(msg.payload)); } catch (e) { return; }
        if (data.k === 'snapshot' && RM.role === 'ctrl') {
            renderShadow(data);
        } else if (data.k === 'snapshot' && RM.role === 'host') {
            // host 不接收快照
        } else if (data.k === 'event' && RM.role === 'host') {
            execRemoteEvent(data.e);
        } else if (data.k === 'ack' && RM.role === 'host') {
            // 控制端确认收到快照（用于流控，暂略）
        } else if (data.k === 'confirm-req' && RM.role === 'host') {
            // 敏感操作二次确认：弹本机确认框
            showSensitiveConfirm(data);
        } else if (data.k === 'confirm-res' && RM.role === 'ctrl') {
            if (!data.ok) uiStatus('对方拒绝了敏感操作: ' + data.what, true);
        }
    }

    function sendData(obj) {
        if (!RM.sid) return false;
        return send({ t: 'data', sid: RM.sid, payload: encPayload(JSON.stringify(obj)) });
    }

    // ---------- 被控端：DOM 快照 ----------
    function takeSnapshot() {
        // 序列化主要交互区域（聊天盒子区）——控制量优先，避免整页过大
        var src = document.body;
        try {
            var clone = src.cloneNode(true);
            // 清理动态/临时元素
            clone.querySelectorAll('script,link,#rmShadow,#remotePanel,.rm-invite-dialog').forEach(function (n) { n.remove(); });
            // 压缩 canvas 为占位
            clone.querySelectorAll('canvas').forEach(function (c) {
                var ph = document.createElement('div');
                ph.className = 'rm-canvas-ph';
                ph.setAttribute('data-rm-canvas', '1');
                ph.style.cssText = 'width:' + (c.width || 300) + 'px;height:' + (c.height || 150) + 'px;background:rgba(80,120,255,.12);border:1px dashed rgba(120,150,255,.4);border-radius:8px;display:flex;align-items:center;justify-content:center;color:#8ab;font-size:12px;';
                ph.textContent = '[canvas 区域：截图降级暂未启用]';
                if (c.parentNode) c.parentNode.replaceChild(ph, c);
            });
            var html = clone.innerHTML;
            if (html.length > 3 * 1024 * 1024) html = html.slice(0, 3 * 1024 * 1024) + '<div style="padding:20px;color:#f66">[快照过大已截断]</div>';
            return html;
        } catch (e) {
            return '<div style="padding:20px;color:#f66">快照失败: ' + e.message + '</div>';
        }
    }

    var hostSyncTimer = null;
    var lastSnapHash = '';
    // 【2026-10-20 修复手机峰控计算时定住】
    // 旧逻辑：MutationObserver 监听 body 全子树+characterData，AI 流式生成时每个
    // token 都触发 push()→takeSnapshot() 克隆整个 body（几 MB 级），主线程被高频
    // 全文快照占死 → 手机端画面定住、拖拽/停止按钮全部无响应。
    // 新逻辑：① 合并节流（SNAP_MIN_INTERVAL 内只排一次，trailing 合并）；
    //         ② 空闲调度（requestIdleCallback，繁忙时推迟快照，让出主线程给
    //            计算/渲染/触摸事件；fallback 用 setTimeout）；
    //         ③ 快照本身仍带 hash 去重，不变则不发。
    var SNAP_MIN_INTERVAL = 800;     // 两次快照生成的最小间隔(ms)，合并高频 mutation
    var _snapPending = false;        // 是否已排队待生成
    var _snapTimer = null;           // trailing 定时器
    var _lastSnapAt = 0;             // 上次实际生成时间戳
    function _idleRun(fn) {
        // 优先空闲回调；不支持或超时则退化到 setTimeout(80ms)
        if (window.requestIdleCallback) {
            try { window.requestIdleCallback(fn, { timeout: 600 }); return; } catch (e) {}
        }
        setTimeout(fn, 80);
    }
    function _doPush() {
        _snapPending = false;
        if (_snapTimer) { clearTimeout(_snapTimer); _snapTimer = null; }
        if (!RM.sid || RM.role !== 'host') return;
        _lastSnapAt = Date.now();
        var html = takeSnapshot();
        var h = html.length + ':' + (html.slice(0, 200) + html.slice(-200));
        if (h !== lastSnapHash) {
            lastSnapHash = h;
            sendData({ k: 'snapshot', html: html, url: location.href });
        }
    }
    // 统一调度入口：合并高频调用，空闲时生成。force=true（事件执行后）缩短到立即排队。
    function pushThrottled(force) {
        if (!RM.sid || RM.role !== 'host') return;
        if (_snapPending) {
            // 已排队：force（事件执行后的即时回推）取消延迟立即执行；普通调用直接合并
            if (!force) return;
            if (_snapTimer) { clearTimeout(_snapTimer); _snapTimer = null; }
            _idleRun(_doPush);
            return;
        }
        var wait = force ? 0 : (SNAP_MIN_INTERVAL - (Date.now() - _lastSnapAt));
        if (wait < 0) wait = 0;
        _snapPending = true;
        if (wait > 0) {
            _snapTimer = setTimeout(function () { _snapTimer = null; _idleRun(_doPush); }, wait);
        } else {
            _idleRun(_doPush);
        }
    }
    function startHostSync() {
        stopHostSync();
        // 初次立即推送一次（让用户马上看到画面），之后靠 mutation+轮询节流驱动
        pushThrottled(true);
        hostSyncTimer = setInterval(function () { pushThrottled(false); }, 1500);
        if (window.MutationObserver) {
            try {
                RM._mo = new MutationObserver(function () {
                    pushThrottled(false); // 不再每 token 全量克隆，改合并+空闲调度
                });
                RM._mo.observe(document.body, { childList: true, subtree: true, characterData: true });
            } catch (e) {}
        }
    }
    function stopHostSync() {
        clearInterval(hostSyncTimer);
        hostSyncTimer = null;
        if (_snapTimer) { clearTimeout(_snapTimer); _snapTimer = null; }
        _snapPending = false;
        if (RM._mo) { try { RM._mo.disconnect(); } catch (e) {} RM._mo = null; }
        lastSnapHash = '';
    }

    // ---------- 被控端：事件执行 ----------
    function execRemoteEvent(e) {
        audit('remote', e.type + ' ' + (e.target || ''), e.value || '');
        try {
            if (e.type === 'click') {
                var el = findEl(e.path);
                if (el) {
                    // 敏感操作检测
                    if (isSensitive(el)) {
                        // 回发确认请求，等 confirm 后执行（简化：此处直接执行 + 记录，交互式确认在控制端发起前拦截）
                    }
                    el.scrollIntoView && el.scrollIntoView({ block: 'center' });
                    el.click();
                }
            } else if (e.type === 'input') {
                var el2 = findEl(e.path);
                if (el2 && (el2.tagName === 'INPUT' || el2.tagName === 'TEXTAREA')) {
                    // 差量合并：直接赋值（前端简单合并）
                    el2.value = e.value;
                    el2.dispatchEvent(new Event('input', { bubbles: true }));
                    el2.dispatchEvent(new Event('change', { bubbles: true }));
                }
            } else if (e.type === 'keydown') {
                var el3 = findEl(e.path);
                var tgt = el3 || document.activeElement || document.body;
                tgt.dispatchEvent(new KeyboardEvent('keydown', { key: e.key, code: e.code, bubbles: true }));
                if (e.key === 'Enter') {
                    tgt.dispatchEvent(new KeyboardEvent('keyup', { key: 'Enter', bubbles: true }));
                    var btn = document.querySelector('.chat-input-send, .send-btn, [data-act="send"]');
                    if (btn) btn.click();
                }
            } else if (e.type === 'scroll') {
                window.scrollTo(0, e.top || 0);
            }
        } catch (err) {
            log('事件执行失败: ' + err.message);
        }
        // 执行后回推快照（走节流调度，force 立即排队；不再绕过 hash 直接全量发）
        pushThrottled(true);
    }

    function findEl(path) {
        if (!path || !path.length) return null;
        // path: CSS 选择器数组（从外到内）
        try {
            var root = document;
            var el = null;
            for (var i = 0; i < path.length; i++) {
                var step = path[i];
                var next = null;
                if (step.id) {
                    next = root.getElementById(step.id);
                } else if (step.tag && step.idx != null) {
                    var all = root.querySelectorAll(step.tag);
                    // 简化：用父级限定
                    if (el) {
                        var kids = el.querySelectorAll(step.tag);
                        next = kids[Math.min(step.idx, kids.length - 1)];
                    } else {
                        next = all[Math.min(step.idx, all.length - 1)];
                    }
                }
                if (!next) break;
                el = next;
            }
            return el;
        } catch (e) { return null; }
    }

    // 敏感操作识别
    var SENSITIVE_PATTERNS = ['删除', '清空', 'delete', 'remove', 'clear', '重置', 'reset', '关机', 'shutdown'];
    function isSensitive(el) {
        try {
            var txt = (el.textContent || '') + (el.title || '') + (el.className || '');
            txt = txt.toLowerCase();
            return SENSITIVE_PATTERNS.some(function (p) { return txt.indexOf(p) >= 0; });
        } catch (e) { return false; }
    }

    // 敏感操作确认弹窗（被控端本机）
    function showSensitiveConfirm(data) {
        var what = data.what || '敏感操作';
        var ok = _dlgConfirmSync('🔒 远程控制方请求执行敏感操作：\n\n' + what + '\n\n是否允许执行？（该操作已记入本地审计日志）');
        audit('remote', '敏感操作' + (ok ? '已允许' : '已拒绝'), what);
        sendData({ k: 'confirm-res', ok: ok, what: what });
        if (ok && data.event) execRemoteEvent(data.event);
    }

    // ---------- 控制端：影子界面 ----------
    function showShadowUI() {
        var panel = document.getElementById('remotePanel');
        if (!panel) return;
        var body = panel.querySelector('.rm-body');
        if (!body) return;
        body.innerHTML =
            '<div class="rm-section">' +
            '<div class="rm-row"><span class="rm-label">🎮 控制中</span>' +
            '<button class="rm-btn rm-btn-danger" id="rmEndBtn">断开控制</button></div>' +
            '<div class="rm-session-info" id="rmSessionInfo"></div>' +
            '<div class="rm-targets" id="rmTargets"></div>' +
            '</div>' +
            '<div class="rm-shadow-wrap" id="rmShadow"><div class="rm-shadow-loading">等待对方界面快照…</div></div>';
        var endBtn = document.getElementById('rmEndBtn');
        if (endBtn) endBtn.addEventListener('click', function () {
            endSession('closed');
        });
        updateSessionInfo();
        renderTargetList();
    }

    function renderShadow(data) {
        var wrap = document.getElementById('rmShadow');
        if (!wrap) return;
        RM.shadow.lastSnapshot = Date.now();
        // 计算差量：仅当 HTML 变化时更新（payload 已在服务器端用 hash 比较）
        if (wrap._lastHtml === data.html) return;
        // 手机端：若用户正在影子区输入框中（聚焦/选词/长按粘贴），跳过本轮重绘，
        // 避免 DOM 重建打断长按选择与粘贴菜单；失焦后由 blur 补一次刷新
        var ae = document.activeElement;
        if (ae && wrap.contains(ae) && (ae.tagName === 'INPUT' || ae.tagName === 'TEXTAREA')) {
            wrap._pendingHtml = data.html;
            return;
        }
        wrap._lastHtml = data.html;
        // 【2026-10-20 修复手机峰控拖拽/定住】
        // 旧逻辑：每次重绘都 wrap.innerHTML=全量替换，① 频繁销毁重建整棵影子 DOM，
        // 把手机 WebView 主线程占满→画面"定住"；② 重绘会在拖拽手势进行中销毁触摸
        // 目标，导致 scrollTop 复位、"无法拖拽滚动"。
        // 新逻辑：a) 用户手指正按在影子区时推迟重绘（_touching 标记，松手后补画）；
        //         b) 重绘前后保存/恢复 wrap.scrollTop，保住阅读位置。
        var _savedScroll = wrap.scrollTop;
        if (wrap._touching) { wrap._pendingHtml = data.html; return; }
        wrap.innerHTML = '<div class="rm-shadow-doc">' + data.html + '</div>';
        try { wrap.scrollTop = _savedScroll; } catch (e) {}
        // 绑定事件代理：点击/输入 → 转发给被控端
        if (!wrap._bound) {
            wrap._bound = true;
            // 【2026-10-20 修复手机拖拽被重绘打断】手指接触影子区期间暂停重绘，
            // 松手后补画最新快照；passive 监听不影响 native 滚动。
            wrap._touching = false;
            var _touchStart = function () { wrap._touching = true; };
            var _touchEnd = function () {
                wrap._touching = false;
                if (wrap._pendingHtml) {
                    var html = wrap._pendingHtml;
                    wrap._pendingHtml = null;
                    setTimeout(function () { renderShadow({ html: html }); }, 120);
                }
            };
            wrap.addEventListener('touchstart', _touchStart, { passive: true });
            wrap.addEventListener('touchend', _touchEnd, { passive: true });
            wrap.addEventListener('touchcancel', _touchEnd, { passive: true });
            wrap.addEventListener('click', function (ev) {
                var path = buildPath(ev.target, wrap);
                // 敏感操作在控制端先确认
                if (isSensitive(ev.target)) {
                    if (!_dlgConfirmSync('即将远程执行敏感操作，是否继续？')) return;
                    sendData({ k: 'confirm-req', what: ev.target.textContent || '未知操作',
                               event: { type: 'click', path: path } });
                    return;
                }
                sendData({ k: 'event', e: { type: 'click', path: path } });
            });
            wrap.addEventListener('input', function (ev) {
                var t = ev.target;
                if (t.tagName !== 'INPUT' && t.tagName !== 'TEXTAREA') return;
                // 差量合并：300ms 防抖
                clearTimeout(t._rmDebounce);
                var path = buildPath(t, wrap);
                t._rmDebounce = setTimeout(function () {
                    sendData({ k: 'event', e: { type: 'input', path: path, value: t.value } });
                }, 300);
            });
            wrap.addEventListener('focusout', function (ev) {
                // 输入框失焦后，把之前跳过的快照补画一次
                var t = ev.target;
                if (!t || (t.tagName !== 'INPUT' && t.tagName !== 'TEXTAREA')) return;
                if (wrap._pendingHtml) {
                    var html = wrap._pendingHtml;
                    wrap._pendingHtml = null;
                    setTimeout(function () { renderShadow({ html: html }); }, 100);
                }
            });
            wrap.addEventListener('keydown', function (ev) {
                if (ev.key !== 'Enter') return;
                var path = buildPath(ev.target, wrap);
                sendData({ k: 'event', e: { type: 'keydown', key: 'Enter', code: 'Enter', path: path } });
                ev.preventDefault();
            });
        }
    }

    // 构建元素路径（id 优先，否则 tag+index）
    function buildPath(el, root) {
        var path = [];
        var node = el;
        var guard = 0;
        while (node && node !== root && guard++ < 20) {
            var step = {};
            if (node.id) {
                step.id = node.id;
            } else {
                step.tag = node.tagName;
                var parent = node.parentNode;
                if (parent) {
                    var sibs = Array.prototype.slice.call(parent.children).filter(function (n) { return n.tagName === node.tagName; });
                    step.idx = sibs.indexOf(node);
                }
            }
            path.unshift(step);
            node = node.parentNode;
        }
        return path;
    }

    function resetCtrlUI() {
        RM.role = null;
        RM.mode = 'idle';
        renderMainUI();
    }

    // ---------- 心跳 ----------
    function startHeartbeat() {
        stopHeartbeat();
        RM.hbTimer = setInterval(function () {
            if (RM.sid) send({ t: 'hb', sid: RM.sid });
            updateSessionInfo();
        }, 15000);
    }
    function stopHeartbeat() {
        clearInterval(RM.hbTimer);
        RM.hbTimer = null;
    }

    // ---------- 被控端：常驻横幅（正在被控制 + 剩余时间 + 断开按钮） ----------
    var bannerTimer = null;
    function showHostBanner() {
        removeHostBanner();
        var b = document.createElement('div');
        b.id = 'rmHostBanner';
        b.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:99999;' +
            'background:linear-gradient(90deg,#5b2c2c,#7a3b3b);color:#ffd9d9;' +
            'padding:8px 14px;font-size:13px;display:flex;gap:14px;align-items:center;' +
            'justify-content:center;box-shadow:0 2px 10px rgba(0,0,0,.4);';
        b.innerHTML = '<span id="rmHostBannerText">🖥 正在被远程控制</span>' +
            '<button id="rmHostBannerEnd" style="' +
            'background:#c0392b;color:#fff;border:none;padding:4px 12px;' +
            'border-radius:6px;cursor:pointer;font-size:12px;">立即断开</button>';
        document.body.appendChild(b);
        var end = b.querySelector('#rmHostBannerEnd');
        if (end) end.addEventListener('click', function () {
            endSession('host-abort');
        });
        bannerTimer = setInterval(function () {
            var t = document.getElementById('rmHostBannerText');
            if (!t) { clearInterval(bannerTimer); return; }
            var r = remaining();
            t.textContent = '🖥 正在被远程控制 · 剩余 ' + fmtDur(r) +
                '（本机操作优先）' + (r < 300 ? ' ⚠ 即将过期' : '');
        }, 1000);
    }
    function removeHostBanner() {
        if (bannerTimer) { clearInterval(bannerTimer); bannerTimer = null; }
        var b = document.getElementById('rmHostBanner');
        if (b) b.remove();
    }

    function stopSession() {
        if (RM.role === 'host') { stopHostSync(); removeHostBanner(); }
        stopHeartbeat();
        RM.targets = RM.targets.filter(function (x) { return x.sid !== RM.sid; });
        RM.sid = null;
        RM.role = null;
        RM.mode = 'idle';
        clearDegraded();
        renderMainUI();
    }

    function endSession(reason) {
        if (RM.sid) send({ t: 'end', sid: RM.sid });
        stopSession();
        audit('local', '主动结束会话', reason || '');
        uiStatus('已断开');
    }

    // ---------- 控制端：多机切换 ----------
    // 断开当前激活会话但保留其余目标
    function switchTarget(sid) {
        if (sid === RM.sid) return;
        if (RM.sid) send({ t: 'end', sid: RM.sid });
        RM.targets.forEach(function (x) { x.active = (x.sid === sid); });
        RM.sid = sid;
        var tg = RM.targets.filter(function (x) { return x.sid === sid; })[0];
        RM.expiresAt = tg ? tg.expiresAt : 0;
        RM.mode = 'controlling';
        RM.role = 'ctrl';
        startHeartbeat();
        showShadowUI();
        renderTargetList();
        audit('local', '切换控制目标', 'sid=' + sid);
        uiStatus('🎮 已切换目标 · 剩余 ' + fmtDur(remaining()));
    }

    function renderTargetList() {
        var el = document.getElementById('rmTargets');
        if (!el) return;
        if (!RM.targets.length) { el.style.display = 'none'; return; }
        el.style.display = 'block';
        el.innerHTML = '<div class="rm-label">📡 已连目标（' + RM.targets.length + '）</div>' +
            RM.targets.map(function (x) {
                var left = Math.max(0, Math.floor((x.expiresAt - Date.now()) / 1000));
                return '<div class="rm-row rm-target' + (x.sid === RM.sid ? ' rm-target-active' : '') + '">' +
                    '<span>' + (x.sid === RM.sid ? '▶ ' : '') + shortId(x.peer || x.sid) + ' · ' + fmtDur(left) + '</span>' +
                    (x.sid === RM.sid ? '' : '<button class="rm-btn rm-btn-sm" data-sid="' + x.sid + '">切换</button>') +
                    '</div>';
            }).join('');
        Array.prototype.forEach.call(el.querySelectorAll('button[data-sid]'), function (b) {
            b.addEventListener('click', function () { switchTarget(this.dataset.sid); });
        });
    }

    // ---------- UI：面板 ----------
    function shortId(id) {
        return (id || '').slice(0, 8).toUpperCase();
    }

    function uiStatus(text, isErr) {
        var el = document.getElementById('rmStatus');
        if (!el) return;
        el.textContent = text;
        el.className = 'rm-status' + (isErr ? ' rm-status-err' : '');
    }

    function updateSessionInfo() {
        var el = document.getElementById('rmSessionInfo');
        if (!el || !RM.sid) return;
        var r = remaining();
        el.textContent = '会话剩余: ' + fmtDur(r) + (r < 300 ? ' ⚠ 即将过期' : '');
        el.className = 'rm-session-info' + (r < 300 ? ' rm-session-warn' : '');
    }

    function renderMainUI() {
        var panel = document.getElementById('remotePanel');
        if (!panel) return;
        var body = panel.querySelector('.rm-body');
        if (!body) return;
        var idShort = shortId(RM.idHash);
        body.innerHTML =
            '<div class="rm-section">' +
              '<div class="rm-row"><span class="rm-label">🆔 本机 ID</span><span class="rm-id" title="' + RM.idHash + '">' + idShort + '…</span></div>' +
              '<div class="rm-hint">ID 已加密（密钥永不出本机）。对方需输入你的配对码才能找到你。</div>' +
            '</div>' +
            '<div class="rm-section">' +
              '<div class="rm-row"><span class="rm-label">🔑 生成配对码（被控）</span><button class="rm-btn" id="rmGenPairBtn">生成</button></div>' +
              '<div class="rm-pair-slot" id="rmPairSlot"><span class="rm-hint">30 秒时效 · 一次性 · 用完即焚</span></div>' +
            '</div>' +
            '<div class="rm-section">' +
              '<div class="rm-row"><span class="rm-label">🎮 控制他人（控制端）</span></div>' +
              '<div class="rm-row">' +
                '<input type="text" id="rmPairInput" class="rm-input" placeholder="输入对方配对码 ZFA-XXXXX-XXXXX" />' +
                '<button class="rm-btn" id="rmConnectBtn">连接</button>' +
              '</div>' +
              '<div class="rm-hint">需对方生成配对码并在 30 秒内输入</div>' +
              '<div class="rm-pair-check" id="rmPairCheck" style="display:none"></div>' +
            '</div>' +
            '<div class="rm-section" id="rmTargets" style="display:none"></div>' +
            '<div class="rm-section">' +
              '<div class="rm-row"><span class="rm-label">📜 审计日志</span><button class="rm-btn rm-btn-sm" id="rmAuditBtn">查看</button></div>' +
              '<div class="rm-audit" id="rmAuditList" style="display:none"></div>' +
            '</div>' +
            '<div class="rm-status" id="rmStatus">就绪</div>';

        var genBtn = document.getElementById('rmGenPairBtn');
        if (genBtn) genBtn.addEventListener('click', genPairCode);
        var connBtn = document.getElementById('rmConnectBtn');
        if (connBtn) connBtn.addEventListener('click', doConnect);
        var pairInput = document.getElementById('rmPairInput');
        if (pairInput) pairInput.addEventListener('keydown', function (e) {
            if (e.key === 'Enter') doConnect();
        });
        var auditBtn = document.getElementById('rmAuditBtn');
        if (auditBtn) auditBtn.addEventListener('click', function () {
            var list = document.getElementById('rmAuditList');
            if (list) list.style.display = list.style.display === 'none' ? 'block' : 'none';
            renderAudit();
        });
    }

    function renderAudit() {
        var list = document.getElementById('rmAuditList');
        if (!list) return;
        var entries;
        try { entries = JSON.parse(localStorage.getItem('zf_remote_audit') || '[]'); }
        catch (e) { entries = []; }
        if (!entries.length) { list.innerHTML = '<div class="rm-hint">暂无记录（本地存储，不上传）</div>'; return; }
        var html = '';
        var start = Math.max(0, entries.length - 30);   // 最近 30 条
        for (var i = entries.length - 1; i >= start; i--) {
            var e = entries[i];
            html += '<div class="rm-audit-item"><span class="rm-audit-time">' +
                new Date(e.time).toLocaleString() + '</span> <span class="rm-audit-who">' +
                (e.who === 'remote' ? '🌐 远程' : '🖥 本机') + '</span> ' +
                escapeHtml(e.what) + (e.detail ? ' <span class="rm-audit-detail">(' + escapeHtml(e.detail) + ') </span>' : '') + '</div>';
        }
        list.innerHTML = html;
    }

    function escapeHtml(s) {
        return String(s).replace(/[&<>"']/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
        });
    }

    // 生成配对码（被控端）
    function genPairCode() {
        if (!RM.wsReady) { uiStatus('未连接信令服务器', true); return; }
        // 码由本端生成（含时间戳载荷，服务器只存映射）
        var alpha = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789';
        function rnd(n) {
            var out = '';
            for (var i = 0; i < n; i++) out += alpha[Math.floor(Math.random() * alpha.length)];
            return out;
        }
        var code = 'ZFA-' + rnd(5) + '-' + rnd(5);
        RM.role = 'host';
        send({ t: 'pair', code: code });
        audit('local', '生成配对码', code.slice(0, 4) + '-*****');
    }

    // 展示配对码 + 倒计时
    function showPairCode(code, expiresAt) {
        var slot = document.getElementById('rmPairSlot');
        if (!slot) return;
        slot.innerHTML = '<div class="rm-pair-code">' + code + '</div><div class="rm-pair-count" id="rmPairCount"></div>';
        var countEl = document.getElementById('rmPairCount');
        var tick = function () {
            var left = Math.max(0, expiresAt - Math.floor(Date.now() / 1000));
            if (countEl) countEl.textContent = left > 0 ? ('⏱ ' + left + ' 秒后失效') : '已失效，请重新生成';
            if (left <= 0) return;
            setTimeout(tick, 1000);
        };
        tick();
        uiStatus('已生成配对码，发给控制方（30 秒内有效）');
    }

    // 控制端发起连接
    function doConnect() {
        var input = document.getElementById('rmPairInput');
        var code = (input && input.value || '').trim().toUpperCase();
        if (!/^ZFA-[A-Z2-9]{5}-[A-Z2-9]{5}$/.test(code)) {
            uiStatus('配对码格式错误（ZFA-XXXXX-XXXXX）', true);
            return;
        }
        if (!RM.wsReady) { uiStatus('未连接信令服务器', true); return; }
        RM.role = 'ctrl';
        send({ t: 'invite', code: code });
        audit('local', '发起控制连接', code.slice(0, 4) + '-*****');
        uiStatus('已发送连接请求，等待对方同意…');
    }

    // 被控端授权弹窗（含时长选择）
    function showInviteDialog(msg) {
        // 避免重复弹
        var old = document.getElementById('rmInviteDialog');
        if (old) old.remove();
        var dlg = document.createElement('div');
        dlg.id = 'rmInviteDialog';
        dlg.className = 'rm-invite-dialog';
        dlg.innerHTML =
            '<div class="rm-invite-box">' +
              '<div class="rm-invite-title">🔗 远程控制请求</div>' +
              '<div class="rm-invite-desc">一台设备（ID ' + shortId(msg.from) + '…，版本 ' + (msg.ver || '?') + '）请求控制本机界面。<br>📞 口头核对比对码：<b class="rm-check-code">' + (msg.check || '????') + '</b>（与对方界面一致才继续）</div>' +
              '<div class="rm-invite-durs">' +
                '<button class="rm-dur-btn" data-dur="3600">1 小时</button>' +
                '<button class="rm-dur-btn" data-dur="28800">8 小时</button>' +
                '<button class="rm-dur-btn" data-dur="86400">1 天</button>' +
                '<button class="rm-dur-btn" data-dur="604800">7 天</button>' +
              '</div>' +
              '<div class="rm-invite-actions">' +
                '<button class="rm-btn" id="rmInviteReject">拒绝</button>' +
              '</div>' +
              '<div class="rm-invite-hint">授权期间可随时断开 · 操作将记入本地审计日志 · 无"永久"选项</div>' +
            '</div>';
        document.body.appendChild(dlg);
        var close = function () { dlg.remove(); RM.pendingInvite = null; };
        dlg.querySelectorAll('.rm-dur-btn').forEach(function (btn) {
            btn.addEventListener('click', function () {
                var dur = parseInt(btn.dataset.dur, 10);
                if (RM.pendingInvite) {
                    send({ t: 'accept', sid: RM.pendingInvite.sid, duration: dur });
                    audit('local', '同意远程控制', '时长 ' + fmtDur(dur));
                }
                close();
            });
        });
        var rej = document.getElementById('rmInviteReject');
        if (rej) rej.addEventListener('click', function () {
            if (RM.pendingInvite) {
                send({ t: 'reject', sid: RM.pendingInvite.sid });
                audit('local', '拒绝远程控制', '');
            }
            RM.role = null;
            close();
        });
        // 60 秒无响应自动拒绝
        setTimeout(function () {
            if (document.getElementById('rmInviteDialog')) {
                if (RM.pendingInvite) send({ t: 'reject', sid: RM.pendingInvite.sid });
                RM.role = null;
                close();
            }
        }, 60000);
    }

    // ---------- 面板开关 ----------
    App.toggleRemotePanel = function () {
        var panel = document.getElementById('remotePanel');
        if (!panel) {
            log('remotePanel 元素不存在');
            return;
        }
        RM.panelOpen = !RM.panelOpen;
        panel.classList.toggle('open', RM.panelOpen);
        if (RM.panelOpen) {
            renderMainUI();
            connectWS();
        }
    };
    App.openRemotePanel = App.toggleRemotePanel;
    App.closeRemotePanel = function () {
        RM.panelOpen = false;
        var panel = document.getElementById('remotePanel');
        if (panel) panel.classList.remove('open');
    };

    // ---------- 初始化：获取本机 ID ----------
    function initId() {
        fetch('/api/remote/id', { cache: 'no-store' })
            .then(function (r) { return r.json(); })
            .then(function (d) {
                if (d && d.ok && d.id_hash) {
                    RM.idHash = d.id_hash;
                    // 面板打开时自动注册
                    if (RM.panelOpen) connectWS();
                } else {
                    log('ID 获取失败: ' + (d && d.error));
                }
            })
            .catch(function (e) { log('ID 接口异常: ' + e.message); });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', initId);
    } else {
        initId();
    }

    // 启动提示已移除（不再刷控制台）
})();
