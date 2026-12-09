/* bundle_assets.py 生成（fix4 白屏税治理）：勿手改，改源文件后重跑 --apply */
/* ==== app-project.js ==== */
﻿// ========== app-project.js - 独立项目面板（右侧侧边栏，支持项目分组管理对话） ==========
// v1.0 — 从对话框内嵌面板重构为全局侧边栏，支持项目CRUD + 对话分组
Object.assign(App, {

    // ===== 项目面板状态 =====
    _projPanelOpen: false,
    _projExpanded: {},      // { projId: true/false }
    _projChatVisible: {},   // { projId: num_visible }
    _projAllProjects: [],
    _projAllNodes: [],
    _projSortMode: 'time',
    _projSortDir: 'desc',
    _projSearchQ: '',
    _activeProjectId: null,  // 当前选中的项目ID（新建对话自动归入此项目）
    _projPanelResizing: false,
    _projPanelResizeStartX: 0,
    _projPanelResizeStartWidth: 340,

    // ===== 打开/关闭面板 =====
    // 兼容旧调用 toggleProjectPanel(box, chat) — 忽略参数，打开独立侧边栏
    toggleProjectPanel: function(box, chat) {
        if (this._projPanelOpen) {
            this.closeProjectPanel();
        } else {
            this.openProjectPanel();
        }
    },

    openProjectPanel: function() {
        var panel = document.getElementById('projPanel');
        if (!panel) return;
        panel.classList.add('open');
        // 修复（5.0.2）：面板初始 translateX(100%) 在视口外，Chromium 合成器可能
        // 跳过其图层重绘 ->「状态已开但画面不显示」。CSS 已加 will-change:transform，
        // 这里再强制同步回流 + 直接写内联 transform + 触发布局读取，三重保险。
        void panel.offsetWidth;
        panel.style.transform = 'translateX(0)';
        panel.getBoundingClientRect();
        var projBtn = document.getElementById('projectBtn');
        if (projBtn) projBtn.classList.add('active');
        var overlay = document.getElementById('projPanelOverlay');
        if (overlay) overlay.classList.add('open');
        this._projPanelOpen = true;
        this._loadActiveProject();
        this.loadProjects();
    },

    // 加载记忆中的活动项目（5.0.4 重写：统一走 project-sync.js 的恢复 + 广播）
    _loadActiveProject: function() {
        var self = this;
        if (typeof self.initProjectSync === 'function') {
            self.initProjectSync();
        }
        // 1. 先从 localStorage 快速恢复（防止 DB 离线时丢失）
        try {
            var saved = localStorage.getItem('active_project_id');
            var savedName = '';
            try { savedName = localStorage.getItem('active_project_name') || ''; } catch(e2) {}
            if (saved) {
                if (typeof self.setActiveProjectUnified === 'function' && self._projSyncInited) {
                    /* 【恢复不劫持绑定 2026-11-30 alpha·修项目漂移复发】skipChatSync：
                    启动从 localStorage 恢复全局活动项目，只恢复全局内存值；
                    不得把「当前激活对话」的绑定改写成全局项目（重启后窗绑定被冲掉的真凶①） */
                    self.setActiveProjectUnified(saved, savedName, { skipChatSync: true });
                } else {
                    self.activeProject = { id: saved, name: savedName };
                    self._activeProjectId = saved;
                }
            }
        } catch(e) {}
        // 2. 再从 DB 加载最新值（如果在线，以 DB 为准；名称从项目列表反查）
        if (typeof DB !== 'undefined') {
            DB.getActiveProject().then(function(res) {
                if (res && res.ok && res.data !== null && res.data !== undefined) {
                    var pid = res.data;
                    try { pid = JSON.parse(pid); } catch(e) {}
                    // 【修复】DB 存的是空串时视为"无活动项目记录"，
                    // 不能用它覆盖 localStorage 里的正确记忆（否则每次打开面板
                    // 活动项目都被清空 → 文件树回落到默认第一个项目）
                    if (pid === '' || pid === '""') return;
                    var pname = self._lookupProjectName ? self._lookupProjectName(pid) : '';
                    // 统一走新系统（若尚未初始化则只设内存值，initProjectSync 会广播）
                    if (typeof self.setActiveProjectUnified === 'function' && self._projSyncInited) {
                        /* 【恢复不劫持绑定 2026-11-30】同上：DB 恢复也只恢复全局内存值，不回绑激活对话（真凶①的 DB 侧） */
                        self.setActiveProjectUnified(pid || null, pname, { skipChatSync: true });
                    } else {
                        self.activeProject = { id: pid || null, name: pname || '' };
                        self._activeProjectId = pid || null;
                        try {
                            if (pid) {
                                localStorage.setItem('active_project_id', pid);
                                localStorage.setItem('active_project_name', pname || '');
                            } else {
                                localStorage.removeItem('active_project_id');
                                localStorage.removeItem('active_project_name');
                            }
                        } catch(e) {}
                    }
                }
            }).then(function() {
                try {
                    if (self._projPanelOpen) self._renderProjects();
                    if (typeof self._updateAllChatProjectBtns === 'function') self._updateAllChatProjectBtns();
                } catch (e) {}
            }).catch(function() {});
        }
    },

    // 刷新所有对话框的项目按钮显示（活动项目从 DB 异步到达后调用）
    _updateAllChatProjectBtns: function() {
        if (!this.chatBoxes || !this._updateProjectBtn) return;
        for (var i = 0; i < this.chatBoxes.length; i++) {
            try { this._updateProjectBtn(this.chatBoxes[i]); } catch (e) {}
        }
    },

        // 轻量刷新项目数据（不依赖面板 DOM，供 setActiveProject 联动用）
        _refreshProjectsData: function(cb) {
            var self = this;
            var mergeLocal = function(list) {
                list = list || [];
                if (Store.data && Store.data.projects) {
                    Store.data.projects.forEach(function(lp) {
                        if (!list.find(function(p) { return p.id === lp.id; })) list.push(lp);
                    });
                }
                self._projAllProjects = list;
                if (cb) try { cb(); } catch (e) {}
            };
            if (typeof DB !== 'undefined' && DB.online) {
                DB.getProjects().then(function(res) {
                    mergeLocal((res && res.ok && res.data) ? res.data : (self._projAllProjects || []));
                }).catch(function() { mergeLocal(self._projAllProjects || []); });
            } else {
                mergeLocal(Store.data && Store.data.projects ? Store.data.projects.slice() : (self._projAllProjects || []));
            }
        },

        // 设置当前活动项目（单选，永久保存到 DB + localStorage）
    setActiveProject: function(pid, pname) {
        // 5.0.4 重写：统一走 project-sync.js 的唯一入口
        this.setActiveProjectUnified(pid, pname);
    },

    _legacySetActiveProject: function(pid) {
        var self = this;
        if (pid === '_uncategorized') pid = null;
        this._activeProjectId = pid;
        // 写入 localStorage 作为永久备份（DB 离线时也能恢复）
        try {
            if (pid) {
                localStorage.setItem('active_project_id', pid);
                try { UserSettings.set('active_project_id', pid); } catch (e) {}
            } else {
                localStorage.removeItem('active_project_id');
            }
        } catch(e) {}
        // 写入 DB（如果在线）
        if (typeof DB !== 'undefined') {
            DB.setActiveProject(pid).catch(function() {});
        }
        Store.addLog('info', '', 'project-active', '设为当前项目: ' + (pid || '无'));
        this._renderProjects();

        // 同步：当前激活对话的项目归属跟随活动项目 + 立即刷新对话框项目文本
        try {
            var _actChat = null;
            if (this.chatBoxes) {
                for (var _ci = 0; _ci < this.chatBoxes.length; _ci++) {
                    var _cb = this.chatBoxes[_ci];
                    if (_cb && _cb.el && _cb.el.classList.contains('active')) { _actChat = _cb; break; }
                }
            }
            if (false && _actChat && String(_actChat.projectId || '') !== String(pid || '')) { // 【圣旨令 2026-12-05】legacy 死代码防护：任何非用户显式路径不得改写对话归属
                _actChat.projectId = pid || null;
                if (Store.data && Store.data.chatBoxes) {
                    for (var _si = 0; _si < Store.data.chatBoxes.length; _si++) {
                        if (Store.data.chatBoxes[_si].id === _actChat.id) {
                            Store.data.chatBoxes[_si].projectId = pid || null;
                            break;
                        }
                    }
                }
                if (typeof DB !== 'undefined' && DB.online && DB.setNodeProject) {
                    DB.setNodeProject(_actChat.id, pid || '').catch(function() {});
                }
                Store.addLog('info', _actChat.id, 'project-switch', '跟随当前项目: ' + (pid || '无'));
            }
            // 无论归属是否变化，都刷新按钮文本（覆盖标题面板 .proj-name 和配置栏 .proj-label）
            if (typeof this._updateAllChatProjectBtns === 'function') {
                this._updateAllChatProjectBtns();
            } else if (typeof this._updateProjectBtn === 'function') {
                try { this._updateProjectBtn(_actChat); } catch (e) {}
            }
        } catch (e) {}

        // 项目数据可能尚未加载（面板没打开过）：轻量刷新，保证按钮文字实时更新
        try { if (typeof this._refreshProjectsData === 'function') this._refreshProjectsData(function() {
            if (typeof self._updateAllChatProjectBtns === 'function') self._updateAllChatProjectBtns();
            if (self._projPanelOpen) self._renderProjects();
        }); } catch (e) {}

        // 联动文件树：若文件树面板已打开且根项目与活动项目不同，切换到新项目根目录
        try {
            if (this._ftPanelOpen && String(this._ftProjId || '') !== String(pid || '')) {
                this.openFileTreePanel(pid, '');
            }
        } catch (e) {}
    },

    closeProjectPanel: function() {
        var panel = document.getElementById('projPanel');
        if (!panel) return;
        panel.classList.remove('open');
        // 清掉打开时写入的内联 transform，交还 CSS 的 translateX(100%) 过渡
        panel.style.transform = '';
        var projBtn = document.getElementById('projectBtn');
        if (projBtn) projBtn.classList.remove('active');
        var overlay = document.getElementById('projPanelOverlay');
        if (overlay) overlay.classList.remove('open');
        this._projPanelOpen = false;
    },

    // ===== 加载项目列表 =====
    loadProjects: function() {
        var self = this;
        var body = document.getElementById('projPanelBody');
        if (!body) return;
        body.innerHTML = '<div class="proj-loading">加载中…</div>';

        // 本地节点
        var localNodes = [];
        if (Store.data && Store.data.chatBoxes) {
            localNodes = Store.data.chatBoxes.map(function(b) {
                return {
                    id: b.id, title: b.title, modelId: b.modelId,
                    x: b.x, y: b.y, w: b.w, h: b.h, z: b.z,
                    collapsed: b.collapsed, scrollPos: b.scrollPos,
                    createdAt: b.createdAt, updated_at: b.createdAt,
                    projectId: b.projectId || null, project_id: b.projectId || null
                };
            });
        }

        function proceed(remoteProjects, remoteNodes) {
            self._projAllProjects = remoteProjects || [];
            self._projAllNodes = self._mergeNodes(localNodes, remoteNodes);
            // 合并本地项目（离线时）
            if (Store.data && Store.data.projects) {
                Store.data.projects.forEach(function(lp) {
                    var exists = self._projAllProjects.find(function(rp) { return rp.id === lp.id; });
                    if (!exists) {
                        self._projAllProjects.push(lp);
                    }
                });
            }
            self._renderProjects();
        }

        if (typeof DB !== 'undefined' && DB.online) {
            Promise.all([
                DB.getProjects().catch(function() { return { ok: false, data: [] }; }),
                DB.getNodes().catch(function() { return { ok: false, data: [] }; })
            ]).then(function(results) {
                var projects = (results[0] && results[0].ok && results[0].data) ? results[0].data : [];
                var remoteNodes = (results[1] && results[1].data) ? results[1].data.map(function(r) {
                    return {
                        id: r.id, title: r.title, modelId: r.model_id, model_id: r.model_id,
                        x: r.x, y: r.y, w: r.w, h: r.h, z: r.z_index,
                        collapsed: r.collapsed, scrollPos: r.scroll_pos,
                        createdAt: r.created_at, updated_at: r.updated_at,
                        projectId: r.project_id || null, project_id: r.project_id || null
                    };
                }) : [];
                proceed(projects, remoteNodes);
            }).catch(function() {
                proceed([], []);
            });
        } else {
            proceed([], []);
        }
    },

    _mergeNodes: function(local, remote) {
        var seen = {}, out = [];
        remote.forEach(function(n) {
            if (n.id && !seen[n.id]) { seen[n.id] = 1; out.push(n); }
        });
        local.forEach(function(n) {
            if (n.id && !seen[n.id]) { seen[n.id] = 1; out.push(n); }
        });
        return out;
    },

    // ===== 渲染项目列表 =====
    _renderProjects: function() {
        var self = this;
        var body = document.getElementById('projPanelBody');
        if (!body) return;

        var projects = this._projAllProjects || [];
        var nodes = this._projAllNodes || [];

        // 搜索过滤
        var q = this._projSearchQ;
        if (q) {
            nodes = nodes.filter(function(n) {
                var title = (n.title || n.id || '').toLowerCase();
                var mid = n.modelId || n.model_id || '';
                var m = mid ? (typeof Models !== 'undefined' ? Models.get(mid) : null) : null;
                var mName = m ? m.name.toLowerCase() : (mid ? mid.toLowerCase() : '未选择模型');
                return title.indexOf(q) >= 0 || mName.indexOf(q) >= 0;
            });
        }

        // 未分类节点
        var uncategorized = nodes.filter(function(n) {
            return !n.project_id && !n.projectId;
        });

        if (projects.length === 0 && uncategorized.length === 0) {
            body.innerHTML =
                '<div class="proj-empty">' +
                '<div class="proj-empty-icon">📂</div>' +
                '<div class="proj-empty-text">暂无项目</div>' +
                '<div class="proj-empty-hint">点击上方「新建项目」开始</div>' +
                '</div>';
            return;
        }

        var html = '';

        // 渲染每个项目
        projects.forEach(function(p) {
            var projNodes = nodes.filter(function(n) {
                return n.project_id === p.id || n.projectId === p.id;
            });
            // 如果搜索中且该项目无匹配节点，跳过
            if (q && projNodes.length === 0) return;
            projNodes.sort(function(a, b) {
                return self._sortNodes(a, b);
            });
            html += self._renderProjectItem(p, projNodes, false);
        });

        // 渲染未分类
        if (uncategorized.length > 0) {
            uncategorized.sort(function(a, b) {
                return self._sortNodes(a, b);
            });
            var defaultProj = { id: '_uncategorized', name: '未分类对话' };
            html += self._renderProjectItem(defaultProj, uncategorized, true);
        }

        body.innerHTML = html;
        self._bindProjectEvents();
    },

    _sortNodes: function(a, b) {
        var dir = this._projSortDir === 'asc' ? 1 : -1;
        if (this._projSortMode === 'title') {
            var ta = (a.title || a.id || '').toLowerCase();
            var tb = (b.title || b.id || '').toLowerCase();
            return ta < tb ? -dir : ta > tb ? dir : 0;
        } else if (this._projSortMode === 'count') {
            return (this.countMsgs(a.id) - this.countMsgs(b.id)) * dir;
        } else {
            return ((b.updated_at || b.createdAt || 0) - (a.updated_at || a.createdAt || 0)) * dir;
        }
    },

    _renderProjectItem: function(proj, nodes, isDefault) {
        var self = this;
        var expanded = this._projExpanded[proj.id];
        var arrow = expanded ? '▼' : '▶';
        var bodyStyle = expanded ? '' : 'display:none';
        var visible = this._projChatVisible[proj.id] || 4;
        var showNodes = nodes.slice(0, visible);
        var hasMore = nodes.length > visible;

        var isActive = (this._activeProjectId === proj.id);
        var html = '<div class="proj-item' + (expanded ? ' expanded' : '') + (isActive ? ' proj-item-active' : '') + '" data-pid="' + proj.id + '">' +
            '<div class="proj-item-header">' +
                '<span class="proj-radio' + (isActive ? ' checked' : '') + '" data-pid="' + proj.id + '" title="设为当前项目（新建对话将自动归入此项目）">' + (isActive ? '●' : '○') + '</span>' +
                '<span class="proj-arrow">' + arrow + '</span>' +
                '<span class="proj-name" title="' + this._esq(proj.name) + '">' + this._esq(proj.name) + '</span>' +
                '<span class="proj-count">' + nodes.length + '</span>' +
                '<span class="proj-actions">' +
                    '<span class="proj-act-btn proj-add-chat" title="在此项目新建对话" data-pid="' + proj.id + '">➕</span>';
        if (!isDefault) {
            html += '<span class="proj-act-btn proj-rename" title="重命名" data-pid="' + proj.id + '">✏️</span>' +
                    '<span class="proj-act-btn proj-delete" title="删除项目" data-pid="' + proj.id + '">🗑</span>';
        }
        html += '</span>' +
            '</div>' +
            '<div class="proj-item-body" style="' + bodyStyle + '">';

        if (showNodes.length === 0) {
            html += '<div class="proj-no-chats">暂无对话，点击 ➕ 新建</div>';
        } else {
            showNodes.forEach(function(n) {
                var title = (n.title && n.title.indexOf('💬') === 0) ? n.title : ('💬 ' + (n.title || n.id));
                var mid = n.modelId || n.model_id || '';
                var m = mid ? (typeof Models !== 'undefined' ? Models.get(mid) : null) : null;
                var mName = m ? m.name : (mid ? mid : '未选择模型');
                var cnt = self.countMsgs(n.id);
                var t = n.updated_at || n.createdAt || 0;
                var timeStr = t ? new Date(t).toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '';
                html += '<div class="proj-chat-item" data-nid="' + n.id + '" title="点击恢复该对话">' +
                    '<div class="proj-chat-row">' +
                    '<span class="proj-chat-title" title="' + self._esq(title) + '">' + self._esq(title) + '</span>' +
                    '<span class="proj-chat-del" data-nid="' + n.id + '" title="删除对话">🗑</span>' +
                    '</div>' +
                    '<div class="proj-chat-meta">' +
                    '<span class="proj-chat-model">' + mName + '</span>' +
                    '<span class="proj-chat-dot">·</span>' +
                    '<span>' + cnt + '条</span>' +
                    '<span class="proj-chat-dot">·</span>' +
                    '<span>' + timeStr + '</span>' +
                    '</div>' +
                    '</div>';
            });
        }

        if (hasMore) {
            html += '<div class="proj-more" data-pid="' + proj.id + '">更多 ▼ (' + (nodes.length - visible) + ' 个)</div>';
        }

        html += '</div></div>';
        return html;
    },

    // ===== HTML 转义 =====
    _esq: function(s) {
        if (!s) return '';
        return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    },

    // ===== 绑定事件 =====
    _bindProjectEvents: function() {
        var self = this;
        var body = document.getElementById('projPanelBody');
        if (!body) return;

        // 展开/收起
        body.querySelectorAll('.proj-item-header').forEach(function(header) {
            header.addEventListener('click', function(e) {
                if (e.target.closest('.proj-actions')) return;
                var item = this.closest('.proj-item');
                if (!item) return;
                var pid = item.dataset.pid;
                // 点击项目名称：打开左侧文件树面板（显示该项目文件夹 + 缩略图区域）
                if (e.target.closest('.proj-name') && typeof self.openFileTreePanel === 'function') {
                    var proj = (self._projAllProjects || []).find(function(p) { return String(p.id) === String(pid); });
                    self.openFileTreePanel(pid, proj ? proj.name : '');
                    // 不阻止展开/收起，保持原有行为
                }
                self._projExpanded[pid] = !self._projExpanded[pid];
                if (self._projExpanded[pid] && !self._projChatVisible[pid]) {
                    self._projChatVisible[pid] = 4;
                }
                self._renderProjects();
            });
        });

        // 单选设为当前项目
        body.querySelectorAll('.proj-radio').forEach(function(radio) {
            radio.addEventListener('click', function(e) {
                e.stopPropagation();
                self.setActiveProject(this.dataset.pid);
            });
        });

        // 新对话
        body.querySelectorAll('.proj-add-chat').forEach(function(btn) {
            btn.addEventListener('click', function(e) {
                e.stopPropagation();
                self.addChatToProject(this.dataset.pid);
            });
        });

        // 重命名
        body.querySelectorAll('.proj-rename').forEach(function(btn) {
            btn.addEventListener('click', function(e) {
                e.stopPropagation();
                self.renameProjectInline(this.dataset.pid);
            });
        });

        // 删除项目
        body.querySelectorAll('.proj-delete').forEach(function(btn) {
            btn.addEventListener('click', function(e) {
                e.stopPropagation();
                self.deleteProject(this.dataset.pid);
            });
        });

        // 点击对话项恢复
        body.querySelectorAll('.proj-chat-item').forEach(function(item) {
            item.addEventListener('click', function(e) {
                if (e.target.classList.contains('proj-chat-del')) return;
                e.stopPropagation();
                self.restoreChatFromProject(this.dataset.nid);
            });
        });

        // 删除对话
        body.querySelectorAll('.proj-chat-del').forEach(function(btn) {
            btn.addEventListener('click', function(e) {
                e.stopPropagation();
                var nid = this.dataset.nid;
                ConfirmDialog.confirm({
                    title: '删除对话',
                    message: '确定删除此对话？删除后不可恢复。',
                    okText: '删除', danger: true
                }).then(function(ok) {
                    if (ok) self.deleteChatFromProject(nid);
                });
            });
        });

        // 更多
        body.querySelectorAll('.proj-more').forEach(function(btn) {
            btn.addEventListener('click', function(e) {
                e.stopPropagation();
                var pid = this.dataset.pid;
                self._projChatVisible[pid] = (self._projChatVisible[pid] || 4) + 4;
                self._renderProjects();
            });
        });
    },

    // ===== 新建项目（直接打开文件夹选择器，文件夹名=项目名）=====
    createNewProject: function() {
        var self = this;
        // 直接打开文件夹选择器，不再先提示输入名称
        self._openFolderPicker(null, null, null, function(folderPath) {
            // 从路径中提取文件夹名称作为项目名称
            var parts = folderPath.split(/[\\/]/);
            var folderName = '';
            for (var i = parts.length - 1; i >= 0; i--) {
                if (parts[i].trim()) { folderName = parts[i].trim(); break; }
            }
            if (!folderName) folderName = '新项目';

            var now = Date.now();
            var localProjId = 'proj_' + now;

            // 先本地创建
            if (!Store.data.projects) Store.data.projects = [];
            Store.data.projects.push({ id: localProjId, name: folderName, created_at: now, updated_at: now });

            // 服务端创建项目 + 关联文件夹
            if (typeof DB !== 'undefined' && DB.online) {
                DB.createProject(folderName).then(function(res) {
                    var projId = (res && res.ok && res.id) ? res.id : localProjId;
                    // 替换本地临时ID为服务端ID
                    var p = Store.data.projects.find(function(p) { return p.id === localProjId; });
                    if (p) p.id = projId;

                    // 关联文件夹到项目
                    DB.linkFolder(projId, folderPath).then(function() {
                        // 【5.1.0 修复】通知文件树：新项目路径已关联，立即定位
                        try { document.dispatchEvent(new CustomEvent('project-folder-changed', { detail: { projectId: projId, folderPath: folderPath } })); } catch (e) {}
                        Store.addLog('info', '', 'project-create', '创建项目: ' + folderName + ' (文件夹: ' + folderPath + ')');
                        self.loadProjects();
                        // 设为当前活动项目
                        self.setActiveProject(projId);
                        // 打开文件夹
                        DB.openProjectFolder(projId).catch(function() {});
                    }).catch(function() {
                        self.loadProjects();
                    });
                }).catch(function() {
                    self.loadProjects();
                });
            } else {
                self.loadProjects();
            }

            Store.addLog('info', '', 'project-create', '创建项目: ' + folderName);
        });
    },

    // ===== 重命名项目（内联编辑）=====
    renameProjectInline: function(pid) {
        var self = this;
        if (pid === '_uncategorized') return;

        var item = document.querySelector('.proj-item[data-pid="' + pid + '"]');
        if (!item) return;
        var nameEl = item.querySelector('.proj-name');
        if (!nameEl) return;
        var oldName = nameEl.textContent;

        var input = document.createElement('input');
        input.type = 'text';
        input.className = 'proj-rename-input';
        input.value = oldName;
        nameEl.replaceWith(input);
        input.focus();
        input.select();

        function save() {
            var newName = input.value.trim();
            if (newName && newName !== oldName) {
                self.doRenameProject(pid, newName);
            } else {
                self._renderProjects();
            }
        }
        input.addEventListener('blur', save);
        input.addEventListener('keydown', function(e) {
            if (e.key === 'Enter') { e.preventDefault(); input.blur(); }
            if (e.key === 'Escape') { input.value = oldName; input.blur(); }
        });
    },

    doRenameProject: function(pid, newName) {
        var self = this;
        // 本地
        if (Store.data.projects) {
            var p = Store.data.projects.find(function(p) { return p.id === pid; });
            if (p) { p.name = newName; p.updated_at = Date.now(); }
        }
        var ap = this._projAllProjects.find(function(p) { return p.id === pid; });
        if (ap) { ap.name = newName; }

        // 服务端
        if (typeof DB !== 'undefined' && DB.online) {
            DB.renameProject(pid, newName).catch(function() {});
        }
        Store.addLog('info', '', 'project-rename', '重命名项目: ' + newName);
        this._renderProjects();
    },

    // ===== 删除项目 =====
    deleteProject: async function(pid) {
        var self = this;
        if (pid === '_uncategorized') return;

        var ok = await ConfirmDialog.confirm({
            title: '删除项目',
            message: '确定删除此项目？\n项目内的对话不会被删除，将归入"未分类"。',
            okText: '删除', danger: true
        });
        if (!ok) return;

        // 本地
        if (Store.data.projects) {
            Store.data.projects = Store.data.projects.filter(function(p) { return p.id !== pid; });
        }
        this._projAllProjects = this._projAllProjects.filter(function(p) { return p.id !== pid; });

        // 清除节点的 project_id
        if (Store.data && Store.data.chatBoxes) {
            Store.data.chatBoxes.forEach(function(b) {
                if (b.projectId === pid) {
                    b.projectId = null;
                    Store.saveChatBox({ id: b.id, el: null, modelId: b.modelId, projectId: null, createdAt: b.createdAt });
                }
            });
        }
        this._projAllNodes.forEach(function(n) {
            if (n.project_id === pid || n.projectId === pid) {
                n.project_id = null;
                n.projectId = null;
            }
        });

        // 服务端
        if (typeof DB !== 'undefined' && DB.online) {
            DB.deleteProject(pid).catch(function() {});
        }

        // 如果删除的是当前活动项目，清除选择（统一项目同步系统）
        if (String(self._activeProjectId || '') === String(pid)) {
            self.setActiveProjectUnified(null, '');
        }
        Store.addLog('info', '', 'project-delete', '删除项目: ' + pid);
        this._renderProjects();
    },


    // ===== 在项目中新建对话 =====
    addChatToProject: function(pid) {
        var self = this;
        var projName = '';
        if (pid === '_uncategorized') {
            projName = '未分类';
        } else {
            var p = this._projAllProjects.find(function(p) { return p.id === pid; });
            projName = p ? p.name : '';
        }

        // 在画布中央创建新对话
        var canvasArea = document.getElementById('canvasArea');
        var cx = canvasArea ? canvasArea.clientWidth / 2 : window.innerWidth / 2;
        var cy = canvasArea ? canvasArea.clientHeight / 2 : window.innerHeight / 2;
        var chat = this.createChatBox(cx, cy, null);

        // 设置项目关联
        if (chat && pid !== '_uncategorized') {
            chat.projectId = pid;
            // 更新 Store
            for (var i = 0; i < Store.data.chatBoxes.length; i++) {
                if (Store.data.chatBoxes[i].id === chat.id) {
                    Store.data.chatBoxes[i].projectId = pid;
                    break;
                }
            }
            // 保存到服务端（带 project_id）
            if (typeof DB !== 'undefined' && DB.online) {
                DB.setNodeProject(chat.id, pid).catch(function() {});
            }
            Store.addLog('info', chat.id, 'project-assign', '对话归入项目: ' + projName);
        }

        // 刷新面板
        setTimeout(function() { self.loadProjects(); }, 300);
    },

    // ===== 从项目面板恢复对话 =====
    restoreChatFromProject: function(nid) {
        // 查找节点数据
        var node = null;
        for (var i = 0; i < this._projAllNodes.length; i++) {
            if (this._projAllNodes[i].id === nid) {
                node = this._projAllNodes[i];
                break;
            }
        }
        if (!node) return;

        // 如果对话框已在画布上，直接激活
        for (var j = 0; j < this.chatBoxes.length; j++) {
            if (this.chatBoxes[j].id === nid) {
                // 【5.1.0 修复】激活时同步活动项目到该对话所属项目，📁 按钮才能正确显示
                var apid = this.chatBoxes[j].projectId || null;
                if (apid) {
                    var apname = this._lookupProjectName ? this._lookupProjectName(String(apid)) : '';
                    this.setActiveProjectUnified(String(apid), apname, { skipChatSync: true });
                }
                this.activate(this.chatBoxes[j].el);
                return;
            }
        }

        // 否则从历史恢复
        this.restoreHistoryNode(node);
    },

    // ===== 从项目删除对话 =====
    deleteChatFromProject: function(nid) {
        var self = this;

        // 从内存删除
        if (Store.data && Store.data.chatBoxes) {
            Store.data.chatBoxes = Store.data.chatBoxes.filter(function(b) { return b.id !== nid; });
        }
        Store.clearMessages(nid);

        // 从画布删除（如果存在）
        for (var i = 0; i < this.chatBoxes.length; i++) {
            if (this.chatBoxes[i].id === nid) {
                var el = this.chatBoxes[i].el;
                if (el && el.parentNode) el.parentNode.removeChild(el);
                this.chatBoxes.splice(i, 1);
                break;
            }
        }

        // 服务端删除
        if (typeof DB !== 'undefined' && DB.online) {
            DB.deleteNode(nid).catch(function() {});
            DB.clearChatHistory(nid).catch(function() {});
        }

        Store.addLog('info', nid, 'delete', '从项目删除对话');
        this._renderProjects();
        this.updateStatus();
        this.updateMinimap();
    },

    // ===== 搜索/排序事件绑定（在 HTML 初始化时调用）=====
    _bindProjPanelHeader: function() {
        var self = this;

        // 新建项目按钮
        var newBtn = document.getElementById('projNewBtn');
        if (newBtn) {
            newBtn.addEventListener('click', function() {
                self.createNewProject();
            });
        }

        // 关闭按钮
        var closeBtn = document.getElementById('projCloseBtn');
        if (closeBtn) {
            closeBtn.addEventListener('click', function() {
                self.closeProjectPanel();
            });
        }

        // 搜索框
        var searchInput = document.getElementById('projSearchInputPrimary') || document.getElementById('projSearchInput');
        if (searchInput) {
            searchInput.addEventListener('input', function() {
                self._projSearchQ = this.value.trim().toLowerCase();
                self._renderProjects();
            });
        }

        // 排序按钮
        var sortBtns = document.querySelectorAll('.proj-sort-btn');
        sortBtns.forEach(function(btn) {
            btn.addEventListener('click', function() {
                var mode = this.dataset.sort;
                if (self._projSortMode === mode) {
                    self._projSortDir = self._projSortDir === 'desc' ? 'asc' : 'desc';
                } else {
                    self._projSortMode = mode;
                    self._projSortDir = 'desc';
                }
                self._updateSortButtons();
                self._renderProjects();
            });
        });
    },

    _bindProjectPanelResize: function() {
        var self = this;
        var panel = document.getElementById('projPanel');
        if (!panel) return;
        if (panel.dataset.resizeBound === 'true') return;
        panel.dataset.resizeBound = 'true';
        // → 关闭按钮的 click 事件被吞掉 → "项目管理关闭不上"
        var applyWidth = function(width) {
            var minWidth = 280;
            var maxWidth = Math.max(minWidth, window.innerWidth - 40);
            var safeWidth = Math.min(Math.max(Math.round(width), minWidth), maxWidth);
            panel.style.setProperty('--proj-panel-width', safeWidth + 'px');
            return safeWidth;
        };
        // 恢复上次保存的面板宽度
        try {
            var savedWidth = Number(UserSettings.get('project_panel_width'));
            if (Number.isFinite(savedWidth) && savedWidth > 0) applyWidth(savedWidth);
        } catch (e) {}
        var RESIZE_ZONE = 8;
        panel.addEventListener('pointerdown', function(event) {
            if (event.button !== 0) return;
            if (event.clientX > panel.getBoundingClientRect().left + RESIZE_ZONE) return;
            // 进入"准备拖拽"状态，但先不调 setPointerCapture / preventDefault
            // 等用户在 pointermove 中真正移动后才升级为正式拖拽，避免吞掉相邻元素的 click
            self._projPanelResizing = 'pending';
            self._projPanelResizeStartX = event.clientX;
            self._projPanelResizeStartWidth = panel.getBoundingClientRect().width;
            self._projPanelResizePointerId = event.pointerId;
        });
        panel.addEventListener('pointermove', function(event) {
            // pending 状态：如果用户开始移动，升级为正式 resizing
            if (self._projPanelResizing === 'pending') {
                var dx = Math.abs(event.clientX - self._projPanelResizeStartX);
                if (dx < 3) return; // 移动不到 3px 视为点击，不升级
                // 升级为正式拖拽
                self._projPanelResizing = true;
                panel.classList.add('resizing');
                try {
                    panel.setPointerCapture(self._projPanelResizePointerId);
                    event.preventDefault();
                } catch (e) {}
            }
            if (self._projPanelResizing !== true) return;
            var minWidth = 280;
            var maxWidth = Math.max(minWidth, window.innerWidth - 40);
            var width = self._projPanelResizeStartWidth + self._projPanelResizeStartX - event.clientX;
            applyWidth(width);
        });
        var stopResize = function(event) {
            if (self._projPanelResizing === 'pending') {
                // 从未升级为正式拖拽 → 是普通点击，不做任何事（让 click 正常触发）
                self._projPanelResizing = false;
                self._projPanelResizeStartX = undefined;
                self._projPanelResizeStartWidth = undefined;
                self._projPanelResizePointerId = undefined;
                return;
            }
            if (self._projPanelResizing !== true) return;
            self._projPanelResizing = false;
            panel.classList.remove('resizing');
            try { panel.releasePointerCapture(event.pointerId); } catch (e) {}
            try { UserSettings.set('project_panel_width', String(Math.round(panel.getBoundingClientRect().width))); } catch (e) {}
        };
        panel.addEventListener('pointerup', stopResize);
        panel.addEventListener('pointercancel', stopResize);
        // ✅ 兜底：pointerleave 时也强制清理 resizing 状态，防止卡住
        panel.addEventListener('pointerleave', function(event) {
            if (self._projPanelResizing === 'pending') {
                self._projPanelResizing = false;
            }
        });
        window.addEventListener('beforeunload', function() {
            try { UserSettings.set('project_panel_width', String(Math.round(panel.getBoundingClientRect().width))); } catch (e) {}
        });
    },

    _updateSortButtons: function() {
        var arrow = this._projSortDir === 'desc' ? '▼' : '▲';
        var btns = document.querySelectorAll('.proj-sort-btn');
        var self = this;
        btns.forEach(function(btn) {
            var mode = btn.dataset.sort;
            if (mode === self._projSortMode) {
                btn.classList.add('active');
                var arrowEl = btn.querySelector('.sort-arrow');
                if (arrowEl) arrowEl.textContent = arrow;
            } else {
                btn.classList.remove('active');
                var arrowEl2 = btn.querySelector('.sort-arrow');
                if (arrowEl2) arrowEl2.textContent = '';
            }
        });
    },

    // ===== 初始化（在页面加载完成后调用）=====
    _initProjectPanel: function() {
        this._bindProjPanelHeader();
        this._bindProjectPanelResize();

        var projectBtn = document.getElementById('projectBtn');
        // projectBtn 按钮已从顶栏移除（文件树入口统一为对话框上方 📁），此处仅做兼容空判断
        if (projectBtn && !projectBtn.dataset.projectBound) {
            projectBtn.dataset.projectBound = 'true';
            projectBtn.title = '打开文件树 / 缩略图';
            projectBtn.textContent = '🌳';
            projectBtn.addEventListener('click', function() {
                // 顶栏按钮直接打开左侧文件树（不再打开右侧项目面板）
                // 【修复 20261017】fpid 原在判断之后才声明（var 提升=undefined），导致"已打开同一项目则 return"恒为假、每次点击都重复 _loadRoot；现将计算提到判断之前
                var fpid = App._activeProjectId || null;
                if (App._ftPanelOpen && App._ftProjId && String(App._ftProjId) === String(fpid || '')) {
                    // 已打开同一项目：保持面板打开（仅右上角 ✕ 关闭），不重复加载
                    return;
                }
                var fproj = null;
                if (fpid && App._projAllProjects) {
                    fproj = App._projAllProjects.find(function(p) { return String(p.id) === String(fpid); });
                }
                App.openFileTreePanel(fpid, fproj ? fproj.name : '');
            });
        }
        // 点击遮罩关闭
        var overlay = document.getElementById('projPanelOverlay');
        if (overlay) {
            overlay.addEventListener('click', function() {
                App.closeProjectPanel();
            });
        }

        // 启动时立即加载已保存的活动项目（永久记忆）
        this._loadActiveProject();
    }
});
;

/* ==== app-filetree.js ==== */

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
            // 【alpha 2026-12-05 文档处理攻坚】Office 文档（docx/xlsx/pptx）接入 OfficeViewer 内置预览
            else if (/\.(docx|xlsx|pptx)$/i.test(name)) {
                if (window.OfficeViewer && window.OfficeViewer.open) {
                    if (!window.OfficeViewer.open(path, name)) {
                        if (window.Toast && window.Toast.show) window.Toast.show('暂不支持预览该类型: ' + name, 'info');
                    }
                } else {
                    if (window.Toast && window.Toast.show) window.Toast.show('预览模块未加载，尝试系统程序打开…', 'info');
                    fetch('/api/fs/open?path=' + encodeURIComponent(path));
                }
            }
            // 【alpha 2026-12-05 文档处理攻坚】Office 文档（docx/xlsx/pptx）接入 OfficeViewer 内置预览（运行时惰性加载模块，不动 index.html——R4 合规）
            else if (/\.(docx|xlsx|pptx)$/i.test(name)) {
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
;

/* ==== app-filetree-boot.js ==== */
// ==== app-filetree-boot.js — 文件树启动/记忆恢复（由 app-filetree.js 拆出，须在其后加载） ====
// 文件树为常驻侧边栏：不再通过遮罩点击关闭，只有右上角 ✕ 或顶栏按钮才关闭
(function() {
    function bindOverlay() {
        var overlay = document.getElementById('ftPanelOverlay');
        if (!overlay || overlay.__ftBound) return;
        overlay.__ftBound = true;
        // 不绑定任何关闭逻辑（遮罩已透明且 pointer-events:none）
    }
    // 5.0.7 记忆增强：启动时从 user_settings.json 恢复钉住项目与浏览位置，
    // 覆盖回 localStorage（换浏览器/清缓存后依然能记住上次选择的项目）。
    function restoreFtMemory() {
        try {
            if (typeof UserSettings === 'undefined' || !UserSettings.loadFromServer) return;
            UserSettings.loadFromServer().then(function () {
                // 【5.1.2】恢复缩略图选中文件（UserSettings: ft_last_selected_files）
                try { App._restoreSel(); } catch (eSel) {}
                var pins = UserSettings.get('ft_pins', null);
                if (pins && pins.length && !localStorage.getItem('ft_pins')) {
                    localStorage.setItem('ft_pins', JSON.stringify(pins));
                }
                var last = UserSettings.get('ft_last_cwd', '');
                if (last && !localStorage.getItem('ft_last_cwd')) {
                    localStorage.setItem('ft_last_cwd', last);
                }
            }).catch(function(){});
            // 服务器数据到达后，若面板已打开则重渲染钉住列表（清缓存后立刻打开面板的场景）
            window.addEventListener('user-settings-refreshed', function () {
                try { if (window.App && App._ftPanelOpen) { App._renderTree(); App._updatePinBtn(); } } catch (e) {}
            });
        } catch (e) {}
    }
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', function(){ bindOverlay(); restoreFtMemory(); _bindFolderChange(); _prefetchProjects(); });
    } else { bindOverlay(); restoreFtMemory(); _bindFolderChange(); _prefetchProjects(); }

    // 【5.3.6·审核残留项根治】启动即预热项目列表缓存 App._projAllProjects：
    // 否则刷新页面后对绑定对话发的第一条消息，getProjectContext(forceProjId) 同步
    // 路径查不到项目，root 为空（DB 异步补齐赶不上同步拼串）。预热后首条即命中。
    function _prefetchProjects() {
        try {
            if (typeof DB === 'undefined' || !DB.getProjects) return;
            if (window.App && App._projAllProjects && App._projAllProjects.length) return;
            DB.getProjects().then(function(res) {
                var items = (res && res.ok && res.data) || [];
                if (items.length && window.App) App._projAllProjects = items;
            }).catch(function() {});
        } catch (e) {}
    }

    // 【5.1.0 修复】监听「项目路径变更」事件：设置/项目面板里重新选择项目文件夹后，
    // 文件树立即按新路径重新定位（不再停留在旧目录或误切到第一个项目）。
    function _bindFolderChange() {
        document.addEventListener('project-folder-changed', function(ev) {
            try {
                var app = window.App;
                if (!app || !app._ftPanelOpen) return; // 面板未打开时无需处理，下次打开自然按新路径定位
                var detail = ev && ev.detail ? ev.detail : {};
                // 同步更新本地项目缓存中的 folder_path，防止 _loadRoot 查到旧值
                var newPid = detail.projectId != null ? String(detail.projectId) : null;
                var newPath = detail.folderPath || '';
                if (newPid && newPath) {
                    var lists = [];
                    if (app._projAllProjects) lists.push(app._projAllProjects);
                    if (typeof Store !== 'undefined' && Store.data && Store.data.projects) lists.push(Store.data.projects);
                    for (var li = 0; li < lists.length; li++) {
                        for (var pi = 0; pi < lists[li].length; pi++) {
                            if (String(lists[li][pi].id) === newPid) { lists[li][pi].folder_path = newPath; break; }
                        }
                    }
                    // 文件树当前正属于这个项目 → 就地重新定位根目录
                    if (String(app._ftProjId || '') === newPid) {
                        app._ftRoot = app._norm(newPath);
                        app._navigate(app._ftRoot);
                        try { localStorage.setItem('ft_last_cwd', newPath); } catch (e2) {}
                    } else if (!app._ftProjId && typeof app.setActiveProjectUnified === 'function') {
                        // 文件树未绑定项目（如停留在主页）：切到该项目的根
                        app.setActiveProjectUnified(newPid);
                        app._loadRoot();
                    }
                } else if (app._ftProjId) {
                    app._loadRoot();
                }
            } catch (e) {}
        });
    }
})();

// 外部双击关闭文件树面鏉?
(function() {
    function bindDbl() {
        document.addEventListener('dblclick', function(ev) {
            var app = window.App;
            if (!app || !app._ftPanelOpen) return;
            var t = ev.target;
            if (t && t.closest) {
                if (t.closest('#ftPanel')) return;
                if (t.closest('#ftToggleBtn') || t.closest('#ftOpenBtn') || t.closest('[data-ft-toggle]')) return;
            }
            try { app.closeFileTreePanel(); } catch (e) {}
        }, true);
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bindDbl);
    else bindDbl();
})();
;

/* ==== app-project-panel.js ==== */
/* app-project-panel.js — 项目驾驶舱 v2.1：工作台抽屉顶层注入「👥 团队」「📊 数据」两个标签
 * （v2 曾做成单个「🧭 项目」内子标签，用户裁决：应为顶层独立标签；情报并入数据）
 * 依赖接口：/api/butler/team、/api/pins
 */
(function () {
    'use strict';
    if (window.ProjectPanel && window.ProjectPanel.version === '2.1') return; // 幂等守卫
    var NS = window.ProjectPanel = { version: '2.2' };
    var WBPANEL = 'wbp-view3';
    var _wired = false;
    var _uidN = 0;   // 抽屉实例序号（pane id 加后缀防多抽屉冲突）

    function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
        });
    }
    function pid() {
        try { return (window.App && App.activeProject && App.activeProject.id) || localStorage.getItem('active_project_id') || 'default'; }
        catch (e) { return 'default'; }
    }
    function drawerEls() { return Array.prototype.slice.call(document.querySelectorAll('.wb-drawer')); }

    // 自定义确认对话框（替代原生 confirm）：深色主题，返回不阻塞，通过 onOk 回调继续
    function wbpConfirm(title, msg, onOk) {
        var old = document.getElementById('wbp-confirm-mask');
        if (old) old.parentNode.removeChild(old);
        var mask = document.createElement('div');
        mask.id = 'wbp-confirm-mask';
        mask.style.cssText = 'position:fixed;inset:0;z-index:99999;background:rgba(0,0,0,.45);display:flex;align-items:center;justify-content:center;backdrop-filter:blur(2px)';
        mask.innerHTML =
            '<div id="wbp-confirm-box" style="width:320px;background:#1a1a20;border:1px solid rgba(128,140,160,.35);border-radius:12px;padding:18px 20px;box-shadow:0 8px 32px rgba(0,0,0,.5);font-family:inherit">' +
            '<div style="font-size:14px;font-weight:700;color:#e8ecf2">' + esc(title) + '</div>' +
            '<div style="font-size:12.5px;color:#aab4c2;margin-top:10px;line-height:1.6;word-break:break-all">' + esc(msg) + '</div>' +
            '<div style="display:flex;justify-content:flex-end;gap:8px;margin-top:16px">' +
            '<button id="wbp-confirm-no" style="padding:6px 16px;border-radius:8px;border:1px solid rgba(128,140,160,.4);background:transparent;color:#cfd6df;font-size:12.5px;cursor:pointer">取消</button>' +
            '<button id="wbp-confirm-yes" style="padding:6px 16px;border-radius:8px;border:none;background:#c84040;color:#fff;font-size:12.5px;cursor:pointer">删除</button>' +
            '</div></div>';
        document.body.appendChild(mask);
        function close() { if (mask.parentNode) mask.parentNode.removeChild(mask); }
        mask.querySelector('#wbp-confirm-yes').addEventListener('click', function () { close(); onOk && onOk(); });
        mask.querySelector('#wbp-confirm-no').addEventListener('click', close);
        mask.addEventListener('click', function (e) { if (e.target === mask) close(); });
        document.addEventListener('keydown', function h(ev) { if (ev.key === 'Escape') { close(); document.removeEventListener('keydown', h); } });
    }
    function pane(kind) {
        var d = activeDrawer();
        return d ? d.querySelector('[data-ppane="' + kind + '"]') : null;
    }
    // 当前活跃抽屉：团队/数据页签处于 active 的那个；否则第一个已挂载的
    function activeDrawer() {
        var t = document.querySelector('.wb-drawer .wb-tab[data-wbtab="ds-team"].active, .wb-drawer .wb-tab[data-wbtab="ds-data"].active');
        if (t) { var dd = t.closest('.wb-drawer'); if (dd && dd.dataset.ppanelMounted === '1') return dd; }
        var list = drawerEls();
        for (var i = 0; i < list.length; i++) if (list[i].dataset.ppanelMounted === '1') return list[i];
        return null;
    }

    // 往**每个** wb-drawer 顶层注入「👥 团队」「📊 数据」两个标签（幂等，逐抽屉守卫）
    function mountIntoWorkbench() {
        var list = drawerEls();
        if (!list.length) return false;
        var mounted = false;
        list.forEach(function (d) { if (_mountOne(d)) mounted = true; });
        return mounted;
    }
    function _mountOne(d) {
        var tabs = d.querySelector('.wb-drawer-tabs');
        var body = d.querySelector('.wb-drawer-body');
        if (!tabs || !body) return false;
        if (d.dataset.ppanelMounted === '1') return true;   // 守卫绑定到当前抽屉实例（抽屉重建后 dataset 归零，会重新注入）
        // pane id 按抽屉加后缀，避免多抽屉 id 冲突（如 wbpTeam@cb482…）
        var sid = d.dataset.ppanelSid || (d.dataset.ppanelSid = String(++_uidN));

        var flip = tabs.querySelector('.wb-flip');
        var engineTab = tabs.querySelector('[data-wbtab="engine"]');
        function mkBtn(tabName, title, label) {
            var b = document.createElement('button');
            b.className = 'wb-tab';
            b.setAttribute('data-wbtab', tabName);
            b.title = title;
            b.textContent = label;
            tabs.insertBefore(b, engineTab || flip || null);   // 统一插到「引擎」前：浏览器/数据/团队/引擎…
            return b;
        }
        mkBtn('ds-data', '数据中心：钉住的外站指标', '');
        mkBtn('ds-team', '管家团：分工 / 档案', '');
        // 页签图标改为线性 SVG（与其它 wb-tab 图标风格一致）
        var icoData = '<svg class="wb-tab-ico" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M4 4h16v12H4z"/><path d="M4 9h16"/><path d="M9 4v5"/><path d="M9 16v4"/><path d="M6.5 20h5"/></svg>';
        var icoTeam = '<svg class="wb-tab-ico" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="9" cy="8.5" r="3.2"/><path d="M3.5 19c.6-3.2 2.8-5 5.5-5s4.9 1.8 5.5 5"/><circle cx="16.8" cy="9.5" r="2.4"/><path d="M15.8 14.3c2.4.2 4.1 1.8 4.7 4.2"/></svg>';
        tabs.querySelector('[data-wbtab="ds-data"]').innerHTML = icoData + '<span class="wb-tab-txt">数据</span>';
        tabs.querySelector('[data-wbtab="ds-team"]').innerHTML = icoTeam + '<span class="wb-tab-txt">团队</span>';

        // 数据页容器（无限画布）
        var work = document.createElement('div');
        work.className = 'wb-workbench';
        work.setAttribute('data-wbwork', 'ds-data');
        work.style.cssText = 'flex-direction:column;height:100%;min-height:0;padding:0;';
        work.innerHTML =
            '<div class="wbp2-views" style="flex:1;min-height:0;overflow:hidden;position:relative;cursor:grab">' +
                '<div data-ppane="pins" class="wbp2-canvas" style="position:absolute;left:0;top:0;transform-origin:0 0;display:none"></div>' +
            '</div>';
        body.appendChild(work);

        // 团队页容器
        var workT = document.createElement('div');
        workT.className = 'wb-workbench';
        workT.setAttribute('data-wbwork', 'ds-team');
        workT.style.cssText = 'flex-direction:column;height:100%;min-height:0;overflow:hidden;padding:0;';
        workT.innerHTML = '<div data-ppane="team" style="height:100%"></div>';
        body.appendChild(workT);

        // 数据标签点击：恢复画布
        tabs.querySelector('[data-wbtab="ds-data"]').addEventListener('click', function () {
            _setDataView('pins', d);
        });
        // 团队标签点击：首次/每次进入刷新
        tabs.querySelector('[data-wbtab="ds-team"]').addEventListener('click', function () {
            renderTeam();
        });
        _wired = true;
        d.dataset.ppanelMounted = '1';
        return true;
    }

    function setDataView(v) { _setDataView(v, activeDrawer()); }
    function _setDataView(v, d) {
        d = d || activeDrawer();
        if (!d) return;
        var data = pane('pins');
        if (data) { data.style.display = ''; if (!data.dataset.canvasInit) initCanvas(data); renderData(); }
    }

    // ===== 无限画布：平移 + 滚轮缩放 + 卡片拖拽摆位（位置记忆 localStorage） =====
    function initCanvas(canvas) {
        canvas.dataset.canvasInit = '1';
        var view = canvas.parentElement;
        var st = { x: 0, y: 0, s: 1 };
        try {
            var saved = JSON.parse(localStorage.getItem(WBPANEL + ':cam') || 'null');
            if (saved && typeof saved.x === 'number') st = saved;
        } catch (e) {}
        var saveTimer = null;
        function apply() {
            canvas.style.transform = 'translate(' + st.x + 'px,' + st.y + 'px) scale(' + st.s + ')';
            clearTimeout(saveTimer);
            saveTimer = setTimeout(function () {
                try { localStorage.setItem(WBPANEL + ':cam', JSON.stringify(st)); } catch (e) {}
            }, 300);
        }
        function toCanvas(clientX, clientY) {
            var r = view.getBoundingClientRect();
            return { x: (clientX - r.left - st.x) / st.s, y: (clientY - r.top - st.y) / st.s };
        }
        // 平移（空白处按下拖动）
        view.addEventListener('mousedown', function (e) {
            if (e.target.closest('.wbp-pin')) return;
            var sx = e.clientX, sy = e.clientY, ox = st.x, oy = st.y;
            view.style.cursor = 'grabbing';
            function mv(ev) { st.x = ox + ev.clientX - sx; st.y = oy + ev.clientY - sy; apply(); }
            function up() { view.style.cursor = 'grab'; window.removeEventListener('mousemove', mv); window.removeEventListener('mouseup', up); }
            window.addEventListener('mousemove', mv); window.addEventListener('mouseup', up);
            e.preventDefault();
        });
        // 滚轮缩放（以鼠标为中心）
        view.addEventListener('wheel', function (e) {
            e.preventDefault();
            var r = view.getBoundingClientRect();
            var mx = e.clientX - r.left, my = e.clientY - r.top;
            var ns = Math.min(2.5, Math.max(0.3, st.s * (e.deltaY < 0 ? 1.12 : 1 / 1.12)));
            st.x = mx - (mx - st.x) * (ns / st.s);
            st.y = my - (my - st.y) * (ns / st.s);
            st.s = ns; apply();
        }, { passive: false });
        // 卡片拖拽摆位
        canvas.addEventListener('mousedown', function (e) {
            var card = e.target.closest('.wbp-pin');
            if (!card) return;
            var id = card.getAttribute('data-pin');
            var c0 = toCanvas(e.clientX, e.clientY);
            var ox = parseFloat(card.style.left) || 0, oy = parseFloat(card.style.top) || 0;
            var moved = false;
            function mv(ev) {
                var c = toCanvas(ev.clientX, ev.clientY);
                var dx = c.x - c0.x, dy = c.y - c0.y;
                if (moved || Math.abs(dx) + Math.abs(dy) > 3) {
                    moved = true;
                    card.style.left = (ox + dx) + 'px';
                    card.style.top = (oy + dy) + 'px';
                }
                ev.preventDefault();
            }
            function up() {
                window.removeEventListener('mousemove', mv); window.removeEventListener('mouseup', up);
                if (moved) {
                    card.dataset.dragMoved = '1';
                    setTimeout(function () { delete card.dataset.dragMoved; }, 50);
                    var pos = {};
                    try { pos = JSON.parse(localStorage.getItem(WBPANEL + ':pos') || '{}'); } catch (err) {}
                    pos[id] = { x: parseFloat(card.style.left) || 0, y: parseFloat(card.style.top) || 0 };
                    try { localStorage.setItem(WBPANEL + ':pos', JSON.stringify(pos)); } catch (err) {}
                    // 同步持久化到服务端（跨重启/换浏览器不丢）
                    fetch('/api/pins', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ project: pid(), op: 'save_pos', positions: pos })
                    }).catch(function () {});
                }
            }
            window.addEventListener('mousemove', mv); window.addEventListener('mouseup', up);
        });
        apply();
    }

    // ===== 团队页 v3：项目级团队（默认空）+ 全局管家团切换 + 缓存秒显 + 模板库 =====
    var _teamScope = 'project';            // project | global
    var _teamCache = { project: {}, global: null };  // pid -> team 数组
    var _teamTpl = null;

    function curTeam() {
        return (_teamScope === 'project') ? (_teamCache.project[pid()] || null) : _teamCache.global;
    }
    function teamOp(op, payload) {
        var b = payload || { op: op };
        if (_teamScope === 'global') b.scope = 'global';
        else b.project = pid();
        return fetch('/api/butler/team', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(b)
        }).then(function (r) { return r.json(); }).then(function (j) {
            if (!j || !j.ok) throw new Error((j && j.err) || '操作失败');
            var t = j.team || [];
            if (_teamScope === 'global') _teamCache.global = t;
            else _teamCache.project[pid()] = t;
            renderTeam();
        });
    }
    function promptAddMember() {
        // 策划案六.4：默认名带时间戳后缀防撞名
        var _d = new Date(), _md = ('0' + (_d.getMonth() + 1)).slice(-2) + ('0' + _d.getDate()).slice(-2);
                _dlgPrompt('新成员名字（不可与现有重名）：', '调查-新成员@' + _md).then(function (name) {
        if (!name) return;
        _dlgPrompt('头像（emoji，可留空）：', '🛠').then(function (avatar) {
        avatar = avatar || '🛠';
        _dlgPrompt('人设说明（这个成员负责什么）：', '').then(function (persona) {
        persona = persona || '';
        _dlgPrompt('档案字段（英文逗号分隔，可留空）：', '').then(function (fields) {
        fields = fields || '';
        teamOp('add', { op: 'add', member: {
            name: name, avatar: avatar, persona: persona,
            fields: fields.split(',').map(function (s) { return s.trim(); }).filter(Boolean)
        } }).catch(function (e) { _dlgAlert('新增失败：' + (e.message || e)); });
        });
        });
        });
        });
    }
    // ===== 工作台团队：AI 按描述自动生成员工角色（参照专家团自动生成，落 butler 团队） =====
    function promptGenMember() {
        _dlgPrompt('用一句话描述需要什么样的员工（AI 会据此设计岗位、职责与档案字段）：\n例：负责项目所有图标的图标制作师', '').then(function (hint) {
        if (hint === null || !String(hint).trim()) return;
        _dlgPrompt('生成几名？（1-6，留空默认1）', '1').then(function (cnt) {
        if (cnt === null) return;
        var _btns = document.querySelectorAll('.wbp-team-gen');
        _btns.forEach(function (b) { b.disabled = true; b.textContent = '🤖 生成中…'; });
        teamOp('auto_generate', { op: 'auto_generate', hint: String(hint).trim(), count: parseInt(cnt, 10) || 1 })
            .catch(function (e) { _dlgAlert('AI 生成失败：' + (e.message || e)); })
            .then(function () {
                _btns.forEach(function (b) { b.disabled = false; b.textContent = '🤖 AI生成'; });
            });
        });
        });
    }
    // ===== 工作台团队：加入当前对话为成员（策划案六.3：用户点按钮触发，AI 只产简报文本） =====
    function promptJoinWorkbench() {
        var _d = new Date(), _md = ('0' + (_d.getMonth() + 1)).slice(-2) + ('0' + _d.getDate()).slice(-2);
        _dlgPrompt('加入工作台团队——成员名（建议带主题）：', '调查-' + (document.title || '').replace(/[-–].*$/, '').trim().slice(0, 12) + '@' + _md).then(function (name) {
        if (!name) return;
        _dlgPrompt('接手线索：这个对话干了什么/结论是什么（派出时展示）：', '').then(function (summary) {
        summary = summary || '';
        _dlgPrompt('相关文件/目录路径（英文逗号分隔，可留空）：', '').then(function (pathsStr) {
        var paths = (pathsStr || '')
            .split(',').map(function (s) { return s.trim(); }).filter(Boolean);
        var chatId = String((Tools && Tools.currentChatId) || window.__zfChatId || window.__chatId || '');
        teamOp('add', { op: 'add', member: {
            name: name, avatar: '🛠', type: 'workbench',
            chat_id: String(chatId), summary: summary, paths: paths,
            commits: [], last_ts: new Date().toLocaleString('zh-CN')
        } }).catch(function (e) { _dlgAlert('加入失败：' + (e.message || e)); });
        });
        });
        });
    }
    // ===== 工作台团队：派出（v2 真正创建新对话框并派单，策划案六.2） =====
    function dispatchMember(name, m) {
        var lines = ['【派出简报】你接手同事「' + (m.name || name) + '」的工作，请按下方简报直接开工：'];
        if (m.summary) lines.push('干了什么：' + m.summary);
        if (m.paths && m.paths.length) lines.push('相关路径：\n  ' + m.paths.join('\n  '));
        if (m.commits && m.commits.length) lines.push('相关提交：' + m.commits.join(' '));
        if (m.last_ts) lines.push('最后活动：' + m.last_ts);
        function launch(prompt) {
            var box = null, chat = null;
            try {
                for (var k = 0; k < (App.chatBoxes || []).length; k++) { chat = App.chatBoxes[k]; break; }
                var r = (chat && chat.el) ? chat.el.getBoundingClientRect() : { left: 120, top: 120, right: 170 };
                var _rpX = (typeof r.right === 'number') ? r.right : (r.left || 120); /* 兜底分支无 right 时退 left */
                box = App.createChatBox(Math.round(_rpX + 50), Math.round(r.top + 50), chat && chat.modelId); /* 【2026-11-30 用户令「并排至少50px」原重叠+46 → 源窗右缘外50px */
            } catch (err) {}
            if (!box) { _dlgAlert('派出失败：新建对话框不可用（可能达到画布上限）\n\n' + prompt); return; }
            try { if (chat && chat._modelIdOverride) box._modelIdOverride = chat._modelIdOverride; } catch (e2) {}
            if (box.el) box = box.el;
            var attempts = 0;
            (function trySend() {
                attempts++;
                var newChat = null;
                for (var k = 0; k < (App.chatBoxes || []).length; k++) {
                    if (App.chatBoxes[k].id === box.id) { newChat = App.chatBoxes[k]; break; }
                }
                if (newChat && !newChat.isSending) {
                    try { App.addMsg(box, prompt, 'user', newChat.modelId); } catch (e3) {}
                    try { App.updateChatTitle(box, '📤 ' + (m.name || name) + ' · 派出'); } catch (e5) {}
                    App.sendToModel(box, newChat);
                    try { App.activate(box); } catch (e6) {}
                    try { Store.addLog('info', newChat.id, 'team-dispatch', '工作台团队派出「' + (m.name || name) + '」→ 新对话 [' + box.id + ']'); } catch (e7) {}
                } else if (attempts < 20) {
                    setTimeout(trySend, 150);
                } else {
                    _dlgAlert('派出失败：新对话框未能就绪，简报如下：\n\n' + prompt);
                }
            })();
        }
        if (m.chat_id) {
            fetch('/api/butler/chat_brief?id=' + encodeURIComponent(m.chat_id))
                .then(function (r) { return r.json(); }).then(function (j) {
                    if (j && j.found && j.brief && j.brief.length) {
                        lines.push('原对话开头片段：');
                        j.brief.forEach(function (b) { lines.push('  [' + b.role + '] ' + b.preview); });
                    } else {
                        lines.push('⚠ 原对话(' + m.chat_id + ')已无法唤回（幽灵成员），请按上方 paths 与项目记录接手。');
                    }
                    launch(lines.join('\n'));
                }).catch(function () { launch(lines.join('\n')); });
        } else {
            launch(lines.join('\n'));
        }
    }
    function showTemplates() {
        if (_teamTpl) { _renderTpl(); return; }
        fetch('/api/butler/team?templates=1').then(function (r) { return r.json(); }).then(function (j) {
            _teamTpl = (j && j.templates) || [];
            _renderTpl();
        }).catch(function (e) { _dlgAlert('模板加载失败：' + (e.message || e)); });
    }
    function _renderTpl() {
        var names = (_teamTpl || []).map(function (t, i) { return (i + 1) + '.' + t.avatar + t.name; }).join('  ');
        _dlgPrompt('从模板添加（输入编号）：\n' + names + '\n（留空取消）', '').then(function (pick) {
        if (pick === null || !String(pick).trim()) return;
        var t = _teamTpl[parseInt(pick, 10) - 1];
        if (!t) { _dlgAlert('编号无效'); return; }
        teamOp('add', { op: 'add', member: { name: t.name, avatar: t.avatar, persona: t.persona, fields: t.fields } })
            .catch(function (e) { _dlgAlert('添加失败：' + (e.message || e)); });
        });
    }
    function _bindTeamEvents(el) {
        var add = el.querySelector('.wbp-team-add');
        if (add) add.addEventListener('click', promptAddMember);
        var join = el.querySelector('.wbp-team-join');
        if (join) join.addEventListener('click', promptJoinWorkbench);
        var tpl = el.querySelector('.wbp-team-tpl');
        if (tpl) tpl.addEventListener('click', showTemplates);
        var gen = el.querySelector('.wbp-team-gen');
        if (gen) gen.addEventListener('click', promptGenMember);
        el.querySelectorAll('.wbp-team-dispatch').forEach(function (b) {
            b.addEventListener('click', function () {
                var nm = b.getAttribute('data-name');
                var m = ((curTeam() || []).filter(function (x) { return x.name === nm; })[0]) || { name: nm };
                dispatchMember(nm, m);
            });
        });
        el.querySelectorAll('.wbp-team-scope').forEach(function (b) {
            b.addEventListener('click', function () {
                _teamScope = b.getAttribute('data-scope');
                renderTeam();
                if (!curTeam()) _fetchTeam();
            });
        });
        el.querySelectorAll('.wbp-team-del').forEach(function (b) {
            b.addEventListener('click', function () {
                // 【修复】_dlgConfirm 返回 Promise：原写法确认与否都继续删除，后续动作移入 .then(ok) 分支
                _dlgConfirm('删除成员「' + b.getAttribute('data-name') + '」？（其档案数据保留，可手工恢复）').then(function (ok) {
                    if (!ok) return;
                    teamOp('delete', { op: 'delete', name: b.getAttribute('data-name') })
                        .catch(function (e) { _dlgAlert('删除失败：' + (e.message || e)); });
                });
            });
        });
        el.querySelectorAll('.wbp-team-edit').forEach(function (b) {
            b.addEventListener('click', function () {
                var nm = b.getAttribute('data-name');
                _dlgPrompt('编辑「' + nm + '」的人设说明：', '').then(function (persona) {
                if (persona === null) return;
                teamOp('update', { op: 'update', name: nm, patch: { persona: persona } })
                    .catch(function (e) { _dlgAlert('更新失败：' + (e.message || e)); });
                });
            });
        });
        el.querySelectorAll('.wbp-team-rel').forEach(function (b) {
            b.addEventListener('click', function () {
                var nm = b.getAttribute('data-name');
                _dlgPrompt('修改「' + nm + '」的关系类型（四选一，直接输入）：\n团队成员 / 伴侣 / 孩子 / 父母', '团队成员').then(function (sel) {
                if (sel === null) return;
                sel = sel.trim();
                if (['团队成员', '伴侣', '孩子', '父母'].indexOf(sel) < 0) { _dlgAlert('无效的关系类型：' + sel); return; }
                teamOp('relation', { op: 'relation', name: nm, relation: sel })
                    .then(function () { renderTeam(); })
                    .catch(function (e) { _dlgAlert('修改关系失败：' + (e.message || e)); });
                });
            });
        });
        _bindTeamCanvas(el);
    }
    /* ===== v4 无限画布交互：空白拖拽平移 / 滚轮缩放 / 卡片拖拽换位（位置持久化） ===== */
    function _bindTeamCanvas(el) {
        el.querySelectorAll('.wbp-team-canvas').forEach(function (cv) {
            var world = cv.querySelector('.wbp-team-world');
            if (!world) return;
            var cam = { x: 0, y: 0, s: 1 };
            var applied = false;
            function apply() {
                world.style.transform = 'translate(' + cam.x + 'px,' + cam.y + 'px) scale(' + cam.s + ')';
                applied = true;
            }
            try {   // 恢复上次相机
                var saved = JSON.parse(localStorage.getItem(_teamPosKey() + ':cam') || 'null');
                if (saved && isFinite(saved.s) && saved.s > 0.05 && saved.s < 8) { cam = saved; apply(); }
            } catch (e) {}
            function saveCam() { try { localStorage.setItem(_teamPosKey() + ':cam', JSON.stringify(cam)); } catch (e) {} }
            function toWorld(px, py) { return { x: (px - cam.x) / cam.s, y: (py - cam.y) / cam.s }; }
            var drag = null;    // {type:'pan'|'node', ...}
            cv.addEventListener('mousedown', function (ev) {
                var node = ev.target.closest ? ev.target.closest('.wbp-team-node') : null;
                if (node && !ev.target.closest('button')) {
                    var wx = toWorld(ev.clientX - cv.getBoundingClientRect().left, ev.clientY - cv.getBoundingClientRect().top);
                    drag = { type: 'node', node: node, dx: wx.x - parseFloat(node.style.left), dy: wx.y - parseFloat(node.style.top), moved: false };
                } else if (!ev.target.closest('button')) {
                    drag = { type: 'pan', sx: ev.clientX, sy: ev.clientY, cx: cam.x, cy: cam.y, moved: false };
                }
                if (drag) { ev.preventDefault(); cv.style.cursor = 'grabbing'; }
            });
            window.addEventListener('mousemove', function (ev) {
                if (!drag) return;
                var r = cv.getBoundingClientRect();
                if (drag.type === 'pan') {
                    cam.x = drag.cx + (ev.clientX - drag.sx);
                    cam.y = drag.cy + (ev.clientY - drag.sy);
                    if (Math.abs(ev.clientX - drag.sx) + Math.abs(ev.clientY - drag.sy) > 3) drag.moved = true;
                    apply();
                } else {
                    var wx = toWorld(ev.clientX - r.left, ev.clientY - r.top);
                    drag.node.style.left = (wx.x - drag.dx) + 'px';
                    drag.node.style.top = (wx.y - drag.dy) + 'px';
                    drag.moved = true;
                }
            });
            window.addEventListener('mouseup', function () {
                if (!drag) return;
                if (drag.type === 'pan' && drag.moved) saveCam();
                if (drag.type === 'node' && drag.moved) _teamPosSet(drag.node.getAttribute('data-name'), parseFloat(drag.node.style.left), parseFloat(drag.node.style.top));
                cv.style.cursor = 'grab';
                drag = null;
            });
            cv.addEventListener('wheel', function (ev) {
                ev.preventDefault();
                var r = cv.getBoundingClientRect();
                var px = ev.clientX - r.left, py = ev.clientY - r.top;
                var wx = toWorld(px, py);
                var f = ev.deltaY < 0 ? 1.12 : 1 / 1.12;
                var ns = Math.min(4, Math.max(0.15, cam.s * f));
                cam.x = px - wx.x * ns;
                cam.y = py - wx.y * ns;
                cam.s = ns;
                apply(); saveCam();
            }, { passive: false });
            function zoomAt(f) {
                var r = cv.getBoundingClientRect();
                var px = r.width / 2, py = r.height / 2;
                var wx = toWorld(px, py);
                var ns = Math.min(4, Math.max(0.15, cam.s * f));
                cam.x = px - wx.x * ns; cam.y = py - wx.y * ns; cam.s = ns;
                apply(); saveCam();
            }
            var zin = cv.querySelector('.wbp-tz-in'), zout = cv.querySelector('.wbp-tz-out'), zfit = cv.querySelector('.wbp-tz-fit');
            if (zin) zin.addEventListener('click', function () { zoomAt(1.25); });
            if (zout) zout.addEventListener('click', function () { zoomAt(1 / 1.25); });
            if (zfit) zfit.addEventListener('click', function () { cam = { x: 0, y: 0, s: 1 }; apply(); saveCam(); });
        });
    }
    function _teamHtml(team) {
        var btn = 'border:1px solid rgba(90,140,255,.5);border-radius:8px;background:rgba(90,140,255,.15);color:#cfe0ff;padding:4px 12px;cursor:pointer;font-size:12px';
        var tab = 'border:1px solid rgba(128,140,160,.4);border-radius:10px;padding:2px 10px;font-size:12px;cursor:pointer;background:transparent;color:inherit';
        var html = '';
        var __bar = function () {
            var tplBtnStyle2 = 'border:1px solid rgba(90,140,255,.5);border-radius:8px;background:rgba(90,140,255,.15);color:#cfe0ff;padding:4px 12px;cursor:pointer;font-size:12px';
            var scopeBtn2 = function (s, label) { return '<button class="wbp-team-scope" data-scope="' + s + '" style="' + tab + (_teamScope === s ? ';background:rgba(90,140,255,.2);color:#cfe0ff' : '') + '">' + label + '</button>'; };
            return '<div style="display:flex;align-items:center;gap:8px;padding:8px 12px;border-bottom:1px solid rgba(128,140,160,.2);flex-wrap:wrap">' +
                scopeBtn2('project', '📁 本项目') + scopeBtn2('global', '🌐 全局管家团') +
                '<span style="flex:1"></span>' +
                '<button class="wbp-team-add" style="' + tplBtnStyle2 + '">➕ 添加成员</button>' +
                '<button class="wbp-team-tpl" style="' + tplBtnStyle2 + '">📋 从模板添加（含⚖️律师）</button>' +
                '<button class="wbp-team-gen" style="' + tplBtnStyle2 + '">🤖 AI 生成成员</button>' +
                '<button class="wbp-team-join" style="' + tplBtnStyle2 + '">🔗 当前对话加入团队</button>' +
                '</div>';
        };
        if (!team || !team.length) {
            html += __bar();
            html += '<div style="opacity:.65;font-size:12px;padding:28px 10px;text-align:center">' +
                (_teamScope === 'project'
                    ? '本项目还没有团队成员。<br>在对话里对 AI 说「帮我新增一名负责XX的成员」或「把当前对话加入团队」即可创建与管理。'
                    : '全局管家团暂无成员。') + '</div>';
            return html;
        }
        // 策划案三：三分区 👥常规 / 🎓专家 / 🛠工作台 —— v4 改为无限画布：成员卡为可拖拽节点，支持平移/缩放
        var all = [];
        var secTitle = { normal: '👥 常规', expert: '🎓 专家团', workbench: '🛠 工作台团队' };
        Object.keys(secTitle).forEach(function (k) {
            (team || []).forEach(function (m) {
                var t = m.type || (m.persona && /专家/.test(m.persona) ? 'expert' : 'normal');
                if (t === k) all.push({ m: m, sec: k });
            });
        });
        var tplBtnStyle = 'border:1px solid rgba(90,140,255,.5);border-radius:8px;background:rgba(90,140,255,.15);color:#cfe0ff;padding:4px 12px;cursor:pointer;font-size:12px';
        var scopeBtn = function (s, label) { return '<button class="wbp-team-scope" data-scope="' + s + '" style="' + tab + (_teamScope === s ? ';background:rgba(90,140,255,.2);color:#cfe0ff' : '') + '">' + label + '</button>'; };
        html += '<div style="display:flex;align-items:center;gap:8px;padding:8px 12px;border-bottom:1px solid rgba(128,140,160,.2);flex-wrap:wrap">' +
            scopeBtn('project', '📁 本项目') + scopeBtn('global', '🌐 全局管家团') +
            '<span style="flex:1"></span>' +
            '<button class="wbp-team-add" style="' + tplBtnStyle + '">➕ 添加成员</button>' +
            '<button class="wbp-team-tpl" style="' + tplBtnStyle + '">📋 从模板添加（含⚖️律师）</button>' +
            '<button class="wbp-team-gen" style="' + tplBtnStyle + '">🤖 AI 生成成员</button>' +
            '<button class="wbp-team-join" style="' + tplBtnStyle + '">🔗 当前对话加入团队</button>' +
            '</div>';
        html += '<div class="wbp-team-canvas" style="position:relative;overflow:hidden;height:calc(100% - 44px);border:none;border-radius:0;cursor:grab;user-select:none;background:radial-gradient(rgba(128,140,160,.18) 1px,transparent 1px);background-size:24px 24px">' +
            '<div class="wbp-team-world" style="position:absolute;left:0;top:0;transform-origin:0 0;will-change:transform">';
        if (!all.length) {
            html += '<div style="position:absolute;left:24px;top:24px;opacity:.55;font-size:12px;white-space:nowrap">还没有成员，在对话里对 AI 说「新增/加入成员」即可。</div>';
        }
        all.forEach(function (it, i) {
            var pos = _teamPos(it.m.name) || { x: 40 + (i % 4) * 240, y: 40 + Math.floor(i / 4) * 190 };
            html += '<div class="wbp-team-node" data-name="' + esc(it.m.name) + '" style="position:absolute;left:' + pos.x + 'px;top:' + pos.y + 'px;cursor:grab">' +
                '<div style="font-size:11px;opacity:.6;margin-bottom:2px;white-space:nowrap">' + secTitle[it.sec] + '</div>' +
                _memberCard(it.m, it.sec) + '</div>';
        });
        html += '</div>' +
            '<div class="wbp-team-zoom" style="position:absolute;right:8px;bottom:8px;display:flex;gap:4px;z-index:5">' +
            '<button class="wbp-tz-in" style="width:26px;height:26px;border-radius:6px;border:1px solid rgba(128,140,160,.4);background:rgba(30,30,40,.6);color:#fff;cursor:pointer">＋</button>' +
            '<button class="wbp-tz-out" style="width:26px;height:26px;border-radius:6px;border:1px solid rgba(128,140,160,.4);background:rgba(30,30,40,.6);color:#fff;cursor:pointer">－</button>' +
            '<button class="wbp-tz-fit" style="width:38px;height:26px;border-radius:6px;border:1px solid rgba(128,140,160,.4);background:rgba(30,30,40,.6);color:#fff;cursor:pointer;font-size:11px">复位</button>' +
            '</div>' +
            '';
        return html;
    }
    /* v4 无限画布：成员卡位置持久化（localStorage，按 scope+项目隔离） */
    function _teamPosKey() {
        return WBPANEL + ':teamPos:' + _teamScope + ':' + (_teamScope === 'project' ? pid() : 'global');
    }
    function _teamPosAll() {
        try { return JSON.parse(localStorage.getItem(_teamPosKey()) || '{}'); } catch (e) { return {}; }
    }
    function _teamPos(name) {
        return _teamPosAll()[name] || null;
    }
    function _teamPosSet(name, x, y) {
        var all = _teamPosAll();
        all[name] = { x: Math.round(x), y: Math.round(y) };
        try { localStorage.setItem(_teamPosKey(), JSON.stringify(all)); } catch (e) {}
    }
    function _memberCard(m, sec) {
        // 家人/团队关系头像 → 线性自绘 SVG（复用 window.ZF_REL_ICONS，app-butler.js 定义）；其余 emoji 保持原样
        var _ic = (window.ZF_REL_ICONS && window.ZF_REL_ICONS[String(m.avatar || '').trim()]) || null;
        var _avHtml = _ic ? '<span style="display:inline-flex;width:16px;height:16px;align-items:center;vertical-align:-3px">' + _ic.replace(/width="18" height="18"/, 'width="16" height="16"') + '</span>' : esc(m.avatar || '👤');
        var fields = (m.fields && m.fields.length) ? m.fields.map(esc).join('、') : '—';
        var persona = String(m.persona || '').slice(0, 60);
        var delBtn = (_teamScope === 'global' && m.name === '主脑') ? '' :
            '<button class="wbp-team-del" data-name="' + esc(m.name) + '" title="删除成员（档案保留）" style="border:none;background:none;color:#e88;cursor:pointer;font-size:12px">✕</button>';
        var dispBtn = (sec === 'workbench') ?
            '<button class="wbp-team-dispatch" data-name="' + esc(m.name) + '" title="派出：展示接手简报" style="border:none;background:none;color:#7fdb8a;cursor:pointer;font-size:11px">📤</button>' : '';
        var extra = (sec === 'workbench') ?
            '<div style="font-size:10px;opacity:.6;margin-top:4px;line-height:1.5">' +
            ((m.relation && m.relation !== '团队成员') ? '<span class="wbp-team-rel" data-name="' + esc(m.name) + '" title="点击修改关系类型" style="cursor:pointer;color:#f6a;color:#ff6ea9;font-weight:700">💗 ' + esc(m.relation) + '</span> · ' : '') +
            (m.summary ? '📌 ' + esc(String(m.summary).slice(0, 80)) + (String(m.summary).length > 80 ? '…' : '') + '<br>' : '') +
            (m.paths && m.paths.length ? '📁 ' + m.paths.slice(0, 3).map(esc).join('<br>📁 ') + (m.paths.length > 3 ? ' 等' + m.paths.length + '项' : '') + '<br>' : '') +
            (m.chat_id ? '💬 ' + esc(m.chat_id) : '<span style="color:#da8">⚠ 无对话关联</span>') +
            '</div>' : '';
        return '<div style="border:1px solid rgba(128,140,160,.3);border-radius:10px;padding:8px 10px;background:rgba(255,255,255,.04)">' +
            '<div style="font-size:14px;font-weight:700;display:flex;align-items:center;gap:6px"><span style="flex:1">' + _avHtml + ' ' + esc(m.name || '') + '</span>' +
            '<button class="wbp-team-edit" data-name="' + esc(m.name) + '" title="编辑人设" style="border:none;background:none;color:#8ab4ff;cursor:pointer;font-size:11px">✎</button>' + dispBtn + delBtn + '</div>' +
            '<div style="font-size:11px;opacity:.75;margin-top:4px;line-height:1.5">' + esc(persona) + (String(m.persona || '').length > 60 ? '…' : '') + '</div>' +
            (sec === 'workbench' ? extra : '<div style="font-size:10px;opacity:.55;margin-top:4px">档案字段：' + fields + '</div>') +
            '</div>';
    }
    function renderTeam() {
        var el = pane('team');
        if (!el) return;
        var cached = curTeam();
        if (cached !== null) {
            el.innerHTML = _teamHtml(cached);   // 缓存秒显，不再显示"加载中"
            _bindTeamEvents(el);
            _fetchTeam(true);               // stale-while-revalidate：先显缓存，后台静默刷新
            return;
        }
        el.innerHTML = '<div style="opacity:.4;font-size:12px;padding:20px;text-align:center"><span class="wbp-skel">▰▰▰</span> 加载中…</div>';
        _fetchTeam();
    }
    var _lastTeamKey = null;
    function _fetchTeam(silent) {
        var el = pane('team');
        if (!el) return;
        var url = (_teamScope === 'global') ? '/api/butler/team' : '/api/butler/team?project=' + encodeURIComponent(pid());
        fetch(url).then(function (r) { return r.json(); }).then(function (j) {
            var team = (j && j.team) || [];
            var key = JSON.stringify(team);
            if (silent && key === _lastTeamKey) return;   // 静默刷新：内容没变不动 DOM，防闪烁
            _lastTeamKey = key;
            if (_teamScope === 'global') _teamCache.global = team;
            else _teamCache.project[pid()] = team;
            var el2 = pane('team');
            if (!el2) return;
            el2.innerHTML = _teamHtml(team);
            _bindTeamEvents(el2);
        }).catch(function (e) {
            if (silent) return;   // 静默刷新失败不打扰（缓存内容仍在显示）
            var el2 = pane('team');
            if (el2) el2.innerHTML = '<div style="color:#e88;font-size:12px">团队加载失败：' + esc(e.message || e) + '</div>';
        });
    }
    // 实时更新：团队页可见时每 15s 静默轮询，成员/人设变更自动上屏
    setInterval(function () {
        var t = document.querySelector('.wb-drawer .wb-tab[data-wbtab="ds-team"].active');
        if (t && pane('team')) _fetchTeam(true);
    }, 15000);

    // ===== 数据中心钉板页：/api/pins =====
    // 顶部进度条：载入/刷新期显示
    function _pinProgress(el, pct) {
        var view = el && el.parentElement;
        if (!view) return;
        var bar = view.querySelector('.wbp-load-bar');
        if (!bar) {
            bar = document.createElement('div');
            bar.className = 'wbp-load-bar';
            view.style.position = 'relative';
            view.appendChild(bar);
        }
        bar.style.width = pct + '%';
        if (pct >= 100) setTimeout(function () { var b = view.querySelector('.wbp-load-bar'); if (b) { b.style.width = '0%'; } }, 400);
    }
    function renderData() {
        var el = pane('pins');
        if (!el) return;
        _pinProgress(el, 15);
        if (!document.getElementById('wbp-pin-del-style')) {
            var st = document.createElement('style');
            st.id = 'wbp-pin-del-style';
            st.textContent = '.wbp-pin .wbp-pin-del{opacity:0!important;transition:opacity .15s}.wbp-pin:hover .wbp-pin-del{opacity:1!important}' +
                '.wbp-load-bar{position:absolute;left:0;top:0;height:3px;width:0;background:linear-gradient(90deg,#4a9eff,#7fdb8a);border-radius:2px;z-index:10;transition:width .25s;box-shadow:0 0 6px rgba(74,158,255,.6)}';
            document.head.appendChild(st);
        }
        // 清除旧的空态提示（挂在 view 层，不随相机变换）
        var view = el.parentElement;
        if (view) { var old = view.querySelector('.wbp-pin-hint'); if (old) old.parentNode.removeChild(old); }
        el.innerHTML = '<div style="opacity:.6;font-size:12px">加载中…</div>';
        _pinProgress(el, 45);
        fetch('/api/pins?project=' + encodeURIComponent(pid())).then(function (r) { return r.json(); }).then(function (j) {
            _pinProgress(el, 85);
            var pins = (j && (j.pins || j.items)) || [];
            if (!pins.length) {
                el.innerHTML = '';
                if (view) {
                    var hint = document.createElement('div');
                    hint.className = 'wbp-pin-hint';
                    hint.style.cssText = 'position:absolute;left:16px;top:16px;opacity:.6;font-size:12px;padding:20px;white-space:nowrap;pointer-events:none';
                    hint.textContent = '数据中心暂无钉住的指标。在对话里对 AI 说「把（某网站）的（某数值）钉到数据中心」即可创建。';
                    view.appendChild(hint);   // 挂 view 层：不随画布相机平移/缩放，保证可见
                }
                return;
            }
                    var pos = (j && j.pos) || {};   // 服务端持久化位置（跨重启）
            el.innerHTML = pins.map(function (p, i) {
                var key = p.id || ('idx' + i);   // id 兜底：空 id 用序号，防多卡片共享同一 pos 键
                var po = pos[key] || { x: 20 + (i % 5) * 210, y: 20 + Math.floor(i / 5) * 110 };
                // 迷你趋势图：数值类钉且有 >=2 条历史时生成 sparkline SVG
                var spark = '';
                var h = Array.isArray(p.history) ? p.history : [];
                if (h.length >= 2) {
                    var vs = h.map(function (x) { return x.v; });
                    var mn = Math.min.apply(null, vs), mx = Math.max.apply(null, vs);
                    if (mx > mn) {
                        var W = 90, H = 22, pts = vs.map(function (v, k) {
                            return (k / (vs.length - 1) * W).toFixed(1) + ',' + (H - 2 - (v - mn) / (mx - mn) * (H - 4)).toFixed(1);
                        }).join(' ');
                        spark = '<svg width="' + W + '" height="' + H + '" style="display:block;margin-top:4px" title="近' + h.length + '次记录 ' + mn + '~' + mx + '">' +
                            '<polyline points="' + pts + '" fill="none" stroke="#5ad" stroke-width="1.5"/></svg>';
                    }
                }
                return '<div class="wbp-pin" data-pin="' + esc(key) + '" style="position:absolute;left:' + po.x + 'px;top:' + po.y + 'px;width:190px;border:1px solid rgba(128,140,160,.3);border-radius:10px;padding:8px 10px;background:rgba(18,18,22,.92);cursor:pointer" title="拖拽摆放位置 / 点击刷新该指标">' +
                    '<div style="font-size:11px;opacity:.7;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' + esc(p.title || p.name || p.url || '') + '</div>' +
                    '<div style="font-size:18px;font-weight:800;margin-top:4px">' + esc(p.value != null ? String(p.value) : '—') + '</div>' +
                    spark +
                    '<div class="wbp-pin-del" data-del="' + esc(key) + '" title="删除该指标" style="display:block;position:absolute;right:6px;top:6px;z-index:5;width:18px;height:18px;line-height:16px;text-align:center;border-radius:50%;background:rgba(200,60,60,.85);color:#fff;font-size:12px;cursor:pointer;transition:opacity .15s">✕</div>' +
                    '</div>';
            }).join('');
            el.querySelectorAll('.wbp-pin').forEach(function (c) {
                c.addEventListener('click', function (e) {
                    if (c.dataset.dragMoved) return;
                    var del = e.target.closest('.wbp-pin-del');
                    if (del) {
                        e.stopPropagation();
                        var did = del.getAttribute('data-del');
                        var title = c.querySelector('div:nth-child(1)').textContent;
                        wbpConfirm('删除指标', '确定删除指标「' + title + '」吗？删除后不可恢复。', function () {
                            fetch('/api/pins', {
                                method: 'POST',
                                headers: { 'Content-Type': 'application/json' },
                                body: JSON.stringify({ project: pid(), op: 'delete', id: did })
                            }).then(function (r) { return r.json(); }).then(function () { renderData(); })
                              .catch(function () { renderData(); });
                        });
                        return;
                    }
                    c.querySelector('div:nth-child(2)').textContent = '刷新中…';
                    fetch('/api/pins/refresh', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ project: pid(), id: c.getAttribute('data-pin') })
                    }).then(function (r) { return r.json(); }).then(function () { renderData(); })
                      .catch(function () { renderData(); });
                });
            });
            _pinProgress(el, 100);
        }).catch(function (e) {
            _pinProgress(el, 100);
            el.innerHTML = '<div style="color:#e88;font-size:12px">数据中心加载失败：' + esc(e.message || e) + '</div>';
        });
    }

    // ===== 挂载轮询（抽屉懒建/可重建 → 常驻低频检测，重建后自动重新注入） =====
    setInterval(function () { try { mountIntoWorkbench(); } catch (e) {} }, 1000);
})();
;

/* ==== app-starmap.js ==== */

/* 自研对话框 shim 已抽取至公共 zf-dialog-shim.js（S4 去重 2026-11-22），本文件不再重复注入 */

// ========== app-starmap.js - 星空知识图谱（3D 文件星图） ==========
// 每个文件一颗星：大小=文件体积，颜色=类型，亮度=近期活跃（mtime）
// 按目录聚簇（星系团）；hover 显示画像；支持框选/Shift 框选减选（与缩略图选中联动）
// 数据每次展开实时拉取 /api/starmap/scan，与当前项目同步
(function () {
    'use strict';
    var App = window.App || {};

    // ---------- 工具 ----------
    function esc(s) {
        return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;')
            .replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    }
    function fmtSize(n) {
        if (n >= 1048576) return (n / 1048576).toFixed(1) + ' MB';
        if (n >= 1024) return (n / 1024).toFixed(1) + ' KB';
        return n + ' B';
    }
    function fmtTime(ts) {
        var d = new Date(ts);
        function p(x) { return x < 10 ? '0' + x : '' + x; }
        return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' + p(d.getHours()) + ':' + p(d.getMinutes());
    }
    // 类型颜色（暖=活跃 近期修改偏蓝白，久未动偏暗红 —— 用亮度和色温表达）
    var EXT_COLOR = {
        js: [140, 170, 255], css: [120, 220, 180], html: [255, 170, 120], json: [230, 200, 130],
        py: [160, 230, 160], md: [200, 200, 210], img: [255, 140, 190], media: [220, 150, 255],
        other: [170, 180, 200]
    };
    function colorOf(name) {
        var ext = (name.split('.').pop() || '').toLowerCase();
        if (EXT_COLOR[ext]) return EXT_COLOR[ext];
        if (['png','jpg','jpeg','gif','webp','svg','ico','bmp'].indexOf(ext) >= 0) return EXT_COLOR.img;
        if (['mp4','mp3','wav','mov','avi','webm'].indexOf(ext) >= 0) return EXT_COLOR.media;
        return EXT_COLOR.other;
    }

    // ---------- 状态 ----------
    var SM = {
        open: false, root: '', files: [], stars: [], clusters: [],
        rotX: -0.35, rotY: 0, zoom: 1, panX: 0, panY: 0,
        dragging: false, lastX: 0, lastY: 0, moved: false,
        selecting: false, selStartX: 0, selStartY: 0,
        hover: -1, raf: 0, canvas: null, ctx: null, wrap: null,
        deps: [], showDeps: false, replayOn: false, replayIdx: -1,
        search: '', filterType: '', filterSize: '', filterAge: '',
        gitHeat: {}, showGitHeat: false, maxHeat: 1,
        isoSet: null, showIso: false,
        compare: null, showCompare: false
    };
    App._starmapState = SM;

    function norm(p) { return String(p || '').replace(/\//g, '\\').replace(/[\\]+$/, ''); }

    // ---------- 面板 ----------
    App.openStarmapPanel = function (rootPath) {
        var panel = document.getElementById('starmapPanel');
        if (!panel) return;
        if (!SM.open) {
            panel.classList.add('open');
            void panel.offsetWidth;
            panel.style.transform = 'translateX(0)';
            SM.open = true;
        }
        var root = norm(rootPath || (App._filetree && App._filetree._ftRoot) || (App.activeProject && App.activeProject.folder_path) || '');
        if (root !== SM.root || !SM.files.length) {
            SM.root = root;
            loadScan();
        } else {
            render(); // 展开即刷新视图
        }
    };
    App.closeStarmapPanel = function () {
        var panel = document.getElementById('starmapPanel');
        if (!panel) return;
        panel.classList.remove('open');
        panel.style.transform = '';
        SM.open = false;
        cancelAnimationFrame(SM.raf);
    };
    App.toggleStarmapPanel = function (rootPath) {
        if (SM.open) App.closeStarmapPanel(); else App.openStarmapPanel(rootPath);
    };

    // ---------- 数据加载 ----------
    function loadScan() {
        var title = document.getElementById('starmapTitle');
        if (title) title.innerHTML = '🌌 星空知识图谱 <small>' + esc(SM.root || '未选择项目') + '</small>';
        var foot = document.getElementById('starmapInfo');
        if (foot) foot.textContent = '扫描中…';
        fetch('/api/starmap/scan?path=' + encodeURIComponent(SM.root), { cache: 'no-store' })
            .then(function (r) { return r.json(); })
            .then(function (d) {
                if (!d || !d.ok) { if (foot) foot.textContent = '扫描失败：' + (d && d.error || '未知错误'); return; }
                SM.files = d.files || [];
                SM.deps = d.deps || [];
                SM.gitHeat = d.gitHeat || {};
                var mx = 0;
                for (var k in SM.gitHeat) if (SM.gitHeat[k] > mx) mx = SM.gitHeat[k];
                SM.maxHeat = mx || 1;
                computeIso();
                if (SM.showCompare && SM.compare) loadCompare(); // 主项目刷新时同步对比项目
                buildStars();
                if (foot) foot.textContent = '共 ' + SM.files.length + ' 颗星 · ' + fmtSize(d.totalSize || 0) + ' · 拖拽旋转 / 滚轮缩放 / 空白处左键拖拽框选';
            })
            .catch(function (e) { if (foot) foot.textContent = '扫描失败：' + e; });
    }
    App.refreshStarmap = loadScan; // 外部可调用强制刷新

    // ---------- 孤立文件检测（三期）：无任何依赖边的文件 ----------
    function computeIso() {
        var linked = {};
        SM.deps.forEach(function (d) { linked[d.from] = 1; linked[d.to] = 1; });
        SM.isoSet = {};
        SM.files.forEach(function (f) {
            if (!linked[f.path]) SM.isoSet[f.path] = 1;
        });
    }

    // ---------- 匹配：搜索 + 类型/大小/时间过滤（三期） ----------
    function typeKeyOf(name) {
        var ext = (name.split('.').pop() || '').toLowerCase();
        if (EXT_COLOR[ext]) return ext;
        if (['png','jpg','jpeg','gif','webp','svg','ico','bmp'].indexOf(ext) >= 0) return 'img';
        if (['mp4','mp3','wav','mov','avi','webm'].indexOf(ext) >= 0) return 'media';
        return 'other';
    }
    function matchFilter(s) {
        if (SM.search && s.rel.toLowerCase().indexOf(SM.search) < 0) return false;
        if (SM.filterType && typeKeyOf(s.name) !== SM.filterType) return false;
        if (SM.filterSize) {
            var z = s.size;
            if (SM.filterSize === 'lt10' && z >= 10240) return false;
            if (SM.filterSize === '10-100' && (z < 10240 || z > 102400)) return false;
            if (SM.filterSize === '100-1m' && (z < 102400 || z > 1048576)) return false;
            if (SM.filterSize === 'gt1m' && z <= 1048576) return false;
        }
        if (SM.filterAge) {
            var age = (Date.now() - (s.mtime || 0)) / 86400000;
            if (age > parseFloat(SM.filterAge)) return false;
        }
        return true;
    }
    function hasActiveFilter() {
        return !!(SM.search || SM.filterType || SM.filterSize || SM.filterAge);
    }
    // 当前有效搜索结果数（给底部状态栏）
    function filteredCount() {
        return SM.stars.filter(function (s) { return matchFilter(s); }).length;
    }

    // ---------- 星球构建（目录聚簇） ----------
    function buildStars() {
        // 按一级目录分簇；深度也影响半径（子目录再散开一点）
        var groups = {};
        SM.files.forEach(function (f) {
            var rel = f.path.slice(SM.root.length).replace(/^[\\\/]+/, '');
            var parts = rel.split(/[\\\/]/);
            var g = parts.length > 1 ? parts[0] : '';
            (groups[g] = groups[g] || []).push({ f: f, rel: rel, parts: parts });
        });
        var keys = Object.keys(groups).sort(function (a, b) { return groups[b].length - groups[a].length; });
        var R = 260; // 簇分布半径
        SM.clusters = [];
        SM.stars = [];
        keys.forEach(function (g, gi) {
            var ang = (gi / keys.length) * Math.PI * 2;
            var cx = Math.cos(ang) * R * (0.55 + 0.45 * Math.random());
            var cz = Math.sin(ang) * R * (0.55 + 0.45 * Math.random());
            var cy = (Math.random() - 0.5) * 120;
            var items = groups[g];
            // 双项目对比模式（三期）：主项目保持原位，对比项目由 appendCompareStars 统一偏移
            var sideX = 0, sideZ = 0;
            SM.clusters.push({ name: g || '(根目录)', x: cx + sideX, y: cy, z: cz + sideZ, count: items.length });
            items.forEach(function (it, ii) {
                // 簇内球面散布
                var u = Math.random(), v = Math.random();
                var r = 30 + 95 * Math.cbrt(Math.random());
                var th = u * Math.PI * 2, ph = Math.acos(2 * v - 1);
                // 大小：log 缩放，1KB~10MB 映射 1.2~9
                var sz = Math.max(1.2, Math.min(9, 1.2 + 2.2 * Math.log10(Math.max(1024, it.f.size) / 1024 + 1)));
                // 颜色：类型色 + mtime 调亮度（新=亮）
                var ageDays = (Date.now() - (it.f.mtime || 0)) / 86400000;
                var bright = Math.max(0.45, Math.min(1, 1.25 - ageDays / 60)); // 两个月内由亮到暗
                var c = colorOf(it.f.name);
                // 三期：Git 热力层 —— 用提交热度覆盖颜色（蓝冷→红热）
                if (SM.showGitHeat) {
                    var h = SM.gitHeat[it.f.path] || 0;
                    var t = Math.min(1, h / SM.maxHeat);
                    c = [Math.round(90 + 165 * t), Math.round(170 - 130 * t), Math.round(255 - 200 * t)];
                }
                SM.stars.push({
                    path: it.f.path, name: it.f.name, rel: it.rel, size: it.f.size,
                    mtime: it.f.mtime || 0, idx: SM.stars.length,
                    x: cx + sideX + r * Math.sin(ph) * Math.cos(th),
                    y: cy + r * Math.cos(ph) * 0.7,
                    z: cz + sideZ + r * Math.sin(ph) * Math.sin(th),
                    r: sz, c: c, bright: bright, g: g,
                    heat: SM.gitHeat[it.f.path] || 0
                });
            });
        });
        // 三期：双项目对比——附加第二项目星系
        if (SM.showCompare) appendCompareStars();
        render();
    }

    // ---------- 投影与渲染（纯 2D canvas 模拟 3D） ----------
    function project(p) {
        // 绕 Y 轴 + X 轴旋转，透视投影
        var cy = Math.cos(SM.rotY), sy = Math.sin(SM.rotY);
        var cx = Math.cos(SM.rotX), sx = Math.sin(SM.rotX);
        var x = p.x * cy - p.z * sy;
        var z1 = p.x * sy + p.z * cy;
        var y = p.y * cx - z1 * sx;
        var z = p.y * sx + z1 * cx;
        var persp = 600 / (600 + z);
        return { x: SM.canvas.width / 2 + (x + SM.panX) * persp * SM.zoom, y: SM.canvas.height / 2 + (y + SM.panY) * persp * SM.zoom, s: persp, z: z };
    }

    function draw() {
        var ctx = SM.ctx, W = SM.canvas.width, H = SM.canvas.height;
        ctx.clearRect(0, 0, W, H);
        // 背景微光
        var grd = ctx.createRadialGradient(W / 2, H / 2, 0, W / 2, H / 2, Math.max(W, H) * 0.7);
        grd.addColorStop(0, 'rgba(20,26,60,0.25)'); grd.addColorStop(1, 'rgba(0,0,0,0)');
        ctx.fillStyle = grd; ctx.fillRect(0, 0, W, H);

        var replayMin = SM.replayOn ? Infinity : -Infinity;
        if (SM.replayOn && SM.replayIdx >= 0) {
            // 按时间排序的文件序列，replayIdx 之前的才显示
            replayMin = SM._replayTimes ? SM._replayTimes[SM.replayIdx] : Infinity;
        }

        // 簇标签（小、淡）
        ctx.font = '11px sans-serif'; ctx.textAlign = 'center';
        SM.clusters.forEach(function (c) {
            var pr = project(c);
            ctx.fillStyle = c.cmp ? 'rgba(255,205,120,0.5)' : 'rgba(120,140,190,0.35)';
            ctx.fillText(c.name + ' (' + c.count + ')', pr.x, pr.y);
        });

        // 依赖引力线（二期）：hover 星的依赖
        if (SM.showDeps && SM.hover >= 0) {
            var hp = SM.stars[SM.hover];
            SM.deps.forEach(function (d) {
                if (d.from !== hp.path && d.to !== hp.path) return;
                var other = SM.stars.filter(function (s) { return s.path === (d.from === hp.path ? d.to : d.from); })[0];
                if (!other) return;
                var a = project(hp), b = project(other);
                ctx.strokeStyle = 'rgba(110,160,255,0.35)'; ctx.lineWidth = 1;
                ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
            });
        }

        // 星星（按 z 排序，远的先画）
        var order = SM.stars.map(function (s, i) { return i; }).sort(function (a, b) { return project(SM.stars[b]).z - project(SM.stars[a]).z; });
        order.forEach(function (i) {
            var s = SM.stars[i];
            if (SM.replayOn && s.mtime > replayMin) return; // 时间回放：未点亮的星不显示
            // 三期：搜索/过滤——不匹配的星淡化
            var dimmed = hasActiveFilter() && !matchFilter(s);
            if (dimmed) {
                var pr0 = project(s);
                ctx.fillStyle = 'rgba(120,130,160,0.15)';
                ctx.beginPath(); ctx.arc(pr0.x, pr0.y, Math.max(0.6, s.r * pr0.s * SM.zoom * 0.6), 0, Math.PI * 2); ctx.fill();
                return;
            }
            var pr = project(s);
            var sel = App._filetree && App._filetree._ftSelected && App._filetree._ftSelected[s.path];
            var hot = (i === SM.hover);
            var r = Math.max(0.6, s.r * pr.s * SM.zoom * (hot ? 1.5 : 1));
            var c = s.c, br = s.bright;
            // 三期：孤立文件检测——无依赖边的星用暗红色
            if (SM.showIso && SM.isoSet && SM.isoSet[s.path]) { c = [200, 70, 70]; br = Math.max(br, 0.8); }
            // 光晕
            var g2 = ctx.createRadialGradient(pr.x, pr.y, 0, pr.x, pr.y, r * 4);
            g2.addColorStop(0, 'rgba(' + c[0] + ',' + c[1] + ',' + c[2] + ',' + (0.55 * br) + ')');
            g2.addColorStop(1, 'rgba(0,0,0,0)');
            ctx.fillStyle = g2;
            ctx.beginPath(); ctx.arc(pr.x, pr.y, r * 4, 0, Math.PI * 2); ctx.fill();
            // 星体
            ctx.fillStyle = 'rgba(' + Math.min(255, c[0] * br + 60) + ',' + Math.min(255, c[1] * br + 60) + ',' + Math.min(255, c[2] * br + 60) + ',' + (0.9 * br + 0.1) + ')';
            ctx.beginPath(); ctx.arc(pr.x, pr.y, r, 0, Math.PI * 2); ctx.fill();
            // 选中圈
            if (sel) {
                ctx.strokeStyle = '#6fff9e'; ctx.lineWidth = 1.5;
                ctx.beginPath(); ctx.arc(pr.x, pr.y, r + 4, 0, Math.PI * 2); ctx.stroke();
            }
            // hover 标签
            if (hot) {
                ctx.fillStyle = 'rgba(210,225,255,0.95)'; ctx.font = '12px sans-serif';
                ctx.fillText(s.name, pr.x, pr.y - r - 8);
            }
        });
    }
    function render() {
        if (!SM.canvas) return;
        if (!SM.raf) SM.raf = requestAnimationFrame(loop);
    }
    function loop() {
        SM.raf = 0;
        if (!SM.open) return;
        /* 【FPS 自动降级】全局帧率过低时星图暂停重绘（保留最后一帧，不闪黑） */
        if (window.FpsGuard && !window.FpsGuard.allow('starmap')) { SM.raf = requestAnimationFrame(loop); return; }
        draw();
        SM.raf = requestAnimationFrame(loop);
    }

    // ---------- 交互 ----------
    function canvasPos(e) {
        var rect = SM.canvas.getBoundingClientRect();
        return { x: e.clientX - rect.left, y: e.clientY - rect.top };
    }
    function pick(px, py) {
        var best = -1, bd = 1e9;
        SM.stars.forEach(function (s, i) {
            if (SM.replayOn && !starLit(s)) return;
            if (hasActiveFilter() && !matchFilter(s)) return; // 被过滤掉的星不可选中
            var pr = project(s);
            var r = Math.max(3, s.r * pr.s * SM.zoom) + 5;
            var d = (pr.x - px) * (pr.x - px) + (pr.y - py) * (pr.y - py);
            if (d < r * r && d < bd) { bd = d; best = i; }
        });
        return best;
    }
    function starLit(s) {
        if (!SM.replayOn || SM.replayIdx < 0 || !SM._replayTimes) return true;
        return s.mtime <= SM._replayTimes[SM.replayIdx];
    }

    function initEvents() {
        var cv = SM.canvas;
        cv.addEventListener('mousedown', function (e) {
            if (e.button !== 0) return;
            var p = canvasPos(e);
            SM.dragging = true; SM.moved = false;
            SM.lastX = e.clientX; SM.lastY = e.clientY;
            var onStar = pick(p.x, p.y) >= 0;
            if (!onStar) { SM.selecting = true; SM.selStartX = p.x; SM.selStartY = p.y; }
            e.preventDefault();
        });
        window.addEventListener('mousemove', function (e) {
            if (!SM.open) return;
            var p = canvasPos(e);
            if (SM.dragging) {
                var dx = e.clientX - SM.lastX, dy = e.clientY - SM.lastY;
                if (Math.abs(dx) + Math.abs(dy) > 2) SM.moved = true;
                if (e.shiftKey || SM.selecting) {
                    // 框选（Shift 拖拽 或 空白处拖拽）
                    var box = document.getElementById('smSelectBox');
                    if (box) {
                        box.style.display = 'block';
                        box.style.left = Math.min(SM.selStartX, p.x) + 'px';
                        box.style.top = Math.min(SM.selStartY, p.y) + 'px';
                        box.style.width = Math.abs(p.x - SM.selStartX) + 'px';
                        box.style.height = Math.abs(p.y - SM.selStartY) + 'px';
                    }
                } else if (e.altKey || e.ctrlKey) {
                    // Alt/Ctrl+拖拽：平移
                    SM.panX += dx / SM.zoom; SM.panY += dy / SM.zoom;
                } else {
                    // 旋转
                    SM.rotY += dx * 0.005; SM.rotX = Math.max(-1.4, Math.min(1.4, SM.rotX + dy * 0.005));
                }
                SM.lastX = e.clientX; SM.lastY = e.clientY;
            } else {
                // hover
                var idx = pick(p.x, p.y);
                if (idx !== SM.hover) { SM.hover = idx; updateTooltip(idx, p); }
                else if (idx >= 0) positionTooltip(p);
            }
        });
        window.addEventListener('mouseup', function (e) {
            if (!SM.open || !SM.dragging) return;
            SM.dragging = false;
            var box = document.getElementById('smSelectBox');
            var p = canvasPos(e);
            if (SM.selecting && box && box.style.display !== 'none') {
                var x1 = Math.min(SM.selStartX, p.x), x2 = Math.max(SM.selStartX, p.x);
                var y1 = Math.min(SM.selStartY, p.y), y2 = Math.max(SM.selStartY, p.y);
                if (x2 - x1 > 4 && y2 - y1 > 4) applyBoxSelect(x1, y1, x2, y2, e.shiftKey);
                box.style.display = 'none';
            } else if (!SM.moved && e.button === 0) {
                // 单击星星：切换选中
                var idx = pick(p.x, p.y);
                if (idx >= 0 && App._filetree) {
                    var path = SM.stars[idx].path;
                    if (App._filetree._ftSelected) {
                        if (App._filetree._ftSelected[path]) delete App._filetree._ftSelected[path];
                        else App._filetree._ftSelected[path] = true;
                    }
                    try { if (App._renderThumbs) App._renderThumbs(); } catch (err) {}
                }
            }
            SM.selecting = false;
        });
        cv.addEventListener('wheel', function (e) {
            e.preventDefault();
            SM.zoom = Math.max(0.2, Math.min(6, SM.zoom * (e.deltaY < 0 ? 1.12 : 0.89)));
        }, { passive: false });

        // 防止拖拽选中文本
        cv.addEventListener('selectstart', function (e) { e.preventDefault(); });
    }

    function applyBoxSelect(x1, y1, x2, y2, subtract) {
        var sel = App._filetree && App._filetree._ftSelected;
        if (!sel) return;
        var hit = [];
        SM.stars.forEach(function (s) {
            if (!starLit(s)) return;
            var pr = project(s);
            if (pr.x >= x1 && pr.x <= x2 && pr.y >= y1 && pr.y <= y2) hit.push(s.path);
        });
        if (subtract) hit.forEach(function (p) { delete sel[p]; });   // Shift 框选 = 减选
        else hit.forEach(function (p) { sel[p] = true; });          // 普通框选 = 加选
        try { if (App._renderThumbs) App._renderThumbs(); } catch (e) {}
        var foot = document.getElementById('starmapInfo');
        if (foot) foot.textContent = (subtract ? '已减选 ' : '已选中 ') + hit.length + ' 个文件';
    }

    // ---------- Tooltip ----------
    function updateTooltip(idx, p) {
        var tt = document.getElementById('smTooltip');
        if (!tt) return;
        if (idx < 0) { tt.style.display = 'none'; return; }
        var s = SM.stars[idx];
        var ageDays = Math.floor((Date.now() - s.mtime) / 86400000);
        tt.innerHTML = '<div class="sm-tt-name">' + esc(s.name) + (s.cmp ? ' <span style="color:#ffcf78">⟷对比</span>' : '') + '</div>' +
            '<div class="sm-tt-sub">' + esc(s.rel) + '</div>' +
            '<div class="sm-tt-sub">' + fmtSize(s.size) + ' · ' + fmtTime(s.mtime) + ' (' + (ageDays < 1 ? '今天' : ageDays + ' 天前') + ')</div>' +
            (s.heat ? '<div class="sm-tt-sub" style="color:#ff9a6a;">🔥 近180天 ' + s.heat + ' 次提交</div>' : '') +
            (SM.showIso && SM.isoSet && SM.isoSet[s.path] ? '<div class="sm-tt-sub" style="color:#e06a6a;">🪐 孤立文件（无依赖边）</div>' : '') +
            '<div class="sm-tt-sub">' + (SM.showDeps ? '依赖线已开启' : '单击选中/取消 · Shift 框选减选') + '</div>';
        tt.style.display = 'block';
        positionTooltip(p);
    }
    function positionTooltip(p) {
        var tt = document.getElementById('smTooltip');
        if (!tt) return;
        var w = SM.wrap.offsetWidth, h = SM.wrap.offsetHeight;
        var x = p.x + 14, y = p.y + 14;
        if (x + 320 > w) x = p.x - 334;
        if (y + 90 > h) y = p.y - 96;
        tt.style.left = Math.max(4, x) + 'px'; tt.style.top = Math.max(4, y) + 'px';
    }

    // ---------- 工具栏 ----------
    function initToolbar() {
        var refresh = document.getElementById('smRefreshBtn');
        if (refresh) refresh.addEventListener('click', loadScan);
        var reset = document.getElementById('smResetBtn');
        if (reset) reset.addEventListener('click', function () {
            SM.rotX = -0.35; SM.rotY = 0; SM.zoom = 1; SM.panX = 0; SM.panY = 0; render();
        });
        var deps = document.getElementById('smDepsBtn');
        if (deps) deps.addEventListener('click', function () {
            SM.showDeps = !SM.showDeps;
            deps.classList.toggle('active', SM.showDeps);
            render();
        });
        var replay = document.getElementById('smReplayBtn');
        if (replay) replay.addEventListener('click', function () {
            SM.replayOn = !SM.replayOn;
            replay.classList.toggle('active', SM.replayOn);
            var bar = document.getElementById('smReplayBar');
            if (bar) bar.classList.toggle('show', SM.replayOn);
            if (SM.replayOn) {
                // 按 mtime 升序生成时间轴
                var ts = SM.stars.map(function (s) { return s.mtime; }).sort(function (a, b) { return a - b; });
                SM._replayTimes = ts;
                SM.replayIdx = ts.length - 1;
                var slider = document.getElementById('smReplaySlider');
                if (slider) { slider.max = Math.max(0, ts.length - 1); slider.value = SM.replayIdx; }
                updateReplayLabel();
            } else { SM.replayIdx = -1; render(); }
        });
        var slider = document.getElementById('smReplaySlider');
        if (slider) slider.addEventListener('input', function () {
            SM.replayIdx = parseInt(this.value, 10) || 0;
            updateReplayLabel(); render();
        });
        var close = document.getElementById('starmapCloseBtn');
        if (close) close.addEventListener('click', App.closeStarmapPanel);

        // ---------- 三期：搜索 / 过滤 ----------
        var searchTimer = 0;
        var searchInput = document.getElementById('smSearchInput');
        if (searchInput) searchInput.addEventListener('input', function () {
            clearTimeout(searchTimer);
            searchTimer = setTimeout(function () {
                SM.search = (searchInput.value || '').trim().toLowerCase();
                updateFilterInfo(); render();
            }, 150);
        });
        ['smFilterType', 'smFilterSize', 'smFilterAge'].forEach(function (id) {
            var el = document.getElementById(id);
            if (!el) return;
            el.addEventListener('change', function () {
                if (id === 'smFilterType') SM.filterType = el.value;
                if (id === 'smFilterSize') SM.filterSize = el.value;
                if (id === 'smFilterAge') SM.filterAge = el.value;
                updateFilterInfo(); render();
            });
        });
        function updateFilterInfo() {
            var foot = document.getElementById('starmapInfo');
            if (foot && hasActiveFilter()) foot.textContent = '匹配 ' + filteredCount() + ' / ' + SM.stars.length + ' 颗星';
        }

        // ---------- 三期：Git 热力层 ----------
        var gitBtn = document.getElementById('smGitBtn');
        if (gitBtn) gitBtn.addEventListener('click', function () {
            SM.showGitHeat = !SM.showGitHeat;
            gitBtn.classList.toggle('active', SM.showGitHeat);
            buildStars(); // 颜色在 buildStars 中重算
        });

        // ---------- 三期：孤立文件检测 ----------
        var isoBtn = document.getElementById('smIsoBtn');
        if (isoBtn) isoBtn.addEventListener('click', function () {
            SM.showIso = !SM.showIso;
            isoBtn.classList.toggle('active', SM.showIso);
            var n = 0;
            if (SM.isoSet) for (var k in SM.isoSet) n++;
            var foot = document.getElementById('starmapInfo');
            if (foot && SM.showIso) foot.textContent = '孤立文件（无依赖边）：' + n + ' 个（暗红色）';
            render();
        });

        // ---------- 三期：双项目对比 ----------
        var cmpBtn = document.getElementById('smCompareBtn');
        if (cmpBtn) cmpBtn.addEventListener('click', toggleCompare);
    }

    // ---------- 双项目对比模式（三期） ----------
    function toggleCompare() {
        var cmpBtn = document.getElementById('smCompareBtn');
        if (SM.showCompare) { // 关闭对比
            SM.showCompare = false;
            SM.compare = null;
            if (cmpBtn) cmpBtn.classList.remove('active');
            buildStars();
            return;
        }
        // 弹窗输入第二个项目路径
        // 【修复】_dlgPrompt 返回 Promise（zf-dialog-shim.js），改为 .then 链取值
        _dlgPrompt('输入第二个项目的完整路径（将与当前项目并排显示，金色星系）：\n例如 F:\\\\其他项目目录', '')
            .then(function (p2) {
                if (!p2) return;
                SM.compare = { root: norm(p2), files: [], deps: [], stars: [] };
                SM.showCompare = true;
                if (cmpBtn) cmpBtn.classList.add('active');
                var foot = document.getElementById('starmapInfo');
                if (foot) foot.textContent = '对比项目扫描中…';
                fetch('/api/starmap/scan?path=' + encodeURIComponent(SM.compare.root), { cache: 'no-store' })
                    .then(function (r) { return r.json(); })
                    .then(function (d) {
                        if (!d || !d.ok) {
                            if (foot) foot.textContent = '对比项目加载失败：' + (d && d.error || '未知错误');
                            SM.showCompare = false; SM.compare = null;
                            if (cmpBtn) cmpBtn.classList.remove('active');
                            return;
                        }
                        SM.compare.files = d.files || [];
                        SM.compare.root = d.root || SM.compare.root;
                        // 金色系（与主项目的类型色区分）
                        SM.compare.colorSet = [
                            [255, 205, 100], [255, 180, 90], [255, 230, 150], [255, 160, 80], [240, 195, 120]
                        ];
                        buildStars();
                        if (foot) foot.textContent = '对比：主项目 ' + SM.stars.length + ' 星 + 对比项目 ' + (SM.compare.files.length) + ' 星（金色系，偏移 700px 并排）';
                    })
                    .catch(function (e) {
                        if (foot) foot.textContent = '对比项目加载失败：' + e;
                        SM.showCompare = false; SM.compare = null;
                        if (cmpBtn) cmpBtn.classList.remove('active');
                    });
            });
    }

    // 对比项目：为每个一级目录 g 计算偏移（金色星系整体放在 X 正方向）
    function compareOffsetFor(g) {
        // 简单方案：整个对比项目统一偏移到主项目旁边
        return { x: 700, z: 0 };
    }

    // buildStars 时若开启对比，把对比项目作为附加星系加入
    function appendCompareStars() {
        var cmp = SM.compare;
        if (!cmp || !cmp.files.length) return;
        // 按一级目录分簇（同主项目逻辑）
        var groups = {};
        cmp.files.forEach(function (f) {
            var rel = f.path.slice(cmp.root.length).replace(/^[\\\/]+/, '');
            var parts = rel.split(/[\\\/]/);
            var g = parts.length > 1 ? parts[0] : '';
            (groups[g] = groups[g] || []).push({ f: f, rel: rel });
        });
        var keys = Object.keys(groups);
        var R = 260, base = 700; // 对比星系中心偏移
        keys.forEach(function (g, gi) {
            var ang = (gi / keys.length) * Math.PI * 2;
            var cx = base + Math.cos(ang) * R * 0.5;
            var cz = Math.sin(ang) * R * 0.5;
            var cy = (Math.random() - 0.5) * 100;
            var items = groups[g];
            SM.clusters.push({ name: '⟷ ' + (g || '(根目录)'), x: cx, y: cy, z: cz, count: items.length, cmp: true });
            items.forEach(function (it) {
                var u = Math.random(), v = Math.random();
                var r = 30 + 80 * Math.cbrt(Math.random());
                var th = u * Math.PI * 2, ph = Math.acos(2 * v - 1);
                var sz = Math.max(1.2, Math.min(9, 1.2 + 2.2 * Math.log10(Math.max(1024, it.f.size) / 1024 + 1)));
                var ageDays = (Date.now() - (it.f.mtime || 0)) / 86400000;
                var bright = Math.max(0.45, Math.min(1, 1.25 - ageDays / 60));
                var ci = Math.floor(Math.random() * cmp.colorSet.length);
                var c = cmp.colorSet[ci];
                SM.stars.push({
                    path: it.f.path, name: it.f.name, rel: it.rel, size: it.f.size,
                    mtime: it.f.mtime || 0, idx: SM.stars.length,
                    x: cx + r * Math.sin(ph) * Math.cos(th),
                    y: cy + r * Math.cos(ph) * 0.7,
                    z: cz + r * Math.sin(ph) * Math.sin(th),
                    r: sz, c: c, bright: bright, g: g, cmp: true
                });
            });
        });
    }
    function updateReplayLabel() {
        var lab = document.getElementById('smReplayTime');
        if (lab && SM._replayTimes && SM.replayIdx >= 0) {
            lab.textContent = fmtTime(SM._replayTimes[SM.replayIdx]) + ' (' + (SM.replayIdx + 1) + '/' + SM._replayTimes.length + ')';
        }
    }

    // ---------- 启动 ----------
    function init() {
        SM.canvas = document.getElementById('smCanvas');
        SM.wrap = document.getElementById('smCanvasWrap');
        if (!SM.canvas) return;
        SM.ctx = SM.canvas.getContext('2d');
        function resize() {
            if (!SM.wrap) return;
            SM.canvas.width = SM.wrap.clientWidth;
            SM.canvas.height = SM.wrap.clientHeight;
            render();
        }
        // 【防闪烁】F12 开 DevTools 会连发 resize，加 200ms 防抖，避免整块星图反复重绘
        var _rszT = null;
        window.addEventListener('resize', function () {
            if (_rszT) clearTimeout(_rszT);
            _rszT = setTimeout(function () { resize(); _rszT = null; }, 200);
        });
        // 面板打开时也要重设尺寸（display 变化后 clientWidth 才有值）
        var mo = new MutationObserver(function () { setTimeout(resize, 50); });
        mo.observe(document.getElementById('starmapPanel'), { attributes: true, attributeFilter: ['class'] });
        initEvents();
        initToolbar();
        setTimeout(resize, 200);
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();

    window.App = App;
})();
;

/* ==== app-taskpanel.js ==== */

/* 自研对话框 shim 已抽取至公共 zf-dialog-shim.js（S4 去重 2026-11-22），本文件不再重复注入 */

﻿// ========== app-taskpanel.js - 右侧任务清单面板 ==========
// 当存在任务清单时显示浮动按钮，点击展开右侧面板查看所有任务进度
Object.assign(App, {

    // ===== 任务面板状态 =====
    _taskPanelOpen: false,
    _taskLists: [],
    _taskPollTimer: null,
    _taskHasLists: false,
    _taskRefreshVersion: 0,

    // ===== 初始化 =====
    _taskActiveTab: 'task',
    _chatPollTimer: null,

    // ===== 对话面板排序/筛选状态 =====
    _chatSortField: 'time',      // 'time' | 'status'
    _chatSortDir: 'desc',        // 'asc' | 'desc'
    _chatStatusFilter: 'all',    // 'all' | 'busy' | 'idle' | 'queued' | 'stopped'
    _chatProjectFilter: 'all',   // 'all' | '_none' | 项目id
    _chatParentOnly: false,      // true=只看父对话（隐藏策划师/审核员/施工队/总结师子对话）
    _chatExpandedIds: {},        // 对话面板中已展开问题列表的对话 id 集合

    _initTaskPanel: function() {
        var self = this;


        // 热更新安全：清理上一实例遗留的幽灵定时器
        if (self._taskPollTimer) { clearInterval(self._taskPollTimer); self._taskPollTimer = null; }
        if (self._chatPollTimer) { clearInterval(self._chatPollTimer); self._chatPollTimer = null; }
        if (window.__taskPollTimer) { clearInterval(window.__taskPollTimer); window.__taskPollTimer = null; }
        if (window.__chatPollTimer) { clearInterval(window.__chatPollTimer); window.__chatPollTimer = null; }

        // 任务/对话按钮不单独绑定：统一由下方 document 委托处理（.zf-dock-tab，含 toggle 开关逻辑），避免双重监听竞态（先开后关）

        // 绑定 Tab 切换（事件委托：底栏/面板内 .tp-tab 统一生效）
        document.addEventListener('click', function(e) {
            var tab = e.target.closest ? e.target.closest('.tp-tab') : null;
            if (tab && !tab.classList.contains('task-panel-close')) {
                // 底栏 dock 按钮由下方 .zf-dock-tab 委托统一处理（含 toggle 判断），
                // 这里只处理面板内部的 tab，避免先 switch 后被误判为 toggle 而直接关闭面板
                if (tab.classList.contains('zf-dock-tab')) return;
                self._switchTab(tab.getAttribute('data-tab'));
            }
        });
        // 底栏全部栏目按钮：统一事件委托 —— 点击打开对应栏目；再次点击当前栏目则关闭面板
        document.addEventListener('click', function(e) {
            var b = e.target.closest ? e.target.closest('.zf-dock-tab') : null;
            if (!b) return;
            var tab = b.getAttribute('data-tab');
            if (!tab) return;
            var panel = document.getElementById('taskPanel');
            var isOpen = panel && panel.classList.contains('open');
            if (isOpen && self._taskActiveTab === tab) {
                self.closeTaskPanel(); // 再次点击当前栏目 = 关闭侧边栏
            } else {
                self._switchTab(tab);
                self.openTaskPanel();
            }
        });

        // 绑定面板关闭按钮
        var closeBtn = document.getElementById('taskPanelCloseBtn');
        if (closeBtn) {
            closeBtn.addEventListener('click', function() {
                self.closeTaskPanel();
            });
        }

        // 点击遮罩关闭
        var overlay = document.getElementById('taskPanelOverlay');
        if (overlay) {
            overlay.addEventListener('click', function() {
                self.closeTaskPanel();
            });
        }

        // 恢复用户上次调整后的面板宽度，并绑定拖拽
        // 底栏固定显示（不再注入收/展把手）

        // 恢复用户上次的面板宽度（纯前端拖拽）
        this._initTaskPanelResize();

        // 首次加载：后端 /api/tools/task_list 接口已恢复，拉取一次任务列表
        this.refreshTaskPanel();

        // 启动轮询：刷新对话状态 + 任务列表（面板打开时更频繁刷新任务）
        this._taskPollTimer = setInterval(function() {
            self._updateChatStatusButton();
            if (self._taskPanelOpen) {
                if (self._taskActiveTab === 'chat') {
                    self._renderChatPanel();
                } else {
                    self.refreshTaskPanel();
                }
            }
        }, 5000);
        // 存到全局变量，热更新后也能清理
        window.__taskPollTimer = this._taskPollTimer;
        window.__chatPollTimer = this._chatPollTimer;
    },

    _initTaskPanelResize: function() {
        var panel = document.getElementById('taskPanel');
        var handle = document.getElementById('taskPanelResizeHandle');
        if (!panel || !handle || handle.dataset.bound === '1') return;
        handle.dataset.bound = '1';
        var baseWidth = 360;
        var minWidth = 280;
        var maxWidth = Math.max(minWidth, Math.floor(window.innerWidth * 0.75));
        var offset = parseInt(UserSettings.get('taskPanelWidthOffset'), 10);
        if (!Number.isFinite(offset)) offset = 290; // 默认宽度 360+290=650px（加宽：容纳长任务/超长计划/历史面板）
        var applyWidth = function(width) {
            width = Math.max(minWidth, Math.min(maxWidth, width));
            panel.style.setProperty('--task-panel-width', width + 'px');
            UserSettings.set('taskPanelWidthOffset', String(width - baseWidth));
        };
        applyWidth(baseWidth + offset);
        var dragging = false;
        handle.addEventListener('pointerdown', function(event) {
            dragging = true;
            handle.classList.add('is-dragging');
            handle.setPointerCapture(event.pointerId);
            event.preventDefault();
        });
        handle.addEventListener('pointermove', function(event) {
            if (!dragging) return;
            applyWidth(window.innerWidth - event.clientX);
        });
        handle.addEventListener('pointerup', function(event) {
            dragging = false;
            handle.classList.remove('is-dragging');
            if (handle.hasPointerCapture(event.pointerId)) handle.releasePointerCapture(event.pointerId);
        });
        handle.addEventListener('pointercancel', function() {
            dragging = false;
            handle.classList.remove('is-dragging');
        });
    },

    // ===== Tab 切换 =====
    _switchTab: function(tab) {
        this._taskActiveTab = tab;
        var tabs = document.querySelectorAll('.tp-tab');
        tabs.forEach(function(t) {
            if (t.getAttribute('data-tab') === tab) t.classList.add('active');
            else t.classList.remove('active');
        });
        // 极简底栏：高亮当前栏目 + 头部显示栏目名
        var nameMap = { chat: '对话', task: '任务', longplan: '长任务', goal: '目标', memory: '记忆', history: '历史', model: '模型' };
        var nameEl = document.getElementById('tpActiveTabName');
        if (nameEl) nameEl.textContent = nameMap[tab] || tab;
        document.querySelectorAll('.zf-dock-tab').forEach(function(t) {
            if (t.getAttribute('data-tab') === tab) t.classList.add('zf-dock-active');
            else t.classList.remove('zf-dock-active');
        });
        var taskBody = document.getElementById('taskPanelBody');
        var chatBody = document.getElementById('chatPanelBody');
        var historyBody = document.getElementById('historyPanelBody');
        var modelBody = document.getElementById('modelPanelBody');
        var goalBody = document.getElementById('goalPanelBody');
        var memoryBody = document.getElementById('memoryPanelBody');
        var searchBar = document.getElementById('chatSearchBar');
        // 通用：默认隐藏 goal 面板，只有 goal Tab 再打开（避免各分支重复写）
        var showGoal = false;
        if (tab === 'chat') {
            if (taskBody) taskBody.style.display = 'none';
            var lpHide0 = document.getElementById('longPlanPanelBody');
            if (lpHide0) lpHide0.style.display = 'none';
            if (chatBody) chatBody.style.display = '';
            if (historyBody) historyBody.style.display = 'none';
            if (modelBody) modelBody.style.display = 'none';
            if (searchBar) searchBar.style.display = '';
            this._renderChatPanel();
        } else if (tab === 'history') {
            if (taskBody) taskBody.style.display = 'none';
            var lpHide1 = document.getElementById('longPlanPanelBody');
            if (lpHide1) lpHide1.style.display = 'none';
            if (chatBody) chatBody.style.display = 'none';
            if (historyBody) historyBody.style.display = '';
            if (modelBody) modelBody.style.display = 'none';
            if (searchBar) searchBar.style.display = 'none';
            this._loadHistoryPanel();
        } else if (tab === 'longplan') {
            if (taskBody) taskBody.style.display = 'none';
            if (chatBody) chatBody.style.display = 'none';
            if (historyBody) historyBody.style.display = 'none';
            if (modelBody) modelBody.style.display = 'none';
            var lpBody = document.getElementById('longPlanPanelBody');
            if (lpBody) lpBody.style.display = '';
            if (searchBar) searchBar.style.display = 'none';
            if (this._loadLongPlanPanel) {
                this._loadLongPlanPanel();
            } else {
                console.warn('[TaskPanel] _loadLongPlanPanel 尚未就绪（app-longplan-panel.js 未加载完成）');
            }
        } else if (tab === 'goal') {
            if (taskBody) taskBody.style.display = 'none';
            var lpHideG = document.getElementById('longPlanPanelBody');
            if (lpHideG) lpHideG.style.display = 'none';
            if (chatBody) chatBody.style.display = 'none';
            if (historyBody) historyBody.style.display = 'none';
            if (modelBody) modelBody.style.display = 'none';
            if (searchBar) searchBar.style.display = 'none';
            if (goalBody) goalBody.style.display = '';
            showGoal = true;
            if (this._loadGoalPanel) {
                this._loadGoalPanel();
            } else {
                console.warn('[TaskPanel] _loadGoalPanel 尚未就绪（app-goal-panel.js 未加载完成）');
            }
} else if (tab === 'memory') {
            if (taskBody) taskBody.style.display = 'none';
            var lpHideM = document.getElementById('longPlanPanelBody');
            if (lpHideM) lpHideM.style.display = 'none';
            if (chatBody) chatBody.style.display = 'none';
            if (historyBody) historyBody.style.display = 'none';
            if (modelBody) modelBody.style.display = 'none';
            if (searchBar) searchBar.style.display = 'none';
            if (memoryBody) memoryBody.style.display = '';
            if (this._loadMemoryPanel) {
                this._loadMemoryPanel();
            } else {
                console.warn('[TaskPanel] _loadMemoryPanel 尚未就绪（app-memory-panel.js 未加载完成）');
            }
        } else if (tab === 'model') {
            if (taskBody) taskBody.style.display = 'none';
            var lpBody2 = document.getElementById('longPlanPanelBody');
            if (lpBody2) lpBody2.style.display = 'none';
            if (chatBody) chatBody.style.display = 'none';
            if (historyBody) historyBody.style.display = 'none';
            if (modelBody) modelBody.style.display = '';
            if (searchBar) searchBar.style.display = 'none';
            this._loadModelPanel();
        } else {
            if (taskBody) taskBody.style.display = '';
            var lpBody0 = document.getElementById('longPlanPanelBody');
            if (lpBody0) lpBody0.style.display = 'none';
            if (chatBody) chatBody.style.display = 'none';
            if (historyBody) historyBody.style.display = 'none';
            if (modelBody) modelBody.style.display = 'none';
            if (searchBar) searchBar.style.display = 'none';
            this.refreshTaskPanel();
        }
        // 通用收尾：非 goal/memory Tab 一律隐藏 goal 与 memory 面板
        if (goalBody && !showGoal) goalBody.style.display = 'none';
        if (memoryBody && tab !== 'memory') memoryBody.style.display = 'none';
    },

    _loadModelPanel: function() {
        var body = document.getElementById('modelPanelBody');
        if (!body) return;
        var self = this;
        // 性能优化：优先展示缓存（秒开），后台再刷新最新数据（60 秒内的数据直接复用，不再发请求）
        var now = Date.now();
        if (self._modelPanelCache && self._modelPanelCacheAt && now - self._modelPanelCacheAt < 60000) {
            self._renderModelPanel(body, self._modelPanelCache);
            return;
        }
        if (self._modelPanelCache) {
            self._renderModelPanel(body, self._modelPanelCache);
        } else {
            body.innerHTML = '<div class="tp-empty">正在统计今日大模型...</div>';
        }
        // 轻量聚合接口：一次请求拿全部统计（后端一条 SQL 按模型 ID 分组），不再逐页串行拉取
        fetch('/api/db/model-stats/today').then(function(response) { return response.json(); }).then(function(result) {
            if (result && result.ok && Array.isArray(result.data)) {
                self._modelPanelCache = result.data;
                self._modelPanelCacheAt = Date.now();
                self._renderModelPanel(body, result.data);
            } else if (!self._modelPanelCache) {
                body.innerHTML = '<div class="tp-empty">暂无大模型对话</div>';
            }
        }).catch(function() {
            if (!self._modelPanelCache) body.innerHTML = '<div class="tp-empty">大模型统计加载失败</div>';
        });
    },

    _renderModelPanel: function(body, stats) {
            // 兼容两种数据源：新聚合接口 [{model_id, cnt}] / 旧记录数组（保留容错）
            var counts = {};
            (stats || []).forEach(function(item) {
                if (item && typeof item.cnt !== 'undefined') {
                    var name = String(item.model_id || '').trim();
                    if (name) counts[name] = (counts[name] || 0) + parseInt(item.cnt, 10);
                } else if (item) {
                    var m = String(item.model_id || item.modelId || item.model || '').trim();
                    if (m) counts[m] = (counts[m] || 0) + 1;
                }
            });
            var models = Object.keys(counts).map(function(name) { return { name: name, count: counts[name] }; }).sort(function(a, b) { return b.count - a.count || a.name.localeCompare(b.name); });
            if (!models.length) { body.innerHTML = '<div class="tp-empty">今日暂无大模型对话</div>'; return; }
            body.innerHTML = '<div class="model-panel-summary">今日已使用 ' + models.length + ' 个模型ID，共 ' + models.reduce(function(sum, item) { return sum + item.count; }, 0) + ' 条对话</div>' + models.map(function(item, index) { return '<div class="model-stat-card"><span class="model-stat-rank">' + (index + 1) + '</span><span class="model-stat-name"></span><span class="model-stat-count">' + item.count + ' 条</span></div>'; }).join('');
            body.querySelectorAll('.model-stat-name').forEach(function(element, index) { element.textContent = models[index].name; });
    },

    _loadHistoryPanel: function() {
        var self = this;
        var body = document.getElementById('historyPanelBody');
        if (!body) return;
        // 历史面板每次打开都读取最新数据，避免发送消息后继续显示旧的空状态。
        this._historyRecords = null;
        // 每个会话当前已加载的对话数（按天分页状态），key = "YYYY-MM-DD"
        this._historyDayLoaded = {};

        body.innerHTML = '<div class="tp-empty">正在加载历史提问...</div>';
        // 防后台标签节流：fetch 加超时（8s），超时/失败自动重试 2 次，仍失败给"重试"按钮
        var attempt = 0;
        var loadOnce = function() {
            attempt++;
            fetch('/api/db/chat-history/all?initial=5', { cache: 'no-store' }).then(function(response) {
                return response.json();
            }).then(function(result) {
                if (!result || !result.ok || !result.data || !Array.isArray(result.data.days)) {
                    body.innerHTML = '<div class="tp-empty">暂无历史提问</div>';
                    return;
                }
                self._historyDays = result.data.days || [];
                self._renderHistoryPanel(body, self._historyDays);
            }).catch(function() { _histFail(); });
        };
        var _histFail = function() {
            if (attempt < 3) { setTimeout(loadOnce, 800 * attempt); return; }
            body.innerHTML = '';
            var failEl = document.createElement('div');
            failEl.className = 'tp-empty';
            var retryBtn = document.createElement('button');
            retryBtn.type = 'button'; retryBtn.textContent = '↻ 重新加载历史';
            retryBtn.style.cssText = 'margin-top:8px;padding:4px 14px;cursor:pointer;';
            retryBtn.addEventListener('click', function() { self._loadHistoryPanel(); });
            failEl.textContent = '历史提问加载失败（网络被浏览器节流或服务未响应）';
            failEl.appendChild(document.createElement('br'));
            failEl.appendChild(retryBtn);
            body.appendChild(failEl);
        };
        // 8 秒超时兜底：后台节流时请求可能永远挂起
        var timer = setTimeout(function() {
            if (self._historyDays) return; // 已成功渲染
            _histFail();
        }, 8000);
        loadOnce();
    },

    // 按天加载更多对话（每次 5 条）
    _loadMoreHistoryForDay: function(dayStr, done) {
        var self = this;
        var loaded = this._historyDayLoaded[dayStr] || 5;
        fetch('/api/db/chat-history/all?day=' + encodeURIComponent(dayStr) + '&offset=' + loaded + '&limit=5').then(function(response) {
            return response.json();
        }).then(function(result) {
            var records = (result && result.ok && Array.isArray(result.data)) ? result.data : [];
            self._historyDayLoaded[dayStr] = loaded + records.length;
            done(records, (result && result.total) || 0);
        }).catch(function() {
            // 后台节流/网络失败时重试一次，避免"加载更多"按钮卡死
            setTimeout(function() {
                fetch('/api/db/chat-history/all?day=' + encodeURIComponent(dayStr) + '&offset=' + loaded + '&limit=5').then(function(r) { return r.json(); }).then(function(result) {
                    var records = (result && result.ok && Array.isArray(result.data)) ? result.data : [];
                    self._historyDayLoaded[dayStr] = loaded + records.length;
                    done(records, (result && result.total) || 0);
                }).catch(function() { done([], 0); });
            }, 1000);
        });
    },

    _renderHistoryPanel: function(body, days) {
        var self = this;

        if (!days || !days.length) {
            body.innerHTML = '<div class="tp-empty">暂无历史提问</div>';
            return;
        }
        var now = new Date();
        var todayStr = now.getFullYear() + '-' + String(now.getMonth() + 1).padStart(2, '0') + '-' + String(now.getDate()).padStart(2, '0');
        var yesterdayDate = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1);
        var yesterdayStr = yesterdayDate.getFullYear() + '-' + String(yesterdayDate.getMonth() + 1).padStart(2, '0') + '-' + String(yesterdayDate.getDate()).padStart(2, '0');
        var fragment = document.createDocumentFragment();

        days.forEach(function(dayData) {
            var dayStr = dayData.day;
            if (!self._historyDayLoaded[dayStr]) self._historyDayLoaded[dayStr] = 5;

            var label = dayStr === todayStr ? '今天' : (dayStr === yesterdayStr ? '昨天' : dayStr);
            var details = document.createElement('details');
            details.className = 'history-day'; details.open = true;
            var summary = document.createElement('summary');
            // 不再统计整体数量，仅显示轻量的当日对话数
            summary.textContent = label + '（' + dayData.total + ' 个对话）';
            details.appendChild(summary);
            var list = document.createElement('div'); list.className = 'history-day-list';

            // 已加载的记录（每天默认前 5 条）
            var records = dayData.records || [];
            records.forEach(function(record) {
                var conversation = self._buildHistoryConversation(record);
                if (conversation) list.appendChild(conversation);
            });

            // “加载更多”按钮：每次追加 5 条
            if (records.length < dayData.total) {
                var more = document.createElement('button'); more.type = 'button'; more.className = 'history-more';
                var remaining = dayData.total - records.length;
                more.textContent = '加载更多（剩余 ' + remaining + ' 个对话）';
                more.addEventListener('click', function() {
                    more.disabled = true;
                    more.textContent = '加载中...';
                    self._loadMoreHistoryForDay(dayStr, function(newRecords, total) {
                        newRecords.forEach(function(record) {
                            var conversation = self._buildHistoryConversation(record);
                            if (conversation) list.insertBefore(conversation, more);
                        });
                        var loadedNow = (self._historyDayLoaded[dayStr] || 0);
                        if (loadedNow >= (total || dayData.total) || !newRecords.length) {
                            more.remove();
                        } else {
                            more.disabled = false;
                            more.textContent = '加载更多（剩余 ' + ((total || dayData.total) - loadedNow) + ' 个对话）';
                        }
                    });
                });
                list.appendChild(more);
            }
            details.appendChild(list); fragment.appendChild(details);
        });
        body.replaceChildren(fragment);
    },

    // 构造单个历史对话（一个对话 = 一条 user 记录）
    _buildHistoryConversation: function(record) {
        var self = this;
        if (!record) return null;
        var rawTime = Number(record.created_at || 0);
        var time = new Date(rawTime < 10000000000 ? rawTime * 1000 : rawTime);
        var conversation = document.createElement('details'); conversation.className = 'history-conversation';
        var title = document.createElement('summary');
        var contentPreview = String(record.content || record.session_name || '未命名提问');
        // ===== 对话完成率徽标（MVP：✅≥95% / ⚠️70~94% / ❌<70%，无记录不显示）=====
        var rateBadge = '';
        if (record.task_total) {
            var rate = Number(record.task_rate || 0);
            var cls = rate >= 95 ? 'ok' : (rate >= 70 ? 'warn' : 'fail');
            var icon = rate >= 95 ? '✅' : (rate >= 70 ? '⚠️' : '❌');
            rateBadge = '<span class="history-rate-badge ' + cls + '" title="对话完成率：' + rate + '%（' + (record.task_done || 0) + '/' + record.task_total + ' 个任务成功）">' + icon + ' ' + rate + '%</span>';
            title.classList.add('has-rate-badge');
        }
        // 标题文本放入独立 span：超长部分由 CSS 省略号裁剪，避免溢出压到右侧"↗"按钮
        var titleText = document.createElement('span');
        titleText.className = 'history-title-text';
        titleText.textContent = time.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) + '  ' + contentPreview.slice(0, 60);
        // 悬停显示较完整内容（后端前缀最多 200 字符）
        title.setAttribute('title', contentPreview.length > 200 ? contentPreview.slice(0, 200) + '…' : contentPreview);
        var continueBtn = document.createElement('button');
        continueBtn.type = 'button';
        continueBtn.className = 'history-continue';
        continueBtn.title = '新建对话并发送已选择的问题';
        continueBtn.setAttribute('aria-label', continueBtn.title);
        continueBtn.setAttribute('data-tooltip', continueBtn.title);
        continueBtn.textContent = '↗';
        var questionRecord = { record: { content: record.content || '' }, time: time };
        continueBtn.addEventListener('click', function(event) {
            event.preventDefault();
            event.stopPropagation();
            self._continueHistoryConversation([questionRecord]);
        });
        title.appendChild(titleText);
        if (rateBadge) title.insertAdjacentHTML('beforeend', rateBadge);
        title.appendChild(continueBtn);
        conversation.appendChild(title);
        // ===== 修复：点击标题展开该对话的完整消息（原先 details 内无内容，点开是空的）=====
        // 展开时按需拉取该会话的完整历史消息（user + assistant），轻量渲染。
        conversation.addEventListener('toggle', function() {
            if (!conversation.open) return;
            var bodyEl = conversation.querySelector('.history-questions, .history-msgs');
            if (bodyEl && bodyEl.childElementCount > 0) return; // 已加载过
            var sid = record.session_id;
            if (!sid) return;
            var loading = document.createElement('div');
            loading.className = 'history-question';
            loading.textContent = '⏳ 加载对话消息...';
            conversation.appendChild(loading);
            fetch('/api/db/chat/' + encodeURIComponent(sid)).then(function(r) { return r.json(); }).then(function(res) {
                loading.remove();
                var msgs = (res && res.ok && Array.isArray(res.data)) ? res.data : [];
                var wrap = document.createElement('div');
                wrap.className = 'history-questions';
                if (!msgs.length) {
                    var empty = document.createElement('div');
                    empty.className = 'history-question';
                    empty.textContent = '（该对话无历史消息记录）';
                    wrap.appendChild(empty);
                }
                msgs.forEach(function(m) {
                    // 展开区只展示用户提问，不展示 AI、工具与输入中消息。
                    if (m.role !== 'user') return;
                    var text = String(m.content || '').replace(/\s+/g, ' ').trim();
                    if (!text) return;
                    var line = document.createElement('div');
                    line.className = 'history-question';
                    line.textContent = text;
                    // CSS 负责单行省略；title 保留完整提问供鼠标悬停查看。
                    line.title = text;
                    wrap.appendChild(line);
                });
                conversation.appendChild(wrap);
            }).catch(function() {
                loading.remove();
                var err = document.createElement('div');
                err.className = 'history-question';
                err.textContent = '⚠️ 历史消息加载失败';
                conversation.appendChild(err);
            });
        });
        return conversation;
    },

    _continueHistoryConversation: function(questionItems) {
        var canvas = document.getElementById('canvasContent') || document.getElementById('canvasArea');
        if (!canvas || !questionItems || !questionItems.length || typeof App.createChatBox !== 'function') return;
        var rect = canvas.getBoundingClientRect();
        var box = App.createChatBox(rect.left + Math.max(40, rect.width / 2 - 220), rect.top + Math.max(40, rect.height / 2 - 180));
        if (!box) return;
        var context = questionItems.map(function(item) { return String(item.record.content || '').trim(); }).filter(Boolean).join('\n');
        var boxEl = box.el || box;
        if (!boxEl || typeof boxEl.querySelector !== 'function') return;
        var input = boxEl.querySelector('textarea');
        if (!input || !context) return;
        input.value = context;
        input.dispatchEvent(new Event('input', { bubbles: true }));
        input.focus();
        // 仅将选中的历史消息填入新对话，发送由用户确认后执行。
    },

    openTaskPanel: function() {
        var panel = document.getElementById('taskPanel');
        var overlay = document.getElementById('taskPanelOverlay');
        if (!panel) return;
        panel.classList.add('open');
        void panel.offsetWidth; // 强制回流，防止合成器跳过重绘
        if (overlay) overlay.classList.add('show');
        this._taskPanelOpen = true;
        // 【按用户要求】窗口控制条(最小化/最大化/关闭)固定在右上角不再移动，面板打开时置顶即可
        // 右下角底栏跟随隐藏（下滑动画），把手留出可展开
        // 底栏固定显示，无需同步隐藏
        if (this._taskActiveTab === 'chat') {
            this._renderChatPanel();
        } else {
            this.refreshTaskPanel();
        }
    },

    closeTaskPanel: function() {
        var panel = document.getElementById('taskPanel');
        var overlay = document.getElementById('taskPanelOverlay');
        if (!panel) return;
        panel.classList.remove('open');
        if (overlay) overlay.classList.remove('show');
        this._taskPanelOpen = false;
        // 底栏跟随恢复（滑回动画）
        // 底栏固定显示，无需同步隐藏
        // 面板关闭后取消底栏按钮高亮，避免对话已关闭仍显示蓝色激活态
        document.querySelectorAll('.zf-dock-tab.zf-dock-active').forEach(function(b){ b.classList.remove('zf-dock-active'); });
        document.querySelectorAll('.tp-tab.active').forEach(function(b){ b.classList.remove('active'); });
    },

    // Remove task lists owned by a chat as soon as that chat is closed.
    _cleanupTaskListsForChat: function(chatId) {
        if (!chatId) return;
        // Invalidate in-flight aggregate reads so a closing chat cannot reappear on completion.
        this._taskRefreshVersion++;
        this._taskLists = (this._taskLists || []).filter(function(list) {
            return String(list.chat_id || '') !== String(chatId);
        });
        this._taskHasLists = this._taskLists.length > 0;
        this._updateTaskButton();
        if (this._taskPanelOpen) this._renderTaskPanel();
        // ✅ 5.0.0 修复：原 fetch /api/tools/task_list 已 404，改用 Tools.task_list（如可用）
        // 清理操作不需要重新拉取数据，本地已过滤即可；如需通知后端则走 Tools 静默调用
        try {
            if (typeof Tools !== 'undefined' && typeof Tools.execute === 'function') {
                Tools.execute('task_list', { action: 'delete', chat_id: String(chatId) }, { chatId: String(chatId) })
                    .catch(function(err) { console.warn('[TaskPanel] cleanup tool unavailable:', err && err.message); });
            }
        } catch (e) {
            console.warn('[TaskPanel] cleanup skipped:', e && e.message);
        }
    },

    // ===== 刷新任务面板（聚合所有当前打开对话的任务） =====
    refreshTaskPanel: function() {
        var self = this;
        var refreshVersion = ++this._taskRefreshVersion;
        var chatIds = (this.chatBoxes || []).map(function(chat) {
            return chat && chat.id ? String(chat.id).trim() : '';
        }).filter(Boolean);

        if (typeof Tools === 'undefined' || typeof Tools.execute !== 'function' || chatIds.length === 0) {
            self._taskLists = [];
            self._taskHasLists = false;
            self._updateTaskButton();
            if (self._taskPanelOpen) self._renderTaskPanel();
            return;
        }

        // 每个 task_list 都绑定其来源对话；并行查询后只保留当前仍打开的对话任务。
        Promise.all(chatIds.map(function(chatId) {
            return Tools.execute('task_list', { action: 'show' }, { chatId: chatId })
                .then(function(data) {
                    // Tools.execute 返回 { success, message, html, data: 原始响应 }
                    // 后端原始响应在 data.data 里；同时兼容直接返回后端响应的情况
                    var payload = (data && data.data && typeof data.data === 'object') ? data.data : data;
                    return (payload && (payload.lists || (payload.list ? [payload.list] : []))) || [];
                })
                .catch(function(err) {
                    console.warn('[TaskPanel] unable to load tasks for ' + chatId + ':', err && err.message);
                    return [];
                });
        })).then(function(groups) {
            if (refreshVersion !== self._taskRefreshVersion) return;
            var seen = {};
            var lists = [];
            groups.forEach(function(group) {
                group.forEach(function(list) {
                    if (!list || !list.id || seen[list.id]) return;
                    seen[list.id] = true;
                    lists.push(list);
                });
            });
            self._taskLists = lists;
            self._taskHasLists = lists.length > 0;
            self._updateTaskButton();
            if (self._taskPanelOpen) self._renderTaskPanel();
        });
    },

    // ===== 更新浮动按钮显示状态 =====
    _updateTaskButton: function() {
        var btn = document.getElementById('taskPanelBtn');
        if (!btn) {
            return;
        }

        // 任务按钮不显示任何进度/百分比/完成态，外观与其他底栏按钮一致
        btn.style.opacity = this._taskHasLists && this._taskLists.length > 0 ? '1' : '0.5';
    },

    // ===== 渲染任务面板内容 =====
    _renderTaskPanel: function() {
        var self = this;
var body = document.getElementById('taskPanelBody');
        if (!body) return;

        if (!this._taskLists || this._taskLists.length === 0) {
            body.innerHTML =
                '<div class="tp-panel-header">' +
                '<div class="tp-panel-title">📋 任务清单</div>' +
                '</div>' +
                '<div class="tp-empty">' +
                '<div class="tp-empty-icon">📋</div>' +
                '<div class="tp-empty-text">暂无进行中的任务</div>' +
                '<div class="tp-empty-hint">AI 创建任务清单后，进度将在此实时展示</div>' +
                '</div>';
            return;
        }

        var html = '';

        // ===== Panel header with live stats =====
        var allTotal = 0, allCompleted = 0, allInProgress = 0, allPending = 0;
        for (var ci = 0; ci < this._taskLists.length; ci++) {
            for (var cj = 0; cj < this._taskLists[ci].tasks.length; cj++) {
                var cs = this._taskLists[ci].tasks[cj].status;
                allTotal++;
                if (cs === 'completed' || cs === 'skipped') allCompleted++;
                else if (cs === 'in_progress') allInProgress++;
                else allPending++;
            }
        }
        var allDone = allTotal > 0 && allCompleted === allTotal;
        var allPct = allTotal > 0 ? Math.round(allCompleted / allTotal * 100) : 0;
        html += '<div class="tp-panel-header">';
        html += '<div class="tp-panel-title">' + (allDone ? '🎉 任务清单' : '📋 任务清单') + '</div>';
        html += '</div>';

        var statusIcons = {
            'pending': '☐',
            'in_progress': '⟳️',
            'completed': '✅',
            'skipped': '⏭️'
        };

        for (var i = 0; i < this._taskLists.length; i++) {
            var tl = this._taskLists[i];
            var total = tl.tasks.length;
            var completed = 0, skipped = 0, inProgress = 0, pending = 0;

            for (var j = 0; j < tl.tasks.length; j++) {
                var s = tl.tasks[j].status;
                if (s === 'completed') completed++;
                else if (s === 'skipped') skipped++;
                else if (s === 'in_progress') inProgress++;
                else pending++;
            }

            var pct = total > 0 ? Math.round(completed / total * 100) : 0;
            var allDone = completed === total && total > 0;

            html += '<div class="tp-list-card' + (allDone ? ' tp-list-card--done' : '') + '" data-chat-id="' + (tl.chat_id || '') + '" data-list-id="' + (tl.id || '') + '">';
            html += '<div class="tp-list-header">';
            html += '<span class="tp-list-title">' + this._esc(tl.title) + '</span>';
            html += '</div>';

            // Progress bar with animated dog 🐕
            var dogCls = allDone ? 'tp-dog-celebrate' : (pct > 0 ? 'tp-dog-running' : 'tp-dog-idle');
            html += '<div class="tp-progress-bar">';
            html += '<div class="tp-progress-fill' + (allDone ? ' tp-progress-complete' : '') + '" style="width:' + pct + '%"></div>';
            html += '<span class="tp-progress-dog ' + dogCls + '" style="left:' + pct + '%">🐕</span>';
            html += '</div>';

            // Stats row
            html += '<div class="tp-stats">';
            html += '<span class="tp-stat tp-stat-completed">✅ ' + completed + '</span>';
            if (inProgress > 0) html += '<span class="tp-stat tp-stat-progress">⟳️ ' + inProgress + '</span>';
            if (pending > 0) html += '<span class="tp-stat tp-stat-pending">☐ ' + pending + '</span>';
            if (skipped > 0) html += '<span class="tp-stat tp-stat-skipped">⏭️ ' + skipped + '</span>';
            html += '<span class="tp-stat-total">' + completed + '/' + total + '</span>';
            html += '</div>';

            // Task list
            html += '<ul class="tp-task-list">';
            for (var k = 0; k < tl.tasks.length; k++) {
                var t = tl.tasks[k];
                var icon = statusIcons[t.status] || '☐';
                html += '<li class="tp-task-item tp-status-' + t.status + '">';
                html += '<span class="tp-task-icon">' + icon + '</span>';
                html += '<span class="tp-task-id">#' + t.id + '</span>';
                html += '<span class="tp-task-title">' + this._esc(t.title) + '</span>';
                if (t.status !== 'completed' && t.status !== 'skipped') {
                    html += '<button class="tp-task-dispatch" data-list-id="' + (tl.id || '') + '" data-task-id="' + (t.id || '') + '" title="派一个新对话去执行此任务" style="flex-shrink:0;font-size:10px;line-height:1;padding:3px 7px;border:1px solid var(--border,#ccc);border-radius:4px;background:transparent;cursor:pointer;color:var(--text,#333);">📤 派单</button>';
                }
                html += '</li>';
            }
            html += '</ul>';

            html += '</div>';
        }

        // 保存滚动位置和快速发送框状态
        var savedScrollTop = body.scrollTop;
        var qsState = null;
        var existingQs = body.querySelector('.cs-quicksend-inline');
        if (existingQs) {
            var existingCard = existingQs.closest('.cs-card');
            var existingTa = existingQs.querySelector('.cs-qs-input');
            qsState = {
                chatId: existingCard ? existingCard.getAttribute('data-chat-id') : null,
                text: existingTa ? existingTa.value : '',
                focused: existingTa ? (document.activeElement === existingTa) : false
            };
        }

        body.innerHTML = html;

        // 恢复滚动位置
        body.scrollTop = savedScrollTop;

        // ===== 点击任务条目或卡片，跳转到对应对话并居中最大化 =====
        body.querySelectorAll('[data-chat-id]').forEach(function(card) {
            card.addEventListener('click', function(e) {
                if (e.target.closest('.tp-task-dispatch')) return; // 派单按钮不触发跳转
                var chatId = this.getAttribute('data-chat-id');
                if (chatId) {
                    self._focusChatBox(chatId);
                }
            });
        });

        // ===== 任务派单：每个任务可派出一个新对话去执行 =====
        body.querySelectorAll('.tp-task-dispatch').forEach(function(btn) {
            btn.addEventListener('click', function(e) {
                e.stopPropagation();
                var listId = btn.getAttribute('data-list-id');
                var taskId = btn.getAttribute('data-task-id');
                self._dispatchTaskToNewChat(listId, taskId, btn);
            });
        });
    },

    // ===== 派单：新建对话并自动发送任务执行指令 =====
    _dispatchTaskToNewChat: function(listId, taskId, btn) {
        var self = this;
        var list = null;
        (this._taskLists || []).forEach(function(l) { if (String(l.id) === String(listId)) list = l; });
        if (!list) { if (App.toast) App.toast('未找到任务清单，请刷新面板'); return; }
        var task = null;
        (list.tasks || []).forEach(function(t) { if (String(t.id) === String(taskId)) task = t; });
        if (!task) { if (App.toast) App.toast('未找到任务 #' + taskId); return; }
        if (task.status === 'completed' || task.status === 'skipped') {
            if (App.toast) App.toast('该任务已完成，无需派单'); return;
        }
        var msg = '请执行以下任务（来自任务清单「' + (list.title || '') + '」 #' + task.id + '）：\n'
            + (task.title || '')
            + (task.detail ? '\n任务详情：' + task.detail : '')
            + '\n\n要求：先用 task_list 工具创建/更新你自己的任务清单跟踪这项工作，完成后把结果汇报清楚。不要改动与本任务无关的内容。';
        var x = 120 + Math.round(Math.random() * 160);
        var y = 120 + Math.round(Math.random() * 120);
        var chat = (typeof App.createChatBox === 'function') ? App.createChatBox(x, y, null) : null;
        if (!chat) { if (App.toast) App.toast('创建对话失败'); return; }
        setTimeout(function() {
            try {
                self.addMsg(chat.el, msg, 'user', chat.modelId);
                self.showQueryPin(chat.el, msg);
                self.updateChatTitle(chat.el, msg);
                chat.history.push({ role: 'user', content: msg });
                Store.addLog('info', chat.id, 'send', '任务派单 #' + task.id + ': ' + (task.title || ''));
                self.sendToModel(chat.el, chat);
                if (App.toast) App.toast('已派出新对话执行任务 #' + task.id);
                if (self.closeTaskPanel) self.closeTaskPanel();
            } catch (e) { console.error('[TaskPanel] 派单失败', e); }
        }, 150);
    },

    // ===== 更新对话状态浮动按钮 =====
    _updateChatStatusButton: function() {
        var btn = document.getElementById('chatStatusBtn');
        if (!btn) return;

        var boxes = this.chatBoxes || [];
        var count = boxes.length;
        var busy = 0;
        for (var i = 0; i < boxes.length; i++) {
            if (boxes[i].isSending) busy++;
        }

        // 签名检查：如果数量和忙碌状态没变，跳过更新
        var btnSig = count + ':' + busy;
        if (btnSig === this._lastBtnSig) return;
        this._lastBtnSig = btnSig;

        var countEl = btn.querySelector('.cs-btn-count');
        if (countEl) countEl.textContent = count;

        var busyEl = btn.querySelector('.cs-btn-busy');
        if (busyEl) {
            busyEl.textContent = busy;
            busyEl.style.display = busy > 0 ? '' : 'none';
        }

        if (busy > 0) {
            btn.classList.add('cs-btn--busy');
        } else {
            btn.classList.remove('cs-btn--busy');
        }
    },

    // ===== 对话备注（点 📝 设置；设置后标题显示备注） =====
    _chatNoteKey: 'zfChatNotes',
    _getChatNote: function(chatId) {
        try {
            var m = JSON.parse(localStorage.getItem(this._chatNoteKey) || '{}');
            return m[chatId] || '';
        } catch (e) { return ''; }
    },
    _setChatNote: function(chatId, note) {
        try {
            var m = JSON.parse(localStorage.getItem(this._chatNoteKey) || '{}');
            if (note) m[chatId] = note; else delete m[chatId];
            localStorage.setItem(this._chatNoteKey, JSON.stringify(m));
            // 【双向闭环】设置备注后，自动同步到随手标题（已连线→改名；未连线→自动新建标题并连线）
            // QuickNoteLinks 系统已移除，此联动功能废弃
        } catch (e) {}
    },

    // ===== 获取对话状态分类 =====
    _getChatStatusKey: function(chat) {
        if (chat.isSending) return 'busy';
        if (chat._stopped) return 'stopped';
        if (chat.queue && chat.queue.length > 0) return 'queued';
        return 'idle';
    },

    // ===== 判断是否为子对话（策划师/审核员/施工队/总结师） =====
    _isAgentChildChat: function(chat) {
        try {
            var el = chat && chat.el;
            if (!el) return false;
            // 覆盖：策划师/审核员/总结师/施工队(赛马)/协作队(Crew)——协作队与赛马施工队共用 _raceSrcId
            if (el._isThinkerChat || el._isQcChat || el._isSummarizerChat || el._raceSrcId) return true;
            // 兜底：刷新恢复后标记可能丢失，按窗口标题识别（协作队 title='协作现场: xxx'）
            try {
                var t = (el.getAttribute('title') || '') + ' ' + ((el.querySelector('.title') || {}).textContent || '');
                if (t.indexOf('协作现场') >= 0 || t.indexOf('施工队') >= 0 || t.indexOf('策划师') >= 0 || t.indexOf('审核员') >= 0 || t.indexOf('总结师') >= 0) return true;
            } catch (e2) {}
            return false;
        } catch (e) { return false; }
    },

    // ===== 取对话所属项目名（无项目返回 ''） =====
    _getChatProjectName: function(chat) {
        try {
            var pid = chat && chat.projectId;
            if (!pid) return '';
            var projects = (window.App && App._projAllProjects) || [];
            for (var i = 0; i < projects.length; i++) {
                if (String(projects[i].id) === String(pid)) return projects[i].name || '';
            }
            return '';
        } catch (e) { return ''; }
    },

    // ===== 渲染对话状态面板 =====
    _renderChatPanel: function() {
        var self = this;
var body = document.getElementById('chatPanelBody');
        if (!body) return;

        var boxes = this.chatBoxes || [];

        // ===== 状态签名（避免无变化时的无效刷新，防止闪烁和文字丢失） =====
        var sig = (this._chatStatusFilter || 'all') + ':' + (this._chatProjectFilter || 'all') + ':' + (this._chatParentOnly ? 'P' : '') + ':' + (this._chatSortDir || 'desc') + ':' + boxes.length + ':';
        for (var si = 0; si < boxes.length; si++) {
            var sc = boxes[si];
            var scTitle = '';
            if (sc.el) { var scTitleEl = sc.el.querySelector('.title'); if (scTitleEl) scTitle = scTitleEl.textContent; }
            var scToolTotal = 0;
            try {
                var scMsgs = Store.getMessages(sc.id) || [];
                for (var ti = 0; ti < scMsgs.length; ti++) {
                    if (scMsgs[ti].role === 'tool_call' || scMsgs[ti].type === 'tool_call') scToolTotal++;
                }
            } catch (e) { scToolTotal = 0; }
            sig += sc.id + ',' + scTitle + ',' + (sc.isSending ? '1' : '0') + ',' + (sc._stopped ? '1' : '0') + ',' +
                   (sc.queue ? sc.queue.length : 0) + ',' + (sc.history ? sc.history.length : 0) + ',' + (Number(sc._sessionTotalTokens) || 0) + ',' + scToolTotal;
            // 【父子树形化 v1】子对话积分纳入签名：防止积分变化被签名机制吞掉导致不刷新
            try {
                var scScore = (window.ZFChildRel && sc.el && window.ZFChildRel.isSub(sc.el)) ? window.ZFChildRel.scoreOf(sc) : '';
                sig += ',' + (scScore == null ? 'x' : scScore);
            } catch (eSig) {}
            sig += '|';
        }
        if (sig === this._lastChatPanelSig) return; // 无变化，跳过刷新
        this._lastChatPanelSig = sig;

        // 计算各状态计数
        var statusCounts = { busy: 0, idle: 0, queued: 0, stopped: 0 };
        for (var i = 0; i < boxes.length; i++) {
            var sk = this._getChatStatusKey(boxes[i]);
            statusCounts[sk]++;
        }

        if (boxes.length === 0) {
            body.innerHTML =
                '<div class="tp-panel-header">' +
                '<div class="tp-panel-title">💬 对话管理</div>' +
                '</div>' +
                '<div class="tp-empty">' +
                '<div class="tp-empty-icon">💬</div>' +
                '<div class="tp-empty-text">暂无对话窗口</div>' +
                '<div class="tp-empty-hint">右键画布或双击空白处创建新对话</div>' +
                '</div>';
            return;
        }

        // ===== 单行工具栏：状态筛选 + 排序（顶部标题与搜索已移除） =====
        var html = '<div class="cs-toolbar cs-toolbar-one">';
        // 状态筛选标签
        var filters = [
            { key: 'all',     label: '全部', icon: '📊', count: boxes.length },
            { key: 'busy',    label: '思考中', icon: '🔵', count: statusCounts.busy },
            { key: 'queued',  label: '排队', icon: '🟡', count: statusCounts.queued },
            { key: 'idle',    label: '空闲', icon: '🟢', count: statusCounts.idle },
            { key: 'stopped', label: '已停', icon: '🔴', count: statusCounts.stopped }
        ];
        filters.forEach(function(f) {
            var active = (self._chatStatusFilter === f.key) ? ' cs-filter--active' : '';
            var hide = (f.count === 0 && f.key !== 'all') ? ' cs-filter--hide' : '';
            html += '<span class="cs-filter' + active + hide + '" data-filter="' + f.key + '" title="' + f.label + '">' +
                f.icon + f.label + '<span class="cs-filter-count">' + f.count + '</span></span>';
        });

        // 排序方向箭头按钮（上下切换，按日期）
        html += '<span class="cs-sort-arrow" data-dir="asc" title="升序"' +
            (this._chatSortDir === 'asc' ? ' style="opacity:1"' : ' style="opacity:0.4"') + '>▲</span>';
        html += '<span class="cs-sort-arrow" data-dir="desc" title="降序"' +
            (this._chatSortDir === 'desc' ? ' style="opacity:1"' : ' style="opacity:0.4"') + '>▼</span>';
        // 按项目排序切换按钮
        html += '<span class="cs-filter' + (this._chatSortField === 'project' ? ' cs-filter--active' : '') + '" data-sort-project="1" title="按项目分组排序">📁 项目排序</span>';

        // 【项目/父对话筛选行】项目下拉 + 只看父对话按钮
        var projCounts = {};
        for (var pc = 0; pc < boxes.length; pc++) {
            var pk = boxes[pc].projectId ? String(boxes[pc].projectId) : '_none';
            projCounts[pk] = (projCounts[pk] || 0) + 1;
        }
        var projList = [];
        try {
            var allProjs = (window.App && App._projAllProjects) || [];
            for (var pi = 0; pi < allProjs.length; pi++) {
                if (projCounts[String(allProjs[pi].id)]) projList.push(allProjs[pi]);
            }
        } catch (e) {}
        // 排序：按名称
        projList.sort(function(a, b) { return String(a.name || '').localeCompare(String(b.name || ''), 'zh'); });

        html += '<div class="cs-toolbar cs-proj-row">';
        html += '<span class="cs-filter cs-proj-select-wrap" title="按项目筛选">';
        html += '📁 <select class="cs-proj-select" data-proj-filter>';
        html += '<option value="all"' + (self._chatProjectFilter === 'all' ? ' selected' : '') + '>全部项目(' + boxes.length + ')</option>';
        for (var pj = 0; pj < projList.length; pj++) {
            var pl = projList[pj];
            html += '<option value="' + this._esc(pl.id) + '"' + (String(self._chatProjectFilter) === String(pl.id) ? ' selected' : '') + '>' + this._esc(pl.name || pl.id) + '(' + (projCounts[String(pl.id)] || 0) + ')</option>';
        }
        if (projCounts['_none']) {
            html += '<option value="_none"' + (self._chatProjectFilter === '_none' ? ' selected' : '') + '>未分类(' + projCounts['_none'] + ')</option>';
        }
        html += '</select></span>';
        // 只看父对话按钮
        var parentCount = 0;
        for (var pp = 0; pp < boxes.length; pp++) { if (!this._isAgentChildChat(boxes[pp])) parentCount++; }
        html += '<span class="cs-filter' + (self._chatParentOnly ? ' cs-filter--active' : '') + '" data-parent-only="1" title="忽略策划师/审核员/施工队/总结师等子对话，只看父对话">👤 父对话<span class="cs-filter-count">' + parentCount + '</span></span>';
        html += '</div>';

        html += '</div>';

        // ===== 筛选 + 搜索 + 排序 =====
        var kw = (this._chatSearch || '').trim().toLowerCase();
        var filtered = boxes.filter(function(chat) {
            if (self._chatStatusFilter !== 'all' && self._getChatStatusKey(chat) !== self._chatStatusFilter) return false;
            // 【项目筛选】
            if (self._chatProjectFilter && self._chatProjectFilter !== 'all') {
                var pid = chat.projectId ? String(chat.projectId) : '_none';
                if (pid !== String(self._chatProjectFilter)) return false;
            }
            // 【只看父对话】隐藏策划师/审核员/施工队/总结师子对话
            if (self._chatParentOnly && self._isAgentChildChat(chat)) return false;
            if (kw) {
                var t = '';
                if (chat.el) { var te = chat.el.querySelector('.title'); if (te) t = te.textContent; }
                var hit = (t || '').toLowerCase().indexOf(kw) >= 0 || String(chat.id).toLowerCase().indexOf(kw) >= 0;
                // 【消息内容兜底搜索】标题/ID 不中时，搜该对话最近 50 条消息内容
                if (!hit) {
                    try {
                        var msgs = (typeof Store !== 'undefined' && Store.getMessages) ? (Store.getMessages(chat.id) || []) : [];
                        var n = Math.min(msgs.length, 50);
                        for (var mi = msgs.length - 1; mi >= msgs.length - n && mi >= 0; mi--) {
                            var mc = (msgs[mi] && (msgs[mi].content || msgs[mi].text)) || '';
                            if (String(mc).toLowerCase().indexOf(kw) >= 0) { hit = true; break; }
                        }
                    } catch (e) { /* 消息源不可用时退回仅标题/ID 匹配 */ }
                }
                if (!hit) return false;
            }
            return true;
        });

        // 状态排序权重
        var statusWeight = { 'busy': 0, 'queued': 1, 'idle': 2, 'stopped': 3 };

        var sorted = filtered.slice().sort(function(a, b) {
            var dir = self._chatSortDir === 'asc' ? 1 : -1;
            // 按项目名分组排序（同项目内保持原排序字段规则）
            if (self._chatSortField === 'project') {
                var pa = self._getChatProjectName(a);
                var pb = self._getChatProjectName(b);
                var cmp = String(pa).localeCompare(String(pb), 'zh');
                if (cmp !== 0) return cmp * dir;
                return ((b.createdAt || 0) - (a.createdAt || 0)) * dir;
            }
            if (self._chatSortField === 'status') {
                var wa = statusWeight[self._getChatStatusKey(a)] || 9;
                var wb = statusWeight[self._getChatStatusKey(b)] || 9;
                if (wa !== wb) return (wa - wb) * dir;
                // 同状态内按时间排序
                return ((b.createdAt || 0) - (a.createdAt || 0)) * dir;
            } else {
                // 时间排序
                return ((b.createdAt || 0) - (a.createdAt || 0)) * dir;
            }
        });

        // 【父子树形化 v1】按父子关系树形排序：父对话在前，其子对话紧跟其后并标记缩进
        var parentMap = {};   // 父chat.id -> [子box,...]
        var childIds = {};    // 子box.id -> true
        var relOk = !!window.ZFChildRel; // ZFChildRel 未就绪时降级平铺（时序守卫）
        if (relOk) {
            for (var rc = 0; rc < sorted.length; rc++) {
                var rb = sorted[rc];
                try {
                    if (rb.el && window.ZFChildRel.isSub(rb.el)) {
                        childIds[String(rb.id)] = true;
                        var sid = window.ZFChildRel.srcIdOf(rb.el);
                        if (sid != null) {
                            var pk = String(sid);
                            (parentMap[pk] = parentMap[pk] || []).push(rb);
                        }
                    }
                } catch (eRel) {}
            }
        }
        // 树形序列：父对话 + 紧随其后的子对话（子按推荐分降序）；孤儿子对话（父不在列表）归"孤儿区"排在最后
        var treeSeq = [];
        var orphans = [];
        for (var ts = 0; ts < sorted.length; ts++) {
            var tcb = sorted[ts];
            if (childIds[String(tcb.id)]) continue; // 子对话不单独出现在顶层
            treeSeq.push({ box: tcb, isChild: false });
            var kids = parentMap[String(tcb.id)];
            if (kids && kids.length) {
                kids.sort(function(a, b) {
                    var sa = window.ZFChildRel.scoreOf(a), sb = window.ZFChildRel.scoreOf(b);
                    return (sb == null ? -1 : sb) - (sa == null ? -1 : sa);
                });
                for (var tk = 0; tk < kids.length; tk++) treeSeq.push({ box: kids[tk], isChild: true });
            }
        }
        if (relOk) {
            for (var oc = 0; oc < sorted.length; oc++) {
                var ob = sorted[oc];
                if (childIds[String(ob.id)]) {
                    var osid = null;
                    try { osid = window.ZFChildRel.srcIdOf(ob.el); } catch (eO) {}
                    if (osid == null || !parentMap[String(osid)] || sorted.every(function(x) { return String(x.id) !== String(osid); })) orphans.push(ob);
                }
            }
            for (var of2 = 0; of2 < orphans.length; of2++) {
                if (!treeSeq.some(function(t) { return t.box === orphans[of2]; })) treeSeq.push({ box: orphans[of2], isChild: true, orphan: true });
            }
        }

        // 渲染卡片
        for (var j = 0; j < treeSeq.length; j++) {
            var chat = treeSeq[j].box;
            var _isSubRow = treeSeq[j].isChild;
            var _isOrphan = !!treeSeq[j].orphan;
            var title = '';
            if (chat.el) {
                var titleEl = chat.el.querySelector('.title');
                if (titleEl) title = titleEl.textContent;
            }
            var msgCount = 0;
            if (chat.history) {
                for (var mi = 0; mi < chat.history.length; mi++) {
                    if (chat.history[mi].role === 'user') msgCount++;
                }
            }
            var isBusy = !!chat.isSending;
            var isStopped = !!(chat._stopped);
            var queueLen = chat.queue ? chat.queue.length : 0;

            var dotCls = 'cs-card-dot';
            var statusText = '🟢 空闲';
            var statusCls = 'cs-card-status cs-st--idle';
            if (isBusy) {
                dotCls += ' cs-dot--busy';
                statusText = '🔵 思考中';
                statusCls = 'cs-card-status cs-st--busy';
            } else if (isStopped) {
                dotCls += ' cs-dot--stopped';
                statusText = '🔴 已停止';
                statusCls = 'cs-card-status cs-st--stopped';
            } else if (queueLen > 0) {
                dotCls += ' cs-dot--queued';
                statusText = '🟡 排队 ' + queueLen;
                statusCls = 'cs-card-status cs-st--idle';
            }

            // Collect recent user question (最近1条=当前问题) + 统计每个问题使用的工具数
            // 注意：chat.history 只含 user/assistant/system，不含工具消息；
            // 工具调用以 type='tool_call' 存于 Store 的消息库，需从 Store.getMessages 分段统计。
            var questions = [];
            var qToolCounts = [];
            var allMsgs = [];
            try { allMsgs = Store.getMessages(chat.id) || []; } catch (e) { allMsgs = []; }
            // 提取该对话关联的超长计划 plan_id（从 tool_call 消息里匹配 lp-yyyyMMdd-HHmmss）
            var lpPlanIds = [];
            try {
                var lpRe = /lp-\d{8}-\d{6}/g;
                for (var li = 0; li < allMsgs.length; li++) {
                    var lm = allMsgs[li];
                    var ltxt = (lm.content || '') + (lm.result || '') + (lm.arguments || '') + (lm.name || '');
                    if ((lm.role === 'tool_call' || lm.type === 'tool_call' || lm.role === 'tool' || lm.type === 'tool') && ltxt) {
                        var lm2 = ltxt.match(lpRe);
                        if (lm2) { for (var lj = 0; lj < lm2.length; lj++) { if (lpPlanIds.indexOf(lm2[lj]) < 0) lpPlanIds.push(lm2[lj]); } }
                    }
                }
            } catch (e2) { lpPlanIds = []; }
            if (allMsgs.length > 0) {
                for (var k = 0; k < allMsgs.length; k++) {
                    var hm = allMsgs[k];
                    if (hm.role === 'user' && !hm._verifyRound && !hm._continueRound && !hm._maxDepthRecovery && !hm._guardInject && String(hm.content || '').indexOf('🐕【小狗守卫巡查报告】') !== 0) {
                        var uq = (hm.content || '').replace(/<[^>]+>/g, '').replace(/[#*>~]/g, '').trim();
                        if (uq) { questions.push(uq); qToolCounts.push(0); }
                    } else if ((hm.role === 'tool_call' || hm.type === 'tool_call') && questions.length > 0) {
                        qToolCounts[questions.length - 1]++;
                    }
                }
            }
            // 兜底：Store 不可用时回退 chat.history（仅统计问题数，工具数为0）
            if (questions.length === 0 && chat.history && chat.history.length > 0) {
                for (var k2 = 0; k2 < chat.history.length; k2++) {
                    if (chat.history[k2].role === 'user') {
                        var uq2 = (chat.history[k2].content || '').replace(/<[^>]+>/g, '').replace(/[#*>~]/g, '').trim();
                        if (uq2) { questions.push(uq2); qToolCounts.push(0); }
                    }
                }
            }
            // 判断是否已完成（空闲且有消息且非停止）
            var isCompleted = !isBusy && !isStopped && queueLen === 0 && msgCount > 0;

            html += '<div class="cs-card' + (_isSubRow ? ' cs-card--sub' : '') + '" data-chat-id="' + chat.id + '"' + (_isSubRow ? ' style="margin-left:22px;border-left:3px solid #3498db;"' : '') + '>';
            html += '<div class="cs-card-header">';
            if (_isSubRow) html += '<span style="color:#7f8c9b;margin-right:4px;font-size:12px;">' + (_isOrphan ? '❓' : '↳') + '</span>';
            html += '<span class="' + dotCls + '"></span>';
            var _note = this._getChatNote(chat.id);
            html += '<span class="cs-card-title' + (_note ? ' cs-card-title--noted' : '') + '" title="' + this._esc(_note ? ('📝 备注：' + _note) : '点击跳转对话；双击改名') + '">' + this._esc(_note || title) + '</span>';
            var _projName = this._getChatProjectName(chat);
            if (_projName) {
                html += '<span class="cs-card-proj" title="所属项目">📁 ' + this._esc(_projName) + '</span>';
            }
            html += '<span class="cs-card-id">' + chat.id + '</span>';
            html += '<button class="cs-card-note-btn" data-note="1" title="添加/编辑备注（设置后标题显示备注）">📝</button>';
            html += '<button class="cs-card-qs-btn" data-qs="1" title="快速发送" style="margin-left:auto;background:none;border:none;cursor:pointer;font-size:14px;padding:2px 6px;opacity:0.6;border-radius:4px;">✉️</button>';
            html += '</div>';
            // 第二排：数据统计（当前工具/总工具数 + 状态 + 当前时间/总时间）
            var curTools = qToolCounts.length ? (qToolCounts[qToolCounts.length - 1] || 0) : 0;
            var totalTools = 0;
            for (var tt = 0; tt < qToolCounts.length; tt++) totalTools += (qToolCounts[tt] || 0);
            var nowMs = Date.now();
            var startTime = chat._sessionStartTime || chat.createdAt || nowMs;
            var workMs = isBusy ? Math.max(0, nowMs - (chat._lastSendTime || startTime)) : 0;
            var totalMs = Math.max(0, nowMs - startTime);
            var _fmtDur = function(ms) {
                var s = Math.floor(ms / 1000);
                var h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), ss = s % 60;
                if (h > 0) return h + 'h' + m + 'm';
                if (m > 0) return m + 'm' + ss + 's';
                return ss + 's';
            };
            var statusCol = isBusy ? '#3498db' : (isStopped ? '#e74c3c' : (queueLen > 0 ? '#f39c12' : '#2ecc71'));
            html += '<div class="cs-card-meta cs-card-meta-right">';
            // 【父子树形化 v1】子行积分徽章（分档：≥80绿 / <60红 / 无「—」；父行不显示——scoreOf 传参口径是 box 侧子对话专用，勿"补齐"父行）
            if (_isSubRow) {
                var subScore = null;
                try { subScore = window.ZFChildRel.scoreOf(chat); } catch (eSc) {}
                var scoreTxt = (subScore == null) ? '—' : String(subScore);
                var scoreCol = (subScore == null) ? '#95a5a6' : ((subScore >= 80) ? '#2ecc71' : ((subScore < 60) ? '#e74c3c' : '#f39c12'));
                html += '<span class="cs-pill" title="收口评分" style="color:' + scoreCol + ';">⭐ ' + scoreTxt + '</span>';
            }
            html += '<span class="cs-pill cs-pill--tools" title="当前问题工具数 / 全部工具数">🔧 ' + curTools + '/' + totalTools + '</span>';
            html += '<span class="' + statusCls + ' cs-pill" style="color:' + statusCol + ';">' + statusText + '</span>';
            html += '<span class="cs-pill cs-pill--time" title="当前工作时间 / 累计总时间">⏱ ' + _fmtDur(workMs) + ' / ' + _fmtDur(totalMs) + '</span>';
            if (lpPlanIds.length) {
                html += '<span class="cs-pill cs-pill--lp" data-lp-plan="' + this._esc(lpPlanIds[0]) + '" title="该对话关联的超长计划，点击查看进度" style="cursor:pointer;">📜 长任务' + (lpPlanIds.length > 1 ? '+' + (lpPlanIds.length - 1) : '') + '</span>';
            }
            html += '</div>';
            html += '</div>';
        }

        if (treeSeq.length === 0) {
            html += '<div class="tp-empty" style="padding:30px 20px;">' +
                '<div class="tp-empty-icon" style="font-size:28px;">🔍</div>' +
                '<div class="tp-empty-text">该状态下暂无对话</div>' +
                '<div class="tp-empty-hint">切换筛选条件查看其他对话</div>' +
                '</div>';
        }

        // 保存滚动位置和快速发送框状态
        var savedScrollTop = body.scrollTop;
        var qsState = null;
        var existingQs = body.querySelector('.cs-quicksend-inline');
        if (existingQs) {
            var existingCard = existingQs.closest('.cs-card');
            var existingTa = existingQs.querySelector('.cs-qs-input');
            qsState = {
                chatId: existingCard ? existingCard.getAttribute('data-chat-id') : null,
                text: existingTa ? existingTa.value : '',
                focused: existingTa ? (document.activeElement === existingTa) : false
            };
        }

        body.innerHTML = html;

        // 恢复滚动位置
        body.scrollTop = savedScrollTop;

        // ===== 绑定问题列表展开/收起按钮 =====
        body.querySelectorAll('.cs-card-q-toggle[data-q-toggle]').forEach(function(el) {
            el.addEventListener('click', function(e) {
                e.stopPropagation();
                var cid = this.getAttribute('data-chat-id');
                if (!cid) return;
                if (self._chatExpandedIds[cid]) {
                    delete self._chatExpandedIds[cid];
                } else {
                    self._chatExpandedIds[cid] = true;
                }
                self._lastChatPanelSig = null; // 签名失效
                self._renderChatPanel();
            });
        });

        // ===== 绑定筛选标签点击 =====
        body.querySelectorAll('.cs-filter[data-filter]').forEach(function(el) {
            el.addEventListener('click', function(e) {
                e.stopPropagation();
                if (!el) return;
                var f = this.getAttribute('data-filter');
                self._chatStatusFilter = f;
                self._lastChatPanelSig = null; // 签名失效
                self._renderChatPanel();
            });
        });

        // ===== 绑定项目筛选下拉 =====
        var projSel = body.querySelector('.cs-proj-select[data-proj-filter]');
        if (projSel) {
            projSel.addEventListener('change', function(e) {
                e.stopPropagation();
                self._chatProjectFilter = this.value;
                self._lastChatPanelSig = null;
                self._renderChatPanel();
            });
            projSel.addEventListener('click', function(e) { e.stopPropagation(); });
        }

        // ===== 绑定只看父对话按钮 =====
        var parentOnlyBtn = body.querySelector('[data-parent-only]');
        if (parentOnlyBtn) {
            parentOnlyBtn.addEventListener('click', function(e) {
                e.stopPropagation();
                self._chatParentOnly = !self._chatParentOnly;
                self._lastChatPanelSig = null;
                self._renderChatPanel();
            });
        }

        // ===== 绑定项目排序切换 =====
        var projSortBtn = body.querySelector('[data-sort-project]');
        if (projSortBtn) {
            projSortBtn.addEventListener('click', function(e) {
                e.stopPropagation();
                self._chatSortField = (self._chatSortField === 'project') ? 'time' : 'project';
                self._lastChatPanelSig = null;
                self._renderChatPanel();
            });
        }

        // ===== 绑定排序字段切换 =====
        var sortToggle = body.querySelector('.cs-sort-toggle');
        if (sortToggle) {
            sortToggle.addEventListener('click', function(e) {
                e.stopPropagation();
                // 在 'time' 和 'status' 之间切换
                // 排序固定按日期，不再切换字段
                self._lastChatPanelSig = null; // 签名失效
                self._renderChatPanel();
            });
        }

        // ===== 绑定顶部独立搜索栏（chatSearchInputPrimary：静态元素，只绑一次） =====
        var primarySearch = document.getElementById('chatSearchInputPrimary');
        if (primarySearch && !primarySearch._csBound) {
            primarySearch._csBound = true;
            primarySearch.addEventListener('input', function() {
                self._chatSearch = this.value;
                self._lastChatPanelSig = null;
                self._renderChatPanel();
            });
            primarySearch.addEventListener('click', function(e) { e.stopPropagation(); });
            primarySearch.addEventListener('keydown', function(e) { e.stopPropagation(); });
        }

        // ===== 绑定搜索框输入 =====
        var searchInput = body.querySelector('.cs-search[data-search]');
        if (searchInput) {
            searchInput.addEventListener('input', function() {
                self._chatSearch = this.value;
                self._lastChatPanelSig = null;
                self._renderChatPanel();
                // 重渲染后焦点丢失，恢复焦点和光标
                var si2 = body.querySelector('.cs-search[data-search]');
                if (si2) { si2.focus(); var v = si2.value; si2.setSelectionRange(v.length, v.length); }
            });
            searchInput.addEventListener('click', function(e) { e.stopPropagation(); });
            searchInput.addEventListener('keydown', function(e) { e.stopPropagation(); });
        }

        // ===== 绑定双击标题改名 =====
        body.querySelectorAll('.cs-card[data-chat-id]').forEach(function(card) {
            var titleEl = card.querySelector('.cs-card-title');
            if (!titleEl) return;
            titleEl.addEventListener('dblclick', function(e) {
                e.stopPropagation();
                if (titleEl.querySelector('input')) return;
                var chatId = card.getAttribute('data-chat-id');
                var oldTitle = titleEl.textContent;
                var inp = document.createElement('input');
                inp.type = 'text';
                inp.value = oldTitle;
                inp.className = 'cs-card-title-input';
                inp.style.cssText = 'flex:1;min-width:0;font-size:12px;padding:1px 4px;border:1px solid #6a4bab;border-radius:4px;background:#1e1e2e;color:#eee;outline:none;';
                titleEl.textContent = '';
                titleEl.appendChild(inp);
                inp.focus();
                inp.select();
                var doneDone = false;
                var done = function(save) {
                    if (doneDone) return;
                    doneDone = true;
                    var nv = save ? inp.value.trim() : oldTitle;
                    if (save && nv && nv !== oldTitle) {
                        // 更新对话框标题（画布节点）并持久化
                        var target = null;
                        for (var ti = 0; ti < self.chatBoxes.length; ti++) { if (self.chatBoxes[ti].id === chatId) { target = self.chatBoxes[ti]; break; } }
                        if (target && target.el) {
                            var nodeTitleEl = target.el.querySelector('.title');
                            if (nodeTitleEl) nodeTitleEl.textContent = nv;
                        }
                        try {
                            if (typeof DB !== 'undefined' && DB.saveNode && self.chatBoxes) {
                                for (var bi = 0; bi < self.chatBoxes.length; bi++) {
                                    var b = self.chatBoxes[bi];
                                    if (b && b.id === chatId && b.entry) {
                                        b.entry.title = nv;
                                        // 同步画布节点标题显示
                                        if (b.el) {
                                            var nt = b.el.querySelector('.title');
                                            if (nt) nt.textContent = nv;
                                        }
                                        DB.saveNode(b.entry).catch(function () {});
                                        break;
                                    }
                                }
                            }
                        } catch (err) {}
                    }
                    self._lastChatPanelSig = null;
                    self._renderChatPanel();
                };
                inp.addEventListener('click', function(e) { e.stopPropagation(); });
                inp.addEventListener('keydown', function(e) {
                    e.stopPropagation();
                    if (e.key === 'Enter') done(true);
                    else if (e.key === 'Escape') done(false);
                });
                inp.addEventListener('blur', function() { done(true); });
            });
        });

        // ===== 绑定排序方向箭头 =====
        body.querySelectorAll('.cs-sort-arrow[data-dir]').forEach(function(el) {
            el.addEventListener('click', function(e) {
                e.stopPropagation();
                var d = this.getAttribute('data-dir');
                if (self._chatSortDir !== d) {
                    self._chatSortDir = d;
                    self._lastChatPanelSig = null; // 签名失效
                    self._renderChatPanel();
                }
            });
        });

        // ===== 绑定卡片点击 - 标题点击跳转 + 快速发送按钮 =====
        body.querySelectorAll('.cs-card[data-chat-id]').forEach(function(card) {
            card.addEventListener('click', function(e) {
                // 如果点击的是快速发送框内部，不处理
                if (e.target.closest('.cs-quicksend-inline')) return;
                var chatId = this.getAttribute('data-chat-id');
                if (!chatId) return;

                // 点击 📝 按钮 - 设置/清除备注
                if (e.target.closest('.cs-card-note-btn')) {
                    e.stopPropagation();
                    var curNote = self._getChatNote(chatId);
                    // 【2026-09】改用自研 ConfirmDialog.prompt 弹窗，替代浏览器原生 Windows 风格 prompt
                    if (window.ConfirmDialog && typeof window.ConfirmDialog.prompt === 'function') {
                        window.ConfirmDialog.prompt({
                            title: '📝 备注名称',
                            message: '留空清除备注，设置后标题显示备注',
                            value: curNote || '',
                            placeholder: '输入备注名称',
                            okText: '保存'
                        }).then(function(nvNote) {
                            if (nvNote === null) return;
                            self._setChatNote(chatId, nvNote.trim());
                            self._lastChatPanelSig = null;
                            self._renderChatPanel();
                        });
                    } else {
                        var nvNote = _dlgPrompt('📝 备注名称（留空清除备注，设置后标题显示备注）：', curNote || '');
                        if (nvNote === null) return;
                        self._setChatNote(chatId, nvNote.trim());
                        self._lastChatPanelSig = null;
                        self._renderChatPanel();
                    }
                    return;
                }

                // 点击 ✉️ 按钮 - 切换快速发送框
                if (e.target.closest('.cs-card-qs-btn')) {
                    e.stopPropagation();
                    var existing = this.querySelector('.cs-quicksend-inline');
                    if (existing) {
                        existing.remove();
                        this.classList.remove('cs-card--active');
                        return;
                    }

                    // 关闭其他卡片的快速发送框
                    body.querySelectorAll('.cs-quicksend-inline').forEach(function(el) { el.remove(); });
                    body.querySelectorAll('.cs-card--active').forEach(function(el) { el.classList.remove('cs-card--active'); });

                    self._showQuickSend(this, chatId);
                    this.classList.add('cs-card--active');
                    return;
                }

                var questionItem = e.target.closest('.cs-card-q[data-question-index]');
                if (questionItem) {
                    self._focusChatBox(chatId, parseInt(questionItem.getAttribute('data-question-index'), 10));
                    return;
                }

                // 点击 📜 长任务 标签 - 切换到长任务 Tab 并定位到对应计划
                var lpTag = e.target.closest('.cs-card-lp');
                if (lpTag) {
                    e.stopPropagation();
                    var planId = lpTag.getAttribute('data-lp-plan');
                    self._switchTab('longplan');
                    setTimeout(function() {
                        App._loadLongPlanPanel && App._loadLongPlanPanel();
                        setTimeout(function() {
                            var card = document.querySelector('.lp-plan-card[data-plan="' + planId + '"]');
                            if (card) {
                                card.scrollIntoView({ behavior: 'smooth', block: 'center' });
                                card.style.boxShadow = '0 0 0 2px #6a4bab';
                                setTimeout(function() { card.style.boxShadow = ''; }, 2000);
                                var detailBtn = card.querySelector('.lp-btn-detail');
                                if (detailBtn) detailBtn.click();
                            } else if (App.toast) {
                                App.toast('未找到计划 ' + planId + '，请刷新长任务面板');
                            }
                        }, 600);
                    }, 60);
                    return;
                }

                // 点击标题 - 跳转到对应对话并居中显示（摄像机跟随）
                if (e.target.closest('.cs-card-title')) {
                    self._focusChatBox(chatId);
                    return;
                }

                // 点击其他区域不做任何事（方便打字，不会意外跳转）
            });
        });

        // ===== 恢复快速发送框状态（防止轮询刷新时丢失） =====
        if (qsState && qsState.chatId) {
            var restoreCard = body.querySelector('.cs-card[data-chat-id="' + qsState.chatId + '"]');
            if (restoreCard) {
                self._showQuickSend(restoreCard, qsState.chatId);
                restoreCard.classList.add('cs-card--active');
                if (qsState.text) {
                    var restoreTa = restoreCard.querySelector('.cs-qs-input');
                    if (restoreTa) {
                        restoreTa.value = qsState.text;
                        restoreTa.style.height = 'auto';
                        restoreTa.style.height = Math.min(restoreTa.scrollHeight, 80) + 'px';
                    }
                }
                if (qsState.focused) {
                    var focusTa = restoreCard.querySelector('.cs-qs-input');
                    if (focusTa) setTimeout(function() { focusTa.focus(); }, 50);
                }
            }
        }
    },

    // ===== 在对话卡片下方显示快速发送框 =====
    // 【2026-11 改版】仿主对话框三排输入框：
    //   上部：textarea（默认约三排高，自适应扩展）
    //   中部：粘贴/附加的图片与长文本 → 浮动卡片条（可删除）
    //   底部工具行（在输入框内部）：左侧 ➕ 加号(选图) + 🎙 语音输入，右侧 🪔 阿拉丁神灯发送按钮
    _showQuickSend: function(card, chatId) {
        var self = this;
        var chatObj = null;
        if (this.chatBoxes) {
            for (var i = 0; i < this.chatBoxes.length; i++) {
                if (this.chatBoxes[i].id === chatId) { chatObj = this.chatBoxes[i]; break; }
            }
        }
        // 创建内联快速发送框（三排对话框，按钮内嵌）
        var qsBox = document.createElement('div');
        qsBox.className = 'cs-quicksend-inline';
        qsBox.innerHTML =
            '<div class="cs-qs-shell">' +
                '<textarea class="cs-qs-input" rows="3" placeholder="输入消息，可粘贴图片/长文字生成卡片… (Enter 发送, Shift+Enter 换行)"></textarea>' +
                '<div class="cs-qs-cards"></div>' +   // 浮动卡片条（图片缩略图 / 粘贴文本卡）
                '<div class="cs-qs-toolbar">' +
                    '<div class="cs-qs-tools-left">' +
                        '<button type="button" class="cs-qs-tool-btn cs-qs-add-btn" title="添加图片">➕</button>' +
                        '<button type="button" class="cs-qs-tool-btn cs-qs-mic-btn" title="语音输入">🎙</button>' +
                        '<input type="file" class="cs-qs-file" accept="image/*" multiple style="display:none">' +
                    '</div>' +
                    '<button type="button" class="cs-qs-send-btn" title="发送 (Enter)">🪔</button>' +
                '</div>' +
            '</div>';
        card.appendChild(qsBox);

        var ta = qsBox.querySelector('.cs-qs-input');
        var btn = qsBox.querySelector('.cs-qs-send-btn');
        var addBtn = qsBox.querySelector('.cs-qs-add-btn');
        var micBtn = qsBox.querySelector('.cs-qs-mic-btn');
        var fileInput = qsBox.querySelector('.cs-qs-file');
        var cardsBar = qsBox.querySelector('.cs-qs-cards');
        var chatEl = chatObj ? chatObj.el : null;

        // 自动聚焦
        setTimeout(function() { ta.focus(); }, 50);

        // 自适应高度（三排起步，多行自动扩展，最高约 200px 后内部滚动）
        function autoResize() {
            ta.style.height = 'auto';
            ta.style.height = Math.min(ta.scrollHeight, 200) + 'px';
        }
        ta.addEventListener('input', autoResize);

        // 中文输入法支持
        var composing = false;
        ta.addEventListener('compositionstart', function() { composing = true; });
        ta.addEventListener('compositionend', function() { composing = false; });

        // ===== 浮动卡片：复用主对话框的 @图N / @粘贴N 暂存机制 =====
        // 图片/粘贴挂到目标 chat.el（App._addPendingImages/_addPendingPaste 按 box.id 键控），
        // 其会在 chat.el 的 textarea 里插 token，这里把 token 挪回快速发送框并清掉 chat.el 里的残留。
        function _moveTokenToQs(token) {
            if (!chatEl) return;
            try {
                var cta = chatEl.querySelector('textarea');
                if (cta && cta.value.indexOf(token) !== -1) {
                    cta.value = cta.value.replace(token, '').replace(/\s{2,}/g, ' ');
                    cta.dispatchEvent(new Event('input', { bubbles: true }));
                }
            } catch (e) {}
            var v = ta.value;
            var st = ta.selectionStart || v.length;
            var pad = (st > 0 && !/\s$/.test(v.substring(0, st))) ? ' ' : '';
            ta.value = v.substring(0, st) + pad + token + ' ' + v.substring(ta.selectionEnd || v.length);
            ta.dispatchEvent(new Event('input', { bubbles: true }));
            ta.focus();
        }
        // 渲染浮动卡片条（读 chat.el 的暂存列表）
        function renderCards() {
            if (!chatEl) return;
            var html = '';
            var imgs = ((window.App && App._pendingImages || {})[chatEl.id]) || [];
            for (var i = 0; i < imgs.length; i++) {
                html += '<span class="cs-qs-card" data-kind="img" data-idx="' + i + '" title="@图' + (imgs[i].n || (i+1)) + '（点击×移除）">' +
                        '<img src="' + imgs[i].dataUrl + '" alt="img">' +
                        '<button type="button" class="cs-qs-card-del" data-kind="img" data-idx="' + i + '">×</button></span>';
            }
            var pastes = ((window.App && App._pendingPastes || {})[chatEl.id]) || [];
            for (var p = 0; p < pastes.length; p++) {
                var pt = (typeof pastes[p] === 'string') ? pastes[p] : (pastes[p].text || '');
                html += '<span class="cs-qs-card cs-qs-card--text" data-kind="paste" data-idx="' + p + '" title="' + String(pt).replace(/"/g, '&quot;').substring(0, 120) + '…">@粘贴' + ((pastes[p] && pastes[p].n) || (p+1)) +
                        '<button type="button" class="cs-qs-card-del" data-kind="paste" data-idx="' + p + '">×</button></span>';
            }
            cardsBar.innerHTML = html;
            cardsBar.style.display = html ? 'flex' : 'none';
            var dels = cardsBar.querySelectorAll('.cs-qs-card-del');
            for (var d = 0; d < dels.length; d++) {
                dels[d].addEventListener('click', function(ev) {
                    ev.stopPropagation();
                    var kind = this.getAttribute('data-kind'), idx = parseInt(this.getAttribute('data-idx'), 10);
                    if (kind === 'img') {
                        var ls = ((App._pendingImages || {})[chatEl.id]) || [];
                        if (idx >= 0 && idx < ls.length) ls.splice(idx, 1);
                    } else {
                        var ps = ((App._pendingPastes || {})[chatEl.id]) || [];
                        if (idx >= 0 && idx < ps.length) ps.splice(idx, 1);
                    }
                    renderCards();
                });
            }
        }

        // ===== 粘贴：图片 → 浮动缩略卡片；长文本(>200字) → 粘贴卡片；普通文本直接进输入框 =====
        ta.addEventListener('paste', function(e) {
            var cd = e.clipboardData;
            if (!cd || !chatEl) return;
            var files = [];
            if (cd.files && cd.files.length) {
                for (var f = 0; f < cd.files.length; f++) {
                    if (/^image\//.test(cd.files[f].type || '')) files.push(cd.files[f]);
                }
            }
            if (!files.length && cd.items) {
                for (var it = 0; it < cd.items.length; it++) {
                    if (cd.items[it].kind === 'file' && /^image\//.test(cd.items[it].type || '')) {
                        var gf = cd.items[it].getAsFile();
                        if (gf) files.push(gf);
                    }
                }
            }
            if (files.length) {
                e.preventDefault();
                App._addPendingImages(chatEl, files);
                // 图片读取是异步的，等就绪后把 @图N token 挪进来并刷卡片
                App.waitForPendingImages(chatEl, function() {
                    try {
                        var cta = chatEl.querySelector('textarea');
                        if (cta) {
                            var m = cta.value.match(/@图\d+/g);   // 【修复】收集全部 @图N（旧版 /@图[\d ]+/ 只匹配到第一个，多图丢标注）
                            if (m && m.length) { _moveTokenToQs(m.join(' ')); cta.value = ''; cta.dispatchEvent(new Event('input', { bubbles: true })); }
                        }
                    } catch (e2) {}
                    renderCards();
                });
                return;
            }
            // 长文本 → 粘贴卡片（@粘贴N 引用），普通短文本保持直接粘贴
            var text = cd.getData ? (cd.getData('text/plain') || '') : '';
            if (text && text.length > 200) {
                e.preventDefault();
                App._addPendingPaste(chatEl, text);
                try {
                    var cta2 = chatEl.querySelector('textarea');
                    var m2 = cta2 ? cta2.value.match(/@粘贴\d+/) : null;
                    if (cta2) { cta2.value = ''; cta2.dispatchEvent(new Event('input', { bubbles: true })); }
                    if (m2) _moveTokenToQs(m2[0]);
                } catch (e3) {}
                renderCards();
            }
        });

        // ===== ➕ 加号：选择图片文件 =====
        addBtn.addEventListener('click', function(e) {
            e.stopPropagation();
            fileInput.value = '';
            fileInput.click();
        });
        fileInput.addEventListener('change', function() {
            if (!fileInput.files || !fileInput.files.length || !chatEl) return;
            var fs = [];
            for (var f = 0; f < fileInput.files.length; f++) fs.push(fileInput.files[f]);
            App._addPendingImages(chatEl, fs);
            App.waitForPendingImages(chatEl, function() {
                try {
                    var cta = chatEl.querySelector('textarea');
                    if (cta) {
                        var m = cta.value.match(/@图\d+/g);   // 【修复】收集全部 @图N（同上方粘贴路径，多图不再丢标注）
                        if (m && m.length) { _moveTokenToQs(m.join(' ')); cta.value = ''; cta.dispatchEvent(new Event('input', { bubbles: true })); }
                    }
                } catch (e2) {}
                renderCards();
            });
        });

        // ===== 🎙 语音输入（Web Speech API，不可用时提示）=====
        micBtn.addEventListener('click', function(e) {
            e.stopPropagation();
            var SR = window.SpeechRecognition || window.webkitSpeechRecognition;
            if (!SR) { if (window.App && App._toast) App._toast('当前浏览器不支持语音输入'); return; }
            if (micBtn._rec && micBtn._listening) { try { micBtn._rec.stop(); } catch (e2) {} return; }
            try {
                var rec = new SR();
                rec.lang = 'zh-CN';
                rec.interimResults = true;
                rec.continuous = true;
                micBtn._rec = rec;
                micBtn._listening = true;
                micBtn.classList.add('is-listening');
                var base = ta.value;
                rec.onresult = function(ev) {
                    var txt = '';
                    for (var r = ev.resultIndex; r < ev.results.length; r++) {
                        if (ev.results[r][0]) txt += ev.results[r][0].transcript;
                    }
                    ta.value = base + (base && !/\s$/.test(base) ? ' ' : '') + txt;
                    ta.dispatchEvent(new Event('input', { bubbles: true }));
                };
                rec.onend = function() { micBtn._listening = false; micBtn.classList.remove('is-listening'); };
                rec.onerror = function() { micBtn._listening = false; micBtn.classList.remove('is-listening'); };
                rec.start();
                if (window.App && App._toast) App._toast('🎙 语音输入中…再次点击结束', 'info');
            } catch (e3) {
                micBtn._listening = false;
                if (window.App && App._toast) App._toast('语音输入启动失败：' + e3.message);
            }
        });

        // 发送函数（等待暂存图片就绪再发，与主对话框一致）
        // 【2026-11-29 附件修复】发送前取出暂存图片/粘贴卡，随消息传给 _quickSendToChat。
        // 旧版只发 text，暂存附件永远留在暂存区：模型收不到图、@粘贴N 卡片发不出去
        //（用户实测"粘贴后正文没有 粘贴文本001 字样"的根因）；顺带修复纯粘贴卡无法发送。
        function qsSend() {
            var text = ta.value.trim();
            var hasImgs = chatEl && ((App._pendingImages || {})[chatEl.id] || []).length;
            var hasPastes = chatEl && ((App._pendingPastes || {})[chatEl.id] || []).length;
            var hasLoading = chatEl && App._pendingImagesLoading && App._pendingImagesLoading[chatEl.id];
            if (!text && !hasImgs && !hasPastes) return;
            ta.value = '';
            autoResize();
            var doSend = function() {
                var qsImgs = [], qsPastes = [];
                if (chatEl) {
                    if (typeof App.takePendingImages === 'function') qsImgs = App.takePendingImages(chatEl);
                    if (typeof App.takePendingPastes === 'function') qsPastes = App.takePendingPastes(chatEl);
                }
                var _ok = self._quickSendToChat(chatId, text, { images: qsImgs, pastes: qsPastes });
                // 【丢稿修复 2026-12-04·delta·任务#4】发送失败(对话框已关闭/不存在)时恢复现场：
                // 文本回填输入框、附件退回暂存区、气泡提示，长稿不再无声消失
                if (_ok === false) {
                    ta.value = text;
                    autoResize();
                    try {
                        if (chatEl) {
                            if (qsImgs && qsImgs.length) {
                                var _map = App._pendingImages = App._pendingImages || {};
                                _map[chatEl.id] = (_map[chatEl.id] || []).concat(qsImgs);
                                if (typeof App.renderPendingImages === 'function') App.renderPendingImages(chatEl);
                            }
                            if (qsPastes && qsPastes.length) {
                                var _pmap = App._pendingPastes = App._pendingPastes || {};
                                _pmap[chatEl.id] = (_pmap[chatEl.id] || []).concat(qsPastes);
                                if (typeof App.renderPendingPastes === 'function') App.renderPendingPastes(chatEl);
                            }
                            if (typeof App.persistChatAttachments === 'function') App.persistChatAttachments(chatEl);
                        }
                    } catch (_eRestore) {}
                    try {
                        if (window.App && App._toast) App._toast('发送失败：目标对话框已关闭，内容已恢复到输入框');
                    } catch (_eToast) {}
                }
            };
            if (chatEl && (hasImgs || hasLoading)) {
                App.waitForPendingImages(chatEl, doSend);
            } else {
                doSend();
            }
        }

        // 按钮点击发送
        btn.addEventListener('click', function(e) {
            e.stopPropagation();
            qsSend();
        });

        // Enter 发送，Shift+Enter 换行
        ta.addEventListener('keydown', function(e) {
            if (e.key === 'Enter' && !e.shiftKey && !composing) {
                e.preventDefault();
                qsSend();
            }
            e.stopPropagation();
        });
    },

    // ===== 快速发送消息到指定对话 =====
    // opts.isGuardInject: true 表示小狗守卫注入的提示（不视为用户真实提问，
    // 验证轮、任务面板统计等应跳过它去找真正的用户问题）
    // opts.images / opts.pastes: 快速发送框 qsSend 已 take 的暂存附件（图片/粘贴文本卡）。
    // 【2026-11-29 附件修复】与主对话框 _doSend 同构：粘贴卡 →【@粘贴N 内容开始/结束】标注块，
    // 图片 →（以下是随消息附带的图片…【@图N】= 文件名）标注块 + history 多模态 parts，
    // 根治快速发送"粘贴无 @粘贴N 标注、图片发不到模型"的问题。
    _quickSendToChat: function(chatId, text, opts) {
        opts = opts || {};
        var pendingImgs = (opts.images && opts.images.length) ? opts.images.slice() : [];
        var pastes = (opts.pastes && opts.pastes.length) ? opts.pastes.slice() : [];
        if (pastes.length) {
            var pblock = '';
            for (var _pi = 0; _pi < pastes.length; _pi++) {
                var _pit = pastes[_pi] || {};
                var _ptxt = (typeof _pit === 'string') ? _pit : (_pit.text || '');
                var _pn = (typeof _pit === 'string') ? (_pi + 1) : _pit.n;
                pblock += '【@粘贴' + _pn + ' 内容开始】\n' + _ptxt + '\n【@粘贴' + _pn + ' 内容结束】\n';
            }
            text = (text ? text + '\n\n' : '') + '（以下是粘贴的原文，用户正文中出现的 @粘贴N 即指对应编号的内容）\n' + pblock;
        }
        if (pendingImgs.length) {
            var _imgNote = '';
            for (var _ini = 0; _ini < pendingImgs.length; _ini++) {
                var _in = (pendingImgs[_ini] && pendingImgs[_ini].n) || (_ini + 1);
                var _iname = (pendingImgs[_ini] && pendingImgs[_ini].name) ? '（文件名: ' + pendingImgs[_ini].name + '）' : '';
                _imgNote += '【@图' + _in + '】= ' + _iname + '\n';
            }
            text = (text ? text + '\n\n' : '') + '（以下是随消息附带的图片，用户正文中出现的 @图N 即指对应编号的图片）\n' + _imgNote;
        }
        // 找到对应的 chat 对象
        var chat = null;
        if (this.chatBoxes) {
            for (var i = 0; i < this.chatBoxes.length; i++) {
                if (this.chatBoxes[i].id === chatId) {
                    chat = this.chatBoxes[i];
                    break;
                }
            }
        }
        if (!chat || !chat.el) {
            console.warn('[QuickSend] 对话框 ' + chatId + ' 不存在');
            // 【丢稿修复 2026-12-04·delta·任务#4】向调用方(qsSend)显式回报失败，
            // 由其恢复输入框文本与附件——不再静默吞稿
            return false;
        }

        var box = chat.el;

        // 【防重复】守卫类注入（风筝停滞/小狗守卫）10 秒内相同内容只发一次，
        // 防止多个守卫模块或同一模块多次触发导致对话框出现两条重复提示
        if (opts.isGuardInject) {
            var _gNow = Date.now();
            if (!chat._lastGuardInject) chat._lastGuardInject = {};
            var _gKey = String(text).substring(0, 60);
            if (chat._lastGuardInject[_gKey] && (_gNow - chat._lastGuardInject[_gKey]) < 10000) {
                Store.addLog('info', chat.id, 'guard', '⚠️ 已拦截重复的守卫注入（10秒内相同内容），本次忽略');
                return;
            }
            chat._lastGuardInject[_gKey] = _gNow;
        }
        if (chat.isSending) {
            var qItem = { id: 'q' + Date.now() + Math.floor(Math.random() * 1000), text: text, _guardInject: !!opts.isGuardInject };
            if (pendingImgs.length) qItem.images = pendingImgs;   // 排队也带附件（出队端与主发送同款消费）
            chat.queue.push(qItem);
            this.renderQueue(box, chat);
            Store.addLog('info', chat.id, 'queue', '快速发送→排队 (' + chat.queue.length + '): ' + text.substring(0, 80));
            return;
        }

        // 直接发送
        if (pendingImgs.length) {
            // 图片消息：与主对话框同款——气泡渲染缩略图 + history 走多模态 parts
            this.addMsg(box, text, 'user', chat.modelId);
            try {
                var _users = box.querySelectorAll('.msg.user:not(.msg-editing)');
                var _lastUser = _users[_users.length - 1];
                if (_lastUser) {
                    var _imgWrap = document.createElement('div');
                    _imgWrap.className = 'msg-user-imgs';
                    _imgWrap.style.cssText = 'display:flex;flex-wrap:wrap;gap:6px;margin-top:6px;';
                    for (var _ii = 0; _ii < pendingImgs.length; _ii++) {
                        (function(_url) {
                            var _im = document.createElement('img');
                            _im.src = _url;
                            _im.style.cssText = 'max-width:160px;max-height:160px;border-radius:8px;cursor:zoom-in;';
                            _im.addEventListener('click', function() {
                                if (typeof App._openImageLightbox === 'function') App._openImageLightbox(_url);
                            });
                            _imgWrap.appendChild(_im);
                        })(pendingImgs[_ii].dataUrl);
                    }
                    _lastUser.appendChild(_imgWrap);
                }
            } catch (_eImg) {}
            var parts = [];
            for (var _pi2 = 0; _pi2 < pendingImgs.length; _pi2++) {
                parts.push({ type: 'image_url', image_url: { url: pendingImgs[_pi2].dataUrl } });
            }
            if (text) parts.push({ type: 'text', text: text });
            chat.history.push({ role: 'user', content: parts, _guardInject: !!opts.isGuardInject });
            Store.addLog('info', chat.id, 'send', '快速发送消息(含图片x' + pendingImgs.length + '): ' + text.substring(0, 80));
            this.sendToModel(box, chat);
            return;
        }
        this.addMsg(box, text, 'user', chat.modelId);
        this.showQueryPin(box, text);
        this.updateChatTitle(box, text);
        chat.history.push({ role: 'user', content: text, _guardInject: !!opts.isGuardInject });
        Store.addLog('info', chat.id, 'send', '快速发送消息: ' + text.substring(0, 80));
        this.sendToModel(box, chat);
    },

    // ===== 跳转到指定对话并居中显示 =====
    // 参数归一化：兼容 chatId 字符串（风筝尾巴/任务面板传入）与 chat 对象（导航箭头传入）。
    // 背景：与 app-chatbox.js 的同名方法会因加载/热更新顺序互相覆盖，两边都做归一化保证不失效。
    _focusChatBox: function(chatId, questionIndex) {
        if (chatId && typeof chatId === 'object') {
            questionIndex = undefined;
            chatId = chatId.id || '';
        }
        // 在已有对话框中查找
        var chat = null;
        if (this.chatBoxes) {
            for (var i = 0; i < this.chatBoxes.length; i++) {
                if (this.chatBoxes[i].id === chatId) {
                    chat = this.chatBoxes[i];
                    break;
                }
            }
        }
        if (!chat || !chat.el) {
            console.log('[TaskPanel] 对话框 ' + chatId + ' 不存在或已关闭');
            return;
        }

        var box = chat.el;
        var area = document.getElementById('canvasArea');
        var content_el = document.getElementById('canvasContent');
        if (!area || !content_el) return;

        // 激活（置顶）
        this.activate(box);

        // 使用画布坐标系（offsetLeft/Top）+ 当前缩放比例计算居中位置。
        // 修复：原先用 getBoundingClientRect + 强制 scale=1，画布有缩放（scale≠1）时
        // 计算出的偏移不含缩放系数，导致摄像机跳不到目标对话（尤其恢复的对话）。
        var scale = this.canvasScale ? this.canvasScale() : 1;
        var cx = box.offsetLeft + box.offsetWidth / 2;
        var cy = box.offsetTop + box.offsetHeight / 2;
        var tx = area.clientWidth / 2 - cx * scale;
        var ty = area.clientHeight / 2 - cy * scale;

        // 带动画居中（保持当前缩放，不强制重置为 1）
        this.canvasSetView(tx, ty, scale, true);
        this.updateMinimap();

        // 关闭任务面板
        this.closeTaskPanel();

        // 添加高亮闪烁效果
        var userMessages = box.querySelectorAll('.msg.user:not(.msg-editing)');
        var targetMessage = userMessages[questionIndex];
        /* 【懒渲染适配 2026-11-23】提问卡片列表来自数据层全量（Store/history），questionIndex 是
           全对话第 N 条提问；懒渲染/裁剪后 DOM 窗口内只有最近 ~100 条 user，长对话下索引越界
           → 点击提问卡片静默不跳。同步补载全部历史（分批，几百条 <1s）后重查索引。 */
        if (!targetMessage && questionIndex >= userMessages.length) {
            var _tb = box.querySelector('.chatbox-body');
            try {
                if (_tb) {
                    var _guard = 0;
                    while (typeof App.loadEarlierMessages === 'function' && _tb._lazyHist && _tb._lazyHist.head > 0 && _guard++ < 200) {
                        App.loadEarlierMessages(_tb);
                    }
                    userMessages = box.querySelectorAll('.msg.user:not(.msg-editing)');
                    targetMessage = userMessages[questionIndex];
                }
            } catch (eQ) {}
        }
        if (targetMessage) {
            targetMessage.scrollIntoView({ behavior: 'smooth', block: 'center' });
            targetMessage.classList.add('msg-nav-highlight');
            setTimeout(function() { targetMessage.classList.remove('msg-nav-highlight'); }, 1600);
        }

        box.classList.add('chatbox--highlight');
        setTimeout(function() {
            box.classList.remove('chatbox--highlight');
        }, 2000);
    },

    // ===== HTML 转义 =====
    _esc: function(str) {
        if (!str) return '';
        var div = document.createElement('div');
        div.textContent = String(str);
        return div.innerHTML;
    }
});
;

/* ==== app-brain.js ==== */
// 主脑（Main Brain）v2 —— 风筝观察者式
// 底栏「主脑」按钮 → 点击用角色列表的「主脑」角色打开普通对话框（App.openRoleChat），
// 并自动把后台（/api/brain）已收集的报告+历史插入为首条消息发给主脑。
// 旧常驻面板 toggle/poll 保留（BrainPanel.toggle 可手动调用），默认入口不再使用。
(function () {
  'use strict';
  if (window.BrainPanel) return;

  var API = {
    state: '/api/brain/state',
    chat: '/api/brain/chat',
    control: '/api/brain/control',
    summary: '/api/brain/summary',
    report: '/api/brain/report'
  };
  var st = {
    open: false, timer: null, sending: false,
    lastLen: 0, unread: 0, autoReport: true, interval: 60
  };

  // ---------- 底栏按钮（插在「守卫」按钮前，即小狗守卫的右侧，与风筝/守卫风格一致） ----------
  function injectBtn(){}/* 已按需移除底栏主脑按钮（管家团已含主脑）*/
  /* ---------- 点击主脑 → 风筝观察者式：打开普通角色对话框，并自动插入后台收集的记录 ---------- */
  function findBrainRole(cb) {
    fetch('/api/roles')
      .then(function (r) { return r.json(); })
      .then(function (res) {
        var all = (res && (res.roles || res.data)) || [];
        var exact = all.find(function (r) { return (r.name || '').trim() === '主脑'; });
        var loose = all.find(function (r) { return (r.name || '').indexOf('主脑') > -1; });
        cb(exact || loose || null);
      })
      .catch(function () { cb(null); });
  }

  var st = window.__brainState = window.__brainState || { injecting: false };

  function openBrainChat() {
    if (st.injecting) return; // 注入进行中防重入，避免向同一对话框重复注入
    // 【UI 对齐】峰控对话只走 App.openRoleChat（与用户普通对话完全相同的 chatbox 样式与按钮），
    // 不再回退到旧私有 brain-panel 面板，保证样式/UI/上方按钮 100% 对齐。
    if (!window.App || typeof App.openRoleChat !== 'function') {
      _dlgAlert('对话组件未就绪，请刷新页面后重试');
      return;
    }
    // 先记录打开前已有的对话框集合，之后只认新增的那个，避免取错目标
    var before = new Set(Array.prototype.map.call(document.querySelectorAll('.chatbox'), function (b) { return b; }));
    findBrainRole(function (role) {
      App.openRoleChat(role || { id: '', name: '主脑', avatar: '🧠' });
      st.injecting = true;
      waitForNewChatbox(before, function (box) {
        injectBrainContext(box);
        st.injecting = false;
      }, function () { st.injecting = false; });
    });
  }

  /* 轮询等待 openRoleChat 创建的新对话框出现（最长 5 秒），规避固定延时的竞态 */
  function waitForNewChatbox(before, cb, onTimeout) {
    var tries = 0;
    (function poll() {
      var boxes = document.querySelectorAll('.chatbox');
      var fresh = null;
      for (var i = boxes.length - 1; i >= 0; i--) {
        if (!before.has(boxes[i])) { fresh = boxes[i]; break; }
      }
      if (fresh) { cb(fresh); return; }
      if (++tries > 50) { if (onTimeout) onTimeout(); return; } // 5 秒仍未见新对话框，放弃注入（不打扰）
      setTimeout(poll, 100);
    })();
  }

  /* 把后台已收集的信息（最近报告 + 播报/对话历史）作为首条消息插入主脑对话框并发送 */
  function injectBrainContext(box) {
    var parts = [];
    fetch(API.report).then(function (r) { return r.json(); }).catch(function () { return null; }).then(function (d) {
      if (d && d.ok && d.text) parts.push('═══ 主脑最近报告（' + (d.time || '') + '）═══\n' + d.text);
      return fetch(API.state, { cache: 'no-store' }).then(function (r) { return r.json(); }).catch(function () { return null; });
    }).then(function (d) {
      if (d && d.ok && Array.isArray(d.history)) {
        var lines = d.history.slice(-30).map(function (m) {
          if (!m || !m.text) return '';
          if (m.role === 'user') return '用户：' + String(m.text).slice(0, 300);
          if (m.role === 'event') return (m.level && m.level !== 'info' ? '[事件/' + m.level + '] ' : '') + String(m.text).slice(0, 300);
          return '主脑：' + String(m.text).slice(0, 300);
        }).filter(function (s) { return s; });
        if (lines.length) parts.push('═══ 主脑面板最近记录 ═══\n' + lines.join('\n'));
      }
      if (!parts.length) return; // 后台暂无记录，不打扰
      var text = '（以下是主脑后台自动收集的观察记录，请你接管继续分析）\n\n' + parts.join('\n\n') +
                 '\n\n═══ 接管请求 ═══\n请基于以上记录，给出当前项目状态的判断和建议。';
      if (!box) return;
      var input = box.querySelector('textarea') ||
                  box.querySelector('.chatbox-input') ||
                  box.querySelector('input[type="text"]');
      var btn = box.querySelector('.send-btn');
      if (input && btn) {
        input.value = text;
        input.dispatchEvent(new Event('input', { bubbles: true }));
        setTimeout(function () { btn.click(); }, 100);
      }
    });
  }

  // ---------- 面板 DOM ----------
  function ensurePanel() {
    if (document.getElementById('brainPanel')) return;
    var p = document.createElement('div');
    p.id = 'brainPanel';
    p.className = 'brain-panel';
    p.innerHTML =
      '<div class="brain-head">' +
        '<span class="brain-title">🧠 主脑<span class="brain-sub" id="brainSub">观察中</span></span>' +
        '<span class="brain-head-ops">' +
          '<label class="brain-switch" title="自主播报开关（关闭后主脑只答不推）">' +
            '<input type="checkbox" id="brainAutoChk" checked> 播报</label>' +
          '<input id="brainIntervalInput" type="number" min="20" max="600" step="10" ' +
            'style="width:52px;height:22px;margin-right:4px;padding:0 4px;border:1px solid var(--border,#444);border-radius:4px;background:var(--bg-card,#1e1e1e);color:var(--text,#ddd);font-size:12px" ' +
            'title="采集周期（秒），范围 20~600，回车保存" />' +
          '<span style="font-size:12px;color:var(--text2,#888);margin-right:4px">秒/轮</span>' +
          '<button id="brainPauseBtn" class="brain-mini-btn" title="暂停观察30分钟（大规模改代码时用）">暂停观察</button>' +
          '<button id="brainSumBtn" class="brain-mini-btn" title="立即触发一次总结">总结</button>' +
          '<button id="brainCopyBtn" class="brain-mini-btn" title="一键复制主脑最近一次总结/报告全文，可粘贴给其他对话">复制报告</button>' +
          '<button id="brainMinBtn" class="brain-mini-btn brain-close-x" title="最小化（主脑后台继续运行）"><svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" style="display:block;margin:auto"><path d="M4 4l8 8M12 4l-8 8"/></svg></button>' +
        '</span>' +
      '</div>' +
      '<div class="brain-msgs" id="brainMsgs"></div>' +
      '<div class="brain-inputrow">' +
        '<input id="brainInput" type="text" placeholder="问主脑（如：刚才那个报错怎么回事？）" />' +
        '<button id="brainVoiceBtn" class="voice-btn brain-voice-btn" title="语音输入（识别结果写入左侧输入框，说「发送」可直接发送）">🎤</button>' +
        '<button id="brainSendBtn">发送</button>' +
      '</div>';
    document.body.appendChild(p);

    // 左边缘拖拽调宽（记忆到 localStorage）
    (function () {
      var handle = document.createElement('div');
      handle.className = 'brain-resize-handle';
      p.appendChild(handle);
      var W_MIN = 320, W_MAX = Math.floor(window.innerWidth * 0.9);
      var saved = parseInt(localStorage.getItem('brainPanelW') || '', 10);
      if (saved >= W_MIN && saved <= 1600) p.style.width = saved + 'px';
      var startX = 0, startW = 0, dragging = false;
      function onMove(e) {
        if (!dragging) return;
        var w = startW + (startX - e.clientX);
        w = Math.max(W_MIN, Math.min(w, W_MAX));
        p.style.width = w + 'px';
        e.preventDefault();
      }
      function onUp() {
        if (!dragging) return;
        dragging = false;
        document.removeEventListener('mousemove', onMove);
        document.removeEventListener('mouseup', onUp);
        localStorage.setItem('brainPanelW', String(p.offsetWidth));
      }
      handle.addEventListener('mousedown', function (e) {
        dragging = true; startX = e.clientX; startW = p.offsetWidth;
        document.addEventListener('mousemove', onMove);
        document.addEventListener('mouseup', onUp);
        e.preventDefault();
      });
      handle.addEventListener('touchstart', function (e) {
        dragging = true; startX = e.touches[0].clientX; startW = p.offsetWidth;
      }, { passive: true });
      handle.addEventListener('touchmove', function (e) {
        if (!dragging) return;
        var w = startW + (startX - e.touches[0].clientX);
        p.style.width = Math.max(W_MIN, Math.min(w, W_MAX)) + 'px';
        e.preventDefault();
      }, { passive: false });
      handle.addEventListener('touchend', onUp);
    })();

    document.getElementById('brainMinBtn').addEventListener('click', function () { toggle(); });
    document.getElementById('brainSendBtn').addEventListener('click', send);
    document.getElementById('brainInput').addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && !e.isComposing) send();
    });
    document.getElementById('brainAutoChk').addEventListener('change', function () {
      st.autoReport = this.checked;
      fetch(API.control, { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ auto_report: st.autoReport }) });
    });
    var intervalInput = document.getElementById('brainIntervalInput');
    intervalInput.addEventListener('keydown', function (e) {
      if (e.key !== 'Enter') return;
      var v = parseInt(this.value, 10);
      if (!v || v < 20 || v > 600) { pushLocal('brain', '采集周期需在 20~600 秒之间'); return; }
      st.interval = v;
      fetch(API.control, { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ interval: v }) });
      pushLocal('brain', '采集周期已设为每 ' + v + ' 秒一次。');
      this.blur();
    });
    document.getElementById('brainPauseBtn').addEventListener('click', function () {
      fetch(API.control, { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ paused: true }) });
      pushLocal('brain', '已暂停观察 30 分钟（期间只答不采），可点「暂停观察」旁状态恢复或等它自动恢复。');
    });
    document.getElementById('brainSumBtn').addEventListener('click', function () {
      fetch(API.summary, { method: 'POST' });
      pushLocal('brain', '手动总结已触发，主脑正在思考…');
    });
    document.getElementById('brainCopyBtn').addEventListener('click', function () {
      var btn = this;
      fetch(API.report).then(function (r) { return r.json(); }).then(function (d) {
        if (!d || !d.ok || !d.text) { btn.textContent = '无报告'; setTimeout(function(){ btn.textContent = '复制报告'; }, 1500); return; }
        var full = '【主脑报告】' + (d.time || '') + '\n\n' + d.text + '\n\n（来自主脑自动观察，请结合当前对话处理）';
        var done = function () {
          btn.textContent = '已复制✓';
          pushLocal('brain', '报告已复制到剪贴板，可直接粘贴到任意对话发给执行 AI。');
          setTimeout(function(){ btn.textContent = '复制报告'; }, 1500);
        };
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(full).then(done).catch(function () { fallbackCopy(full); done(); });
        } else { fallbackCopy(full); done(); }
      }).catch(function () { btn.textContent = '复制失败'; setTimeout(function(){ btn.textContent = '复制报告'; }, 1500); });
    });
  }

  function fallbackCopy(text) {
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand('copy'); } catch (e) {}
    document.body.removeChild(ta);
  }

  function pushLocal(kind, text) {
    var box = document.getElementById('brainMsgs');
    if (!box) return;
    box.appendChild(mkMsg({ role: 'brain', kind: kind, text: text, ts: Date.now() / 1000 }));
    // 【DOM 防膨胀】本地追加的消息超过 200 条时裁掉最旧的
    while (box.children.length > 200) box.removeChild(box.firstElementChild);
    box.scrollTop = box.scrollHeight;
  }

  // ---------- 消息渲染 ----------
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
    });
  }
  function tm(ts) {
    try {
      var d = ts > 1e12 ? new Date(ts) : new Date(ts * 1000);
      return d.toTimeString().slice(0, 5);
    } catch (e) { return ''; }
  }
  function mkMsg(m) {
    var div = document.createElement('div');
    if (m.role === 'event') {
      div.className = 'brain-msg brain-ev brain-ev--' + (m.level || 'info');
      div.innerHTML = '<span class="brain-ev-line">⚡ [' + esc(m.kind) + '] ' + esc(m.text) +
        '</span><span class="brain-tm">' + tm(m.ts) + '</span>';
      div.title = '系统事件（折叠条，聚合金色/warn 橙/error 红）';
    } else if (m.role === 'user') {
      // UI 对齐主对话：复用 .msg.user 渐变气泡 + .msg-copy-btn 复制按钮
      div.className = 'msg user brain-msg';
      var rawU = String(m.text == null ? '' : m.text);
      div.dataset.originalText = rawU;
      var tSpan = document.createElement('span');
      tSpan.className = 'msg-user-text';
      tSpan.textContent = rawU;
      div.appendChild(tSpan);
      var cpBtn = document.createElement('button');
      cpBtn.className = 'msg-copy-btn';
      cpBtn.title = '复制消息';
      cpBtn.innerHTML = '📋';
      cpBtn.addEventListener('click', function (e) {
        e.stopPropagation();
        var done = function () { cpBtn.innerHTML = '✓'; cpBtn.classList.add('copied'); setTimeout(function () { cpBtn.innerHTML = '📋'; cpBtn.classList.remove('copied'); }, 1500); };
        if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(rawU).then(done, function () { fallbackCopy(rawU); done(); });
        else { fallbackCopy(rawU); done(); }
      });
      div.appendChild(cpBtn);
      var tmU = document.createElement('span');
      tmU.className = 'brain-tm';
      tmU.textContent = tm(m.ts);
      div.appendChild(tmU);
    } else {
      // UI 对齐主对话：复用 .msg.ai 渐变气泡 + Markdown + .msg-ai-copy-btn
      div.className = 'msg ai md-body brain-msg' + (m.level === 'warn' || m.level === 'error' ? ' brain-ai--alert' : '');
      var raw = String(m.text == null ? '' : m.text);
      div.dataset.originalText = raw;
      try {
        div.innerHTML = (window.App && typeof App.renderMarkdown === 'function')
          ? App.renderMarkdown(raw) : esc(raw).replace(/\n/g, '<br>');
      } catch (e) { div.innerHTML = esc(raw).replace(/\n/g, '<br>'); }
      try { if (window.App && typeof App.enhanceCodeBlocks === 'function') App.enhanceCodeBlocks(div); } catch (e) {}
      var aiCopyBtn = document.createElement('button');
      aiCopyBtn.className = 'msg-copy-btn msg-ai-copy-btn';
      aiCopyBtn.title = '复制答案';
      aiCopyBtn.innerHTML = '📋';
      aiCopyBtn.addEventListener('click', function (e) {
        e.stopPropagation();
        var done = function () { aiCopyBtn.innerHTML = '✓'; aiCopyBtn.classList.add('copied'); setTimeout(function () { aiCopyBtn.innerHTML = '📋'; aiCopyBtn.classList.remove('copied'); }, 1500); };
        if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(raw).then(done, function () { fallbackCopy(raw); done(); });
        else { fallbackCopy(raw); done(); }
      });
      div.appendChild(aiCopyBtn);
      var tmA = document.createElement('span');
      tmA.className = 'brain-tm';
      tmA.textContent = tm(m.ts);
      div.appendChild(tmA);
    }
    return div;
  }

  function render(history) {
    var box = document.getElementById('brainMsgs');
    if (!box || !Array.isArray(history)) return;
    var sig = history.length + '|' + (history.length ? (history[history.length - 1].text || '').slice(0, 40) : '');
    if (sig === st._sig) return;
    st._sig = sig;
    box.innerHTML = '';
    // 【DOM 防膨胀】历史可能很长，只渲染最近 200 条，避免面板 DOM 无限扩大
    var _slice = history.length > 200 ? history.slice(-200) : history;
    _slice.forEach(function (m) { box.appendChild(mkMsg(m)); });
    box.scrollTop = box.scrollHeight;
  }

  // ---------- 轮询 ----------
  function poll() {
    if (document.hidden) return; // 页面不可见时跳过，防后台标签堆积请求
    fetch(API.state, { cache: 'no-store' }).then(function (r) { return r.json(); }).then(function (d) {
      if (!d || !d.ok) return;
      var s = d.state || {};
      // 【修复】getElementById 结果判空再取 .value（元素可能尚未注入）
      var intervalEl = document.getElementById('brainIntervalInput');
      if (s.interval && document.activeElement !== intervalEl
          && intervalEl && intervalEl.value != s.interval) {
        intervalEl.value = s.interval;
      }
      var sub = document.getElementById('brainSub');
      if (sub) sub.textContent = s.paused ? '已暂停' : (s.running ? '观察中 · ' + (s.cycles || 0) + ' 轮' : '启动中');
      render(d.history);
      // 未读角标：面板收起且出现新 warn/summary
      if (!st.open) {
        var n = (d.history || []).length;
        if (n > st.lastLen) {
          var bad = (d.history || []).slice(st.lastLen).some(function (m) {
            return m.role === 'event' && m.level !== 'info' || m.role === 'brain';
          });
          st.unread += n - st.lastLen;
          var dot = document.getElementById('brainDot');
          if (dot && bad) dot.classList.add('brain-dot--alert');
        }
        st.lastLen = n;
      }
    }).catch(function () {}).finally(function () {
      // 链式调度：上一轮请求结束后才排下一轮，服务器卡顿时请求不会堆积叠罗汉
      if (st.timer) { clearTimeout(st.timer); }
      st.timer = setTimeout(poll, 8000);
    });
  }
  function startPoll() {
    if (st.timer) return;
    poll();
  }
  function stopPoll() {
    if (st.timer) { clearTimeout(st.timer); st.timer = null; }
  }

  // ---------- 开合 ----------
  function toggle() {
    st.open = !st.open;
    ensurePanel();
    document.getElementById('brainPanel').classList.toggle('brain-open', st.open);
    var dot = document.getElementById('brainDot');
    if (st.open && dot) { dot.classList.remove('brain-dot--alert'); st.unread = 0; }
    if (st.open) { poll(); var i = document.getElementById('brainInput'); if (i) i.focus(); }
  }

  // ---------- 发送 ----------
  function send() {
    var inp = document.getElementById('brainInput');
    var text = (inp.value || '').trim();
    if (!text || st.sending) return;
    inp.value = '';
    pushLocal('user', text);
    st.sending = true;
    var btn = document.getElementById('brainSendBtn');
    btn.textContent = '…';
    fetch(API.chat, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: text }) })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        st._sig = null; // 强制重渲染
        poll();
      })
      .catch(function () { pushLocal('brain', '（网络错误，发送失败）'); })
      .finally(function () { st.sending = false; btn.textContent = '发送'; });
  }

  // ---------- 启动 ----------
  function boot() { injectBtn(); startPoll(); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();

  window.BrainPanel = { toggle: toggle, poll: poll };
})();
;

/* ==== app-butler.js ==== */
// 管家团（Butler Team）v2 —— 底栏按钮，插在底部状态栏（.statusbar）末尾
// 单按钮「管家团」：点击弹出角色面板（健康师/工作日志师/游戏导师/长期导师/理财投资专家…来自 team.json），
// 选角色后打开普通对话框（App.openRoleChat），并自动注入该角色档案+近7天摘要。
(function () {
  'use strict';
  if (window.ButlerPanel) return;

  // team 缓存：首次成功后 5 分钟内点击秒开
  var _teamCache = { data: null, ts: 0 };

  function fetchTeam(cb) {
    fetch('/api/butler/team')
      .then(function (r) { return r.json(); })
      .then(function (res) { cb((res && res.team) || []); })
      .catch(function () { cb([]); });
  }

  function findRole(name, cb) {
    fetch('/api/roles')
      .then(function (r) { return r.json(); })
      .then(function (res) {
        var all = (res && (res.roles || res.data)) || [];
        var exact = all.find(function (r) { return (r.name || '').trim() === name; });
        var loose = all.find(function (r) { return (r.name || '').indexOf(name) > -1; });
        cb(exact || loose || null);
      })
      .catch(function () { cb(null); });
  }

  function fetchSummary(role, cb) {
    fetch('/api/butler/state?role=' + encodeURIComponent(role))
      .then(function (r) { return r.json(); })
      .then(function (res) { cb((res && res.summary) || ''); })
      .catch(function () { cb(''); });
  }

  // ---------- 角色选择面板 ----------
  var st = { panel: null, injecting: false, onDoc: null };

  function closePanel() {
    if (st.onDoc) { document.removeEventListener('click', st.onDoc); st.onDoc = null; }
    if (st.panel) { st.panel.remove(); st.panel = null; }
  }

  // team 缓存：首次成功后 5 分钟内点击秒开，不再被慢接口卡住
  var _teamCache = { data: null, ts: 0 };

  function openPanel(anchorBtn) {
    if (st.panel) { closePanel(); return; }
    // 【2026-10-11 修复下拉慢】先立即建面板（加载态），数据回来再填充——点击秒开。
    // 旧版是等 /api/butler/team 返回才建面板，后端一卡面板就半天不出。
    // 并加 5 分钟缓存：首次成功后点击直接秒开，不再每次都等接口。
    var p = document.createElement('div');
    p.id = 'butlerTeamPanel';
    var _bl = false;
    try { _bl = (document.documentElement.getAttribute('data-theme') === 'light'); } catch (e) {}
    p.style.cssText = _bl
      ? 'position:fixed;z-index:99999;background:rgba(248,250,253,.98);border:1px solid #d8dfe9;' +
        'border-radius:10px;box-shadow:0 8px 24px rgba(0,0,0,.15);padding:10px;min-width:200px;color:#1f2430;'
      : 'position:fixed;z-index:99999;background:rgba(20,24,32,.96);border:1px solid rgba(255,255,255,.12);' +
        'border-radius:10px;box-shadow:0 8px 24px rgba(0,0,0,.45);padding:10px;min-width:200px;color:#cfd8e3;';
    var title = document.createElement('div');
    title.textContent = '管家团 · 选择角色';
    title.style.cssText = 'font-size:12px;opacity:.6;margin-bottom:8px;';
    p.appendChild(title);
    document.body.appendChild(p);
    st.panel = p;
    st.lastAnchor = anchorBtn;
    positionPanel(p, anchorBtn);
    bindOutsideClose(anchorBtn);
    var cached = _teamCache.data && (Date.now() - _teamCache.ts < 5 * 60 * 1000);
    if (cached) { fillPanel(p, _teamCache.data, anchorBtn); return; }
    var loading = document.createElement('div');
    loading.textContent = '加载中…';
    loading.className = 'bt-loading';
    loading.style.cssText = 'font-size:12px;opacity:.5;padding:4px 2px;';
    p.appendChild(loading);
    fetchTeam(function (team) {
      if (!st.panel || st.panel !== p) return; // 面板已关/重开
      if (team && team.length) { _teamCache.data = team; _teamCache.ts = Date.now(); }
      fillPanel(p, team, anchorBtn);
    });
  }

  function fillPanel(p, team, anchorBtn) {
    var old = p.querySelector('.bt-loading'); if (old) old.remove();
    if (p.querySelector('.bt-item')) return;  // 防重复填充
    if (!team || !team.length) {
      var tip = document.createElement('div');
      tip.textContent = '\uff08角色列表加载失败，稍后再试\uff09';
      tip.style.cssText = 'font-size:12px;opacity:.5;';
      p.appendChild(tip);
    }
    team.forEach(function (m) {
      var b = document.createElement('button');
      b.className = 'bt-item';
      b.style.cssText = 'display:flex;align-items:center;gap:8px;width:100%;text-align:left;padding:8px 10px;' +
        'margin:2px 0;border:none;border-radius:8px;background:transparent;cursor:pointer;font-size:13px;color:#cfd8e3;transition:background .15s;';
      b.onmouseenter = function () { b.style.background = 'rgba(52,152,219,.35)'; b.style.color = '#fff'; };
      b.onmouseleave = function () { b.style.background = 'transparent'; b.style.color = '#cfd8e3'; };
      var av = document.createElement('span');
      /* 线性自绘 SVG 图标（stroke 风格 + currentColor）：🛠团队成员 💗伴侣 🧒孩子 🏡父母；其余 emoji 保持原样 */
      if (!window.ZF_REL_ICONS) {
        window.ZF_REL_ICONS = {
          '\ud83d\udee0': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.25" stroke-linecap="round" stroke-linejoin="round" width="18" height="18"><path d="M13 5l6 6-2 2-6-6 2-2z"/><path d="M11 7L4 14a2 2 0 0 0 0 3l3 3a2 2 0 0 0 3 0l7-7"/><path d="M9 13l2 2"/></svg>',
          '\ud83d\udc97': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.25" stroke-linecap="round" stroke-linejoin="round" width="18" height="18"><path d="M12 20.3l-6.7-6.6a4.4 4.4 0 0 1 6.2-6.2l.5.5.5-.5a4.4 4.4 0 0 1 6.2 6.2z"/></svg>',
          '\ud83d\udc92': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.25" stroke-linecap="round" stroke-linejoin="round" width="18" height="18"><circle cx="12" cy="12" r="8.5"/><path d="M9 5.5c.5-1.5 1.5-2 3-2s2.5.5 3 2"/><circle cx="9.2" cy="11" r=".4" fill="currentColor"/><circle cx="14.8" cy="11" r=".4" fill="currentColor"/><path d="M9.5 14.5a3.5 3.5 0 0 0 5 0"/></svg>',
          '\ud83c\udfe1': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.25" stroke-linecap="round" stroke-linejoin="round" width="18" height="18"><path d="M4 11l8-7 8 7"/><path d="M6 10v10h12V10"/><path d="M10 20v-5h4v5"/></svg>'
        };
      }
      var _icon = window.ZF_REL_ICONS[String(m.avatar || '').trim()];
      if (_icon) {
        av.innerHTML = _icon;
        av.style.cssText = 'display:inline-flex;width:18px;height:18px;align-items:center;justify-content:center;';
      } else {
        av.textContent = m.avatar || '\ud83d\udc64';
        av.style.fontSize = '18px';
      }
      var nm = document.createElement('span');
      nm.textContent = m.name || m;
      b.appendChild(av); b.appendChild(nm);
      var roleName = m.name || m;
      b.onclick = function () { closePanel(); openRoleChat(roleName); };
      p.appendChild(b);
    });
    appendTimersSection(p, function () { positionPanel(p, anchorBtn || st.lastAnchor); });
    positionPanel(p, anchorBtn || st.lastAnchor);
  }

  // ---------- 员工定时任务管理区（P4）：列表/启停/删/新增 ----------
  function fmtSched(sch) {
    if (!sch) return '';
    if (sch.type === 'daily') return '每日 ' + (sch.time || '');
    if (sch.type === 'interval') return '每 ' + (sch.seconds || 0) + ' 秒';
    if (sch.type === 'once') return sch.at ? '一次 @' + sch.at : ('一次 延时' + (sch.delay_minutes || 0) + '分');
    if (sch.type === 'weekly') return '每周' + '一二三四五六日'.charAt(sch.weekday || 0) + ' ' + (sch.time || '');
    return '';
  }
  /* B3 员工运行状态：定时任务条目叠加 连败数/下次触发/重试状态（数据源=timers，后端 B2 写入） */
  function timerStatus(t) {
    var parts = [];
    if ((t.fail_count || 0) > 0) parts.push('连败' + t.fail_count);
    if (t.next_retry_at && t.next_retry_at > Date.now()) parts.push('重试@' + new Date(t.next_retry_at).toLocaleTimeString());
    var nd = null;
    try { if (window.ZFNextDue) nd = ZFNextDue(t.schedule); } catch (e) {}
    if (nd) parts.push('下次 ' + nd);
    return parts.length ? (' [' + parts.join(' · ') + ']') : '';
  }
  function fetchTimers(cb) {
    fetch('/api/employee/timers').then(function (r) { return r.json(); })
      .then(function (res) { cb((res && res.timers) || []); })
      .catch(function () { cb([]); });
  }
  function timerOp(op, payload, cb) {
    fetch('/api/employee/timers', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(Object.assign({ op: op }, payload || {}))
    }).then(function (r) { return r.json(); }).then(function () { if (cb) cb(); }).catch(function () { if (cb) cb(); });
  }
  function appendTimersSection(p, done) {
    var sec = document.createElement('div');
    sec.className = 'bt-timers';
    sec.style.cssText = 'border-top:1px solid rgba(255,255,255,.12);margin-top:8px;padding-top:6px;min-width:260px;';
    var head = document.createElement('div');
    head.style.cssText = 'display:flex;justify-content:space-between;align-items:center;font-size:12px;opacity:.6;margin-bottom:4px;';
    head.innerHTML = '<span>⏰ 员工定时任务</span>';
    var addBtn = document.createElement('button');
    addBtn.textContent = '+ 新建';
    addBtn.style.cssText = 'font-size:11px;padding:1px 8px;border-radius:6px;border:1px solid rgba(255,255,255,.2);background:transparent;color:#cfd8e3;cursor:pointer;';
    head.appendChild(addBtn);
    sec.appendChild(head);
    var list = document.createElement('div');
    sec.appendChild(list);
    addBtn.onclick = function () {
      _dlgPrompt('员工名（需与团队成员名一致）：').then(function (name) {
        if (!name) return;
        return _dlgPrompt('到点要干的活（指令内容）：').then(function (promptTxt) {
          if (!promptTxt) return;
          return _dlgPrompt('触发方式：daily / interval / once / weekly', 'daily').then(function (schType) {
            if (['daily', 'interval', 'once', 'weekly'].indexOf(schType) < 0) return;
            var sch;
            if (schType === 'daily') {
              return _dlgPrompt('每日几点触发（HH:MM）', '09:00').then(function (tm) {
                if (!tm) return;
                timerOp('add', { name: name, task_prompt: promptTxt, schedule: { type: 'daily', time: tm }, box_id: '' }, function () { refresh(); });
              });
            }
            if (schType === 'once') {
              return _dlgPrompt('延时几分钟触发（或留空输绝对时间 YYYY-MM-DD HH:MM）', '5').then(function (v) {
                if (!v) return;
                var sch2 = /^\d{4}-\d{2}-\d{2} /.test(v) ? { type: 'once', at: v } : { type: 'once', delay_minutes: parseFloat(v) || 0 };
                timerOp('add', { name: name, task_prompt: promptTxt, schedule: sch2, box_id: '' }, function () { refresh(); });
              });
            }
            if (schType === 'weekly') {
              return _dlgPrompt('周几（0=周一..6=周日）', '1').then(function (wd) {
                if (wd === null || wd === '') return;
                return _dlgPrompt('几点触发（HH:MM）', '09:00').then(function (tm) {
                  if (!tm) return;
                  timerOp('add', { name: name, task_prompt: promptTxt, schedule: { type: 'weekly', weekday: parseInt(wd, 10) || 0, time: tm }, box_id: '' }, function () { refresh(); });
                });
              });
            }
            return _dlgPrompt('间隔秒数（最小 60）', '3600').then(function (secStr) {
              var secN = parseInt(secStr, 10);
              if (!secN || secN < 60) return;
              timerOp('add', { name: name, task_prompt: promptTxt, schedule: { type: 'interval', seconds: secN }, box_id: '' }, function () { refresh(); });
            });
          });
        });
      });
    };
    function refresh() {
      fetchTimers(function (timers) {
        list.innerHTML = '';
        if (!timers.length) {
          var none = document.createElement('div');
          none.textContent = '（暂无定时任务）';
          none.style.cssText = 'font-size:11px;opacity:.45;padding:2px 0;';
          list.appendChild(none);
        }
        timers.forEach(function (t) {
          var row = document.createElement('div');
          row.style.cssText = 'display:flex;align-items:center;gap:6px;font-size:12px;color:#cfd8e3;padding:2px 0;';
          var info = document.createElement('span');
          var lr = t.last_run ? new Date(t.last_run).toLocaleString() : '未运行';
          var st = t.last_status === 'ok' ? '✅' : (t.last_status ? '❌' : '');
          info.textContent = (t.enabled ? '🟢' : '⚪') + ' ' + t.name + ' · ' + fmtSched(t.schedule) + ' · ' + st + lr + timerStatus(t);
          if (t.last_status && t.last_status.indexOf('熔断') >= 0) info.title = t.last_status;
          info.style.cssText = 'flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;';
          var tg = document.createElement('button');
          tg.textContent = t.enabled ? '停' : '启';
          tg.style.cssText = btnCss();
          tg.onclick = function () { timerOp(t.enabled ? 'disable' : 'enable', { id: t.id }, refresh); };
          var del = document.createElement('button');
          del.textContent = '删';
          del.style.cssText = btnCss();
          del.onclick = function () { _dlgConfirm('删除定时任务「' + t.name + '」？').then(function (ok) { if (ok) timerOp('remove', { id: t.id }, refresh); }); };
          row.appendChild(info); row.appendChild(tg); row.appendChild(del);
          list.appendChild(row);
        });
        if (done) done();
      });
    }
    function btnCss() {
      return 'font-size:11px;padding:1px 6px;border-radius:6px;border:1px solid rgba(255,255,255,.2);background:transparent;color:#cfd8e3;cursor:pointer;';
    }
    p.appendChild(sec);
    refresh();
  }

  /* B3：下次触发时间预览（纯前端估算，与后端 _next_due 同口径；无 jitter 参与，展示近似值） */
  window.ZFNextDue = function (sch) {
    if (!sch || !sch.type) return null;
    function hhmm(t) {
      var d = new Date(); d.setHours(parseInt((t || '09:00').split(':')[0], 10) || 0);
      d.setMinutes(parseInt((t || '09:00').split(':')[1], 10) || 0); d.setSeconds(0);
      return d;
    }
    var now = Date.now();
    if (sch.type === 'daily') { var d = hhmm(sch.time); if (d.getTime() <= now) d = new Date(d.getTime() + 864e5); return d.toLocaleString(); }
    if (sch.type === 'weekly') { var d2 = hhmm(sch.time); var shift = ((sch.weekday || 0) - (d2.getDay() === 0 ? 6 : d2.getDay() - 1) + 7) % 7; var t2 = d2.getTime() + shift * 864e5; if (t2 <= now) t2 += 7 * 864e5; return new Date(t2).toLocaleString(); }
    if (sch.type === 'interval') { var s = Math.max(60, sch.seconds || 60); return new Date(now + s * 1000).toLocaleTimeString(); }
    if (sch.type === 'once') return sch.at ? sch.at : ('约 ' + (sch.delay_minutes || 0) + ' 分钟后');
    return null;
  };
  function positionPanel(p, anchorBtn) {
    var r = anchorBtn ? anchorBtn.getBoundingClientRect() : null;
    var pw = p.offsetWidth, ph = p.offsetHeight;
    // 锚点无效（未传 / 隐藏按钮 rect 为 0）：回退到屏幕水平居中、垂直偏上，避免落在左上角
    if (!r || (r.width === 0 && r.height === 0 && r.top === 0 && r.left === 0)) {
      p.style.left = Math.max(8, Math.round((window.innerWidth - pw) / 2)) + 'px';
      p.style.top = Math.max(60, Math.round((window.innerHeight - ph) / 3)) + 'px';
      return;
    }
    var left = Math.max(8, Math.min(r.left, window.innerWidth - pw - 8));
    var top = r.top - ph - 8;
    if (top < 8) top = r.bottom + 8;
    p.style.left = left + 'px';
    p.style.top = top + 'px';
  }

  function bindOutsideClose(anchorBtn) {
    setTimeout(function () {
      st.onDoc = function (e) {
        if (st.panel && !st.panel.contains(e.target) && e.target !== anchorBtn) closePanel();
      };
      document.addEventListener('click', st.onDoc);
    }, 0);
  }
  // ---------- 打开角色对话并注入档案摘要 ----------
  function openRoleChat(roleName) {
    if (st.injecting) return;
    st.injecting = true;
    findRole(roleName, function (role) {
      fetchSummary(roleName, function (summary) {
        try {
          if (role && window.App && App.openRoleChat) {
            App.openRoleChat(role, {});
            if (summary) {
              setTimeout(function () {
                var box = document.querySelector('.chat-box.active .chat-input, .chat-input');
                if (box) {
                  box.value = summary;
                  box.dispatchEvent(new Event('input', { bubbles: true }));
                }
              }, 300);
            }
          } else if (window.ZFChatFallback && ZFChatFallback.open) {
            ZFChatFallback.open(roleName, summary);
          }
        } finally {
          setTimeout(function () { st.injecting = false; }, 800);
        }
      });
    });
  }

  function injectBtn(retry) {
    var btn = document.getElementById('butlerDockBtn');
    if (!btn) {
      btn = document.createElement('button');
      btn.id = 'butlerDockBtn';
    }
    var group = document.querySelector('.statusbar');
    var turbo = group && group.querySelector('#turboDockBtn');
    var ver = group && group.querySelector('.statusbar-right');
    if (group) {
      // 【修复】插入到「急速」按钮之后（statusbar-right 版本号之前）。
      // 注意：即使按钮已存在（此前可能被兜底 append 到 body/右下角 fab 组），
      // 也要校验父容器并搬回 statusbar，否则永远留在错误位置。
      var wrongParent = btn.parentElement !== group;
      if (wrongParent) {
        if (turbo && turbo.parentNode === group) group.insertBefore(btn, turbo.nextSibling);
        else if (ver && ver.parentNode === group) group.insertBefore(btn, ver);
        else group.appendChild(btn);
      }
    }
    else {
      if (!retry) setTimeout(function () { injectBtn(true); }, 300);
      else document.body.appendChild(btn);
    }
    btn.className = 'zf-dock-btn';
    btn.title = '管家团：健康师/工作日志师/游戏导师/长期导师/理财专家，长期记忆随聊随记';
    btn.innerHTML = '<span class="tk-label">🤵</span><span class="tk-dot"></span>';
    // 2026-10 改版：管家团入口从左下角状态栏移出，收进右上角「更多」下拉菜单。
    //   按钮仍保留（供其它代码定位/复用），但隐藏不再显示在状态栏。
    btn.style.display = 'none';
    btn.onclick = function (e) { e.stopPropagation(); openPanel(btn); };
  }

  function init() {
    // 预暖：页面加载即后台拉一次团队数据，首次点击秒开（缓存 5 分钟）
    setTimeout(function () {
      fetchTeam(function (team) {
        if (team && team.length) { _teamCache.data = team; _teamCache.ts = Date.now(); }
      });
    }, 500);
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', function () { injectBtn(false); });
    } else {
      injectBtn(false);
    }
  }
  init();

  window.ButlerPanel = { open: openPanel, openRoleChat: openRoleChat, injectBtn: injectBtn };
})();
;
