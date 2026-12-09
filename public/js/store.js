// ========== store.js - 前端存储层（纯 SQLite，无 localStorage JSON） ==========
// v4.0.6 — 添加 projects 支持
// 内存缓存即时可用，SQLite 异步写入，智能防抖按场景控制频率

var Store = {
    data: null,
    dbOnline: false,

    // ===== 初始化：内存数据结构 + 异步从 SQLite 加载 =====
    load: function() {
        // 1. 先建空内存结构（保证页面即时可用）
        this.data = {
            version: 1,
            canvas: { x: 0, y: 0, scale: 1 },
            chatBoxes: [],
            messages: {},
            logs: [],
            projects: []
        };
        // 2. 异步从 SQLite 加载（不阻塞渲染）
        this._checkDB();
        return this.data;
    },

    // 检测后台 + 异步加载已有数据
    _checkDB: function() {
        var self = this;
        if (typeof DB === 'undefined') return;
        // 【修复：重启后对话框迟迟不载入】后台刚重启时可能尚未就绪，
        // 首次探活失败不再直接放弃，改为短间隔重试（最多 30 次 × 2s = 60s），
        // 就绪后立即同步数据恢复对话框
        var attempts = 0;
        var tryCheck = function() {
            DB.checkOnline().then(function(online) {
                self.dbOnline = !!online;
                if (online) {
                    self._syncFromDB();
                } else if (attempts < 30) {
                    attempts++;
                    setTimeout(tryCheck, 2000);
                }
            }).catch(function(e) {
                self.dbOnline = false;
                console.warn('[Store] database availability check failed:', e);
                if (attempts < 30) {
                    attempts++;
                    setTimeout(tryCheck, 2000);
                }
            });
        };
        tryCheck();
    },

    // 从 SQLite 异步加载数据到内存
    _syncFromDB: function() {
        var self = this;

        // 【防重启复活】先补删上次删除失败的节点，等删除全部完成后再读节点列表；
        // 逐条成功才移出队列，删除/核对失败则整队列重新挂起，保证残留活不过一次重启
        this._pendingDeletesDone = (function() {
            var pend = [];
            try { pend = JSON.parse(localStorage.getItem('zf_pending_node_deletes') || '[]'); } catch (e) {}
            if (!Array.isArray(pend) || !pend.length) return Promise.resolve();
            var remaining = pend.slice();
            return Promise.all(pend.map(function(id) {
                return DB.deleteNode(id).then(function() {
                    var i = remaining.indexOf(id);
                    if (i >= 0) remaining.splice(i, 1);
                }).catch(function() {});
            })).then(function() {
                // 【fix3#172】关键区加锁：重写/清空与 chatbox 写侧同键互斥，防双窗覆盖
                var _writeBack = function() {
                    if (remaining.length) {
                        try { localStorage.setItem('zf_pending_node_deletes', JSON.stringify(remaining)); } catch (e) {}
                    } else {
                        try { localStorage.removeItem('zf_pending_node_deletes'); } catch (e) {}
                    }
                };
                var _lockIt = (navigator.locks && navigator.locks.request)
                    ? navigator.locks.request('zf_pending_node_deletes', function() {
                        // 【fix3#172】写回在锁回调内同步完成：锁在回调返回的 promise resolve 后才释放
                        // （此前写在 .then() 锁外 = 锁空转，双窗竞态未真正互斥）
                        _writeBack();
                        return Promise.resolve();
                    })
                    : _writeBack();
                // 二次核对：1.5s 后查残留，仍有则重新挂起（覆盖假阳性/晚就绪场景）
                setTimeout(function() {
                    DB.getNodes().then(function(res) {
                        var ids = (res && res.ok && Array.isArray(res.data)) ? res.data.map(function(n) { return n.id; }) : [];
                        var still = pend.filter(function(id) { return ids.indexOf(id) >= 0; });
                        if (still.length) {
                            // 【fix3#172】重挂同键加锁，防与 chatbox 写侧并发覆盖
                            var _relock = (navigator.locks && navigator.locks.request)
                                ? navigator.locks.request('zf_pending_node_deletes', function() {
                                    try { localStorage.setItem('zf_pending_node_deletes', JSON.stringify(still)); } catch (e) {}
                                    return Promise.resolve();
                                })
                                : (function() {
                                    try { localStorage.setItem('zf_pending_node_deletes', JSON.stringify(still)); } catch (e) {}
                                    return Promise.resolve();
                                })();
                        }
                    }).catch(function() {
                        // 【fix3#172】兜底重挂同键加锁
                        var _flock = (navigator.locks && navigator.locks.request)
                            ? navigator.locks.request('zf_pending_node_deletes', function() {
                                try { localStorage.setItem('zf_pending_node_deletes', JSON.stringify(pend)); } catch (e) {}
                                return Promise.resolve();
                            })
                            : (function() {
                                try { localStorage.setItem('zf_pending_node_deletes', JSON.stringify(pend)); } catch (e) {}
                                return Promise.resolve();
                            })();
                    });
                }, 1500);
            });
        })();

        // 画布视口
        DB.getCanvasView().then(function(res) {
            if (res.ok && res.data) {
                self.data.canvas = { x: res.data.x || 0, y: res.data.y || 0, scale: res.data.scale || 1 };
                // 恢复画布视口 — 通过 canvasSetView 同步更新闭包 view 变量，否则拖拽时会跳到 (0,0)
                if (typeof App !== 'undefined' && App.canvasSetView) {
                    App.canvasSetView(self.data.canvas.x, self.data.canvas.y, self.data.canvas.scale);
                } else {
                    // App 尚未就绪时的 fallback
                    var content = document.getElementById('canvasContent');
                    if (content) {
                        content.style.transform = 'translate(' + self.data.canvas.x + 'px,' + self.data.canvas.y + 'px) scale(' + self.data.canvas.scale + ')';
                        var coord = document.getElementById('canvasCoord');
                        if (coord) coord.textContent = 'x:' + Math.round(self.data.canvas.x) + ' · y:' + Math.round(self.data.canvas.y) + ' · ' + Math.round(self.data.canvas.scale * 100) + '%';
                    }
                }
            }
        }).catch(function(e) { console.warn('[Store] canvas restore failed:', e); });

        // 恢复历史日志，确保完整调试报告跨页面刷新仍然完整
        if (typeof DB !== 'undefined' && DB.getLogs) {
            DB.getLogs(2000).then(function(res) {
                if (res && res.ok && Array.isArray(res.data)) {
                    self.data.logs = res.data.reverse().map(function(log) {
                        return {
                            ts: log.ts,
                            level: log.level || 'info',
                            boxId: log.box_id || '',
                            action: log.action || '',
                            detail: log.detail || ''
                        };
                    });
                }
            }).catch(function(e) { console.warn('[Store] log restore failed:', e); });
        }

        // 加载项目列表
        if (typeof DB !== 'undefined' && DB.getProjects) {
            DB.getProjects().then(function(res) {
                if (res && res.ok && res.data) {
                    self.data.projects = res.data;
                }
            }).catch(function(e) { console.warn('[Store] project restore failed:', e); });
        }

        // 节点（对话框）— 等挂起补删全部完成后再读，避免 DELETE 未落库时读到残留并复活窗口
        (this._pendingDeletesDone || Promise.resolve()).then(function() {
            return DB.getNodes();
        }).then(function(res) {
            var nodes = (res && res.ok && res.data) ? res.data : [];
            /* 【防复活 v3 实装】本地关闭清单过滤：closeChatBox 会把 id 写入 zf3d_closed_chats，
               但 DB 侧 canvas_nodes 可能因防抖 saveChatBox 晚于删除、或删除失败未被挂起而残留。
               此处恢复前按清单过滤，保证总结师等已关闭的对话/子对话重启后不再被打开。 */
            var _closedList = {};
            try { _closedList = JSON.parse(localStorage.getItem('zf3d_closed_chats') || '{}'); } catch (eCL) { _closedList = {}; }
            nodes = nodes.filter(function(node) {
                if (_closedList[node.id]) {
                    console.debug('[Store] skip closed node:', node.id);
                    /* 顺手补删 DB 残留（静默，不阻塞恢复） */
                    try { if (typeof DB !== 'undefined' && DB.deleteNode) DB.deleteNode(node.id).catch(function() {}); } catch (eD) {}
                    return false;
                }
                return true;
            });
            if (nodes.length > 0) {
                nodes.forEach(function(node) {
                    self.data.chatBoxes.push({
                        id: node.id,
                        title: node.title || '',
                        modelId: node.model_id || '',
                        modelIdOverride: node.model_id_override || '',
                        reasoningEffort: node.reasoning_effort || '',
                        engine: node.engine || '',
                        x: node.x, y: node.y,
                        w: node.w, h: node.h,
                        collapsed: !!node.collapsed,
                        z: node.z_index,
                        scrollPos: node.scroll_pos || 0,
                        projectId: node.project_id || null,
                        createdAt: node.created_at,
                        sessionTotalTokens: node.session_total_tokens || 0,
                        sessionTotalApiCalls: node.session_total_api_calls || 0,
                        sessionTotalDuration: node.session_total_duration || 0,
                        sessionTotalPromptTokens: node.session_total_prompt_tokens || 0,
                        sessionTotalCompletionTokens: node.session_total_completion_tokens || 0,
                        sessionTotalCacheHitTokens: node.session_total_cache_hit_tokens || 0,
                        sessionTotalCacheMissTokens: node.session_total_cache_miss_tokens || 0,
                        /* 【子角色身份回挂 2026-11-14】服务端现在持久化并回传 sub_role/role_status，
                           恢复端 app.js L241 依赖 sb.subRole 重建 DOM 身份标志 → 箭头/父子关系 */
                        subRole: node.sub_role || node.subRole || null,
                        roleStatus: node.role_status || node.roleStatus || null
                    });
                });
            }
            // 数据加载完后恢复 UI（等待所有消息加载完成）；空节点也要触发恢复收尾
            self._onDBLoaded();
        }).catch(function() {
            self._onDBLoaded();
        });
    },

    // DB 数据加载完成回调 — 通知 App 恢复界面（修复：等消息全部加载完再恢复 UI）
    _onDBLoaded: function() {
        var self = this;
        var boxIds = this.data.chatBoxes.map(function(b) { return b.id; });

        // 收集每个对话框消息加载的 Promise，确保全部完成后再恢复 UI
        var boxList = this.data.chatBoxes;
        var promises = boxList.map(function(box) {
            var boxId = box.id;
            var createdAt = box.createdAt || 0;
            return DB.getChatHistory(boxId).then(function(res) {
                if (res.ok && res.data) {
                    var msgs = res.data.map(function(m) {
                        return { role: m.role, content: m.content, ts: m.created_at, type: 'text' };
                    });
                    // 【修复】DB chat_messages 表未存 type 字段，整列被抹成 'text'，
                    //   导致重启恢复时答案气泡拿不到 ai-final 类（绿色最终答案样式丢失）。
                    //   反推：每一轮「user 提问」之后，最后一条非 [自验收] 的 assistant 消息
                    //   即该轮最终答案，标为 'final'（实时落库口径一致：task 结束的最终答复标 final）。
                    //   注意：[自验收] 消息实时也是 'final' 且在答案之后入库，恢复时会被并入上一条
                    //   ai-final 气泡内，故这里跳过它，避免把自验收误当答案而漏标真正的答案主体。
                    (function(_markFinal) {
                        var _lastAns = -1;
                        function _isSelfCheck(_s) { return String(_s).indexOf('[\u81EA\u9A8C\u6536]') === 0; }
                        for (var _i = 0; _i < _markFinal.length; _i++) {
                            var _r = _markFinal[_i].role;
                            if (_r === 'assistant') {
                                if (!_isSelfCheck(_markFinal[_i].content)) _lastAns = _i;
                            } else if (_r === 'user') {
                                if (_lastAns >= 0) { _markFinal[_lastAns].type = 'final'; _lastAns = -1; }
                            }
                        }
                        if (_lastAns >= 0) _markFinal[_lastAns].type = 'final'; // 收尾：最后一轮无后继 user
                    })(msgs);
                    // 【修复】过滤同名历史会话残留：对话框 id(cbN) 会循环复用，
                    // 归档表中可能存在旧的同 id 会话消息。只保留本会话的消息
                    //（created_at >= 对话框创建时间；缺时间戳或无 createdAt 时不过滤，保持兼容）
                    if (createdAt > 0) {
                        var filtered = msgs.filter(function(m) {
                            return !m.ts || m.ts >= createdAt;
                        });
                        if (filtered.length) msgs = filtered;
                        // 全被过滤说明该框消息尚未落库/全部为旧残留，保留空即可
                    }
                    self.data.messages[boxId] = msgs;
                }
            }).catch(function(e) {
                console.warn('[Store] chat history restore failed:', boxId, e);
            });
        });

        // 等待所有消息加载完成后，一次性恢复 UI。
        // 【修复：重启后对话框延迟几分钟才载入】历史加载是异步并发的，理论上不该慢，
        // 但任何一条 getChatHistory 挂起（后端忙/慢）都会卡住 Promise.all，
        // 对话框就永远不恢复。这里加 8 秒兜底：到时无论是否全部就绪都先恢复 UI，
        // 未就绪的会话历史到达后由各自 then 写入 self.data.messages，不影响框架恢复。
        var restored = false;
        var doRestore = function() {
            if (restored) return;
            restored = true;
            if (typeof App !== 'undefined') {
                // 先把计数顶到 DB 已恢复的最大编号+1，确保后续新建框不与历史 session 撞号
                if (App.syncChatCounter) App.syncChatCounter();
                if (App.restoreSession) {
                    
                    App.restoreSession();
                }
            }
        };
        Promise.all(promises).then(doRestore);
        setTimeout(doRestore, 8000);
    },

    // ===== 智能防抖写入 SQLite =====
    // 不同操作用不同间隔，避免频繁无意义写入
    // 兼容旧调用：数据已在内存中，SQLite 按操作分别写入，此处无需再做整存
    _saveLocal: function() {},

    _timers: {},
    _debounce: function(key, fn, delay) {
        if (this._timers[key]) clearTimeout(this._timers[key]);
        var self = this;
        this._timers[key] = setTimeout(function() {
            self._timers[key] = null;
            fn.call(self);
        }, delay);
    },

    // 关闭页面前立即刷入所有待写数据
    // 使用 sendBeacon 确保浏览器关闭前请求能发出（fetch 在 beforeunload 中不可靠）
    flush: function() {
        // 清除所有定时器，立即执行
        var self = this;
        Object.keys(this._timers).forEach(function(key) {
            if (self._timers[key]) {
                clearTimeout(self._timers[key]);
                self._timers[key] = null;
            }
        });
        // 【修复：最后一条消息重启后丢失】流式打字动画进行中（未落库）的消息，
        // 在页面关闭前用 sendBeacon 立即补写，避免动画未完成就关页导致消息丢失
        if (this.dbOnline && typeof DB !== 'undefined' && this.data && this.data.chatBoxes && typeof App !== 'undefined' && App.chatBoxes) {
            this.data.chatBoxes.forEach(function(box) {
                var liveChat = App.chatBoxes.find(function(c) { return c.id === box.id; });
                if (liveChat && liveChat._pendingStreamSave && box.id) {
                    var p = liveChat._pendingStreamSave;
                    try {
                        var url = (DB.BASE_URL || '') + DB.API_PREFIX + '/chat/' + encodeURIComponent(box.id);
                        var payload = JSON.stringify({ role: p.role, content: p.content, modelId: p.modelId || '', parentId: null });
                        var sent = false;
                        if (navigator.sendBeacon) {
                            try {
                                var blob = new Blob([payload], { type: 'application/json' });
                                sent = navigator.sendBeacon(url, blob);
                            } catch (e) {}
                        }
                        if (!sent) {
                            DB.addChatMessage(box.id, p.role, p.content, p.modelId, null).catch(function() {});
                        }
                        liveChat._pendingStreamSave = null;
                    } catch (e) {}
                }
            });
        }
        // 立即刷入所有数据（防抖被清除的待写数据不会丢失）
        if (this.dbOnline) {
            DB.saveCanvasView(this.data.canvas.x, this.data.canvas.y, this.data.canvas.scale).catch(function() {});
            // 刷入所有对话框最新状态（含 modelId / modelIdOverride / reasoningEffort，防止关闭页面时丢失）
            if (this.data && this.data.chatBoxes) {
                this.data.chatBoxes.forEach(function(box) {
                    // 优先用 sendBeacon（beforeunload 中更可靠），降级到 fetch
                    var url = (DB.BASE_URL || '') + DB.API_PREFIX + '/nodes';
                    var payload = JSON.stringify(box);
                    var sent = false;
                    if (navigator.sendBeacon) {
                        try {
                            var blob = new Blob([payload], { type: 'application/json' });
                            sent = navigator.sendBeacon(url, blob);
                        } catch (e) {}
                    }
                    if (!sent) {
                        DB.saveNode(box).catch(function(e) {
                            console.warn('[Store] node flush failed:', box.id, e);
                        });
                    }
                });
            }
        }
    },

    // ===== 画布状态（800ms 防抖，拖拽/缩放结束时才写） =====
    saveCanvas: function(x, y, scale) {
        if (!this.data) this.load();
        this.data.canvas = { x: x, y: y, scale: scale };
        if (this.dbOnline && typeof DB !== 'undefined') {
            this._debounce('canvas', function() {
                DB.saveCanvasView(x, y, scale).catch(function() {});
            }, 800);
        }
    },

    getCanvas: function() {
        if (!this.data) this.load();
        return this.data.canvas;
    },

    // ===== 对话框 =====
    // 拖拽/缩放结束 → 500ms 防抖写 SQLite
    // flushNow=true 时立即写入（用于模型/模型ID/思考强度等关键设置变更）
    saveChatBox: function(chat, flushNow = false) {
        // 【防重启复活】已关闭的对话拒绝再落库：关闭时在途异步回调（token 统计/批量运行/
        // 项目记忆钩子等）随后调用 saveChatBox 会把刚删的 DB 记录复活，重启后被 restoreSession 恢复。
        // 恢复路径 restoreLastClosed 使用 _closedStack 独立快照对象（无 _closed 标志），不受此守卫影响。
        if (chat && chat._closed) {
            // 已关闭对话拒绝落库属正常守卫（关闭后在途异步回调触发），不刷屏，仅首次提示
            if (!this.__closedSaveWarned) {
                this.__closedSaveWarned = true;
                console.info('[Store] saveChatBox 已拦截已关闭对话的落库（后续同类拦截不再提示）:', chat.id);
            }
            return;
        }
        if (!this.data) this.load();
        var el = chat.el;
        // el 缺失时（如删除项目解绑节点），从已存记录回填字段，避免读取 null 报错
        var prev = null;
        if (!el) {
            for (var i = 0; i < this.data.chatBoxes.length; i++) {
                if (this.data.chatBoxes[i].id === chat.id) { prev = this.data.chatBoxes[i]; break; }
            }
        }
        /* 【专注模式坐标守卫】对话被 host 进专注舞台时 inline left/top=舞台基准(0,0)、
           offsetWidth/Height=舞台全屏尺寸；此时任何落库（发消息/状态机/显示模式等）
           都会把舞台几何当画布坐标写进 DB。退出专注时 unhost 按快照还原视觉位置，
           但 DB 脏坐标已落盘——重启后父窗按 (0,0)+全屏尺寸恢复，父子偏移守恒
           (relative-restore) 再按脏父位把子窗拉到 (0,0)+旧偏移 → 父子对话集体偏离。
           host 态一律改用逻辑坐标 chat.x/y（host 期间不被拖拽/跟随写脏，见
           chatbox-03 拖拽守卫与 group-follow 专注门禁），无值时沿用 DB 旧记录。 */
        var _zfHosted = !!(el && el.classList && el.classList.contains('zf-hosted'));
        var _svX = el ? (parseInt(el.style.left) || 0) : (chat.x != null ? chat.x : (prev ? prev.x : 0) || 0);
        var _svY = el ? (parseInt(el.style.top) || 0) : (chat.y != null ? chat.y : (prev ? prev.y : 0) || 0);
        var _svW = el ? (el.offsetWidth || 360) : (chat.w != null ? chat.w : (prev ? prev.w : 0) || 360);
        var _svH = el ? (el.offsetHeight || 480) : (chat.h != null ? chat.h : (prev ? prev.h : 0) || 480);
        var _svZ = el ? (parseInt(el.style.zIndex) || 50) : (chat.z != null ? chat.z : (prev ? prev.z : 0) || 50);
        if (_zfHosted) {
            /* 【策划案 20261123·三种模式积累性修复 #1】旧记录兜底要在这里才查得到：上面的 prev 只在 el 缺失时赋值，
               而 host 态 el 一定存在 → chat.x/y/w/h 为空（从未拖动过的对话就是空的）时会落库成 {0,0,360,480}，
               把真实画布位置和尺寸冲掉（实测 {300,250,420,691} → {0,0,360,480}）。只在 host 分支放开查找，
               非 host 态的落库语义不变。 */
            if (!prev) {
                for (var _pi = 0; _pi < this.data.chatBoxes.length; _pi++) {
                    if (this.data.chatBoxes[_pi] && this.data.chatBoxes[_pi].id === chat.id) { prev = this.data.chatBoxes[_pi]; break; }
                }
            }
            _svX = (chat.x != null ? chat.x : (prev ? prev.x : 0) || 0);
            _svY = (chat.y != null ? chat.y : (prev ? prev.y : 0) || 0);
            _svW = (chat.w != null ? chat.w : (prev ? prev.w : 0) || 360);
            _svH = (chat.h != null ? chat.h : (prev ? prev.h : 0) || 480);
            _svZ = (chat.z != null ? chat.z : (prev ? prev.z : 50) || 50);
        }
        var entry = {
            id: chat.id,
            title: el ? (el.querySelector('.title') ? el.querySelector('.title').textContent : '') : (chat.title || (prev ? prev.title : '') || ''),
            modelId: chat.modelId || (prev ? prev.modelId : '') || '',
            x: _svX,
            y: _svY,
            w: _svW,
            h: _svH,
            collapsed: el ? el.classList.contains('collapsed') : (chat.collapsed != null ? chat.collapsed : (prev ? prev.collapsed : false)),
            // P2 三档显示模式：'full'（完整）/ 'minimal'（极简：标题+最近一轮问答）/ 'title'（标题档）
            displayMode: (el ? (el.dataset.display || 'full') : (chat.displayMode || (prev ? prev.displayMode : '') || 'full')),
            z: _svZ,
            scrollPos: (function() {
                if (el) {
                    var body = el.querySelector('.chatbox-body');
                    /* 【CV 强制布局守卫 2026-11】窗口被 content-visibility:hidden 跳过渲染（屏外剔除/i整理关闭态）时不读 scrollTop：
                       对隐藏子树的按节点读取会强排它，并刷 Chrome "Rendering was performed in a subtree hidden by
                       content-visibility." → 沿用库内旧值（勿落 0，否则隐藏窗的滚动位置重启后回到顶部） */
                    if (body && !(window.zfRenderHidden && window.zfRenderHidden(body))) return body.scrollTop;
                    if (body) {
                        var _saved = Store.data.chatBoxes;
                        for (var _si = 0; _si < _saved.length; _si++) {
                            if (_saved[_si] && _saved[_si].id === chat.id) return _saved[_si].scrollPos || 0;
                        }
                    }
                }
                return (chat.scrollPos != null ? chat.scrollPos : (prev ? prev.scrollPos : 0) || 0);
            })(),
            projectId: chat.projectId || null,
            toolCategory: (typeof Tools !== 'undefined' && Tools.chatCategories && Tools.chatCategories[chat.id]) || chat.toolCategory || null,
            modelIdOverride: chat._modelIdOverride || (prev ? (prev.modelIdOverride || '') : '') || '',
            reasoningEffort: chat._reasoningEffort || (prev ? (prev.reasoningEffort || '') : '') || '',
            engine: chat._engine || (prev ? (prev.engine || '') : '') || '',
            // 【自审门禁用户阀】selfGate:off/on 状态跨刷新保留（策划案 P0-3，防刷新即失效的假关）
            sgUserOff: !!chat._sgUserOff || !!(prev && prev.sgUserOff),
                        // 【v7.2.2 协作身份落库】对话窗身份（_collabTeam/_collabCodename 原本只挂内存，
            // 刷新即丢 → 重启后对话窗还在但值守断线（用户痛点「重启后无法马上继续」），现随对话落库，恢复会话时回挂。
            collabIdentity: (function () {
              try {
                if (chat._collabTeam || (prev && prev.collabIdentity && prev.collabIdentity.team)) {
                  var _t = chat._collabTeam || (prev && prev.collabIdentity && prev.collabIdentity.team) || '',
                      _c = chat._collabCodename || (prev && prev.collabIdentity && prev.collabIdentity.codename) || '';
                  if (_t || _c) return { team: _t, codename: _c };
                }
                return null;
              } catch (e) { return null; }
            })(),
            // 【v7.2 协作待命阀】standby:off/on 状态跨刷新保留（false=退出值守做完即停，缺省 true=协作窗默认值守）
            collabStandby: chat._collabStandby === false ? false : !!(prev && prev.collabStandby !== false),
            createdAt: chat.createdAt || (prev ? prev.createdAt : undefined) || Date.now(),
            // ===== 会话级累计统计持久化（整个对话历史累计，跨刷新保留） =====
            sessionTotalTokens: Number(chat._sessionTotalTokens) || (prev ? (prev.sessionTotalTokens || 0) : 0),
            sessionTotalApiCalls: Number(chat._sessionTotalApiCalls) || (prev ? (prev.sessionTotalApiCalls || 0) : 0),
            sessionTotalDuration: Number(chat._sessionTotalDuration) || (prev ? (prev.sessionTotalDuration || 0) : 0),
            sessionTotalPromptTokens: Number(chat._sessionTotalPromptTokens) || (prev ? (prev.sessionTotalPromptTokens || 0) : 0),
            sessionTotalCompletionTokens: Number(chat._sessionTotalCompletionTokens) || (prev ? (prev.sessionTotalCompletionTokens || 0) : 0),
            sessionTotalCacheHitTokens: Number(chat._sessionTotalCacheHitTokens) || (prev ? (prev.sessionTotalCacheHitTokens || 0) : 0),
            sessionTotalCacheMissTokens: Number(chat._sessionTotalCacheMissTokens) || (prev ? (prev.sessionTotalCacheMissTokens || 0) : 0),
            // 【重启记忆增强】各轮工具结果摘要（跨轮次累积，重启后随 chat 恢复）
            roundToolBriefs: (function(){ try { return JSON.parse(JSON.stringify(chat._roundToolBriefs || (prev && prev.roundToolBriefs) || [])); } catch(e) { return (prev && prev.roundToolBriefs) || []; } })(),
            // 【风筝测速】真实往返间隔数据（刷新/重启后仍可追溯，不再变回「暂无数据」）
            lastGapMs: Number(chat._lastGapMs) || (prev ? (prev.lastGapMs || 0) : 0),
            lastApiAt: Number(chat._lastApiAt) || (prev ? (prev.lastApiAt || 0) : 0),
            gapLog: (function(){ try { return JSON.parse(JSON.stringify(chat._gapLog || (prev && prev.gapLog) || [])); } catch(e) { return (prev && prev.gapLog) || []; } })(),
            // 【整理面板·角色状态】roleStatus{role,round,state} 随对话持久化（刷新/重启不丢）
            roleStatus: (function(){ try { return chat.roleStatus ? JSON.parse(JSON.stringify(chat.roleStatus)) : (prev && prev.roleStatus) || null; } catch(e) { return (prev && prev.roleStatus) || null; } })(),
            /* 【子角色身份持久化】策划/审核/施工/总结/自定义的身份标志原本只挂 DOM 内存属性，
               重启后 DOM 重建即丢 → 箭头恢复时认不出角色、状态文案回退。现随对话落库，
               恢复会话时由 restoreSession 回挂，任何角色重启后都不丢。 */
            subRole: (function() {
                if (el) {
                    if (el._isCustomChat) return { role: 'custom', srcId: el._customSrcId };
                    if (el._isThinkerChat) return { role: 'thinker', srcId: el._thinkerSrcId };
                    if (el._isQcChat) return { role: 'qc', srcId: el._qcSrcId };
                    if (el._isSummarizerChat) return { role: 'summarizer', srcId: el._summarizerSrcId };
                    if (el._isPolisherChat) return { role: 'polisher', srcId: el._polisherSrcId };
                    if (el._isSecurityChat) return { role: 'security', srcId: el._securitySrcId };
                    if (el._isObjectorChat) return { role: 'objector', srcId: el._customSrcId };
                    if (el._raceSrcId) return { role: 'race', srcId: el._raceSrcId };
                    return null;
                }
                return (prev && prev.subRole) || null;
            })()
        };
        // 更新内存
        var found = false;
        for (var i = 0; i < this.data.chatBoxes.length; i++) {
            if (this.data.chatBoxes[i].id === chat.id) {
                // 保留已有的 projectId
                if (!entry.projectId && this.data.chatBoxes[i].projectId) {
                    entry.projectId = this.data.chatBoxes[i].projectId;
                }
                this.data.chatBoxes[i] = entry;
                found = true;
                break;
            }
        }
        if (!found) this.data.chatBoxes.push(entry);

        // SQLite — 按节点 ID 防抖，同框连续拖拽只写最后一次
        // flushNow=true 时立即写入，确保模型设置不因关闭页面而丢失
        if (this.dbOnline && typeof DB !== 'undefined') {
            var boxKey = 'box_' + chat.id;
            if (flushNow) {
                if (this._timers[boxKey]) { clearTimeout(this._timers[boxKey]); this._timers[boxKey] = null; }
                DB.saveNode(entry).catch(function() {});
            } else {
                this._debounce(boxKey, function() {
                    DB.saveNode(entry).catch(function() {});
                }, 500);
            }
        }
    },

    removeChatBox: function(boxId) {
        if (!this.data) this.load();
        this.data.chatBoxes = this.data.chatBoxes.filter(function(b) { return b.id !== boxId; });
        delete this.data.messages[boxId];
        // 取消该框的防抖定时器
        if (this._timers['box_' + boxId]) {
            clearTimeout(this._timers['box_' + boxId]);
            this._timers['box_' + boxId] = null;
        }
        if (this.dbOnline && typeof DB !== 'undefined') {
            DB.deleteNode(boxId).catch(function() {});
            DB.clearChatHistory(boxId).catch(function() {});
        }
    },

    getChatBoxes: function() {
        if (!this.data) this.load();
        return this.data.chatBoxes;
    },

    // ===== 消息（立即写，不防抖 — 用户消息必须可靠持久化） =====
    _lastUserMsgIds: {},
    addMessage: function(boxId, role, content, type, modelId, parentId) {
        if (!this.data) this.load();
        if (!this.data.messages[boxId]) this.data.messages[boxId] = [];
        this.data.messages[boxId].push({
            role: role,
            content: content,
            ts: Date.now(),
            type: type || 'text'
        });
        // 内存防泄漏裁剪：超 1500 条裁到最近 1200 条（同 addLog 2000→1000 先例，2026-11-03）
        if (this.data.messages[boxId].length > 1500) {
            this.data.messages[boxId] = this.data.messages[boxId].slice(-1200);
        }
        // SQLite 立即写
        if (this.dbOnline && typeof DB !== 'undefined') {
            var self = this;
            return DB.addChatMessage(boxId, role, content, modelId, parentId).then(function(res) {
                if (role === 'user' && res && res.id) {
                    self._lastUserMsgIds[boxId] = res.id;
                }
            }).catch(function() {});
        }
        return Promise.resolve();
    },

    clearMessages: function(boxId) {
        if (!this.data) this.load();
        this.data.messages[boxId] = [];
        // 清空 parent_id 追踪
        if (this._lastUserMsgIds) delete this._lastUserMsgIds[boxId];
        if (this.dbOnline && typeof DB !== 'undefined') {
            DB.clearChatHistory(boxId).catch(function() {});
        }
    },

    getMessages: function(boxId) {
        if (!this.data) this.load();
        return this.data.messages[boxId] || [];
    },

    // ===== 日志（1s 防抖批处理） =====
    _logBuffer: [],

    addLog: function(level, boxId, action, detail) {
        if (!this.data) this.load();
        this.data.logs.push({
            ts: Date.now(),
            level: level,
            boxId: boxId || '',
            action: action,
            detail: detail || ''
        });
        if (this.data.logs.length > 2000) {
            this.data.logs = this.data.logs.slice(-1000);
        }
        // SQLite — 1s 批处理：一次请求发送整批日志（后端支持 logs 数组）
        if (this.dbOnline && typeof DB !== 'undefined') {
            this._logBuffer.push({ level: level, boxId: boxId, action: action, detail: detail });
            this._debounce('logs', function() {
                var batch = this._logBuffer;
                this._logBuffer = [];
                if (typeof DB.addLogs === 'function') {
                    DB.addLogs(batch).catch(function() {});
                } else {
                    batch.forEach(function(log) {
                        DB.addLog(log.level, log.boxId, log.action, log.detail).catch(function() {});
                    });
                }
            }, 1000);
        }
    },

    getLogs: function() {
        if (!this.data) this.load();
        return this.data.logs;
    },

    clearLogs: function() {
        if (!this.data) this.load();
        this.data.logs = [];
        this._logBuffer = [];
        if (this.dbOnline && typeof DB !== 'undefined') {
            // 用 DELETE 请求清空 DB 日志
            DB._request('DELETE', '/logs').catch(function() {});
        }
    },

    // ===== 模型配置 =====
    saveModelKey: function(modelId, key) {
        if (this.dbOnline && typeof DB !== 'undefined') {
            DB.kvSet('model_key_' + modelId, key).catch(function() {});
        }
        // 同步到后端 /api/models/config（双源拆分：公开区+private/api_keys.json）
        // 后端 save_models_config 要求 list 包含完整公开字段（displayName/endpoint/modelId 等）
        // 否则 split 出来的 api_keys.json 字段是空。传整份 list 更稳。
        try {
            // 先取服务端最新完整列表，只改当前模型的 key 后整体回写。
            // 旧逻辑用 Store 本地旧副本、且只 POST 单条，会触发后端整体覆盖，
            // 把其它模型及其 visible 状态冲掉 —— 这就是"隐藏后点一下又变回去"的根因。
            // 【修复】name 此前未定义（原 ReferenceError 使整个同步链路静默失败）：以 modelId 兜底命名
            var name = modelId;
            fetch('/api/models/config').then(function(res){ return res.json(); }).then(function(cfgData){
                var srvList = (cfgData && cfgData.ok && cfgData.config && Array.isArray(cfgData.config.list)) ? cfgData.config.list : null;
                var baseList;
                if (srvList && srvList.length) {
                    baseList = srvList;
                } else {
                    baseList = [{ modelId: modelId, name: name }];
                }
                var hit = null;
                for (var i = 0; i < baseList.length; i++) {
                    var mm = baseList[i];
                    if (!mm) continue;
                    if (mm.id === modelId || mm.name === name || mm.modelId === modelId) { hit = mm; break; }
                }
                if (!hit) { hit = { modelId: modelId, name: name }; baseList.push(hit); }
                hit.key = (typeof key === 'string') ? key : '';
                hit.name = hit.name || name;
                return fetch('/api/models/config', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ list: baseList })
                });
            }).then(function(r) {
                if (!r || !r.ok) console.warn('[Store] sync api_keys.json failed');
                else console.debug('[Store] sync api_keys.json ok:', name);
            }).catch(function(e) {
                console.warn('[Store] sync api_keys.json failed:', e);
            });
        } catch (e) {
            console.warn('[Store] saveModelKey sync error:', e);
        }
    },

    clearModelKey: function(modelId) {
        if (this.dbOnline && typeof DB !== 'undefined') {
            DB.kvDelete('model_key_' + modelId).catch(function() {});
        }
        // 同步清空服务端 /api/models/config（private/api_keys.json）中的 key，
        // 否则 Models.save() 后服务端残留旧 key 会被回填，出现“清空后提交又回来”的问题
        try {
            fetch('/api/models/config').then(function(res){ return res.json(); }).then(function(cfgData){
                var srvList = (cfgData && cfgData.ok && cfgData.config && Array.isArray(cfgData.config.list)) ? cfgData.config.list : null;
                if (!srvList || !srvList.length) return;
                var changed = false;
                for (var i = 0; i < srvList.length; i++) {
                    var mm = srvList[i];
                    if (!mm) continue;
                    if (mm.id === modelId || mm.modelId === modelId) {
                        if (mm.key) { mm.key = ''; changed = true; }
                    }
                }
                if (!changed) return;
                return fetch('/api/models/config', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ list: srvList })
                });
            }).then(function(r) {
                if (r && !r.ok) console.warn('[Store] clearModelKey sync api_keys.json failed');
            }).catch(function(e) {
                console.warn('[Store] clearModelKey sync error:', e);
            });
        } catch (e) {
            console.warn('[Store] clearModelKey sync error:', e);
        }
    },

    // ===== 清空全部 =====
    clearAll: function() {
        this.data = {
            version: 1,
            canvas: { x: 0, y: 0, scale: 1 },
            chatBoxes: [],
            messages: {},
            logs: [],
            projects: []
        };
    }
};
