/* ============================================================
 * ZF Color Slider Select —— 拖拽低调彩色滑块下拉组件（B线·alpha）
 * ============================================================
 * 目标：把系统中「档位型下拉框」升级为高级动画滑块控件，
 *      视觉低调、拖拽顺滑、带彩色渐变轨道与弹性动效。
 *
 * 设计原则（零侵入）：
 *  1) 不改任何既有业务代码：组件扫描指定选择器的原生 <select>，
 *     将其 display:none 藏起但保留在 DOM——外部代码对 select 的
 *     读写（value/innerHTML/display）、change 监听、表单提交全部照旧。
 *  2) 双向同步：
 *     - 滑块拖动/点击 → 写回 select.value + 派发 change 事件
 *       （业务侧监听器照常收到，行为与用户手动改下拉完全一致）
 *     - 业务侧重渲染 options/display → MutationObserver 感知 → 自动重建滑块
 *  3) 优雅降级：无 options（空/隐藏态）时滑块自动隐藏；
 *     prefers-reduced-motion 时关闭装饰动画；组件可随时 destroy() 还原。
 *  4) 调色低调：轨道用极低饱和的渐变彩带，未拖拽时近乎单色，
 *     hover/active 时彩度渐起；强调色跟随 CSS 变量 --s-accent（可覆盖）。
 *
 * API：
 *   ZFColorSlider.mount(elOrSelector, opts)  → 挂载（幂等，重复挂载自动跳过）
 *   ZFColorSlider.destroy(elOrSelector)      → 卸载还原原生 select
 *   ZFColorSlider.refreshAll()               → 重扫 DOM 挂载新出现的候选 select
 * 自动接管（v1.1 A/B线联动）：带 data-zf-tier 标记（A线 select-fancy 打的档位标记）
 *   的 select 会被 refreshAll 定时扫描自动接管为滑块；tier 不在 2~5 时不接管
 *   （如 #health-interval tier=7 的 range 例外保护），业务显式 mount 无标记不受限。
 * opts: { accent:'#hex', height:'px', autoWidth:true }
 * ============================================================ */
(function () {
    'use strict';
    if (window.ZFColorSlider) return; // 防重复加载

    var UID = 0;
    var INST = new Map(); // select元素 → 实例

    /* ---------------- 样式注入（一次性） ---------------- */
    var STYLE_ID = 'zf-color-slider-style';
    function injectStyle() {
        if (document.getElementById(STYLE_ID)) return;
        var st = document.createElement('style');
        st.id = STYLE_ID;
        st.textContent =
        /* ===== 容器 ===== */
        '.zfcs-wrap{display:inline-flex;align-items:center;position:relative;' +
            'min-width:150px;max-width:260px;height:30px;padding:0 6px;' +
            'border-radius:15px;cursor:pointer;user-select:none;' +
            'background:rgba(128,128,128,.10);' +
            'border:1px solid rgba(128,128,128,.22);' +
            'transition:background .35s ease,border-color .35s ease,box-shadow .35s ease;}' +
        '.zfcs-wrap:hover{background:rgba(128,128,128,.16);border-color:rgba(128,128,128,.35);}' +
        '.zfcs-wrap.zfcs-dragging{border-color:var(--zfcs-accent,#4f8cff);' +
            'box-shadow:0 0 0 1px var(--zfcs-accent,#4f8cff);}' +
        /* ===== 彩色轨道（低调渐变彩带，拖拽时彩度升起） ===== */
        '.zfcs-track{position:relative;flex:1;height:6px;border-radius:3px;overflow:visible;' +
            'background:linear-gradient(90deg,#4f8cff33,#9b6cff2e,#31c8a02b,#e8a23c26);' +
            'transition:filter .4s ease;}' +
        '.zfcs-wrap:hover .zfcs-track,.zfcs-wrap.zfcs-dragging .zfcs-track{filter:saturate(1.6) brightness(1.12);}' +
        /* 填充条：宽度随选中索引推移 */
        '.zfcs-fill{position:absolute;left:0;top:0;bottom:0;width:0;border-radius:3px;' +
            'background:linear-gradient(90deg,var(--zfcs-accent,#4f8cff),#9b6cffcc);' +
            'opacity:.45;transition:width .38s cubic-bezier(.22,1.2,.36,1);}' +
        '.zfcs-wrap.zfcs-dragging .zfcs-fill{opacity:.7;transition:none;}' +
        /* ===== 滑块头（弹性果冻动效） ===== */
        '.zfcs-thumb{position:absolute;top:50%;left:0;width:16px;height:16px;margin:-8px 0 0 -8px;' +
            'border-radius:50%;background:#fff;' +
            'box-shadow:0 1px 4px rgba(0,0,0,.45),0 0 0 1px rgba(128,128,128,.25);' +
            'transition:left .38s cubic-bezier(.22,1.2,.36,1),transform .18s ease,box-shadow .25s ease;' +
            'z-index:2;}' +
        '.zfcs-wrap.zfcs-dragging .zfcs-thumb{transition:none;transform:scale(1.25);' +
            'box-shadow:0 2px 10px rgba(0,0,0,.5),0 0 0 4px var(--zfcs-accent,#4f8cff);}' +
        '.zfcs-wrap:not(.zfcs-dragging):hover .zfcs-thumb{transform:scale(1.12);}' +
        /* ===== 档位文本（左右淡入淡出切换） ===== */
        '.zfcs-label{margin-left:8px;font-size:12px;line-height:1;white-space:nowrap;' +
            'color:var(--text,#ddd);min-width:34px;text-align:left;' +
            'transition:color .3s ease;}' +
        '.zfcs-label.zfcs-flip{animation:zfcsFlip .34s cubic-bezier(.22,1.2,.36,1);}' +
        '@keyframes zfcsFlip{' +
            '0%{opacity:0;transform:translateX(6px);}' +
            '100%{opacity:1;transform:translateX(0);}}' +
        /* ===== popIn 出场动画 ===== */
        '.zfcs-wrap.zfcs-enter{animation:zfcsPopIn .42s cubic-bezier(.22,1.35,.36,1) both;}' +
        '@keyframes zfcsPopIn{0%{opacity:0;transform:scale(.82) translateY(4px);}' +
            '100%{opacity:1;transform:scale(1) translateY(0);}}' +
        /* ===== 呼吸微光（可选装饰，默认关） ===== */
        '.zfcs-wrap.zfcs-glow::after{content:"";position:absolute;inset:-1px;border-radius:inherit;' +
            'box-shadow:0 0 10px 1px var(--zfcs-accent,#4f8cff);opacity:0;pointer-events:none;' +
            'animation:zfcsGlow 3.2s ease-in-out infinite;}' +
        '@keyframes zfcsGlow{0%,100%{opacity:0;}50%{opacity:.28;}}' +
        /* ===== 档位刻度点 ===== */
        '.zfcs-dots{position:absolute;left:0;right:0;top:50%;height:0;z-index:1;}' +
        '.zfcs-dot{position:absolute;top:-2px;width:4px;height:4px;margin-left:-2px;border-radius:50%;' +
            'background:rgba(255,255,255,.28);transition:transform .3s ease,background .3s ease;}' +
        '.zfcs-dot.zfcs-on{background:var(--zfcs-accent,#4f8cff);transform:scale(1.5);}' +
        /* ===== 无障碍/降级 ===== */
        '@media (prefers-reduced-motion:reduce){' +
            '.zfcs-wrap,.zfcs-thumb,.zfcs-fill,.zfcs-label{transition:none!important;animation:none!important;}}' +
        '.zfcs-wrap:focus-visible{outline:2px solid var(--zfcs-accent,#4f8cff);outline-offset:2px;}';
        document.head.appendChild(st);
    }

    /* ---------------- 工具 ---------------- */
    function esc(s) {
        return String(s == null ? '' : s)
            .replace(/[&<>"']/g, function (c) {
                return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
            });
    }
    function optsOf(select) {
        return Array.prototype.filter.call(select.options, function (o) {
            return o.value !== '';
        });
    }

    /* ---------------- 实例 ---------------- */
    function Instance(select, opts) {
        var self = this;
        this.sel = select;
        this.opts = opts || {};
        this.dead = false;

        var accent = this.opts.accent || '';
        var host = document.createElement('div');
        host.className = 'zfcs-wrap zfcs-enter';
        host.setAttribute('role', 'slider');
        host.setAttribute('tabindex', '0');
        host.setAttribute('aria-label', select.title || '滑块选择器');
        if (accent) host.style.setProperty('--zfcs-accent', accent);
        host.innerHTML =
            '<div class="zfcs-track"><div class="zfcs-fill"></div>' +
            '<div class="zfcs-dots"></div><div class="zfcs-thumb"></div></div>' +
            '<span class="zfcs-label"></span>';
        this.host = host;
        this.track = host.querySelector('.zfcs-track');
        this.fill = host.querySelector('.zfcs-fill');
        this.thumb = host.querySelector('.zfcs-thumb');
        this.dots = host.querySelector('.zfcs-dots');
        this.label = host.querySelector('.zfcs-label');

        // 藏原生 select（保留在 DOM，行为层零破坏）
        select.style.display = 'none';
        select.setAttribute('data-zfcs', '1');
        // 【A/B线联动】标记供 A线 select-fancy 未来识别（现行A线无读取方）；
        // 视觉无双重动画的实际保障：本列原生 select 已 display:none，A线动画对不可见元素无视觉效果
        select.setAttribute('data-zf-anim', 'off');
        if (select.parentNode) select.parentNode.insertBefore(host, select.nextSibling);

        injectStyle();
        this.rebuild();
        this.bind();
        this.observe();

        // 出场动画类自动摘除
        setTimeout(function () { host.classList.remove('zfcs-enter'); }, 500);
    }

    Instance.prototype.rebuild = function () {
        if (this.dead) return;
        var sel = this.sel;
        // 【重复显示自愈 2026-12-07】接管期间业务侧误把原生 select display 出来时，
        // 强制收回隐藏（首次挂载必然经过 mount 隐藏，此处只纠偏、不影响隐藏语义）。
        // 依赖：MutationObserver 监听 style 属性 → renderReSelect 写 display 后自动触发本函数。
        if (sel.style.display !== 'none') sel.style.display = 'none';
        var list = optsOf(sel);
        // 空档位/原生被业务隐藏 → 滑块整体隐藏（与 renderReSelect 的 _hideReInput 对齐）
        var hiddenByBiz = sel.style.display === 'none' && !sel.hasAttribute('data-zfcs');
        if (!list.length || hiddenByBiz) {
            this.host.style.display = 'none';
            this.list = [];
            return;
        }
        this.host.style.display = '';
        this.list = list;
        var n = list.length;

        // 刻度点
        var dotsHtml = '';
        for (var i = 0; i < n; i++) dotsHtml += '<span class="zfcs-dot"></span>';
        this.dots.innerHTML = dotsHtml; /* 【innerHTML豁免】fix4评审 2026-12-05：dotsHtml 为纯静态 '<span class=zfcs-dot></span>' 按档位数循环拼接，零动态数据 */
        this.dotEls = this.dots.querySelectorAll('.zfcs-dot');

        // 布局：按索引定位 thumb/fill/dots
        this.layout();
        this.sync(false);
    };

    Instance.prototype.layout = function () {
        var n = this.list.length;
        if (!n) return;
        var W = this.track.clientWidth || 120;
        var usable = Math.max(W - 12, 10);
        var i = this.curIndex();
        // thumb 中心位置：两端对齐 4~(W-4)
        var x = 4 + (n === 1 ? usable / 2 : (i / (n - 1)) * usable);
        this.thumb.style.left = x + 'px';
        this.fill.style.width = x + 'px';
        var self = this;
        Array.prototype.forEach.call(this.dotEls, function (d, di) {
            var dx = 4 + (n === 1 ? usable / 2 : (di / (n - 1)) * usable);
            d.style.left = dx + 'px';
            d.classList.toggle('zfcs-on', di === i);
        });
    };

    Instance.prototype.curIndex = function () {
        var v = this.sel.value;
        for (var i = 0; i < this.list.length; i++) {
            if (this.list[i].value === v) return i;
        }
        return 0;
    };

    /* 同步显示（动画参 anim：true=带过渡） */
    Instance.prototype.sync = function (anim, flipLabel) {
        if (this.dead || !this.list.length) return;
        var i = this.curIndex();
        var opt = this.list[i];
        if (!anim) {
            this.track.classList.add('zfcs-notrans');
            this.host.classList.add('zfcs-notrans');
        }
        this.layout();
        var txt = (opt && (opt.label || opt.textContent || opt.value)) || '';
        if (this._lastTxt !== txt) {
            this.label.textContent = txt;
            if (flipLabel !== false) {
                this.label.classList.remove('zfcs-flip');
                void this.label.offsetWidth; // 重置动画
                this.label.classList.add('zfcs-flip');
            }
            this._lastTxt = txt;
        }
        this.host.setAttribute('aria-valuetext', txt);
        this.host.setAttribute('aria-valuenow', String(i + 1));
        this.host.setAttribute('aria-valuemax', String(this.list.length));
        if (!anim) {
            // 强制回流后恢复过渡
            void this.host.offsetWidth;
            var self = this;
            requestAnimationFrame(function () {
                self.track.classList.remove('zfcs-notrans');
                self.host.classList.remove('zfcs-notrans');
            });
        }
    };

    /* 由像素坐标反推档位索引 */
    Instance.prototype.indexAt = function (clientX) {
        var r = this.track.getBoundingClientRect();
        var usable = Math.max(r.width - 12, 10);
        var t = (clientX - r.left - 6) / usable;
        t = Math.min(1, Math.max(0, t));
        var n = this.list.length;
        return Math.round(t * (n - 1));
    };

    /* 提交索引 → 写回 select 并派发 change */
    Instance.prototype.commit = function (i, silent) {
        if (!this.list[i]) return;
        var opt = this.list[i];
        if (this.sel.value !== opt.value) {
            this.sel.value = opt.value;
            if (!silent) {
                try { this.sel.dispatchEvent(new Event('change', { bubbles: true })); } catch (e) {}
            }
        }
        this.sync(true);
    };

    /* ---------------- 交互绑定 ---------------- */
    Instance.prototype.bind = function () {
        var self = this;

        function pos(e) {
            return (e.touches && e.touches.length) ? e.touches[0].clientX : e.clientX;
        }
        function startDrag(e) {
            if (self.dead || !self.list.length) return;
            e.preventDefault();
            self.host.classList.add('zfcs-dragging');
            self.commit(self.indexAt(pos(e)));
            function move(ev) {
                self.commit(self.indexAt(pos(ev)));
                ev.preventDefault();
            }
            function up() {
                self.host.classList.remove('zfcs-dragging');
                self.sync(true);
                document.removeEventListener('mousemove', move);
                document.removeEventListener('mouseup', up);
                document.removeEventListener('touchmove', move, { passive: false });
                document.removeEventListener('touchend', up);
            }
            document.addEventListener('mousemove', move);
            document.addEventListener('mouseup', up);
            document.addEventListener('touchmove', move, { passive: false });
            document.addEventListener('touchend', up);
        }
        this._startDrag = startDrag;
        this.host.addEventListener('mousedown', startDrag);
        this.host.addEventListener('touchstart', function (e) {
            startDrag(e);
        }, { passive: false });

        // 点击刻度点直接跳档（与拖动同路径）
        this.host.addEventListener('keydown', function (e) {
            if (self.dead || !self.list.length) return;
            var i = self.curIndex();
            if (e.key === 'ArrowRight' || e.key === 'ArrowUp') { e.preventDefault(); self.commit(Math.min(i + 1, self.list.length - 1)); }
            else if (e.key === 'ArrowLeft' || e.key === 'ArrowDown') { e.preventDefault(); self.commit(Math.max(i - 1, 0)); }
            else if (e.key === 'Home') { e.preventDefault(); self.commit(0); }
            else if (e.key === 'End') { e.preventDefault(); self.commit(self.list.length - 1); }
        });

        // 窗口尺寸变化 → 重算像素布局
        this._onResize = function () { self.layout(); };
        window.addEventListener('resize', this._onResize);
    };

    /* ---------------- 业务侧重渲染感知 ---------------- */
    Instance.prototype.observe = function () {
        var self = this;
        this.mo = new MutationObserver(function () {
            if (self.dead) return;
            // options/display 变化 → 重建（renderReSelect 每次都会 innerHTML+display）
            self.rebuild();
        });
        this.mo.observe(this.sel, { childList: true, attributes: true, attributeFilter: ['style', 'class'] });
        // 值被业务直接改写（如记忆回填）→ 无动画同步显示
        this._onChg = function () { self.sync(false, false); };
        this.sel.addEventListener('change', this._onChg);
    };

    Instance.prototype.destroy = function () {
        if (this.dead) return;
        this.dead = true;
        this.mo && this.mo.disconnect();
        this.sel.removeEventListener('change', this._onChg);
        window.removeEventListener('resize', this._onResize);
        this.host && this.host.parentNode && this.host.parentNode.removeChild(this.host);
        this.sel.style.display = '';
        this.sel.removeAttribute('data-zfcs');
        this.sel.removeAttribute('data-zf-anim');
        INST.delete(this.sel);
    };

    /* ---------------- 公共 API ---------------- */
    var API = {
        /* 【A/B线联动 v1.1】自动扫描含 A线 data-zf-tier 档位标记的 select（mount 内有 2~5 档护栏） */
        SELECTOR: 'select.zfcs-auto, select[data-zf-tier]',
        mount: function (target, opts) {
            var els = typeof target === 'string'
                ? Array.prototype.slice.call(document.querySelectorAll(target))
                : (target && target.length !== undefined && target.nodeType !== 1 ? Array.prototype.slice.call(target) : [target]);
            var n = 0;
            els.forEach(function (el) {
                if (!el || el.tagName !== 'SELECT' || INST.has(el)) return;
                /* 【A/B线联动护栏】A线 data-zf-tier 标记：仅 2~5 档接管为滑块；
                   档外（如 #health-interval tier=7 range 例外）不打扰，保留 A线描边动画；
                   无标记的显式 mount 不受限 */
                if (el.hasAttribute('data-zf-tier')) {
                    var tier = parseInt(el.getAttribute('data-zf-tier'), 10);
                    if (!(tier >= 2 && tier <= 5)) {
                        /* 打 skip 标记：定时扫描器不再反复探测此列（档位变化时 A线重打标可重来） */
                        el.setAttribute('data-zfcs-skip', '1');
                        return;
                    }
                }
                try {
                    INST.set(el, new Instance(el, opts));
                    n++;
                } catch (e) { /* 单个失败不影响其余 */ }
            });
            return n;
        },
        destroy: function (target) {
            var els = typeof target === 'string'
                ? Array.prototype.slice.call(document.querySelectorAll(target))
                : [target];
            els.forEach(function (el) {
                var inst = el && INST.get(el);
                if (inst) inst.destroy();
            });
        },
        refreshAll: function () {
            return API.mount(API.SELECTOR);
        },
        count: function () { return INST.size; },
        version: '1.0.0'
    };
    window.ZFColorSlider = API;

    /* ---------------- CSS 兜底类（sync 用） ---------------- */
    var st2 = document.createElement('style');
    st2.textContent = '.zfcs-notrans,.zfcs-notrans *{transition:none!important;animation:none!important;}';
    document.addEventListener('DOMContentLoaded', function () {
        document.head.appendChild(st2);
    });
    if (document.head) document.head.appendChild(st2);

    /* 全局点击防丢：动态生成的新候选由业务显式调用 mount，或定时扫描兜底。
       【A/B线联动 v1.1】探测条件扩展到 data-zf-tier 档位标记列
       （排除已接管 data-zfcs 与护栏跳过 data-zfcs-skip 的，防每轮空扫） */
    setInterval(function () {
        if (document.querySelector('select.zfcs-auto:not([data-zfcs]), select[data-zf-tier]:not([data-zfcs]):not([data-zfcs-skip])')) API.refreshAll();
    }, 2500);
})();
// __ZFCS_PART2__
