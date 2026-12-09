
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
