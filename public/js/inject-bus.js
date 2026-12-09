// ========== inject-bus.js - 中途插话总线（schema 冻结单模块，v1.3 第11节） ==========
// 所有 inject 对象的构造/入队/消费只允许经本模块，禁止绕过。
// schema: { id, text, ts, source ('user'), refToolId (可空), injected (bool), images (可空, [{dataUrl,name}], 2026-12-03 delta 插话支持粘贴图片) }
// 优先级规则：inject 先于 whip（入队时间序）；上限 10 条，超出丢弃最旧。
// 语义位置约束：落 history 必须在当前轮 user 消息之后（push 到尾部天然满足）。
var InjectBus = {
    MAX: 10,
    _whipSchema: '（用户插话·务必响应）',

    // 入队：插话进 chat._injectQueue（内存）+ saveChatBox 持久化（防刷新丢失）
    // 【插话支持粘贴图片 2026-12-03·delta】第三参 opts.images（[{dataUrl,name}]，可空）随插话入队；
    // 队列实际只存内存（saveChatBox 白名单不含 _injectQueue），dataUrl 不会进 DB，无膨胀风险
    enqueue: function(chat, text, opts) {
        if (!chat) return null;
        if (!chat._injectQueue) chat._injectQueue = [];
        // 上限保护：超出丢最旧
        while (chat._injectQueue.length >= this.MAX) chat._injectQueue.shift();
        var _injImgs = (opts && opts.images && opts.images.length)
            ? opts.images.filter(function(im) { return im && im.dataUrl; }).map(function(im) { return { dataUrl: im.dataUrl, name: im.name || '' }; })
            : [];
        var item = {
            id: 'inj' + Date.now() + Math.floor(Math.random() * 1000),
            text: String(text || '').trim(),
            ts: Date.now(),
            source: 'user',
            refToolId: null,
            injected: false,
            images: _injImgs.length ? _injImgs : null
        };
        // 【纯图插话】无文字但带图时放行（text 留空，消费点自动补 [图片] 占位）
        if (!item.text && !item.images) return null;
        chat._injectQueue.push(item);
        // 持久化（flushNow 立即写，防刷新丢失）
        try { if (typeof Store !== 'undefined' && Store.saveChatBox) Store.saveChatBox(chat, true); } catch (e) {}
        try { Store.addLog('info', chat.id, 'inject-enqueue', '用户中途插话入队 (' + chat._injectQueue.length + '): ' + item.text.substring(0, 80)); } catch (e) {}
        return item;
    },

    // 消费：批量取出并同步落 history（injected 标记防重复注入；live 数组一次注入贯穿全程）
    // 返回本次消费的条目数组；history 落库走同一同步调用（无异步竞态）
    drain: function(chat) {
        if (!chat || !chat._injectQueue || !chat._injectQueue.length) return [];
        var items = chat._injectQueue.splice(0, chat._injectQueue.length);
        for (var i = 0; i < items.length; i++) {
            var it = items[i];
            it.injected = true;
            // 同步落 history（语义位置：push 到尾部 = 当前轮 user 消息之后）
            // 【插话支持粘贴图片 2026-12-03·delta】带图插话按 image_url 多分节内容落 history（与普通图片消息同格式，模型可识别）；
            // 纯图插话 text 空时补 [图片] 占位，防出现空正文
            try {
                var _imgs = (it.images && it.images.length) ? it.images : null;
                if (_imgs) {
                    var _parts = [];
                    for (var _pi = 0; _pi < _imgs.length; _pi++) {
                        _parts.push({ type: 'image_url', image_url: { url: _imgs[_pi].dataUrl } });
                    }
                    var _txt = this._whipSchema + ' ' + (it.text || '[图片]');
                    _parts.push({ type: 'text', text: _txt });
                    chat.history.push({ role: 'user', content: _parts, _injected: true });
                } else {
                    chat.history.push({ role: 'user', content: this._whipSchema + ' ' + it.text, _injected: true });
                }
            } catch (e) {}
            try { Store.addLog('info', chat.id, 'inject-consume', '插话注入模型 | depth时点见上下文: ' + ((it.text || '') + (it.images && it.images.length ? (' [图片x' + it.images.length + ']') : '')).substring(0, 80)); } catch (e) {}
        }
        // 清空后同步持久化
        try { if (typeof Store !== 'undefined' && Store.saveChatBox) Store.saveChatBox(chat, true); } catch (e) {}
        return items;
    },

    // 查看队列头（不消费）
    peek: function(chat) {
        return (chat && chat._injectQueue && chat._injectQueue.length) ? chat._injectQueue[0] : null;
    },

    // 队列长度（UI 待注入提示用）
    size: function(chat) {
        return (chat && chat._injectQueue) ? chat._injectQueue.length : 0;
    },

    // 终局残留消费：任务结束时残留插话转正常用户消息补发（可见性：UI 标注📌插话补发）
    // 返回 true 表示有残留已转队列续发
    // 【插话支持粘贴图片 2026-12-03·delta】带图残留插话：图片转排队消息 qItem.images（出队重发时与普通消息同路径带上图片），不再静默丢图
    drainToQueueOnFinish: function(chat, box) {
        var items = this.drain(chat);
        if (!items.length) return false;
        var texts = [];
        var _allImgs = [];
        for (var i = 0; i < items.length; i++) {
            texts.push(items[i].text || '[图片]');
            if (items[i].images && items[i].images.length) {
                for (var j = 0; j < items[i].images.length; j++) _allImgs.push(items[i].images[j]);
            }
        }
        var text = texts.join('\n');
        // 标注可见性：📌插话补发
        var _visText = '📌插话补发：' + text;
        try {
            if (typeof App !== 'undefined' && App.addMsg) App.addMsg(box, _visText, 'user', chat.modelId);
            else if (typeof self !== 'undefined' && self.addMsg) self.addMsg(box, _visText, 'user', chat.modelId);
        } catch (e) {}
        // 走正常排队通道续发（等价用户手动补发）
        try {
            if (!chat.queue) chat.queue = [];
            var _q = { id: 'q' + Date.now() + Math.floor(Math.random() * 1000), text: _visText, _injectRelay: true };
            if (_allImgs.length) _q.images = _allImgs;
            chat.queue.push(_q);
            if (typeof App !== 'undefined' && App.renderQueue) App.renderQueue(box, chat);
            Store.addLog('info', chat.id, 'inject-relay', '终局残留插话转排队补发' + (_allImgs.length ? ('(含图片x' + _allImgs.length + ')') : '') + ': ' + text.substring(0, 80));
        } catch (e) {}
        return true;
    }
};
if (typeof window !== 'undefined') window.InjectBus = InjectBus;
