/* ============================================================
   队列拖拽排序 & 跨对话队列转移（chatbox-queue）
   - 同一对话队列内：拖拽排队项重新排序（改变下一步任务分配顺序）
   - 跨对话：拖到另一个对话窗口上方 → 目标队列追加到队尾
   - 动画：拖起倾斜浮起、飞入幽灵卡、目标对话呼吸描边、落位闪光、收到项划入
   ============================================================ */
(function () {
    'use strict';

    var state = {
        chat: null,        // 拖拽起点对话对象
        box: null,         // 拖拽起点 .chatbox
        qid: null,
        item: null,
        fromIndex: -1,
        targetBox: null,   // 当前悬停的目标对话（跨对话时）
        targetChat: null,
        ghost: null,
        ghostTick: 0,
        sourceEl: null,    // 源排队项元素
        overQueueEl: null, // 当前悬停的队列容器（同队列排序用）
        dropIndex: -1      // 同队列排序落点
    };

    function findChatByBox(box) {
        if (!window.App || !App.chatBoxes) return null;
        for (var i = 0; i < App.chatBoxes.length; i++) {
            if (App.chatBoxes[i] && App.chatBoxes[i].el === box) return App.chatBoxes[i];
        }
        return null;
    }

    function toast(msg) {
        try { if (window.App && typeof App.toast === 'function') { App.toast(msg); return; } } catch (e) {}
        try { if (typeof App !== 'undefined' && App._showQueueRelayToast) { App._showQueueRelayToast(null, msg); return; } } catch (e2) {}
        try { console.log('[QueueDrag]', msg); } catch (e3) {}
    }

    function persistChat(chat) {
        try {
            if (window.API && typeof API.updateChat === 'function') API.updateChat(chat);
            else if (typeof Store !== 'undefined' && typeof Store.addLog === 'function') Store.addLog('info', chat.id, 'queue-reorder', '队列变更(拖拽)');
        } catch (e) {}
    }

    function refreshStatusDot(chat) {
        try { if (typeof App.updateStatusDot === 'function') App.updateStatusDot(chat); } catch (e) {}
    }

    /* ================= 动画工具 ================= */

    // 飞行幽灵卡：拖拽时跟随光标的小卡片
    function makeGhost(item) {
        var preview = (item && item.text ? String(item.text) : '').substring(0, 48);
        var g = document.createElement('div');
        g.className = 'qdrag-ghost';
        var num = document.createElement('span');
        num.className = 'qdrag-ghost-num';
        num.textContent = '\u{1F4E8}';
        var txt = document.createElement('span');
        txt.className = 'qdrag-ghost-text';
        txt.textContent = preview;
        g.appendChild(num);
        g.appendChild(txt);
        document.body.appendChild(g);
        return g;
    }

    function moveGhost(x, y) {
        if (!state.ghost) return;
        // 隔帧更新（~30fps）足够顺滑且省性能
        state.ghostTick = (state.ghostTick + 1) % 2;
        if (state.ghostTick !== 0) return;
        state.ghost.style.left = x + 'px';
        state.ghost.style.top = y + 'px';
        var tilt = Math.max(-8, Math.min(8, (x - (state._lx == null ? x : state._lx)) * 0.6));
        state.ghost.style.transform = 'translate(-50%,-110%) rotate(' + tilt + 'deg)';
        state._lx = x;
    }

    function clearGhost() {
        if (!state.ghost) return;
        var g = state.ghost;
        state.ghost = null;
        state._lx = null;
        try {
            g.classList.add('qdrag-ghost-out');
            setTimeout(function () { try { g.remove(); } catch (e) {} }, 240);
        } catch (e) {}
    }

    // 目标对话呼吸描边 + 顶部横幅提示
    function markDropTarget(box, chat, on) {
        if (!box) return;
        try {
            box.classList.toggle('qdrag-drop-target', !!on);
            var bar = box.querySelector('.qdrag-target-bar');
            if (on) {
                if (!bar) {
                    bar = document.createElement('div');
                    bar.className = 'qdrag-target-bar';
                    box.appendChild(bar);
                }
                var cnt = chat && chat.queue ? chat.queue.length : 0;
                bar.textContent = '\u{1F4E8} 松手放入该队友的排队 · 当前 ' + cnt + ' 条 · 落入队尾';
            } else if (bar) {
                bar.remove();
            }
        } catch (e) {}
    }

    function clearDropTarget() {
        if (state.targetBox) {
            markDropTarget(state.targetBox, null, false);
            state.targetBox = null;
            state.targetChat = null;
        }
    }

    // 排队项落位闪光
    function flashItem(itemEl) {
        if (!itemEl) return;
        try {
            itemEl.classList.add('qdrag-land');
            setTimeout(function () { try { itemEl.classList.remove('qdrag-land'); } catch (e) {} }, 650);
        } catch (e) {}
    }

    // 跨对话落位：目标队列里新增项做划入动画（按 qid 找到 DOM）
    function animateIncoming(qid) {
        try {
            var el = document.querySelector('.chatbox-queue .queue-item[data-qid="' + qid + '"]');
            if (el) {
                el.classList.add('qdrag-incoming');
                setTimeout(function () { try { el.classList.remove('qdrag-incoming'); } catch (e) {} }, 700);
            }
        } catch (e) {}
    }

    // 对话框整体脉冲（表示接收成功）
    function pulseBox(box) {
        if (!box) return;
        try {
            box.classList.add('qdrag-pulse');
            setTimeout(function () { try { box.classList.remove('qdrag-pulse'); } catch (e) {} }, 500);
        } catch (e) {}
    }

    /* ================= 同队列排序 ================= */

    function reorderSameQueue(dragEvt) {
        var chat = state.chat, box = state.box;
        if (!chat || !box) return;
        var queueEl = box.querySelector('.chatbox-queue');
        if (!queueEl) return;
        var itemEls = queueEl.querySelectorAll('.queue-item');
        var insertBefore = null;
        for (var i = 0; i < itemEls.length; i++) {
            var r = itemEls[i].getBoundingClientRect();
            var cy = r.top + r.height / 2;
            if (dragEvt.clientY < cy) { insertBefore = itemEls[i]; break; }
        }
        var newIndex = insertBefore
            ? Array.prototype.indexOf.call(itemEls, insertBefore)
            : itemEls.length;
        // 跳过源项自身占位（源项在 DOM 中仍存在时，索引需修正）
        if (state.fromIndex > -1 && newIndex > state.fromIndex) newIndex--;
        if (newIndex === state.fromIndex || newIndex < 0) {
            // 位置没变也要重渲染（还原拖拽态样式）
            App.renderQueue(box, chat);
            return;
        }
        var moved = chat.queue.splice(state.fromIndex, 1)[0];
        chat.queue.splice(newIndex, 0, moved);
        App.renderQueue(box, chat);
        // 找到落位元素闪光
        try {
            var landed = queueEl.querySelector('.queue-item[data-qid="' + moved.id + '"]');
            flashItem(landed);
        } catch (e) {}
        persistChat(chat);
        Store.addLog('info', chat.id, 'queue-reorder', '排队顺序调整: ' + (state.fromIndex + 1) + ' -> ' + (newIndex + 1));
    }

    /* ================= 跨对话转移 ================= */

    function moveToTargetChat() {
        var srcChat = state.chat, tgtChat = state.targetChat, tgtBox = state.targetBox;
        if (!srcChat || !tgtChat || srcChat === tgtChat) return;
        var item = state.item;
        if (!item) return;

        // 1. 从源队列移除
        var idx = -1;
        for (var i = 0; i < srcChat.queue.length; i++) {
            if (srcChat.queue[i].id === item.id) { idx = i; break; }
        }
        if (idx < 0) return;
        srcChat.queue.splice(idx, 1);

        // 2. 加入目标队列队尾
        tgtChat.queue.push(item);

        // 3. 双侧重渲染
        try { App.renderQueue(state.box, srcChat); } catch (e) {}
        try { App.renderQueue(tgtBox, tgtChat); } catch (e) {}
        refreshStatusDot(srcChat);
        refreshStatusDot(tgtChat);

        // 4. 动画：目标框脉冲 + 新项划入
        pulseBox(tgtBox);
        animateIncoming(item.id);

        // 5. 持久化 + 日志 + 提示
        persistChat(srcChat);
        persistChat(tgtChat);
        try {
            Store.addLog('info', srcChat.id, 'queue-move-out', '排队消息转移至其他对话: ' + String(item.text || '').substring(0, 30));
            Store.addLog('info', tgtChat.id, 'queue-move-in', '收到来自其他对话的排队消息: ' + String(item.text || '').substring(0, 30));
        } catch (e) {}
        var tgtName = '';
        try {
            var t = tgtBox.querySelector('.chatbox-header .title');
            tgtName = t ? t.textContent.trim() : '';
        } catch (e) {}
        toast('\u{1F4E8} 已把排队任务移交给「' + (tgtName || '目标队友') + '」的队列（第 ' + tgtChat.queue.length + ' 位）');

        // 6. 目标对话空闲且没在发送 → 提示它会在当前任务完成后自动消费队列（无需打断）
    }

    // 同队列排序插入指示线
    function updateInsertIndicator(queueEl, e) {
        var ind = queueEl.querySelector('.qdrag-insert-indicator');
        if (!ind) {
            ind = document.createElement('div');
            ind.className = 'qdrag-insert-indicator';
            queueEl.appendChild(ind);
        }
        var itemEls = queueEl.querySelectorAll('.queue-item');
        var y = null;
        for (var i = 0; i < itemEls.length; i++) {
            var r = itemEls[i].getBoundingClientRect();
            if (e.clientY < r.top + r.height / 2) {
                y = (itemEls[i].offsetTop - 2) + 'px';
                break;
            }
        }
        if (y === null) {
            var last = itemEls[itemEls.length - 1];
            y = last ? (last.offsetTop + last.offsetHeight - 1) + 'px' : '14px';
        }
        ind.style.top = y;
        ind.classList.add('qdrag-ind-show');
    }

    function removeInsertIndicator() {
        document.querySelectorAll('.qdrag-insert-indicator').forEach(function (ind) {
            ind.classList.remove('qdrag-ind-show');
            setTimeout(function () { try { ind.remove(); } catch (e) {} }, 200);
        });
    }

    /* ================= DnD 事件绑定（事件委托，全局一次） ================= */

    function queueItemFromEvent(e) {
        var t = e.target;
        if (!t || !t.closest) return null;
        // 按钮不作为拖拽把手（防误触编辑/删除/接力）
        if (t.closest('.queue-edit, .queue-delete, .queue-relay, .queue-inject, .queue-save, .queue-cancel')) return null;
        var itemEl = t.closest('.queue-item');
        // 编辑态（输入框展开中）禁止拖拽，防拖丢正在编辑的内容
        if (itemEl && itemEl.querySelector('.queue-edit-input')) return null;
        return itemEl;
    }

    function onDragStart(e) {
        /* 【统一拖拽 2026-12-02·bravo 用户令】数字圆抓手专属 pointer 拖拽已移除，序号随整条
           .queue-item 走本模块原生 HTML5 拖拽（同队列排序 / 跨对话框转移），与身体行为一致。 */
        var itemEl = queueItemFromEvent(e);
        if (!itemEl) { e.preventDefault(); return; }
        var queueEl = itemEl.closest('.chatbox-queue');
        var box = itemEl.closest('.chatbox');
        if (!queueEl || !box) { e.preventDefault(); return; }
        var chat = findChatByBox(box);
        if (!chat || !chat.queue || !chat.queue.length) { e.preventDefault(); return; }

        var qid = itemEl.getAttribute('data-qid');
        var item = null, idx = -1;
        for (var i = 0; i < chat.queue.length; i++) {
            if (String(chat.queue[i].id) === String(qid)) { item = chat.queue[i]; idx = i; break; }
        }
        if (!item) { e.preventDefault(); return; }

        state.chat = chat;
        state.box = box;
        state.qid = qid;
        state.item = item;
        state.fromIndex = idx;
        state.sourceEl = itemEl;

        // 拖起动画：源项倾斜半透明（先截原生拖影，下一帧再进入拖拽态视觉）
        try {
            e.dataTransfer.setData('text/plain', 'qdrag:' + qid);
            e.dataTransfer.effectAllowed = 'move';
            e.dataTransfer.setDragImage(itemEl, 20, 12);
        } catch (err) {}
        requestAnimationFrame(function () {
            try { itemEl.classList.add('qdrag-src'); } catch (err) {}
        });
        state.ghost = makeGhost(item);
        state.ghostTick = 1; // 让紧随的 moveGhost 立即生效定位
        moveGhost(e.clientX, e.clientY);
    }

    function onDragOver(e) {
        if (!state.item) return;
        var box = e.target.closest ? e.target.closest('.chatbox') : null;
        if (!box) return;
        var isSourceBox = (box === state.box);
        var chat = findChatByBox(box);
        if (!chat) return;

        // 命中目标队列容器 → 允许同队列排序
        var queueEl = e.target.closest ? e.target.closest('.chatbox-queue') : null;
        if (queueEl && queueEl.style.display !== 'none' && isSourceBox) {
            e.preventDefault();
            e.dataTransfer.dropEffect = 'move';
            state.overQueueEl = queueEl;
            queueEl.classList.add('qdrag-over');
            updateInsertIndicator(queueEl, e);
            return;
        }

        // 跨对话：悬停在其他对话窗口上
        if (!isSourceBox) {
            e.preventDefault();
            e.dataTransfer.dropEffect = 'move';
            if (state.targetBox !== box) {
                clearDropTarget();
                state.targetBox = box;
                state.targetChat = chat;
                markDropTarget(box, chat, true);
            }
        }
    }

    function onDragLeave(e) {
        try {
            var q = e.target.closest && e.target.closest('.chatbox-queue');
            if (q && !q.contains(e.relatedTarget)) q.classList.remove('qdrag-over');
            var box = e.target.closest && e.target.closest('.chatbox');
            if (box && box === state.targetBox && !box.contains(e.relatedTarget)) {
                clearDropTarget();
            }
        } catch (err) {}
    }

    function finishDrag() {
        try {
            if (state.sourceEl) state.sourceEl.classList.remove('qdrag-src');
            document.querySelectorAll('.chatbox-queue.qdrag-over').forEach(function (q) { q.classList.remove('qdrag-over'); });
            removeInsertIndicator();
            clearDropTarget();
            clearGhost();
        } catch (e) {}
        state.chat = null;
        state.box = null;
        state.qid = null;
        state.item = null;
        state.fromIndex = -1;
        state.sourceEl = null;
        state.overQueueEl = null;
        state.dropIndex = -1;
    }

    function onDrop(e) {
        if (!state.item) return;
        var box = e.target.closest ? e.target.closest('.chatbox') : null;
        if (!box) { finishDrag(); return; }

        if (box === state.box) {
            // 同队列排序
            var queueEl = box.querySelector('.chatbox-queue');
            if (queueEl) {
                e.preventDefault();
                reorderSameQueue(e);
            }
        } else if (state.targetChat && box === state.targetBox) {
            // 跨对话转移
            e.preventDefault();
            moveToTargetChat();
        }
        finishDrag();
    }

    function onDragEnd() {
        // 拖拽被取消/落在无效区域时也要清理
        finishDrag();
    }

    function onMouseMove(e) {
        if (state.ghost) moveGhost(e.clientX, e.clientY);
    }

    function injectStyle() {
        if (document.getElementById('qdrag-style')) return;
        var st = document.createElement('style');
        st.id = 'qdrag-style';
        st.textContent = [
            '/* queue drag animations */',
            '.queue-item{transition:transform .18s ease, opacity .18s ease, box-shadow .18s ease;cursor:grab;}',
            '.queue-item:active{cursor:grabbing;}',
            '.queue-item.qdrag-src{opacity:.35;transform:scale(.96);filter:saturate(.6);}',
            '.qdrag-ghost{position:fixed;z-index:99999;display:flex;align-items:center;gap:6px;max-width:300px;',
            '  padding:6px 12px;border-radius:8px;background:linear-gradient(135deg,var(--accent,#6c8cff),#8a6cff);',
            '  color:#fff;font-size:12px;pointer-events:none;box-shadow:0 10px 30px rgba(80,100,255,.45);',
            '  transform:translate(-50%,-110%);transition:transform .08s ease-out;will-change:left,top,transform;}',
            '.qdrag-ghost-text{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}',
            '.qdrag-ghost-out{opacity:0;transform:translate(-50%,-110%) scale(.7);transition:opacity .22s ease,transform .22s ease;}',
            '.chatbox-queue.qdrag-over{outline:2px dashed var(--accent,#6c8cff);outline-offset:-2px;border-radius:8px;background:color-mix(in srgb,var(--accent,#6c8cff) 6%,transparent);}',
            '.chatbox.qdrag-drop-target{animation:qdragBreath 1.1s ease-in-out infinite;}',
            '@keyframes qdragBreath{0%,100%{box-shadow:0 0 0 0 rgba(108,140,255,0);}50%{box-shadow:0 0 0 4px rgba(108,140,255,.55),0 0 18px rgba(108,140,255,.35);}}',
            '.qdrag-target-bar{position:absolute;top:0;left:0;right:0;z-index:5;padding:5px 10px;font-size:11px;text-align:center;',
            '  background:linear-gradient(90deg,var(--accent,#6c8cff),#8a6cff);color:#fff;border-radius:8px 8px 0 0;',
            '  animation:qdragBarIn .22s ease;}',
            '@keyframes qdragBarIn{from{transform:translateY(-100%);opacity:0;}to{transform:translateY(0);opacity:1;}}',
            '.queue-item.qdrag-land{animation:qdragLand .6s ease;}',
            '@keyframes qdragLand{0%{transform:scale(1.06);box-shadow:0 0 0 3px rgba(140,255,180,.7);}60%{box-shadow:0 0 0 1px rgba(140,255,180,.4);}100%{transform:scale(1);box-shadow:none;}}',
            '.queue-item.qdrag-incoming{animation:qdragIncoming .65s cubic-bezier(.22,1,.36,1);}',
            '@keyframes qdragIncoming{0%{transform:translateX(70px);opacity:0;}55%{transform:translateX(-4px);opacity:1;}100%{transform:translateX(0);}}',
            '.chatbox.qdrag-pulse{animation:qdragPulse .5s ease;}',
            '@keyframes qdragPulse{0%{transform:scale(1);}40%{transform:scale(1.02);}100%{transform:scale(1);}}',
            '.chatbox-queue{position:relative;}',
            '.qdrag-insert-indicator{position:absolute;left:4px;right:4px;height:3px;border-radius:2px;pointer-events:none;opacity:0;',
            '  background:linear-gradient(90deg,transparent,var(--accent,#6c8cff),transparent);box-shadow:0 0 8px rgba(108,140,255,.8);transition:top .1s ease-out,opacity .15s ease;}',
            '.qdrag-insert-indicator.qdrag-ind-show{opacity:1;}'
        ].join('\n');
        document.head.appendChild(st);
    }

    function boot(retries) {
        if (document.readyState === 'loading') {
            if ((retries || 0) < 100) setTimeout(function () { boot((retries || 0) + 1); }, 200);
            return;
        }
        injectStyle();
        document.addEventListener('dragstart', onDragStart, true);
        document.addEventListener('dragover', onDragOver, true);
        document.addEventListener('dragleave', onDragLeave, true);
        document.addEventListener('drop', onDrop, true);
        document.addEventListener('dragend', onDragEnd, true);
        document.addEventListener('mousemove', onMouseMove, { passive: true });
    }

    boot(0);
})();
