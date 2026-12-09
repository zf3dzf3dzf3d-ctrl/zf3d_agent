// ==== app-organize-mode.js — i 整理模式：画布框选对话 → 批量「总结 / 继续」 ====
// 功能：按住框选入口按钮（或 Ctrl+Alt 拖拽）在画布空白区拖出矩形，命中多个对话浮窗后
//       浮现操作条：「📋 总结」（新开对话生成所选对话的总结文档）「▶️ 继续」（新开对话注入
//       所选对话上下文继续工作）。复用批量问题（app-batch-questions.js）验证过的创建/发送管线。
// 依赖：App.chatBoxes / App.createChatBox / App.sendToModel / Store.addLog / toast（与主站一致）
(function () {
    'use strict';

    var MIN_RECT = 24;          // 最小框选尺寸（px，屏幕坐标），低于此视为误触
    var MAX_SELECTED = 30;      // 单次框选对话上限（防风暴）
    var CONTENT_LIMIT = 12000;  // 每个对话注入上下文的字符上限（超长截断头部）

    function toast(msg) {
        try {
            if (window.Toast && typeof Toast.show === 'function') { Toast.show(msg); return; }
            if (typeof window.toast === 'function') { window.toast(msg); return; }
        } catch (e) {}
        try { console.log('[i整理] ' + msg); } catch (e2) {}
    }

    function logInfo(chatId, kind, text) {
        try { if (window.Store && typeof Store.addLog === 'function') Store.addLog('info', chatId, kind, text); } catch (e) {}
    }

    // ===== 取当前可见对话浮窗列表（与 app-batch-questions.js 的取法一致）=====
    function visibleChats() {
        var arr = [];
        try {
            (window.App && App.chatBoxes || []).forEach(function (c) {
                if (c && c.el && c.el.parentNode) arr.push(c);
            });
        } catch (e) {}
        return arr;
    }

    // ===== 画布区域元素（真容器 id=canvasArea，驼峰；与 app-canvas.js/app-batch-questions.js 同源）=====
    function canvasArea() {
        return document.getElementById('canvasArea')
            || document.getElementById('canvas-area')
            || document.querySelector('.canvas-area')
            || document.body;
    }

    // 屏幕坐标 → 画布内容坐标：真源公式 world=(screen−view.x)/scale（画布 transform 先平移后缩放）
    // 【审计修复 2026-11-29 cb42】原 x/scale−view.x 数学不等价（差 view.x·(1/s−1)），缩放≠1 时落点偏移数百~上千世界px
    function toWorld(x, y) {
        try {
            if (typeof App.canvasGetView === 'function') {
                var v = App.canvasGetView();
                var scale = v.scale || 1;
                return { x: Math.round((x - (v.x || 0)) / scale), y: Math.round((y - (v.y || 0)) / scale) };
            }
        } catch (e) {}
        return { x: Math.round(x), y: Math.round(y) };
    }

    // ===== 状态 =====
    var S = {
        on: false,            // 整理模式是否激活
        marquee: null,        // 框选矩形 DOM
        sx: 0, sy: 0,         // 起点屏幕坐标
        active: false,        // 正在拖拽
        bar: null             // 浮动操作条
    };

    // ===== 模式开关按钮（挂到工具区；也支持快捷键 Ctrl+Alt+O）=====
    function ensureBtn() {
        if (document.getElementById('zfOrgBtn')) return;
        var btn = document.createElement('button');
        btn.id = 'zfOrgBtn';
        btn.type = 'button';
        btn.title = 'i 整理模式：框选多个对话后批量「总结/继续」（快捷键 Ctrl+Alt+O）';
        btn.textContent = '🗂️';
        btn.style.cssText = 'position:fixed;right:14px;bottom:200px;z-index:99997;width:38px;height:38px;'
            + 'border-radius:10px;border:1px solid var(--border,rgba(255,255,255,.14));'
            + 'background:var(--panel,rgba(20,22,32,.88));color:var(--text,#e8eaf2);font-size:17px;'
            + 'cursor:pointer;opacity:.75;transition:opacity .15s,box-shadow .15s;display:none;';
        btn.onmouseenter = function () { btn.style.opacity = '1'; };
        btn.onmouseleave = function () { btn.style.opacity = S.on ? '1' : '.75'; };
        btn.onclick = function () { setMode(!S.on); };
        document.body.appendChild(btn);
    }

    function setMode(on) {
        S.on = !!on;
        S.active = false;   // 【审计修复 2026-11-29 cb42】关模式同步终结拖拽态，防 Esc 残留半拖拽
        var btn = document.getElementById('zfOrgBtn');
        if (btn) {
            btn.style.opacity = S.on ? '1' : '.75';
            btn.style.boxShadow = S.on ? '0 0 0 2px rgba(88,166,255,.55)' : 'none';
            btn.title = S.on ? 'i 整理模式已开启：在画布空白处拖拽框选对话（Esc 退出）'
                             : 'i 整理模式：框选多个对话后批量「总结/继续」（快捷键 Ctrl+Alt+O）';
        }
        clearMarquee();
        hideBar();
        toast(S.on ? '🗂️ i 整理模式已开启：拖拽框选对话，Esc 退出' : '🗂️ i 整理模式已关闭');
    }

    // ===== 框选矩形 =====
    function clearMarquee() {
        if (S.marquee && S.marquee.parentNode) S.marquee.parentNode.removeChild(S.marquee);
        S.marquee = null;
    }

    function ensureMarquee() {
        if (!S.marquee) {
            var m = document.createElement('div');
            m.id = 'zfOrgMarquee';
            m.style.cssText = 'position:fixed;z-index:99998;pointer-events:none;display:none;'
                + 'border:1.5px dashed rgba(88,166,255,.9);background:rgba(88,166,255,.12);border-radius:6px;';
            document.body.appendChild(m);
            S.marquee = m;
        }
        return S.marquee;
    }

    // ===== 命中检测：对话浮窗与矩形相交 =====
    function hitChats(x1, y1, x2, y2) {
        var L = Math.min(x1, x2), R = Math.max(x1, x2), T = Math.min(y1, y2), B = Math.max(y1, y2);
        var hits = [];
        visibleChats().forEach(function (c) {
            var r = c.el.getBoundingClientRect();
            if (r.width < 40 || r.height < 60) return; // 过滤缩到极小的窗
            // 以窗体中心点命中（比全相交更直觉：框住大半就算）
            var cx = r.left + r.width / 2, cy = r.top + r.height / 2;
            if (cx >= L && cx <= R && cy >= T && cy <= B) hits.push(c);
        });
        return hits;
    }

    // ===== 浮动操作条 =====
    function hideBar() {
        if (S.bar && S.bar.parentNode) S.bar.parentNode.removeChild(S.bar);
        S.bar = null;
    }

    /* 【v2 2026-11-30 用户令】总览态精简（compact=true）：总结/继续两按钮并入底部 dock 图标排
       （app-minimap-organize.js buildDock）；【2026-12-01 用户令】总览态连轻提示也不弹
       （compact 分支已无调用方，代码保留防回退）；
       无限画布 Ctrl+Alt+O 框选（无 dock 场景）保持完整按钮不破坏老入口。 */
    function showBar(hits, x, y, compact) {
        hideBar();
        var bar = document.createElement('div');
        bar.id = 'zfOrgBar';
        bar.style.cssText = compact
            ? 'position:fixed;z-index:99997;display:flex;gap:6px;align-items:center;padding:4px 8px;'
              + 'border-radius:9px;background:var(--panel,rgba(18,20,30,.92));border:1px solid var(--border,rgba(255,255,255,.14));'
              + 'box-shadow:0 6px 18px rgba(0,0,0,.4);'
            : 'position:fixed;z-index:99997;display:flex;gap:8px;align-items:center;padding:8px 10px;'
              + 'border-radius:12px;background:var(--panel,rgba(18,20,30,.94));border:1px solid var(--border,rgba(255,255,255,.16));'
              + 'box-shadow:0 8px 28px rgba(0,0,0,.45);';
        var info = document.createElement('span');
        info.style.cssText = compact ? 'font-size:11px;color:#9aa2b8;max-width:150px;' : 'font-size:12px;color:#9aa2b8;max-width:180px;';
        info.textContent = compact ? ('已选 ' + hits.length + ' · 底部可总结/继续') : ('已选 ' + hits.length + ' 个对话');
        bar.appendChild(info);

        function mkBtn(label, cls, fn) {
            var b = document.createElement('button');
            b.type = 'button';
            b.textContent = label;
            b.style.cssText = 'padding:' + (compact ? '3px 8px' : '6px 12px') + ';font-size:' + (compact ? '12px' : '13px') + ';border-radius:8px;cursor:pointer;border:1px solid '
                + (cls === 'primary' ? 'rgba(88,166,255,.6)' : 'var(--border,rgba(255,255,255,.16))')
                + ';background:' + (cls === 'primary' ? 'rgba(88,166,255,.18)' : 'rgba(255,255,255,.06)')
                + ';color:var(--text,#e8eaf2);';
            b.onclick = function (ev) { ev.stopPropagation(); fn(); };
            return b;
        }
        if (!compact) {
            bar.appendChild(mkBtn('📋 总结', 'primary', function () { act(hits, 'summary'); hideBar(); }));
            bar.appendChild(mkBtn('▶️ 继续', '', function () { act(hits, 'continue'); hideBar(); }));
        }
        bar.appendChild(mkBtn('✕', '', function () { hideBar(); }));

        document.body.appendChild(bar);
        // 位置：框选结束点附近，防溢出屏幕
        var bw = bar.offsetWidth || 280, bh = bar.offsetHeight || 44;
        var px = Math.min(Math.max(8, x - bw / 2), window.innerWidth - bw - 8);
        var py = Math.min(Math.max(8, y + 14), window.innerHeight - bh - 8);
        bar.style.left = px + 'px';
        bar.style.top = py + 'px';
        S.bar = bar;
    }

    // ===== 读取所选对话的上下文文本 =====
    function collectContext(hits) {
        var parts = [];
        hits.forEach(function (c, idx) {
            var title = '';
            try {
                var tEl = c.el.querySelector('.chat-title, .title-text, [class*="title"]');
                if (tEl) title = (tEl.textContent || '').trim().slice(0, 60);
            } catch (e) {}
            var lines = [];
            try {
                (c.history || []).forEach(function (m) {
                    if (!m || !m.content) return;
                    var role = m.role === 'user' ? '用户' : (m.role === 'assistant' ? '助手' : m.role);
                    var txt = String(m.content).replace(/\s+/g, ' ').trim();
                    if (txt) lines.push(role + ': ' + txt);
                });
            } catch (e) {}
            var body = lines.join('\n');
            if (body.length > CONTENT_LIMIT) body = body.slice(0, CONTENT_LIMIT) + '\n…（超长截断）';
            parts.push('【对话 ' + (idx + 1) + '】' + (title ? '《' + title + '》' : '') + '\n' + (body || '（无历史内容）'));
        });
        return parts.join('\n\n');
    }

    // ===== 动作执行：复用批量问题验证过的创建+发送管线 =====
    // 【注入文字并开始 2026-12-13 用户令】mode='inject' 时 customText=用户输入的任务指令
    function act(hits, mode, customText) {
        if (!hits || !hits.length) { toast('未选中任何对话'); return; }
        var n = Math.min(hits.length, MAX_SELECTED);
        var src = hits[0];
        var srcModel = src.modelId || undefined;
        var srcOverride = src._modelIdOverride || '';
        var srcProject = src.projectId || ''; /* 【圣旨令 2026-12-05】只继承所选源对话自身绑定，不再回退活动项目 */
        var ctx = collectContext(hits.slice(0, n));
        var modeLabel = (mode === 'summary') ? '总结' : (mode === 'inject' ? '注入' : '继续');
        var prompt = (mode === 'summary')
            ? '请把下面 ' + n + ' 个对话的完整内容整理成一份总结文档，要求：\n'
              + '1) 提炼每个对话的主题与关键结论；\n2) 汇总跨对话的共性发现与分歧点；\n'
              + '3) 输出结构化 Markdown 总结文档（含标题/分节/要点），可直接存档使用。\n\n'
              + '===== 所选对话内容 =====\n' + ctx
            : (mode === 'inject')
            ? /* 【注入文字并开始 2026-12-13 用户令】所选上下文作背景 + 用户输入作任务指令 */
              '下面是之前几个对话的完整内容，作为本次任务的背景与上下文：\n\n'
              + '===== 此前对话内容 =====\n' + ctx + '\n\n'
              + '===== 本次任务指令 =====\n' + (customText || '')
            : '下面是之前几个对话的完整内容，请在同一背景下继续推进工作：'
              + '延续既定目标、遵循已有结论，不要重复已完成的部分，直接从当前进度往下做，'
              + '并给出下一步可执行的动作。\n\n'
              + '===== 此前对话内容 =====\n' + ctx;

        // 总量预检（防风暴上限 100，对齐 app-batch-questions.js:386）
        var existCnt = document.querySelectorAll('.chatbox').length;
        if (existCnt + 1 > 100) { toast('窗口总量将超上限 100，请先关闭部分对话'); return; }

        // 起点定位【v2 2026-11-30 用户令】：紧挨所选中最右侧对话的右边缘 +50px（世界坐标），y 对齐该对话
        var w2 = null;
        try {
            var rx = -Infinity, ry = 0, rw = 360;
            hits.forEach(function (c) {
                var cx = (typeof c.x === 'number') ? c.x : (c.el ? c.el.offsetLeft : 0);
                var cy = (typeof c.y === 'number') ? c.y : (c.el ? c.el.offsetTop : 0);
                var cw = (c.el && c.el.offsetWidth) || 360;
                if (cx > rx) { rx = cx; ry = cy; rw = cw; }
            });
            if (rx > -Infinity) w2 = { x: Math.round(rx + rw + 50), y: Math.round(ry) };
        } catch (eP) { w2 = null; }
        if (!w2) {
            // 兜底：选中对话无坐标信息时退回旧的视口 62% 逻辑
            var cr = canvasArea().getBoundingClientRect();
            w2 = toWorld(cr.left + cr.width * 0.62, cr.top + 120);
        }

        toast('🗂️ 正在创建' + modeLabel + '对话…');
        var chat = null;
        try {
            chat = window.App.createChatBox(w2.x, w2.y, srcModel, true);
        } catch (e) { console.error('[i整理] 创建失败', e); }
        if (!chat) { toast('对话创建失败（可能触发限流），请稍后重试'); return; }

        // 继承模型/引擎/项目（对齐 cloneChatBox/batch 的成熟做法）
        try {
            if (srcOverride) chat._modelIdOverride = srcOverride;
            chat._engine = (src && src._engine) || '';
            if (typeof chat._refreshModelPickerBtn === 'function') chat._refreshModelPickerBtn();
            if (srcProject) {
                chat.projectId = srcProject;
                if (typeof App._updateProjectBtn === 'function') App._updateProjectBtn(chat);
            }
        } catch (e) {}

        // 等 500ms 初始化完成再发送（与批量问题一致的防抖节奏）
        setTimeout(function () {
            try {
                var input = chat.el.querySelector('textarea');
                if (input) input.value = '';
                chat.history.push({ role: 'user', content: prompt });
                logInfo(chat.id, 'send', 'i整理模式自动发送（' + modeLabel + '，含 ' + n + ' 个对话上下文）');
                try { if (typeof App.updateChatTitle === 'function') App.updateChatTitle(chat.el, mode === 'summary' ? ('总结 ' + n + ' 个对话') : (mode === 'inject' ? ('注入：' + (customText || '').slice(0, 18)) : ('继续：' + (hits[0].id || '')))); } catch (eT) {}
                window.App.sendToModel(chat.el, chat);
                toast('✅ 已创建' + modeLabel + '对话并发送（含 ' + n + ' 个对话上下文）');
                // 【2026-12-01 用户令】总结/继续创建新对话后不再退出 i缩小整理模式：
                //   总览态下保持 zf-overview-mode 与本模式开关不动（不调 setMode(false)、
                //   不调 canvasOverviewToggle 退出总览），新对话已按世界坐标落在画布上，
                //   总览里直接可见、可继续框选下一轮；旧版「退模式+退总览飞到新对话居中」
                //   行为废止。非总览的无限画布 Ctrl+Alt+O 拖拽路径仍按旧行为退出本模式。
                if (!document.body.classList.contains('zf-overview-mode')) setMode(false);
            } catch (e) {
                console.error('[i整理] 发送失败', e);
                toast('发送失败：' + (e && e.message ? e.message : e));
            }
        }, 500);
    }

    // ===== 拖拽框选事件（pointer 系，兼容触摸）=====
    function onDown(e) {
        if (!S.on) return;
        if (e.button !== 0) return;
        // 只响应画布空白区：目标必须是画布区域本身，不是对话窗/按钮等
        var area = canvasArea();
        var t = e.target;
        var inArea = (t === area) || (area.contains(t) && !t.closest('.chatbox, button, input, textarea, select, .zf-org-ui'));
        if (!inArea || (t.closest && t.closest('.chatbox'))) return;
        S.active = true;
        S.sx = e.clientX; S.sy = e.clientY;
        var m = ensureMarquee();
        m.style.display = 'block';
        m.style.left = S.sx + 'px'; m.style.top = S.sy + 'px';
        m.style.width = '0px'; m.style.height = '0px';
        e.preventDefault();
    }

    function onMove(e) {
        if (!S.active) return;
        var m = ensureMarquee();
        var x = Math.min(S.sx, e.clientX), y = Math.min(S.sy, e.clientY);
        var w = Math.abs(e.clientX - S.sx), h = Math.abs(e.clientY - S.sy);
        m.style.left = x + 'px'; m.style.top = y + 'px';
        m.style.width = w + 'px'; m.style.height = h + 'px';
        // 实时高亮命中对话窗（视觉反馈）
        var hits = hitChats(S.sx, S.sy, e.clientX, e.clientY);
        visibleChats().forEach(function (c) {
            var isHit = hits.indexOf(c) >= 0;
            c.el.style.outline = isHit ? '2px solid rgba(88,166,255,.85)' : '';
            c.el.style.outlineOffset = '-2px';
        });
    }

    function onUp(e) {
        if (!S.active) return;
        S.active = false;
        var w = Math.abs(e.clientX - S.sx), h = Math.abs(e.clientY - S.sy);
        var hits = hitChats(S.sx, S.sy, e.clientX, e.clientY);
        // 清高亮
        visibleChats().forEach(function (c) { try { c.el.style.outline = ''; } catch (ex) {} });
        clearMarquee();
        if (w < MIN_RECT && h < MIN_RECT) return; // 误触
        if (!hits.length) { toast('框内没有对话浮窗'); return; }
        showBar(hits, e.clientX, e.clientY);
    }

    function bindEvents() {
        var area = canvasArea();
        // capture 阶段监听，先于画布平移逻辑；对话窗内交互不受影响（onDown 已过滤 .chatbox）
        area.addEventListener('pointerdown', onDown, true);
        window.addEventListener('pointermove', onMove);
        window.addEventListener('pointerup', onUp);
        document.addEventListener('keydown', function (ev) {
            if (ev.key === 'Escape') { if (S.on) setMode(false); hideBar(); }
            if (ev.ctrlKey && ev.altKey && (ev.key === 'o' || ev.key === 'O')) { ev.preventDefault(); setMode(!S.on); }
        });
    }

    // =====【i缩小整理模式·框选总结/继续 2026-11-30 用户令】=====
    // 用户要求：按钮加在 i缩小整理模式里（框选后浮现「总结/继续」），而不是无限画布右侧。
    // 原理：总览（缩小整理）模式下 app-canvas-overview.js 已自带框选/点选，选中集
    //   window.ZFCanvasOverview.selected()（.ov-selected）。本段 250ms 轻轮询监听选择集
    //   变化（与总览 700ms applyColors 轮询同风格）。【2026-12-01 用户令】总览态不再浮现
    //   任何提示条（底部 dock「总结/继续」图标已足够，提示条多余）；选中/清空/退出时
    //   只负责清掉旧提示条。无限画布 Ctrl+Alt+O 拖拽框选（非总览）仍保留完整操作条。
    (function overviewAuto() {
        var lastSig = null;
        // el → chat 对象映射（act/collectContext 需要 chat.history 等）
        function chatsFromEls(list) {
            var arr = [], boxes = (window.App && App.chatBoxes) || [];
            (list || []).forEach(function (el) {
                for (var i = 0; i < boxes.length; i++) {
                    if (boxes[i] && boxes[i].el === el) { arr.push(boxes[i]); break; }
                }
            });
            return arr;
        }
        // 选中集的屏幕包围盒下缘中点（操作条落点）
        function barPos(list) {
            var L = Infinity, T = Infinity, R = -Infinity, B = -Infinity, found = false;
            list.forEach(function (el) {
                var r = el.getBoundingClientRect();
                if (!r || r.width <= 0 || r.height <= 0) return;
                found = true;
                if (r.left < L) L = r.left;
                if (r.top < T) T = r.top;
                if (r.right > R) R = r.right;
                if (r.bottom > B) B = r.bottom;
            });
            return found ? { x: (L + R) / 2, y: B } : null;
        }
        function tick() {
            var ovOn = false;
            try { ovOn = document.body.classList.contains('zf-overview-mode'); } catch (e) {}
            if (!ovOn) { if (lastSig !== null) { lastSig = null; hideBar(); } return; }
            var list = [];
            try { list = (window.ZFCanvasOverview && window.ZFCanvasOverview.selected && window.ZFCanvasOverview.selected()) || []; } catch (e2) {}
            var sig = list.map(function (el) { return el.id; }).join(',');
            if (sig === lastSig) return;   // 未变化不重绘（防闪烁）
            lastSig = sig;
            if (!list.length) { hideBar(); return; }
            var hits = chatsFromEls(list);
            if (!hits.length) { hideBar(); return; }   // 选中了非对话节点（风筝/引擎等）不显示
            /* 【2026-12-01 用户令】总览态框选后不再弹「已选 N · 底部可总结/继续 ✕」提示条：
               底部 dock 图标已足够，功能零改动，仅去掉多余提示。 */
            hideBar();
        }
        setInterval(tick, 250);
    })();

    /* =====【dock 桥 v2 2026-11-30】供 app-minimap-organize.js 底部 dock 的「总结/继续」图标调用：
       读取总览选中集 → 映射 chat 对象 → 复用 act 管线（新对话落在最右选中对话右边缘+50px）。 */
    window.ZFOrganize = {
        runFromOverview: function (mode) {
            var list = [];
            try { list = (window.ZFCanvasOverview && ZFCanvasOverview.selected && ZFCanvasOverview.selected()) || []; } catch (e) {}
            if (!list.length) { toast('请先框选/点选对话，再点「总结/继续」'); return; }
            var boxes = (window.App && App.chatBoxes) || [];
            var hits = [];
            (list || []).forEach(function (el) {
                for (var i = 0; i < boxes.length; i++) {
                    if (boxes[i] && boxes[i].el === el) { hits.push(boxes[i]); break; }
                }
            });
            if (!hits.length) { toast('选中的不是对话窗口'); return; }
            act(hits, mode === 'continue' ? 'continue' : 'summary');
        },
        /* =====【注入文字并开始 2026-12-13 用户令｜2026-12-17 语义修正】=====
           框选/点选对话后点 dock「注入」图标 → 弹自绘输入框（textarea+开始/取消）→
           确认后【直接把这句话注入发送到每个所选对话本身】（addMsg 气泡 + history.push + sendToModel
           标准三件套，不新开对话、不打包素材）；空闲对话立即发，忙碌对话自动进排队区（queue），
           由现有队列泵在空闲时补发，互不打断正在跑的任务。 */
        injectFromOverview: function () {
            var list = [];
            try { list = (window.ZFCanvasOverview && ZFCanvasOverview.selected && ZFCanvasOverview.selected()) || []; } catch (e) {}
            if (!list.length) { toast('请先框选/点选对话，再点「注入」'); return; }
            var boxes = (window.App && App.chatBoxes) || [];
            var hits = [];
            (list || []).forEach(function (el) {
                for (var i = 0; i < boxes.length; i++) {
                    if (boxes[i] && boxes[i].el === el) { hits.push(boxes[i]); break; }
                }
            });
            if (!hits.length) { toast('选中的不是对话窗口'); return; }
            if (hits.length > MAX_SELECTED) hits = hits.slice(0, MAX_SELECTED);

            /* 自绘输入弹窗（复用 dock 自绘确认框同款风格，不依赖外部组件） */
            var old = document.getElementById('zf-org-inject-pop');
            if (old && old.parentNode) old.parentNode.removeChild(old);
            var ov = document.createElement('div');
            ov.id = 'zf-org-inject-pop';
            ov.style.cssText = 'position:fixed;inset:0;z-index:10060;background:rgba(0,0,0,.45);display:flex;align-items:center;justify-content:center;';
            var dlg = document.createElement('div');
            dlg.style.cssText = 'width:min(520px,92vw);background:#14161f;border:1px solid rgba(255,255,255,.18);border-radius:14px;padding:18px 20px;box-shadow:0 12px 40px rgba(0,0,0,.55);font-size:14px;color:#eef2ff;';
/* 【innerHTML豁免】静态对话框模板，唯一插值 hits.length 为数字 */
            dlg.innerHTML =
                '<div style="font-weight:600;margin-bottom:8px;">✏️ 注入文字并开始（已选 ' + hits.length + ' 个对话）</div>'
                + '<div style="opacity:.72;margin-bottom:10px;line-height:1.5;">这句话将【直接注入发送】到选中的每个对话里（不新建对话框；忙碌的对话自动排队，跑完当前任务后补发）。点「开始」即注入：</div>'
                + '<textarea id="zf-org-inject-text" placeholder="例如：把这几个对话里的结论整理成方案，并给出下一步…" style="width:100%;height:110px;box-sizing:border-box;resize:vertical;border-radius:8px;border:1px solid rgba(255,255,255,.22);background:#0d0f16;color:#eef2ff;padding:9px 11px;font-size:13px;line-height:1.5;outline:none;"></textarea>'
                + '<div style="display:flex;gap:10px;justify-content:flex-end;margin-top:12px;">'
                + '<button id="zf-org-inject-cancel" style="padding:7px 16px;border-radius:8px;border:1px solid rgba(255,255,255,.25);background:transparent;color:#dfe6ff;cursor:pointer;">取消</button>'
                + '<button id="zf-org-inject-ok" style="padding:7px 16px;border-radius:8px;border:none;background:#3b7bff;color:#fff;cursor:pointer;font-weight:600;">开始 ▶</button>'
                + '</div>';
            ov.appendChild(dlg);
            document.body.appendChild(ov);
            var ta = dlg.querySelector('#zf-org-inject-text');
            var close = function () { if (ov.parentNode) ov.parentNode.removeChild(ov); };
            var go = function () {
                var txt = (ta.value || '').trim();
                if (!txt) { toast('请先填写要注入的任务文字'); try { ta.focus(); } catch (eF) {} return; }
                close();
                /* 【用户令 2026-12-17·注入=发给所选对话本身】逐个 300ms 间隔直发（防并发风暴）：
                   空闲 → addMsg 气泡 + history.push + sendToModel 标准三件套；
                   忙碌(chat.isSending) → 不打断，chat.queue.push({text}) 入队，队列泵空闲时自动补发。 */
                var sent = 0, queued = 0;
                hits.forEach(function (chat, i) {
                    if (!chat || !chat.el) return;
                    setTimeout(function () {
                        try {
                            if (chat.isSending) {
                                chat.queue = chat.queue || [];
                                chat.queue.push({ text: txt });
                                try { if (typeof App.renderQueue === 'function') App.renderQueue(chat.el, chat); } catch (eQ) {}
                                queued++;
                                try { Store.addLog('info', chat.id, 'inject-direct', '忙碌对话已入队注入: ' + txt.substring(0, 60)); } catch (eL1) {}
                            } else {
                                chat._stopped = false;
                                try { if (typeof App.addMsg === 'function') App.addMsg(chat.el, txt, 'user', chat.modelId); } catch (eM) {}
                                chat.history.push({ role: 'user', content: txt });
                                try { Store.addLog('info', chat.id, 'inject-direct', '框选注入直发: ' + txt.substring(0, 60)); } catch (eL2) {}
                                App.sendToModel(chat.el, chat);
                                sent++;
                            }
                        } catch (e) {
                            try { Store.addLog('error', chat.id, 'inject-direct', '注入失败: ' + (e && e.message ? e.message : e)); } catch (eL3) {}
                        }
                        if (i === hits.length - 1) toast('已注入 ' + hits.length + ' 个对话（直发 ' + sent + ' · 排队 ' + queued + '）');
                    }, i * 300);
                });
            };
            dlg.querySelector('#zf-org-inject-cancel').addEventListener('click', function (e) { e.stopPropagation(); close(); });
            dlg.querySelector('#zf-org-inject-ok').addEventListener('click', function (e) { e.stopPropagation(); go(); });
            ov.addEventListener('mousedown', function (e) { if (e.target === ov) close(); });
            dlg.addEventListener('mousedown', function (e) { e.stopPropagation(); });
            dlg.addEventListener('keydown', function (e) {
                if (e.key === 'Escape') { e.stopPropagation(); close(); }
                if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); go(); }
            });
            setTimeout(function () { try { ta.focus(); } catch (eF) {} }, 60);
        }
    };

    function init() {
        bindEvents();
        // 【2026-11-30 用户令】无限画布右侧的 🗂️ 入口按钮不再显示：框选总结/继续功能
        //   整体迁入 i缩小整理模式（总览态自动接管，见下方 overviewAuto 段）。
        //   保留：Ctrl+Alt+O 快捷键（无限画布拖拽框选，无可见入口）与全部发送管线。
        console.log('[i整理] organize mode ready (overview auto mode)');
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
})();
