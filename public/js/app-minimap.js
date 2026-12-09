// ========== app-minimap.js - 小地图（状态着色版 + 悬停预览最后两次对话） ==========
Object.assign(App, {
        // ===== 小地图（右下角导航预览） =====
        setupMinimap: function() {
            var self = this;
            var minimap = document.getElementById('minimap');
            var canvas = document.getElementById('minimapCanvas');
            var fitBtn = document.getElementById('minimapFit');
            if (!minimap || !canvas) return;

            // =====【缩小整理模式入口】标题栏按钮 + 双击小地图 =====
            //   【恢复旧版 2026-11-19 用户拍板】改回【真对话框缩小版】总览（canvasOverviewToggle：
            //   摄像机缩放真实 DOM 对话框铺满全屏 + 派出团队浮条），MinimapOrganize 卡片版降级为兜底。
            function _enterZoomOrganize() {
                if (window.App && typeof window.App.canvasOverviewToggle === 'function') {
                    window.App.canvasOverviewToggle();
                }
                /* 【永久废弃 2026-11-19 用户令】MinimapOrganize 渐变卡片版已永久下线，禁止兜底调用 */
            }
            var organizeBtn = document.getElementById('minimapOrganize');
            if (organizeBtn) {
                organizeBtn.addEventListener('click', function(e) {
                    e.stopPropagation();
                    _enterZoomOrganize();
                });
            }
            minimap.addEventListener('dblclick', function(e) {
                if (document.body.classList.contains('qc-open')) return; // 快速创建面板期间禁止交互（兜底）
                if (e.target.closest('.minimap-header') || e.target === canvas) {
                    _enterZoomOrganize();
                }
            });

            var ctx = canvas.getContext('2d');
            var dpr = window.devicePixelRatio || 1;

            // ===== 创建悬停预览 tooltip（挂到 body 避免 minimap overflow:hidden 裁剪） =====
            var tooltip = document.createElement('div');
            tooltip.className = 'minimap-tooltip';
            tooltip.style.display = 'none';
            document.body.appendChild(tooltip);

            // =====【小地图可拖拽 + 位置记忆】按住标题栏拖动，位置存 localStorage =====
            (function initMinimapDrag() {
                var header = minimap.querySelector('.minimap-header');
                if (!header) return;
                var POS_KEY = 'zf_minimap_pos';

                // 恢复上次位置
                try {
                    var saved = JSON.parse(localStorage.getItem(POS_KEY) || 'null');
                    if (saved && typeof saved.left === 'number' && typeof saved.top === 'number'
                        && isFinite(saved.left) && isFinite(saved.top)) {
                        // 边界校验（按父容器尺寸）：换分辨率/拖出可视区时，把小地图夹回父容器内，避免"消失"
                        var _parent = minimap.offsetParent || document.body;
                        var _pw = _parent.clientWidth || window.innerWidth;
                        var _ph = _parent.clientHeight || window.innerHeight;
                        var _mw = minimap.offsetWidth || 180, _mh = minimap.offsetHeight || 130;
                        // 记录的坐标明显超出父容器尺寸（例如按窗口坐标存过），视为脏数据直接丢弃走默认位置
                        // 顺带清掉历史脏数据（如 left:1079/top:393 这类屏幕坐标），让面板回到默认右下角
                        if (saved.left > _pw || saved.top > _ph || saved.left < -_mw || saved.top < -_mh) {
                            try { localStorage.removeItem(POS_KEY); } catch (e2) {}
                        } else if (_parent !== document.body && document.body.contains(_parent)
                                   && (saved.left + _mw > _pw - 2 || saved.top + _mh > _ph - 2)) {
                            // 坐标贴边/超出当前父容器可视范围（换分辨率、面板收起后），直接复位默认位置
                            try { localStorage.removeItem(POS_KEY); } catch (e2b) {}
                        } else {
                            var _cl = Math.max(0, Math.min(saved.left, _pw - _mw));
                            var _ct = Math.max(0, Math.min(saved.top, _ph - _mh));
                            minimap.style.left = _cl + 'px';
                            minimap.style.top = _ct + 'px';
                            minimap.style.right = 'auto';
                            minimap.style.bottom = 'auto';
                        }
                    }
                } catch (err) {}

                function clamp(x, min, max) { return Math.max(min, Math.min(max, x)); }

                header.addEventListener('mousedown', function(e) {
                    // 标题栏上的居中按钮不触发拖拽
                    if (e.target.closest && e.target.closest('.minimap-btn')) return;
                    // Tab 快速创建面板打开期间（minimap 被搬移到 body + fixed 定位），禁止拖拽，避免污染 zf_minimap_pos
                    if (document.body.classList.contains('qc-open')) return;
                    e.preventDefault();
                    var rect = minimap.getBoundingClientRect();
                    var offX = e.clientX - rect.left;
                    var offY = e.clientY - rect.top;
                    minimap.style.left = rect.left + 'px';
                    minimap.style.top = rect.top + 'px';
                    minimap.style.right = 'auto';
                    minimap.style.bottom = 'auto';
                    minimap.classList.add('dragging');

                    function onMove(ev) {
                        var w = minimap.offsetWidth, h = minimap.offsetHeight;
                        var nl = clamp(ev.clientX - offX, 0, window.innerWidth - w);
                        var nt = clamp(ev.clientY - offY, 0, window.innerHeight - h);
                        minimap.style.left = nl + 'px';
                        minimap.style.top = nt + 'px';
                    }
                    function onUp() {
                        minimap.classList.remove('dragging');
                        document.removeEventListener('mousemove', onMove);
                        document.removeEventListener('mouseup', onUp);
                        try {
                            localStorage.setItem(POS_KEY, JSON.stringify({
                                left: parseFloat(minimap.style.left),
                                top: parseFloat(minimap.style.top)
                            }));
                        } catch (err) {}
                    }
                    document.addEventListener('mousemove', onMove);
                    document.addEventListener('mouseup', onUp);
                });

                // =====【右键拖拽】按住右键拖动缩略图整体（画布区/标题栏均可），位置存 localStorage =====
                minimap.addEventListener('mousedown', function(e) {
                    if (e.button !== 2) return; // 只处理右键
                    if (e.target.closest && e.target.closest('.minimap-btn')) return;
                    if (document.body.classList.contains('qc-open')) return;
                    e.preventDefault();
                    e.stopPropagation();
                    var rect = minimap.getBoundingClientRect();
                    var offX = e.clientX - rect.left;
                    var offY = e.clientY - rect.top;
                    minimap.style.left = rect.left + 'px';
                    minimap.style.top = rect.top + 'px';
                    minimap.style.right = 'auto';
                    minimap.style.bottom = 'auto';
                    minimap.classList.add('dragging');

                    function rMove(ev) {
                        ev.preventDefault();
                        var w = minimap.offsetWidth, h = minimap.offsetHeight;
                        minimap.style.left = clamp(ev.clientX - offX, 0, window.innerWidth - w) + 'px';
                        minimap.style.top = clamp(ev.clientY - offY, 0, window.innerHeight - h) + 'px';
                    }
                    function rUp() {
                        minimap.classList.remove('dragging');
                        document.removeEventListener('mousemove', rMove);
                        document.removeEventListener('mouseup', rUp);
                        try {
                            localStorage.setItem(POS_KEY, JSON.stringify({
                                left: parseFloat(minimap.style.left),
                                top: parseFloat(minimap.style.top)
                            }));
                        } catch (err) {}
                    }
                    document.addEventListener('mousemove', rMove);
                    document.addEventListener('mouseup', rUp);
                });
                // 右键拖拽期间/结束后屏蔽缩略图上的右键菜单
                minimap.addEventListener('contextmenu', function(e) {
                    if (e.target.closest && e.target.closest('.minimap-btn')) return;
                    e.preventDefault();
                });
            })();

        self.minimapToggleOrganize = function() {
            // 缩小整理模式（总览）优先，旧面板兜底
            if (window.App && typeof window.App.canvasOverviewToggle === 'function') {
                window.App.canvasOverviewToggle();
            }
            // 【2026-11 旧整理面板彻底废弃】兜底已拆除
        };

            // 存储方块在 canvas 上的位置，供悬停检测
            var boxRects = [];
            var hoveredBox = null;

            // 【工具计数徽标】动画状态：上次计数 / 弹出动画时间戳
            var _lastTcMap = {};
            var _tcAnimMap = {};
            var _tcAnimRaf = null;
            // 【装水动画】波浪/气泡需要持续重绘，水位活动期每秒续约一次，闲置自动停
            var _waterRafUntil = 0;
            var _waterRaf = null;
            // 【水晃物理】每个方块独立晃动状态（存在 b._slosh 上），视口平移计时全局一份
            var _viewLastX = null, _viewLastT = 0;
            // ===== 晃水驱动状态（重写）：外部（拖拽/飞行动画）注入平移速度，弹簧+阻尼物理 =====
            var _sloshDrive = 0, _sloshDriveT = 0;
            var _dvxOverride = null; // 【拖拽注水晃】外部注入的水平速度覆盖(px/s)
            var _sloshMap = (typeof WeakMap !== 'undefined') ? new WeakMap() : null;
            function _slOf(b) {
                //〈2026修复〉按元素持久化晃动状态：drawMinimap 每帧重建 boxes，
                // 原先挂在 b 上的 _slosh 每帧清零，拖拽/平移时晃动无法积累
                if (_sloshMap && b && b.el) {
                    var _s = _sloshMap.get(b.el);
                    if (!_s) { _s = { off: 0, v: 0 }; _sloshMap.set(b.el, _s); } /* 【策划案 20261123 #22】_allSlosh 只写不读、每个画过的元素留一条，已删 */
                    return _s;
                }
                return b._slosh || (b._slosh = { off: 0, v: 0 });
            }
            function _startWaterAnimLoop(selfRef) {
                /* 【极速模式】关闭水面动画 */
                if (window.isTurboMode && window.isTurboMode()) return;
                if (_waterRaf) return;
                var _lastWaterTick = 0; // throttle ~30fps（原45ms有顿挫感，33ms更顺滑，开销仍远低于满帧）
                function _tick() {
                    var _wt = Date.now();
                    if (_wt - _lastWaterTick < 33) { _waterRaf = requestAnimationFrame(_tick); return; }
                    /* 【FPS 自动降级】全局帧率过低时停掉装水动画，恢复后由水位活动自然重启 */
                    if (window.FpsGuard && !window.FpsGuard.allow('minimap')) { _waterRaf = null; return; }
                    _lastWaterTick = _wt;
                    if (Date.now() > _waterRafUntil) { _waterRaf = null; _waterRafUntil = 0; selfRef.updateMinimap(); return; }
                    selfRef.updateMinimap();
                    selfRef.updateMinimap();
                    _waterRaf = requestAnimationFrame(_tick);
                }
                _waterRaf = requestAnimationFrame(_tick);
            }
            // 动画期间用 rAF 持续重绘小地图（结束后自动停）
            function _startTcAnimLoop(selfRef) {
                /* 【极速模式】关闭计数脉冲动画循环 */
                if (window.isTurboMode && window.isTurboMode()) return;
                if (_tcAnimRaf) return;
                /* 【FPS 自动降级】全局帧率过低时跳过计数脉冲动画 */
                if (window.FpsGuard && !window.FpsGuard.allow('minimap')) { selfRef.updateMinimap(); return; }
                var _start = Date.now();
                function _tick() {
                    _tcAnimRaf = null;
                    if (Date.now() - _start > 750) { selfRef.updateMinimap(); return; }
                    selfRef.updateMinimap();
                    selfRef.updateMinimap();
                    _tcAnimRaf = requestAnimationFrame(_tick);
                }
                _tcAnimRaf = requestAnimationFrame(_tick);
            }

            function resizeCanvas() {
                var w = canvas.clientWidth;
                var h = canvas.clientHeight;
                canvas.width = w * dpr;
                canvas.height = h * dpr;
                ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
            }
            resizeCanvas();

            window.addEventListener('resize', function() {
                resizeCanvas();
                self.updateMinimap();
            });

            // 整理工具按钮（右下角导航标题栏右侧小按钮）：进入缩小整理模式（摄像机缩放总览）。
            //   原始整理浮窗（MinimapOrganize）已废弃，统一走 canvasOverviewToggle，与左下角整理按钮一致。
            if (fitBtn) {
                fitBtn.addEventListener('click', function(e) {
                    e.stopPropagation();
                    _enterZoomOrganize();
                });
            }

            // 拖拽导航
            var dragging = false;
            function navigateTo(e, animate) {
                var rect = canvas.getBoundingClientRect();
                var mx = e.clientX - rect.left;
                var my = e.clientY - rect.top;
                var bounds = self._minimapBounds;
                if (!bounds) return;
                var cw = canvas.clientWidth;
                var ch = canvas.clientHeight;
                /* 【修复 y 轴偏移数倍】与 updateMinimap 绘制端同源反算：
                   绘制端是等比缩放 s=min(scaleX,scaleY)+letterbox 居中偏移，
                   反算必须走 w2m 的逆（(mx-offsetX)/s+minX），不能按轴各自比例线性映射，
                   否则宽高比不一致时 y 轴误差被放大数倍 */
                var worldW = Math.max(1, bounds.maxX - bounds.minX);
                var worldH = Math.max(1, bounds.maxY - bounds.minY);
                var s = Math.min(cw / worldW, ch / worldH);
                var offsetX = (cw - worldW * s) / 2;
                var offsetY = (ch - worldH * s) / 2;
                var wx = bounds.minX + (mx - offsetX) / s;
                var wy = bounds.minY + (my - offsetY) / s;
                var view = self.canvasGetView();
                var area = document.getElementById('canvasArea');
                var vw = area.clientWidth, vh = area.clientHeight;
                /* 【策划案 20261123 #18】按当前缩放算目标点：总览态下摄像机不是 100%，旧写法按 1 算会点偏；
                   且 canvasSetView 的即时分支会把缩放强制拉回 100%（总览态却不退出，卡片内容仍是隐藏的）。
                   缩放 ≠ 1 时一律走动画分支（保持缩放只平移）。非总览态恒为 1，行为不变。 */
                var _k = (view && view.scale) || 1;
                var tx = vw / 2 - wx * _k;
                var ty = vh / 2 - wy * _k;
                self.canvasSetView(tx, ty, _k, _k !== 1 ? true : !!animate);
            }

            canvas.addEventListener('mousedown', function(e) {
                // 【中键劫持】button===1：交给下方 IIFE 处理（命中节点→拖拽，空白→取消选择）
                if (e.button === 1) {
                    return; // 不 preventDefault，由中键拖拽模块统一处理
                }
                // 【右键】交给缩略图整体右键拖拽，不做画布导航
                if (e.button === 2) {
                    return;
                }
                e.preventDefault();
                e.stopPropagation();
                dragging = true;
                navigateTo(e, true);
            });
            // 中键松开后浏览器可能派发 auxclick/click 触发自动滚动，全拦
            canvas.addEventListener('auxclick', function(e) { if (e.button === 1) e.preventDefault(); });
            canvas.addEventListener('click', function(e) { if (e.button === 1) e.preventDefault(); });
            document.addEventListener('mousemove', function(e) {
                if (dragging) {
                    navigateTo(e, false);
                    return;
                }
                // 非拖拽时检测悬停
                checkHover(e);
            });
            document.addEventListener('mouseup', function() {
                if (dragging) {
                    dragging = false;
                    // 【水晃收尾】松手后主动延长水面动画循环，让弹簧+阻尼物理自然衰减到静止
                    //（否则没有重绘触发，水会冻结在半晃状态）
                    if (typeof _waterRafUntil !== 'undefined' && typeof _startWaterAnimLoop === 'function') {
                        var _wNow = Date.now();
                        if (_wNow > _waterRafUntil) _waterRafUntil = _wNow + 200;
                        _startWaterAnimLoop(self);
                    }
                } else {
                    dragging = false;
                }
            });

            // ===== 悬停检测：鼠标在小地图某个方块上时显示 tooltip =====
            function checkHover(e) {
                var rect = canvas.getBoundingClientRect();
                var mx = e.clientX - rect.left;
                var my = e.clientY - rect.top;

                // 只在鼠标在 canvas 区域内时检测
                if (mx < 0 || my < 0 || mx > canvas.clientWidth || my > canvas.clientHeight) {
                    hideTooltip();
                    return;
                }

                var found = null;
                for (var i = boxRects.length - 1; i >= 0; i--) {
                    var r = boxRects[i];
                    if (mx >= r.x && mx <= r.x + r.w && my >= r.y && my <= r.y + r.h) {
                        found = r;
                        break;
                    }
                }

                if (found) {
                    if (hoveredBox !== found) {
                        hoveredBox = found;
                        showTooltip(found);
                    }
                    // 更新 tooltip 位置（跟随鼠标）
                    positionTooltip(e);
                } else {
                    hideTooltip();
                }
            }

            // 获取对话框最后 N 条用户消息
            function getLastUserMessages(chatObj, count) {
                if (!chatObj || !chatObj.history) return [];
                var userMsgs = [];
                for (var i = chatObj.history.length - 1; i >= 0; i--) {
                    if (chatObj.history[i].role === 'user') {
                        userMsgs.unshift(chatObj.history[i].content);
                        if (userMsgs.length >= count) break;
                    }
                }
                return userMsgs;
            }

            // 简单文本截断
            function truncate(text, maxLen) {
                if (!text) return '';
                // 去掉 HTML 标签
                var tmp = document.createElement('div');
                tmp.innerHTML = text;
                text = tmp.textContent || tmp.innerText || '';
                if (text.length > maxLen) {
                    return text.substring(0, maxLen) + '…';
                }
                return text;
            }

            function showTooltip(boxInfo) {
                var chat = boxInfo.chat;
                if (!chat || !chat.el) { hideTooltip(); return; }
                var chatTitle = '';
                // 获取对话框标题
                var titleEl = chat.el.querySelector('.chatbox-header .title');
                if (titleEl) chatTitle = titleEl.textContent || titleEl.innerText || '';
                if (!chatTitle) chatTitle = chat.id || '对话框';

                var userMsgs = getLastUserMessages(chat, 2);
                var html = '<div class="mmt-header">' + self._escapeHtml(chatTitle) + '</div>';


                // Tooltip: full model name
                var modelName = self._minimapModelName(chat);
                if (modelName) {
                    html += '<div class="mmt-item" style="margin-bottom:6px;">';
                    html += '<div class="mmt-label">模型</div>';
                    html += '<div class="mmt-text">' + self._escapeHtml(modelName) + '</div>';
                    html += '</div>';
                }
                if (userMsgs.length === 0) {
                    html += '<div class="mmt-empty">暂无用户消息</div>';
                } else {
                    userMsgs.forEach(function(msg, idx) {
                        var label = userMsgs.length === 1 ? '提问' : ('提问 ' + (idx + 1));
                        html += '<div class="mmt-item">';
                        html += '<div class="mmt-label">' + label + '</div>';
                        html += '<div class="mmt-text">' + self._escapeHtml(truncate(msg, 120)) + '</div>';
                        html += '</div>';
                    });
                }

                tooltip.innerHTML = html;
                tooltip.style.display = 'block';
            }

            function positionTooltip(e) {
                // tooltip 挂在 body 上，直接用 viewport 坐标
                var mx = e.clientX;
                var my = e.clientY;
                var tw = tooltip.offsetWidth;
                var th = tooltip.offsetHeight;
                var vw = window.innerWidth;
                var vh = window.innerHeight;

                // 默认放在鼠标左上方
                var tx = mx - tw - 12;
                var ty = my - th - 12;

                // 如果左侧空间不够，放右侧
                if (tx < 4) tx = mx + 12;
                // 如果上方空间不够，放下方
                if (ty < 4) ty = my + 12;
                // 确保不超出视口右边界
                if (tx + tw > vw - 4) tx = vw - tw - 4;
                // 确保不超出视口下边界
                if (ty + th > vh - 4) ty = vh - th - 4;

                tooltip.style.left = Math.max(4, tx) + 'px';
                tooltip.style.top = Math.max(4, ty) + 'px';
            }

            function hideTooltip() {
                tooltip.style.display = 'none';
                hoveredBox = null;
            }

            // 鼠标离开 canvas 时隐藏 tooltip
            canvas.addEventListener('mouseleave', function() {
                hideTooltip();
            });

            // ===== 状态颜色定义 =====
            // 优先级：error > success > sending > queued > collapsed > active > idle
            var STATUS_COLORS = {
                error:     { fill: 'rgba(255, 85, 85, 0.75)',  stroke: 'rgba(255, 100, 100, 0.9)' },
                success:   { fill: 'rgba(30, 210, 130, 0.9)',   stroke: 'rgba(100, 255, 170, 1)' },
                sending:   { fill: 'rgba(255, 165, 0, 0.8)',   stroke: 'rgba(255, 200, 80, 1)' },
                queued:    { fill: 'rgba(255, 210, 60, 0.7)',  stroke: 'rgba(255, 220, 80, 0.9)' },
                collapsed: { fill: 'rgba(120, 120, 135, 0.3)', stroke: 'rgba(120, 120, 135, 0.25)' },
                active:    { fill: 'rgba(9, 132, 227, 0.8)',   stroke: 'rgba(9, 132, 227, 0.9)' },
                idle:      { fill: 'rgba(100, 160, 220, 0.4)', stroke: 'rgba(100, 160, 220, 0.25)' }
            };

            // Use the first character of the resolved model name, including custom systems.
            self._minimapModelTag = function(chat) {
                if (chat == null || chat.modelId == null) return '';
                var name = String(self._minimapModelName(chat) || '').trim();
                // Model names are resolved through Models.get, including custom systems.
                // Use the resolved model name directly, including custom systems.



                          




                // --- 兜底：按名称关键词匹配（自定义线路）---


                








                return name.charAt(0) || '';
            };

            // 获取模型完整名称（小地图悬停提示用）
            self._minimapModelName = function(chat) {
                if (chat == null || chat.modelId == null) return '';
                var m = window.Models && Models.get ? Models.get(chat.modelId) : null;
                return (m && m.name) ? String(m.name) : String(chat.modelId || '');
            };

            // 判断单个对话框的状态
            function getBoxStatus(el, chatObj) {
                // 检查最后一条消息是否是 error
                var hasError = false;
                var msgs = el.querySelectorAll('.msg');
                if (msgs.length > 0) {
                    var lastMsg = msgs[msgs.length - 1];
                    if (lastMsg.classList.contains('error')) hasError = true;
                }
                if (hasError) return 'error';
                // 【2026 修复】发送中/排队中的优先级高于上一轮任务结果标记：
                // 排队消息自动续发时导航框应显示「工作状态」，而不是残留上一轮的 success/fail。
                if (chatObj && chatObj.isSending) return 'sending';
                if (chatObj && chatObj.queue && chatObj.queue.length > 0) return 'queued';
                // 任务结果保存在 chat 对象上，避免依赖 4 秒临时 DOM class。
                if (chatObj && chatObj._taskStatus === 'success') return 'success';
                if (el.classList.contains('task-success')) return 'success';
                if (chatObj && chatObj._taskStatus === 'fail') return 'error';
                if (el.classList.contains('collapsed')) return 'collapsed';
                if (el.classList.contains('active')) return 'active';
                return 'idle';
            }

            // 【自动分组同步】分组数据缓存（组织面板改动时通过事件置脏，避免每帧 JSON.parse）
            // 【修复】缓存声明与置脏监听提升到 setupMinimap 闭包层：只声明/注册一次，
            // 不再随每次 drawMinimap 重置缓存、重复挂 document/window 监听器（监听器泄漏）。
            var _mmGroupsCache = null, _mmGroupsIdx = {}, _mmGroupsDirty = true;
            document.addEventListener('zf-minimap-groups-changed', function() { _mmGroupsDirty = true; });
            window.addEventListener('storage', function(e) { if (e.key === 'zf_minimap_groups') _mmGroupsDirty = true; });

            // 绘制小地图
            function drawMinimap() {
                var w = canvas.clientWidth;
                var h = canvas.clientHeight;
                if (w === 0 || h === 0) return;

                /* 【FPS攻坚·batch3 2026-12-05 alpha】签名快跳：盒位/类名/视口/尺寸全未变且水动画静止时
                   跳过全量重绘（判定在收集完成后）。重累积消息风暴下 90%+ 触发属于此类空转：
                   追加消息不改盒子布局；箭头/任务着色等低频变化由 2s 强制放行兜底（概览小地图无感）。 */
                var _viewSig = self.canvasGetView();
                var _skNow = Date.now();
                var _waterIdle = _skNow > _waterRafUntil;
                var _vs = (_viewSig.scale !== undefined) ? _viewSig.scale : _viewSig.s;
                var _sig = w + '|' + h + '|' + Math.round(_viewSig.x) + ',' + Math.round(_viewSig.y) + ',' + Math.round(_vs * 1000) + '|' + (_waterIdle ? 0 : 1) + '#';

                ctx.clearRect(0, 0, w, h);

                var boxes = [];
                // 【2026 修复】以 DOM 为准收集对话框：此前遍历 self.chatBoxes，
                // 任务完成后（守卫注入/热更新等流程）可能出现数组条目与 DOM 脱节，
                // 导致主画布上明明存在的老对话框在小地图上"全部消失"。
                // 现在直接扫描画布上的 .chatbox 元素，数组仅用于匹配状态对象。
                var _mmRoot = document.getElementById('canvasContent') || document.getElementById('canvasArea');
                if (_mmRoot) {
                    _mmRoot.querySelectorAll('.chatbox').forEach(function(el) {
                        if (!el || !el.isConnected || el.offsetWidth <= 0 || el.offsetHeight <= 0) return;
                        var _c = null;
                        for (var ci = 0; ci < (self.chatBoxes || []).length; ci++) {
                            if (self.chatBoxes[ci] && self.chatBoxes[ci].el === el) { _c = self.chatBoxes[ci]; break; }
                        }
                        boxes.push({
                            x: el.offsetLeft,
                            y: el.offsetTop,
                            w: el.offsetWidth,
                            h: el.offsetHeight,
                            el: el,
                            chat: _c
                        });
                    });
                }

                // ===== 风筝画布元素：kite-node（文本/提示词/图片/视频节点）+ kite-image-panel（文生图面板）=====
                // 与对话框同一坐标系（都挂在 canvasContent 内，随画布平移），一并纳入小地图小方块
                var kiteEls = [];
                var kiteRoot = document.getElementById('kite-canvas') || document.getElementById('canvasContent');
                if (kiteRoot) {
                    // 文本/图片/视频节点
                    kiteRoot.querySelectorAll('.kite-node').forEach(function(el) {
                        if (el && el.isConnected && el.offsetWidth > 0 && el.offsetHeight > 0) {
                            kiteEls.push({ el: el, kind: 'node' });
                        }
                    });
                    // 文生图面板（双击菜单面板与文本节点右键面板）
                    kiteRoot.querySelectorAll('.kite-image-panel').forEach(function(el) {
                        if (el && el.isConnected && el.offsetWidth > 0 && el.offsetHeight > 0) {
                            kiteEls.push({ el: el, kind: 'panel' });
                        }
                    });
                    // 【随手标题】画布便签标记，纳入小地图（黄点 📍）
                    kiteRoot.querySelectorAll('.quick-note').forEach(function(el) {
                        if (el && el.isConnected && el.offsetWidth > 0 && el.offsetHeight > 0) {
                            kiteEls.push({ el: el, kind: 'note' });
                        }
                    });
                // 【跟随主对话框 v9】工作台抽屉不再单独纳入小地图：
                // 它是对话框的一部分（挂在对话框内部），必须完全依托宿主对话框，
                // 不允许在导航里被单独选中/跳转。抽屉随对话框方块联动显示。
                }
                kiteEls.forEach(function(k) {
                    var el = k.el;
                    boxes.push({
                        x: (k.ax !== undefined) ? k.ax : el.offsetLeft,
                        y: (k.ay !== undefined) ? k.ay : el.offsetTop,
                        w: el.offsetWidth,
                        h: el.offsetHeight,
                        el: el,
                        chat: null,
                        kite: k.kind
                    });
                });

                // 【修复】拖拽上画布的媒体节点（.media-canvas-node）也纳入小地图，图片放到画布后右下角导航可见
                var mediaRoot = document.getElementById('canvasContent');
                if (mediaRoot) {
                    mediaRoot.querySelectorAll('.media-canvas-node').forEach(function(el) {
                        if (el && el.isConnected && el.offsetWidth > 0 && el.offsetHeight > 0) {
                            boxes.push({
                                x: el.offsetLeft,
                                y: el.offsetTop,
                                w: el.offsetWidth,
                                h: el.offsetHeight,
                                el: el,
                                chat: null,
                                kite: 'media'
                            });
                        }
                    });
                }

                // ===== FlowGlam 炫酷流程图节点（.fg-node）纳入小地图导航 =====
                if (mediaRoot) {
                    mediaRoot.querySelectorAll('.fg-node').forEach(function(el) {
                        if (el && el.isConnected && el.offsetWidth > 0 && el.offsetHeight > 0) {
                            boxes.push({
                                x: el.offsetLeft,
                                y: el.offsetTop,
                                w: el.offsetWidth,
                                h: el.offsetHeight,
                                el: el,
                                chat: null,
                                kite: 'flowglam'
                            });
                        }
                    });
                }

                /* 【FPS攻坚·batch3 2026-12-05 alpha】签名快跳判定：拼盒位签名→全同+水静止→直接 return，
                   2s 内最多放行一次全量重绘，兜底箭头状态等不进签名的低频变化。 */
                for (var _si = 0; _si < boxes.length; _si++) {
                    var _sb = boxes[_si];
                    _sig += _sb.x + ',' + _sb.y + ',' + _sb.w + ',' + _sb.h + ',' + (typeof _sb.el.className === 'string' ? _sb.el.className : '') + ';';
                }
                if (_waterIdle && self._mmSig === _sig && _skNow - (self._mmSigT || 0) < 2000) return;
                self._mmSig = _sig; self._mmSigT = _skNow;
                if (boxes.length === 0) {
                    ctx.fillStyle = 'rgba(136, 136, 153, 0.4)';
                    ctx.font = '10px sans-serif';
                    ctx.textAlign = 'center';
                    ctx.fillText('暂无对话框', w / 2, h / 2);
                    boxRects = [];
                    minimap.classList.remove('has-content');
                    return;
                }
                // 【修复】画布有内容时小地图加 has-content 提高可见度
                minimap.classList.add('has-content');

                var view = self.canvasGetView();
                var area = document.getElementById('canvasArea');
                var vw = area.clientWidth, vh = area.clientHeight;
                var vpMinX = -view.x / view.scale;
                var vpMinY = -view.y / view.scale;
                var vpMaxX = vpMinX + vw / view.scale;
                var vpMaxY = vpMinY + vh / view.scale;

                // 【水晃物理】视口平移 → 所有方块的水轻微晃动（弹簧+阻尼，惯性来回摇摆）
                // 【水晃物理】视口平移 → 所有方块的水轻微晃动（弹簧+阻尼，惯性来回摇摆）
                var _nowT = Date.now();
                if (_viewLastX === null) { _viewLastX = view.x; _viewLastT = _nowT; }
                var _dt = Math.max(8, _nowT - _viewLastT) / 1000;
                var _dvx = (_dvxOverride !== null) ? _dvxOverride : (view.x - _viewLastX) / _dt;
                _dvxOverride = null; // 一次性消耗，避免持续漂移           // 平移速度（px/s，画布坐标）
                _viewLastX = view.x; _viewLastT = _nowT;
                // 冲量注入：速度变化 → 晃动角速度（限幅防爆），注入到每个方块的独立状态
                var _slEnergy = false;
                boxes.forEach(function(b) {
                    var _sl = _slOf(b);
                    _sl.v += Math.max(-3000, Math.min(3000, _dvx)) * 0.000245;
                    // 弹簧回复 + 阻尼衰减
                    _sl.v += -_sl.off * 0.10 - _sl.v * 0.055;
                    _sl.off += _sl.v;
                    if (Math.abs(_sl.off) > 0.0004 || Math.abs(_sl.v) > 0.0004) _slEnergy = true;
                });
                // 仍有晃动能量 → 延长水面重绘循环，动画持续到自然静止
                if (_slEnergy) {
                    var _wNow = Date.now();
                    if (_wNow > _waterRafUntil) _waterRafUntil = _wNow + 150;
                    _startWaterAnimLoop(self);
                }

                // 【水晃物理·对话框拖拽】只有被拖动的方块，其位移速度注入它自己的晃动冲量
                // （拖拽哪个对话框 → 只有那个框的水晃；松手后由弹簧+阻尼惯性衰减收尾）
                boxes.forEach(function(b) {
                    if (!b.el || !b.el.isConnected) return;
                    var _sl = _slOf(b);
                    var _bx = b.el.offsetLeft;
                    if (b._mmLastX === undefined) { b._mmLastX = _bx; b._mmLastT = _nowT; }
                    else {
                        var _bdt = Math.max(8, _nowT - b._mmLastT) / 1000;
                        var _bv = (_bx - b._mmLastX) / _bdt;   // 方块平移速度 px/s
                        b._mmLastX = _bx; b._mmLastT = _nowT;
                        if (Math.abs(_bv) > 1) {
                            // 拖拽中：直接把方块速度（限幅）作为冲量注入，响应更跟手
                            _sl.v += Math.max(-3000, Math.min(3000, _bv)) * 0.00042;
                            _viewLastX = view.x; // 拖拽期间跳过视口平移的重复注入
                        }
                    }
                });

                var minX = vpMinX, minY = vpMinY, maxX = vpMaxX, maxY = vpMaxY;
                boxes.forEach(function(b) {
                    if (b.x < minX) minX = b.x;
                    if (b.y < minY) minY = b.y;
                    if (b.x + b.w > maxX) maxX = b.x + b.w;
                    if (b.y + b.h > maxY) maxY = b.y + b.h;
                });

                var pad = 30;
                minX -= pad; minY -= pad; maxX += pad; maxY += pad;

                // 【缩放视野】让当前视口框最多占小地图约 55%：缩小主画布时，
                // 视口框变小，小地图自动展示更大世界范围（不再被视口撑满"锁死"）
                var _vpW = vpMaxX - vpMinX, _vpH = vpMaxY - vpMinY;
                var _needW = _vpW / 0.55, _needH = _vpH / 0.55;
                var _mcx = (minX + maxX) / 2, _mcy = (minY + maxY) / 2;
                if (maxX - minX < _needW) { minX = _mcx - _needW / 2; maxX = _mcx + _needW / 2; }
                if (maxY - minY < _needH) { minY = _mcy - _needH / 2; maxY = _mcy + _needH / 2; }

                var worldW = maxX - minX;
                var worldH = maxY - minY;
                if (worldW < 1) worldW = 1;
                if (worldH < 1) worldH = 1;

                var scaleX = w / worldW;
                var scaleY = h / worldH;
                var s = Math.min(scaleX, scaleY);

                var offsetX = (w - worldW * s) / 2;
                var offsetY = (h - worldH * s) / 2;

                function w2m(px, py) {
                    return {
                        x: (px - minX) * s + offsetX,
                        y: (py - minY) * s + offsetY
                    };
                }

                self._minimapBounds = { minX: minX, minY: minY, maxX: maxX, maxY: maxY };

                // 当前时间，用于脉冲动画
                var now = Date.now();

                // 【整理模式钩子】暴露当前帧收集的 boxes（含 kite 种类），供整理面板复用
                self._minimapGetBoxes = function() { return boxes.slice(); };

                // 清空 boxRects，重新填充
                boxRects = [];

                // ===== 【分组低调框 v9】每个分组画一个整体外框（虚线+极淡填充），成员方块不再单独描边 =====
                try {
                    if (!_mmGroupsCache || _mmGroupsDirty) {
                        _mmGroupsCache = JSON.parse(localStorage.getItem('zf_minimap_groups') || '[]');
                        _mmGroupsIdx = {};
                        _mmGroupsCache.forEach(function(g) { (g.nodeIds || []).forEach(function(nid) { _mmGroupsIdx[nid] = g; }); });
                        _mmGroupsDirty = false;
                    }
                    if ((_mmGroupsCache || []).length > 0) {
                        var _gBoxes = {}; // gid -> {minX,minY,maxX,maxY,g}
                        boxes.forEach(function(b) {
                            var _gid = (b.el && b.el.dataset && b.el.dataset.moId) || b.el.id;
                            var _g = _gid ? _mmGroupsIdx[_gid] : null;
                            if (!_g) return;
                            var _acc = _gBoxes[_g.id];
                            if (!_acc) _gBoxes[_g.id] = { minX: b.x, minY: b.y, maxX: b.x + b.w, maxY: b.y + b.h, g: _g };
                            else {
                                if (b.x < _acc.minX) _acc.minX = b.x;
                                if (b.y < _acc.minY) _acc.minY = b.y;
                                if (b.x + b.w > _acc.maxX) _acc.maxX = b.x + b.w;
                                if (b.y + b.h > _acc.maxY) _acc.maxY = b.y + b.h;
                            }
                        });
                        Object.keys(_gBoxes).forEach(function(_gidKey) {
                            var _acc = _gBoxes[_gidKey];
                            var _pad = 4;
                            var gp1 = w2m(_acc.minX - _pad, _acc.minY - _pad);
                            var gp2 = w2m(_acc.maxX + _pad, _acc.maxY + _pad);
                            var gw = gp2.x - gp1.x, gh = gp2.y - gp1.y;
                            if (gw < 4 || gh < 4) return;
                            var _gc = _acc.g.color || '#8899aa';
                            ctx.save();
                            // 极淡填充 + 低透明度虚线外框（低调）
                            ctx.fillStyle = 'rgba(128, 128, 128, 0.05)';
                            ctx.fillRect(gp1.x, gp1.y, gw, gh);
                            ctx.strokeStyle = _gc;
                            ctx.globalAlpha = 0.5;
                            ctx.lineWidth = 1;
                            ctx.setLineDash([4, 3]);
                            ctx.strokeRect(gp1.x, gp1.y, gw, gh);
                            ctx.setLineDash([]);
                            ctx.restore();
                        });
                    }
                } catch (e) {}

                // 【从下到上渐变】小方块垂直渐变填充：底部原色、顶部淡出（带缓存，避免每帧重复创建渐变对象）
                var _gradCache = {};
                function _toTopFade(c) {
                    var m = /rgba?\(([^)]+)\)/.exec(c);
                    if (!m) return c;
                    var p = m[1].split(',');
                    if (p.length < 4) return c;
                    var a = parseFloat(p[3]);
                    if (isNaN(a)) a = 1;
                    return 'rgba(' + p[0].trim() + ',' + p[1].trim() + ',' + p[2].trim() + ',' + (a * 0.25).toFixed(3) + ')';
                }
                function _gradFillRect(x, y, w, h, color) {
                    /* 【v34 文字统一/渐变升级】斜向渐变（左下原色→右上柔化）比纯竖向渐变更有光泽；圆角填充去生硬方块感。
                       key 必须含 x/y：斜向渐变绑定画布绝对坐标，不同位置方块不能复用同一渐变 */
                    var key = color + '|' + Math.round(x) + '|' + Math.round(y) + '|' + Math.round(h) + '|v34';
                    var g = _gradCache[key];
                    if (!g) {
                        g = ctx.createLinearGradient(x, y + h, x + w * 0.6, y);
                        g.addColorStop(0, color);
                        g.addColorStop(1, _toTopFade(color));
                        if (_gradCacheSize < 256) { _gradCache[key] = g; _gradCacheSize++; }
                    }
                    ctx.fillStyle = g;
                    if (ctx.roundRect && w >= 4 && h >= 3) {
                        ctx.beginPath();
                        ctx.roundRect(x, y, w, h, Math.min(3, w / 3, h / 3));
                        ctx.fill();
                    } else {
                        ctx.fillRect(x, y, w, h);
                    }
                }
                function _rrStroke(x, y, w, h) {
                    /* 【v34 文字统一/渐变升级】圆角描边助手：与圆角填充配套；过小方块退回直角 */
                    if (ctx.roundRect && w >= 4 && h >= 3) {
                        ctx.beginPath();
                        ctx.roundRect(x + 0.5, y + 0.5, w - 1, h - 1, Math.min(3, w / 3, h / 3));
                        ctx.stroke();
                        return true;
                    }
                    return false;
                }
                var _gradCacheSize = 0;

                // 绘制对话框小方块（带状态着色）
                boxes.forEach(function(b, _mmBi) {
                    var p1 = w2m(b.x, b.y);
                    var bw = b.w * s;
                    var bh = b.h * s;
                    if (bw < 2) bw = 2;
                    if (bh < 2) bh = 2;

                    // ===== 风筝画布元素单独绘制：节点（文本/提示词/图片/视频）与文生图面板用不同颜色 =====
                    if (b.kite) {
                        var isPanel = b.kite === 'panel';
                        var isMedia = b.el.classList.contains('kite-node-image') || b.el.classList.contains('kite-node-video');
                        var isDragMedia = b.kite === 'media';
                        var isFG = b.kite === 'flowglam';
                        var isNote = b.kite === 'note';
                        var isWb = b.kite === 'workbench';
                        if (isWb) {
                            // 工作台抽屉：青绿色系 + 🧰 标记
                            ctx.fillStyle = 'rgba(74, 153, 136, 0.6)';
                            ctx.strokeStyle = 'rgba(127, 199, 173, 0.95)';
                        } else if (isNote) {
                            // 随手标题：黄底便签色系
                            ctx.fillStyle = 'rgba(255, 210, 70, 0.75)';
                            ctx.strokeStyle = 'rgba(255, 230, 130, 0.95)';
                            // FlowGlam 流程图节点：橙金色系（与青/绿/紫区分）
                            ctx.fillStyle = 'rgba(255, 160, 60, 0.55)';
                            ctx.strokeStyle = 'rgba(255, 190, 100, 0.9)';
                        } else if (isPanel) {
                            // 文生图面板：紫色系
                            ctx.fillStyle = 'rgba(170, 110, 255, 0.55)';
                            ctx.strokeStyle = 'rgba(190, 140, 255, 0.9)';
                        } else if (isMedia || isDragMedia) {
                            // 图片/视频节点：绿色系
                            ctx.fillStyle = 'rgba(80, 220, 130, 0.5)';
                            ctx.strokeStyle = 'rgba(120, 240, 160, 0.85)';
                        } else {
                            // 文本/提示词节点：青色系
                            ctx.fillStyle = 'rgba(60, 200, 220, 0.5)';
                            ctx.strokeStyle = 'rgba(110, 230, 245, 0.85)';
                        }
                        ctx.lineWidth = 1;
                        _gradFillRect(p1.x, p1.y, bw, bh, ctx.fillStyle);
                        if (!_rrStroke(p1.x, p1.y, bw, bh)) ctx.strokeRect(p1.x, p1.y, bw, bh); /* v34 圆角描边 */
                        // 标记：图片🖼 视频🎬 文本✎ 面板🎨
                        var kiteTag = isWb ? '🧰' : (isNote ? '📍' : (isFG ? '🧭' : (isPanel ? '🎨' : (isDragMedia ? '🖼' : (b.el.classList.contains('kite-node-video') ? '🎬' : (b.el.classList.contains('kite-node-image') ? '🖼' : '✎'))))));
                        if (bw >= 10 && bh >= 8) {
                            ctx.font = 'bold 8px sans-serif';
                            ctx.textAlign = 'center';
                            ctx.textBaseline = 'middle';
                            ctx.lineWidth = 2;
                            ctx.strokeStyle = 'rgba(0, 0, 0, 0.6)';
                            ctx.strokeText(kiteTag, p1.x + bw / 2, p1.y + bh / 2 + 0.5);
                            ctx.fillStyle = 'rgba(255, 255, 255, 0.95)';
                            ctx.fillText(kiteTag, p1.x + bw / 2, p1.y + bh / 2 + 0.5);
                        }
                        var hitPad0 = 3;
                        boxRects.push({
                            x: p1.x - hitPad0,
                            y: p1.y - hitPad0,
                            w: bw + hitPad0 * 2,
                            h: bh + hitPad0 * 2,
                            el: b.el,
                            chat: null,
                            kite: b.kite
                        });
                        return; // 风筝元素不走对话框状态绘制
                    }

                    var status = getBoxStatus(b.el, b.chat);
                    var colors = STATUS_COLORS[status];

                    // sending 状态添加脉冲效果
                    var alpha = 1;
                    if (status === 'sending') {
                        // 0.6~1.0 之间脉动
                        alpha = Math.round((0.7 + 0.3 * Math.sin(now / 400)) * 20) / 20; // 0.05 步进取整，保住渐变缓存命中
                    }

                    ctx.globalAlpha = alpha;
                    _gradFillRect(p1.x, p1.y, bw, bh, colors.fill);
                    ctx.strokeStyle = colors.stroke;
                    ctx.lineWidth = (status === 'sending' || status === 'error') ? 1 : 0.5;
                    if (!_rrStroke(p1.x, p1.y, bw, bh)) ctx.strokeRect(p1.x, p1.y, bw, bh); /* v34 圆角描边 */
                    ctx.globalAlpha = 1;

                    // 【工作台虚拟框 v10】对话框若开着工作台抽屉，在其方块左侧渲染一个"虚拟框"：
                    // 跟随对话框位置（左缘外贴、底部对齐，与 .wb-drawer 的 right:100%;bottom:0 一致），
                    // 仅示意不参与交互（不推入 boxRects，无法被点选/拖拽/跳转）
                    try {
                        var _wb = b.el.querySelector(':scope > .wb-drawer.open')
                               || b.el.querySelector('.wb-drawer.open');
                        // 【v12 修复】关闭动画用 opacity:0（offsetWidth 不变），
                        // 仅靠 .open class + offsetWidth 判断会把已关闭的抽屉仍画出来。
                        // 增加 getComputedStyle opacity > 0.05 校验，过渡期间随重绘实时更新。
                        var _wbVisible = false;
                        if (_wb && _wb.offsetWidth > 0) {
                            try {
                                var _wbOp = parseFloat(getComputedStyle(_wb).opacity);
                                _wbVisible = isNaN(_wbOp) || _wbOp > 0.05;
                            } catch (e) { _wbVisible = true; }
                        }
                        if (_wbVisible) {
                            var dw = _wb.offsetWidth, dh = _wb.offsetHeight;
                            // v11：在小地图坐标系内画（v10 用世界坐标 b.x-dw，抽屉数百像素宽会把虚拟框挤出视野被裁掉）
                            // 宽度 = 对话框方块宽 × 抽屉/对话框真实宽度比，并夹紧到方块左侧可用空间；底部对齐
                            var _ratioW = dw / Math.max(1, b.w);
                            var _ratioH = dh / Math.max(1, b.h);
                            var _baseW = bw * _ratioW;
                            var _wbRight = false;
                            try {
                                _wbRight = _wb.classList.contains('wb-side-right')
                                    || (b.el.classList.contains('wb-side-right') && b.el.contains(_wb));
                            } catch (e2) {}
                            // 左右对称夹紧：右侧可用空间 = 画布右界 - (方块右缘)，过窄则不画（ww>=3 同左侧）
                            var ww = Math.max(3, Math.min(_baseW, _wbRight
                                ? (canvas.clientWidth - (p1.x + bw) - 2)
                                : (p1.x - 2)));
                            var wh = Math.max(2, Math.min(bh * _ratioH, bh));
                            var wp1 = { x: _wbRight ? (p1.x + bw) : (p1.x - ww), y: p1.y + bh - wh };
                            ctx.save();
                            ctx.fillStyle = 'rgba(74, 220, 180, 0.45)';
                            ctx.strokeStyle = 'rgba(60, 255, 200, 1)';
                            ctx.globalAlpha = 1;
                            ctx.lineWidth = 2;
                            ctx.fillRect(wp1.x, wp1.y, ww, wh);
                            ctx.strokeRect(wp1.x, wp1.y, ww, wh);
                            ctx.restore();
                        }
                    } catch (e) {}

                    // 【分组低调框 v9】成员方块不再逐个描组色边/角标，改为下方"每分组一个整体外框"

                    // 【装水动画】方块内液体填充：水位 = 步数/预估总步数（默认30，超出自动扩展为30的倍数）
                    var _tcW = (b.chat && typeof b.chat._toolUseCount === 'number') ? b.chat._toolUseCount : 0;
                    if (_tcW > 0) {
                        var _cidW = (b.chat && b.chat.id) || ('box' + _mmBi);
                        // 预估总步数：默认30；超过后按30的倍数扩展（30→60→90…）
                        var _est = b.chat._waterEst || (b.chat._waterEst = 30);
                        if (_tcW >= _est) { _est = b.chat._waterEst = Math.ceil((_tcW + 1) / 30) * 30; }
                        var _lvl = Math.min(1, _tcW / _est);
                        // 【鱼动画】工具计数每过10，触发一条鱼游过水面（2.6秒）
                        var _fishStage = Math.floor(_tcW / 10);
                        if (_tcW === 0 && b.chat._fishStage) b.chat._fishStage = 0; // 新问题计数清零时同步重置鱼阶段
                        if (!b.chat._fishStage) b.chat._fishStage = 0;
                        if (_fishStage > b.chat._fishStage) {
                            b.chat._fishStage = _fishStage;
                            b.chat._fishStart = Date.now();
                            _startWaterAnimLoop(self);
                        }
                        // 【水位平滑】水位变化用缓动过渡，涨水/退水不再跳变
                        var _lvlShown = (typeof b.chat._lvlShown === 'number') ? b.chat._lvlShown : _lvl;
                        _lvlShown += (_lvl - _lvlShown) * 0.15;
                        if (Math.abs(_lvl - _lvlShown) < 0.002) _lvlShown = _lvl;
                        b.chat._lvlShown = _lvlShown;
                        var _wh = bh * _lvlShown;
                        var _wy = p1.y + bh - _wh;
                        ctx.save();
                        ctx.beginPath(); ctx.rect(p1.x, p1.y, bw, bh); ctx.clip();
                        // 水体（半透明蓝）+ 顶部波浪
                        ctx.beginPath();
                        ctx.moveTo(p1.x, p1.y + bh);
                        var _wavT = Date.now() / 320;
                        // 【水晃物理】叠加倾斜（off 前段抬后段压）与晃动波幅增益（每个方块独立状态）
                        var _slState = _slOf(b);
                        var _sl = _slState.off;
                        var _slTilt = _sl * bw * 0.245;   // 两端高度差（整体动态 ×0.7）
                        // 晃得越大 → 小波浪越小：增益随 |off| 增大而衰减（基准 1.7，晃猛时降到 0.3）
                        var _slGain = 1.7 - Math.min(1.4, Math.abs(_sl) * 90);
                        _slGain = Math.max(0.12, _slGain * 0.75); // 平时更扁平
                        // 第二维度：晃动能量大时叠加抛物面（中间凹、两边翘），能量为 0 时自动回平
                        var _slAmp = Math.min(bh * 0.22, Math.abs(_sl) * bw * 2.4);
                        var _wavT2 = Date.now() / 760;
                        // 【双波叠加】主波（快）+ 次波（慢、反向），水面更自然不呆板（时间取值已提出循环外）
                        for (var _wx = 0; _wx <= bw; _wx += 2) {
                            var _u = 2 * _wx / bw - 1; // -1 ~ 1（左~右）
                            var _parab = _slAmp * (0.5 - 0.5 * _u * _u); // 中心 +amp（凹），两边 -amp（翘）
                        var _slY = -_slTilt * (0.5 - _wx / bw) + Math.sin(_wx * 0.55 + _wavT + _sl * 6) * 0.77 * _slGain + Math.sin(_wx * 1.35 - _wavT2 + _sl * 3) * 0.5 * _slGain + _parab;
                            ctx.lineTo(p1.x + _wx, _wy + _slY);
                        }
                        ctx.lineTo(p1.x + bw, p1.y + bh);
                        ctx.closePath();
                        // 【水体渐变】上浅下深，水体更有层次感
                        var _wGrad = ctx.createLinearGradient(0, _wy, 0, p1.y + bh);
                        _wGrad.addColorStop(0, 'rgba(96, 178, 255, 0.50)');
                        _wGrad.addColorStop(1, 'rgba(40, 110, 220, 0.55)');
                        ctx.fillStyle = _wGrad;
                        ctx.fill();
                        // 波浪峰高光线
                        ctx.strokeStyle = 'rgba(140, 200, 255, 0.85)';
                        ctx.lineWidth = 1;
                        ctx.beginPath();
                        for (var _wx2 = 0; _wx2 <= bw; _wx2 += 2) {
                            var _u2 = 2 * _wx2 / bw - 1;
                            var _yy = _wy - _slTilt * (0.5 - _wx2 / bw) + Math.sin(_wx2 * 0.55 + _wavT + _sl * 6) * 0.77 * _slGain + _slAmp * (0.5 - 0.5 * _u2 * _u2);
                            if (_wx2 === 0) ctx.moveTo(p1.x, _yy); else ctx.lineTo(p1.x + _wx2, _yy);
                        }
                        ctx.stroke();
                        // 【常驻环境气泡】水位超过15%时持续冒泡，画面更鲜活
                        if (_wh > 5 && _lvlShown < 1 && b.chat.isSending) { // 【策划案 20261123 #9】常驻气泡同样只在任务进行中冒，否则它会一直给动画循环续约
                            var _ambT = Date.now() / 1000;
                            for (var _abi = 0; _abi < 2; _abi++) {
                                var _aph = ((_ambT * (0.35 + _abi * 0.18) + _abi * 0.5 + (_cidW ? _cidW.length * 0.13 : 0)) % 1);
                                var _abx = p1.x + bw * (0.3 + 0.4 * ((_abi * 0.63 + Math.sin(_ambT * 0.8 + _abi * 3) * 0.5 + 0.5) % 1));
                                var _aby = p1.y + bh - _wh * _aph - 1;
                                ctx.fillStyle = 'rgba(190, 230, 255, ' + (0.65 * (1 - _aph) + 0.15) + ')';
                                ctx.beginPath(); ctx.arc(_abx, _aby, 0.7 + _abi * 0.5, 0, Math.PI * 2); ctx.fill();
                            }
                            // 常驻气泡需要持续重绘
                            var _wNow3 = Date.now();
                            if (!_waterRafUntil || _wNow3 > _waterRafUntil) _waterRafUntil = _wNow3 + 250;
                            _startWaterAnimLoop(self);
                        }
                        // +1 时上升小气泡（700ms 内）
                        var _bubT = _tcAnimMap[_cidW] ? (Date.now() - _tcAnimMap[_cidW]) : 9999;
                        if (_bubT < 700 && _wh > 4) {
                            var _bt = _bubT / 700;
                            ctx.fillStyle = 'rgba(200, 235, 255, 0.9)';
                            for (var _bi = 0; _bi < 3; _bi++) {
                                var _bxp = p1.x + bw * (0.25 + 0.25 * _bi);
                                var _byp = p1.y + bh - _wh * _bt - 1 - _bi * 2;
                                var _br = 0.8 + (_bi % 2) * 0.5;
                                ctx.beginPath(); ctx.arc(_bxp, _byp, _br, 0, Math.PI * 2); ctx.fill();
                            }
                        }
                        ctx.restore();
                        // 灌满庆祝：满格时金色呼吸光晕
                        if (_lvl >= 1) {
                            var _glow = 0.5 + 0.5 * Math.sin(Date.now() / 250);
                            ctx.save();
                            ctx.strokeStyle = 'rgba(255, 200, 60, ' + (0.55 + 0.4 * _glow) + ')';
                            ctx.lineWidth = 1.6;
                            ctx.strokeRect(p1.x - 1, p1.y - 1, bw + 2, bh + 2);
                            ctx.restore();
                        }
                        // 【鱼动画】工具数每过10，一条小鱼在方块水里从左游到右（2.6秒，画在水域裁剪内）
                        if (b.chat._fishStart) {
                            var _fT = (Date.now() - b.chat._fishStart) / 2600;
                            if (_fT < 1) {
                                var _fx2 = p1.x - 8 + _fT * (bw + 16);
                                var _fy2 = p1.y + bh - _wh / 2 + Math.sin(_fT * Math.PI * 3) * 2;
                                var _dir = 1;
                                var _fsz = Math.min(bw, bh) * 0.32 + 2;
                                ctx.save();
                                ctx.translate(_fx2, _fy2);
                                ctx.scale(_dir, 1);
                                ctx.globalAlpha = Math.min(1, _fT * 6) * Math.min(1, (1 - _fT) * 6);
                                ctx.fillStyle = 'rgba(255, 170, 60, 0.9)';
                                ctx.beginPath();
                                ctx.ellipse(0, 0, _fsz * 0.55, _fsz * 0.3, 0, 0, Math.PI * 2);
                                ctx.fill();
                                // 尾巴（摆动）
                                var _tail = Math.sin(Date.now() / 90) * _fsz * 0.18;
                                ctx.beginPath();
                                ctx.moveTo(-_fsz * 0.45, 0);
                                ctx.lineTo(-_fsz * 0.85, -_fsz * 0.3 + _tail);
                                ctx.lineTo(-_fsz * 0.85, _fsz * 0.3 + _tail);
                                ctx.closePath();
                                ctx.lineWidth = 1.2;
                                ctx.strokeStyle = 'rgba(0, 0, 0, 0.55)';
                                ctx.stroke();
                                ctx.fill();
                                // 眼睛
                                ctx.fillStyle = '#222';
                                ctx.beginPath();
                                ctx.arc(_fsz * 0.3, -_fsz * 0.08, Math.max(0.6, _fsz * 0.07), 0, Math.PI * 2);
                                ctx.fill();
                                ctx.restore();
                                // 鱼游动期间持续重绘
                                var _wNow2 = Date.now();
                                if (!_waterRafUntil || _wNow2 > _waterRafUntil) _waterRafUntil = _wNow2 + 250;
                                _startWaterAnimLoop(self);
                            } else {
                                delete b.chat._fishStart;
                            }
                        }
                        // 保证波浪有帧在动：任务进行中、或水位过渡/晃动未停时持续拉起重绘循环（闲置自动停）。
                        /* 【策划案 20261123·三种模式积累性修复 #9】旧条件是「水位未满（_lvl < 1）」：而 _toolUseCount 只在
                           任务成功或用户在该对话发新问题时清零，任务失败 / 被手动停止后半满的水位会让每次绘制都续约
                           250ms 并重启循环 → rAF 循环永不停，每秒约 10 次小地图全量重绘，直到重载或再提问。
                           FpsGuard / isTurboMode 两道保护在全站没有定义，拦不住。现以 chat.isSending（任务进行中）
                           为准；任务结束后水面静止，仍显示实际水位（保留「失败后显示已用步数」的语义）。 */
                        if (b.chat.isSending || Math.abs(_lvl - _lvlShown) > 0.002 || Math.abs(_slState.off) > 0.0004 || Math.abs(_slState.v) > 0.0004) {
                            var _wNow = Date.now();
                            if (!_waterRafUntil) _waterRafUntil = _wNow + 250;
                            else if (_wNow > _waterRafUntil) _waterRafUntil = _wNow + 250;
                            _startWaterAnimLoop(self);
                        }
                    }

                    // 【工具计数】对话任务运行中，在方块右上角显示工具调用次数小数字（带 +1 弹出动画）
                    var _tc = (b.chat && typeof b.chat._toolUseCount === 'number') ? b.chat._toolUseCount : null;
                    var _cid = (b.chat && b.chat.id) || (b.el && b.el.dataset ? (b.el.dataset.cid || b.el.id || 'box' + _mmBi) : 'box' + _mmBi);
                    /* 【策划案 20261123 #22】计数归零（任务成功 / 用户发新问题）时清掉旧基线：旧写法这条清理在
                       `if (_tc > 0)` 里面，永远走不到 → 下一个问题的计数从 1 重新涨时不大于旧上限，+1 动画再也不播；
                       _lastTcMap / _tcAnimMap 也只增不减。 */
                    if (_tc === 0) { delete _lastTcMap[_cid]; delete _tcAnimMap[_cid]; }
                    if (_tc !== null && _tc > 0) {
                        // 检测计数增长 → 记录动画起始时间并启动重绘循环（+1 浮起 + 缩放弹出效果）
                        if (_lastTcMap[_cid] === undefined) _lastTcMap[_cid] = _tc;
                        if (_tc > _lastTcMap[_cid]) {
                            _tcAnimMap[_cid] = Date.now();
                            _startTcAnimLoop(self);
                        }
                        _lastTcMap[_cid] = _tc;

                        var _tcTxt = String(_tc);
                        ctx.save();
                        ctx.font = 'bold 8px sans-serif';
                        var _tw = ctx.measureText(_tcTxt).width;
                        // 右上角定位：贴方块右上边缘
                        var _bw = _tw + 4, _bh = 9;
                        var _bx = p1.x + bw - _bw, _by = p1.y - 4;
                        if (_bx < p1.x) _bx = p1.x;
                        if (_by < 0) _by = 0;

                        // 弹出动画：新计数 0~250ms 内徽标轻微放大回弹
                        var _animT = _tcAnimMap[_cid] ? Math.max(0, Date.now() - _tcAnimMap[_cid]) : 9999;
                        var _scale = 1;
                        if (_animT < 250) {
                            var _t = _animT / 250;
                            _scale = 1 + 0.6 * Math.sin(_t * Math.PI) * (1 - _t * 0.5);
                        }
                        if (_scale !== 1) {
                            ctx.translate(_bx + _bw / 2, _by + _bh / 2);
                            ctx.scale(_scale, _scale);
                            ctx.translate(-(_bx + _bw / 2), -(_by + _bh / 2));
                        }
                        ctx.fillStyle = 'rgba(255, 90, 90, 0.95)';
                        ctx.fillRect(_bx, _by, _bw, _bh);
                        ctx.fillStyle = '#fff';
                        ctx.textAlign = 'left';
                        ctx.textBaseline = 'top';
                        ctx.fillText(_tcTxt, _bx + 2, _by + 0.5);
                        ctx.restore();

                        // 【增强】+1 扩散光环：计数增长后 500ms 内，从徽标中心扩散一圈发光冲击波
                        if (_animT < 500) {
                            var _wt = _animT / 500;
                            ctx.save();
                            ctx.globalAlpha = 0.7 * (1 - _wt);
                            ctx.strokeStyle = '#ffcf4d';
                            ctx.lineWidth = 2 * (1 - _wt) + 0.5;
                            ctx.beginPath();
                            ctx.arc(_bx + _bw / 2, _by + _bh / 2, Math.max(0.1, 4 + _wt * 14), 0, Math.PI * 2);
                            ctx.stroke();
                            ctx.restore();
                        }

                        // +1 飘字动画：计数增长后 900ms 内，"+1" 从徽标上方浮起、放大、左右微漂并淡出（带发光）
                        if (_animT < 900) {
                            var _ft = _animT / 900;
                            ctx.save();
                            ctx.globalAlpha = 1 - _ft * _ft;
                            ctx.font = 'bold ' + (9 + 5 * Math.sin(Math.min(1, _ft * 1.6) * Math.PI * 0.5)) + 'px sans-serif';
                            ctx.textAlign = 'center';
                            ctx.textBaseline = 'bottom';
                            ctx.lineWidth = 2;
                            ctx.strokeStyle = 'rgba(0,0,0,0.5)';
                            ctx.shadowColor = '#ffcf4d';
                            ctx.shadowBlur = 6 * (1 - _ft);
                            var _fx = p1.x + bw - _bw / 2 + Math.sin(_ft * Math.PI) * 3; /* 左右微漂，轨迹更灵动 */
                            var _fy = _by - 2 - _ft * 16;
                            ctx.strokeText('+1', _fx, _fy);
                            ctx.fillStyle = '#ffcf4d';
                            ctx.fillText('+1', _fx, _fy);
                            ctx.restore();
                        }
                    }
                    // 记录方块位置（稍微扩大检测区域，方便悬停到小方块）
                    // 方块中央标注模型单字母（如 D/G/T，悬停显示全名）
                    var tag = self._minimapModelTag(b.chat);
                    if (tag && bw >= 10 && bh >= 8) {
                        ctx.font = 'bold 9px sans-serif';
                        ctx.textAlign = 'center';
                        ctx.textBaseline = 'middle';
                        ctx.lineWidth = 2;
                        ctx.strokeStyle = 'rgba(0, 0, 0, 0.6)';
                        ctx.strokeText(tag, p1.x + bw / 2, p1.y + bh / 2 + 0.5);
                        ctx.fillStyle = 'rgba(255, 255, 255, 0.95)';
                        ctx.fillText(tag, p1.x + bw / 2, p1.y + bh / 2 + 0.5);
                    }
                    var hitPad = 3;
                    boxRects.push({
                        x: p1.x - hitPad,
                        y: p1.y - hitPad,
                        w: bw + hitPad * 2,
                        h: bh + hitPad * 2,
                        el: b.el,
                        chat: b.chat
                    });
                });

                // ===== 【对话总数徽标】顶部居中显示当前画布对话框总数（仅统计对话框，不含风筝节点/媒体/便签） =====
                var _mmChatCount = 0;
                boxes.forEach(function(b) { if (!b.kite) _mmChatCount++; });
                if (_mmChatCount > 0) {
                    var _ctTxt = '对话 ' + _mmChatCount;
                    ctx.save();
                    ctx.font = 'bold 10px sans-serif';
                    var _cw = ctx.measureText(_ctTxt).width + 10;
                    var _ch = 14;
                    var _cx = Math.max(4, (w - _cw) / 2), _cy = 5;
                    // 半透明胶囊底（舷窗是圆形，放顶部居中避免被圆边裁剪）；配色跟随主题：浅色主题浅底深字
                    var _isLight = (document.documentElement.getAttribute('data-theme') === 'light');
                    ctx.fillStyle = _isLight ? 'rgba(255, 255, 255, 0.82)' : 'rgba(10, 20, 40, 0.72)';
                    ctx.strokeStyle = _isLight ? 'rgba(40, 80, 140, 0.35)' : 'rgba(120, 170, 255, 0.45)';
                    ctx.lineWidth = 1;
                    if (ctx.roundRect) {
                        ctx.beginPath(); ctx.roundRect(_cx, _cy, _cw, _ch, 7); ctx.fill();
                        ctx.beginPath(); ctx.roundRect(_cx + 0.5, _cy + 0.5, _cw - 1, _ch - 1, 7); ctx.stroke();
                    } else {
                        ctx.fillRect(_cx, _cy, _cw, _ch);
                        ctx.strokeRect(_cx + 0.5, _cy + 0.5, _cw - 1, _ch - 1);
                    }
                    ctx.fillStyle = _isLight ? 'rgba(30, 60, 110, 0.95)' : 'rgba(210, 228, 255, 0.95)';
                    ctx.textAlign = 'left';
                    ctx.textBaseline = 'middle';
                    ctx.fillText(_ctTxt, _cx + 5, _cy + _ch / 2 + 0.5);
                    ctx.restore();
                    // ===== 【token/s 徽标·v5】画到舷窗最底部（贴底一行），名称改为「t/s」 =====
                    var _nowTps = Date.now(), _tpsVals = [];
                    boxes.forEach(function(b) {
                        var g = (b.chat && b.chat._gapLog) || [];
                        for (var i = 0; i < g.length; i++) {
                            if (_nowTps - g[i].t <= 60000 && g[i].tps > 0) _tpsVals.push(g[i].tps);
                        }
                    });
                    if (_tpsVals.length) {
                        var _tpsSum = 0; for (var i = 0; i < _tpsVals.length; i++) _tpsSum += _tpsVals[i];
                        var _tpsTxt = (_tpsSum / _tpsVals.length).toFixed(1) + ' t/s';
                        ctx.save();
                        ctx.font = 'bold 10px sans-serif';
                        var _tw = ctx.measureText(_tpsTxt).width + 10;
                        var _tx = Math.max(4, Math.min(w - _tw - 4, (w - _tw) / 2)), _ty = h - _ch - 3; /* 贴舷窗最底部（底部留3px），水平居中 */
                        ctx.fillStyle = _isLight ? 'rgba(255, 255, 255, 0.82)' : 'rgba(10, 20, 40, 0.72)';
                        ctx.strokeStyle = _isLight ? 'rgba(40, 80, 140, 0.35)' : 'rgba(120, 170, 255, 0.45)';
                        ctx.lineWidth = 1;
                        if (ctx.roundRect) {
                            ctx.beginPath(); ctx.roundRect(_tx, _ty, _tw, _ch, 7); ctx.fill();
                            ctx.beginPath(); ctx.roundRect(_tx + 0.5, _ty + 0.5, _tw - 1, _ch - 1, 7); ctx.stroke();
                        } else {
                            ctx.fillRect(_tx, _ty, _tw, _ch);
                            ctx.strokeRect(_tx + 0.5, _ty + 0.5, _tw - 1, _ch - 1);
                        }
                        ctx.fillStyle = _isLight ? 'rgba(30, 60, 110, 0.95)' : 'rgba(210, 228, 255, 0.95)';
                        ctx.textAlign = 'left';
                        ctx.textBaseline = 'middle';
                        ctx.fillText(_tpsTxt, _tx + 5, _ty + _ch / 2 + 0.5);
                        ctx.restore();
                    }
                }

                // ===== 【新增】绘制流水线连线（pipeline-curve）：小地图上也能看到工程图连线 =====
                try {
                    var _plSvg = document.getElementById('kiteCurveSvg');
                    if (_plSvg) {
                        var _plPaths = _plSvg.querySelectorAll('path.pipeline-curve');
                        ctx.strokeStyle = 'rgba(79, 156, 255, 0.85)';
                        ctx.lineWidth = 1.5;
                        ctx.setLineDash([2, 1]);
                        _plPaths.forEach(function(path) {
                            var f = path._fromEl, t = path._toEl;
                            // 兼容旧连线（无元素引用缓存）：按 id 找
                            if (!f) f = document.getElementById(path.dataset.from);
                            if (!t) t = document.getElementById(path.dataset.to);
                            if (!f || !t || !f.isConnected || !t.isConnected) return;
                            var fa = { x: f.offsetLeft + f.offsetWidth, y: f.offsetTop + f.offsetHeight / 2 };
                            var ta = { x: t.offsetLeft, y: t.offsetTop + t.offsetHeight / 2 };
                            var m1 = w2m(fa.x, fa.y), m2 = w2m(ta.x, ta.y);
                            // 与主画布一致的贝塞尔走向（简化为二次曲线即可辨识）
                            ctx.beginPath();
                            ctx.moveTo(m1.x, m1.y);
                            var mx = (m1.x + m2.x) / 2;
                            ctx.bezierCurveTo(mx, m1.y, mx, m2.y, m2.x, m2.y);
                            ctx.stroke();
                            // 终点小箭头（三角）
                            ctx.setLineDash([]);
                            ctx.beginPath();
                            ctx.moveTo(m2.x, m2.y);
                            ctx.lineTo(m2.x - 7, m2.y - 4.5);
                            ctx.lineTo(m2.x - 7, m2.y + 4.5);
                            ctx.closePath();
                            ctx.fillStyle = 'rgba(79, 156, 255, 0.95)';
                            ctx.lineWidth = 1.2;
                            ctx.strokeStyle = 'rgba(0, 0, 0, 0.55)';
                            ctx.stroke();
                            ctx.fill();
                            ctx.setLineDash([2, 1]);
                        });
                        ctx.setLineDash([]);
                    }
                } catch (e) {}

                // ===== 【新增】绘制 FlowGlam 流程图连线（.fg-edge-base）：小地图上显示流程图的线 =====
                try {
                    var _fgEdges = mediaRoot.querySelectorAll('.fg-layer path.fg-edge-base');
                    if (!_fgEdges.length) _fgEdges = document.querySelectorAll('.fg-layer path.fg-edge-base');
                    if (_fgEdges.length) {
                        ctx.strokeStyle = 'rgba(255, 150, 50, 0.9)';
                        ctx.lineWidth = 1.2;
                        ctx.setLineDash([]);
                        _fgEdges.forEach(function(p) {
                            var d = p.getAttribute('d');
                            if (!d) return;
                            // 解析 d："M x y C x y, x y, x y" —— 取起终点与两个控制点
                            var nums = d.match(/-?\d+(?:\.\d+)?/g);
                            if (!nums || nums.length < 8) return;
                            var pts = [];
                            for (var i = 0; i < 8; i += 2) pts.push(w2m(parseFloat(nums[i]), parseFloat(nums[i + 1])));
                            ctx.beginPath();
                            ctx.moveTo(pts[0].x, pts[0].y);
                            ctx.bezierCurveTo(pts[1].x, pts[1].y, pts[2].x, pts[2].y, pts[3].x, pts[3].y);
                            ctx.stroke();
                            // 【新增】终点方向箭头（与主画布流程图连线方向一致）：取末控制点→终点向量
                            var _fa = Math.atan2(pts[3].y - pts[2].y, pts[3].x - pts[2].x), _fhl = 13;
                            ctx.beginPath();
                            ctx.moveTo(pts[3].x, pts[3].y);
                            ctx.lineTo(pts[3].x - _fhl * Math.cos(_fa - 0.45), pts[3].y - _fhl * Math.sin(_fa - 0.45));
                            ctx.lineTo(pts[3].x - _fhl * Math.cos(_fa + 0.45), pts[3].y - _fhl * Math.sin(_fa + 0.45));
                            ctx.closePath();
                            ctx.fillStyle = 'rgba(255, 150, 50, 0.9)';
                            ctx.lineWidth = 1.2;
                            ctx.strokeStyle = 'rgba(0, 0, 0, 0.55)';
                            ctx.stroke();
                            ctx.fill();
                        });
                    }
                } catch (e) {}

                // ===== 【新增】绘制审核员方向箭头（.zf-verify-arrow）：小地图上显示原对话↔审核员的箭头 =====
                try {
                    if (window.ZFVerifyArrow && typeof ZFVerifyArrow.getPairs === 'function') {
                        var _vaPairs = ZFVerifyArrow.getPairs();
                        // 用聊天框 id 反查已收集的 box（与上方画框共用 boxes 数组）
                        var _findById = function (cid) {
                            for (var bi = 0; bi < boxes.length; bi++) {
                                var _b = boxes[bi];
                                if (_b.chat && _b.chat.id === cid) return _b;
                                if (_b.el && _b.el.dataset && _b.el.dataset.chatId === cid) return _b;
                            }
                            return null;
                        };
                        _vaPairs.forEach(function (p) {
                            var fb = _findById(p.srcId), tb = _findById(p.qcId);
                            if (!fb || !tb) return;
                            // 起终点均为两框中心（世界坐标 → 小地图坐标）
                            var s = w2m(fb.x + (fb.w || 0) / 2, fb.y + (fb.h || 0) / 2);
                            var e = w2m(tb.x + (tb.w || 0) / 2, tb.y + (tb.h || 0) / 2);
                            // 方向：toQC = 原对话→审核员；toSrc = 反向
                            if (p.state === 'toSrc') { var tmp = s; s = e; e = tmp; }
                            // 【v2】按审核状态上色：pending/reviewing=青、revising=橙、passed=绿、failed=灰
                            var _vaColor = 'rgba(0, 229, 255, 0.9)';
                            if (p.status === 'revising') _vaColor = 'rgba(255, 171, 64, 0.9)';
                            else if (p.status === 'passed') _vaColor = 'rgba(0, 230, 118, 0.9)';
                            else if (p.status === 'failed') _vaColor = 'rgba(158, 158, 158, 0.7)';
                            // 进行中状态（pending/reviewing）用虚线流动感
                            ctx.strokeStyle = _vaColor;
                            ctx.lineWidth = 2;
                            ctx.setLineDash((p.status === 'pending' || p.status === 'reviewing') ? [6, 4] : []);
                            ctx.beginPath();
                            ctx.moveTo(s.x, s.y);
                            ctx.lineTo(e.x, e.y);
                            ctx.stroke();
                            // 终点三角箭头（随方向实时反转）
                            var ang = Math.atan2(e.y - s.y, e.x - s.x);
                            var hl = 13;
                            ctx.beginPath();
                            ctx.moveTo(e.x, e.y);
                            ctx.lineTo(e.x - hl * Math.cos(ang - 0.45), e.y - hl * Math.sin(ang - 0.45));
                            ctx.lineTo(e.x - hl * Math.cos(ang + 0.45), e.y - hl * Math.sin(ang + 0.45));
                            ctx.closePath();
                            ctx.fillStyle = _vaColor;
                            ctx.lineWidth = 1.2;
                            ctx.strokeStyle = 'rgba(0, 0, 0, 0.55)';
                            ctx.stroke();
                            ctx.fill();
                            // 【v3】连线中点状态文字胶囊
                            var _vaLabel = ({ pending: '审核中', reviewing: '复审中', revising: '待修改', modified: '修改完成', passed: '审核完成', failed: '已失效' })[p.status];
                            if (_vaLabel && view.s > 0.15) {
                                var mx = (s.x + e.x) / 2, my = (s.y + e.y) / 2;
                                ctx.font = '10px sans-serif';
                                var tw = ctx.measureText(_vaLabel).width;
                                ctx.fillStyle = 'rgba(235, 242, 255, 0.88)'; /* 【v34 文字统一/验证流胶囊】 */
                                ctx.beginPath();
                                if (ctx.roundRect) ctx.roundRect(mx - tw / 2 - 6, my - 9, tw + 12, 16, 8); else ctx.rect(mx - tw / 2 - 6, my - 9, tw + 12, 16);
                                ctx.fill();
                                ctx.strokeStyle = 'rgba(70, 110, 170, 0.4)'; ctx.lineWidth = 1; ctx.stroke();
                                ctx.fillStyle = 'rgba(24, 34, 58, 0.96)'; /* 状态色仍由连线本身表达 */
                                ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
                                ctx.fillText(_vaLabel, mx, my);
                                ctx.textAlign = 'left'; ctx.textBaseline = 'alphabetic';
                            }
                        });
                    }
                } catch (e) {}

                // ===== 【新增】绘制策划师紫色方向箭头（.zf-thinker-arrow）：原对话↔策划师 =====
                try {
                    if (window.ZFThinkerArrow && typeof ZFThinkerArrow.getPairs === 'function') {
                        var _tkPairs = ZFThinkerArrow.getPairs();
                        var _tkFindById = function (cid) {
                            for (var bi = 0; bi < boxes.length; bi++) {
                                var _b = boxes[bi];
                                if (_b.chat && _b.chat.id === cid) return _b;
                                if (_b.el && _b.el.dataset && _b.el.dataset.chatId === cid) return _b;
                            }
                            return null;
                        };
                        _tkPairs.forEach(function (p) {
                            var fb = _tkFindById(p.srcId), tb = _tkFindById(p.tkId);
                            if (!fb || !tb) return;
                            var s = w2m(fb.x + (fb.w || 0) / 2, fb.y + (fb.h || 0) / 2);
                            var e = w2m(tb.x + (tb.w || 0) / 2, tb.y + (tb.h || 0) / 2);
                            if (p.state === 'toSrc') { var tmp = s; s = e; e = tmp; }
                            // 状态上色：pending=紫、clarified=紫罗兰、applied/done=绿、failed=灰
                            var _tkColor = 'rgba(179, 136, 255, 0.9)';
                            if (p.status === 'clarified') _tkColor = 'rgba(124, 77, 255, 0.95)';
                            else if (p.status === 'applied') _tkColor = 'rgba(0, 230, 118, 0.9)';
                            else if (p.status === 'done') _tkColor = 'rgba(0, 230, 118, 0.9)';
                            else if (p.status === 'failed') _tkColor = 'rgba(158, 158, 158, 0.7)';
                            ctx.strokeStyle = _tkColor;
                            ctx.lineWidth = 2;
                            ctx.setLineDash(p.status === 'pending' ? [6, 4] : []);
                            ctx.beginPath();
                            ctx.moveTo(s.x, s.y);
                            ctx.lineTo(e.x, e.y);
                            ctx.stroke();
                            var ang = Math.atan2(e.y - s.y, e.x - s.x);
                            var hl = 13;
                            ctx.beginPath();
                            ctx.moveTo(e.x, e.y);
                            ctx.lineTo(e.x - hl * Math.cos(ang - 0.45), e.y - hl * Math.sin(ang - 0.45));
                            ctx.lineTo(e.x - hl * Math.cos(ang + 0.45), e.y - hl * Math.sin(ang + 0.45));
                            ctx.closePath();
                            ctx.fillStyle = _tkColor;
                            ctx.lineWidth = 1.2;
                            ctx.strokeStyle = 'rgba(0, 0, 0, 0.55)';
                            ctx.stroke();
                            ctx.fill();
                            // 【v4】策划师连线中点状态文字胶囊
                            var _tkLabel = ({ pending: '策划中', clarifying: '策划中', clarified: '已策划', applied: '已回注', done: '策划完成', modified: '修改完成', failed: '已失效' })[p.status];
                            if (_tkLabel && view.s > 0.15) {
                                var _tmx = (s.x + e.x) / 2, _tmy = (s.y + e.y) / 2;
                                ctx.font = '10px sans-serif';
                                var _ttw = ctx.measureText(_tkLabel).width;
                                ctx.fillStyle = 'rgba(235, 242, 255, 0.88)'; /* 【v34 文字统一/渐变升级】胶囊底统一浅玻璃 */
                                ctx.beginPath();
                                if (ctx.roundRect) ctx.roundRect(_tmx - _ttw / 2 - 6, _tmy - 9, _ttw + 12, 16, 8); else ctx.rect(_tmx - _ttw / 2 - 6, _tmy - 9, _ttw + 12, 16);
                                ctx.fill();
                                ctx.strokeStyle = 'rgba(70, 110, 170, 0.4)'; ctx.lineWidth = 1; ctx.stroke(); /* 统一细描边 */
                                ctx.fillStyle = 'rgba(24, 34, 58, 0.96)'; /* 文字统一深蓝 */
                                ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
                                ctx.fillText(_tkLabel, _tmx, _tmy);
                                ctx.textAlign = 'left'; ctx.textBaseline = 'alphabetic';
                            }
                        });
                    }
                } catch (e) {}

                // ===== 【新增】绘制总结师琥珀色方向箭头（ZFSummarizerArrow）：原对话↔总结师 =====
                try {
                    if (window.ZFSummarizerArrow && typeof ZFSummarizerArrow.getPairs === 'function') {
                        var _smPairs = ZFSummarizerArrow.getPairs();
                        var _smFindById = function (cid) {
                            for (var bi = 0; bi < boxes.length; bi++) {
                                var _b = boxes[bi];
                                if (_b.chat && _b.chat.id === cid) return _b;
                                if (_b.el && _b.el.dataset && _b.el.dataset.chatId === cid) return _b;
                            }
                            return null;
                        };
                        _smPairs.forEach(function (p) {
                            var fb = _smFindById(p.srcId), tb = _smFindById(p.tkId);
                            if (!fb || !tb) return;
                            var s = w2m(fb.x + (fb.w || 0) / 2, fb.y + (fb.h || 0) / 2);
                            var e = w2m(tb.x + (tb.w || 0) / 2, tb.y + (tb.h || 0) / 2);
                            if (p.state === 'toSrc') { var tmp = s; s = e; e = tmp; }
                            // 状态上色：pending/clarified=琥珀、done/applied=绿、failed=灰
                            var _smColor = 'rgba(255, 179, 0, 0.9)';
                            if (p.status === 'clarified') _smColor = 'rgba(255, 143, 0, 0.95)';
                            else if (p.status === 'applied' || p.status === 'done' || p.status === 'modified') _smColor = 'rgba(0, 230, 118, 0.9)';
                            else if (p.status === 'failed') _smColor = 'rgba(158, 158, 158, 0.7)';
                            ctx.strokeStyle = _smColor;
                            ctx.lineWidth = 2;
                            ctx.setLineDash(p.status === 'pending' ? [6, 4] : []);
                            ctx.beginPath();
                            ctx.moveTo(s.x, s.y);
                            ctx.lineTo(e.x, e.y);
                            ctx.stroke();
                            var ang = Math.atan2(e.y - s.y, e.x - s.x);
                            var hl = 13;
                            ctx.beginPath();
                            ctx.moveTo(e.x, e.y);
                            ctx.lineTo(e.x - hl * Math.cos(ang - 0.45), e.y - hl * Math.sin(ang - 0.45));
                            ctx.lineTo(e.x - hl * Math.cos(ang + 0.45), e.y - hl * Math.sin(ang + 0.45));
                            ctx.closePath();
                            ctx.fillStyle = _smColor;
                            ctx.lineWidth = 1.2;
                            ctx.strokeStyle = 'rgba(0, 0, 0, 0.55)';
                            ctx.stroke();
                            ctx.fill();
                            // 总结师连线中点状态文字胶囊
                            var _smLabel = ({ pending: '总结中', clarified: '已总结', done: '总结完成', applied: '已沉淀', modified: '修改完成', failed: '已失效' })[p.status];
                            if (_smLabel && view.s > 0.15) {
                                var _sx = (s.x + e.x) / 2, _sy = (s.y + e.y) / 2;
                                ctx.font = '10px sans-serif';
                                var _stw = ctx.measureText(_smLabel).width;
                                ctx.fillStyle = 'rgba(235, 242, 255, 0.88)'; /* 【v34 文字统一/渐变升级】 */
                                ctx.beginPath();
                                if (ctx.roundRect) ctx.roundRect(_sx - _stw / 2 - 6, _sy - 9, _stw + 12, 16, 8); else ctx.rect(_sx - _stw / 2 - 6, _sy - 9, _stw + 12, 16);
                                ctx.fill();
                                ctx.strokeStyle = 'rgba(70, 110, 170, 0.4)'; ctx.lineWidth = 1; ctx.stroke();
                                ctx.fillStyle = 'rgba(24, 34, 58, 0.96)';
                                ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
                                ctx.fillText(_smLabel, _sx, _sy);
                                ctx.textAlign = 'left'; ctx.textBaseline = 'alphabetic';
                            }
                        });
                    }
                } catch (e) {}

                // ===== 【新增】绘制施工队橙色方向箭头（ZFRaceArrow）：原对话↔施工队窗 =====
                try {
                    if (window.ZFRaceArrow && typeof ZFRaceArrow.getPairs === 'function') {
                        var _rcFindById = function (cid) {
                            for (var bi = 0; bi < boxes.length; bi++) {
                                var _b = boxes[bi];
                                if (_b.chat && _b.chat.id === cid) return _b;
                                if (_b.el && _b.el.dataset && _b.el.dataset.chatId === cid) return _b;
                            }
                            return null;
                        };
                        (ZFRaceArrow.getPairs() || []).forEach(function (p) {
                            if (!p || p.dead) return;
                            var fb = _rcFindById(p.srcId), tb = _rcFindById(p.raceId);
                            if (!fb || !tb) return;
                            var s = w2m(fb.x + (fb.w || 0) / 2, fb.y + (fb.h || 0) / 2);
                            var e = w2m(tb.x + (tb.w || 0) / 2, tb.y + (tb.h || 0) / 2);
                            if (p.state === 'toSrc') { var tmp = s; s = e; e = tmp; }
                            var _rcColor = p.state === 'construction' ? 'rgba(255, 152, 0, 0.9)' : 'rgba(0, 230, 118, 0.9)';
                            ctx.strokeStyle = _rcColor;
                            ctx.lineWidth = 2;
                            ctx.setLineDash(p.state === 'construction' ? [6, 4] : []);
                            ctx.beginPath();
                            ctx.moveTo(s.x, s.y);
                            ctx.lineTo(e.x, e.y);
                            ctx.stroke();
                            ctx.setLineDash([]);
                            var ang = Math.atan2(e.y - s.y, e.x - s.x);
                            var hl = 13;
                            ctx.beginPath();
                            ctx.moveTo(e.x, e.y);
                            ctx.lineTo(e.x - hl * Math.cos(ang - 0.45), e.y - hl * Math.sin(ang - 0.45));
                            ctx.lineTo(e.x - hl * Math.cos(ang + 0.45), e.y - hl * Math.sin(ang + 0.45));
                            ctx.closePath();
                            ctx.fillStyle = _rcColor;
                            ctx.lineWidth = 1.2;
                            ctx.strokeStyle = 'rgba(0, 0, 0, 0.55)';
                            ctx.stroke();
                            ctx.fill();
                            var _rcLabel = p.state === 'construction' ? '施工中' : '施工完成';
                            if (view.s > 0.15) {
                                var _rx = (s.x + e.x) / 2, _ry = (s.y + e.y) / 2;
                                ctx.font = '10px sans-serif';
                                var _rw = ctx.measureText(_rcLabel).width;
                                ctx.fillStyle = 'rgba(235, 242, 255, 0.88)'; /* 【v34 文字统一/渐变升级】 */
                                ctx.beginPath();
                                if (ctx.roundRect) ctx.roundRect(_rx - _rw / 2 - 6, _ry - 9, _rw + 12, 16, 8); else ctx.rect(_rx - _rw / 2 - 6, _ry - 9, _rw + 12, 16);
                                ctx.fill();
                                ctx.strokeStyle = 'rgba(70, 110, 170, 0.4)'; ctx.lineWidth = 1; ctx.stroke();
                                ctx.fillStyle = 'rgba(24, 34, 58, 0.96)';
                                ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
                                ctx.fillText(_rcLabel, _rx, _ry);
                                ctx.textAlign = 'left'; ctx.textBaseline = 'alphabetic';
                            }
                        });
                    }
                } catch (e) {}

                // ===== 【新增·2026-11-28】绘制协作师方向箭头（ZFArrow kind=collab-sub）：原对话↔协作师窗 =====
                // 用户报障：主画布有协作师小箭头（collab.js v4.4），i导航此前没画这一段 → 导航里
                // 协作师与主对话孤立无连线。样式对齐施工队段：组色虚线 + 三角箭头 + 状态标签。
                try {
                    if (window.ZFArrow && typeof ZFArrow.all === 'function') {
                        var _cbFindById = function (cid) {
                            for (var bi = 0; bi < boxes.length; bi++) {
                                var _b = boxes[bi];
                                if (_b.chat && String(_b.chat.id) === String(cid)) return _b;
                                if (_b.el && _b.el.dataset && String(_b.el.dataset.chatId) === String(cid)) return _b;
                            }
                            return null;
                        };
                        var _cbHue = window.ZFCollabHUE || {};
                        (ZFArrow.all() || []).forEach(function (p) {
                            if (!p || p.kind !== 'collab-sub' || p.dead) return;
                            var fb = _cbFindById(p.srcId), tb = _cbFindById(p.dstId);
                            if (!fb || !tb) return;
                            var s = w2m(fb.x + (fb.w || 0) / 2, fb.y + (fb.h || 0) / 2);
                            var e = w2m(tb.x + (tb.w || 0) / 2, tb.y + (tb.h || 0) / 2);
                            if (p.state === 'toSrc') { var tmp = s; s = e; e = tmp; }
                            var _cc = null;
                            try { _cc = (tb.chat && tb.chat._collabCodename) || (tb.el && tb.el.dataset && tb.el.dataset.collabCode) || null; } catch (eC) {}
                            var _hue = _cc ? (_cbHue[_cc] != null ? _cbHue[_cc] : 210) : 210;
                            var _cbColor = p.status === 'replied' ? 'rgba(0, 230, 118, 0.9)' : (p.status === 'failed' ? 'rgba(158, 158, 158, 0.9)' : 'hsla(' + _hue + ', 80%, 60%, 0.9)');
                            ctx.strokeStyle = _cbColor;
                            ctx.lineWidth = 1.6;
                            ctx.setLineDash(p.status === 'replied' ? [] : [6, 4]);
                            ctx.beginPath();
                            ctx.moveTo(s.x, s.y);
                            ctx.lineTo(e.x, e.y);
                            ctx.stroke();
                            ctx.setLineDash([]);
                            var _cbAng = Math.atan2(e.y - s.y, e.x - s.x);
                            var _cbHl = 10;
                            ctx.beginPath();
                            ctx.moveTo(e.x, e.y);
                            ctx.lineTo(e.x - _cbHl * Math.cos(_cbAng - 0.45), e.y - _cbHl * Math.sin(_cbAng - 0.45));
                            ctx.lineTo(e.x - _cbHl * Math.cos(_cbAng + 0.45), e.y - _cbHl * Math.sin(_cbAng + 0.45));
                            ctx.closePath();
                            ctx.fillStyle = _cbColor;
                            ctx.lineWidth = 1.2;
                            ctx.strokeStyle = 'rgba(0, 0, 0, 0.55)';
                            ctx.stroke();
                            ctx.fill();
                            var _cbLabel = (p.status === 'replied' ? '已回复' : (p.status === 'failed' ? '已失效' : '协作中'));
                            if (view.s > 0.15) {
                                var _cbLx = (s.x + e.x) / 2, _cbLy = (s.y + e.y) / 2;
                                ctx.font = '10px sans-serif';
                                var _cbLw = ctx.measureText(_cbLabel).width;
                                ctx.fillStyle = 'rgba(235, 242, 255, 0.88)'; /* 【v34 文字统一/渐变升级】 */
                                ctx.beginPath();
                                if (ctx.roundRect) ctx.roundRect(_cbLx - _cbLw / 2 - 6, _cbLy - 9, _cbLw + 12, 16, 8); else ctx.rect(_cbLx - _cbLw / 2 - 6, _cbLy - 9, _cbLw + 12, 16);
                                ctx.fill();
                                ctx.strokeStyle = 'rgba(70, 110, 170, 0.4)'; ctx.lineWidth = 1; ctx.stroke();
                                ctx.fillStyle = 'rgba(24, 34, 58, 0.96)';
                                ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
                                ctx.fillText(_cbLabel, _cbLx, _cbLy);
                                ctx.textAlign = 'left'; ctx.textBaseline = 'alphabetic';
                            }
                        });
                    }
                } catch (e) {}

                // 绘制当前视口矩形（黄色虚线框）
                var vp1 = w2m(vpMinX, vpMinY);
                var vp2 = w2m(vpMaxX, vpMaxY);
                var vpW = vp2.x - vp1.x;
                var vpH = vp2.y - vp1.y;
                ctx.strokeStyle = 'rgba(255, 200, 80, 0.8)';
                ctx.lineWidth = 1;
                ctx.setLineDash([3, 2]);
                ctx.strokeRect(vp1.x, vp1.y, vpW, vpH);
                ctx.setLineDash([]);
                ctx.fillStyle = 'rgba(255, 200, 80, 0.06)';
                ctx.fillRect(vp1.x, vp1.y, vpW, vpH);


            }

            // 【提速】外部调用（画布平移/排列/流程图等）统一走 100ms 节流 + rAF 合并：
            // 连续平移时小地图最多 10fps 重绘，平移单帧省下 ~8ms；水动画循环松手后自行补帧
            self._minimapDraw = function(_force) {
                var _nowD = Date.now();
                if (!_force && self._mmDrawLast && _nowD - self._mmDrawLast < 100) {
                    if (self._mmDrawTimer) return;
                    self._mmDrawTimer = setTimeout(function() {
                        self._mmDrawTimer = null;
                        self._mmDrawLast = Date.now();
                        var _pfM = (window.Perf ? performance.now() : 0); // 【P1-4 埋点 策划案 20261122】
                        drawMinimap();
                        if (window.Perf && _pfM) Perf.mark('小地图:drawMinimap', _pfM);
                    }, 100 - (_nowD - self._mmDrawLast));
                    return;
                }
                self._mmDrawLast = _nowD;
                var _pfD = (window.Perf ? performance.now() : 0);
                drawMinimap();
                if (window.Perf && _pfD) Perf.mark('小地图:drawMinimap', _pfD);
            };

            // 【拖拽注水晃】供 app-canvas.js 拖拽/飞行动画每帧调用：
            // 传入视口水平平移速度(px/s)，直接注入每块的晃动速度，与 drawMinimap 内部的
            // view.x 差分驱动同源叠加；同时延长水动画循环，保证晃动能自然衰减到停止
            self._minimapSloshKick = function(_vx) {
                if (typeof _vx !== 'number' || !isFinite(_vx)) return;
                _dvxOverride = Math.max(-3000, Math.min(3000, _vx));
                var _wNow = Date.now();
                if (_wNow > _waterRafUntil) _waterRafUntil = _wNow + 150;
                _startWaterAnimLoop(self);
            };

            // 【拖拽注水晃】供 app-canvas.js 拖拽/飞行动画每帧调用：
            // 传入视口水平平移速度(px/s)，直接注入每块的晃动速度，与 drawMinimap 内部的
            // view.x 差分驱动同源叠加；同时延长水动画循环，保证晃动能自然衰减到停止

            self.updateMinimap = function() {
                // 【导航地图开关】用户关闭导航地图（body.zf-minimap-off，由进化树舱旁按钮控制）
                // 时直接跳过重绘，省掉每帧遍历/绘制开销；重新开启时该模块会再调一次本函数补绘。
                try { if (document.body.classList.contains('zf-minimap-off')) return; } catch (e0) {}
                // 【防死循环】整理模式激活时跳过主小地图重绘，避免与整理面板渲染互相触发形成回环
                try {
                    if (false) return; // 【2026-11 旧整理面板废弃】原 MinimapOrganize.isActive() 防回环检查恒 false
                } catch (e) {}
                // 走节流入口，避免高频 rAF 长任务（每帧重绘 >100ms 会触发浏览器 Violation 提示）
                self._minimapDraw();
            };

            // 定时刷新（4秒），捕获 isSending/queue/error 等状态变化
            // 【FPS攻坚·二批 2026-12-05 alpha】2s→4s + 页面隐藏跳过 + FpsGuard 低帧自动降级联动：
            // 原定时器每 2s 全量重绘小地图（遍历全部画布节点），窗多实例叠加时开销显著。
            // 动态变化已有节点变更 MO（300ms 跟随）覆盖，定时只兜底。
            if (self._minimapStatusTimer) clearInterval(self._minimapStatusTimer);
            self._minimapStatusTimer = setInterval(function() {
                if (document.hidden) return;
                if (window.FpsGuard && !window.FpsGuard.allow('minimap')) return;
                self.updateMinimap();
            }, 4000);

            // 【v12 修复】工作台抽屉开合/对话框拖动时虚拟框实时跟随：
            // 监听画布容器内 class/style/结构变化（抽屉 .open 切换、节点 left/top 改变），
            // 节流 120ms 触发一次重绘，避免虚拟框滞留旧位置 2 秒才刷新。
            if (!window.__zfMinimapFollowMo) {
                window.__zfMinimapFollowMo = true;
                var _followT = null;
                var _scheduleFollow = function() {
                    if (_followT) return;
                    _followT = setTimeout(function() {
                        _followT = null;
                        try { self.updateMinimap(true); } catch (e) {}
                    }, 120);
                };
                /* 【策划案 20261123 #13】观察范围收窄 + 回调过滤。原写法 canvasContainer / canvas 两个 id 页面里都不存在，
                   实际回落到 document.body：全页面任何 class/style/子节点变化（提示条、面板、顶栏、专注界面、流式
                   追加的消息节点、进度条宽度）都会在 120ms 后触发一次小地图全量重绘，app-canvas 里「拖拽期间跳过
                   小地图重绘」的优化被架空。现：
                   · 目标取 #canvasArea（风筝节点根也挂在它下面），页面其余部分不再进来；
                   · 容器自身的 style = 摄像机 transform（平移/缩放）→ 跳过，走 app-canvas 的专用节流路径；
                   · 对话框内部元素的 style（进度条/气泡/滚动按钮）→ 跳过，不影响小地图布局；
                   · 结构变化只有「增删了画布节点」才算，消息追加不算。 */
                var _followTarget = document.getElementById('canvasArea')
                    || document.getElementById('canvasContent')
                    || document.body;
                var _contentEl = document.getElementById('canvasContent');
                var _NODE_SEL = '.chatbox,.kite-node,.fg-node,.browser-node,.engine-node,.video-node,.pres-node';
                var _mo = new MutationObserver(function (muts) {
                    for (var i = 0; i < muts.length; i++) {
                        var m = muts[i];
                        if (m.type === 'attributes') {
                            if (m.attributeName !== 'class' && m.attributeName !== 'style') continue;
                            if (m.target === _contentEl) continue;
                            /* 只看画布节点自身及其内部：#canvasArea 下还挂着小地图、背景特效层等非节点层，它们自己的
                               类名/样式变化与画布布局无关；尤其是小地图绘制时会改自己的类名，放进来会形成
                               「绘制 → 变更 → 再绘制」的自触发回环（实测：追加消息后唯一的触发记录就是 #minimap 的 class 变化） */
                            if (m.target.id === 'minimap' || (m.target.closest && m.target.closest('#minimap'))) continue;
                            if (!(m.target.matches && (m.target.matches(_NODE_SEL) || m.target.closest(_NODE_SEL)))) continue;
                            if (m.attributeName === 'style' && !m.target.matches(_NODE_SEL) &&
                                m.target.closest && m.target.closest('.chatbox')) continue;
                        } else {
                            var hit = (m.target === _contentEl); // 对话窗增删/搬移（容器的直接子节点）
                            for (var k = 0; k < 2 && !hit; k++) {
                                var arr = k ? m.removedNodes : m.addedNodes;
                                for (var j = 0; j < arr.length; j++) {
                                    var nd = arr[j];
                                    if (nd.nodeType !== 1) continue;
                                    try { if (nd.matches(_NODE_SEL) || nd.querySelector(_NODE_SEL)) { hit = true; break; } } catch (eN) { hit = true; }
                                }
                            }
                            if (!hit) continue;
                        }
                        _scheduleFollow();
                        break;
                    }
                });
                _mo.observe(_followTarget, {
                    attributes: true,
                    attributeFilter: ['class', 'style'],
                    subtree: true,
                    childList: true
                });
            }

            self.minimapFitAll = function() {
                var boxes = [];
                // 【2026 修复】与 drawMinimap 同步：以 DOM 为准收集，避免数组脱节导致漏算
                var _fitRoot = document.getElementById('canvasContent') || document.getElementById('canvasArea');
                if (_fitRoot) {
                    _fitRoot.querySelectorAll('.chatbox').forEach(function(el) {
                        if (el && el.isConnected && el.offsetWidth > 0 && el.offsetHeight > 0) {
                            boxes.push({
                                x: el.offsetLeft,
                                y: el.offsetTop,
                                w: el.offsetWidth,
                                h: el.offsetHeight
                            });
                        }
                    });
                }
                if (boxes.length === 0) return;

                var minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
                boxes.forEach(function(b) {
                    if (b.x < minX) minX = b.x;
                    if (b.y < minY) minY = b.y;
                    if (b.x + b.w > maxX) maxX = b.x + b.w;
                    if (b.y + b.h > maxY) maxY = b.y + b.h;
                });
                var cx = (minX + maxX) / 2;
                var cy = (minY + maxY) / 2;

                var area = document.getElementById('canvasArea');
                var vw = area.clientWidth, vh = area.clientHeight;
                var scale = 1; // 强制 100%，不缩放

                var tx = vw / 2 - cx * scale;
                var ty = vh / 2 - cy * scale;
                self.canvasSetView(tx, ty, scale, true);
                self.updateMinimap();
            };

            // 初始绘制
            setTimeout(function() { self.updateMinimap(); }, 200);
        },
});

// ======================================================================
// 【中键拖拽节点 + 导航面板 resize】v1
// 1. 小地图中键按住节点方块→拖拽真实对话框（rAF 节流，实时跟随）
// 2. 中键点空白→取消当前选中
// 3. （已移除）面板左上角 resize 热区——导航缩略图固定尺寸，不再支持缩放
// ======================================================================
(function() {
    'use strict';
    if (window.__zfMinimapMiddleDrag) return;
    window.__zfMinimapMiddleDrag = true;

    // 等待 minimap 初始化完成
    var _tries = 0;
    var _timer = setInterval(function() {
        _tries++;
        var panel = document.getElementById('minimap');
        var canvas = document.getElementById('minimapCanvas');
        if (panel && canvas) { clearInterval(_timer); _boot(panel, canvas); }
        else if (_tries > 100) clearInterval(_timer);
    }, 300);

    function _boot(panel, canvas) {
        // ---------- 中键拖拽 ----------
        var mDrag = null; // {chat, startX, startY, origL, origT, raf, pendingX, pendingY, moved}

        function _pickChat(e) {
            // 借用渲染层 self._minimapBounds（updateMinimap 每帧写入）做几何反查
            var app = window.App;
            if (!app || !app.chatBoxes) return null;
            var b = app._minimapBounds;
            if (!b) return null;
            var rect = canvas.getBoundingClientRect();
            var mx = e.clientX - rect.left, my = e.clientY - rect.top;
            var w = canvas.clientWidth, h = canvas.clientHeight;
            var worldW = Math.max(1, b.maxX - b.minX), worldH = Math.max(1, b.maxY - b.minY);
            var s = Math.min(w / worldW, h / worldH);
            var offsetX = (w - worldW * s) / 2, offsetY = (h - worldH * s) / 2;
            for (var i = app.chatBoxes.length - 1; i >= 0; i--) {
                var c = app.chatBoxes[i];
                if (!c || !c.el) continue;
                var cx = (c.el.offsetLeft - b.minX) * s + offsetX;
                var cy = (c.el.offsetTop - b.minY) * s + offsetY;
                var cw = Math.max(2, c.el.offsetWidth * s);
                var ch = Math.max(2, c.el.offsetHeight * s);
                if (mx >= cx && mx <= cx + cw && my >= cy && my <= cy + ch) return c;
            }
            return null;
        }

        canvas.addEventListener('mousedown', function(e) {
            if (e.button !== 1) return;
            e.preventDefault();
            e.stopPropagation();
            var c = _pickChat(e);
            if (!c) {
                // 空白：取消选择
                var act = document.querySelector('.chatbox.active');
                if (act) act.classList.remove('active');
                return;
            }
            var rect = canvas.getBoundingClientRect();
            mDrag = {
                chat: c,
                startX: e.clientX, startY: e.clientY,
                origL: c.el.offsetLeft, origT: c.el.offsetTop,
                moved: false, raf: 0, pendingX: 0, pendingY: 0
            };
            try { canvas.setPointerCapture && canvas.setPointerCapture(e.pointerId); } catch (err) {}
        });

        canvas.addEventListener('auxclick', function(e) { if (e.button === 1) e.preventDefault(); });

        document.addEventListener('mousemove', function(e) {
            if (!mDrag) return;
            e.preventDefault();
            var DRAG_SPEED = 1.5; // 【加速】中键拖拽移动速度 ×1.5
            var _sc = (window.App && App.canvasScale) ? (App.canvasScale() || 1) : 1; // 【修复】屏幕位移按画布缩放换算，缩放后拖拽不再偏慢/偏快
            var dx = (e.clientX - mDrag.startX) / _sc * DRAG_SPEED, dy = (e.clientY - mDrag.startY) / _sc * DRAG_SPEED;
            if (!mDrag.moved && Math.abs(dx) < 4 && Math.abs(dy) < 4) return; // 阈值
            mDrag.moved = true;
            mDrag.pendingX = mDrag.origL + dx;
            mDrag.pendingY = mDrag.origT + dy;
            if (!mDrag.raf) {
                mDrag.raf = requestAnimationFrame(function() {
                    mDrag.raf = 0;
                    if (!mDrag) return;
                    mDrag.chat.el.style.left = mDrag.pendingX + 'px';
                    mDrag.chat.el.style.top = mDrag.pendingY + 'px';
                    mDrag.chat.x = mDrag.pendingX; mDrag.chat.y = mDrag.pendingY;
                    // 【实时跟随】拖拽期间节流重绘小地图，方块跟着走不再滞后
                    var _now = performance.now();
                    if (!mDrag._lastMM || _now - mDrag._lastMM > 120) {
                        mDrag._lastMM = _now;
                        try { if (window.App && typeof App.updateMinimap === 'function') App.updateMinimap(); } catch (err) {}
                        try { if (window.App && App._updateAllNavArrows) App._updateAllNavArrows(); } catch (err) {}
                    }
                    // 【子对话实时跟随】中键拖父窗 → ZFGroupFollow 按绝对位置实时摆好整棵子树
                    // （此前只靠 2s/400ms 漂移轮询兜底，子窗滞后约 0.5s）
                    try {
                        if (window.ZFGroupFollow && typeof ZFGroupFollow.liveFollow === 'function') {
                            ZFGroupFollow.liveFollow(mDrag.chat);
                        }
                    } catch (err) {}
                });
            }
        });

        document.addEventListener('mouseup', function(e) {
            if (!mDrag) return;
            var d = mDrag; mDrag = null;
            if (d.raf) cancelAnimationFrame(d.raf);
            // 【子对话实时跟随收尾】清掉 ZFGroupFollow 的拖拽态并刷新基准，恢复轮询兜底
            try {
                if (window.ZFGroupFollow && typeof ZFGroupFollow.endLiveFollow === 'function') ZFGroupFollow.endLiveFollow();
                /* 【v1.6 中键拖拽豁免】父窗+整棵子树登记为用户拖过并作废旧偏移基准，
                   防父子偏移守恒(applyRestore)按陈旧基准回弹子窗（距离少一半根因） */
                try {
                    if (window.ZFRelativeRestore && typeof ZFRelativeRestore.markUserDraggedId === 'function') {
                        ZFRelativeRestore.markUserDraggedId(d.chat.id);
                    }
                } catch (err2) {}
            } catch (err) {}
            if (d.moved) {
                // 持久化位置
                try {
                    if (window.Store && typeof Store.saveChatBox === 'function') Store.saveChatBox(d.chat);
                } catch (err) {}
                // 刷新小地图
                try {
                    if (window.App && typeof App.updateMinimap === 'function') App.updateMinimap();
                } catch (err) {}
            }
        });

        // 【按需求移除】面板 resize 手柄：右下角导航缩略图固定尺寸，不需要缩放界面 UI 大小
        // （原 zf-minimap-resize 左上角拖拽缩放 + zf_minimap_size 记忆已整体移除）

    }
})();
