/* ===== 自 agent-01-project-memory.js 巨石拆分（2026-12-02，步骤4 前端巨石治理）=====
 * 本件区间：原 L1458-1702 ｜ 功能域：探讨模式双选面板：_askExploreMode/go/_multiRole/_multiRoleStart/_multiRoleSend
 * 形态：Object.assign(App,{{...}}) 追加挂载，方法名不变，与 base(agent-01-project-memory.js) 等价分体；
 * 依赖：base 的 _msgText（同页全局）与 App 方法互调，加载须在 base 之后、agent-01b-crew-actions.js 之前。
 */
Object.assign(App, {
    /* ==================== 探讨模式双选面板：策划师探讨 / 多角色探讨 ==================== */
    _askExploreMode: function (box, chat) {
        var self = this;
        var mask = document.createElement('div');
        mask.style.cssText = 'position:fixed;inset:0;z-index:100001;background:rgba(0,0,0,.55);display:flex;align-items:center;justify-content:center;';
        var dlg = document.createElement('div');
        dlg.style.cssText = 'background:var(--panel,var(--bg-card,#2a2a3c));border:1px solid rgba(171,71,188,.5);border-radius:14px;padding:18px 22px;min-width:300px;max-width:86vw;box-shadow:0 8px 32px rgba(0,0,0,.6);';
        dlg.innerHTML = '<div style="color:#e1bee7;font-size:15px;font-weight:bold;margin-bottom:12px;">选择探讨模式</div>';
        var list = document.createElement('div');
        var opts = [
            {
                name: '🧭 策划师探讨',
                desc: '先选数量（1~3），新开策划师对话多轮追问扩展问题，紫色箭头回注结论',
                go: function () {
                    self._askCount('策划师', function (n) {
                        for (var i = 0; i < n; i++) { (function (i) { setTimeout(function () { self._thinkerExpand(box, chat); }, i * 500); })(i); }
                    }, chat);
                }
            },
            {
                name: '🎭 多角色探讨',
                desc: '选一个角色分组，新开该组每个角色一个对话同时发言；橙金总箭头可来回穿梭汇总/分发，无限多轮',
                go: function () { self._multiRole(box, chat); }
            }
        ];
        opts.forEach(function (op) {
            var item = document.createElement('div');
            item.style.cssText = 'padding:10px 14px;margin:6px 0;border-radius:9px;background:rgba(171,71,188,.12);border:1px solid rgba(171,71,188,.35);color:#fff;font-size:14px;cursor:pointer;';
            item.innerHTML = '<div style="font-weight:bold;">' + String(op.name).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }) + '</div><div style="font-size:11px;opacity:.75;margin-top:3px;">' + String(op.desc).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }) + '</div>';
            item.addEventListener('mouseenter', function () { item.style.background = 'rgba(171,71,188,.28)'; });
            item.addEventListener('mouseleave', function () { item.style.background = 'rgba(171,71,188,.12)'; });
            item.addEventListener('click', function () { mask.remove(); op.go(); });
            list.appendChild(item);
        });
        dlg.appendChild(list);
        var cancel = document.createElement('div');
        cancel.style.cssText = 'text-align:center;color:#999;font-size:12px;margin-top:10px;cursor:pointer;';
        cancel.textContent = '取消';
        cancel.addEventListener('click', function () { mask.remove(); });
        dlg.appendChild(cancel);
        mask.appendChild(dlg);
        document.body.appendChild(mask);
    },

    /* ==================== 多角色探讨：选分组 → N 个角色对话 → 1:N 橙金箭头 ==================== */
    _multiRole: function(box, chat) {
        var self = this;
        /* 1. 拉取角色分组列表 */
        fetch('/api/roles?box=' + encodeURIComponent(chat.id || ''))
            .then(function (r) { return r.json(); })
            .then(function (res) {
                var groups = (res && res.groups) || [];
                var roles = (res && res.roles) || [];
                if (!groups.length) { self._stepToast('没有角色分组，请先在角色面板创建分组并加入角色', false); return; }
                var gid = function (r) { return r.group || r.group_id || ''; };
                /* 2. 弹出分组选择 */
                var mask = document.createElement('div');
                mask.style.cssText = 'position:fixed;inset:0;z-index:100001;background:rgba(0,0,0,.55);display:flex;align-items:center;justify-content:center;';
                var dlg = document.createElement('div');
                dlg.style.cssText = 'background:var(--panel,var(--bg-card,#2a2a3c));border:1px solid rgba(255,183,77,.5);border-radius:14px;padding:18px 22px;min-width:300px;max-width:86vw;box-shadow:0 8px 32px rgba(0,0,0,.6);';
                dlg.innerHTML = '<div style="color:#ffe0b2;font-size:15px;font-weight:bold;margin-bottom:12px;">选择角色分组（多角色探讨）</div>';
                var list = document.createElement('div');
                groups.forEach(function (g) {
                    var cnt = roles.filter(function (r) { return gid(r) === g.id; }).length;
                    var item = document.createElement('div');
                    item.style.cssText = 'padding:9px 14px;margin:6px 0;border-radius:9px;background:rgba(255,183,77,.12);border:1px solid rgba(255,183,77,.35);color:#fff;font-size:14px;cursor:pointer;';
                    item.textContent = (g.name || '未命名分组') + '（' + cnt + ' 个角色）';
                    item.addEventListener('mouseenter', function () { item.style.background = 'rgba(255,183,77,.28)'; });
                    item.addEventListener('mouseleave', function () { item.style.background = 'rgba(255,183,77,.12)'; });
                    item.addEventListener('click', function () {
                        mask.remove();
                        self._multiRoleStart(box, chat, g, roles.filter(function (r) { return gid(r) === g.id; }));
                    });
                    list.appendChild(item);
                });
                dlg.appendChild(list);
                var cancel = document.createElement('div');
                cancel.style.cssText = 'text-align:center;color:#999;font-size:12px;margin-top:10px;cursor:pointer;';
                cancel.textContent = '取消';
                cancel.addEventListener('click', function () { mask.remove(); });
                dlg.appendChild(cancel);
                mask.appendChild(dlg);
                document.body.appendChild(mask);
            })
            .catch(function () { self._stepToast('多角色失败：无法读取角色分组', false); });
    },

    _multiRoleStart: function(box, chat, group, members) {
        var self = this;
        if (!members || !members.length) { self._stepToast('该分组没有角色', false); return; }
        var selfApp = (typeof App !== 'undefined') ? App : null;
        if (!selfApp || typeof selfApp.createChatBox !== 'function') {
            self._stepToast('多角色失败：无法创建新对话', false); return;
        }
        /* 原对话素材包：首问 + 最近问答（复用策划师素材思路，精简版） */
        var firstQ = '';
        var recent = '';
        try {
            var ms = (chat.history && chat.history.length ? chat.history : (chat.messages || []));
            for (var i = 0; i < ms.length; i++) {
                var _c = _msgText(ms[i]);
                if (ms[i].role === 'user' && _c.indexOf('（策划师素材包') !== 0 && _c.indexOf('（自定义素材包') !== 0 && _c.indexOf('【多角色探讨素材包】') !== 0 && _c.indexOf('【当前项目上下文】') !== 0) { firstQ = _c; break; }
            }
            var tail = ms.slice(-4);
            recent = tail.map(function (m) { return (m.role === 'user' ? '用户' : 'AI') + '：' + _msgText(m).slice(0, 1200); }).join('\n---\n');
        } catch (e) {}
        /* 模型继承 */
        var _srcMid = '';
        try { _srcMid = (typeof App !== 'undefined' && typeof App._toolMasterResolveModelId === 'function') ? (App._toolMasterResolveModelId(chat) || '') : ''; } catch (e) {}
        if (!_srcMid) _srcMid = chat.modelId || '';
        /* 画布位置：阶梯排布——每个角色相对上一个右移+下移错开，位置保持不旋转 */
        /* 【源坐标修复】优先 rect 反算画布逻辑坐标，style.left 仅兜底（防止历史污染值如95358导致飞窗） */
        var _srcL = NaN, _srcT = NaN;
        // 【专注模式防飞窗】源窗若正被搬进专注舞台（left:0,top:0 基准），反算坐标必然全错导致新窗飞到老远；
        // 检测到专注模式激活时先同步退出（unhost 会恢复真实 style，getBoundingClientRect 随后强制重排即可取到正确坐标）
        /* 【2026-11-26 派出不再踢出专注模式】专注模式下源窗被 host 进舞台（left:0,top:0 基准），
           rect 反算坐标必然全错。原做法是强制退出专注模式（用户反馈：派出团队会莫名弹出/退出专注模式，不对）。
           现改为：从 zfFocusMode.realPos 快照取 host 前真实画布坐标；无快照（未被 host）时回退 rect 反算。 */
        try { if (window._zfFocusActive && window.zfFocusMode && typeof window.zfFocusMode.realPos === 'function') { var _fp = window.zfFocusMode.realPos(chat.id); if (_fp) { _srcL = Math.round(_fp.left); _srcT = Math.round(_fp.top); } } } catch (eZF) {}
        try {
            var _sc0 = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1;
            if (!(_sc0 > 0)) _sc0 = 1;
            var _cv0 = (window.App && typeof App.canvasGetView === 'function') ? (App.canvasGetView() || { x: 0, y: 0 }) : { x: 0, y: 0 };
            var _r0 = chat.el.getBoundingClientRect();
            var _caEl0 = document.getElementById('canvasArea');
            var _caR0 = _caEl0 ? _caEl0.getBoundingClientRect() : { left: 0, top: 0 };
            if (isNaN(_srcL) || isNaN(_srcT)) {
            _srcL = Math.round((_r0.left - _caR0.left - (_cv0.x || 0)) / _sc0);
            _srcT = Math.round((_r0.top - _caR0.top - (_cv0.y || 0)) / _sc0);
            }
        } catch (eSrc0) {}
        if (isNaN(_srcL) || isNaN(_srcT)) {
            _srcL = parseInt(chat.el && chat.el.style.left, 10) || 0;
            _srcT = parseInt(chat.el && chat.el.style.top, 10) || 0;
        }
        /* 【重启后子对话y偏移修复】与下方 qc 路径同款交叉校验：rect 反算依赖 canvasGetView 与实际
           transform 一致；总览回飞动画中/恢复初期 view 过期时反算值偏小 → 子窗存了偏高的 y，
           重启后父窗按 DB 恢复正确位置，子窗偏高就暴露出来。反算与 style.left 差超 1500 时以 style.left 为准。 */
        try {
            var _stL0 = parseInt(chat.el && chat.el.style.left, 10);
            var _stT0 = parseInt(chat.el && chat.el.style.top, 10);
            if (isFinite(_stL0) && isFinite(_stT0) && (isNaN(_srcL) || isNaN(_srcT) || Math.abs(_srcL - _stL0) + Math.abs(_srcT - _stT0) > 1500)) {
                console.info('[多角色定位交叉校验] rect反算与 style.left 偏差>1500px，采用 style.left');
                _srcL = _stL0; _srcT = _stT0;
            }
        } catch (eXc0) {}
        /* 【坐标同系】offsetHeight 是布局像素，不受 transform 缩放影响，直接与 style.left/top 同系使用（旧「需除以 scale」说法有误，见下方修复注释） */
        var _srcH = 520;
        try {
            var _sc = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1;
            if (!(_sc > 0)) _sc = 1;
            if (chat && chat.el && chat.el.offsetHeight) _srcH = chat.el.offsetHeight; /* 【位置偏下修复】offsetHeight 是布局像素，不受 transform 缩放影响，除以 scale 反而把源窗高度放大 1/scale 倍，scale<1（缩小视图）时新窗被推到视口外很远 → 看不见+位置特别靠下 */
        } catch (e) {}
        var created = [];
        var groupName = group.name || '多角色';
        /* 【坐标同系】offsetWidth 同 offsetHeight 为布局像素，不再除 scale（旧说法有误） */
        var _srcW = 420;
        try { if (chat && chat.el && chat.el.offsetWidth) _srcW = chat.el.offsetWidth; } catch (eW) {} /* 【同系修复】offsetWidth 布局像素不再除 scale */
        /* 【专注模式修复2026-11-26】源窗被 host 进专注舞台时 offsetWidth/Height 是全屏值，
           改用 zfFocusMode.realPos 快照里的 host 前真实宽高，避免新窗飞到老远 */
        try { if (window._zfFocusActive && window.zfFocusMode && zfFocusMode.realPos) { var _frsz = zfFocusMode.realPos(chat.id); if (_frsz && _frsz.w > 0) _srcW = _frsz.w; if (_frsz && _frsz.h > 0) _srcH = _frsz.h; } } catch (eFSz) {}
        /* 【定位统一·右下角50,50】【2026-11-30 用户令「并排至少50px」原10px/+20改50px/+50】多角色窗放源窗右下角外50px，同批依次 x+50/y+50 阶梯错开（右上往左下叠） */
        members.forEach(function (m, idx) {
            var x = _srcL + _srcW + 50 + idx * 50;
            var y = _srcT + _srcH + 50 + idx * 50;
            var nc = selfApp.createChatBox(Math.round(x), Math.round(y), _srcMid || null, true);
            if (!nc) return;
            try {
                nc.el.style.zIndex = 10 + idx;
            } catch (e) {}
            nc.el._isMultiRoleChat = true;
            nc.el._multiRoleName = m.name || ('角色' + (idx + 1));
            try { if (nc.titleEl) nc.titleEl.textContent = '【' + groupName + '】' + nc.el._multiRoleName; } catch (e) {}
            created.push(nc);
            /* 绑定角色并发首问 */
            var q = '【多角色探讨素材包】你被邀请以「' + (m.name || '角色') + '」身份参与一次多角色探讨。请先读取你的角色设定并严格执行。\n\n【原对话首问】\n' + firstQ.slice(0, 2000) + '\n\n【最近对话】\n' + recent.slice(0, 3000) + '\n\n【你的任务】以「' + (m.name || '角色') + '」的视角，针对上述任务给出你的独特看法。要求：\n1. 第一行以【' + (m.name || '角色') + '观点】开头；\n2. 观点要有锐度和差异化，坚持你的角色立场，不要附和其他角色；\n3. 3~6 句话，直击要害，可给一条具体建议。';
            /* 绑定角色：写本地存储 + 通知服务端 + 刷新徽章/标题/皮肤（与策划师/审核员同款），绑定后发首问 */
            var mname = m.name || ('角色' + (idx + 1));
            var doBind = function () {
                var _ok = false;
                try {
                    localStorage.setItem('zf_role_chat_' + nc.id, JSON.stringify({
                        id: m.id, name: mname, avatar: m.avatar || '', prompt: m.prompt || '',
                        chat_skin: m.chat_skin || ''
                    }));
                    _ok = true;
                } catch (e) {}
                try { if (typeof selfApp._refreshRoleBadge === 'function') selfApp._refreshRoleBadge(nc.el); } catch (e) {}
                try {
                    var _titleEl = nc.el && nc.el.querySelector('.title');
                    if (_titleEl) {
                        _titleEl.textContent = mname;
                        _titleEl.title = '多角色探讨对话（角色：' + mname + '）';
                    }
                } catch (e) {}
                try { if (typeof Theme !== 'undefined' && Theme.applyToBox && nc.el) Theme.applyToBox(nc.el, m.chat_skin || ''); } catch (e) {}
                try {
                    fetch('/api/roles', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ action: 'select', box: nc.id, role_id: m.id })
                    }).then(function () { self._multiRoleSend(nc, q); }).catch(function () { self._multiRoleSend(nc, q); });
                } catch (e) { self._multiRoleSend(nc, q); }
                if (!_ok) self._multiRoleSend(nc, q);
            };
            setTimeout(doBind, 200 + idx * 150);
        });
        if (!created.length) { self._stepToast('多角色失败：新对话创建被拦截（窗口数量/频率限制）', false); return; }
        /* 等全部创建完 → 生成 1:N 橙金总箭头 */
        setTimeout(function () {
            try {
                if (window.ZFMultiArrow && typeof window.ZFMultiArrow.create === 'function') {
                    window.ZFMultiArrow.create(chat, created, groupName);
                }
                /* 阵型记忆：命中已存预设 → 覆盖阶梯默认位（父动子随/微调即存由 chatbox-group-follow 接管） */
                try {
                    if (window.ZFGroupFollow && typeof window.ZFGroupFollow.applyFormation === 'function') {
                        window.ZFGroupFollow.applyFormation(chat.id);
                    }
                } catch (e) {}
            } catch (e) {}
            self._stepToast('已开启「' + groupName + '」多角色探讨：' + created.length + ' 个角色发言中，橙金箭头可回收/分发', true);
        }, 600 + created.length * 200);
    },

    _multiRoleSend: function(nc, text) {
        /* 与策划师/审核员同款发消息路径：addMsg 展示 + push history + sendToModel 真实调用模型 */
        try {
            var selfApp = (typeof App !== 'undefined') ? App : null;
            if (selfApp && typeof selfApp.addMsg === 'function' && typeof selfApp.sendToModel === 'function' && nc) {
                selfApp.addMsg(nc.el, text, 'user', nc.modelId);
                nc.history.push({ role: 'user', content: text, _multiRound: true });
                selfApp.sendToModel(nc.el, nc);
            } else if (nc && typeof nc.send === 'function') {
                nc.send(text);
            }
        } catch (e) {
            try { if (typeof Store !== 'undefined' && Store.addLog) Store.addLog('error', nc.id, 'multi', '多角色首问发送失败：' + (e && e.message)); } catch (e2) {}
        }
    },


    /* ==================== 🎭 自定义万能角色：新开对话 + 上下文素材包 + 用户叮嘱 ==================== */
    /* 不预设职业：素材包 = 原对话完整上下文 + 用户一句话【用户叮嘱】，角色自己按叮嘱变形。
       回收走统一前缀「（自定义素材包 /【自定义任务】」，主对话零改动消化。复刻策划师 _thinkerExpand 链路。 */
});

