/* bundle_assets.py 生成（fix4 白屏税治理）：勿手改，改源文件后重跑 --apply */
/* ==== chatbox-00-toast.js ==== */

/* 自研对话框 shim 已抽取至公共 zf-dialog-shim.js（S4 去重 2026-11-22），本文件不再重复注入 */

﻿// ==== 拆分自 app-chatbox.js：防风暴提示（右上角轻提示，自动消失）_新建窗口尺寸记忆_创建对话框_Shift+左键 ====
Object.assign(App, {


        // ===== 防风暴提示（右上角轻提示，自动消失）===== v2 渐变+动画版 2026-12-01
        // 设计：蓝紫渐变底+流光横移，入场右滑微弹，退场上浮淡出；color 参数仍兼容（作为渐变主色）
        _showStormToast: function(text, color) {
            try {
                // 一次性注入样式（keyframes 无法用 inline style 表达）
                if (!document.getElementById('zf-storm-toast-style')) {
                    var st = document.createElement('style');
                    st.id = 'zf-storm-toast-style';
                    st.textContent = [
                        '@keyframes zfStormIn{from{opacity:0;transform:translateX(48px) scale(.85)}60%{opacity:1;transform:translateX(-4px) scale(1.02)}to{opacity:1;transform:translateX(0) scale(1)}}',
                        '@keyframes zfStormOut{to{opacity:0;transform:translateY(-12px) scale(.92)}}',
                        '@keyframes zfStormFlow{0%{background-position:0% 50%}100%{background-position:200% 50%}}',
                        '.zf-storm-toast{position:fixed;top:16px;right:16px;z-index:99999;display:flex;align-items:center;gap:9px;color:#fff;padding:11px 18px;border-radius:12px;font-size:13px;font-weight:500;letter-spacing:.3px;font-family:system-ui,sans-serif;background:linear-gradient(120deg,#243b8f 0%,#4a6cf7 45%,#8b5cf6 100%);background-size:200% 100%;animation:zfStormIn .45s cubic-bezier(.22,1.2,.36,1) both,zfStormFlow 5s linear infinite;box-shadow:0 6px 24px rgba(74,108,247,.35),0 2px 8px rgba(0,0,0,.3),inset 0 1px 0 rgba(255,255,255,.18);border:1px solid rgba(255,255,255,.14);backdrop-filter:blur(6px);pointer-events:none;}',
                        '.zf-storm-toast.zf-storm-out{animation:zfStormOut .35s ease forwards}',
                        '.zf-storm-toast .zf-storm-icon{font-size:15px;filter:drop-shadow(0 1px 2px rgba(0,0,0,.35))}'
                    ].join('\n');
                    document.head.appendChild(st);
                }
                var t = document.createElement('div');
                t.className = 'zf-storm-toast';
                var ic = document.createElement('span');
                ic.className = 'zf-storm-icon';
                ic.textContent = '🛡';
                var tx = document.createElement('span');
                tx.textContent = text;
                t.appendChild(ic);
                t.appendChild(tx);
                if (color) { t.style.background = 'linear-gradient(120deg,' + color + ' 0%,#6a5af9 100%)'; t.style.backgroundSize = '200% 100%'; }
                document.body.appendChild(t);
                setTimeout(function() {
                    try { t.classList.add('zf-storm-out'); } catch (e2) {}
                    setTimeout(function() { try { t.remove(); } catch (e3) {} }, 360);
                }, 3600);
            } catch (e) { console.warn('[ChatBox] toast失败', e); }
        },

        // ===== 自定义确认对话框（替代 window.confirm 原生弹窗，风格与界面统一） =====
        _showCustomConfirm: function(opts) {
            try {
                opts = opts || {};
                var old = document.getElementById('zfCustomConfirm');
                if (old) old.remove();   // 同时只保留一个
                var overlay = document.createElement('div');
                overlay.id = 'zfCustomConfirm';
                overlay.style.cssText = 'position:fixed;inset:0;z-index:99999;background:rgba(0,0,0,.45);display:flex;align-items:center;justify-content:center;font-family:system-ui,sans-serif;';
                var box = document.createElement('div');
                box.style.cssText = 'min-width:320px;max-width:440px;background:#2d2d2d;color:#eee;border:1px solid #444;border-radius:10px;box-shadow:0 8px 32px rgba(0,0,0,.5);overflow:hidden;';
                var title = document.createElement('div');
                title.textContent = opts.title || '提示';
                title.style.cssText = 'padding:10px 16px;font-size:13px;color:#aaa;border-bottom:1px solid #3a3a3a;';
                var body = document.createElement('div');
                body.textContent = opts.message || '';
                body.style.cssText = 'padding:16px;font-size:14px;line-height:1.7;white-space:pre-wrap;';
                var btnRow = document.createElement('div');
                btnRow.style.cssText = 'display:flex;justify-content:flex-end;gap:10px;padding:0 16px 16px;';
                function mkBtn(text, primary, fn) {
                    var b = document.createElement('button');
                    b.textContent = text;
                    b.style.cssText = 'padding:8px 22px;border:none;border-radius:6px;font-size:13px;cursor:pointer;' +
                        (primary ? 'background:#1e88e5;color:#fff;' : 'background:#3a3a3a;color:#ddd;');
                    b.onmouseenter = function(){ b.style.filter = 'brightness(1.15)'; };
                    b.onmouseleave = function(){ b.style.filter = ''; };
                    b.onclick = function(){ close(); fn && fn(); };
                    return b;
                }
                function close() { if (overlay.parentNode) overlay.parentNode.removeChild(overlay); document.removeEventListener('keydown', onKey); }
                function onKey(e) { if (e.key === 'Escape') { close(); opts.onCancel && opts.onCancel(); } }
                btnRow.appendChild(mkBtn(opts.cancelText || '取消', false, function(){ opts.onCancel && opts.onCancel(); }));
                btnRow.appendChild(mkBtn(opts.okText || '确定', true, function(){ opts.onOk && opts.onOk(); }));
                box.appendChild(title); box.appendChild(body); box.appendChild(btnRow);
                overlay.appendChild(box);
                document.body.appendChild(overlay);
                document.addEventListener('keydown', onKey);
            } catch (e) {
                console.warn('[ChatBox] 自定义确认框失败，退回原生 confirm', e);
                var ok = _dlgConfirmSync(opts && opts.message || '');
                if (ok) { opts && opts.onOk && opts.onOk(); } else { opts && opts.onCancel && opts.onCancel(); }
            }
        },

        // ===== 新建窗口尺寸记忆（localStorage 持久化，重启后依然生效） =====
        // 【2026-12-06 收口】所有出口统一过 _qcClampSize：w∈[280, 85%视口宽≤2000] h∈[160, 90%视口高≤1400]
        // 出口1（UserSettings 偏好）此前只查 h>=200 下限、无上限（user-settings.js L106-118），
        // 偏好被污染成超高时新建框直接全面板——单窗快速创建首当其冲。
        // 【2026-12-06 第三层】固定上限 5000/1600 放行了历史「全画布宽条」脏值（≈视口宽，如 1840×900，
        // 恰在合法区间）→ 钳制形同虚设，用户复报巨大占位框。上限改为视口相关，脏值自动弃用走默认。
        _qcClampSize: function (o) {
            if (!o || !isFinite(o.w) || !isFinite(o.h)) return null;
            var w = Math.round(o.w), h = Math.round(o.h);
            /* 上限取视口相关值：1080p 下约 w≤1632 h≤972；上限保护（≤2000/1400）防极端超大显示器直放全屏 */
            var _vw = (window.innerWidth || 1200) * 0.85, _vh = (window.innerHeight || 800) * 0.90;
            var _mw = Math.min(_vw, 2000), _mh = Math.min(_vh, 1400);
            if (w < 280 || w > _mw || h < 160 || h > _mh) return null; /* 越界=脏值，弃用走默认 */
            return { w: w, h: h };
        },
        getLastBoxSize: function() {
            try {
                var self = this;
                var pref = window.UserSettings && UserSettings.getDefaultChatBoxSize ? UserSettings.getDefaultChatBoxSize() : null;
                var c1 = self._qcClampSize(pref); if (c1) return c1;
                var raw = UserSettings.get('zf3d_lastBoxSize');
                if (typeof raw === 'string') { try { raw = JSON.parse(raw); } catch (e) { raw = null; } }
                if (raw) {
                    var o = (typeof raw === 'string') ? JSON.parse(raw) : raw;
                    var c2 = self._qcClampSize(o); if (c2) return c2;
                }
            } catch (e) { }
            /* 【2026-11-26 用户需求】无偏好/无记忆时对话框默认 550x520（此前 null=走 CSS 动态宽） */
            return { w: 550, h: 520 };
        },
        rememberBoxSize: function(w, h) {
            try {
                /* 专注模式下对话区是全屏宽，尺寸不代表普通布局，不记忆，避免新建对话变得很宽 */
                if (document.body && document.body.classList.contains('zf-focus')) return;
                /* 【2026-12-06 修复】写入端与读取端 _qcClampSize 同口径：上限=视口相关（85%宽/90%高，
                   防极端屏放大到 ≤2000/1400），此前固定 5000/1600 放行了历史「全画布宽条」脏记忆，
                   成为下次快速创建单窗巨型占位框的污染源。 */
                if (!isFinite(w) || !isFinite(h)) return;
                var _vw = (window.innerWidth || 1200) * 0.85, _vh = (window.innerHeight || 800) * 0.90;
                var _wMax = Math.min(_vw, 2000), _hMax = Math.min(_vh, 1400);
                var _w = Math.round(w), _h = Math.round(h);
                if (_w >= 280 && _w <= _wMax && _h >= 160 && _h <= _hMax) {
                    UserSettings.set('zf3d_lastBoxSize', JSON.stringify({ w: _w, h: _h }));
                    if (window.UserSettings && UserSettings.setChatPreferences) UserSettings.setChatPreferences(null, { w: _w, h: _h }, null);
                }
            } catch (e) { }
        },


        // ===== 欢迎语构建（可在切换语言后重渲染）=====
        // 许愿空状态文案池（打开窗口随机取一，固化到 box._greetLine 防重渲染闪烁）
        _greetLines: function () {
            return [
                '朱峰带你飞',
                '开始许愿吧！我是灯神',
                '朱峰为你实现任何愿望，请许愿！',
                '来，开始许愿！',
                '你知道的一切都可以实现！',
                '不要害怕，你可以实现任何事情！',
                '让朱峰去思考，你负责指导！',
                '许下愿望，朱峰替你实现',
                '这里是许愿池，扔进你的问题',
                '灯神已上线，请说出你的愿望',
                '大胆说，朱峰接着',
                '每一个愿望都值得被实现',
                '把你的奇思妙想交给朱峰',
                '想到就能做到，开始许愿吧',
                '朱峰聆听中，请许愿',
                '愿望不分大小，尽管开口',
                '此刻起，你的想法会被实现',
                '灯神不打烊，随时来许愿',
                '说出愿望，剩下的交给朱峰',
                '你负责想象，朱峰负责实现',
                '这里没有不可能，只有没许的愿',
                '许一个愿，收获一个答案',
                '朱峰在线，等待你的愿望',
                '别让好点子沉睡，许个愿吧',
                '心有所愿，朱峰有所应',
                '把难题变成愿望，丢给朱峰',
                '许愿的入口就在这里',
                '你的一句话，朱峰的一份力',
                '勇敢许愿，朱峰为你圆梦',
                '愿望清单，从这一句开始'
            ];
        },
        _ensureGreetStyle: function () {
            if (document.getElementById('zf-greet-style')) return;
            var css = [
                '.chatbox-body .msg.ai[data-welcome]{',
                '  width:100%!important;max-width:100%!important;background:transparent!important;',
                '  border:none!important;box-shadow:none!important;padding:0!important;margin:0!important;',
                '  display:flex;align-items:center;justify-content:center;text-align:center;',
                '  position:relative;overflow:hidden;}',
                '.zf-empty-welcome{position:relative;width:100%;display:flex;flex-direction:row;flex-wrap:nowrap;align-items:center;justify-content:center;gap:12px;padding:34px 16px 30px;}',
                '.zf-empty-welcome .zf-ew-logo{width:40px!important;height:40px!important;max-width:40px!important;object-fit:contain!important;flex:0 0 40px!important;z-index:1;filter:grayscale(1) brightness(1.1) drop-shadow(0 4px 14px rgba(160,160,160,.25));border-radius:12px;opacity:.85;}',
                '.zf-empty-welcome .zf-ew-text{z-index:1;font-size:20px;font-weight:600;letter-spacing:1px;color:#a8aeb9;line-height:1.4;white-space:nowrap;flex:0 1 auto;min-width:0;max-width:calc(100% - 60px);overflow:hidden;text-overflow:ellipsis;background:none!important;-webkit-background-clip:initial!important;-webkit-text-fill-color:#a8aeb9!important;text-shadow:none!important;animation:zfGreetBreath 4.5s ease-in-out infinite;}',
                // 【2026-11 深色主题加亮】大师墨黑(ink)等深色背景下欢迎文字提亮，保证可读
                "html[data-theme='ink'] .zf-empty-welcome .zf-ew-text{color:#e8ebf1!important;-webkit-text-fill-color:#e8ebf1!important;text-shadow:0 1px 8px rgba(255,255,255,.12)!important;}",
                // 低调呼吸动画（透明度轻微起伏，无彩色）
                '@keyframes zfGreetBreath{',
                '  0%,100%{opacity:.72;}',
                '  50%{opacity:1;}',
                '}',
                // 窄窗口自适应：文字单行放不下时缩小字号，保证始终横排一行、居中
                '@media (max-width:560px){',
                '  .zf-empty-welcome{gap:8px;}',
                '  .zf-empty-welcome .zf-ew-text{font-size:16px;letter-spacing:0;}',
                '}',
                '@media (max-width:440px){',
                '  .zf-empty-welcome .zf-ew-text{font-size:13px;max-width:calc(100% - 52px);}',
                '}',
                // 出生动画（仅容器带 .zf-birth 时播放，避免模型回填重渲染时反复重播）：
                // logo 旋转弹入（弹性曲线），文字随后模糊滑入（错落 0.4s）
                '.zf-empty-welcome.zf-birth .zf-ew-logo{animation:zfLogoBirth .7s cubic-bezier(.34,1.56,.64,1) both;}',
                '.zf-empty-welcome.zf-birth .zf-ew-text{animation:zfTextBirth .55s cubic-bezier(.22,1,.36,1) .42s both;}',
                // 用户提问后欢迎语立刻淡出+上移消失（带动画）
                '.chatbox-body .msg.ai[data-welcome].zf-welcome-hide{',
                '  animation:zfWelcomeFadeOut .32s ease forwards!important;',
                '  pointer-events:none;}',
                '@keyframes zfWelcomeFadeOut{',
                '  0%{opacity:1;transform:translateY(0) scale(1);}',
                '  100%{opacity:0;transform:translateY(-14px) scale(.96);}',
                '}',
                // 出生：logo 从左上旋转缩放弹入，带轻微过冲，与消失动画形成呼应
                '@keyframes zfLogoBirth{',
                '  0%{opacity:0;transform:translate(-22px,-14px) scale(.3) rotate(-35deg);}',
                '  60%{opacity:.85;transform:translate(2px,2px) scale(1.12) rotate(8deg);}',
                '  100%{opacity:.85;transform:translate(0,0) scale(1) rotate(0deg);}',
                '}',
                // 出生：文字从右侧模糊淡入滑到位
                '@keyframes zfTextBirth{',
                '  0%{opacity:0;transform:translateX(18px);filter:blur(6px);}',
                '  100%{opacity:1;transform:translateX(0);filter:blur(0);}',
                '}'
            ].join('\n');
            try {
                var st = document.createElement('style');
                st.id = 'zf-greet-style';
                st.textContent = css;
                document.head.appendChild(st);
            } catch (e) {}
        },
        // ===== 每日开工简报 + 温和召回（拉 /api/user/brief，异步填充欢迎语下方，可静默失败） =====
        _briefCache: null,
        _fetchBrief: function (cb) {
            if (this._briefCache) { cb(this._briefCache); return; }
            try {
                fetch('/api/briefing', { cache: 'no-store' })
                    .then(function (r) { return r.json(); })
                    .then(function (d) { if (d && d.ok) cb(d); else cb(null); })
                    .catch(function () { cb(null); });
            } catch (e) { cb(null); }
        },
        _buildBriefLine: function (d) {
            // 温和召回措辞（池化，>2 天变"欢迎回来"），无损失厌恶元素；数据源 /api/briefing
            var b = d.briefing || d;
            var segs = [];
            if (b.daysAway === -1) {
                // 首次：不加召回语
            } else if (b.daysAway >= 2) {
                var pool = ['欢迎回来，接着上次继续', '好久不见，你的项目还在原地等你', '欢迎回来'];
                segs.push(pool[Math.floor(Math.random() * pool.length)]);
            } else if (b.daysAway >= 1) {
                segs.push('新的一天，昨日进度已就绪');
            }
            var plans = b.plans || [];
            if (plans.length > 0) {
                var p = plans[0];
                segs.push('「' + p.title + '」还有 ' + (p.total - p.done) + ' 步待做');
            }
            if (b.last_commit) {
                segs.push(String(b.last_commit).slice(0, 40));
            }
            var recs = b.recent_records || [];
            if (recs.length > 0 && segs.length < 3) {
                segs.push('最近在整理「' + recs[0] + '」');
            }
            // 资产仪表盘（阶段2）：让"越用越懂你"看得见，低调一行
            var s = b.stats || {};
            if (s.memoryTotal) {
                var bits = ['记忆 ' + s.memoryTotal + ' 条'];
                if (s.memoryWeek) bits.push('本周 +' + s.memoryWeek);
                if (s.plansActive) bits.push('进行中 ' + s.plansActive);
                if (s.daysTogether) bits.push('相伴 ' + s.daysTogether + ' 天');
                segs.push('[' + bits.join(' / ') + ']');
            }
            return segs.join(' · ');
        },
        _welcomeHtml: function (box) {
            this._ensureGreetStyle();  // 注入横排+透明背景样式（内部按 id 判重，多次调用安全）
            if (!box._greetLine) {
                var pool = this._greetLines();
                box._greetLine = pool[Math.floor(Math.random() * pool.length)];
            }
            var line = box._greetLine || '请开始您的许愿工程！';
            var logo = 'data:image/png;base64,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';  // 内联 base64，避免图片异步加载导致 logo 比文字慢半拍出现
            var esc = function (s) { return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); };
            // 仅首次出生时挂 .zf-birth（播放入场动画）。
            // 用 rAF 延后置 done：同步的「模型回填重渲染」发生在首帧绘制前，
            // 浏览器只会绘制最终 DOM 一次，故这次仍带 birth、动画正常播一次；
            // 之后任何重渲染（切换语言/异步回填）不再重播。
            var birthCls = box._zfBIRTHDone ? '' : ' zf-birth';
            if (!box._zfBIRTHPending && !box._zfBIRTHDone) {
                box._zfBIRTHPending = true;
                try {
                    requestAnimationFrame(function () {
                        requestAnimationFrame(function () { box._zfBIRTHDone = true; });
                    });
                } catch (e) { box._zfBIRTHDone = true; }
            }
            return '<div class="zf-empty-welcome' + birthCls + '">' +
                '<img class="zf-ew-logo" src="' + logo + '" alt="朱峰" style="width:40px;height:40px;max-width:40px;object-fit:contain;border-radius:12px;opacity:.85;">' +
                '<div class="zf-ew-text">' + esc(line) + '</div>' +
                '</div>';
        },
        // 简报异步填充（在欢迎语插入 DOM 后调用；失败静默留空）
        _attachBrief: function (box) {
            var self = this;
            this._fetchBrief(function (d) {
                try {
                    if (!d || !box || !box.querySelector) return;
                    var el = box.querySelector('.zf-welcome-brief');
                    if (!el) return;
                    var line = self._buildBriefLine(d);
                    if (line) el.textContent = line;
                    if (d && d.briefing && d.briefing.milestone) {
                        self._celebrate(d.briefing.milestone);
                    }
                } catch (e) {}
            });
        },
        // ===== 里程碑轻庆祝（阶段3）：低调居中提示，几秒淡出，点一下即关，无惩罚 =====
        _celebrateShown: {},
        _celebrate: function (m) {
            try {
                if (!m || !m.title) return;
                if (this._celebrateShown[m.key]) return;
                this._celebrateShown[m.key] = true;
                var old = document.getElementById('zf-milestone-toast');
                if (old) old.parentNode.removeChild(old);
                var t = document.createElement('div');
                t.id = 'zf-milestone-toast';
                t.style.cssText = 'position:fixed;left:50%;top:18%;transform:translateX(-50%);'
                    + 'z-index:99999;max-width:340px;padding:14px 20px;border-radius:14px;'
                    + 'background:rgba(28,30,36,.92);color:#e8ebf0;box-shadow:0 8px 30px rgba(0,0,0,.3);'
                    + 'text-align:center;font-size:14px;line-height:1.5;cursor:pointer;'
                    + 'opacity:0;transition:opacity .5s;backdrop-filter:blur(6px);';
                // 【XSS 整改 2026-11-23】m.title/m.msg 来自 /api/briefing 服务端数据，esc 后再拼 innerHTML
                // （textContent 结构需三个子 div，直接转义最省改动）。统一走 ZFMD.escapeHtml，未加载时本地兜底。
                var _escB = (window.ZFMD && ZFMD.escapeHtml) ? ZFMD.escapeHtml
                    : function (s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); };
                t.innerHTML = '<div style="font-size:22px;margin-bottom:4px;">✨</div>'
                    + '<div style="font-weight:600;">' + _escB(m.title) + '</div>'
                    + '<div style="color:#aeb4bf;font-size:12px;margin-top:3px;">' + _escB(m.msg || '') + '</div>';
                var dismiss = function () {
                    t.style.opacity = '0';
                    setTimeout(function () { if (t.parentNode) t.parentNode.removeChild(t); }, 500);
                };
                t.addEventListener('click', dismiss);
                document.body.appendChild(t);
                requestAnimationFrame(function () { t.style.opacity = '1'; });
                setTimeout(dismiss, 4200);
            } catch (e) {}
        },
        // ===== 欢迎语消失：用户提问（消息插入）后带动画移除欢迎语卡片 =====
        // ===== 欢迎语守护：仅当对话框没有任何真实对话消息时才显示 =====
        // 一旦出现真实消息（用户/AI），欢迎语立刻带动画消失；恢复的空会话则补回欢迎语
        _ensureWelcomeGuard: function (box) {
            try {
                if (!box || box._zfWelcomeGuard) return;
                box._zfWelcomeGuard = true;
                var self = this;
                var body = box.querySelector('.chatbox-body');
                if (!body) return;
                var check = function () {
                    var w = body.querySelector('[data-welcome]');
                    var realMsgs = body.querySelectorAll('.msg:not([data-welcome])');
                    if (realMsgs.length > 0) {
                        // 已有对话内容 → 欢迎语必须消失
                        if (w) self._dismissWelcome(box);
                    } else if (!w && !box._zfWelcomeDismissed) {
                        // 空会话（如恢复后无消息）→ 补回欢迎语
                        var div = document.createElement('div');
                        div.className = 'msg ai';
                        div.setAttribute('data-welcome', '1');
                        div.innerHTML = self._welcomeHtml(box);
                        body.insertBefore(div, body.firstChild);
                    }
                };
                check();
                new MutationObserver(check).observe(body, { childList: true, subtree: true });
            } catch (e) {}
        },
        _dismissWelcome: function (box) {
            try {
                if (!box || !box.querySelector) return;
                box._zfWelcomeDismissed = true;
                var w = box.querySelector('[data-welcome]');
                if (!w || w._zfHiding) return;
                w._zfHiding = true;
                w.classList.add('zf-welcome-hide');
                var rm = function () { if (w.parentNode) w.parentNode.removeChild(w); };
                setTimeout(rm, 360);
                w.addEventListener('animationend', rm, { once: true });
            } catch (e) {}
        },
        // ===== 创建对话框 =====
        createChatBox: function(clientX, clientY, modelId, trustedSpawn) {
            // 【防风暴闸门】所有限流检查在分配 id 之前完成（否则 id 会被浪费性递增）
            var canvas0 = document.getElementById('canvasContent') || document.getElementById('canvasArea');
            var cRect0 = canvas0.getBoundingClientRect();
            var self0 = this;

            var MAX_BOXES = 60;          // 画布窗口总量上限
            var CREATE_WINDOW_MS = 10000; // 频率窗口：10秒
            var MAX_PER_WINDOW = 8;      // 10秒内最多创建 8 个

            var now = Date.now();
            self0._createHistory = self0._createHistory || [];

            // 1) 总量上限：已有窗口 ≥ 60 时拒绝新建（用户双击画布会得到提示，关闭部分窗口后恢复）
            var boxesOnCanvas = document.querySelectorAll('.chatbox').length;
            if (boxesOnCanvas >= MAX_BOXES) {
                console.warn('[ChatBox] 窗口总量已达上限 ' + MAX_BOXES + '，拒绝新建（可能是程序失控，请检查）');
                self0._showStormToast('窗口已达上限 ' + MAX_BOXES + '，请先关闭部分窗口');
                return null;
            }

            // 2) 频率限制：10 秒内创建 > 8 个 → 判定为风暴，拒绝（窗口期过后自动恢复）
            // 【fix2#99】trustedSpawn 不再无条件跳过频率闸（审计 #99：程序化链路被滥用/劫持时风暴保护完全失效）：
            // 信任来源放宽为 5 倍配额（10 秒 40 个——策划师/审核员/多角色正常派单单轮 ≤10 窗完全无感），
            // 超出仍按风暴拦截；总量上限（60）对所有来源始终生效
            self0._createHistory = self0._createHistory.filter(function(t) { return now - t < CREATE_WINDOW_MS; });
            if (self0._createHistory.length >= (trustedSpawn ? MAX_PER_WINDOW * 5 : MAX_PER_WINDOW)) {
                console.warn('[ChatBox] 创建频率超限（10秒内 ' + self0._createHistory.length + ' 个' + (trustedSpawn ? '，信任来源放宽5倍仍超' : '') + '），疑似风暴，已拦截');
                self0._showStormToast('创建过快，10秒后再试（防失控保护）');
                return null;
            }
            self0._createHistory.push(now); // 信任来源也计数（仅一次），防止真风暴刷爆总量

            // 【模型同步】每次打开智能体（新建对话）都触发一次官网模型配置同步，
            // 30 秒节流防刷（时间戳存 localStorage）；同步失败静默，不影响新建对话。
            try {
                var _now = Date.now();
                var _last = parseInt(localStorage.getItem('zf_model_sync_ts') || '0', 10) || 0;
                if (_now - _last > 30000) {
                    localStorage.setItem('zf_model_sync_ts', String(_now));
                    fetch('/api/models/refresh', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ confirm: true }) }).then(function (r) { return r.ok ? r.json() : null; }).then(function (data) {
                        if (!data) return;
                        try {
                            if (Models.load) Models.load();
                            var _cur = null;
                            try { _cur = box._modelId || modelId || ''; } catch (e) {}
                            if (_cur && Models.get && !Models.get(_cur)) {
                                // 当前线路已被官网下架 → 三级优先级找默认（官网下发 → 本地 isDefault），都没有则留空白等用户手选，绝不取第一个
                                var _all = Models.list ? Models.list() : [];
                                var _isZf = function (m) { return !!(m && (m.zfLine || m.zfManaged || m.zfPinned || m.keyRef === 'zf_token' || m.keyRef === 'server' || (typeof Models !== 'undefined' && Models.isZfOfficial ? Models.isZfOfficial(m) : (typeof Models !== 'undefined' && Models.ZF_ENDPOINT_RE ? Models.ZF_ENDPOINT_RE.test(String(m.endpoint || '') + String(m.baseUrl || '')) : /127\.0\.0\.1:(8527|8559|8554|8787|8788)/.test(String(m.endpoint || '') + String(m.baseUrl || '')))))); }; // 【fix2#180】端口正则引 Models.ZF_ENDPOINT_RE 正源（兜底保留防时序）
                                var _def = _all.find(function (m) { return m.isDefault && m.enabled !== false && m.endpoint && _isZf(m); }) || _all.find(function (m) { return m.isDefault && m.enabled !== false && m.endpoint; }) || null;
                                if (_def && box._modelId !== undefined) box._modelId = _def.id;
                            }
                        } catch (e) {}
                    }).catch(function () {});
                }
            } catch (e) {}
            // 【模型同步】同上：每次打开智能体都触发一次，30 秒节流。
            try {
                var _now2 = Date.now();
                var _last2 = parseInt(localStorage.getItem('zf_model_sync_ts') || '0', 10) || 0;
                if (_now2 - _last2 > 30000) {
                    localStorage.setItem('zf_model_sync_ts', String(_now2));
                    fetch('/api/models/refresh', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ confirm: true }) })
                        .then(function(res) { return res.json(); })
                        .then(function(r) {
                            if (r && r.ok && typeof Models.load === 'function') {
                                Models.load().then(function() {
                                    // 官网已下架当前线路 → 三级优先级找默认（官网下发 → 本地 isDefault），都没有则留空白等用户手选，绝不取第一个
                                    if (self.modelId && !Models.get(self.modelId)) {
                                        var _all = (typeof Models.list === 'function') ? (Models.list() || []) : (Models.list || []);
                                        var _isZf = (typeof Models !== 'undefined' && Models.isZfOfficial) ? Models.isZfOfficial : function (m) { return !!(m && (m.zfLine || m.zfManaged || m.zfPinned)); };
                                        var _def = _all.find(function (m) { return m.isDefault && m.enabled !== false && m.endpoint && _isZf(m); }) || _all.find(function (m) { return m.isDefault && m.enabled !== false && m.endpoint; }) || null;
                                        if (_def) { self.modelId = _def.id; self._modelIdOverride = _def.modelId || ''; }
                                    }
                                });
                            }
                        })
                        .catch(function() {});
                }
            } catch (e) { /* localStorage 不可用时静默跳过 */ }

            var canvas = canvas0;
            // 对话框 absolute 定位的参照容器就是 canvas（canvasContent），
            // 因此坐标须以 canvas 的 getBoundingClientRect() 为基准（画布可经 transform 平移/缩放）。
            var cRect = cRect0;
            var self = self0;

            var box = document.createElement('div');
            box.className = 'chatbox';
            box.id = this.nextBoxId();
            /* 【窗口ID重启漂移 bug 2026-11-26 charlie 调查留痕】本文件此行保持原样：
               哨兵/离场唤醒重建窗（app-monitor.js 两处）此前生成全新 id，导致 cb3-xxx 重启后变 cb53-xxx、
               DB 会话错位/箭头断链。修复已落在 app-monitor.js 重建点（守卫+双改 id），此处注释防后人再走弯路。 */
            // 【鼠标跟随 + 视口钳制】未传坐标（或传 0/null）时回退到最近一次鼠标位置；
            // 再钳制到画布可视区内（按 scale 已含在 cRect 中），保证顶部/底部/左右不出屏
                            // 【信任派单守卫·v9】trustedSpawn 时传入的是画布逻辑坐标，可为负/超大，
                // 严禁用 !(>=0) 判空回退鼠标屏幕位置——画布平移后逻辑负坐标会被改成鼠标坐标，子窗飞走。
                if (!trustedSpawn && (!(clientX >= 0) || !(clientY >= 0))) {
                var _m = window.__zfLastMouse || {};
                clientX = (_m.clientX != null) ? _m.clientX : cRect.left + 100;
                clientY = (_m.clientY != null) ? _m.clientY : cRect.top + 60;
            }
            var _M = 8;                 // 屏幕边缘留白
            var _DEF_W = 380, _DEF_H = 140; // 新建框的默认估算尺寸（钳制用）
            // 【修复】画布经 transform: translate+scale(transformOrigin 0 0) 驱动，
            // canvasContent 的局部坐标 = (client坐标 - cRect左上) / scale。
            // 原实现漏除 scale，导致缩放/平移画布后新建框跑偏到原点附近的固定位置。
            var _scale = 1;
            try { _scale = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1; } catch (e) { _scale = 1; }
            if (!(_scale > 0)) _scale = 1;
            var _lx, _ly;
            if (trustedSpawn && typeof clientX === 'number' && typeof clientY === 'number') {
                /* 【信任派单·逻辑坐标】策划师/审核员等程序化派单传入的是画布逻辑坐标
                   （与 chat.el.style.left 同一坐标系），直接使用；
                   不能当屏幕坐标换算+视口钳制，否则画布平移/缩放后子窗跑到老远 */
                _lx = clientX;
                _ly = clientY;
            } else {
                _lx = (clientX - cRect.left) / _scale;
                _ly = (clientY - cRect.top) / _scale;
            }
            // 【修复】钳制基准改为「当前可见区域」的局部坐标范围，而非画布 [0, 全宽]。
            // 旧实现钳在 [8, 全宽-388]：画布平移后鼠标局部坐标（如 3000+）被硬拉回固定边界，
            // 表现为"新建框总出现在固定位置不跟鼠标"。
            // 可见区局部范围：canvasContent 原点在视口的偏移 = -translate，即
            // x ∈ [-tx/scale, (-tx + 可视宽)/scale]，translate 从 computed transform 矩阵读取。
            // 【信任派单钳制守卫·v8】trustedSpawn=true 时绝不允许任何可视区钳制改写逻辑坐标——
            // 实测（view.x=-40497 场景）传 41203 会被下方钳制改成 -40397（差 8 万），正是"子对话飞到很远"的元凶。
            // 只有鼠标/双击等屏幕坐标路径（trustedSpawn=false）才做可视区钳制。
            (function () {
                if (trustedSpawn) return;
                var _tx = 0, _ty = 0;
                try {
                    var _tr = getComputedStyle(canvas).transform;
                    if (_tr && _tr !== 'none') {
                        var _m = _tr.match(/matrix\(([^)]+)\)/);
                        if (_m) { var _p = _m[1].split(','); _tx = parseFloat(_p[4]) || 0; _ty = parseFloat(_p[5]) || 0; }
                    }
                } catch (e) {}
                var _visL = -_tx / _scale, _visT = -_ty / _scale;
                var _visR = _visL + cRect.width / _scale, _visB = _visT + cRect.height / _scale;
                var _EDGE = 8, _ESTW = 380, _ESTH = 140; // 边缘留白/新建框估算尺寸（局部作用域，避免遮蔽外层 _M/_DEF_W/_DEF_H）
                /* 【磁吸修复】不再按估算尺寸整框钳入可视区——那会把屏幕右缘/底部
                   点击创建的新框强行"拉回"贴边位置（体感像磁吸）。
                   改为只保证框至少露出 120px 可见（与 fit-viewport 的 MIN_VISIBLE 对齐），
                   创建位置完全跟手，出界部分由 fit-viewport 在窗口变化时兜底。 */
                var _KEEP = 120; // 至少保证可见的宽度/高度
                var _maxX = _visR - Math.min(_ESTW, _KEEP) - _EDGE;
                var _maxY = _visB - Math.min(_ESTH, _KEEP) - _EDGE;
                _lx = Math.max(_visL + _EDGE, Math.min(_lx, _maxX));
                _ly = Math.max(_visT + _EDGE, Math.min(_ly, _maxY));
            })();
            box.style.left = _lx + 'px';
            box.style.top = _ly + 'px';
            /* 【v6.2 修复 2026-12-06 用户报障·新建框巨型宽条】创建瞬间立即落内联宽高。
               此前 width/height 依赖下方 lastSize 兜底（在 appendChild/欢迎语/模型回填等多步之后），
               中间任一步抛异常或 localStorage 无 lastSize 时，.chatbox 的 CSS 默认尺寸是
               「全画布大小」（style-chatbox.css: width calc(100%-2*inset) / height calc(100%-inset-15px)），
               新框以巨大宽条形态出现、把面板全顶上去；进整理模式重排（走恢复路径，无条件设宽高）后才恢复。
               恢复路径本就无条件设内联宽高，这里对齐同一保障；后续 lastSize/专注模式逻辑照常覆盖本默认值。 */
            box.style.width = _DEF_W + 'px';
            box.style.height = _DEF_H + 'px';
            /* 【z序规则 2026-12-01】协作窗 z 不得高于顶栏时间天气弹层(1000)，超带则钳回 900~939 */
            box.style.zIndex = (window.App && App.clampCollabZ) ? App.clampCollabZ(box, ++this.zCounter) : (++this.zCounter);

            // 【用户习惯继承】未显式指定模型线路时，使用上次选择的大模型线路
            // （仅继承线路；模型ID覆盖/思考强度一律取所选线路自身的默认值，不继承上次对话的）
            // （持久化于 private/用户设置/user_settings.json，永久保留；仅影响新对话，不改老对话已有设置）
            var _habit = null;
            try {
                _habit = (window.UserSettings && UserSettings.get) ? UserSettings.get('lastModelSelection', null) : null;
            } catch (e) { _habit = null; }
            if (!modelId && _habit && _habit.modelId) {
                try {
                    if (Models.get(_habit.modelId)) modelId = _habit.modelId;
                } catch (e) { }
            }
            var model = modelId ? Models.get(modelId) : null;
            var boxName = model ? model.name : '未选择模型';
            // 新对话以右侧模型设置为初始快照；后续底部选择器的修改仅作用于本对话。
            // 【分层记忆】优先恢复该线路上次用户记住的 模型ID/思考强度（language 分类），无记忆才用线路默认值，
            // 保证新对话能记住用户上次选择，且模型ID与思考强度始终匹配该线路，不会串台。
            var initialModelIdOverride = model ? (model.modelId || '') : '';
            var initialReasoningEffort = model ? (model.reasoningEffort || ReasoningLevels.defaultValue()) : '';
            if (modelId) {
                try {
                    var _memSel = (window.UserSettings && UserSettings.get) ? (UserSettings.get('modelSelectionMemory', null) || {}) : {};
                    var _rec = (_memSel['language'] && _memSel['language'][modelId]) || null;
                    if (_rec) {
                        if (_rec.modelIdOverride) initialModelIdOverride = String(_rec.modelIdOverride);
                        if (_rec.reasoningEffort) initialReasoningEffort = String(_rec.reasoningEffort);
                    }
                    // 思考强度必须与该模型ID的合法档位匹配，否则回退默认档
                    var _reList = (typeof ReasoningLevels !== 'undefined') ? ReasoningLevels.listFor(initialModelIdOverride, model) : null;
                    if (_reList && _reList.length) {
                        var _ok = _reList.some(function (it) { return it.value === initialReasoningEffort; });
                        if (!_ok) initialReasoningEffort = _reList[0].value;
                    }
                } catch (eMem) {}
            }
            // 修复（5.2.5）：新对话不再盲目继承上一个对话的模型ID覆盖/思考强度
            // （改用 modelSelectionMemory 分层记忆：分类→线路→各自记住的值，跨线路不会串台）。

            // 生成工具分类选择器（与恢复路径一致）
            var _newCatName = Tools.activeCategory || '极简';
            if (!Tools.categories[_newCatName]) _newCatName = '极简';
            Tools.chatCategories[box.id] = _newCatName;
            // 新对话引擎（默认引擎或第一个）→ 分类下拉按引擎过滤
            var _newEngId = '';
            try {
                var _de = (typeof DB !== 'undefined' && DB.getEngines && DB.getEngines().length)
                    ? (DB.getEngines().find(function (en) { return en.default; }) || DB.getEngines()[0]) : null;
                _newEngId = _de ? _de.id : '';
            } catch (e) {}

            box.innerHTML =
                App.buildChatboxPanels({
                    header: App.buildChatboxHeader({
                        title: '',
                        headerTitleAttr: '拖拽移动对话；Shift+左键拖拽：按下即在鼠标处复制一个一模一样的对话并跟随拖动',
                        extraBeforeButtons: '<span class="proj-name" style="display:none"></span>'
                    })
                });
                App.fillChatboxConfigWidgets(box, { engineId: '', categoryName: _newCatName });
                // 欢迎消息（新建对话专属，切换语言后自动重渲染）
                box.querySelector('.chatbox-body').innerHTML =
                    '<div class="msg ai" data-welcome="1">' + this._welcomeHtml(box) + '</div>';
                // 【守护】欢迎语只在无对话内容时显示；一旦有消息自动动画消失
                this._ensureWelcomeGuard(box);

            
            // 欢迎语上下文（供切换语言后重渲染使用）
            box._welcomeCtx = { model: model, mid: initialModelIdOverride || '', re: initialReasoningEffort || '', catName: _newCatName || '' };
            // 修复：首次渲染发生在 _welcomeCtx 赋值之前（此时 ctx 为空对象），
            // 导致即便模型已同步命中，欢迎语也会固化"未选择模型"。此处补一次同步重渲染。
            if (model) {
                try {
                    var _wb0 = box.querySelector('[data-welcome]');
                    if (_wb0) _wb0.innerHTML = self0._welcomeHtml(box);
                } catch (e) {}
            }

            // 修复（5.2.5）：Models.load() 为异步，新建对话瞬间模型库可能尚未加载完成，
            // 导致 Models.get() 返回 null → 欢迎语固化"未选择模型"。
            // 此处兜底：模型库加载完成后（轮询等待 _loaded），按 chat 实际模型回填并重渲染欢迎语。
            // 异步兜底：即便初次 model 为 null（模型库未加载完/习惯继承失败），只要存在
            // 期望的模型线路ID（显式传入的或习惯保存的线路），等模型库
            // 加载完成后回填并重渲染欢迎语，避免固化"未选择模型"。
            var _habitMid = (_habit && _habit.modelId) ? String(_habit.modelId) : '';
            if (!model && (initialModelIdOverride || modelId || _habitMid || _habit)) {
                (function _waitModelsReWelcome(tries) {
                    if (tries <= 0) return;
                    if (window.Models && Models._loaded) {
                        try {
                            if (!chat.modelId && _habitMid) chat.modelId = _habitMid;
                            // 修复（5.2.5）：不再用习惯里的 modelIdOverride 覆盖，
                            // 下方按线路默认回填，保证模型ID/思考强度与所选线路匹配。
                            var _m = Models.get(chat._modelIdOverride || chat.modelId) || null;
                            if (!_m && _habitMid) _m = Models.get(_habitMid) || null;
                            if (!_m) {
                                // 仍无具体模型时，尝试用右侧面板/默认模型兜底
                                try {
                                    var _ml = (Models.list && Models.list()) || [];
                                    if (_ml.length) _m = _ml.find(function (x) { return x && x.enabled !== false; }) || _ml[0];
                                } catch (e) {}
                            }
                            if (_m) {
                                chat.modelId = chat.modelId || _m.id;
                                if (!chat._modelIdOverride) chat._modelIdOverride = _m.modelId || '';
                                box._welcomeCtx.model = _m;
                                var _wb2 = box.querySelector('[data-welcome]');
                                if (_wb2) _wb2.innerHTML = self0._welcomeHtml(box);
                            }
                        } catch (e) {}
                        return;
                    }
                    setTimeout(function () { _waitModelsReWelcome(tries - 1); }, 200);
                })(50); // 最多等待 10 秒
            }


            
            try {
                // 【监听器泄漏收口 2026-11-23】具名挂 box，稍后（bindChatBox 产生 chat._cleanup 后）
                // 登记进 chat._cleanup.listeners，closeChatBox 时随对话框一并移除；
                // 原先匿名注册 document 监听且永不移除，每建一窗累积一个 i18n:changed 监听。
                box._zfI18nHandler = function () {
                    try {
                        var _wb = box.querySelector('[data-welcome]');
                        if (_wb && _wb.parentNode) _wb.innerHTML = self0._welcomeHtml(box);
                    } catch (e) { }
                };
                document.addEventListener('i18n:changed', box._zfI18nHandler);
            } catch (e) { }

            canvas.appendChild(box);
            // 【弹出动画】从点击位置缩放弹出的入场动画（transform-only，不影响布局/定位）
            box.classList.add('zf-box-open');
            setTimeout(function() { box.classList.remove('zf-box-open'); }, 300);

            // 新建窗口应用"最后激活窗口"的尺寸（localStorage 记忆，重启后依然生效）
            // 【2026-12-06 修复「快速创建单个对话出现巨型占位框把界面抬起来」】
            // 根因：v6.2 修复只保证了 appendChild 前有内联尺寸，但此处用记忆尺寸覆盖时
            //   宽度有钳制（280~5000）、高度却是裸赋值——一旦 localStorage 的
            //   zf3d_lastBoxSize 或 UserSettings 本地缓存偏好（defaultChatBoxSize）里
            //   的高度是脏值（超大/NaN/被污染），新框高度立即失控：
            //   .chatbox 的 CSS 回退尺寸是「接近整个面板」（width 100%-4% / height 100%-15px），
            //   巨型框把下方面板全部顶起 = 用户看到的"占位框抬起界面"。
            //   组队路径建窗后走 collab v20 排布逻辑会重设规范尺寸所以无感；
            //   进 i整理模式重排会无条件重设尺寸，退出后框恢复 = "整理一次就看不到"。
            // 修复：w/h 双钳制（上限视口相关）+ NaN 防御 + 回退 CSS 默认尺寸（最后防线：宁可默认也不能全面板）。
            var lastSize = this.getLastBoxSize();
            if (lastSize && isFinite(lastSize.w) && isFinite(lastSize.h)) {
                var _vw = (window.innerWidth || 1200) * 0.85, _vh = (window.innerHeight || 800) * 0.90;
                var _nw = Math.max(280, Math.min(Math.round(lastSize.w), Math.min(_vw, 2000)));
                var _nh = Math.max(160, Math.min(Math.round(lastSize.h), Math.min(_vh, 1400)));
                box.style.width = _nw + 'px';
                box.style.height = _nh + 'px';
            } else {
                /* 脏值防御：记忆尺寸无效时显式落 CSS 同款回退尺寸，绝不裸放任其全面板 */
                box.style.width = '550px';
                box.style.height = '520px';
            }
            /* 【专注模式宽度修复 2026-11-30】专注模式下新建/派出的对话宽度应与无限画布普通对话一致
               （源窗 host 前的真实宽），而不是舞台全屏宽。优先取 zfFocusMode.realPos 的 w，
               无快照时夹取到 380~640 常规区间。 */
            try {
                if (window._zfFocusActive && window.zfFocusMode && typeof window.zfFocusMode.realPos === 'function') {
                    var _hostEl = document.querySelector('#zfStage .zf-hosted');
                    var _szRef = window.zfFocusMode.realPos(String((_hostEl && _hostEl.id) || box.id || ''));
                    var _fw2 = (_szRef && _szRef.w > 0) ? _szRef.w : 420;
                    _fw2 = Math.max(300, Math.min(_fw2, 640));
                    box.style.width = _fw2 + 'px';
                }
            } catch (eFSZ) {}

            // 新会话直接继承用户习惯 JSON 中的默认压缩档位，避免首次发送前异步读取产生竞态。
            var compressionModes = { toolResults: 'minimal', historyAnswers: 'minimal' };
            try {
                if (window.UserSettings && UserSettings.getChatCompressionModes) {
                    compressionModes = UserSettings.getChatCompressionModes(box.id);
                }
            } catch (e) {}

            // 记录对话框状态
            var chat = {
                id: box.id,
                el: box,
                modelId: modelId,
                chatNum: this.chatCounter,
                history: [],
                createdAt: Date.now(),
                isSending: false,
                abortController: null,
                queue: [],
                _stopped: false,
                // 【2026-12-06 用户令·修「新建对话显示未知项目」】新建对话继承当前活动项目
                // （只读 App.activeProject 快照，不广播不改全局状态）；无活动项目时保持无绑定。
                // 注：此条覆盖 2026-12-05 圣旨令的「一律无绑定」——用户 2026-12-06 报障
                // 「创建出来的对话框在项目的位置显示未知项目」并要求实时正确显示。
                projectId: (function(){ try { return (App.activeProject && App.activeProject.id) ? App.activeProject.id : null; } catch(eAP) { return null; } })(),
                _compressMode: compressionModes.toolResults,
                _historyMode: compressionModes.historyAnswers,
                _modelIdOverride: initialModelIdOverride,
                _reasoningEffort: initialReasoningEffort,
                _engine: (typeof DB !== 'undefined' && DB._engine) ? String(DB._engine) : ''
            };
            this.chatBoxes.push(chat);
            // 【2026-12-06 用户令】projectId 继承在上方 chat 对象定义处；按钮初始化由下方
            // 原有「初始化项目按钮显示」调用（_updateProjectBtn）完成，无需提前。

            // 自动归入项目 →【2026-12-06 用户令更新】新建对话继承当前活动项目（见上方 chat.projectId），
            // 按钮由原 _updateProjectBtn 调用点立即初始化；旧「焦点继承/DB 延迟补归」层级仍停用。
            // 2026-12-05 圣旨令的「一律无绑定」被用户 2026-12-06 报障覆盖：
            // 「创建出来的对话框在项目位置显示未知项目」——新建必须实时显示当前项目。
            // 激活
            this.activate(box);

            // 绑定事件
            this.bindChatBox(box, chat);

            // 【监听器泄漏收口 2026-11-23】createChatBox 里注册的 i18n:changed 监听登记进
            // chat._cleanup（bindChatBox 刚初始化好 listeners 数组），随对话框关闭一并移除
            try {
                if (box._zfI18nHandler && chat._cleanup && Array.isArray(chat._cleanup.listeners)) {
                    chat._cleanup.listeners.push({ target: document, event: 'i18n:changed', handler: box._zfI18nHandler });
                }
            } catch (e) {}

            // 初始化项目按钮显示
            this._updateProjectBtn(chat);

            // 持久化（立即写入，防抖会因快关/刷新丢数据）
            Store.saveChatBox(chat, true);
            // 【战役B·默认入组 2026-12-05 bravo】新建对话自动领协作席（lp-collab-everyone 步骤3）：
            // fire-and-forget，失败/无活组静默（不阻断建窗）；trustedSpawn（协作派窗）与
            // 已带身份的窗跳过，防止占错席。响应回填身份 → Store 落库（collabIdentity 已持久化）。
            if (!trustedSpawn && !(box._collabTeam || chat._collabTeam)) {
                try {
                    fetch('/api/collab/autobind', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ chat_id: box.id }) })
                        .then(function (r) { return r.json(); })
                        .then(function (j) {
                            if (j && j.ok && j.bound && !chat._closed) {
                                chat._collabTeam = String(j.team_id || '');
                                chat._collabCodename = String(j.codename || '');
                                try { if (box) { box._collabTeam = chat._collabTeam; box._collabCodename = chat._collabCodename; } } catch (e) {}
                                Store.saveChatBox(chat);
                                Store.addLog('info', box.id, 'collab-autobind', '默认入组: ' + j.team_id + '#' + j.codename);
                            }
                        })
                        .catch(function () {});
                } catch (e) {}
            }
            // 【修复】欢迎语（data-welcome）不写入持久化消息，避免重启恢复后进入对话上下文
            var _wm0 = box.querySelector('.msg:not([data-welcome])');
            if (_wm0) Store.addMessage(box.id, 'assistant', _wm0.textContent, 'text', chat.modelId);
            Store.addLog('info', box.id, 'create', '创建对话框，模型: ' + (boxName));

            // 更新状态栏
            if (typeof Tools !== 'undefined' && Tools.toolResultArchive) {
                delete Tools.toolResultArchive[chat.id];
            }
            this.updateStatus();
            this.hideHint();
            this.updateMinimap();

            // 【连击联动】新建对话框 = 一次打击（连击 +1，带爆裂特效）
            try { window.dispatchEvent(new CustomEvent('zf-combo-hit', { detail: { tool: '新建对话' } })); } catch (e) {}

            return chat;
        },

        // ===== Shift+左键拖拽复制对话 =====
        // 行为：按下瞬间（mousedown 且 shiftKey）立即创建一个副本对话（新对话 id、DB 单独一条会话记录），
        // 副本出现在鼠标按下的位置，随后鼠标继续拖拽时副本跟随鼠标移动（原对话不动），
        // 松开后副本停在松开位置。副本内容与原对话完全一致（含渲染方式）。
        cloneChatBox: function(srcChat, pressX, pressY) {
            var self = this;
            if (!srcChat || !srcChat.el) return null;

            // 0) 记录源对话当前信息（必须在创建副本前读取，创建后 DOM 会刷新）
            var srcTitleEl = srcChat.el.querySelector('.title');
            var srcTitle = srcTitleEl ? (srcTitleEl.textContent || '').trim() : ('对话' + (srcChat.chatNum || ''));
            var srcCollapsed = srcChat.el.classList.contains('collapsed');
            var srcModelId = srcChat.modelId || '';
            var srcModelIdOverride = srcChat._modelIdOverride || '';
            var srcReasoningEffort = srcChat._reasoningEffort || '';
            var srcProjectId = srcChat.projectId || null;
            var srcToolCat = (typeof Tools !== 'undefined' && Tools.chatCategories) ? (Tools.chatCategories[srcChat.id] || null) : null;
            var srcEngine = srcChat._engine || '';
            var srcW = srcChat.el.offsetWidth || 480;
            var srcH = srcChat.el.offsetHeight || 520;
            // 消息深拷贝（含 role/content/type/ts/model_id，保证渲染方式一致：final/text 等）
            var srcMsgs = (Store.getMessages(srcChat.id) || []).map(function(m) {
                var cp = {};
                for (var k in m) {
                    if (Object.prototype.hasOwnProperty.call(m, k)) cp[k] = m[k];
                }
                return cp;
            });
            // history 也复制一份（用于发送上下文）
            var srcHistory = (srcChat.history || []).map(function(h) { return { role: h.role, content: h.content }; });

            // 1) 按源对话的画布坐标创建副本，保持鼠标抓取点与原对话一致。
            var newChat = self.createChatBox(srcChat.x, srcChat.y, srcModelId);
            if (!newChat) return null;
            // 副本继承源对话已经独立设置的模型 ID 与思考强度。
            newChat._modelIdOverride = srcModelIdOverride;
            newChat._reasoningEffort = srcReasoningEffort;
            newChat._engine = srcEngine;
            if (typeof newChat._refreshModelPickerBtn === 'function') newChat._refreshModelPickerBtn();

            // 2) 覆盖项目归属：副本属于源对话同一个项目
            newChat.projectId = srcProjectId;
            for (var i = 0; i < Store.data.chatBoxes.length; i++) {
                if (Store.data.chatBoxes[i].id === newChat.id) {
                    Store.data.chatBoxes[i].projectId = srcProjectId;
                    break;
                }
            }
            if (srcProjectId && typeof DB !== 'undefined' && DB.online) {
                DB.setNodeProject(newChat.id, srcProjectId).catch(function() {});
            }

            // 3) 覆盖工具分类（极简/编程/写作）
            if (srcToolCat && typeof Tools !== 'undefined' && Tools.chatCategories) {
                Tools.chatCategories[newChat.id] = srcToolCat;
                // 更新触发按钮显示
                try {
                    var trig = newChat.el.querySelector('.tool-cat-trigger');
                    var catObj = Tools.categories[srcToolCat];
                    if (trig && catObj) {
                        var ic = trig.querySelector('.tool-cat-icon');
                        var nm = trig.querySelector('.tool-cat-name');
                        if (ic) ic.textContent = catObj.icon || '📄';
                        if (nm) nm.textContent = '工具分类'; // 【固定文字】
                        // 重建下拉菜单并高亮当前分类
                        var menu = trig.nextElementSibling;
                        if (menu) {
                            var catList = Tools.getCategoryList(newChat.id, newChat._engine || '');
                            var catHtml = '';
                            catList.forEach(function(c) {
                                catHtml += '<div class="tool-cat-item' + (c.active ? ' active' : '') + '" data-cat="' + c.name + '">' +
                                    '<span class="tool-cat-item-icon">' + c.icon + '</span>' +
                                    '<span class="tool-cat-item-name">' + c.name + '</span>' +
                                    '</div>';
                            });
                            menu.innerHTML = catHtml;
                        }
                    }
                } catch (e) {}
            }

            // 4) 尺寸/层级与源一致
            newChat.el.style.width = srcW + 'px';
            newChat.el.style.height = srcH + 'px';
            /* 【z序规则 2026-12-01】协作窗克隆 z 不得高于顶栏时间天气弹层(1000)，超带则钳回 900~939 */
            newChat.el.style.zIndex = (window.App && App.clampCollabZ) ? App.clampCollabZ(newChat.el, (++this.zCounter)) : (++this.zCounter);

            // 5) 折叠状态一致
            if (srcCollapsed) newChat.el.classList.add('collapsed');

            // 6) 标题与源一致（同一渲染方式，仅 id 不同）
            try {
                var newTitleEl = newChat.el.querySelector('.title');
                if (newTitleEl) newTitleEl.textContent = srcTitle;
                newChat.title = srcTitle;
            } catch (e) {}

            // 7) 用源消息完整替换初始欢迎消息：清空 DOM + Store + DB
            var body = newChat.el.querySelector('.chatbox-body');
            if (body) body.innerHTML = '';
            if (typeof Store.clearMessages === 'function') {
                Store.clearMessages(newChat.id);
            } else if (Store.data && Store.data.messages) {
                Store.data.messages[newChat.id] = [];
            }

            // 8) 逐条写入源消息（Store 内存 + SQLite 新会话；保留 role/type/ts，渲染方式与源一致）
            srcMsgs.forEach(function(m) {
                var role = m.role || 'user';
                var content = m.content || '';
                var type = m.type || 'text';
                var mModel = m.model_id || m.modelId || srcModelId || '';
                try {
                    if (typeof Store.addMessage === 'function') {
                        Store.addMessage(newChat.id, role, content, type, mModel);
                    } else {
                        if (!Store.data.messages[newChat.id]) Store.data.messages[newChat.id] = [];
                        Store.data.messages[newChat.id].push({ role: role, content: content, type: type, ts: m.ts || Date.now() });
                    }
                } catch (e) {
                    console.error('[cloneChatBox] 写入消息失败:', e);
                }
            });
            // DB 直接按原始 ts 归档（新会话 id，时间与源一致）
            if (Store.dbOnline && typeof DB !== 'undefined' && srcMsgs.length) {
                DB.clearChatHistory(newChat.id).then(function() {
                    srcMsgs.forEach(function(m) {
                        DB.addChatMessage(newChat.id, m.role || 'user', m.content || '', m.model_id || m.modelId || srcModelId || '', null, m.ts).catch(function() {});
                    });
                }).catch(function() {});
            }

            // 9) 渲染到副本 DOM —— 懒渲染（克隆路径：history 已由 srcHistory.slice() 整体赋值，noHistory 防双写）
            newChat.history = srcHistory.slice();
            if (srcMsgs.length) {
                var cbody = newChat.el.querySelector('.chatbox-body');
                if (cbody && typeof App.renderChatTail === 'function') {
                    App.renderChatTail({ el: newChat.el, querySelector: function(s) { return newChat.el.querySelector(s); }, id: newChat.id }, newChat, srcMsgs, {
                        source: 'chatbox-00\u514b\u9686',
                        noHistory: true,
                        onDone: function() {
                            try { self._refreshUserMsgBtns(cbody); } catch (e) {}
                        }
                    });
                } else if (cbody) {
                    var msgIdx = 0;
                    var CHUNK = 8;
                    (function renderChunk() {
                        var end = Math.min(msgIdx + CHUNK, srcMsgs.length);
                        var frag = document.createDocumentFragment();
                        for (; msgIdx < end; msgIdx++) {
                            var m = srcMsgs[msgIdx];
                            // 跳过工具调用日志（实际持久化字段为 role='tool_call'/type='tool'）与打字中占位
                            if (m.type === 'typing' || m.type === 'tool_call' || m.type === 'tool' || m.role === 'tool_call' || m.role === 'tool') continue;
                            var div = document.createElement('div');
                            var whoCls = (m.role === 'user' ? 'user' : (m.role === 'error' ? 'error' : 'ai'));
                            div.className = 'msg ' + whoCls + (m.type === 'final' ? ' ai-final' : '');
                            self.setMsgContent(div, m.content, whoCls);
                            frag.appendChild(div);
                        }
                        cbody.appendChild(frag);
                        if (msgIdx < srcMsgs.length) {
                            requestAnimationFrame(renderChunk);
                        } else {
                            /* 【B组性能修复】克隆对话渲染完成后裁剪副本 DOM，与实时裁剪同口径 */
                            try { if (window.trimMsgDom) window.trimMsgDom(cbody); } catch (eT) {}
                            cbody.scrollTop = cbody.scrollHeight;
                        }
                        try { self._refreshUserMsgBtns(cbody); } catch (e) {}
                    })();
                }
            }

            // 10) 副本默认显示在源对话上方（y 坐标更高），避免完全重叠看不到新副本；
            //    保留鼠标在标题栏中的抓取偏移；新副本提升层级显示在原对话上方。
            try {
                var CLONE_OFFSET_Y = -32; // 负值 = 在源对话上方
                var sourceLeft = typeof srcChat.x === 'number' ? srcChat.x : srcChat.el.offsetLeft;
                var sourceTop = typeof srcChat.y === 'number' ? srcChat.y : srcChat.el.offsetTop;
                newChat.el.style.left = sourceLeft + 'px';
                newChat.el.style.top = (sourceTop + CLONE_OFFSET_Y) + 'px';
                /* 【z序规则 2026-12-01】协作窗克隆 z 不得高于顶栏时间天气弹层(1000)，超带则钳回 900~939 */
                newChat.el.style.zIndex = (window.App && App.clampCollabZ) ? App.clampCollabZ(newChat.el, (++self.zCounter)) : (++self.zCounter);
                newChat.x = sourceLeft;
                newChat.y = sourceTop + CLONE_OFFSET_Y;
            } catch (e) {
                console.warn('[Shift+拖拽] 初始位置设置失败:', e);
            }

            // 11) 持久化节点信息（含新 projectId / 标题 / 尺寸 / 位置）
            Store.saveChatBox(newChat);

            // 12) 日志 + 刷新视图
            Store.addLog('info', newChat.id, 'clone', 'Shift+拖拽复制对话（源: ' + srcChat.id + '，消息 ' + srcMsgs.length + ' 条）');
            if (typeof self.updateProjectView === 'function') { try { self.updateProjectView(); } catch (e) {} }
            if (typeof self.updateStatus === 'function') { try { self.updateStatus(); } catch (e) {} }
            if (typeof self.updateMinimap === 'function') { try { self.updateMinimap(); } catch (e) {} }

            return newChat;
        },
});
;

/* ==== chatbox-display-modes.js ==== */
// ==== chatbox-display-modes.js — 两档显示模式（full / minimal）====
// 策划案 v3.5 P2 实现档：渲染层过滤而非数据层丢弃——历史照常完整存库，点开即全量补渲染。
// 三档定义：
//   full    完整模式（默认）：标题+思维链+工具+选项+输入行，一切照旧
//   minimal 极简模式：只显示最近一轮「用户问题→AI答案」，思维链/工具调用/选项按钮全部隐藏
// 【S2 2026-11-15】title 标题档已废：用户拍板「废标题模式」，三档收敛两档。
// 切换入口：
//   1) 对话框标题 Alt+双击（2026-11-23 整改：普通双击让位给标题双击重命名，见 init 内注释）：
//      full ↔ minimal 循环切换
//   2) header 档位按钮 .zf-display-mode-btn（后续接入 header 模板；当前以 Alt+双击为主入口）
// 数据层：box.dataset.display（'minimal'/'title'，缺省=full），Store.saveChatBox 持久化 displayMode。
(function () {
    if (typeof App === 'undefined') { setTimeout(init, 300); return; }
    init();

    var ORDER = ['full', 'minimal'];

    function getMode(box) {
        var m = box.dataset.display || 'full';
        return m === 'title' ? 'minimal' : m; // 【S2】旧 title 档归一化为 minimal
    }

    // minimal 档核心：把「最后一个 .msg.user 及其后所有兄弟」打上放行标记
    function markLastRound(box) {
        var body = box.querySelector('.chatbox-body');
        if (!body) return;
        Array.prototype.forEach.call(body.querySelectorAll('.msg.zf-minimal-show'), function (m) {
            m.classList.remove('zf-minimal-show');
        });
        var msgs = body.querySelectorAll('.msg.user');
        var last = msgs[msgs.length - 1];
        if (!last) {
            // 无用户消息时放行最后一条消息兜底（欢迎页等）
            var all = body.querySelectorAll('.msg');
            last = all[all.length - 1];
        }
        while (last) {
            last.classList.add('zf-minimal-show');
            last = last.nextElementSibling;
        }
    }

    function setMode(box, mode, chat) {
        if (ORDER.indexOf(mode) === -1) mode = 'full';
        // 先清理档位标记
        delete box.dataset.display;
        box.classList.remove('zf-minimal');

        if (mode === 'minimal') {
            box.classList.remove('collapsed');   // minimal 需要正文区
            box.dataset.display = 'minimal';
            box.classList.add('zf-minimal');
            markLastRound(box);
        }
        // 【S2】title 分支已废；full 分支无需额外清理（标记已在上方统一摘除）
        // chat 对象同步 + 落库
        chat = chat || (App.chatBoxes ? App.chatBoxes.find(function (c) { return c.el === box; }) : null);
        if (chat) { chat.displayMode = mode; try { Store.saveChatBox(chat); } catch (e) {} }
    }

    function cycleMode(box) {
        var cur = getMode(box);
        var next = ORDER[(ORDER.indexOf(cur) + 1) % ORDER.length];
        setMode(box, next);
        var names = { full: '完整', minimal: '极简（仅最近问答）' };
        if (typeof ToastStack !== 'undefined' && ToastStack.show) {
            var t = document.createElement('div');
            t.textContent = '显示档位：' + names[next];
            try { ToastStack.show(t, 1200); } catch (e) {}
        } else if (typeof App !== 'undefined' && App.showToast) {
            try { App.showToast('显示档位：' + names[next]); } catch (e) {}
        }
        return next;
    }

    function init() {
        // 标题 Alt+双击循环档位（2026-11-23 整改）：
        // 原实现为捕获阶段双击 + stopPropagation，把普通双击也吃掉了——chatbox-03 的
        // 「双击标题重命名」入口因此永远收不到事件（双击重命名失效的根因）。
        // 现在：只有按住 Alt 的双击（e.altKey）才切换档位并拦截；普通双击不做任何处理、
        // 原样放行给 chatbox-03 的重命名 trackListener(titleEl,'dblclick',...) 分支。
        document.addEventListener('dblclick', function (ev) {
            if (!ev.altKey) return; // 普通双击：不拦截，放行给重命名等既有交互
            var titleEl = ev.target.closest && ev.target.closest('.chatbox-header .title');
            if (!titleEl || titleEl.querySelector('input')) return;
            var box = titleEl.closest('.chatbox');
            if (!box) return;
            ev.preventDefault(); ev.stopPropagation();
            cycleMode(box);
        }, true);

        // 档位按钮（事件委托）
        document.addEventListener('click', function (ev) {
            var btn = ev.target.closest && ev.target.closest('.zf-display-mode-btn');
            if (!btn) return;
            var box = btn.closest('.chatbox');
            if (!box) return;
            ev.preventDefault(); ev.stopPropagation();
            cycleMode(box);
        });

        // minimal 档：流式/新增消息后自动保持「只看最后一轮」——MutationObserver 批量重算标记
        new MutationObserver(function (muts) {
            muts.forEach(function (m) {
                var box = m.target.closest && m.target.closest('.chatbox.zf-minimal');
                if (box) markLastRound(box);
            });
        }).observe(document.body, { childList: true, subtree: true });
    }

    // 暴露 API：diverge 子对话默认极简、批量收口、恢复路径调用
    window.ZFDisplayModes = {
        get: getMode,
        set: setMode,
        cycle: cycleMode,
        setMinimal: function (box) { setMode(box, 'minimal'); },
        setFull: function (box) { setMode(box, 'full'); }
    };
})();
;

/* ==== chatbox-status-machine.js ==== */
// ==== chatbox-status-machine.js — 七态状态机（丢界面≠停摆） ====
// 策划案 P-七态：统一状态枚举 + 持久化 + 恢复 + 广播
// 七态定义（唯一真源 chat.runState，序列化字段 runState）：
//   idle         空闲（灰）
//   streaming    AI 流式输出中（琥珀脉冲）
//   tool_running 工具执行中（蓝脉冲）
//   waiting_user AI 已回复等用户输入（绿）
//   queued       排队中（黄）
//   failed       失败（红）
//   minimized    已最小化到标题（紫）
// 设计原则：
//   1) 渲染层只认 .status-dot class 与 data-state；数据层 chat.runState 是唯一真源
//   2) 恢复时运行态（streaming/tool_running/queued）安全降级 idle —— 丢界面≠停摆：状态可恢复，运行不凭空复活
//   3) 在 P2 三档之上工作：title/minimal 档状态点实时着色
(function () {
    if (typeof window === 'undefined') return;

    var STATES = ['idle', 'streaming', 'tool_running', 'waiting_user', 'queued', 'failed', 'minimized'];
    var RUNNING_STATES = { streaming: 1, tool_running: 1, queued: 1 };
    // 七态 → 现有 status-dot 着色类映射（全部复用 style-chatbox.css 已有颜色，零新增 CSS）
    var DOT_CLASS = {
        idle: 'status-idle',
        streaming: 'status-sending',
        tool_running: 'status-active',
        waiting_user: 'status-success',
        queued: 'status-queued',
        failed: 'status-error',
        minimized: 'status-collapsed'
    };

    function chatOf(box) {
        try {
            /* 【整改 2026-11-23】容器名修正：全站真实容器是 App.chatBoxes（chatbox-00 createChatBox
               push、chatbox-01/06 等消费，全仓 140+ 处），原先写错为 App.chats（恒 undefined），
               导致本模块永远拿不到 chat 对象——runState 不落 chat 内存、set 不持久化不广播。
               （zf-app-collect.js 的 App.chats 仅是其自身的兜底读取，非容器定义） */
            if (window.App && App.chatBoxes && box) {
                for (var i = 0; i < App.chatBoxes.length; i++) if (App.chatBoxes[i].el === box) return App.chatBoxes[i];
            }
        } catch (e) {}
        return null;
    }

    function apply(box, state) {
        if (!box) return;
        var dot = box.querySelector('.status-dot');
        if (dot) dot.className = 'status-dot ' + (DOT_CLASS[state] || 'status-idle');
        box.dataset.state = state;
        var chat = chatOf(box);
        if (chat) chat.runState = state;
    }

    window.ZFStatusMachine = {
        STATES: STATES,
        // 设置状态：写 DOM + 写 chat 内存 + 持久化 + 广播
        set: function (box, state) {
            if (STATES.indexOf(state) < 0 || !box) return;
            apply(box, state);
            var chat = chatOf(box);
            try { if (chat) Store.saveChatBox(chat); } catch (e) {}
            if (chat) this.broadcast(chat.id, state);
        },
        get: function (box) {
            return (box && box.dataset.state) || 'idle';
        },
        // 恢复路径：存档为运行态则安全降级 idle（后台运行上下文已随旧页面消失）
        restore: function (box, saved) {
            var st = (saved && STATES.indexOf(saved) >= 0) ? saved : 'idle';
            if (RUNNING_STATES[st]) st = 'idle';
            apply(box, st);
        },
        // 广播：CustomEvent 通知其他模块/未来多窗（title/minimal 档监听此事件刷新聚合视图）
        broadcast: function (id, state) {
            try { document.dispatchEvent(new CustomEvent('zf:runstate', { detail: { id: id, state: state } })); } catch (e) {}
        }
    };
})();
;

/* ==== chatbox-11-lazy-history.js ==== */
// ========== chatbox-11-lazy-history.js - 历史消息懒渲染+上翻页（v2.0） ==========
// 【背景】重启恢复/恢复已关闭/克隆/会话面板等恢复路径此前全量渲染整段历史，
// 每条走完整 md 管线（hljs 高亮等），再由 trimMsgDom 把头部摘掉——先花大力气渲染再扔掉。
// 【方案】恢复时只渲尾部 TAIL 条（批量 HTML 拼接一次插入 + md 渲染 LRU 缓存），
// 头部留"显示更早的全部"按钮（带 compress-selector 类防 trimMsgDom 误摘），
// 点击一次分批向前补载到最早（批间 setTimeout(0) 让出主线程，单批高度差补偿防滚动跳动），
// 消息导航/定位经 ensureMsgVisible 自动补载。
// 【v2.0 口径升级 2026-11-23】用户拍板"对话框显示100条，点击向上看到上面全部内容"：
// TAIL 30→100、FULL 40→120；按钮从"每点一次补 30 条"改为一键展开全部；
// 展开后 body._histExpanded=true，实时裁剪 v4 / trimMsgDom 见标记跳过（不再裁掉展开的历史）。
// 数据层零改动：Store/DB/chat.history 照旧，AI 上下文、搜索、导出（经 loadAllBeforeExport）不受影响。
// 【v2.1 口径升级 2026-11-26】用户再拍板"新对话要实时顶掉老对话"：
// ①发现泄漏：_histExpanded 一键展开后永久停裁 → 用户点过一次展开的窗从此不顶掉，历史越滚越多回到卡顿
//   （实测：400 条重 md = 2.8 万 DOM 节点，滚动到底 707ms，构建 208ms，真机更甚）。
// ②修复=展开态自动降级：展开后挂 _histExpTimer（默认 90s 无新消息交互即收回到 TAIL 窗口，
//   _histExpanded 复位、恢复上翻按钮，数据层零动——用户要看再点上翻，分批渲染防长任务）。
// ③每条新消息（App.addMsg）都会 bumpTimer 重置倒计时：正在聊的展开窗保持展开，停下 90s 后自然收回。
// ④展开历史区挂 content-visibility:auto 懒渲染（屏外气泡跳过 layout/paint，治展开态滚动卡）。
(function () {
    'use strict';
    var TAIL = 100;     // 初始渲染尾部条数（用户拍板 100 条口径）
    var FULL = 120;     // 总条数 ≤ FULL 时全量渲染（短对话零感知）
    var BATCH = 30;     // 单批渲染粒度（展开全部时逐批让出主线程防长任务卡帧）
    var COLLAPSE_IDLE_MS = 90000; // 【v2.1】展开态自动降级倒计时：90 秒无新消息即收回到 TAIL 窗口
    // 【md 渲染 LRU 缓存】key = chatId + '::' + 序号 + '::' + 内容 hash，命中即零解析
    var _cache = new Map();
    var _CACHE_MAX = 600;

    function _hash(s) {
        var h = 0, i, c;
        s = String(s || '');
        for (i = 0; i < s.length; i++) { c = s.charCodeAt(i); h = ((h << 5) - h + c) | 0; }
        return h;
    }

    function _cachedMdHtml(chatId, idx, content, role) {
        // 【口径统一 2026-11-23】user 气泡与 AI 气泡渲染管线不同，缓存 key 加角色位防串缓存
        var key = chatId + '::' + idx + '::' + _hash(content) + '::' + (role === 'user' ? 'u' : 'a');
        var hit = _cache.get(key);
        if (hit !== undefined) { _cache.delete(key); _cache.set(key, hit); return hit; }
        var html;
        try {
            if (role === 'user' && App._renderUserInlineMd) {
                // 用户气泡：与实时路径（chatbox-04 setMsgContent → _renderUserInlineMd）同口径的
                // 行内轻渲染（ZFMD.inline，内部已转义防 XSS），不再走块级 renderMarkdown——
                // 块级管线会把用户提问渲染成 <p>/<table>/<h*> 等块级标签，与实时气泡样式漂移。
                html = App._renderUserInlineMd(String(content || ''));
            } else {
                html = App.renderMarkdown ? App.renderMarkdown(content) : App._escapeHtml(String(content || ''));
            }
        }
        catch (e) { html = App._escapeHtml(String(content || '')); }
        _cache.set(key, html);
        if (_cache.size > _CACHE_MAX) _cache.delete(_cache.keys().next().value);
        return html;
    }

    // 【气泡 HTML 拼接】与原恢复路径的类名/跳过规则同口径
    function _bubbleHtml(m, chatId, idx) {
        var content = String(m.content == null ? '' : m.content);
        var whoCls = (m.role === 'user' ? 'user' : (m.role === 'error' ? 'error' : 'ai'));
        var cls = 'msg ' + whoCls + (m.type === 'final' ? ' ai-final' : '');
        if (m.role === 'assistant' && content.indexOf('\u2705 \u4efb\u52a1\u5b8c\u6210') === 0) cls += ' task-result-success';
        if (m.role === 'assistant' && (content.indexOf('\u274c \u4efb\u52a1\u5931\u8d25') === 0 || content.indexOf('\u274C \u4efb\u52a1\u5931\u8d25') === 0)) cls += ' task-result-fail';
        var inner = _cachedMdHtml(chatId, idx, content, m.role);
        return '<div class="' + cls + '">' + inner + '</div>';
    }

    // 【可渲染判定】与原路径 skip 规则同口径
    function _isTaskMeta(m) { return m && m.role === 'assistant' && String(m.content || '').indexOf('\u23F1__TASKMETA__') === 0; }
    function _isTaskSummary(m) {
        if (!m || m.role !== 'assistant') return false;
        var c = String(m.content || '');
        return c.indexOf('\u2705 \u4efb\u52a1\u5b8c\u6210') === 0 || c.indexOf('\u274c \u4efb\u52a1\u5931\u8d25') === 0 || c.indexOf('\u274C \u4efb\u52a1\u5931\u8d25') === 0;
    }
    function _isSelfCheck(m) { return m && m.role === 'assistant' && String(m.content || '').indexOf('[\u81EA\u9A8C\u6536]') === 0; }
// 【v7.6 协议头隐形化】协作派单协议包消息：恢复/懒加载时只出轻量摘要，不渲染大坨本体
function _isCollabBoot(m) { return m && m.role === 'user' && String(m.content || '').indexOf('\u3010\u534f\u4f5c\u534f\u8bae\u00b7') === 0; }
    function _renderable(m, opts) {
        opts = opts || {};
        if (!m) return false;
        if (m.type === 'typing' || m.type === 'tool_call' || m.type === 'tool') return false;
        if (m.role === 'tool_call' || m.role === 'tool') return false;
        // 【preFilter】调用方全过滤（如 app.js 欢迎语）：不渲染且不进 history
        if (typeof opts.preFilter === 'function') { try { if (opts.preFilter(m) === false) return false; } catch (e) {} }
        if (_isTaskMeta(m)) return false; // meta 由 _restoreTaskMetaRow 重绘（history 仍要推）
        // 【hideTaskSummary】chatbox-06 口径：✅/❌ 任务总结不渲染本体，history 保留
        if (opts.hideTaskSummary && _isTaskSummary(m)) return false;
        if (_isSelfCheck(m)) return false; // 自验收已并入上一条（原 app.js 行为）
        return true;
    }

    function _historyPushable(m) {
        return m && (m.role === 'user' || m.role === 'assistant' || m.role === 'system');
    }

    // 【构建"显示更早的全部"按钮】compress-selector 类防 trimMsgDom 误摘（chatbox-06 L566 既有跳过分支）
    function _buildLoadBtn(body, remaining) {
        var btn = document.createElement('button');
        btn.className = 'lazy-load-earlier compress-selector';
        btn.textContent = '\u2b06\ufe0f \u663e\u793a\u66f4\u65e9\u7684\u5168\u90e8 ' + remaining + ' \u6761';
        btn.style.cssText = 'display:block;margin:8px auto;padding:4px 14px;font-size:12px;border-radius:12px;' +
            'background:rgba(128,128,128,.15);color:inherit;border:1px solid rgba(128,128,128,.3);cursor:pointer;opacity:.8;';
        btn.addEventListener('click', function () { App.expandAllHistory(body); });
        return btn;
    }

    function _countRenderable(msgs, opts) {
        var n = 0;
        for (var i = 0; i < msgs.length; i++) if (_renderable(msgs[i], opts)) n++;
        return n;
    }

    // 【惰性状态】记录本 body 未渲染的头部区间
    function _state(body) {
        if (!body._lazyHist) body._lazyHist = { chatId: '', start: 0, msgs: null, btn: null };
        return body._lazyHist;
    }

    function _removeBtn(body) {
        var st = _state(body);
        if (st.btn && st.btn.parentNode) st.btn.parentNode.removeChild(st.btn);
        st.btn = null;
    }

    function _updateBtn(body) {
        var st = _state(body);
        if (!st.msgs) return;
        if (st.busy) return; // 展开全部进行中：按钮由 expandAllHistory 接管，不重置文案/状态
        // 【v2.0 bug修复】原读 st.start（恒为 0，renderChatTail 只写不更新）→ 长对话按钮刚挂即被
        // _removeBtn 摘掉，上翻按钮从未出现过。真实"未渲染头部个数"存在 st.head。
        var remain = st.head; // renderable 中 [0, head) 未渲染
        if (remain <= 0) { _removeBtn(body); return; }
        if (!st.btn) {
            st.btn = _buildLoadBtn(body, remain);
            body.insertBefore(st.btn, body.firstChild);
        } else {
            st.btn.textContent = '\u2b06\ufe0f \u663e\u793a\u66f4\u65e9\u7684\u5168\u90e8 ' + remain + ' \u6761';
            st.btn.disabled = false;
            st.btn.style.opacity = '.8';
        }
    }

    // ============ 核心入口 1：renderChatTail —— 替代全量恢复渲染 ============
    // 用法：App.renderChatTail(box, chat, msgs, opts)
    // opts: { preFilter(m), hideTaskSummary:bool, mergeSelfCheck:bool, onBubble(m, div),
    //         onDone:fn, noHistory:bool(克隆路径防双写), source:'tag'(探测日志标识) }
    // 内部完成：chat.history 全量回填（数据层不缺，noHistory=true 时跳过）+ 尾部 TAIL 条批量渲染 + 头部按钮。
    // 【复制按钮补挂·2026-11-14】懒渲染路径此前用 innerHTML 直拼气泡，AI 答案没有复制按钮；
    // 与 setMsgContent（实时路径）同款：给 .msg.ai / .msg.ai-final 挂右上角复制按钮。
    // 【2026-11-14 作用域修复】原声明在 renderChatTail 函数体内，loadEarlierMessages 不可见
    // （补载路径调用会抛 ReferenceError），提升至 IIFE 顶层供两处共享。
    function _attachAiCopyBtn(div) {
        if (!div || div._copyBtnAttached) return;
        if (!div.classList.contains('ai') && !div.classList.contains('ai-final')) return;
        div._copyBtnAttached = true;
        var aiCopyBtn = document.createElement('button');
        aiCopyBtn.className = 'msg-copy-btn msg-ai-copy-btn';
        aiCopyBtn.title = '复制答案';
        aiCopyBtn.setAttribute('aria-label', '复制答案');
        aiCopyBtn.innerHTML = '\ud83d\udccb';
        aiCopyBtn.addEventListener('click', function(e) {
            e.stopPropagation();
            var copyText = div.dataset.originalText || div.textContent || '';
            var copied = function() {
                aiCopyBtn.innerHTML = '\u2713';
                aiCopyBtn.classList.add('copied');
                setTimeout(function() { aiCopyBtn.innerHTML = '\ud83d\udccb'; aiCopyBtn.classList.remove('copied'); }, 1500);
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
    }

    // 【用户气泡复制按钮补挂·2026-11-23】懒渲染路径此前只补挂 AI 复制按钮，用户提问气泡没有任何
    // 操作按钮。此处按"现有 helper 能力范围"补挂：仅纯文本复制按钮（与上方 _attachAiCopyBtn 同款
    // 模式）。【能力范围注明】实时路径（chatbox-04 setMsgContent）用户气泡另有带图复制/编辑(✏️)/
    // 导航/查看回答等按钮——本文件不新造编辑/删除逻辑，懒渲染只补纯文本复制这一档。
    function _attachUserCopyBtn(div) {
        if (!div || div._userCopyBtnAttached) return;
        if (!div.classList.contains('user')) return;
        div._userCopyBtnAttached = true;
        var userCopyBtn = document.createElement('button');
        userCopyBtn.className = 'msg-copy-btn msg-user-copy-btn';
        userCopyBtn.title = '复制消息';
        userCopyBtn.setAttribute('aria-label', '复制消息');
        userCopyBtn.innerHTML = '\ud83d\udccb';
        userCopyBtn.addEventListener('click', function(e) {
            e.stopPropagation();
            var copyText = div.dataset.originalText || div.textContent || '';
            var copied = function() {
                userCopyBtn.innerHTML = '\u2713';
                userCopyBtn.classList.add('copied');
                setTimeout(function() { userCopyBtn.innerHTML = '\ud83d\udccb'; userCopyBtn.classList.remove('copied'); }, 1500);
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
        div.appendChild(userCopyBtn);
    }

    App.renderChatTail = function (box, chat, msgs, opts) {
        opts = opts || {};
        var body = box.querySelector('.chatbox-body');
        if (!body) return;
        var chatId = chat.id || box.id || '';

        // 0) 若该 body 已有惰性状态（重复恢复同一 body），先清掉旧按钮防残留
        _removeBtn(body);

        // 1) chat.history 全量回填（数据层零缺，AI 上下文/搜索不受影响）
        if (!opts.noHistory && chat && chat.history) {
            for (var hi = 0; hi < msgs.length; hi++) {
                var hm = msgs[hi];
                if (opts.preFilter && typeof opts.preFilter === 'function') {
                    try { if (opts.preFilter(hm) === false) continue; } catch (ePf) {}
                }
                if (_historyPushable(hm)) chat.history.push({ role: hm.role, content: hm.content });
            }
        }

        // 2) 过滤出可渲染序列
        var renderable = [];
        for (var i = 0; i < msgs.length; i++) if (_renderable(msgs[i], opts)) renderable.push({ m: msgs[i], idx: i });
        var total = renderable.length;

        // 3) 全量渲染 或 尾部 TAIL 条
        var fromIdx = total > FULL ? total - TAIL : 0;
        var htmlParts = [];
        for (var r = fromIdx; r < total; r++) htmlParts.push(_bubbleHtml(renderable[r].m, chatId, renderable[r].idx));
        // 【插入起点基线】插入前记录既有 .msg 个数：beforeend 恒把新节点追加在尾部，
        // 用"插入前基线"而非"总数-条数"反推，免疫 body 非空（重复恢复/残留节点）时的错位。
        var _baseMsgCnt = body.querySelectorAll('.msg').length;
        // 批量一次插入（突破师杠杆A：替代逐条解析+逐条 DOM 插入）
        body.insertAdjacentHTML('beforeend', htmlParts.join(''));
        // 恢复/补载插入后：给本次插入的 AI 气泡挂复制按钮 + 写回 originalText（供复制纯文本）
        // 【2026-11-23】用户气泡同批补挂纯文本复制按钮（_attachUserCopyBtn，能力范围注明见其定义）
        (function _attachCopyBtnsToInserted() {
            var _ins = body.querySelectorAll('.msg');
            var _cnt = renderable.length;
            var _start = _baseMsgCnt;
            for (var _k = 0; _k < _cnt; _k++) {
                var _d = _ins[_start + _k];
                if (!_d) continue;
                var _mm = renderable[_k].m;
                try { if (!_d.dataset.originalText) _d.dataset.originalText = String(_mm.content || ''); } catch (eT) {}
                _attachAiCopyBtn(_d);
                _attachUserCopyBtn(_d);
            }
        })();

        // 【mergeSelfCheck】app.js 口径：[自验收] 并入上一条 ai-final 气泡（插入后处理，需 DOM 就位）
        if (opts.mergeSelfCheck) {
            var _nodes = body.querySelectorAll('.msg');
            for (var _i = 0; _i < msgs.length; _i++) {
                var _m = msgs[_i];
                if (!_isSelfCheck(_m)) continue;
                // 找 renderable 序列中该自验收前的最后一条 ai-final 对应 DOM
                var _target = null;
                for (var _j = _nodes.length - 1; _j >= 0; _j--) { if (_nodes[_j].classList.contains('ai-final')) { _target = _nodes[_j]; break; } }
                if (_target) {
                    var _scDiv = document.createElement('div');
                    _scDiv.className = 'self-check-inline md-body';
                    try { _scDiv.innerHTML = App.renderMarkdown ? App.renderMarkdown(String(_m.content || '')) : App._escapeHtml(String(_m.content || '')); }
                    catch (_eSc) { _scDiv.textContent = String(_m.content || ''); }
                    _target.appendChild(_scDiv);
                }
            }
        }
        // 【onBubble】调用方逐气泡增强（如 chatbox-06 用户图片缩略图）
        if (typeof opts.onBubble === 'function') {
            var _bn = body.querySelectorAll('.msg');
            for (var _b = 0; _b < renderable.length && _b < _bn.length; _b++) {
                try { opts.onBubble(renderable[_b].m, _bn[_bn.length - renderable.length + _b]); } catch (eB) {}
            }
        }
        // 4) 头部未渲完 → 挂按钮（记录 opts 供补载沿用同口径）
        if (fromIdx > 0) {
            var st = _state(body);
            st.chatId = chatId;
            st.msgs = msgs;
            st.start = 0;
            st.renderable = renderable;
            st.head = fromIdx; // renderable 中尚未渲染的头部个数
            st.opts = opts;    // 补载沿用同口径（hideTaskSummary/onBubble/preFilter 等）
            _updateBtn(body);
        }

        // 5) 收尾回调（标题/任务行/滚动由调用方或 onDone 处理）
        /* 【2026-11-22 Violation修复】插入尾部消息后立刻读 scrollHeight 会强制整页回流：
           启动恢复路径实测 55~69ms，触发 Chrome "[Violation] Forced reflow while executing
           JavaScript" 控制台警告。双 rAF 推迟一帧——首帧渲染管线自然完成布局后，二帧读取
           时布局缓存已干净，零强制回流。
           【CV 强制布局守卫 2026-11】改走 zfScrollBottom：窗口若已被屏外剔除（content-visibility:hidden），
           滚底是对隐藏子树的强排（刷 Chrome "Rendering was performed…" 警告）→ 记账延后到回屏补滚 */
        requestAnimationFrame(function () {
            requestAnimationFrame(function () {
                if (window.zfScrollBottom) window.zfScrollBottom(body); else body.scrollTop = body.scrollHeight;
            });
        });
        if (opts.onDone) try { opts.onDone(); } catch (e) {}
    };

    // ============ 核心入口 2：loadEarlierMessages —— 上翻页补载 ============
    App.loadEarlierMessages = function (body) {
        if (!body) return;
        var st = _state(body);
        if (!st.renderable || st.head <= 0) { _removeBtn(body); return; }
        var end = Math.max(0, st.head - BATCH);
        var opts = st.opts || {};
        var htmlParts = [];
        for (var r = end; r < st.head; r++) htmlParts.push(_bubbleHtml(st.renderable[r].m, st.chatId, st.renderable[r].idx));
        // 高度差补偿：加载的头部在上方，保滚动位置稳定
        var prevH = body.scrollHeight;
        var prevTop = body.scrollTop;
        if (st.btn && st.btn.parentNode) {
            var btnParent = st.btn.parentNode;
            var tmp = document.createComment('lazy-anchor');
            btnParent.replaceChild(tmp, st.btn);
            body.insertAdjacentHTML('afterbegin', htmlParts.join(''));
            btnParent.replaceChild(st.btn, tmp);
        } else {
            body.insertAdjacentHTML('afterbegin', htmlParts.join(''));
        }
        var newH = body.scrollHeight;
        body.scrollTop = prevTop + (newH - prevH);
        // 【复制按钮补挂·2026-11-14】补载批次同口径（与 renderChatTail 一致）
        // 【2026-11-23】补载是 afterbegin 头插：新节点恒为文档序最前的 _cnt2 个 .msg，
        // 用户气泡同批补挂纯文本复制按钮（能力范围注明见 _attachUserCopyBtn 定义）
        (function _attachCopyBtnsToPrepended() {
            var _en2 = body.querySelectorAll('.msg');
            var _cnt2 = st.head - end;
            for (var _k2 = 0; _k2 < _cnt2 && _k2 < _en2.length; _k2++) {
                var _d2 = _en2[_k2];
                var _mm2 = st.renderable[end + _k2].m;
                try { if (!_d2.dataset.originalText) _d2.dataset.originalText = String(_mm2.content || ''); } catch (eT2) {}
                _attachAiCopyBtn(_d2);
                _attachUserCopyBtn(_d2);
            }
        })();
        // 【onBubble】补载批次同样逐气泡增强
        if (typeof opts.onBubble === 'function') {
            var _en = body.querySelectorAll('.msg');
            for (var _b = 0; _b < (st.head - end) && _b < _en.length; _b++) {
                try { opts.onBubble(st.renderable[end + _b].m, _en[_b]); } catch (eB) {}
            }
        }
        st.head = end;
        _updateBtn(body);
        if (end <= 0) {
            st.btn && (st.btn.textContent = '\u2713 \u5df2\u5230\u6700\u65e9\u6d88\u606f', st.btn.disabled = true, st.btn.style.opacity = '.45');
            setTimeout(function () { _removeBtn(body); }, 2500);
        }
        st._via = '';
        try { if (typeof App._refreshUserMsgBtns === 'function') App._refreshUserMsgBtns(body); } catch (e) {}
    };

    // ============ v2.1 展开态自动降级 —— "新对话实时顶掉老对话"闭环 ============
    // 【为什么】v2.0 的一键展开 = _histExpanded=true 永久停裁（历史越滚越多→卡顿回归）。
    // 【怎么做】展开后挂倒计时定时器；90s 无新消息即 collapseExpandedHistory 收回到 TAIL 窗口；
    // App.addMsg 每条新消息调 bumpExpandedTimer 重置倒计时（正在聊保持展开，停下自动收回）。
    // 数据层零动：chat.history 从未被裁，收回只是摘 DOM，用户再点上翻分批重渲（有 LRU 缓存秒回）。
    function _armTimer(body, ms) {
        var st = _state(body);
        if (st._collapseTimer) { clearTimeout(st._collapseTimer); st._collapseTimer = null; }
        st._collapseTimer = setTimeout(function () {
            st._collapseTimer = null;
            // 到点复核：仍处展开态才收（期间可能已被 reset/手动复位）
            if (body._histExpanded) App.collapseExpandedHistory(body);
        }, ms || COLLAPSE_IDLE_MS);
    }
    // 新消息进来重置倒计时（chatbox-06 addMsg 裁剪路径调用；展开态才有效）
    App.bumpExpandedTimer = function (body) {
        if (!body || !body._histExpanded) return;
        _armTimer(body);
    };
    // 收回展开态：摘掉超出的头部气泡 DOM（保留最后 TAIL 条 + 按钮钩子），复位 _histExpanded
    App.collapseExpandedHistory = function (body) {
        if (!body) return 0;
        var st = _state(body);
        if (st._collapseTimer) { clearTimeout(st._collapseTimer); st._collapseTimer = null; }
        if (!st.renderable || !st.msgs) return 0; // 无惰性状态（短对话全量渲染）不适用
        var els = body.querySelectorAll('.msg');
        var totalRenderable = st.renderable.length;
        var keep = Math.min(TAIL, totalRenderable);
        var removeN = els.length - keep;
        if (removeN <= 0) { body._histExpanded = false; _updateBtn(body); return 0; }
        // 记录收起前沿感知：如果用户正盯着底部（几乎滚到底），收头部无需滚动补偿；否则保底部锚
        var nearBottom = (body.scrollHeight - body.scrollTop - body.clientHeight) < 60;
        var prevTop = body.scrollTop;
        var prevH = body.scrollHeight;
        for (var i = 0; i < removeN; i++) {
            var el = els[i];
            if (el && el.parentNode) el.parentNode.removeChild(el);
        }
        st.head = totalRenderable - keep; // 头部未渲染个数复位
        body._histExpanded = false;
        if (!nearBottom) {
            var newH = body.scrollHeight;
            body.scrollTop = Math.max(0, prevTop - (prevH - newH));
        }
        _updateBtn(body); // 重新挂"显示更早的全部 N 条"按钮
        return removeN;
    };
    // 展开历史区挂 content-visibility 懒渲染：屏外气泡跳过 layout/paint（v2.1 治展开态滚动卡）
    function _markExpandedCv(body) {
        if (!body) return;
        body.classList.add('zf-hist-expanded');
        // 只给头部已渲染但屏外的气泡挂 cv（尾屏气泡保留即时布局，防滚底跳动）
        var els = body.querySelectorAll('.msg');
        var cvFrom = Math.max(0, els.length - TAIL);
        for (var i = 0; i < cvFrom; i++) {
            if (!els[i].style.contentVisibility) els[i].style.contentVisibility = 'auto';
            if (!els[i].style.containIntrinsicSize) els[i].style.containIntrinsicSize = 'auto 120px';
        }
    }

    // ============ 核心入口 2b：expandAllHistory —— 点击一次看到上面全部内容（v2.0） ============
    // 用户拍板口径："点击向上可以看到上面全部内容"。分批调 loadEarlierMessages（每批自带
    // 高度差补偿 + 复制按钮补挂），批间 setTimeout(0) 让出主线程防长任务卡帧。
    // 展开即打 body._histExpanded=true：实时裁剪 v4 / trimMsgDom 见标记跳过，
    // 保证已展开的全部历史不被新消息触发的自动裁剪裁掉（刷新/关开窗口自然复位）。
    App.expandAllHistory = function (body) {
        if (!body) return;
        var st = _state(body);
        if (!st.renderable || st.head <= 0 || st.busy) return;
        st.busy = true;
        body._histExpanded = true;
        if (st.btn) {
            st.btn.disabled = true;
            st.btn.style.opacity = '.55';
        }
        (function drain() {
            var st2 = _state(body);
            if (!st2.renderable || st2.head <= 0) {
                st2.busy = false;
                // 【v2.1】展开完成：①给屏外历史挂 content-visibility 懒渲染 ②武装 90s 自动降级倒计时
                try { _markExpandedCv(body); } catch (eCv) {}
                _armTimer(body);
                return;
            } // 最后一批内已置灰"✓ 已到最早消息"并定时移除
            if (st2.btn) st2.btn.textContent = '\u23f3 \u6b63\u5728\u52a0\u8f7d\u5168\u90e8\u5386\u53f2\u2026\u5269\u4f59 ' + st2.head + ' \u6761';
            App.loadEarlierMessages(body);
            setTimeout(drain, 0);
        })();
    };

    // ============ 核心入口 3：ensureMsgVisible —— 导航/定位兜底 ============
    // 目标消息在未渲染区间时自动补载到可见，返回已渲染的 DOM 节点（或 null 找不到）
    App.ensureMsgVisible = function (body, matchFn) {
        if (!body || typeof matchFn !== 'function') return null;
        var els = body.querySelectorAll('.msg');
        for (var i = 0; i < els.length; i++) { try { if (matchFn(els[i])) return els[i]; } catch (e) {} }
        // 未渲染区间逐步补载查找
        var guard = 0;
        while (_state(body).head > 0 && guard++ < 100) {
            var before = _state(body).head;
            _state(body)._via = 'ensure\u00b7\u7591\u8def\u5f84\u9057\u6f0f';
            App.loadEarlierMessages(body);
            if (_state(body).head === before) break; // 防死循环
            els = body.querySelectorAll('.msg');
            for (var j = 0; j < els.length; j++) { try { if (matchFn(els[j])) return els[j]; } catch (e2) {} }
        }
        return null;
    };

    // ============ 导出补载（反驳师①：chatbox-08 走 DOM 导出，导出前必须补全） ============
    App.loadAllBeforeExport = function (body, done) {
        if (!body) { done && done(); return; }
        var st = _state(body);
        if (!st.head || st.head <= 0) { done && done(); return; }
        (function drain() {
            if (_state(body).head > 0) { App.loadEarlierMessages(body); setTimeout(drain, 0); }
            else done && done();
        })();
    };

    // ============ 状态复位（对话真正切换/清空 body 时调用，防串扰） ============
    App.resetLazyHistory = function (body) {
        if (!body) return;
        var st = body._lazyHist;
        if (st && st._collapseTimer) { clearTimeout(st._collapseTimer); st._collapseTimer = null; } // 【v2.1】清降级倒计时
        if (body.classList) body.classList.remove('zf-hist-expanded'); // 【v2.1】摘展开标记
        delete body._lazyHist;
    };
})();
;
