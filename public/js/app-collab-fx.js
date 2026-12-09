// ==== app-collab-fx.js — 协作流音效 + 暴击+1 动态特效（bravo 2026-11-30）====
// 功能：协作对话窗（_collabTeam / dataset.collabTeam）每收到一条 AI 新消息：
//   ① WebAudio 合成提示音（零音频文件依赖）；② 金色「💥 暴击 +1」飘字从该窗顶部冒出；
//   ③ 2 秒内连续消息形成连击（暴击 ×N，字号随连击增大）；④ 连击 ≥5 画布轻微震屏；
//   ⑤ 暴击总数 localStorage 持久化（键 zfCollabCrit）。
// 接线方式：包装 App.addMsg / App.addMsgStreaming（协作 AI 消息的两个统一落点），
//   不改动任何既有函数体；用户消息/typing/notice/error 一律不触发。
// 依赖：App.addMsg(App) / App.chatBoxes / addMsgStreaming 内部 onDone 回调链
(function () {
    'use strict';
    if (!window.App) { console.warn('[协作特效] App 未就绪，特效未启用'); return; }

    var SND = null;                 // AudioContext 懒加载
    var lastFire = 0;               // 全局节流（音效+飘字 ≥700ms 一次，工具播报密集时合并）
    var combo = 0, lastMsgAt = 0;   // 连击状态：2s 内连续消息 combo+1，否则归 1
    var total = 0;                  // 暴击总数（localStorage 持久化）
    try { total = parseInt(localStorage.getItem('zfCollabCrit') || '0', 10) || 0; } catch (e) {}

    // ---- WebAudio 合成音效（浏览器自动播放策略：首次用户交互后才能出声，之前静默） ----
    function ensureCtx() {
        if (SND) return SND;
        try {
            var AC = window.AudioContext || window.webkitAudioContext;
            if (AC) SND = new AC();
        } catch (e) {}
        return SND;
    }

    function tone(ctx, freq, at, dur, vol) {
        var o = ctx.createOscillator();
        var g = ctx.createGain();
        o.type = 'sine';
        o.frequency.setValueAtTime(freq, ctx.currentTime + at);
        g.gain.setValueAtTime(0.0001, ctx.currentTime + at);
        g.gain.exponentialRampToValueAtTime(vol, ctx.currentTime + at + 0.008);   // 8ms attack
        g.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + at + dur);  // 指数衰减
        o.connect(g); g.connect(ctx.destination);
        o.start(ctx.currentTime + at);
        o.stop(ctx.currentTime + at + dur + 0.02);
    }

    function playDing(cb) {
        var ctx = ensureCtx();
        if (!ctx) return;
        try {
            if (ctx.state === 'suspended') { ctx.resume(); if (ctx.state === 'suspended') return; }
            if (cb >= 3) {
                // 连击暴击：上扬三连琶音（更燃）
                tone(ctx, 659, 0,      0.14, 0.10);
                tone(ctx, 880, 0.055,  0.14, 0.11);
                tone(ctx, 1318, 0.11,  0.18, 0.13);
            } else {
                // 普通消息：单音「叮」上滑
                var o = ctx.createOscillator(), g = ctx.createGain();
                o.type = 'sine';
                o.frequency.setValueAtTime(880, ctx.currentTime);
                o.frequency.exponentialRampToValueAtTime(1318, ctx.currentTime + 0.07);
                g.gain.setValueAtTime(0.0001, ctx.currentTime);
                g.gain.exponentialRampToValueAtTime(0.11, ctx.currentTime + 0.008);
                g.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + 0.16);
                o.connect(g); g.connect(ctx.destination);
                o.start(); o.stop(ctx.currentTime + 0.18);
            }
        } catch (e) {}
    }

    // ---- 金色暴击飘字 ----
    function floatCrit(box, cb) {
        var r = null;
        try { r = box.getBoundingClientRect(); } catch (e) {}
        var x = r && r.width ? r.left + r.width / 2 : window.innerWidth / 2;
        var y = r ? Math.max(10, r.top - 6) : 120;
        var d = document.createElement('div');
        var size = 15 + Math.min(cb, 8) * 2;   // 连击越大字越大（封顶 31px）
        d.style.cssText = 'position:fixed;z-index:12000;pointer-events:none;left:' + x + 'px;top:' + y + 'px;'
            + 'font-size:' + size + 'px;font-weight:900;color:#ffd75e;white-space:nowrap;'
            + 'text-shadow:0 0 8px rgba(255,180,40,.9),0 1px 2px #7a4a00;'
            + 'transform:translate(-50%,-100%);animation:zfCritPop .9s ease-out forwards;';
        d.textContent = cb >= 3 ? ('💥 暴击 ×' + cb + ' +1') : '💥 暴击 +1';
        document.body.appendChild(d);
        setTimeout(function () { try { if (d.parentNode) d.parentNode.removeChild(d); } catch (e) {} }, 950);
    }

    // ---- CSS 动画注入（一次） ----
    function ensureCss() {
        if (document.getElementById('zfCollabFxCss')) return;
        var st = document.createElement('style');
        st.id = 'zfCollabFxCss';
        st.textContent =
            '@keyframes zfCritPop{0%{opacity:0;transform:translate(-50%,-100%) scale(.4);}'
            + '18%{opacity:1;transform:translate(-50%,-115%) scale(1.18);}'
            + '36%{transform:translate(-50%,-125%) scale(1);}'
            + '100%{opacity:0;transform:translate(-50%,-235%) scale(.92);}}'
            + '@keyframes zfShake{0%,100%{transform:translate(0,0);}'
            + '20%{transform:translate(1px,-1px);}40%{transform:translate(-1px,1px);}'
            + '60%{transform:translate(1px,1px);}80%{transform:translate(-1px,-1px);}}';
        document.head.appendChild(st);
    }

    // ---- 高连击震屏（画布轻微抖动 220ms） ----
    function shake() {
        var area = document.getElementById('canvasArea') || document.getElementById('canvas-area');
        if (!area) return;
        try {
            area.style.animation = 'none';
            void area.offsetWidth;   // 强制 reflow 重启动画
            area.style.animation = 'zfShake .22s linear';
            setTimeout(function () { try { area.style.animation = ''; } catch (e) {} }, 260);
        } catch (e) {}
    }

    // ---- 协作窗判定（dataset.collabTeam 真源，chat._collabTeam 兜底） ----
    function isCollab(box) {
        try {
            if (!box) return false;
            if (box.dataset && box.dataset.collabTeam) return true;
            if (box._collabTeam) return true;
            var c = (App.chatBoxes && App.chatBoxes.find)
                ? App.chatBoxes.find(function (x) { return x && (x.el === box || x.id === box.id); })
                : null;
            return !!(c && c._collabTeam);
        } catch (e) { return false; }
    }

    // ---- 触发入口 ----
    function fire(box) {
        var now = Date.now();
        if (now - lastMsgAt < 2000) combo++; else combo = 1;
        lastMsgAt = now;
        total++;
        try { localStorage.setItem('zfCollabCrit', String(total)); } catch (e) {}
        if (now - lastFire < 700) return;   // 节流合并
        lastFire = now;
        ensureCss();
        playDing(combo);
        floatCrit(box, combo);
        if (combo >= 5) shake();
    }

    function maybeFire(box, who, text) {
        if (who !== 'ai') return;                      // 只认 AI 新消息
        if (!isCollab(box)) return;                    // 只认协作窗
        if (!text || String(text).length < 1) return;  // 流式启动空占位跳过
        fire(box);
    }

    // ---- 钩 addMsg / addMsgStreaming（零侵入包装） ----
    try {
        if (typeof App.addMsg === 'function') {
            var _orig = App.addMsg;
            App.addMsg = function (box, text, who) {
                var r = _orig.apply(this, arguments);
                try { maybeFire(box, who, text); } catch (e) {}
                return r;
            };
        }
        if (typeof App.addMsgStreaming === 'function') {
            var _origS = App.addMsgStreaming;
            App.addMsgStreaming = function (box, text, who, modelId, isFinal, onDone) {
                var _cb = (typeof onDone === 'function') ? onDone : null;
                var wrapped = function (div) {
                    try { maybeFire(box, who, text); } catch (e) {}
                    if (_cb) _cb(div);
                };
                return _origS.call(this, box, text, who, modelId, isFinal, wrapped);
            };
        }
    } catch (e) { console.warn('[协作特效] hook 失败', e); }

    console.debug('[协作特效] collab fx ready（音效+暴击+1+连击+震屏，累计 ' + total + ' 暴击）'); // 【fix2#231】debug 级（生产折叠，保留排查开关）
})();
