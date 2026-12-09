
/* 自研对话框 shim 已抽取至公共 zf-dialog-shim.js（S4 去重 2026-11-22），本文件不再重复注入 */

﻿// ========== app-filetree.js - 文件树面板（极简版）==========
// 布局：顶部一排 [◀ ▶ ⬆ | 大路径(可点/可输入) | ⟳ 📌 ✕]
//       下面两列：左侧文件树 | 右侧缩略图
// 📌 大头针：钉住当前路径作为根（相当于项目），再点一次取消钉住
var App = window.App || {};
// 兜底广播：project-sync.js 万一未加载成功（脚本乱序/热更新时序），
// 所有 emitProjectChange 调用点也不会抛 "is not a function" 而中断面板打开
if (typeof App.emitProjectChange !== 'function') {
    App.emitProjectChange = function() {
        try { localStorage.setItem('active_project_id', App.activeProject ? (App.activeProject.id || '') : ''); } catch (e) {}
        try { localStorage.setItem('active_project_name', App.activeProject ? (App.activeProject.name || '') : ''); } catch (e) {}
        try { document.dispatchEvent(new CustomEvent('projectchange', { detail: App.activeProject || null })); } catch (e) {}
    };
}

// 【修复】文件名/设备名/时间戳等服务端可控文本统一 esc 后再拼 innerHTML（防注入）
// 【P4 第一批 2026-12-05】委托 modules/zfmod-utils.escapeHtml（boot.js 桥接）——
// 巨石内重复实现收编为 canonical 单源；引导未加载时回退本地实现（渐进迁移兼容期手法）
function _ftEsc(s) {
    if (window.zfModEscapeHtml) return window.zfModEscapeHtml(s);
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
        return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
}

Object.assign(App, {

    _ftPanelOpen: false,
    _ftProjId: null,
    _ftProjName: '',
    _ftRoot: '',        // 当前根（钉住的路径或浏览起点）
    _ftCwd: '',
    _ftExpanded: {},    // { dirPath: true }
    _ftDirCache: {},    // { dirPath: {path, dirs, files} }
    // 【5.6.1 致命修复】_ftExpandPending 此前从未初始化（6 处引用全走 undefined）：
    // 单击树节点展开时 _onTreeNodeClick 第一行防抖判断 self._ftExpandPending[key]
    // 直接抛 TypeError，点击处理器崩溃 → 树永远展不开、无任何提示
    //（表现："点左侧文件夹没反应/几分钟不动"，而右侧缩略图走另一条路径正常）。
    _ftExpandPending: {}, // { dirPath: true } 树节点展开请求在途标记
    _ftSelected: {},    // 缩略图选中 { path: true }

    // ===== 【5.1.2 选中持久化】缩略图选中文件跨重启记忆 =====
    // 存储走 UserSettings（private/用户设置/user_settings.json + localStorage 镜像），
    // key = ft_last_selected_files（绝对路径数组）。重启浏览器/服务端后由
    // restoreFtMemory() → _restoreSel() 恢复，getProjectContext 注入的 selected 不再丢失。
    _persistSel: function() {
        var self = this;
        try {
            var arr = [];
            for (var k in self._ftSelected) if (self._ftSelected[k]) arr.push(k);
            if (arr.length > 2000) arr.length = 2000; // 防全选大目录撑爆设置文件
            if (typeof UserSettings !== 'undefined' && UserSettings.set) UserSettings.set('ft_last_selected_files', arr);
        } catch (e) {}
    },
    _restoreSel: function() {
        var self = this;
        try {
            // 本次会话已有选中（用户刚操作过）则不覆盖
            for (var k in self._ftSelected) { if (self._ftSelected[k]) return; }
            if (typeof UserSettings === 'undefined' || !UserSettings.get) return;
            var arr = UserSettings.get('ft_last_selected_files', null);
            if (!arr || !arr.length) return;
            var sel = {};
            for (var i = 0; i < arr.length; i++) { if (arr[i]) sel[arr[i]] = true; }
            self._ftSelected = sel;
            // 面板已打开则立即刷新选中态
            if (self._ftPanelOpen) {
                if (self._renderThumbs) self._renderThumbs();
                if (self._syncSelBar) self._syncSelBar();
                if (self._notifySelChange) self._notifySelChange();
            }
        } catch (e) {}
    },
    _ftHist: [],
    _ftHistPos: -1,

    _esq: function(s) {
        return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;')
            .replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    },
    _norm: function(p) {
        var s = String(p || '').replace(/\//g, '\\').replace(/[\\]+$/, '');
        if (/^[a-zA-Z]:$/.test(s)) s += '\\';   // 裸盘符保留根斜杠，避免 "F:" 被解析成盘上的当前目录
        return s;
    },

    // ===== 布局持久化 + 拖拽 =====
    // 存储走 UserSettings（private/用户设置/user_settings.json），
    // 兼容旧数据：首次读取时从旧 localStorage 键 ft_layout 迁移。
    _getLayout: function() {
        var l = null;
        try { if (window.UserSettings) l = UserSettings.get('ft_layout', null); } catch (e) {}
        if (l && typeof l === 'object') return l;
        // 旧版 localStorage 迁移
        try {
            var old = JSON.parse(localStorage.getItem('ft_layout') || '{}') || {};
            if (old && Object.keys(old).length) {
                if (window.UserSettings) UserSettings.set('ft_layout', old);
                try { localStorage.removeItem('ft_layout'); } catch (e2) {}
                return old;
            }
        } catch (e2) {}
        return {};
    },
    _saveLayout: function(patch) {
        var l = this._getLayout();
        for (var k in patch) l[k] = patch[k];
        try { if (window.UserSettings) UserSettings.set('ft_layout', l); } catch (e) {}
        try { localStorage.setItem('ft_layout', JSON.stringify(l)); } catch (e) {} // 缓存兜底
    },
    _applyLayout: function() {
        var l = this._getLayout();
        var panel = document.getElementById('ftPanel');
        if (!panel) return;
        if (l.panelW) panel.style.width = l.panelW + 'px';
        if (l.treePct) {
            var t = document.getElementById('ftTree');
            if (t) t.style.flex = '0 0 ' + l.treePct + '%';
        }
    },
    _initDrag: function() {
        var self = this;
        var rz = document.getElementById('ftResizer');
        if (rz) {
            rz.onmousedown = function(e) {
                e.preventDefault();
                var panel = document.getElementById('ftPanel');
                var startX = e.clientX, startW = panel.offsetWidth;
                panel.style.transition = 'none';
                document.onmousemove = function(ev) {
                    var w = Math.min(Math.max(startW + (ev.clientX - startX), 420), Math.floor(window.innerWidth * 0.94));
                    panel.style.width = w + 'px';
                };
                document.onmouseup = function() {
                    document.onmousemove = document.onmouseup = null;
                    panel.style.transition = '';
                    self._saveLayout({ panelW: panel.offsetWidth });
                };
            };
        }
        var sp = document.getElementById('ftSplitter');
        if (sp) {
            sp.onmousedown = function(e) {
                e.preventDefault();
                var tree = document.getElementById('ftTree');
                var cols = tree.parentElement;
                var startX = e.clientX, startW = tree.offsetWidth, totalW = cols.offsetWidth;
                document.onmousemove = function(ev) {
                    var pct = (startW + ev.clientX - startX) / totalW * 100;
                    pct = Math.min(Math.max(pct, 20), 80);
                    tree.style.flex = '0 0 ' + pct + '%';
                };
                document.onmouseup = function() {
                    document.onmousemove = document.onmouseup = null;
                    var pct = tree.offsetWidth / cols.offsetWidth * 100;
                    self._saveLayout({ treePct: Math.round(pct * 10) / 10 });
                };
            };
        }
    },

    // 5.0.7 记忆增强：钉住项除 localStorage 外，同步持久化到
    // private/用户设置/user_settings.json（UserSettings），重启/换浏览器后仍能记住。
    _getPins: function() {
        try {
            var a = null;
            if (typeof UserSettings !== 'undefined' && UserSettings.get) a = UserSettings.get('ft_pins', null);
            if (!a || !a.length) a = JSON.parse(localStorage.getItem('ft_pins') || '[]') || [];
            // 兼容旧版单钉住 ft_pin
            if (!a.length) {
                var old = localStorage.getItem('ft_pin');
                if (old) { a = [old]; this._setPins(a); localStorage.removeItem('ft_pin'); }
            }
            return a;
        } catch (e) { return []; }
    },
    _setPins: function(arr) {
        try { localStorage.setItem('ft_pins', JSON.stringify(arr || [])); } catch (e) {}
        try { if (typeof UserSettings !== 'undefined' && UserSettings.set) UserSettings.set('ft_pins', arr || []); } catch (e) {}
    },
    _getPin: function() { var a = this._getPins(); return a.length ? a[0] : ''; },
    // 判断 dirPath 是否在 root 目录内（或相等）
    _isUnderDir: function(root, p) {
        if (!root || !p) return false;
        var r = this._norm(root).toLowerCase(), q = this._norm(p).toLowerCase();
        return q === r || q.indexOf(r + '\\') === 0;
    },
    _togglePin: function() {
        var self = this;
        if (!self._ftCwd) return;
        var cwd = self._norm(self._ftCwd);
        var pins = self._getPins();
        var idx = -1;
        for (var i = 0; i < pins.length; i++) if (self._norm(pins[i]) === cwd) { idx = i; break; }
        // 【5.7.x 修复】当当前浏览目录是钉住项的【子目录】时，按钮显示"取消钉住"，
        // 但旧逻辑只用 cwd 精确匹配 pins，匹配不到 → 什么也没删却提示"已取消钉住"。
        // 修复：回退到 _currentPinOf()（最长前缀匹配的生效钉住项）来取消。
        if (idx < 0) {
            var _curPin = self._currentPinOf();
            if (_curPin) {
                for (var j = 0; j < pins.length; j++) if (self._norm(pins[j]) === self._norm(_curPin)) { idx = j; break; }
            }
        }
        // 【对称修复】当当前浏览目录是钉住项的【父目录】时，按钮也显示"已钉住"（_updatePinBtn
        // 双向判断），此时取消应移除 cwd 之内的后代钉住项，而不是误把 cwd 新增为钉住。
        if (idx < 0) {
            for (var k = pins.length - 1; k >= 0; k--) {
                if (self._isUnderDir(cwd, pins[k])) { pins.splice(k, 1); idx = -2; }
            }
        }
        if (idx === -2) {
            self._setPins(pins);
            if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show('📌 已取消钉住（含内部钉住项）', 'info');
        } else if (idx >= 0) {
            pins.splice(idx, 1);
            self._setPins(pins);
            if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show('📌 已取消钉住', 'info');
        } else {
            pins.push(cwd);
            self._setPins(pins);
            if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show('📌 已钉住（可钉多个文件夹）', 'info');
                        // 【5.6.5 修复·钉住≠切项目·解决无法脱离默认路径】
            // 钉住只做「锚定文件树根路径」，不再自动切换活动项目/自动入库：
            // 旧行为钉住即 setActiveProjectUnified，且 _autoSwitchProjectByCwd 持续按
            // 「cwd 落在某项目 folder_path 之下」抢切，导致浏览其他文件夹时被反复弹回，
            // 表现为无法选择别的文件夹。切项目请在左侧项目列表/缩略图卡上显式点击。
        }
        if (self._ftPanelOpen) { self._renderTree(); self._renderThumbs(); }
        self._updatePinBtn();
        self._syncProjectFolder();
    },
    // ===== 线性 SVG 图标（stroke 线框风格，替代原 emoji/Unicode 文本图标，跨字体稳定可见）=====
    _svgIcon: function(name) {
        var P = {
            back:    '<path d="M14 4 L6 12 L14 20"/>',
            fwd:     '<path d="M10 4 L18 12 L10 20"/>',
            up:      '<path d="M4 14 L12 6 L20 14"/>',
            pin:     '<path d="M12 17 v5"/><path d="M9 10.76 a2 2 0 0 1 -1.11 1.79 l-1.78 .9 A2 2 0 0 0 5 15.24 V16 a1 1 0 0 0 1 1 h12 a1 1 0 0 0 1 -1 v-.76 a2 2 0 0 0 -1.11 -1.79 l-1.78 -.9 A2 2 0 0 1 15 10.76 V6 h1 a2 2 0 0 0 0 -4 H8 a2 2 0 0 0 0 4 h1 z"/>',
            edit:    '<path d="M17 3 a2.85 2.83 0 1 1 4 4 L7.5 20.5 L2 22 l1.5 -5.5 Z"/>',
            filter:  '<path d="M22 3 H2 L10 12.46 V19 L14 21 V12.46 Z"/>',
            refresh: '<path d="M19 12 a7 7 0 1 1 -2.05 -4.95"/><path d="M17.5 3.5 v3.6 h-3.6"/>',
            rec:     '<circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2.5"/>',
            screenrec: '<rect x="3" y="5" width="18" height="12" rx="2"/><path d="M9 20 h6"/><path d="M10.5 9 l4 2.5 -4 2.5 z"/>',
            close:   '<path d="M5 5 L19 19"/><path d="M19 5 L5 19"/>'
        };
        return '<svg class="ft-svg-ico" viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (P[name] || '') + '</svg>';
    },
    _updatePinBtn: function() {
        var btn = document.getElementById('ftPinBtn');
        if (!btn) return;
        var pins = this._getPins(), pinned = false;
        // 【5.7.x 修复】只用"cwd 是否等于钉住项或在其之内"判断；此前用
        // _isUnderDir(pins[i], this._ftCwd)（钉住项在 cwd 之下）方向反了：
        // 浏览到钉住项目的【子目录】时按钮不显示已钉住。
        for (var i = 0; i < pins.length; i++) if (this._isUnderDir(this._ftCwd, pins[i]) || this._isUnderDir(pins[i], this._ftCwd)) { pinned = true; break; }
        btn.innerHTML = this._svgIcon('pin');
        btn.classList.toggle('ft-pinned', !!pinned);
        btn.title = pinned ? '取消钉住当前路径' : '钉住当前路径作为项目';
    },
    // ===== 同步：文件树状态 → 对话框项目（钉住/选中文件时更新当前项目关联文件夹） =====
    // currentPin：返回当前生效的项目路径（钉住列表中包含 _ftCwd 的那条）
    _currentPinOf: function() {
        var self = this;
        if (!self._ftCwd) return '';
        var pins = self._getPins();
        var best = '';
        for (var i = 0; i < pins.length; i++) {
            if (self._isUnderDir(pins[i], self._ftCwd)) {
                // 取最长匹配（最具体的那个项目）
                if (!best || pins[i].length > best.length) best = pins[i];
            }
        }
        return best;
    },
    // 把当前浏览目录/选中文件同步为活动项目的 folder_path，并记忆"上次项目路径"
    _syncProjectFolder: function() {
        var self = this;
        var cur = self._currentPinOf();
        if (!cur) return;
        try { localStorage.setItem('ft_last_project_path', cur); } catch (e) {}
        // 更新活动项目的 folder_path（本地缓存 + DB）
        var pid = (typeof App !== 'undefined' && App._activeProjectId) || self._ftProjId || null;
        if (!pid) return;
        var changed = false;
        // 【5.1.0 修复·数据污染】活动项目已有 folder_path 时，绝不允许用“当前浏览目录”覆盖，
        // 否则浏览到别的项目/钉住目录会把 A 项目的路径写成 B 的（name 与 path 串线）。
        // 只有项目还没有 folder_path（新建未关联）时才补填当前目录。
        if (typeof Store !== 'undefined' && Store.data && Store.data.projects) {
            for (var i = 0; i < Store.data.projects.length; i++) {
                if (String(Store.data.projects[i].id) === String(pid)) {
                    var oldPath = Store.data.projects[i].folder_path || '';
                    if (!oldPath && cur) {
                        Store.data.projects[i].folder_path = cur; changed = true;
                    }
                    break;
                }
            }
        }
        if (self._projAllProjects) {
            for (var j = 0; j < self._projAllProjects.length; j++) {
                if (String(self._projAllProjects[j].id) === String(pid)) {
                    var oldPath2 = self._projAllProjects[j].folder_path || '';
                    if (!oldPath2 && cur) { self._projAllProjects[j].folder_path = cur; changed = true; }
                    break;
                }
            }
        }
        if (changed && typeof DB !== 'undefined' && DB.linkFolder) {
            DB.linkFolder(pid, cur).catch(function() {});
        }
    },
    // 【5.7.0 反馈修复】检测目录是否仍存在。
    // 【卡死修复】原实现用同步 XHR（xhr.open(..., false)），会冻结整个页面：
    // 若钉住路径指向慢盘/网络盘/已断开的路径，请求期间 UI 全部无响应（点击没反应、箭头展不开）。
    // 现改为异步 fetch + 回调，绝不再阻塞主线程。
    _dirExists: function(p, cb) {
        try {
            var ctrl = (typeof AbortController !== 'undefined') ? new AbortController() : null;
            if (ctrl) setTimeout(function() { try { ctrl.abort(); } catch (e2) {} }, 5000); // 慢盘兜底：5秒超时
            fetch('/api/fs/browse?path=' + encodeURIComponent(p), { cache: 'no-store', signal: ctrl ? ctrl.signal : undefined })
                .then(function(r) { return r.json(); })
                .then(function(d) { cb(!!(d && (d.ok === true || d.success === true))); })
                .catch(function() { cb(true); }); // 接口异常/超时不误删
        } catch (e) { cb(true); }
    },
    // 【5.4.6】死项目清理：文件夹已被删除/移除时，取消钉住 + 删除关联项目记录（本地两张表 + 服务端 DB）
    // 供 _activatePinProject（钉住树节点点击）与 _navigate（项目面板/缩略图点击）共用
    _removeDeadProject: function(p) {
        var self = this;
        try {
            var pins2 = self._getPins().filter(function(x) { return self._norm(x) !== p; });
            self._setPins(pins2);
        } catch (e) {}
        var deadPid = null;
        try {
            if (Store.data && Store.data.projects) {
                for (var di = 0; di < Store.data.projects.length; di++) {
                    if (self._norm(Store.data.projects[di].folder_path || '') === p) { deadPid = Store.data.projects[di].id; break; }
                }
                if (deadPid) Store.data.projects = Store.data.projects.filter(function(pp) { return String(pp.id) !== String(deadPid); });
            }
        } catch (e) {}
        if (self._projAllProjects) {
            self._projAllProjects = self._projAllProjects.filter(function(pp) {
                if (deadPid && String(pp.id) === String(deadPid)) return false;
                return self._norm(pp.folder_path || '') !== p;
            });
        }
        try { if (deadPid && typeof DB !== 'undefined' && DB.deleteProject) { var _dp = DB.deleteProject(deadPid); if (_dp && _dp.catch) _dp.catch(function() {}); } } catch (e) {}
        try {
            if (deadPid && String(self._ftProjId || '') === String(deadPid)) { self._ftProjId = null; self._ftProjName = ''; }
            if (typeof App !== 'undefined' && App._activeProjectId && deadPid && String(App._activeProjectId) === String(deadPid)) {
                if (typeof App.setActiveProjectUnified === 'function') App.setActiveProjectUnified(null, '');
            }
        } catch (e) {}
        if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show(deadPid ? '🗑 文件夹已不存在，项目已自动删除' : '📌 钉住项已移除（文件夹不存在）', 'warn');
        self._renderTree(); self._renderThumbs(); self._updatePinBtn();
    },
    // 点击📌 钉住节点：切换活动项目 + 导航到钉住根（目录已删时自动清理死项目）
    _activatePinProject: function(p) {
        var self = this;
        p = self._norm(p);
        // 【5.7.0 反馈修复】无论后续是否发生实际切换，点击钉住项必须有立即视觉反馈，
        // 否则 cwd 已在项目内时树内容无变化，用户会误以为"点了没反应/卡死"
        try {
            var flashNode = null;
            var pinCandidates = document.querySelectorAll('.ft-pin-node');
            for (var i = 0; i < pinCandidates.length; i++) {
                if (pinCandidates[i].getAttribute('data-path') === p) { flashNode = pinCandidates[i]; break; }
            }
            if (flashNode) {
                if (flashNode.scrollIntoView) flashNode.scrollIntoView({ block: 'nearest' });
                flashNode.classList.remove('ft-flash');
                void flashNode.offsetWidth; // 强制 reflow 以重启动画
                flashNode.classList.add('ft-flash');
                setTimeout(function() { try { flashNode.classList.remove('ft-flash'); } catch (e2) {} }, 900);
            }
            if (typeof ToastStack !== 'undefined' && ToastStack.show) {
                ToastStack.show('📂 已定位项目：' + (self._rootNameOf(p) || p), 'ok');
            }
        } catch (eFb) {}
        // 【卡死修复】_dirExists 已改异步：目录存在 → 继续走 _continueActivatePinProject；
        // 不存在 → 清理死项目。等待期间 UI 不冻结。
        self._dirExists(p, function(exists) {
            if (!exists) { self._removeDeadProject(p); return; }
            self._continueActivatePinProject(p);
        });
    },
    _continueActivatePinProject: function(p) {
        var self = this;
        // 找 folder_path 匹配的项目，联动为活动项目（对话框📁按钮/项目面板高亮跟随）
        var pid = null, pname = '';
        try {
            // 两张表都查：Store.data.projects + App._projAllProjects，任一命中即可
            var lists = [];
            if (Store.data && Store.data.projects) lists.push(Store.data.projects);
            if (self._projAllProjects && self._projAllProjects.length) lists.push(self._projAllProjects);
            for (var li = 0; li < lists.length && !pid; li++) {
                var lst = lists[li];
                for (var i = 0; i < lst.length; i++) {
                    if (self._norm(lst[i].folder_path || '') === p) { pid = lst[i].id; pname = lst[i].name || ''; break; }
                }
            }
        } catch (e) {}
        // 先记忆文件树所属项目（供对话框同步），并预先写好活动项目，
        // 避免 setActiveProject 内部再次触发文件树关闭/重开与 _navigate 竞争导致"点不动"
        // 【5.1.0 修复】钉住文件夹未关联项目时：不清空活动项目、不覆盖 ft_last_proj 记忆，
        // 否则活动项目 ID 被写成 null → 文件树绑定 null → 下次打开回落到默认第一个项目
        if (!pid) {
            // 【5.1.0 修复】点击未入库的钉住项：自动创建项目并关联该文件夹（真正入库），
            // 而不是只浏览——否则这个钉住项永远是"野"的，匹配不到项目
            if (typeof DB !== 'undefined' && DB.createProject && DB.online) {
                var nm = self._rootNameOf(p);
                DB.createProject(nm).then(function(res) {
                    var newId = (res && res.ok && res.id) ? res.id : null;
                    if (!newId) return;
                    if (typeof Store !== 'undefined' && Store.data && Store.data.projects) {
                        var exists = Store.data.projects.some(function(pp) { return String(pp.id) === String(newId); });
                        if (!exists) Store.data.projects.push({ id: newId, name: nm, folder_path: p });
                    }
                    if (self._projAllProjects) {
                        var ex2 = self._projAllProjects.some(function(pp) { return String(pp.id) === String(newId); });
                        if (!ex2) self._projAllProjects.push({ id: newId, name: nm, folder_path: p });
                    }
                    return DB.linkFolder(newId, p).then(function() {
                        try { localStorage.setItem('ft_last_proj', JSON.stringify({ id: newId, name: nm })); } catch (e2) {}
                        self._ftProjId = newId;
                        self._ftProjName = nm;
                        if (typeof App.setActiveProjectUnified === 'function') App.setActiveProjectUnified(newId, nm);
                        if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show('📌 已入库为新项目：' + nm, 'ok');
                        if (self._ftPanelOpen) { self._renderTree(); }
                    });
                }).catch(function(err) {
                    console.warn('钉住项自动入库失败:', err);
                });
            }
            self._navigate(p);
            self._renderTree();
            return;
        }
        try { localStorage.setItem('ft_last_proj', JSON.stringify({ id: pid, name: pname || self._rootNameOf(p) })); } catch (e2) {}
        self._ftProjId = pid;
        self._ftProjName = pname || self._rootNameOf(p);
        self._ftRoot = p;
        // 【5.6.1 修复】显式切换项目后的 1.5 秒内禁止 _autoSwitchProjectByCwd 抢切回旧项目
        self._explicitSwitchUntil = Date.now() + 1500;
        // 同步活动项目（重写后的统一系统，见 project-sync.js）：
        // 即使 pid 为 null（钉住的文件夹未关联项目）也必须切换，
        // 否则活动项目停留在上一个项目 → 对话框📁按钮文字永远不更新
        // 【5.1.0 修复】优先走统一入口 setActiveProjectUnified（持久化+广播+同步激活对话一条龙），
        // 仅在其不存在（脚本乱序）时才用直接赋值+兜底广播的旧路径
        if (typeof App.setActiveProjectUnified === 'function') {
            App.setActiveProjectUnified(pid || null, pname || self._rootNameOf(p));
        } else {
            App.activeProject = {
                id: pid || null,
                name: pname || self._rootNameOf(p)
            };
            App.emitProjectChange();
        }
        // 【2026-12-06 用户令·hover实时】显式切换必须同步当前激活对话的项目归属：
        // 此前这里只改全局活动项目，而📁按钮显示（圣旨令 12-05）只认 chat.projectId →
        // 从对话📁打开面板切换项目后，按钮 hover 仍显示「未关联项目（点击选择）」。
        // 仅绑定当前激活对话这一个窗（其余对话保持每对话独立，不批量改写）；
        // 自动跟随路径 _autoSwitchProjectByCwd 不得调用（浏览不算显式选择）。
        self._bindProjectToActiveChat(pid || null, pname || self._rootNameOf(p));
        // 【2026-12-05 即时高亮修复】不等 _navigate 异步加载：先按新 _ftRoot 重绘侧栏，
        // 钉住项高亮框立即跳到新项目（判定逻辑见 _sidebarHtml 的 root 优先），消除"提示已定位但框不变"
        self._renderTree();
        // 切换文件树根并导航（重设高亮）
        self._navigate(p);
        self._renderTree();
    },
    // ===== 【2026-12-06 新增】把项目绑定到当前激活对话（用户显式选择路径专用） =====
    // 圣旨令（对话归属只由用户显式选择决定）口径下，「文件树面板里点项目」也是显式选择：
    // 激活中的对话跟随绑定并立即刷📁按钮（文案/hover title 实时更新）。
    // 与切换器 _switchChatProject 同口径：chat 对象 + Store 条目两处都写、清 _cachedFolderPath、
    // DB.setNodeProject 持久化（重启不丢）、_updateProjectBtn 立即刷新。
    _bindProjectToActiveChat: function(pid, pname) {
        var self = this;
        try {
            if (!self.chatBoxes) return;
            var act = null;
            for (var i = 0; i < self.chatBoxes.length; i++) {
                var cb = self.chatBoxes[i];
                if (cb && cb.el && cb.el.classList.contains('active')) { act = cb; break; }
            }
            if (!act) return;   // 无激活对话：面板纯浏览，不绑定任何窗
            var newPid = pid || null;
            if (String(act.projectId || '') === String(newPid || '')) {
                // 已绑定同一项目：只补刷按钮（防项目列表后到时名称未更新）
                if (typeof App._updateProjectBtn === 'function') App._updateProjectBtn(act);
                return;
            }
            act.projectId = newPid;
            act._cachedFolderPath = '';
            if (Store.data && Store.data.chatBoxes) {
                for (var j = 0; j < Store.data.chatBoxes.length; j++) {
                    if (Store.data.chatBoxes[j].id === act.id) {
                        Store.data.chatBoxes[j].projectId = newPid;
                        Store.data.chatBoxes[j]._cachedFolderPath = '';
                        break;
                    }
                }
            }
            if (typeof DB !== 'undefined' && DB.setNodeProject) {
                DB.setNodeProject(act.id, newPid || '').catch(function() {});
            }
            if (typeof App._updateProjectBtn === 'function') App._updateProjectBtn(act);
            Store.addLog('info', act.id, 'project-switch', '面板显式切换，对话绑定项目: ' + (pname || newPid || '未关联'));
        } catch (e) { console.warn('_bindProjectToActiveChat failed:', e); }
    },
    _sidebarHtml: function() {
        // 【5.2.6】侧栏 = 📌 我的项目（钉住项目仅显示标题，不展开子级）
        var html = '<div class="ft-home-title">\uD83D\uDCCC 我的项目</div>';
        var pins = this._getPins() || [];
        if (!pins.length) html += '<div class="ft-node ft-loading-node" style="padding-left:16px">（无钉住项目）</div>';
        pins.forEach(function(p) {
            var pk = this._norm(p);
            var name = this._rootNameOf(pk);
            // 【5.2.6 高亮修复】当前浏览位置位于该项目内（等于或在其子目录下）时高亮
            // 【2026-12-05 即时高亮修复】点击钉住项切换项目时 _ftRoot 立即更新，而 _ftCwd
            // 要等目录异步加载完成才变——判定须根优先（ref = _ftRoot || _ftCwd），
            // 否则出现"提示已定位项目但高亮框不变"（等加载完才跳）
            var cur = this._norm(this._ftCwd || '');
            var root = this._norm(this._ftRoot || '');
            var ref = root || cur;
            var _underPk = function (v) { return !!v && (v === pk || v.indexOf(pk + '\\') === 0 || v.indexOf(pk + '/') === 0); };
            var active = _underPk(ref) || _underPk(cur);
            html += '<div class="ft-node ft-pin-node' + (active ? ' ft-active' : '') + '" data-path="' + this._esq(pk) + '" title="' + this._esq(pk) + '">' +
                '<span class="ft-arrow"></span>' +
                '<span class="ft-icon">📁</span>' +
                '<span class="ft-label">' + this._esq(name) + '</span></div>';
        }, this);
        return html;
    },
_bindSidebar: function(tree) {
        var self = this;
        var mc = tree.querySelector('[data-act="mycomputer"]');
        if (mc) mc.onclick = function(e) { e.stopPropagation(); self._renderShellHome(); };
        tree.querySelectorAll('.ft-pin-del').forEach(function(del) {
            del.onclick = function(e) {
                e.stopPropagation();
                var node = del.closest('.ft-node');
                var p = self._norm(node.getAttribute('data-path'));
                var pins = self._getPins().filter(function(x) { return self._norm(x) !== p; });
                self._setPins(pins);
                self._renderTree(); self._renderThumbs(); self._updatePinBtn();
            };
        });
        // 【修复·左上角切换不了项目】点击"我的项目"钉住项 → 切换活动项目并导航到钉住根。
        // 根因：_activatePinProject 定义了却从未被调用；home 视图钉住项只走 _navigate（仅浏览）、
        // 持久树视图走委托 _onTreeNodeClick（仅展开收起），两者都不会切换活动项目。
        // 用 addEventListener 绑定，stopPropagation 阻断冒泡到 tree 委托（持久树）与 onclick（home）。
        tree.querySelectorAll('.ft-pin-node').forEach(function(node) {
            node.addEventListener('click', function(e) {
                e.stopPropagation();
                e.preventDefault();
                var p = node.getAttribute('data-path');
                if (p) self._activatePinProject(p);
            });
        });
        // 【5.1.0 悬停记录】鼠标搭上项目（钉住项）也记录，便于完整排查
        tree.querySelectorAll('.ft-pin-node').forEach(function(node) {
            node.addEventListener('mouseenter', function() {
                var p = node.getAttribute('data-path') || '';
                var rec = { path: p, name: self._rootNameOf(p), time: new Date().toISOString() };
                try { localStorage.setItem('ft_hover_proj', JSON.stringify(rec)); } catch (e) {}
                try {
                    if (typeof UserSettings !== 'undefined' && UserSettings.set) UserSettings.set('ft_hover_proj', rec);
                } catch (e) {}
            });
        });
    },

    // ===== 打开/关闭面板 =====
    openFileTreePanel: function(projId, projName) {
        var self = this;
        var panel = document.getElementById('ftPanel');
        if (!panel) return;
        // 重复打开同一项目：保持面板打开（只通过右上角 ✕ 关闭）
        var pid = projId || null;
        // 无显式项目时恢复上一次文件树所属项目
        if (!pid) {
            // 优先：当前活动项目（唯一状态源）；仅在无活动项目时才回退 ft_last_proj 记忆
            try {
                var ap = App.activeProject;
                if (ap && ap.id) {
                    pid = ap.id;
                    if (!projName) projName = ap.name || '';
                }
            } catch (e) {}
            if (!pid) {
                try {
                    var lp = JSON.parse(localStorage.getItem('ft_last_proj') || 'null');
                    if (lp && lp.id) { pid = lp.id; if (!projName) projName = lp.name || ''; }
                } catch (e) {}
            }
        }
        // 重复打开同一项目：保持面板打开，不关闭（面板只通过右上角 ✕ 关闭）
        var _ftInPlace = false;
        if (self._ftPanelOpen) {
            if (String(self._ftProjId || '') === String(pid || '')) {
                // 已经打开：仅刷新渲染，不关闭
                self._renderTree(); self._renderThumbs();
                return;
            }
            // 【2026-12-06 用户令·切换提速】真·就地换根：此前实现是 closeFileTreePanel() 后
            // 重放开面板（重放展开动画+重渲染外壳+overlay 闪烁），整条链路串行，是
            // 「切换项目特别慢」的根因。改为保持面板打开，仅下方跳过开面板动画段，
            // 继续走正常换根链路（_ftProjId 赋值→持久化→setActiveProjectUnified→_loadRoot）。
            _ftInPlace = true;
        }
        self._ftProjId = pid;
        if (!projName && pid) {
            // 名称兜底：活动项目 > 本地列表 > Store
            try {
                if (App.activeProject && String(App.activeProject.id) === String(pid) && App.activeProject.name) {
                    projName = App.activeProject.name;
                }
            } catch (e) {}
            if (!projName) {
                var _lists = [];
                if (self._projAllProjects) _lists.push(self._projAllProjects);
                if (typeof Store !== 'undefined' && Store.data && Store.data.projects) _lists.push(Store.data.projects);
                for (var _li = 0; _li < _lists.length && !projName; _li++) {
                    for (var _ii = 0; _ii < _lists[_li].length; _ii++) {
                        if (String(_lists[_li][_ii].id) === String(pid)) { projName = _lists[_li][_ii].name || ''; break; }
                    }
                }
            }
        }
        self._ftProjName = projName || '';
        // 记忆本次文件树所属项目，供下次自动恢复 & 对话框项目同步
        try {
            if (pid) localStorage.setItem('ft_last_proj', JSON.stringify({ id: pid, name: self._ftProjName }));
            else localStorage.removeItem('ft_last_proj');
        } catch (e) {}
        // 文件树打开时同步：对话框的项目跟随文件树当前项目（统一项目同步系统）
        // 【5.1.0 修复】优先走统一入口 setActiveProjectUnified，保证持久化+广播+激活对话归属同步
        if (typeof App.setActiveProjectUnified === 'function') {
            App.setActiveProjectUnified(pid || null, self._ftProjName || '');
        } else {
            App.activeProject = { id: pid || null, name: self._ftProjName || '' };
            // 兜底：project-sync.js 未加载成功时（如脚本乱序），用最简广播代替，避免整个面板打不开
            if (typeof App.emitProjectChange !== 'function') {
                App.emitProjectChange = function() {
                    try { localStorage.setItem('active_project_id', App.activeProject.id || ''); } catch (e) {}
                    try { localStorage.setItem('active_project_name', App.activeProject.name || ''); } catch (e) {}
                    try { document.dispatchEvent(new CustomEvent('projectchange', { detail: App.activeProject })); } catch (e) {}
                };
            }
            App.emitProjectChange();
        }
        if (!_ftInPlace) {
            panel.classList.add('open');
            panel.style.transform = 'translateX(0)';
            var overlay = document.getElementById('ftPanelOverlay');
            if (overlay) overlay.classList.add('open');
            self._ftPanelOpen = true;
            // 恢复排序/视图设置 + 绑定 Delete 快捷键
            var l = self._getLayout();
            self._ftSortMode = l.sortMode || 'cat';
            self._ftViewMode = l.viewMode || 'thumb';
            self._bindFsHotkeys();
        }
        // 【2026-12-06 就地换根】外壳必须重渲染：标题栏项目名随切换更新；
        // 首次打开路径行为不变（_ftInPlace=false 走完整动画+初始化段）
        self._renderShell();
        // 优先：项目根 > 钉住路径 > 我的主页
        // 【5.1.0 优化】面板展开后延迟 0.2s，再按 JSON 持久化位置定位+高亮，
        // 让展开动画先走完，高亮节点定位更稳、视觉上能明确看到"定位到当前项目"。
        var start = null;
        if (projId) {
            // 【性能修复】不再等 200ms 动画：根目录加载与展开动画并行，
            // 之前固定延迟+串行请求是"切换项目没反应"的主要原因
            self._loadRoot();
            return;
        }
        var pin = self._getPin();
        if (pin) { self._ftRoot = self._norm(pin); start = self._ftRoot; }
        // 【5.2.2 修复】无项目无钉住：不再回退到上一次浏览路径（ft_last_cwd），
        // 否则上次浏览过"我的文档"等系统目录，重启后面板默认展开它，应回到"我的电脑"首页
        if (start) self._navigate(start);
        else self._renderShellHome();
    },

    closeFileTreePanel: function() {
        var panel = document.getElementById('ftPanel');
        if (panel) { panel.classList.remove('open'); panel.style.transform = 'translateX(-100%)'; }
        var overlay = document.getElementById('ftPanelOverlay');
        if (overlay) overlay.classList.remove('open');
        this._ftPanelOpen = false;
        this._ftMinimized = false;
        var dock = document.getElementById('ftDock');
        if (dock) dock.remove();
    },

    // ===== 最小化到底部 dock（类 macOS 缩放动画）=====
    minimizeFileTreePanel: function() {
        var self = this;
        var panel = document.getElementById('ftPanel');
        if (!panel) return;
        var label = '';
        try { label = (App.activeProject && App.activeProject.name) || localStorage.getItem('active_project_name') || ''; } catch (e) {}
        if (!label) { var t = panel.querySelector('.ft-title'); if (t) label = t.textContent || ''; }
        label = (label || '文件夹').trim();
        var short = label.slice(0, 4);
        var dock = document.getElementById('ftDock');
        if (!dock) {
            dock = document.createElement('div');
            dock.id = 'ftDock';
            dock.className = 'ft-dock';
            document.body.appendChild(dock);
        }
        dock.innerHTML = '';
        var tag = document.createElement('div');
        tag.className = 'ft-dock-tag';
        tag.textContent = short;
        tag.title = label + '（点击恢复）';
        tag.onclick = function() { self.restoreFileTreePanel(); };
        dock.appendChild(tag);
        // 飞向底部 dock（ genie 缩放）
        var r = panel.getBoundingClientRect();
        var dx = 12 - r.left;
        var dy = (window.innerHeight - 10) - r.top;
        panel.style.transformOrigin = '50% 100%';
        panel.style.transition = 'transform .45s cubic-bezier(.3,0,.2,1), opacity .4s ease';
        panel.style.transform = 'translate(' + dx + 'px,' + dy + 'px) scale(.02)';
        panel.style.opacity = '0';
        var overlay = document.getElementById('ftPanelOverlay');
        if (overlay) overlay.classList.remove('open');
        self._ftPanelOpen = false;
        self._ftMinimized = true;
        setTimeout(function() {
            panel.classList.remove('open');
            panel.style.transition = '';
            panel.style.transform = 'translateX(-100%)';
            panel.style.opacity = '';
            panel.style.transformOrigin = '';
            dock.classList.add('show');
        }, 460);
    },

    restoreFileTreePanel: function() {
        var self = this;
        var dock = document.getElementById('ftDock');
        if (dock) dock.classList.remove('show');
        var panel = document.getElementById('ftPanel');
        if (!panel) return;
        self._ftMinimized = false;
        panel.classList.add('open');
        // 从 dock 位置放大飞回原位
        var r = panel.getBoundingClientRect();
        var dx = 12 - r.left;
        var dy = (window.innerHeight - 10) - r.top;
        panel.style.transformOrigin = '50% 100%';
        panel.style.transition = 'none';
        panel.style.transform = 'translate(' + dx + 'px,' + dy + 'px) scale(.02)';
        panel.style.opacity = '0';
        requestAnimationFrame(function() { requestAnimationFrame(function() {
            panel.style.transition = 'transform .45s cubic-bezier(.3,0,.2,1), opacity .4s ease';
            panel.style.transform = 'translateX(0)';
            panel.style.opacity = '1';
            var overlay = document.getElementById('ftPanelOverlay');
            if (overlay) overlay.classList.add('open');
            self._ftPanelOpen = true;
            setTimeout(function() {
                panel.style.transition = '';
                panel.style.transformOrigin = '';
                panel.style.opacity = '';
            }, 470);
        }); });
    },

    toggleFileTreePanel: function() {
        if (this._ftMinimized) { this.restoreFileTreePanel(); return; }
        if (this._ftPanelOpen) this.closeFileTreePanel();
        else this.openFileTreePanel(this._ftProjId, this._ftProjName);
    },

    // ===== 历史 =====
    _histPush: function(dirPath) {
        var self = this;
        if (self._ftHistPos < self._ftHist.length - 1) self._ftHist = self._ftHist.slice(0, self._ftHistPos + 1);
        if (self._ftHist[self._ftHist.length - 1] !== dirPath) {
            self._ftHist.push(dirPath);
            if (self._ftHist.length > 60) self._ftHist.shift();
        }
        self._ftHistPos = self._ftHist.length - 1;
        self._updateNavBtns();
    },
    _ftBack: function() {
        if (this._ftHistPos <= 0) return;
        this._ftHistPos--; this._updateNavBtns();
        this._navigate(this._ftHist[this._ftHistPos], { noHist: true });
    },
    _ftForward: function() {
        if (this._ftHistPos >= this._ftHist.length - 1) return;
        this._ftHistPos++; this._updateNavBtns();
        this._navigate(this._ftHist[this._ftHistPos], { noHist: true });
    },
    _updateNavBtns: function() {
        var b = document.getElementById('ftBackBtn'), f = document.getElementById('ftFwdBtn');
        if (b) { b.disabled = this._ftHistPos <= 0; b.style.opacity = b.disabled ? .35 : 1; }
        if (f) { f.disabled = this._ftHistPos >= this._ftHist.length - 1; f.style.opacity = f.disabled ? .35 : 1; }
    },

    // ===== 项目根加载 =====
    _loadRoot: function() {
        var self = this;
        var done = function(found) {
            if (found && found.folder_path) {
                self._ftRoot = self._norm(found.folder_path);
                self._navigate(self._ftRoot);
            } else {
                // 查不到项目（列表未加载/项目被删）：以活动项目 id 再查一次，仍无则回主页。
                // 禁止回退到钉住路径（否则会误切到第一个钉住项目）
                var actPid = (App.activeProject && App.activeProject.id) || null;
                var actProj = null;
                if (actPid) {
                    var list2 = self._projAllProjects || [];
                    for (var ai = 0; ai < list2.length; ai++) {
                        if (String(list2[ai].id) === String(actPid)) { actProj = list2[ai]; break; }
                    }
                }
                if (actProj && actProj.folder_path) {
                    self._ftRoot = self._norm(actProj.folder_path);
                    self._navigate(self._ftRoot);
                } else {
                    self._renderShellHome();
                }
            }
        };
        var list = self._projAllProjects || [];
        for (var i = 0; i < list.length; i++) {
            if (String(list[i].id) === String(self._ftProjId)) { done(list[i]); return; }
        }
        if (typeof DB !== 'undefined' && DB.getProjects) {
            // 【修复 20261017】DB.getProjects 走 /api/db/*，遇 _db_lock 长持锁（历史实测 32~44s）回调永远不来 → 面板永久转圈。
            // 加 4 秒超时兜底：超时不再等 DB，直接回"我的电脑"主页并提示，保证面板永不假死。
            var _rootTimedOut = false;
            var _rootTimer = setTimeout(function() {
                _rootTimedOut = true;
                if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show('项目列表加载超时（后台忙），已返回主页，请稍后重试', 'warn');
                self._renderShellHome();
            }, 4000);
            DB.getProjects().then(function(res) {
                if (_rootTimedOut) return;
                clearTimeout(_rootTimer);
                var items = (res && res.ok && res.data) ? res.data : [], found = null;
                for (var j = 0; j < items.length; j++) {
                    if (String(items[j].id) === String(self._ftProjId)) { found = items[j]; break; }
                }
                done(found);
            }).catch(function() { if (!_rootTimedOut) { clearTimeout(_rootTimer); done(null); } });
        } else done(null);
    },

    // ===== 数据加载（统一走 /api/fs/browse，简单可靠）=====
    _loadDirData: function(dirPath, cb) {
        var self = this;
        var key = self._norm(dirPath);
        if (!key) { cb(null, '无路径'); return; }
        var staleUsed = false;
        if (self._ftDirCache[key]) {
            var _cached = self._ftDirCache[key];
            var _now = Date.now();
            if (_cached._ts && (_now - _cached._ts) < 60000) { cb(_cached); return; }  // 【提速】缓存 60 秒内直接命中（原 2 秒，几乎每次都等网络往返，是打开文件夹慢的主因）；刷新按钮/钉住切换会清缓存强制重取
            // 过期缓存：先用旧数据立即渲染（不等待网络），后台再拉新
            staleUsed = true;
            self._lastStaleData = _cached;
            cb(_cached, null, true);
        }
        var url = '/api/fs/browse?path=' + encodeURIComponent(key);
        var _ddTimedOut = false;
        var _ddAbort = null;
        try { _ddAbort = new AbortController(); } catch (eAbort) {}
        // 【5.6.1 修复·误报"无法打开"】旧逻辑 3 秒硬超时+中止：
        // AI 流式输出期间主线程/连接池紧张（fps 曾实测 4~9），3 秒内响应常被
        // 主线程长任务推迟处理 → 定时器先触发 → 误报"目录读取超时（磁盘/后台忙）"，
        // 而外部 curl 实测同一接口仅 2~3ms（服务端并不慢）。
        // 改为渐进式：10 秒软超时只解除在途防抖（允许用户重试），请求继续等、
        // 响应晚到仍正常渲染不报错；30 秒硬超时才真正中止并报错。
        var _ddSoftTimer = setTimeout(function() {
            self._ftExpandPending[key] = false;   // 允许用户立刻重试，不被在途防抖卡住
        }, 10000);
        var _ddTimer = setTimeout(function() {
            _ddTimedOut = true;
            try { if (_ddAbort) _ddAbort.abort(); } catch (e2) {}
            self._ftExpandPending[key] = false;
            cb(null, '目录读取超时（后台持续繁忙 30 秒），请稍后重试或刷新页面');
        }, 30000);
        fetch(url, { cache: 'no-store', signal: _ddAbort ? _ddAbort.signal : undefined })
            .then(function(r) { return r.json(); })
            .then(function(data) {
                if (_ddTimedOut) return;
                clearTimeout(_ddSoftTimer);
                clearTimeout(_ddTimer);
                if (data && data.ok) {
                    data._ts = Date.now();
                    self._ftDirCache[key] = data;
                    // 服务器返回的 realpath 可能与请求 key 不一致（大小写/短路径），双 key 缓存避免查不到
                    var rp = self._norm(data.path);
                    if (rp && rp !== key) self._ftDirCache[rp] = data;
                    // stale=true 表示刚才已用旧缓存渲染过：只有内容有变化时才重渲染，避免多余重绘
                    if (staleUsed) {
                        try {
                            var oldData = Array.isArray(self._lastStaleData) ? null : self._lastStaleData;
                            var same = oldData && oldData.total_files === data.total_files
                                && (oldData.files || []).length === (data.files || []).length
                                && (oldData.dirs || []).length === (data.dirs || []).length;
                            if (same) return;
                        } catch (eCmp) {}
                    }
                    cb(data);
                }
                else if (!staleUsed) cb(null, (data && data.error) || '加载失败');
            })
            .catch(function(err) {
                if (!_ddTimedOut) {
                    clearTimeout(_ddSoftTimer);
                    clearTimeout(_ddTimer);
                    // AbortError 是超时主动中止，静默处理（超时回调已报过错误）
                    if (String(err && err.name) === 'AbortError') return;
                    if (!staleUsed) cb(null, String(err));
                }
            });
    },

    // ===== 追加加载下一页文件（加载更多）=====
    _ftLoadMore: function() {
        var self = this;
        var key = self._norm(self._ftCwd);
        var data = self._ftDirCache[key];
        if (!data || !data.has_more || self._ftLoadingMore) return;
        self._ftLoadingMore = true;
        var offset = (data.files || []).length;
        var url = '/api/fs/browse?path=' + encodeURIComponent(key) + '&offset=' + offset + '&limit=' + (data.limit || 500);
        fetch(url, { cache: 'no-store' })
            .then(function(r) { return r.json(); })
            .then(function(nd) {
                self._ftLoadingMore = false;
                if (nd && nd.ok) {
                    var existing = {};
                    (data.files || []).forEach(function(f) { existing[f.path] = true; });
                    (nd.files || []).forEach(function(f) { if (!existing[f.path]) data.files.push(f); });
                    data.total_files = nd.total_files;
                    data.has_more = nd.has_more;
                    data.limit = nd.limit;
                    data._ts = Date.now();
                    self._renderThumbs();
                }
            })
            .catch(function() { self._ftLoadingMore = false; });
    },

    // ===== 导航 =====
    _navigate: function(dirPath, opts) {
        var self = this;
        opts = opts || {};
        var key = self._norm(dirPath);
        if (!key) { self._renderShellHome(); return; }
        self._loadDirData(key, function(data, err) {
            if (err || !data) {
                // 【5.4.6】目录不存在且为某项目/钉住项的 folder_path：自动清理死项目
                if (err && /不存在|not (?:exist|found)/i.test(String(err))) {
                    var isPin = false;
                    try { isPin = self._getPins().some(function(x) { return self._norm(x) === key; }); } catch (e) {}
                    var isProj = false;
                    try {
                        isProj = ((Store.data && Store.data.projects) || []).some(function(pp) { return self._norm(pp.folder_path || '') === key; })
                            || (self._projAllProjects || []).some(function(pp) { return self._norm(pp.folder_path || '') === key; });
                    } catch (e) {}
                    if (isPin || isProj) { self._removeDeadProject(key); return; }
                }
                if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show('无法打开: ' + (err || key), 'error');
                return;
            }
            self._ftCwd = data.path || key;
            try { localStorage.setItem('ft_last_cwd', self._norm(self._ftCwd)); } catch (e) {}
            // 5.0.7 记忆增强：浏览位置同步持久化到 user_settings.json，重启后仍记住
            try { if (typeof UserSettings !== 'undefined' && UserSettings.set) UserSettings.set('ft_last_cwd', self._norm(self._ftCwd)); } catch (e) {}
            if (!self._ftRoot || !self._isUnderRoot(self._ftCwd)) self._ftRoot = self._norm(self._ftCwd);
            if (!opts.noHist) self._histPush(self._ftCwd);
            self._ftExpanded[self._norm(self._ftCwd)] = true;   // 进入的目录自动展开
            self._expandAncestors(self._ftCwd);                 // 展开祖先链，保证当前目录在持久树中可见
            self._renderTree();
            self._renderThumbs();
            self._updatePathbar();
            self._updatePinBtn();
            // 【真懒加载 2026-11-30】空闲预热已收敛为纯轻 JSON（函数内 8 张缩略图预热段已删）：
            // 缩略图预热会占满后端 Pillow 压缩信号量（并发4）、挤占树展开/浏览的真请求 → 已删；
            // 仅保留 12 个子目录数据预取（不碰 Pillow、防重+缓存守卫），树展开继续吃到缓存秒开。
            self._ftIdlePrefetchAround(self._ftCwd);
            // 【5.6.1 修复·项目来回切换】浏览目录联动项目图标：
            // 显式切换活动项目后的 1.5 秒内，禁止 _autoSwitchProjectByCwd 自动抢切，
            // 否则祖先级/盘符级项目按"cwd 在 folder_path 之下"匹配，刚点的新项目马上被切回旧项目。
            // 【5.6.5 修复·浏览不再抢切项目】浏览目录纯浏览，不自动切换活动项目。
            // 旧行为按「cwd 落在某项目 folder_path 之下」自动抢切（祖先/盘符级项目会命中一切子目录），
            // 项目切换又联动文件树导航回项目根 → 表现为「无法选择别的文件夹/默认路径无法脱离」。
            self._syncProjectFolder();
        });
    },

    // 浏览目录 → 自动切换活动项目（仅当命中钉住项且已关联项目时）
    _autoSwitchProjectByCwd: function() {
        var self = this;
        if (!self._ftCwd) return;
        // 防循环：由本函数触发的导航不再重复判定
        if (self._autoSwitchBusy) return;
        var cur = self._currentPinOf();
        if (!cur) return;
        // 两张项目表都查：浏览目录位于某项目 folder_path 之下（含相等）即命中，
        // 多个命中时取路径最长（最具体）的项目。【修复】原来要求完全相等，
        // 浏览到项目子目录或仅选中文件时不会切换当前项目。
        var hit = null;
        var lists = [];
        if (Store.data && Store.data.projects) lists.push(Store.data.projects);
        if (self._projAllProjects && self._projAllProjects.length) lists.push(self._projAllProjects);
        var cwdN = self._norm(self._ftCwd || '').toLowerCase();
        for (var li = 0; li < lists.length; li++) {
            var lst = lists[li];
            for (var i = 0; i < lst.length; i++) {
                var fp = self._norm(lst[i].folder_path || '');
                if (!fp) continue;
                var fpN = fp.toLowerCase();
                var isUnder = (cwdN === fpN) || (cwdN.indexOf(fpN + '\\') === 0);
                if (isUnder && (!hit || fp.length > self._norm(hit.folder_path || '').length)) { hit = lst[i]; }
            }
        }
        if (!hit || !hit.id) return;   // 未关联项目的钉住目录：不切换（保持现状）
        var apid = (App.activeProject && App.activeProject.id) || '';
        if (String(apid) === String(hit.id)) return;   // 已是当前项目
        self._autoSwitchBusy = true;
        try {
            if (typeof App.setActiveProjectUnified === 'function') {
                App.setActiveProjectUnified(hit.id, hit.name || '');
            } else {
                App.activeProject = { id: hit.id, name: hit.name || '' };
                if (typeof App.emitProjectChange === 'function') App.emitProjectChange();
            }
            self._ftProjId = hit.id;
            self._ftProjName = hit.name || '';
        } finally {
            setTimeout(function(){ self._autoSwitchBusy = false; }, 0);
        }
    },

    _ftUp: function() {
        var self = this;
        var norm = self._norm(self._ftCwd);
        if (!norm) { self._renderShellHome(); return; }
        var noDrive = norm.replace(/^[a-zA-Z]:/, '');
        if (!noDrive || noDrive === '\\') { self._renderShellHome(); return; }
        var parent = norm.replace(/\\[^\\]+$/, '');
        if (/^[a-zA-Z]:$/.test(parent)) parent += '\\';
        self._navigate(parent);
    },

    _isUnderRoot: function(p) {
        if (!this._ftRoot || !p) return false;
        var r = this._norm(this._ftRoot).toLowerCase(), q = this._norm(p).toLowerCase();
        return q === r || q.indexOf(r + '\\') === 0;
    },

    // ===== 树展开/收起 =====
    _expandAncestors: function(dirPath) {
        // 逐级展开祖先（【5.7.0 修复】止步于文件树根 _ftRoot，不再一路预取到盘符根：
        // 之前浏览深层目录会逐级请求 /api/fs/browse 一直打到 F:\ 根目录（文件巨多），是面板巨卡的主因之一）
        var self = this;
        var key = self._norm(dirPath);
        var rootN = self._ftRoot ? self._norm(self._ftRoot).toLowerCase() : '';
        var noDrive = key.replace(/^[a-zA-Z]:/, '');
        var parts = noDrive.split('\\').filter(function(s) { return s !== ''; });
        var acc = key.slice(0, 2);
        // 【性能修复 5.6.2】不再把盘符根（F:\）和根外祖先标记为"展开"：
        // 之前 F:\ 被标记展开后，树会渲染 F 盘顶层全部目录（几百个节点）+ 逐个请求，
        // 是"打开项目文件夹要 20 秒、切目录没反应"的主因。
        // 祖先链只在文件树根 _ftRoot 之内展开（预取数据），根外一律不动，
        // 当前目录的定位由缩略图区 + 面包屑完成，不依赖树展开。
        for (var i = 0; i < parts.length; i++) {
            acc += (acc.slice(-1) === '\\' ? '' : '\\') + parts[i];
            var load = acc;
            var loadN = self._norm(load).toLowerCase();
            // 【防御加固 5.6.3】_ftRoot 异常为空时不做任何展开/预取（守卫失效会退回旧行为、再次拖垮性能）
            var beyondRoot = !rootN || (loadN !== rootN && loadN.indexOf(rootN + '\\') !== 0);
            if (beyondRoot) continue;  // 根之外：不标记展开、不预取
            this._loadDirData(load, function() {});   // 预取，渲染树时直接命中缓存
            this._ftExpanded[load] = true;
        }
    },
    // 【5.6.4 修复·点击展不开/卡顿】树展开与收起全部走局部 DOM 更新（不再全量重绘整棵树）。
    // 旧行为：每次展开都 rAF 全量 innerHTML 重绘（树大时数百节点重建 + 逐个请求），既卡又慢；
    // 且缓存 2 秒过期后每次点击都要等一轮网络往返，体感"点了没反应/展不开"。
    // 新行为：树视图与缩略图视图完全解耦——点击节点只改树自己的 DOM，不碰缩略图区；
    // 有缓存立即同步展开（<1ms），无缓存才请求，回调后局部插入子节点。
    _ftInsertChildren: function(key, data) {
        // 局部插入：在 .ft-node[data-path=key] 后面插入 .ft-children，更新箭头
        var tree = document.getElementById('ftTree');
        if (!tree) return false;
        var sel = '.ft-node[data-path="' + key.replace(/\\/g, '\\\\').replace(/"/g, '\\"') + '"]';
        var node = tree.querySelector(sel);
        if (!node) return false;   // 节点不在树上（比如父级已收起），退回全量渲染
        // 移除旧的子容器（含"加载中"占位）
        var sib = node.nextElementSibling;
        if (sib && sib.classList && sib.classList.contains('ft-children')) sib.remove();
        var depth = 1;
        var pl = parseInt((node.style.paddingLeft || '0').replace('px', ''), 10);
        if (pl > 0) depth = Math.round(pl / 16);
        var frag = document.createElement('div');
        frag.innerHTML = this._renderTreeLevel(key, depth + 1);
        var kids = frag.firstChild;
        if (kids) node.parentNode.insertBefore(kids, node.nextSibling);
        var ar = node.querySelector('.ft-arrow');
        if (ar) ar.textContent = '▼';
        return true;
    },
    _onTreeNodeClick: function(dirPath) {
        var self = this;
        // 【5.6.1 防御加固】展开在途标记兜底初始化：历史版本该属性未声明，
        // 老页面/热更新时序下对象字面量可能未生效，绝不让他再炸掉整个点击处理器
        if (!self._ftExpandPending) self._ftExpandPending = {};
        var key = self._norm(dirPath);
        var tree = document.getElementById('ftTree');
        var sel = '.ft-node[data-path="' + key.replace(/\\/g, '\\\\').replace(/"/g, '\\"') + '"]';
        var node = tree ? tree.querySelector(sel) : null;
        // ===== 收起：局部移除子容器，立即生效 =====
        if (self._ftExpanded[key]) {
            delete self._ftExpanded[key];
            delete self._ftExpandPending[key];
            if (node) {
                var sib = node.nextElementSibling;
                if (sib && sib.classList && sib.classList.contains('ft-children')) sib.remove();
                var ar = node.querySelector('.ft-arrow');
                if (ar) ar.textContent = '▶';
            } else {
                self._renderTree();
            }
            return;
        }
        // ===== 展开 =====
        // 在途防抖：同一目录的加载已在进行中，忽略重复点击（防连点抖动/双重渲染）
        if (self._ftExpandPending[key]) return;
        // 有缓存：立即同步展开（树视图不依赖 2 秒缓存时效，浏览位置数据由缩略图区自己刷新）
        var cached = self._ftDirCache[key];
        if (cached) {
            self._ftExpanded[key] = true;
            if (!self._ftInsertChildren(key, cached)) self._renderTree();
            return;
        }
        // 无缓存：显示加载占位 → 请求 → 局部插入
        self._ftExpanded[key] = true;   // 先置展开态：请求回来前用户若再点击走"收起"分支会清掉
        self._ftExpandPending[key] = true;
        if (node) {
            // 【试验性修复 5.6.4】点击瞬间立即反馈：箭头转加载态+节点高亮，避免"点了没反应"体感
            try {
                var arNow = node.querySelector('.ft-arrow');
                if (arNow) arNow.textContent = '⏳';
                node.classList.add('ft-node-loading');
            } catch (eAr) {}
            var ph = document.createElement('div');
            ph.className = 'ft-children';
            ph.innerHTML = '<div class="ft-node ft-loading-node" style="padding-left:32px">⏳ 加载中…</div>';
            node.parentNode.insertBefore(ph, node.nextSibling);
        }
        self._loadDirData(key, function(data, err) {
            delete self._ftExpandPending[key];
            // 【5.6.4】无论成败，先还原节点加载态
            try {
                var arEnd = node ? node.querySelector('.ft-arrow') : null;
                if (arEnd && arEnd.textContent === '⏳') arEnd.textContent = '▶';
                if (node) node.classList.remove('ft-node-loading');
            } catch (eR) {}
            if (!data) {
                if (node) { var s = node.nextElementSibling; if (s && s.classList && s.classList.contains('ft-children')) s.remove(); }
                if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show('无法展开: ' + err, 'error');
                return;
            }
            if (!self._ftExpanded[key]) return;   // 用户已抢先收起
            if (!self._ftInsertChildren(key, data)) self._renderTree();
        });
    },

    // ===== 渲染骨架：顶部一排 + 下面两列 =====
    _renderShell: function() {
        var panel = document.getElementById('ftPanel');
        if (!panel) return;
        var self = this;
        var header = panel.querySelector('.ft-header');
        var body = panel.querySelector('.ft-body');
        if (header) {
            header.style.display = 'flex';
            header.style.justifyContent = 'flex-start';
            header.style.padding = '6px 8px';
            header.innerHTML =
                '<button class="ft-nav-btn" id="ftBackBtn" title="后退">' + this._svgIcon('back') + '</button>' +
                '<button class="ft-nav-btn" id="ftFwdBtn" title="前进">' + this._svgIcon('fwd') + '</button>' +
                '<button class="ft-nav-btn" id="ftUpBtn" title="向上">' + this._svgIcon('up') + '</button>' +
                '<button class="ft-nav-btn" id="ftPinBtn" title="钉住当前路径">' + this._svgIcon('pin') + '</button>' +
                '<button class="ft-nav-btn" id="ftRefreshBtn" title="刷新">' + this._svgIcon('refresh') + '</button>' +
                '<span class="ft-breadcrumb" id="ftBreadcrumb"></span>' +
                '<span style="flex:1"></span>' +
                /* 【2026-11-19 用户要求】录音/录像入口已移至 i无限面板（i录音/i录像），文件树不再显示 */
                '<button class="ft-nav-btn" id="ftCloseBtn" title="关闭">' + this._svgIcon('close') + '</button>';
        }
        if (!body) return;
        body.innerHTML =
            '<div class="ft-cols">' +
                '<div class="ft-tree" id="ftTree"></div>' +
                '<div class="ft-splitter" id="ftSplitter" title="拖拽调整左右宽度"></div>' +
                '<div class="ft-thumbs" id="ftThumbs"></div>' +
            '</div>' +
            '<div class="ft-resizer" id="ftResizer" title="拖拽调整面板宽度"></div>';
        var closeBtnEl = document.getElementById('ftCloseBtn');
        if (closeBtnEl) closeBtnEl.onclick = function() { self.closeFileTreePanel(); };
        document.getElementById('ftBackBtn').onclick = function() { self._ftBack(); };
        document.getElementById('ftFwdBtn').onclick = function() { self._ftForward(); };
        document.getElementById('ftUpBtn').onclick = function() { self._ftUp(); };
        document.getElementById('ftRefreshBtn').onclick = function() {
            // 【修复】刷新时清空当前目录及所有子目录的缓存，否则新建/删除的文件夹在树里不会更新
            try {
                var cur = self._norm(self._ftCwd);
                if (cur) {
                    var lowerCur = cur.toLowerCase().replace(/\\+$/, '');
                    var prefix = lowerCur + '\\';
                    Object.keys(self._ftDirCache).forEach(function(k) {
                        var lk = k.toLowerCase().replace(/\\+$/, '');
                        if (lk === lowerCur || lk.indexOf(prefix) === 0) delete self._ftDirCache[k];
                    });
                }
            } catch (e) {}
            self._navigate(self._ftCwd, { noHist: true });
        };
        document.getElementById('ftPinBtn').onclick = function() { self._togglePin(); };


        var recBtn = document.getElementById('ftRecordBtn');
        if (recBtn) {
            recBtn.onclick = function() { App.toggleRecord(); };
            recBtn.oncontextmenu = function(e) { e.preventDefault(); App.showRecordMenu(e, 'audio'); };
        }
        var srBtn = document.getElementById('ftScreenRecBtn');
        if (srBtn) {
            srBtn.onclick = function() { App.toggleScreenRecord(); };
        // 页面加载时从服务端同步录屏状态（所有项目/缩略图统一）
        setTimeout(function() { App._syncSrStateFromServer(); }, 800);
            srBtn.oncontextmenu = function(e) { e.preventDefault(); App.showRecordMenu(e, 'screen'); };
        }
        self._initDrag();
        self._applyLayout();
        self._updateNavBtns();
        self._updatePathbar();
        self._updatePinBtn();
        // 【性能优化】缩略图区延后一帧渲染：面板骨架先落地、打开动画先走，避免打开瞬间树+缩略图同步渲染卡住主线程
        if (!self._ftThumbsDeferred && self._ftCwd) {
            self._ftThumbsDeferred = true;
            requestAnimationFrame(function() {
                self._ftThumbsDeferred = false;
                if (self._ftPanelOpen) self._renderThumbs();
            });
        }
    },

    // ===== 路径栏（类 Windows：面包屑 + 点击进入可编辑模式）=====
    _updatePathbar: function() {
        var self = this;
        var crumb = document.getElementById('ftBreadcrumb');
        if (!crumb) return;
        var cwd = self._ftCwd || '';
        if (!cwd) { crumb.innerHTML = '<span class="ft-crumb-dim">🖥 我的电脑</span>'; self._bindPathbarEdit(crumb); return; }
        var parts = self._norm(cwd).split('\\').filter(function(s) { return s !== ''; });
        var acc = '', html = '';
        parts.forEach(function(p, i) {
            acc = (i === 0) ? (p + '\\') : (acc + p + (i < parts.length - 1 ? '\\' : ''));
            var isLast = (i === parts.length - 1);
            html += '<span class="ft-crumb' + (isLast ? ' ft-crumb-last' : '') + '" data-path="' + self._esq(acc) + '" title="点击跳转 / 展开子目录">' + self._esq(p) + '</span>';
            if (!isLast) html += '<span class="ft-crumb-sep">›</span>';
        });
        html += '<span class="ft-pathbar-edit-hint" id="ftEditHint" title="点击输入/粘贴路径">' + this._svgIcon('edit') + '</span>';
        crumb.innerHTML = html;
        crumb.querySelectorAll('.ft-crumb').forEach(function(c) {
            c.onclick = function(e) {
                e.stopPropagation();
                // 点最后一节 = 进入编辑模式；点其他节 = 跳转
                if (c.classList.contains('ft-crumb-last')) { self._pathbarEditMode(crumb, cwd); return; }
                self._navigate(c.getAttribute('data-path'));
            };
            if (!c.classList.contains('ft-crumb-last')) {
                c.oncontextmenu = function(e) { // 右键：展开子目录下拉
                    e.preventDefault(); e.stopPropagation();
                    self._crumbDropdown(c, c.getAttribute('data-path'));
                };
                c.ondblclick = function(e) { e.preventDefault(); self._crumbDropdown(c, c.getAttribute('data-path')); };
            }
        });
        self._bindPathbarEdit(crumb);
    },

    // 路径栏编辑模式：整条路径变成输入框，可复制粘贴，回车跳转
    _pathbarEditMode: function(crumb, path) {
        var self = this;
        crumb.innerHTML = '<input class="ft-crumb-input ft-crumb-input-full" id="ftCrumbInput" spellcheck="false" />';
        var inp = document.getElementById('ftCrumbInput');
        inp.value = path || '';
        inp.focus();
        inp.select();
        var commit = function() {
            var v = inp.value.trim();
            if (v) self._navigate(v); else self._updatePathbar();
        };
        inp.onkeydown = function(e) {
            if (e.key === 'Enter') commit();
            else if (e.key === 'Escape') self._updatePathbar();
        };
        inp.onblur = function() { setTimeout(function() { self._updatePathbar(); }, 150); };
    },

    _bindPathbarEdit: function(crumb) {
        var self = this;
        crumb.ondblclick = function() { self._pathbarEditMode(crumb, self._ftCwd || ''); };
        var hint = crumb.querySelector('.ft-pathbar-edit-hint');
        if (hint) hint.onclick = function(e) { e.stopPropagation(); self._pathbarEditMode(crumb, self._ftCwd || ''); };
    },

    // 面包屑节点子目录下拉
    _crumbDropdown: function(anchor, path) {
        var self = this;
        document.querySelectorAll('.ft-crumb-menu').forEach(function(m) { m.remove(); });
        var menu = document.createElement('div');
        menu.className = 'ft-crumb-menu';
        menu.innerHTML = '<div class="ft-crumb-menu-item ft-crumb-menu-dim">加载中...</div>';
        document.body.appendChild(menu);
        var r = anchor.getBoundingClientRect();
        menu.style.left = Math.min(r.left, window.innerWidth - 240) + 'px';
        menu.style.top = (r.bottom + 4) + 'px';
        var close = function() { menu.remove(); document.removeEventListener('click', close, true); window.removeEventListener('resize', close); };
        setTimeout(function() { document.addEventListener('click', close, true); }, 0);
        window.addEventListener('resize', close);
        fetch('/api/fs/browse?path=' + encodeURIComponent(path), { cache: 'no-store' })
            .then(function(rsp) { return rsp.json(); })
            .then(function(d) {
                var dirs = ((d && (d.dirs || d.items || d.children)) || []).filter(function(x) { return x.is_dir !== false && x.isDir !== false; });
                if (!dirs.length) { menu.innerHTML = '<div class="ft-crumb-menu-item ft-crumb-menu-dim">（无子文件夹）</div>'; return; }
                menu.innerHTML = dirs.map(function(x) {
                    var p = x.path || (path.replace(/[\\\/]+$/, '') + '\\' + (x.name || x));
                    var n = x.name || x;
                    return '<div class="ft-crumb-menu-item" data-path="' + self._esq(p) + '">📁 ' + self._esq(n) + '</div>';
                }).join('');
                menu.querySelectorAll('.ft-crumb-menu-item[data-path]').forEach(function(it) {
                    it.onclick = function(e) { e.stopPropagation(); close(); self._navigate(it.getAttribute('data-path')); };
                });
            })
            .catch(function() { menu.innerHTML = '<div class="ft-crumb-menu-item ft-crumb-menu-dim">加载失败</div>'; });
    },

    // ===== 我的主页（磁盘 + 快捷目录）=====
    _ftShellData: null,
    _renderShellHome: function() {
        var self = this;
        self._ftCwd = '';
        if (!self._ftProjId && self._getPin()) self._ftRoot = self._norm(self._getPin());
        self._renderShell();
        var tree = document.getElementById('ftTree');
        var build = function() {
            var d = self._ftShellData;
            var html = self._sidebarHtml();
            html += '<div class="ft-home-title">💾 本地磁盘</div>';
            (d.drives || []).forEach(function(x) {
                html += '<div class="ft-node" data-path="' + self._esq(x.path) + '"><span class="ft-arrow"></span><span class="ft-icon">💾</span><span class="ft-label">' + self._esq(x.name) + '</span></div>';
            });
            tree.innerHTML = html;
            self._bindSidebar(tree);
            tree.querySelectorAll('.ft-node').forEach(function(node) {
                // 钉住项（我的项目）由 _bindSidebar 内的 click→_activatePinProject 处理切换，
                // 此处跳过，避免点击钉住项目时 _navigate 与 _activatePinProject 双触发。
                if (node.classList.contains('ft-pin-node')) return;
                node.onclick = function(e) {
                    e.stopPropagation();
                    self._navigate(node.getAttribute('data-path'));
                };
            });
        };
        if (self._ftShellData) build();
        else {
            fetch('/api/fs/browse', { cache: 'no-store' })
                .then(function(r) { return r.json(); })
                .then(function(d) { if (d && d.ok) { self._ftShellData = d; build(); } })
                .catch(function() { if (tree) tree.innerHTML = '<div class="ft-empty">加载磁盘失败</div>'; });
        }
        var box = document.getElementById('ftThumbs');
        if (box) box.innerHTML = '<div class="ft-empty">选择左侧目录浏览文件</div>';
        self._updatePathbar();
    },

    _rootNameOf: function(p) {
        var r = this._norm(p);
        var m = r.match(/[^\\]+$/);
        return m ? m[0] : r;
    },

    // ===== 渲染目录树（持久树：永远显示 我的电脑 + 所有盘符，可逐级展开，不随浏览位置消失）=====
    // 【性能优化】rAF 合帧防抖：同一帧内多次调用只渲染一次（_expandAncestors 预取回调等不再叠加全量重绘）
    _renderTree: function() {
        var self = this;
        if (self._ftRenderPending) return;
        self._ftRenderPending = true;
        requestAnimationFrame(function() {
            self._ftRenderPending = false;
            self._renderTreeNow();
        });
    },
    _renderTreeNow: function() {
        var tree = document.getElementById('ftTree');
        if (!tree) return;
        var self = this;
        var build = function() {
            var html = self._sidebarHtml();
            html += '<div class="ft-home-title">💾 本地磁盘</div>';
            var drives = (self._ftShellData && self._ftShellData.drives) || [];
            drives.forEach(function(x) {
                var dk = self._norm(x.path);
                var expanded = !!self._ftExpanded[dk];
                var active = self._norm(self._ftCwd) === dk;
                html += '<div class="ft-node' + (active ? ' ft-active' : '') + '" data-path="' + self._esq(dk) + '">' +
                    '<span class="ft-arrow">' + (expanded ? '▼' : '▶') + '</span>' +
                    '<span class="ft-icon">💾</span>' +
                    '<span class="ft-label">' + self._esq(x.name) + '</span></div>';
                html += self._renderTreeLevel(dk, 1);
            });
            tree.innerHTML = html;
            self._bindSidebar(tree);
            // 【性能优化】事件委托：树容器上绑一次 click，代替逐节点绑定（几百个节点时显著降低开销）
            if (!tree.__ftDelegated) {
                tree.__ftDelegated = true;
                tree.addEventListener('click', function(e) {
                    var del = e.target.closest('.ft-pin-del');
                    if (del) {  // 删除钉住按钮：单独处理（bindSidebar 里已绑，这里委托兜底，去重防双触发）
                        return;
                    }
                    var node = e.target.closest('.ft-node');
                    if (!node) return;
                    if (node.getAttribute('data-act') === 'mycomputer') return;
                    var p = node.getAttribute('data-path');
                    if (!p) return;
                    e.stopPropagation();
                    // 【修复收起】点击行内任意位置（含箭头、图标、标签）都 toggle 展开/收起；
                    // 仅双击标签区域才进入该目录浏览
                    self._onTreeNodeClick(p);
                });
                tree.addEventListener('dblclick', function(e) {
                    var node = e.target.closest('.ft-node');
                    if (!node) return;
                    if (node.getAttribute('data-act') === 'mycomputer') return;
                    // 【收口补强·审核#1】钉住项目项只用于切换活动项目，双击不应再走目录浏览 _navigate。
                    if (node.classList.contains('ft-pin-node')) return;
                    var p = node.getAttribute('data-path');
                    if (!p) return;
                    e.stopPropagation();
                    self._navigate(p);
                });
                // 【Windows 级秒开·悬停预取】悬停 120ms（防误扫）即静默预载该目录数据；
                // Windows 资源管理器同款：鼠标停上去的瞬间就开始准备，点击到达时数据已在缓存
                tree.addEventListener('mouseover', function(e) {
                    var node = e.target.closest('.ft-node');
                    if (!node || node.getAttribute('data-act') === 'mycomputer') return;
                    if (node.classList.contains('ft-pin-node')) return;
                    var p = node.getAttribute('data-path');
                    if (!p || p === self._ftLastHover) return;
                    self._ftLastHover = p;
                    if (self._ftHoverTimer != null) clearTimeout(self._ftHoverTimer);
                    self._ftHoverTimer = setTimeout(function() {
                        self._ftHoverTimer = null;
                        self._ftPrefetch(p);
                    }, 120);
                });
                tree.addEventListener('mouseleave', function() {
                    self._ftLastHover = null;
                    if (self._ftHoverTimer != null) { clearTimeout(self._ftHoverTimer); self._ftHoverTimer = null; }
                });
            }
        };
        // 首次：先拉取盘符/快捷目录数据，再渲染
        if (self._ftShellData) { build(); return; }
        fetch('/api/fs/browse', { cache: 'no-store' })
            .then(function(r) { return r.json(); })
            .then(function(d) { if (d && d.ok) { self._ftShellData = d; build(); } else build(); })
            .catch(function() { build(); });
    },

    _renderTreeLevel: function(dirPath, depth) {
        var self = this;
        var key = self._norm(dirPath);
        if (!self._ftExpanded[key]) return '';
        // 【性能修复 5.6.2】树最多展开 6 层，防止异常状态下渲染失控（深层浏览靠缩略图区+面包屑）
        if (depth > 6) return '';
        // 【性能优化】子层包一层 .ft-children 容器，收起时可整块移除（局部更新，不用全量重绘）
        var data = self._ftDirCache[key];
        if (!data) {
            self._loadDirData(key, function(d) { if (d) self._renderTree(); });
            return '<div class="ft-children"><div class="ft-node ft-loading-node" style="padding-left:' + (depth * 16) + 'px">⏳</div></div>';
        }
        var inner = '';
        (data.dirs || []).forEach(function(d) {
            var dk = self._norm(d.path);
            var expanded = !!self._ftExpanded[dk];
            var active = self._norm(self._ftCwd) === dk;
            inner += '<div class="ft-node' + (active ? ' ft-active' : '') + '" data-path="' + self._esq(dk) + '" style="padding-left:' + (depth * 16) + 'px">' +
                '<span class="ft-arrow">' + (expanded ? '▼' : '▶') + '</span>' +
                '<span class="ft-icon">📁</span>' +
                '<span class="ft-label" title="' + self._esq(dk) + '">' + self._esq(d.name) + '</span></div>';
            inner += self._renderTreeLevel(dk, depth + 1);
        });
        if (!(data.dirs || []).length) {
            inner += '<div class="ft-node ft-loading-node" style="padding-left:' + (depth * 16) + 'px">（无子目录）</div>';
        }
        return '<div class="ft-children">' + inner + '</div>';
    },

    // ===== 双击缩略图：图片在 ImageViewer 中打开（幻灯片）；文本文件轻量预览；其他类型不请求 /api/fs/file =====
    _TEXT_OPEN_EXTS: ['txt','md','log','py','js','json','html','css','xml','csv','ini','cfg','bat','sh','yml','yaml','sql','ts','bak'],
    _isTextFile: function(name) {
        var parts = String(name).toLowerCase().split('.');
        if (parts.length < 2) return false;
        var ext = parts.pop();
        if (ext === 'bak' && parts.length >= 2 && this._TEXT_OPEN_EXTS.indexOf(parts[parts.length - 1]) >= 0) return true;
        return this._TEXT_OPEN_EXTS.indexOf(ext) >= 0;
    },
    _openTextPreview: function(path, name) {
        var self = this;
        // 路由到工作台多标签查看器（md 渲染 / 代码高亮 / 多文件标签）；不可用时回退旧单文件弹窗
        try {
            if (window.WBFileViewer && typeof window.WBFileViewer.open === 'function') {
                window.WBFileViewer.open(path, name);
                return;
            }
        } catch (e) { /* 回退到旧逻辑 */ }
        fetch('/api/fs/text?path=' + encodeURIComponent(path)).then(function(r) {
            if (!r.ok) throw new Error('HTTP ' + r.status);
            return r.json();
        }).then(function(j) {
            var text = (j && j.text) || '';
            var realPath = (j && j.path) || path;
            var old = document.getElementById('ftTextPreviewMask');
            if (old) old.remove();
            var mask = document.createElement('div');
            mask.id = 'ftTextPreviewMask';
            mask.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.55);z-index:99999;display:flex;align-items:center;justify-content:center;';
            var box = document.createElement('div');
            box.style.cssText = 'background:#1e1e1e;color:#d4d4d4;border-radius:8px;width:min(1000px,92vw);height:min(760px,88vh);display:flex;flex-direction:column;box-shadow:0 8px 40px rgba(0,0,0,.5);overflow:hidden;';
            var head = document.createElement('div');
            head.style.cssText = 'padding:8px 14px;display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid #333;background:#252526;flex:none;';
            head.innerHTML = '<span style="font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">📄 ' + self._esq(name || path) + '</span>';
            var headRight = document.createElement('div');
            headRight.style.cssText = 'display:flex;align-items:center;gap:8px;';
            var status = document.createElement('span');
            status.style.cssText = 'font-size:11px;color:#888;';
            status.textContent = '';
            var saveBtn = document.createElement('button');
            saveBtn.textContent = '💾 保存 (Ctrl+S)';
            saveBtn.style.cssText = 'background:#0e639c;color:#fff;border:none;border-radius:4px;padding:4px 12px;font-size:12px;cursor:pointer;';
            var closeBtn = document.createElement('button');
            closeBtn.textContent = '✕';
            closeBtn.style.cssText = 'background:none;border:none;color:#aaa;font-size:16px;cursor:pointer;padding:0 6px;';
            closeBtn.onclick = function() { mask.remove(); document.removeEventListener('keydown', keyHandler); if (self._textPreview && self._textPreview.ta === ta) self._textPreview = null; };
            headRight.appendChild(status);
            headRight.appendChild(saveBtn);
            headRight.appendChild(closeBtn);
            head.appendChild(headRight);
            // ===== VSCode 风格编辑区：行号槽 + 透明 textarea 覆盖同步滚动 =====
            var body = document.createElement('div');
            body.style.cssText = 'flex:1;display:flex;overflow:hidden;position:relative;';
            var gutter = document.createElement('div');
            gutter.style.cssText = 'flex:none;width:52px;overflow:hidden;background:#1e1e1e;color:#858585;font:12px/1.55 Consolas,Monaco,monospace;text-align:right;padding:12px 8px 12px 0;user-select:none;border-right:1px solid #333;white-space:pre;';
            var editorWrap = document.createElement('div');
            editorWrap.style.cssText = 'flex:1;position:relative;overflow:hidden;';
            var ta = document.createElement('textarea');
            ta.value = text;
            ta.spellcheck = false;
            ta.wrap = 'off';
            ta.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;background:transparent;color:#d4d4d4;border:none;outline:none;resize:none;font:12px/1.55 Consolas,Monaco,monospace;padding:12px;white-space:pre;overflow:auto;tab-size:4;caret-color:#fff;';
            editorWrap.appendChild(ta);
            body.appendChild(gutter);
            body.appendChild(editorWrap);
            // 行号渲染 + 滚动同步
            var dirty = false; var origText = text;
            function renderGutter() {
                var lines = ta.value.split('\n').length;
                var nums = '';
                for (var i = 1; i <= lines; i++) nums += i + '\n';
                gutter.textContent = nums;
            }
            function syncScroll() { gutter.scrollTop = ta.scrollTop; }
            function markDirty() {
                if (!dirty && ta.value !== origText) { dirty = true; status.textContent = '● 未保存'; status.style.color = '#e2c08d'; }
                else if (dirty && ta.value === origText) { dirty = false; status.textContent = ''; }
            }
            ta.addEventListener('input', function() { renderGutter(); markDirty(); });
            ta.addEventListener('scroll', syncScroll);
            ta.addEventListener('keydown', function(e) {
                // Tab 缩进（选中行整体缩进 / 缩进选中内容）
                if (e.key === 'Tab') {
                    e.preventDefault();
                    var s = ta.selectionStart, en = ta.selectionEnd, v = ta.value;
                    if (s !== en && v.slice(s, en).indexOf('\n') >= 0) {
                        var ls = v.lastIndexOf('\n', s - 1) + 1;
                        var block = v.slice(ls, en);
                        var shifted = e.shiftKey
                            ? block.replace(/^ {1,4}/gm, '')
                            : block.replace(/^/gm, '    ');
                        ta.value = v.slice(0, ls) + shifted + v.slice(en);
                        ta.selectionStart = ls; ta.selectionEnd = ls + shifted.length;
                    } else {
                        ta.value = v.slice(0, s) + '    ' + v.slice(en);
                        ta.selectionStart = ta.selectionEnd = s + 4;
                    }
                    renderGutter(); markDirty();
                }
            });
            // ===== 保存 =====
            function doSave() {
                saveBtn.disabled = true;
                status.textContent = '保存中…'; status.style.color = '#888';
                fetch('/api/fs/text-save', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ path: realPath, text: ta.value })
                }).then(function(r) { return r.json(); }).then(function(d) {
                    saveBtn.disabled = false;
                    if (d && d.ok) {
                        origText = ta.value; dirty = false;
                        status.textContent = '✓ 已保存 ' + new Date().toLocaleTimeString();
                        status.style.color = '#89d185';
                        if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show('已保存: ' + (name || realPath), 'ok');
                        _origDoSaveDone();
                    } else {
                        status.textContent = '保存失败: ' + ((d && d.error) || '');
                        status.style.color = '#f48771';
                    }
                }).catch(function(err) {
                    saveBtn.disabled = false;
                    status.textContent = '保存失败: ' + err.message;
                    status.style.color = '#f48771';
                });
            }
            saveBtn.onclick = doSave;
            function keyHandler(e) {
                if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); doSave(); }
                if (e.key === 'Escape') { mask.remove(); document.removeEventListener('keydown', keyHandler); if (self._textPreview && self._textPreview.ta === ta) self._textPreview = null; }
            }
            document.addEventListener('keydown', keyHandler);
            renderGutter();
            // 【对话区联动】记录当前打开的文本预览，供 getProjectContext 读取框选内容
            self._textPreview = { path: realPath, name: name || realPath, ta: ta, origText: text };
            // 保存成功后同步：更新预览记录 + 通知文件树/缩略图刷新
            var _origDoSaveDone = function() {
                self._textPreview.origText = ta.value;
                try { document.dispatchEvent(new CustomEvent('fttextsaved', { detail: { path: realPath } })); } catch (e) {}
                try { if (typeof self._loadDirData === 'function' && self._ftCwd) self._loadDirData(self._ftCwd, function(d) { if (d) self._renderThumbs(); }); } catch (e) {}
            };
            box.appendChild(head);
            box.appendChild(body);
            mask.appendChild(box);
            mask.onclick = function(e) { if (e.target === mask) { mask.remove(); document.removeEventListener('keydown', keyHandler); if (self._textPreview && self._textPreview.ta === ta) self._textPreview = null; } };
            document.body.appendChild(mask);
            ta.focus();
        }).catch(function(err) {
            if (window.Toast && window.Toast.show) window.Toast.show('无法打开文件: ' + err.message, 'error');
            else _dlgAlert('无法打开文件: ' + err.message);
        });
    },
    _openThumbInViewer: function(path) {
        var self = this;
        // 非图片文件：不再请求 /api/fs/file（该接口对非图片返回 403）
        var name = String(path).split(/[\\/]/).pop() || '';
        if (!/\.(png|jpe?g|gif|bmp|webp|svg|ico|tiff?)$/i.test(name)) {
            if (self._isTextFile(name)) { self._openTextPreview(path, name); }
            // 视频：走图片查看器的视频播放通道（该查看器已支持 mp4/webm 等）
            else if (/\.(mp4|webm|ogv|ogg|mov|m4v|mkv|avi)$/i.test(name)) {
                if (window.ImageViewer && window.ImageViewer.show) {
                    window.ImageViewer.show('/api/fs/file?path=' + encodeURIComponent(path));
                    var title = document.querySelector('.iv-float-panel .iv-title');
                    if (title) title.textContent = '🎬 ' + name;
                }
            }
            // 【alpha 2026-12-05 文档处理攻坚二期】docx/xlsx/pptx 内置预览 + xls 老格式内置网格；doc 老格式暂走系统程序（在后级 else 兜底）
            else if (/\.(docx|xlsx|pptx|xls)$/i.test(name)) {
                (function () {
                    function _tryOpen() {
                        if (window.OfficeViewer && window.OfficeViewer.open) {
                            if (!window.OfficeViewer.open(path, name)) {
                                if (window.Toast && window.Toast.show) window.Toast.show('暂不支持预览该类型: ' + name, 'info');
                            }
                            return true;
                        }
                        return false;
                    }
                    if (_tryOpen()) return;
                    var s = document.createElement('script');
                    s.src = 'js/office-viewer.js?v=' + Date.now();
                    s.onload = function () { if (!_tryOpen()) { if (window.Toast && window.Toast.show) window.Toast.show('预览模块加载失败', 'error'); } };
                    s.onerror = function () {
                        if (window.Toast && window.Toast.show) window.Toast.show('预览模块加载失败，尝试系统程序打开…', 'info');
                        fetch('/api/fs/open?path=' + encodeURIComponent(path));
                    };
                    document.head.appendChild(s);
                })();
            }
            else if (window.Toast && window.Toast.show) window.Toast.show('暂不支持预览该类型: ' + name, 'info');
            return;
        }
        if (!window.ImageViewer || !window.ImageViewer.show) return;
        var norm = self._norm(self._ftCwd);
        var data = self._ftDirCache[norm];
        var list = [];
        var startIdx = 0;
        if (data && data.files && data.files.length) {
            data.files.forEach(function(f) {
                if (f.image) {
                    list.push({
                        url: '/api/fs/file?path=' + encodeURIComponent(f.path),
                        name: f.name
                    });
                }
            });
            for (var i = 0; i < list.length; i++) {
                if (list[i].url.indexOf(encodeURIComponent(path)) !== -1) { startIdx = i; break; }
            }
        }
        if (!list.length) {
            // 找不到列表（缓存缺失等）就单图打开
            window.ImageViewer.show('/api/fs/file?path=' + encodeURIComponent(path));
            return;
        }
        window.ImageViewer.setSlideList(list, startIdx);
        window.ImageViewer.show(list[startIdx].url);
        var title = document.querySelector('.iv-float-panel .iv-title');
        if (title) title.textContent = '🖼 ' + (list[startIdx].name || '') + '（' + (startIdx + 1) + '/' + list.length + '）';
    },

    // ===== 缩略图并发加载队列【5.1.3 优化】：同一时刻最多 4 张原图，
    // 防止大目录几百个原图请求挤爆浏览器连接池（同域仅 6 连接），把 /api/fs/browse 等接口一起堵死 =====
    _ftImgQueue: [],
    _ftImgActive: 0,
    // 缩略图地址：带 v=mtime 版本参数 → 文件更新后 URL 变化，配合后端图片长缓存，重开面板不重拉
    // 【5.2.5 优化】图片走 /api/fs/thumb 后端缩略图接口（服务端压缩到 512px 并磁盘缓存），
    // 大图原图不再整张下载；接口异常时由 onerror 自动回退原图地址
    _thumbSrc: function(f) {
        return '/api/fs/thumb?path=' + encodeURIComponent(f.path) + '&v=' + (f.mtime || 0);
    },
    _thumbFallbackSrc: function(f) {
        return '/api/fs/file?path=' + encodeURIComponent(f.path) + '&v=' + (f.mtime || 0);
    },
    _ftQueueImg: function(img, src, fallbackSrc) {
        if (!img || !src) return;
        img.removeAttribute('data-src');
        this._ftImgQueue.push({ img: img, src: src, fallbackSrc: fallbackSrc || '' });
        this._ftPumpImgs();
    },
    _ftPumpImgs: function() {
        var self = this;
        var run = function(job) {
            var img = job.img;
            if (!img || !img.isConnected) return;   // 已被重渲染替换掉，跳过
            self._ftImgActive++;
            img.onload = function() { self._ftImgActive--; self._ftPumpImgs(); };
            img.onerror = function() {
                self._ftImgActive--;
                // 【5.2.5 优化】缩略图接口失败（如老版本后端无 /api/fs/thumb）→ 回退原图地址重试一次
                if (job.fallbackSrc && job.src !== job.fallbackSrc) {
                    job.src = job.fallbackSrc;
                    img.src = job.src;
                    return;
                }
                try { img.parentNode.innerHTML = '🖼'; } catch (e) {}
                self._ftPumpImgs();
            };
            img.src = job.src;
        };
        while (self._ftImgActive < 4 && self._ftImgQueue.length) {
            run(self._ftImgQueue.shift());
        }
    },

    // ===== 渲染缩略图（右侧，与左侧联动）=====
    _renderThumbs: function() {
        var box = document.getElementById('ftThumbs');
        if (!box) return;
        var self = this;
        var data = self._ftDirCache[self._norm(self._ftCwd)];
        if (!data) {
            // 缓存 key 对不上（realpath 规整了大小写/短路径等）→ 主动加载后重渲染，避免永远卡在 ⏳
            box.innerHTML = '<div class="ft-empty">⏳</div>';
            var cwdKey = self._norm(self._ftCwd);
            if (cwdKey && !box.__retrying) {
                box.__retrying = true;
                self._loadDirData(self._ftCwd, function(d, err) {
                    box.__retrying = false;
                    if (d) self._renderThumbs();
                    else box.innerHTML = '<div class="ft-empty">加载失败: ' + self._esq(err || cwdKey) + '</div>';
                });
            } else if (!cwdKey) {
                box.innerHTML = '<div class="ft-empty">选择左侧目录浏览文件</div>';
            }
            return;
        }
        var files = data.files || [];
        var dirs = data.dirs || [];
        if (!files.length && !dirs.length) { box.innerHTML = '<div class="ft-empty">（当前目录没有文件）</div>'; return; }
        // 排序：cat=分类(类型分组) / name=名称 / date=日期
        var sortMode = self._ftSortMode || 'cat';
        var sorted = files.slice();
        var typeOrder = function(f) {
            var ext = (String(f.name).split('.').pop() || '').toLowerCase();
            if (f.image) return 0;
            if (['max','ms','obj','fbx','blend','ma','mb'].indexOf(ext) >= 0) return 1;
            if (['zip','rar','7z'].indexOf(ext) >= 0) return 2;
            return 3;
        };
        if (sortMode === 'name') sorted.sort(function(a, b) { return a.name.toLowerCase() < b.name.toLowerCase() ? -1 : 1; });
        else if (sortMode === 'date') sorted.sort(function(a, b) { return (b.mtime || 0) - (a.mtime || 0); });
        else { sorted.sort(function(a, b) { return typeOrder(a) - typeOrder(b) || (a.name.toLowerCase() < b.name.toLowerCase() ? -1 : 1); }); }
        var html = '';
        var dirCards = dirs.slice();
        dirCards.sort(function(a, b) { return a.name.toLowerCase() < b.name.toLowerCase() ? -1 : 1; });
        var bindDirCard = function(t) {
            var p = t.getAttribute('data-path');
            t.onclick = function(e) {
                e.preventDefault(); e.stopPropagation();
                self._ftSelected = {};
                self._persistSel();
                self._navigate(p);
            };
        };
        var dirRowsHtml = '';
        dirCards.forEach(function(d) {
            dirRowsHtml += '<div class="ft-file-row ft-dir-row" data-path="' + self._esq(d.path) + '" title="' + self._esq(d.name) + '">' +
                '<span class="ft-row-icon">📁</span>' +
                '<span class="ft-row-name">' + self._esq(d.name) + '</span>' +
                '<span class="ft-row-type">文件夹</span>' +
                '<span class="ft-row-size"></span>' +
                '<span class="ft-row-date"></span>' +
            '</div>';
        });
        if (self._ftViewMode === 'list') {
            html += '<div class="ft-file-list">' + dirRowsHtml;
            sorted.forEach(function(f) {
                var ext = (String(f.name).split('.').pop() || '').toUpperCase();
                var dt = f.mtime ? new Date(f.mtime) : null;
                var ds = dt ? (dt.getFullYear() + '-' + String(dt.getMonth() + 1).padStart(2, '0') + '-' + String(dt.getDate()).padStart(2, '0')) : '';
                var sz = f.size != null ? (f.size > 1048576 ? (f.size / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(f.size / 1024)) + ' KB') : '';
                html += '<div class="ft-file-row" data-path="' + self._esq(f.path) + '" title="' + self._esq(f.name) + '">' +
                    '<span class="ft-row-icon">' + (f.image ? '🖼' : self._extIcon(f.name)) + '</span>' +
                    '<span class="ft-row-name">' + self._esq(f.name) + '</span>' +
                    '<span class="ft-row-type">' + self._esq(ext || '-') + '</span>' +
                    '<span class="ft-row-size">' + sz + '</span>' +
                    '<span class="ft-row-date">' + ds + '</span>' +
                '</div>';
            });
            html += '</div>';
        } else {
            var dirCardsHtml = '';
            dirCards.forEach(function(d) {
                dirCardsHtml += '<div class="ft-thumb ft-dir-card" data-path="' + self._esq(d.path) + '" title="' + self._esq(d.name) + '">' +
                    '<div class="ft-thumb-img" style="display:flex;align-items:center;justify-content:center;font-size:34px;">📁</div>' +
                    '<div class="ft-thumb-name">' + self._esq(d.name) + '</div>' +
                '</div>';
            });
            html += '<div class="ft-thumbs-grid">' + dirCardsHtml;
            sorted.forEach(function(f) {
                var isImg = !!f.image;
                var isVid = /\.(mp4|webm|ogv|ogg|mov|m4v|mkv|avi)$/i.test(String(f.name));
                // 【5.1.3 优化】图片懒加载：先占位不请求，滚动接近视口才经并发队列拉取（见 _ftThumbObserver）
                html += '<div class="ft-thumb" data-path="' + self._esq(f.path) + '" title="' + self._esq(f.name) + '">' +
                    '<div class="ft-thumb-img">' +
                        (isImg
                            ? '<img data-src="' + self._esq(self._thumbSrc(f)) + '" decoding="async" alt="" />'
                            : (isVid
                                ? '<div class="ft-video-thumb" title="双击用查看器播放">🎬</div>'
                                : self._extIcon(f.name))) +
                    '</div>' +
                    '<div class="ft-thumb-name">' + self._esq(f.name) + '</div>' +
                '</div>';
            });
            html += '</div>';
        }
        self._ftImgQueue.length = 0;  // 【5.2.5 优化】重渲染前清空缩略图加载队列，快速切目录时不再排队拉旧目录的图
        box.innerHTML = '<div class="ft-thumbs-title">' +
            '<span>📁 ' + dirs.length + ' 个文件夹 · 📄 ' + files.length + ' 个文件' +
            '<span class="ft-sel-hint" id="ftSelHint">' + self._selCountText() + '</span></span>' +
            '<span class="ft-thumbs-tools">' +
                '<span class="ft-filter-wrap" style="position:relative;display:inline-flex;align-items:center">' +
                    '<span style="position:absolute;left:7px;display:flex;pointer-events:none;color:var(--text-secondary,#8a8b93)">' + self._svgIcon('filter') + '</span>' +
                    '<input class="ft-nav-btn" id="ftFilterInput" type="text" placeholder="过滤..." title="按名称过滤当前目录（实时）" style="width:120px;cursor:text;padding-left:26px" value="' + self._esq(self._ftFilterText || '') + '" />' +
                '</span>' +
                '<select class="ft-nav-btn" id="ftSortSel" title="排序方式" style="width:auto;cursor:pointer">' +
                    '<option value="cat">分类</option><option value="name">名称</option><option value="date">日期</option>' +
                '</select>' +
                '<button class="ft-nav-btn" id="ftViewBtn" title="缩略图/列表切换">' + ((self._ftViewMode === 'list') ? '🖼' : '🗂') + '</button>' +
            '</span></div>' + html +
            (data.has_more ? '<div class="ft-load-more" id="ftLoadMoreBtn" style="text-align:center;padding:10px;cursor:pointer;color:var(--accent,#4aa3ff);">' +
                '⬇ 加载更多（已显示 ' + (files.length) + ' / ' + (data.total_files || files.length) + ' 个文件）</div>' : '');
        var sortSel2 = document.getElementById('ftSortSel');
        if (sortSel2) {
            sortSel2.value = self._ftSortMode || 'cat';
            sortSel2.onchange = function() {
                self._ftSortMode = this.value;
                self._saveLayout({ sortMode: this.value });
                self._renderThumbs();
            };
        }
        var viewBtn2 = document.getElementById('ftViewBtn');
        if (viewBtn2) viewBtn2.onclick = function() {
            self._ftViewMode = (self._ftViewMode === 'list') ? 'thumb' : 'list';
            self._saveLayout({ viewMode: self._ftViewMode });
            this.textContent = (self._ftViewMode === 'list') ? '🖼' : '🗂';
            self._renderThumbs();
        };
        // 【5.2.5 优化】目录名实时过滤：DOM 级过滤，不重新拉数据、不重渲染，大目录也能即时过滤
        var filterInput2 = document.getElementById('ftFilterInput');
        if (filterInput2) {
            filterInput2.oninput = function() {
                self._ftFilterText = this.value;
                var kw = (this.value || '').trim().toLowerCase();
                box.querySelectorAll('.ft-thumb, .ft-file-row, .ft-dir-row, .ft-dir-card').forEach(function(t) {
                    var name = (t.getAttribute('title') || t.getAttribute('data-path') || '').toLowerCase();
                    t.style.display = (!kw || name.indexOf(kw) >= 0) ? '' : 'none';
                });
            };
        }
        var lmBtn = document.getElementById('ftLoadMoreBtn');
        if (lmBtn) {
            // 【真懒加载 2026-11-30】不再滚动到底自动加载：仅点击「加载更多」按钮才拉下一页（用户明确指令）
            if (self._ftLoadObserver) { try { self._ftLoadObserver.disconnect(); } catch (e) {} self._ftLoadObserver = null; }
            lmBtn.onclick = function() { self._ftLoadMore(); };
        }
        // 【5.1.3 优化】缩略图懒加载：进入视口附近的占位图才经并发队列加载原图
        if (self._ftThumbObserver) { try { self._ftThumbObserver.disconnect(); } catch (e) {} }
        self._ftThumbObserver = new IntersectionObserver(function(entries) {
            entries.forEach(function(en) {
                if (!en.isIntersecting) return;
                var img = en.target;
                self._ftThumbObserver.unobserve(img);
                self._ftQueueImg(img, img.getAttribute('data-src'));
            });
        }, { root: box, rootMargin: '80px' });   // 【真懒加载】400→80px：只加载真正接近视口的图，滚到才加载
        box.querySelectorAll('img[data-src]').forEach(function(img) { self._ftThumbObserver.observe(img); });
        box.querySelectorAll('.ft-dir-row, .ft-dir-card').forEach(bindDirCard);
        // 【5.6 性能修复】文件选中/双击不再逐元素绑 onclick（大目录 500+ 闭包拖慢渲染），
        // 改为 box 级事件委托，只绑一次；恢复选中态仍逐元素走一遍（只读 classList，无重排）
        box.querySelectorAll('.ft-thumb, .ft-file-row').forEach(function(t) {
            if (t.classList.contains('ft-dir-card')) return;
            var p = t.getAttribute('data-path');
            if (self._ftSelected[p]) t.classList.add('selected');
        });
        if (!box.__selDelegated) {
            box.__selDelegated = true;
            box.addEventListener('click', function(e) {
                var t = e.target.closest('.ft-thumb, .ft-file-row');
                if (!t || t.classList.contains('ft-dir-card')) return;
                var p = t.getAttribute('data-path');
                if (self._ftSelected[p] && !e.ctrlKey) { delete self._ftSelected[p]; }
                else { if (e.ctrlKey) self._ftSelected[p] = true; else { self._ftSelected = {}; self._ftSelected[p] = true; } }
                t.classList.toggle('selected', !!self._ftSelected[p]);
                self._persistSel();
                var hint = document.getElementById('ftSelHint');
                if (hint) hint.textContent = self._selCountText();
                try { localStorage.setItem('ft_last_selected', p); } catch (err) {}
                self._notifySelChange();
            });
            box.addEventListener('dblclick', function(e) {
                var t = e.target.closest('.ft-thumb, .ft-file-row');
                if (!t || t.classList.contains('ft-dir-card')) return;
                e.preventDefault(); e.stopPropagation();
                if (self._openThumbInViewer) self._openThumbInViewer(t.getAttribute('data-path'));
            });
        }
        self._initMarquee(box);
    },

    // ===== 缩略图橡皮筋框选（默认=替换 / Ctrl=加选 / Alt=减选 / Shift=加选）=====
    _initMarquee: function(box) {
        var self = this;
        if (box.__marqueeBound) return; box.__marqueeBound = true;
        var mar = document.createElement('div');
        mar.className = 'ft-marquee'; mar.style.display = 'none';
        box.appendChild(mar);
        var sx = 0, sy = 0, active = false, base = null;
        box.addEventListener('mousedown', function(e) {
            if (e.button !== 0) return;
            if (e.target.closest('.ft-thumb') || e.target.closest('.ft-file-row') || e.target.closest('.ft-marquee')) return;
            // innerHTML 重渲染会清掉 marquee 元素，先补回来（否则橡皮筋永远显示不出来）
            if (!mar.isConnected || mar.parentNode !== box) box.appendChild(mar);
            active = true; sx = e.clientX; sy = e.clientY;
            base = {}; // mousedown 时快照当前选中，加/减选基于此
            for (var k in self._ftSelected) if (self._ftSelected[k]) base[k] = true;
            var rect = box.getBoundingClientRect();
            mar.style.left = (sx - rect.left + box.scrollLeft) + 'px';
            mar.style.top = (sy - rect.top + box.scrollTop) + 'px';
            mar.style.width = '0'; mar.style.height = '0'; mar.style.display = 'block';
            e.preventDefault();
        });
        window.addEventListener('mousemove', function(e) {
            if (!active) return;
            // 【性能修复】用 rAF 合帧，避免高频 mousemove 每次都全量 getBoundingClientRect 导致卡顿
            if (self.__marqueeRaf) return;
            self.__marqueeRaf = requestAnimationFrame(function() { self.__marqueeRaf = null; _move(e); });
        });
        var _move = function(e) {
            if (!active) return;
            var x = Math.min(sx, e.clientX), y = Math.min(sy, e.clientY);
            var w = Math.abs(e.clientX - sx), h = Math.abs(e.clientY - sy);
            var rect = box.getBoundingClientRect();
            mar.style.left = (x - rect.left + box.scrollLeft) + 'px';
            mar.style.top = (y - rect.top + box.scrollTop) + 'px';
            mar.style.width = w + 'px'; mar.style.height = h + 'px';
            // 预览高亮（【性能修复】矩形缓存：每帧一次批量测量，之后直接用缓存判定，避免逐元素强制重排）
            var mr = mar.getBoundingClientRect();
            var items = box.querySelectorAll('.ft-thumb, .ft-file-row');
            if (!box.__marqueeRects || box.__marqueeRectsLen !== items.length) {
                box.__marqueeRects = [];
                items.forEach(function(t) { box.__marqueeRects.push({ t: t, r: t.getBoundingClientRect() }); });
                box.__marqueeRectsLen = items.length;
            }
            box.__marqueeRects.forEach(function(it) {
                var r = it.r;
                var hit = !(r.right < mr.left || r.left > mr.right || r.bottom < mr.top || r.top > mr.bottom);
                it.t.classList.toggle('marquee-preview', hit);
            });
        };
        window.addEventListener('mouseup', function(e) {
            if (!active) return; active = false;
            mar.style.display = 'none';
            box.__marqueeRects = null; // 使矩形缓存失效
            var mr = mar.getBoundingClientRect();
            var addMode = e.ctrlKey || e.shiftKey; // 加选
            var subMode = e.altKey;                // 减选
            if (mr.width < 6 || mr.height < 6) { // 视为空白点击=清空
                if (!addMode && !subMode) self._ftSelected = {};
            } else {
                var hits = {};
                box.querySelectorAll('.ft-thumb, .ft-file-row').forEach(function(t) {
                    var r = t.getBoundingClientRect();
                    var hit = !(r.right < mr.left || r.left > mr.right || r.bottom < mr.top || r.top > mr.bottom);
                    if (hit) hits[t.getAttribute('data-path')] = true;
                });
                if (subMode) {
                    // 减选：base - hits
                    self._ftSelected = {};
                    for (var k in base) if (base[k] && !hits[k]) self._ftSelected[k] = true;
                } else if (addMode) {
                    // 加选：base + hits
                    self._ftSelected = {};
                    for (var k in base) if (base[k]) self._ftSelected[k] = true;
                    for (var p in hits) self._ftSelected[p] = true;
                } else {
                    // 替换
                    self._ftSelected = {};
                    for (var p in hits) self._ftSelected[p] = true;
                }
            }
            box.querySelectorAll('.ft-thumb, .ft-file-row').forEach(function(t) {
                t.classList.remove('marquee-preview');
                t.classList.toggle('selected', !!self._ftSelected[t.getAttribute('data-path')]);
            });
            self._persistSel();
            var hint = document.getElementById('ftSelHint');
            if (hint) hint.textContent = self._selCountText();
            self._syncSelBar();
            self._notifySelChange();
        });
    },

    // ===== 文件操作：删除 / 移动 / 复制 =====
    _fsOps: function(action, target) {
        var self = this;
        var paths = Object.keys(self._ftSelected).filter(function(k) { return self._ftSelected[k]; });
        if (!paths.length) {
            if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show('请先选中文件', 'warn');
            return;
        }
        fetch('/api/fs/ops', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ action: action, paths: paths, target: target || '' })
        }).then(function(r) { return r.json(); }).then(function(d) {
            if (d && d.ok) {
                var msg = '';
                if (action === 'delete') msg = '已删除 ' + (d.done || []).length + ' 项';
                else msg = (action === 'move' ? '已移动 ' : '已复制 ') + (d.done || []).length + ' 项';
                if ((d.errors || []).length) msg += '，失败 ' + d.errors.length + ' 项：' + d.errors.slice(0, 3).join('；');
                if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show(msg, (d.errors || []).length ? 'warn' : 'ok');
                if (action === 'delete' || action === 'move') self._ftSelected = {};
                delete self._ftDirCache[self._norm(self._ftCwd)];
                self._renderThumbs();
                self._renderTree();
            } else {
                if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show('操作失败: ' + ((d && d.error) || ''), 'error');
            }
        }).catch(function(err) {
            if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show('请求失败: ' + err, 'error');
        });
    },
    // ===== 📲 发到手机：把选中文件复制到 downloads\to_phone（手机文件 Tab 可见） =====
    _sendToPhone: function() {
        var self = this;
        var paths = Object.keys(self._ftSelected).filter(function(k) { return self._ftSelected[k]; });
        if (!paths.length) {
            if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show('请先选中文件', 'warn');
            return;
        }
        fetch('/api/fengkong/send', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ paths: paths })
        }).then(function(r) { return r.json(); }).then(function(d) {
            if (d && d.ok) {
                var msg = '📲 已推送 ' + (d.done || []).length + ' 个文件到手机收件区';
                if ((d.errors || []).length) msg += '，失败 ' + d.errors.length + ' 项';
                if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show(msg, (d.errors || []).length ? 'warn' : 'ok');
            } else {
                if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show('发送失败: ' + ((d && d.error) || ''), 'error');
            }
        }).catch(function(err) {
            if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show('请求失败: ' + err, 'error');
        });
    },
    _deleteSelected: function() {
        var n = 0;
        for (var k in this._ftSelected) if (this._ftSelected[k]) n++;
        if (!n) {
            if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show('请先选中文件', 'warn');
            return;
        }
        if (!_dlgConfirm('确定删除选中的 ' + n + ' 个文件吗？（不可恢复）')) return;
        this._fsOps('delete');
    },
    _promptTarget: function(action) {
        var self = this;
        var def = self._ftCwd || '';
        var v = _dlgPrompt((action === 'move' ? '移动到目录：' : '复制到目录：') + '\n输入目标文件夹绝对路径', def);
        if (!v) return;
        self._fsOps(action, v.trim());
    },
    // 【新增】重命名选中项（只取第一个选中）
    _renameSelected: function() {
        var self = this;
        var paths = Object.keys(self._ftSelected).filter(function(k) { return self._ftSelected[k]; });
        if (!paths.length) {
            if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show('请先选中文件', 'warn');
            return;
        }
        var src = paths[0];
        var oldName = src.replace(/[\\/]+/, '/').split('/').pop();
        var v = _dlgPrompt('重命名：', oldName);
        if (!v || v.trim() === oldName) return;
        fetch('/api/fs/ops', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ action: 'rename', paths: [src], target: v.trim() })
        }).then(function(r) { return r.json(); }).then(function(d) {
            if (d && d.ok) {
                if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show('已重命名为 ' + (d.done || []).join(','), 'ok');
                self._ftSelected = {};
                self._persistSel();
                delete self._ftDirCache[self._norm(self._ftCwd)];
                self._renderThumbs();
                self._renderTree();
            } else {
                if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show('重命名失败: ' + ((d && d.error) || ''), 'error');
            }
        }).catch(function(err) {
            if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show('网络错误: ' + err, 'error');
        });
    },
    // 【新增】在当前目录新建文件夹
    _mkdir: function() {
        var self = this;
        var v = _dlgPrompt('新建文件夹，名称：', '新建文件夹');
        if (!v) return;
        fetch('/api/fs/ops', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ action: 'mkdir', paths: [self._ftCwd || ''], target: v.trim() })
        }).then(function(r) { return r.json(); }).then(function(d) {
            if (d && d.ok) {
                if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show('已创建文件夹 ' + (d.done || []).join(','), 'ok');
                delete self._ftDirCache[self._norm(self._ftCwd)];
                self._renderThumbs();
                self._renderTree();
            } else {
                if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show('创建失败: ' + ((d && d.error) || ''), 'error');
            }
        }).catch(function(err) {
            if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show('网络错误: ' + err, 'error');
        });
    },
    _bindFsHotkeys: function() {
        var self = this;
        if (self.__fsHotkeyBound) return; self.__fsHotkeyBound = true;
        document.addEventListener('keydown', function(e) {
            if (!self._ftPanelOpen) return;
            var tag = (document.activeElement && document.activeElement.tagName || '').toLowerCase();
            if (tag === 'input' || tag === 'textarea' || (document.activeElement && document.activeElement.isContentEditable)) return;
            if (e.key === 'Delete' && !e.ctrlKey && !e.altKey) {
                var n = 0;
                for (var k in self._ftSelected) if (self._ftSelected[k]) n++;
                if (!n) return;
                e.preventDefault();
                if (_dlgConfirm('确定删除选中的 ' + n + ' 个文件吗？（不可恢复）')) self._fsOps('delete');
            }
        });
        // 【新增】文件区右键菜单：新建文件夹 / 重命名 / 删除
        if (self.__fsCtxBound) return; self.__fsCtxBound = true;
        document.addEventListener('contextmenu', function(e) {
            if (!self._ftPanelOpen) return;
            var zone = e.target.closest && (e.target.closest('#ftThumbs') || e.target.closest('#ftTree'));
            if (!zone) return;
            e.preventDefault();
            var old = document.getElementById('ftCtxMenu');
            if (old) old.remove();
            var menu = document.createElement('div');
            menu.id = 'ftCtxMenu';
            menu.style.cssText = 'position:fixed;z-index:99999;background:#1e1e1e;border:1px solid #444;border-radius:6px;padding:4px 0;min-width:150px;box-shadow:0 4px 16px rgba(0,0,0,.5);font-size:13px;color:#ddd;';
            var items = [
                ['📁 新建文件夹', function() { self._mkdir(); }],
                ['✏️ 重命名', function() { self._renameSelected(); }],
                ['🗑 删除', function() { self._deleteSelected(); }],
                ['📲 发到手机', function() { self._sendToPhone(); }]
            ];
            items.forEach(function(it) {
                var el = document.createElement('div');
                el.textContent = it[0];
                el.style.cssText = 'padding:6px 14px;cursor:pointer;white-space:nowrap;';
                el.onmouseenter = function() { el.style.background = '#2d2d2d'; };
                el.onmouseleave = function() { el.style.background = ''; };
                el.onclick = function() { menu.remove(); it[1](); };
                menu.appendChild(el);
            });
            document.body.appendChild(menu);
            var mw = menu.offsetWidth, mh = menu.offsetHeight;
            menu.style.left = Math.min(e.clientX, window.innerWidth - mw - 8) + 'px';
            menu.style.top = Math.min(e.clientY, window.innerHeight - mh - 8) + 'px';
            setTimeout(function() {
                document.addEventListener('click', function close() { menu.remove(); document.removeEventListener('click', close); }, { once: true });
            }, 0);
        });
    },

    // 选择变化 → 通知对话框选中条
    _notifySelChange: function() {
        try { if (typeof App.updateChatSelBar === 'function') App.updateChatSelBar(); } catch (e) {}
    },

    // 当前选中文件列表（含文字名称）
    _getSelFiles: function() {
        var self = this;
        return Object.keys(self._ftSelected).filter(function(k) { return self._ftSelected[k]; })
            .map(function(p) { return { name: p.replace(/[\\/]+/, '/').split('/').pop(), path: p }; });
    },

    // 对话框上方的「已选文件条」（每个聊天框一条）
    _syncSelBar: function() {
        var files = this._getSelFiles();
        var bars = document.querySelectorAll('.chat-sel-bar');
        if (!bars.length) return;
        var self = this;
        var IMG_RE = /\.(png|jpe?g|webp|gif|bmp|svg|ico|tiff?)$/i;
        bars.forEach(function(bar) {
            if (!files.length) { bar.style.display = 'none'; bar.innerHTML = ''; return; }
            var imgFiles = files.filter(function(f) { return IMG_RE.test(f.name); }).slice(0, 1); // 【单张识图】只取第一张选中的图片
            var hasMoreImgs = files.filter(function(f) { return IMG_RE.test(f.name); }).length > 1;
            var html = '<span class="csb-label">📎 已选 ' + files.length + ' 项：</span>';
            files.slice(0, 6).forEach(function(f) { html += '<span class="csb-chip" title="' + _ftEsc(f.path) + '">' + _ftEsc(f.name) + '</span>'; });
            if (files.length > 6) html += '<span class="csb-chip">…共' + files.length + '个</span>';
            if (imgFiles.length) html += '<span class="csb-chip" style="border-color:var(--accent,#5a8cff);" title="🖼️ 已选中图片，直接发送消息即可识图">🖼️</span>';
            html += '<span class="csb-clear">✕</span>';
            bar.innerHTML = html;
            bar.style.display = 'flex';
            var clear = bar.querySelector('.csb-clear');
            if (clear) clear.onclick = function() {
                if (window.App && App._filetree) { App._filetree._ftSelected = {}; }
                if (window.App && App._filetree && App._filetree._renderThumbs) App._filetree._renderThumbs();
                bar.style.display = 'none'; bar.innerHTML = '';
                if (window.App && App._filetree) App._filetree._notifySelChange();
            };
            // 【自动识图】选中图片后直接发送即可，无需按钮；点击图片条不再触发读取
        });
    },

    // 【自动识图】把当前选中的第一张图片经本地代理读回，以 File 形式回调给发送逻辑
    _getSelectedImageFiles: function(cb) {
        var files = this._getSelFiles();
        var IMG_RE = /\.(png|jpe?g|webp|gif|bmp|svg|ico|tiff?)$/i;
        var img = null;
        for (var i = 0; i < files.length; i++) {
            if (IMG_RE.test(files[i].name)) { img = files[i]; break; }
        }
        if (!img) { cb(null); return; }
        fetch('/api/fs/file?path=' + encodeURIComponent(img.path), { cache: 'no-store' })
            .then(function(r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.blob(); })
            .then(function(blob) {
                cb(new File([blob], img.name, { type: blob.type || 'image/png' }));
            })
            .catch(function() { cb(null); });
    },

    // 【自动语音】把当前选中的第一个音频文件经本地代理读回，以 File 形式回调给发送逻辑
    _getSelectedAudioFile: function(cb) {
        var files = this._getSelFiles();
        var AUD_RE = /\.(mp3|wav|m4a|ogg|flac|webm|aac|opus|amr|3gp)$/i;
        var aud = null;
        for (var i = 0; i < files.length; i++) {
            if (AUD_RE.test(files[i].name)) { aud = files[i]; break; }
        }
        if (!aud) { cb(null); return; }
        fetch('/api/fs/file?path=' + encodeURIComponent(aud.path), { cache: 'no-store' })
            .then(function(r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.blob(); })
            .then(function(blob) {
                cb(new File([blob], aud.name, { type: blob.type || 'audio/wav' }));
            })
            .catch(function() { cb(null); });
    },

    // ===== 【项目上下文工具】当前选择快照 =====
    _selCountText: function() {
        var n = Object.keys(this._ftSelected).length;
        return n ? ('已选 ' + n + ' 项') : '';
    },
    // 【同步选中条】供对话框调用：更新所有聊天框上方的选中条
    updateChatSelBar: function() {
        this._syncSelBar();
    },
    getProjectContext: function(forceProjId) {
        var self = this;
        var pin = self._getPin();
        // 【修复 5.3.6·对话级项目绑定】forceProjId：按指定对话绑定的项目返回上下文，
        // 不读取也不污染全局文件树状态（_ftProjId/_ftRoot），杜绝多对话串项目。
        if (forceProjId) {
            var _fpId = String(forceProjId);
            var _curId = self._ftProjId ? String(self._ftProjId) : '';
            if (_fpId === _curId) {
                // 与全局一致：走原逻辑即可
            } else {
                var _lists = [self._projAllProjects || []];
                try { if (Store.data && Store.data.projects) _lists.push(Store.data.projects); } catch (e) {}
                var _hit = null;
                for (var _li = 0; _li < _lists.length && !_hit; _li++) {
                    for (var _pi = 0; _pi < _lists[_li].length; _pi++) {
                        if (_fpId && String(_lists[_li][_pi].id) === _fpId) { _hit = _lists[_li][_pi]; break; }
                    }
                }
                var _ctx = {
                    project_id: forceProjId,
                    project_name: _hit ? (_hit.name || '') : '',
                    root: _hit && _hit.folder_path ? self._norm(_hit.folder_path) : '',
                    cwd: (_hit && _hit.folder_path) ? self._norm(_hit.folder_path) : '',
                    selected: [],
                    selection_mode: 'replace',
                    preview_selection: null,
                    _fromChatBinding: true
                };
                // 异步补齐根目录（DB 命中后写回本次 _ctx 闭包引用 + 缓存到 _projAllProjects，不动全局状态）
                if (!_hit && typeof DB !== 'undefined' && DB.getProjects) {
                    DB.getProjects().then(function(res) {
                        var items = (res && res.ok && res.data) || [];
                        self._projAllProjects = items;
                        // 【审核观察1】DB 命中后写回本次 _ctx（供仍持有该引用的调用方读到补齐后的值）
                        for (var k = 0; k < items.length; k++) {
                            if (String(items[k].id) === _fpId) {
                                if (items[k].folder_path) {
                                    var _r = self._norm(items[k].folder_path);
                                    _ctx.root = _r; _ctx.cwd = _r;
                                }
                                _ctx.project_name = items[k].name || _ctx.project_name;
                                break;
                            }
                        }
                    }).catch(function() {});
                }
                return _ctx;
            }
        }
        // 【修复 5.0.5】启动后未打开过文件树/项目面板时，_ftProjId 为空但 App.activeProject
        // 已有统一活动项目 → 直接采用活动项目并同步到文件树状态，避免上下文显示"(未指定)"
        // 【串台修复 5.7.0·回退段防污染】仅当文件树当前浏览的项目===活动项目时才采用全局
        // 浏览目录；否则保持 _ftRoot 为空走 folder_path 兜底，防止把别的项目的浏览目录注入成 cwd。
        var _apOk = (typeof App !== 'undefined' && App.activeProject && App.activeProject.id);
        var _apMismatch = _apOk && self._ftProjId && String(self._ftProjId) !== String(App.activeProject.id);
        if (!self._ftProjId && !_apMismatch && typeof App !== 'undefined' && App.activeProject && (App.activeProject.id || App.activeProject.name)) {
            var _apid = String(App.activeProject.id || '');
            var _apname = App.activeProject.name || '';
            var _found = false;
            var _lists = [self._projAllProjects || []];
            try { if (Store.data && Store.data.projects) _lists.push(Store.data.projects); } catch (e) {}
            for (var _li = 0; _li < _lists.length && !_found; _li++) {
                for (var _pi = 0; _pi < _lists[_li].length; _pi++) {
                    if (_apid && String(_lists[_li][_pi].id) === _apid) {
                        self._ftProjId = _lists[_li][_pi].id;
                        self._ftProjName = _lists[_li][_pi].name || _apname;
                        if (_lists[_li][_pi].folder_path) self._ftRoot = self._norm(_lists[_li][_pi].folder_path);
                        _found = true;
                        break;
                    }
                }
            }
            if (!_found) {
                // 本地列表没命中：只认 id/名称；根目录异步从 DB 补齐
                if (_apid) self._ftProjId = App.activeProject.id;
                self._ftProjName = _apname;
                if (!self._ftRoot && _apid && typeof DB !== 'undefined' && DB.getProjects) {
                    DB.getProjects().then(function(res) {
                        var items = (res && res.ok && res.data) || [];
                        for (var j = 0; j < items.length; j++) {
                            if (String(items[j].id) === _apid) {
                                if (items[j].folder_path) self._ftRoot = self._norm(items[j].folder_path);
                                self._projAllProjects = items;
                                break;
                            }
                        }
                    }).catch(function() {});
                }
            }
            self._ftCwd = self._ftCwd || self._ftRoot || '';
        }
        // 【修复 5.0.5】都为空时最后兜底：localStorage 里的活动项目记忆（等价于切换器显示）
        if (!self._ftProjId && !self._ftRoot) {
            try {
                var _lsid = localStorage.getItem('active_project_id');
                if (_lsid) {
                    self._ftProjId = _lsid;
                    self._ftProjName = localStorage.getItem('active_project_name') || '';
                }
            } catch (e) {}
        }
        // 【5.2.2 修复】同 openFileTreePanel：无项目无钉住不再回退到 ft_last_cwd（避免默认指向"我的文档"等系统目录）
        var selFiles = self._getSelFiles();
        // 【缩略图文本预览联动】读取预览中框选的文字（含行号），未选中则返回 null
        var _pvs = null;
        var _tp = self._textPreview;
        if (_tp && _tp.ta && document.body.contains(_tp.ta)) {
            var _s = _tp.ta.selectionStart, _e = _tp.ta.selectionEnd;
            if (_s != null && _e != null && _s !== _e) {
                var _val = _tp.ta.value;
                var _ls = _val.slice(0, _s).split('\n').length;
                var _le = _ls + _val.slice(_s, _e).split('\n').length - 1;
                _pvs = { path: _tp.path, name: _tp.name, text: _val.slice(_s, _e), line_start: _ls, line_end: _le };
            }
        }
        // 【串台修复 5.7.0 v2】浏览项目≠活动项目时：无条件把 cwd/root 回退到活动项目 folder_path
        // 并加警示（原 indexOf 前缀判断在"浏览项目内部目录"场景恒 false，防护失效——反驳师实锤）。
        var _cwdOut = self._ftCwd || '';
        var _warnCwd = '';
        if (_apMismatch) {
            var _apRoot = '';
            try {
                if (App.activeProject && App.activeProject.folder_path) _apRoot = self._norm(App.activeProject.folder_path);
            } catch (e) {}
            if (!_apRoot && self._ftProjId && String(self._ftProjId) === String(App.activeProject.id)) _apRoot = self._ftRoot || '';
            _warnCwd = '⚠️ 全局浏览目录(' + _cwdOut + ')属于其他项目，已回退为本项目根目录，文件操作请以本目录为准。\n';
            _cwdOut = _apRoot || '';
        }
        return {
            project_id: self._ftProjId,
            project_name: self._ftProjName || '',
            root: self._ftProjId ? (self._ftRoot || '') : (self._ftRoot || pin || ''),
            cwd: _cwdOut,
            _cwd_warn: _warnCwd,
            selected: selFiles,
            selection_mode: self._ftSelMode || 'replace',
            preview_selection: _pvs
        };
    },

    // ===== 录音（系统音频/麦克风，右键选设备） =====
    _recState: false,
    _recTimer: null,
    _recDeviceIdx: null,
    _toast: function(msg, type) {
        if (typeof ToastStack !== 'undefined' && ToastStack.show) ToastStack.show(msg, type || 'info');
        else if (window.Toast && window.Toast.show) window.Toast.show(msg, type || 'info');
        else console.log('[' + (type || 'info') + '] ' + msg);
    },
    _getRecordVolume: function() {
        var v = parseFloat(localStorage.getItem('recordVolume'));
        return isNaN(v) ? 1.0 : Math.max(0.1, Math.min(5.0, v));
    },
    /* 【2026-11-19 用户要求】保存位置锁定为项目根目录（文件树根），不再跟随当前浏览目录 */
    _recSaveDir: function() { return this._norm(this._ftRoot || this._ftCwd || ''); },
    _postJson: function(url, data) {
        return fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data || {}) }).then(function(r) { return r.json(); });
    },
    toggleRecord: function() {
        var self = this;
        if (self._recState) self._recStop(); else self._recStart();
    },
    _recStart: function() {
        var self = this;
        self._postJson('/api/record-start', { 保存目录: self._recSaveDir(), 设备索引: self._recDeviceIdx })
            .then(function(res) {
                if (!res['成功']) { self._toast('录音失败: ' + (res['错误'] || '未知错误'), 'error'); return; }
                self._recState = true;
                self._updateRecBtn();
                self._toast('🔴 录音中... ' + (res['设备'] || ''), 'info');
                var t0 = Date.now();
                self._recTimer = setInterval(function() {
                    var el = Math.floor((Date.now() - t0) / 1000);
                    var mm = String(Math.floor(el / 60)).padStart(2, '0'), ss = String(el % 60).padStart(2, '0');
                    var b = document.getElementById('ftRecordBtn');
                    if (b) b.title = '🔴 录音中 ' + mm + ':' + ss + ' (点击停止)';
                }, 500);
            })
            .catch(function(e) { self._toast('录音请求失败: ' + e.message, 'error'); });
    },
    _recStop: function() {
        var self = this;
        if (self._recTimer) { clearInterval(self._recTimer); self._recTimer = null; }
        self._postJson('/api/record-stop', { 音量倍数: self._getRecordVolume() })
            .then(function(res) {
                self._recState = false;
                self._updateRecBtn();
                if (res['成功']) {
                    if (res['静音']) self._toast('录音完成（静音）: ' + (res['消息'] || ''), 'warn');
                    else self._toast('录音完成: ' + (res['消息'] || ''), 'success');
                    delete self._ftDirCache[self._norm(self._ftCwd)];
                    self._navigate(self._ftCwd, { noHist: true });
                } else {
                    self._toast('录音停止失败: ' + (res['错误'] || ''), 'error');
                }
            })
            .catch(function(e) {
                self._recState = false;
                self._updateRecBtn();
                self._toast('停止录音失败: ' + e.message, 'error');
            });
    },
    _updateRecBtn: function() {
        var b = document.getElementById('ftRecordBtn');
        if (!b) return;
        if (this._recState) { b.classList.add('recording'); b.textContent = '⏹'; b.title = '录音中... 点击停止'; }
        else {
            b.classList.remove('recording');
            var mode = localStorage.getItem('recordMode') || 'system';
            b.textContent = mode === 'mic' ? '🎤' : '🔴';
            b.title = mode === 'mic' ? '录制麦克风（右键切换/音量）' : '录制系统音频（右键切换/音量）';
        }
    },

    // ===== 录屏（ffmpeg gdigrab → MP4，右键选区域/音频模式） =====
    // 录屏在服务端全局唯一，状态用 window 级共享变量，所有项目窗口/缩略图统一
    _srTimer: null,
    _srSettings: null,
    _getSrState: function() { return !!(window.__srRecording); },
    _setSrState: function(v) { window.__srRecording = !!v; },
    toggleScreenRecord: function() {
        var self = this;
        if (self._getSrState()) self._srStop(); else self._srStart();
    },
    _syncSrStateFromServer: function() {
        var self = this;
        self._postJson('/api/screenrecord-status', {})
            .then(function(res) {
                self._setSrState(!!(res && res['录制中']));
                self._updateSrBtn();
            })
            .catch(function() {});
    },
    _srLoadSettings: function(cb) {
        var self = this;
        if (self._srSettings) { cb(self._srSettings); return; }
        self._postJson('/api/screenrecord-settings', {})
            .then(function(res) { self._srSettings = (res && res['成功'] && res['设置']) || {}; cb(self._srSettings); })
            .catch(function() { cb({}); });
    },
    _srStart: function() {
        var self = this;
        self._srLoadSettings(function(s) {
            var mode = localStorage.getItem('srAudioMode') || s['音频模式'] || 'mic';
            var startRec = function(area) {
                self._postJson('/api/screenrecord-start', {
                    保存目录: self._recSaveDir(),
                    x: area.x, y: area.y, w: area.w, h: area.h,
                    帧率: parseInt(localStorage.getItem('srFps'), 10) || s['帧率'] || 30,
                    音频模式: mode,
                    dshow设备名: localStorage.getItem('srDshowDevice') || s['dshow设备名'] || '',
                    麦克风音量: parseFloat(localStorage.getItem('srMicVolume')) || (s['麦克风音量'] != null ? s['麦克风音量'] : 1.0),
                    麦克风静音: !!s['麦克风静音'],
                    系统音量: s['系统音量'] != null ? s['系统音量'] : 1.0,
                    系统静音: !!s['系统静音']
                }).then(function(res) {
                    if (!res['成功']) { self._toast('录屏失败: ' + (res['错误'] || ''), 'error'); return; }
                    self._setSrState(true);
                    self._updateSrBtn();
                    self._toast('🎥 录屏中 ' + (res['区域'] || '') + ' (点击停止)', 'info');
                    var t0 = Date.now();
                    self._srTimer = setInterval(function() {
                        var el = Math.floor((Date.now() - t0) / 1000);
                        var mm = String(Math.floor(el / 60)).padStart(2, '0'), ss = String(el % 60).padStart(2, '0');
                        var b = document.getElementById('ftScreenRecBtn');
                        if (b) b.title = '🎥 录屏中 ' + mm + ':' + ss + ' (点击停止)';
                    }, 500);
                }).catch(function(e) { self._toast('录屏请求失败: ' + e.message, 'error'); });
            };
            if (localStorage.getItem('srAreaMode') === 'full') {
                startRec({ x: 0, y: 0, w: 0, h: 0 });
            } else {
                // 弹出服务端遮罩框选区域
                self._toast('请拖拽选择录制区域（ESC 取消）', 'info');
                self._postJson('/api/screenrecord-select-area', {})
                    .then(function(res) {
                        if (!res['成功']) { self._toast(res['错误'] || '已取消', 'warn'); return; }
                        startRec(res['区域']);
                    })
                    .catch(function(e) { self._toast('区域选择失败: ' + e.message, 'error'); });
            }
        });
    },
    _srStop: function() {
        var self = this;
        if (self._srTimer) { clearInterval(self._srTimer); self._srTimer = null; }
        self._setSrState(false);
        self._updateSrBtn();
        self._toast('正在停止录屏并转码...', 'info');
        self._postJson('/api/screenrecord-stop', {})
            .then(function(res) {
                if (res['成功']) {
                    self._toast('录屏完成: ' + (res['消息'] || res['保存路径'] || ''), 'success');
                    // 用服务端返回的实际保存路径刷新文件树（可能是其他目录）
                    var savedPath = res['保存路径'] || res['路径'] || '';
                    var savedDir = savedPath ? String(savedPath).replace(/[\\/]+$/, '').replace(/[\\/][^\\/]+$/, '') : '';
                    var dirKey = self._norm(savedDir || self._ftCwd);
                    if (dirKey && self._ftDirCache[dirKey]) delete self._ftDirCache[dirKey];
                    var dirToGo = (savedDir && self._norm(self._ftCwd) === dirKey) ? self._ftCwd : (savedDir && savedDir !== self._ftCwd ? savedDir : self._ftCwd);
                    if (savedDir && self._norm(self._ftCwd) !== dirKey) {
                        // 录像保存在其它目录 → 直接导航过去，让用户立刻看到
                        self._navigate(savedDir, { noHist: false });
                    } else {
                        self._navigate(self._ftCwd, { noHist: true });
                    }
                } else {
                    self._toast('录屏停止失败: ' + (res['错误'] || ''), 'error');
                }
            })
            .catch(function(e) { self._toast('停止录屏失败: ' + e.message, 'error'); });
    },
    _updateSrBtn: function() {
        var b = document.getElementById('ftScreenRecBtn');
        if (!b) return;
        if (this._getSrState()) { b.classList.add('recording'); b.textContent = '⏹'; b.title = '🎥 录屏中... 点击停止'; }
        else { b.classList.remove('recording'); b.textContent = '🎥'; b.title = '录制屏幕（右键选区域/音频）'; }
    },

    // ===== 版本快照菜单（文件菜单 📦 入口：创建快照/恢复/管理） =====
    showBackupMenu: function(event) {
        var self = this;
        var old = document.getElementById('ftBackupMenu');
        if (old) { old.remove(); return; } // 再点一次关闭

        var menu = document.createElement('div');
        menu.id = 'ftBackupMenu';
        menu.style.cssText = 'position:fixed;z-index:99999;min-width:240px;max-height:60vh;overflow-y:auto;' +
            'background:var(--bg-elev,#1e222d);border:1px solid var(--border,rgba(255,255,255,.12));border-radius:8px;padding:6px;box-shadow:0 8px 30px rgba(0,0,0,.45);';

        function addItem(icon, label, fn, danger) {
            var it = document.createElement('div');
            it.style.cssText = 'padding:8px 12px;border-radius:6px;cursor:pointer;font-size:13px;color:' + (danger ? '#ff8a8a' : 'var(--text,#e8eaf0)') + ';';
            it.textContent = icon + ' ' + label;
            it.onmouseenter = function() { it.style.background = 'rgba(255,255,255,.08)'; };
            it.onmouseleave = function() { it.style.background = 'transparent'; };
            it.onclick = function() { menu.remove(); fn(); };
            menu.appendChild(it);
        }
        function addSep() {
            var sep = document.createElement('div');
            sep.style.cssText = 'height:1px;background:var(--border,rgba(255,255,255,.1));margin:4px 8px;';
            menu.appendChild(sep);
        }

        // 先放固定项，快照列表异步追加
        var loading = document.createElement('div');
        loading.style.cssText = 'padding:6px 12px;font-size:12px;color:var(--text2,#8b90a0);';
        loading.textContent = '⏳ 加载快照列表...';
        menu.appendChild(loading);

        document.body.appendChild(menu);

        // 定位：以触发按钮为基准，防止 event 为空时跑偏
        var btn = document.getElementById('ftBackupBtn');
        var mx, my;
        if (btn) {
            var r = btn.getBoundingClientRect();
            mx = Math.min(r.left, window.innerWidth - 260);
            my = r.bottom + 6;
        } else {
            mx = (event && event.clientX) || 100;
            my = (event && event.clientY) || 100;
        }
        menu.style.left = mx + 'px';
        menu.style.top = Math.min(my, window.innerHeight - 320) + 'px';

        var closeMenu = function(ev) {
            if (!menu.contains(ev.target) && ev.target !== btn) { menu.remove(); document.removeEventListener('mousedown', closeMenu); }
        };
        setTimeout(function() { document.addEventListener('mousedown', closeMenu); }, 0);

        // （版本备份入口已移至左上角画布菜单 app-undo.js）

        // 快照列表（最近 8 个）
        fetch('/api/backup/list').then(function(res) { return res.json(); }).then(function(res) {
            if (loading.parentNode) loading.remove();
            if (!res.ok) return;
            var backups = (res.backups || []).filter(function(b) { return b.type === 'snapshot'; }).slice(0, 8);
            if (backups.length === 0) {
                var empty = document.createElement('div');
                empty.style.cssText = 'padding:6px 12px;font-size:12px;color:var(--text2,#8b90a0);';
                empty.textContent = '暂无快照';
                menu.appendChild(empty);
                return;
            }
            backups.forEach(function(b) {
                var it = document.createElement('div');
                it.style.cssText = 'padding:7px 12px;border-radius:6px;cursor:pointer;font-size:12px;color:var(--text,#e8eaf0);display:flex;align-items:center;justify-content:space-between;gap:10px;';
                it.innerHTML = '<span>📦 ' + _ftEsc(b.display_time) + '</span><span style="color:#4fc3f7;font-size:11px;">恢复</span>';
                it.onmouseenter = function() { it.style.background = 'rgba(255,255,255,.08)'; };
                it.onmouseleave = function() { it.style.background = 'transparent'; };
                it.onclick = function() { menu.remove(); App.restoreBackup(b.filename); };
                menu.appendChild(it);
            });
            var more = document.createElement('div');
            more.style.cssText = 'padding:7px 12px;font-size:12px;color:var(--text2,#8b90a0);cursor:pointer;text-align:center;';
            more.textContent = '查看全部 →';
            more.onclick = function() { menu.remove(); App.showBackupPanel(); };
            menu.appendChild(more);
        }).catch(function() {
            if (loading.parentNode) loading.textContent = '❌ 快照列表加载失败';
        });
    },

    // ===== 录音/录屏 右键菜单（设备/音量/区域模式） =====
    showRecordMenu: function(event, kind) {
        var self = this;
        var old = document.getElementById('ftRecMenu');
        if (old) old.remove();
        var menu = document.createElement('div');
        menu.id = 'ftRecMenu';
        menu.style.cssText = 'position:fixed;z-index:99999;min-width:230px;max-height:60vh;overflow-y:auto;' +
            'background:#23233a;border:1px solid #44446a;border-radius:10px;box-shadow:0 8px 30px rgba(0,0,0,.5);' +
            'left:' + event.clientX + 'px;top:' + event.clientY + 'px;font-size:13px;color:#ccc;';
        var addItem = function(html, onclick) {
            var it = document.createElement('div');
            it.innerHTML = html;
            it.style.cssText = 'padding:9px 14px;cursor:pointer;border-radius:6px;margin:2px 4px;';
            it.onmouseover = function() { it.style.background = '#3a3a52'; };
            it.onmouseout = function() { it.style.background = ''; };
            it.onclick = function() { onclick(); menu.remove(); };
            menu.appendChild(it);
        };
        var addSep = function() {
            var sep = document.createElement('div');
            sep.style.cssText = 'height:1px;background:#44446a;margin:4px 8px;';
            menu.appendChild(sep);
        };

        /* 【2026-11-20 用户反馈右键菜单出现非常慢】menu 立即挂上显示"正在读取设备…"占位，
           设备列表返回后再填充；并缓存 30 秒，第二次秒开。 */
        if (kind === 'audio') {
            document.body.appendChild(menu);
            var closeMenu = function(ev) {
                if (!menu.contains(ev.target)) { menu.remove(); document.removeEventListener('mousedown', closeMenu); }
            };
            setTimeout(function() { document.addEventListener('mousedown', closeMenu); }, 0);
            addItem('<span style="color:#8b90a0">⏳ 正在读取录音设备…</span>', function() {});
            var fillDevs = function(res) {
                menu.innerHTML = '';
                if (!res || !res['成功']) {
                    addItem('❌ 获取设备失败: ' + _ftEsc((res && res['错误']) || '未知'), function() {});
                    return;
                }
                var devs = res['设备列表'] || [];
                var savedMode = localStorage.getItem('recordMode') || 'system';
                var savedIdx = localStorage.getItem('recordDeviceIdx');
                devs.forEach(function(d) {
                    var isCur = (savedIdx != null && String(d['索引']) === savedIdx) ||
                                (savedIdx == null && ((d['引擎'] === 'loopback') === (savedMode === 'system')));
                    addItem((isCur ? '✅ ' : '') + _ftEsc(d['名称']), function() {
                        self._recDeviceIdx = d['索引'];
                        localStorage.setItem('recordMode', d['引擎'] === 'loopback' ? 'system' : 'mic');
                        localStorage.setItem('recordDeviceIdx', String(d['索引']));
                        self._toast('录音设备: ' + d['名称'], 'info');
                        self._updateRecBtn();
                    });
                });
                if (!devs.length) addItem('⚠️ 未找到录音设备', function() {});
                addSep();
                var vol = self._getRecordVolume();
                addItem('🔊 音量倍数: ' + vol.toFixed(1) + '（点击循环切换）', function() {
                    var steps = [0.5, 1.0, 1.5, 2.0, 3.0];
                    var next = 1.0;
                    for (var i = 0; i < steps.length; i++) {
                        if (steps[i] > vol + 0.01) { next = steps[i]; break; }
                    }
                    localStorage.setItem('recordVolume', String(next));
                    self._toast('录音音量倍数: ' + next.toFixed(1), 'info');
                });
            };
            var cached = self._recDevCache;
            if (cached && (Date.now() - cached.t) < 30000) {
                fillDevs(cached.res);
            } else {
                self._postJson('/api/record-devices', {}).then(function(res) {
                    self._recDevCache = { t: Date.now(), res: res };
                    if (document.getElementById('ftRecMenu') === menu) fillDevs(res);
                }).catch(function(e) { fillDevs({ '成功': false, '错误': e.message }); });
            }
            return;
        }

        // screen
        var areaMode = localStorage.getItem('srAreaMode') === 'full';
        addItem((areaMode ? '✅ ' : '') + '🖥 全屏录制', function() {
            localStorage.setItem('srAreaMode', 'full');
            self._toast('录屏区域: 全屏', 'info');
        });
        addItem((areaMode ? '' : '✅ ') + '⬚ 每次框选区域', function() {
            localStorage.setItem('srAreaMode', 'select');
            self._toast('录屏区域: 框选', 'info');
        });
        addSep();
        var curMode = localStorage.getItem('srAudioMode') || 'mic';
        [['none', '🔇 无音频'], ['mic', '🎤 麦克风'], ['system', '🔊 系统音频'], ['both', '🎙 麦克风+系统音频']]
            .forEach(function(pair) {
                addItem((curMode === pair[0] ? '✅ ' : '') + pair[1], function() {
                    localStorage.setItem('srAudioMode', pair[0]);
                    self._toast('录屏音频: ' + pair[1].replace(/^\S+\s/, ''), 'info');
                });
            });
        addSep();
        // 【新增】麦克风音量调节（0.5~2.0 循环）
        var micVol = parseFloat(localStorage.getItem('srMicVolume'));
        if (isNaN(micVol)) micVol = 1.0;
        addItem('🔊 麦克风音量: ' + micVol.toFixed(1) + '（点击循环调节）', function() {
            var steps = [0.5, 0.75, 1.0, 1.5, 2.0], next = 0.5;
            for (var i = 0; i < steps.length; i++) { if (steps[i] > micVol + 0.01) { next = steps[i]; break; } }
            localStorage.setItem('srMicVolume', String(next));
            self._toast('麦克风音量: ' + next.toFixed(1), 'info');
        });
        // 【新增】麦克风设备选择（异步加载 dshow 音频设备，加载完成追加到菜单）
        self._postJson('/api/screenrecord-devices', {}).then(function(res) {
            var devs = (res && res['设备列表']) || [];
            if (!devs.length) return;
            var saved = localStorage.getItem('srDshowDevice') || '';
            var m2 = document.getElementById('srMenuDevSep');
            if (m2) return; // 菜单已关闭
            var sepDev = document.createElement('div');
            sepDev.id = 'srMenuDevSep';
            sepDev.style.cssText = 'height:1px;background:#44446a;margin:4px 8px;';
            menu.appendChild(sepDev);
            addItem((saved ? '' : '✔ ') + '🎙 麦克风: ' + (saved || '自动（第一个可用）'), function() {
                localStorage.removeItem('srDshowDevice');
                self._toast('录屏麦克风: 自动（第一个可用）', 'info');
            });
            devs.forEach(function(d) {
                var name = d['名称'] || String(d);
                addItem((name === saved ? '✔ ' : '　 ') + _ftEsc(name), function() {
                    localStorage.setItem('srDshowDevice', name);
                    self._toast('录屏麦克风: ' + name, 'info');
                });
            });
        }).catch(function() {});
        var fps = parseInt(localStorage.getItem('srFps'), 10) || 30;
        addItem('🎞 帧率: ' + fps + ' fps（点击切换 15/24/30/60）', function() {
            var steps = [15, 24, 30, 60], next = 15;
            for (var i = 0; i < steps.length; i++) { if (steps[i] > fps) { next = steps[i]; break; } }
            localStorage.setItem('srFps', String(next));
            self._toast('录屏帧率: ' + next + ' fps', 'info');
        });
        document.body.appendChild(menu);
        var closeMenu2 = function(ev) {
            if (!menu.contains(ev.target)) { menu.remove(); document.removeEventListener('mousedown', closeMenu2); }
        };
        setTimeout(function() { document.addEventListener('mousedown', closeMenu2); }, 0);
    },

    // ===== 【Windows 级秒开·预取三件套 2026-11-30·用户令「项目文件夹速度达到 Windows 文件夹窗口速度」】=====
    // Windows 资源管理器体感秒开的本质：数据在你点击之前就备好了（悬停预读 + 预测下一跳 + 缩略图常驻缓存）。
    // 实测后端 /api/fs/browse 全链路仅 12~20ms（System32 大目录同级），差距全在「点击后才发起请求」这一环。
    // 预取范围收敛（2026-11-30 用户令「去缩略图自动加载，真懒加载」）：只预取轻量目录 JSON（悬停+空闲+首开），
    // 缩略图一律视口懒加载（rootMargin 80px）、文件分页手动点「加载更多」——不再有任何图片/分页的自动预载。
    // 全部有守卫不重复请求、空闲时才跑、切走即停，不给页面增加可感知负担。
    _ftPrefetchSet: {},     // 已预取/已缓存目录集合（防重复请求）
    _ftHoverTimer: null,
    _ftIdleTimer: null,
    _ftLastHover: null,
    // 静默预取一个目录进 60s 缓存（点击到达时 0 网络等待；失败不落缓存，不影响真实导航重试）
    _ftPrefetch: function (p) {
        if (!p) return;
        var self = this;
        var k = self._norm(p);
        if (!k || k.indexOf(':') < 0) return;          // 非盘符路径（项目 id 等）跳过
        if (self._ftPrefetchSet[k]) return;            // 已预取过
        self._ftPrefetchSet[k] = true;
        if (self._ftDirCache[k]) return;               // 已在缓存，无需请求
        self._loadDirData(k, function () {});          // 静默预取
    },
    // 进入目录后空闲预热：前 12 个子目录数据（Windows「预测下一跳」同款）+ 前 8 张图片缩略图
    _ftIdlePrefetchAround: function (dirPath) {
        var self = this;
        var key = self._norm(dirPath);
        if (!key) return;
        if (self._ftIdleTimer != null) {
            try { (window.cancelIdleCallback || clearTimeout)(self._ftIdleTimer); } catch (eC) { clearTimeout(self._ftIdleTimer); }
            self._ftIdleTimer = null;
        }
        var ric = window.requestIdleCallback
            ? function (fn) { return window.requestIdleCallback(fn, { timeout: 1200 }); }
            : function (fn) { return setTimeout(fn, 350); };
        self._ftIdleTimer = ric(function () {
            self._ftIdleTimer = null;
            var data = self._ftDirCache[key];
            if (!data || self._norm(self._ftCwd) !== key) return;   // 已切走：不浪费
            var kids = (data.dirs || []).slice(0, 12);
            for (var i = 0; i < kids.length; i++) self._ftPrefetch(kids[i].path);
            // 【真懒加载 2026-11-30】缩略图预热段已删除：图片只在滚到视口附近才加载（rootMargin 80px），
            // 不再提前拉 8 张占后端压缩信号量。子目录「目录数据」预取保留（轻 JSON，不碰 Pillow）。
        });
    },

    _extIcon: function(name) {
        var ext = (String(name).split('.').pop() || '').toLowerCase();
        var map = { py: '🐍', js: '📜', json: '🧾', md: '📝', txt: '📄', html: '🌐', css: '🎨',
                    max: '🧊', ms: '🧊', obj: '🧊', fbx: '🧊', blend: '🧊', ma: '🧊', mb: '🧊',
                    wav: '🎵', mp3: '🎵', mp4: '🎥', webm: '🎥', mov: '🎥', m4v: '🎥', mkv: '🎥', avi: '🎥', ogv: '🎥' };
        return map[ext] || '📄';
    }
});

// ===== 【Windows 级秒开·首开预取】页面就绪后即静默预载：盘符/主页数据 + 上次浏览目录 =====
// 用户点开面板那一刻，shell 数据与上次目录大概率已在缓存 → 打开即完整呈现（Windows 常驻缓存同款体验）
(function () {
    var boot = function () {
        try {
            var ft = window.App && window.App._filetree;
            if (!ft || !ft._loadDirData) return;
            var prefetchHome = function () {
                fetch('/api/fs/browse', { cache: 'no-store' })
                    .then(function (r) { return r.json(); })
                    .then(function (d) {
                        if (!d || !d.ok) return;
                        if (!ft._ftShellData) {
                            ft._ftShellData = d;
                            if (ft._ftPanelOpen && ft._renderTree) ft._renderTree();
                        }
                        // 上次浏览过的目录提前进缓存（ft_last_cwd 与面板打开逻辑同源）
                        var last = null;
                        try { last = localStorage.getItem('ft_last_cwd') || null; } catch (e2) {}
                        if (last && ft._ftPrefetch) ft._ftPrefetch(last);
                    })
                    .catch(function () {});
            };
            if (window.requestIdleCallback) requestIdleCallback(prefetchHome, { timeout: 3000 });
            else setTimeout(prefetchHome, 800);
        } catch (e) {}
    };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
    else boot();
})();

