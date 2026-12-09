/* bundle_assets.py 生成（fix4 白屏税治理）：勿手改，改源文件后重跑 --apply */
/* ==== chatbox-header-template.js ==== */
/* ============================================================
 * chatbox-header-template.js —— 对话框头部模板（唯一出处）
 *
 * 背景：对话头部 HTML 曾在 4 个文件里各复制一份（app.js 恢复会话、
 * chatbox-00-toast.js 新建对话、chatbox-06-chat-actions.js 创建对话、
 * project-sessions.js 项目会话恢复）。每次加按钮都要改 4 处，曾因漏改
 * 导致 ⚡ 优先级按钮"有时有有时没有"。现统一为一个公共函数。
 *
 * 用法（全局）：App.buildChatboxHeader({ title, headerTitleAttr })
 *
 * 2026-10-14 v4 改版（极简·单入口）：顶栏右侧只留一个「⋯」按钮（承载工具
 * 计数徽章 + 1 飘字动画），其余全部收进它的下拉，以纯文字菜单项呈现。结构：
 *   .hd-menubar
 *     └─ .hd-more-wrap
 *          ├─ 「⋯」.more-btn + .tool-badge（明面徽章，数字/+1 都贴这里）
 *          └─ .hd-more-menu（竖排下拉，文字项）
 *               ├─ 工具 .tool-panel-btn（data-act=tools，点击 toggle 工具面板）
 *               ├─ 日志 .log-panel-btn （data-act=logs，点击 toggle 日志面板）
 *               ├─ 优先级 .prio-btn（data-act=priority，二级弹层）
 *               └─ 引擎 eng-picker-wrap / 分类 tool-cat-wrap / 大师集群
 *                  mastercluster-btn / Git分支 cfg-branch-btn
 *                  （后四项由 chatbox-header-relocate.js 运行时搬入）
 *   再右侧 —  ✕ 两个窗口按钮（最小化仅普通对话窗显示）。
 * hover 行为见 chatbox-header-more.js：搭上「⋯」即展开下拉，下拉内搭上
 * 引擎/分类/优先级即展开各自二级弹层，移开自动收起；点击同样可开合。
 * 徽章锚点：.tool-badge 现直接放在 .more-btn 内（与 agent-03 pulse/飘字、
 * style-chatbox.css 的 .more-btn .tool-badge 定位一致），toggle 工具面板不再
 * 改写按钮 innerHTML（emoji 退化根因已在 project-toolstats.js 修复为只切 .on 类）。
 * data-act 委托与 DOM 位置无关，节点仍在 chatbox 内，querySelector 查找不受影响。
 * ============================================================ */
(function () {
    'use strict';

    window.App = window.App || {};

    // ===== 顶栏图标化精简样式（一次性注入，自洽不依赖外部 CSS 加载顺序） =====
    (function injectHdStyle() {
        if (document.getElementById('zf-hd-icon-style')) return;
        var css = [
            '.chatbox-header-row1 .header-actions{gap:2px;margin-left:auto;}',
            // 三个明面操作按钮：方形透明底、等宽等高、白线图标居中
            '.chatbox-header-row1 .hd-btn.more-btn,',
            '.chatbox-header-row1 .hd-btn.min-btn,',
            '.chatbox-header-row1 .hd-btn.close{',
            '  display:inline-flex;align-items:center;justify-content:center;',
            '  width:22px;height:22px;padding:0;border-radius:5px;',
            '  color:var(--text2);opacity:.62;background:transparent;',
            '  transition:opacity .15s,background .15s,color .15s;',
            '}',
            '.chatbox-header-row1 .hd-btn.more-btn:hover,',
            '.chatbox-header-row1 .hd-btn.min-btn:hover{',
            '  opacity:1;background:rgba(var(--blue-rgb),.14);color:var(--text);',
            '}',
            // 关闭：默认中性灰，hover 转警示红，降低常驻刺眼
            '.chatbox-header-row1 .hd-btn.close{opacity:.5;}',
            '.chatbox-header-row1 .hd-btn.close:hover{',
            '  opacity:1;background:rgba(229,83,83,.18);color:#e55353;',
            '}',
            // 白线图标本体：描边随 currentColor，block 消除底部空隙
            '.chatbox-header-row1 .hd-ico{display:block;flex:none;}',
            // 折叠态：卡片收起时折叠图标旋转 180°（向上 V），表达"展开"
            '.chatbox.collapsed .chatbox-header-row1 .hd-btn.min-btn .hd-ico{transform:rotate(180deg);}',

            // =====「⋯更多」下拉菜单 2026-11 重做：分组化 + 图标化 =====
            // 容器：圆角浮层、投影、留白更宽松
            '.chatbox-header .hd-more-menu{',
            '  min-width:216px;padding:6px;border-radius:10px;',
            '  background:var(--bg1,#1e1e22);border:1px solid rgba(255,255,255,.08);',
            '  box-shadow:0 10px 32px rgba(0,0,0,.45);',
            '}',
            // 分组标题：小号弱化文字，与分组间留分隔线
            '.chatbox-header .hd-more-menu .hd-menu-group-title{',
            '  display:flex;align-items:center;gap:6px;',
            '  padding:6px 10px 4px;font-size:11px;letter-spacing:.5px;',
            '  color:var(--text3,rgba(255,255,255,.4));user-select:none;pointer-events:none;',
            '}',
            '.chatbox-header .hd-more-menu .hd-menu-sep{height:1px;margin:5px 8px;background:rgba(255,255,255,.07);}',
            // 菜单项：图标 + 文字，左右对齐，hover 高亮
            '.chatbox-header .hd-more-menu .hd-btn.menu-btn,',
            '.chatbox-header .hd-more-menu .eng-trigger,',
            '.chatbox-header .hd-more-menu .tool-cat-trigger,',
            '.chatbox-header .hd-more-menu .prio-btn,',
            '.chatbox-header .hd-more-menu .ctx-btn{',
            '  display:flex;align-items:center;gap:8px;width:100%;',
            '  padding:7px 10px;border-radius:7px;border:none;background:none;',
            '  color:var(--text2,#c9c9cf);font-size:12.5px;font-family:inherit;',
            '  text-align:left;cursor:pointer;box-shadow:none;',
            '  transition:background .12s,color .12s;',
            '}',
            '.chatbox-header .hd-more-menu .hd-btn.menu-btn:hover,',
            '.chatbox-header .hd-more-menu .eng-trigger:hover,',
            '.chatbox-header .hd-more-menu .tool-cat-trigger:hover,',
            '.chatbox-header .hd-more-menu .prio-btn:hover,',
            '.chatbox-header .hd-more-menu .ctx-btn:hover{',
            '  background:rgba(var(--blue-rgb,60,120,255),.16);color:var(--text,#fff);',
            '}',
            // 菜单项前置图标已按用户要求移除（纯文字简约风）；保留 .hd-mi-ico 兼容旧 DOM 但不显示
            '.chatbox-header .hd-more-menu .hd-mi-ico{display:none;}',
            // 菜单项右侧箭头/徽标统一推到最右
            '.chatbox-header .hd-more-menu .eng-arrow,',
            '.chatbox-header .hd-more-menu .tool-cat-arrow{margin-left:auto;font-size:10px;opacity:.55;}',
            // 工具徽章在菜单「工具」项内靠右显示
            '.chatbox-header .hd-more-menu .menu-btn .tool-badge{margin-left:auto;}'
        ].join('');
        var s = document.createElement('style');
        s.id = 'zf-hd-icon-style';
        s.textContent = css;
        (document.head || document.documentElement).appendChild(s);
    })();

    // ===== 顶栏白线描边图标（统一 16×16 viewBox，stroke=currentColor 随主题） =====
    // fold=折叠收起（向下V，展开态由 CSS 旋转）；close=关闭（X）；more=更多（三个空心圆点）
    App._hdIcon = function (kind) {
        var open = '<svg class="hd-ico" viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">';
        if (kind === 'fold') return open + '<path d="M3 6l5 5 5-5"/></svg>';
        if (kind === 'close') return open + '<path d="M4 4l8 8M12 4l-8 8"/></svg>';
        if (kind === 'new') return open + '<path d="M8 3v10M3 8h10"/></svg>';
        // more：三个空心圆点（白线绘制，描边非实心）
        return '<svg class="hd-ico" viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.3">' +
            '<circle cx="3" cy="8" r="1.1"/><circle cx="8" cy="8" r="1.1"/><circle cx="13" cy="8" r="1.1"/></svg>';
    };

    App.buildChatboxHeader = function (opts) {
        opts = opts || {};
        var title = opts.title || '';
        var extra = opts.extraBeforeButtons || '';
        var headerAttr = opts.headerTitleAttr
            ? ' title="' + String(opts.headerTitleAttr).replace(/"/g, '&quot;') + '"'
            : '';

        // 「极简单入口菜单栏」：顶栏只留一个「⋯」(more-btn，承载工具徽章)，
        // 工具/日志/优先级等全部作为下拉里的纯文字菜单项，点开才展开对应面板。
        // 【修复 2026-11-22 · 新旧两代对话框并存】菜单栏显隐原先由标题正则
        // /项目|缩略图|📁|🖼|🗂/ 推断：普通对话标题含「项目」二字（如
        // 「分析整个项目的代码…」）即被误判为项目窗 → 整条 ⋯ 菜单栏不渲染。
        // 连锁后果：chatbox-header-relocate.js 找不到 .hd-more-menu 就提前 return，
        // 废弃版 configrow（📁切换项目/git分支/大师/模型选择）永久滞留底部，
        // 激活窗口时（.chatbox.active .chatbox-configrow）旧工具条出现在
        // 新式合并输入排上方，表现为"初始打开出现两种不同的对话框界面"。
        // 现在：菜单栏恒渲染（本模板 4 个调用方全部是对话窗）；确需无菜单的
        // 极简窗口请显式传 opts.chromeless（旧的 opts.hideMin 传参已废止，不再读取）。
        // .prio-btn 带 data-keepopen（其档位二级弹层不被 hover 逻辑误收）；
        // 工具/日志是普通项，点击直接 toggle 面板，由 chatbox-03 的 data-act 委托处理。
        // 徽章 .tool-badge 放进 .more-btn 内：agent-03 pulse/飘字锚定 more-btn，
        // style-chatbox.css 也有 .more-btn .tool-badge 定位，数字与 +1 都贴在「⋯」上。
        var menubar = opts.chromeless ? '' :
            '<div class="hd-menubar">' +
            '<div class="hd-more-wrap">' +
            '<button class="hd-btn menu-btn more-btn" data-act="more" title="更多（工具执行过程 / 日志 / 优先级 / 引擎 / 工具分类 / 集群 / 分支）">' + App._hdIcon('more') + '<span class="tool-badge" style="display:none">0</span></button>' +
            '<div class="hd-more-menu" style="display:none">' +
            '<button class="hd-btn menu-btn tool-panel-btn" data-act="tools" title="工具执行过程面板">工具</button>' +
            '<button class="hd-btn menu-btn log-panel-btn" data-act="logs" title="日志面板">日志</button>' +
            '<button class="hd-btn menu-btn fold-menu-btn" data-act="minimize" title="折叠 / 展开">折叠</button>' +
            '<div class="hd-menu-sep"></div>' +
            '<button class="hd-btn prio-btn" data-act="priority" data-tier="0" data-keepopen="1" title="对话优先级">优先级</button>' +
            '<button class="hd-btn ctx-btn" data-act="ctxmode" data-keepopen="1" title="上下文处理档位">上下文</button>' +
            '<div class="hd-menu-sep"></div>' +
            '<div class="eng-picker-wrap hd-menu-fixed">' +
            // 【v6.2 引擎唯一化】引擎唯一（朱峰底层）：不再提供切换下拉，
            // 按钮即「引擎设置」，点击直接打开引擎参数 / 循环配置面板；eng-menu 保留空壳。
            '<button class="eng-trigger" title="引擎设置（循环上下文 / 引擎参数）" style="background:none;border:none;box-shadow:none;padding:5px 8px;cursor:pointer;color:inherit;font-size:12px;font-family:inherit;display:flex;align-items:center;height:auto">' +
            '<span class="hd-mi-ico"></span><span class="eng-name">引擎设置</span>' +
            '</button>' +
            '<div class="eng-menu" hidden></div>' +
            '</div>' +
            '<div class="tool-cat-wrap hd-menu-fixed">' +
            '<button class="tool-cat-trigger" data-keepopen="1" title="工具分类" style="background:none;border:none;box-shadow:none;padding:5px 8px;cursor:pointer;color:inherit;font-size:12px;font-family:inherit;display:flex;align-items:center;height:auto">' +
            '<span class="tool-cat-icon" style="display:none">📄</span>' +
            '<span class="hd-mi-ico"></span><span class="tool-cat-name">工具分类</span>' +
            '<span class="tool-cat-arrow">▾</span>' +
            '</button>' +
            '<div class="tool-cat-menu" hidden></div>' +
            '</div>' +
            '</div>' +
            '</div>' +
            '</div>';

        // 【XSS 整改 2026-11-23】title 为用户可控文本（恢复会话标题/首句提问等），四个调用方
        // 传入的都是纯文本，统一在模板层转义后入 innerHTML（兜底一层，调用方不必各自转义）。
        // 全站唯一转义实现 ZFMD.escapeHtml（md-render.js，覆盖 &<>"'）；ZFMD 未加载时本地兜底。
        var _escTitle = function (s) {
            if (window.ZFMD && ZFMD.escapeHtml) return ZFMD.escapeHtml(s);
            return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
                return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
            });
        };
        return '<div class="chatbox-header"' + headerAttr + '>' +
            '<div class="chatbox-header-row1">' +
            '<span class="status-dot status-idle"></span>' +
            '<span class="title">' + _escTitle(title) + '</span>' +
            extra +

            '<span class="header-actions">' +
            menubar +
            // 折叠/展开已收进「更多」下拉面板（fold-menu-btn），顶栏不再放独立折叠图标
            '<button class="hd-btn close" data-act="close" title="关闭">' + App._hdIcon('close') + '</button>' +
            '</span>' +
            '</div>' +
        '</div>';
    };
})();
;

/* ==== chatbox-header-more.js ==== */
/* ============================================================
 * chatbox-header-more.js —— 顶栏「Windows 菜单栏式」hover 引擎 (v4)
 *
 * 配套 chatbox-header-template.js：顶栏右侧只留一个「⋯」(more-btn)，
 * 其余全部收进它的下拉 .hd-more-menu。本文件负责下拉的显隐，Windows 手感：
 *   ① hover：鼠标搭上 .hd-more-wrap 自动展开下拉（OPEN_DELAY 防误触），
 *      真正离开后 CLOSE_DELAY 收起（给斜向移动到子项的容错）。
 *   ② 二级：悬停 引擎/工具分类/优先级 项时展开其二级弹层，移开收起。
 *   ③ click 兜底：点「更多▾」同样开/合（触屏、键盘）。
 *   ④ 多窗互斥 + Esc/点外部收起。
 *
 * 【v4 核心修复：鼠标"没搭上就隐藏、无法点击"】
 *   优先级(#prioMenu)、大师集群(.mc-menu)、Git分支(.bm-menu) 这三类二级浮层
 *   是以 position:fixed 挂在 document.body 上的，**不在 .hd-more-menu DOM 内**。
 *   旧版 mouseout 用 wrap.contains(relatedTarget) 判定"是否离开"，鼠标从菜单
 *   移入这些 body 浮层时被判定为"已离开" → 触发 hoverClose → 浮层连同被
 *   closeSecondLevel 移除，用户根本来不及点。
 *   v4 改用「活动区」概念：只要鼠标命中 KEEP_SELECTOR 描述的任一区域
 *   （下拉本身、或挂在 body 的浮层），就视为仍在菜单语境，清除待关计时。
 * ============================================================ */
(function () {
    'use strict';

    var OPEN_DELAY = 80;     // 悬停多久自动展开
    var CLOSE_DELAY = 250;   // 离开活动区多久自动收起
    // 「活动区」选择器：下拉容器 + 挂在 body 上的各类二级浮层
    var KEEP_SELECTOR = '.hd-more-wrap, .hd-more-menu, #prioMenu, #ctxMenu, .mc-menu, .bm-menu, .tool-cat-menu';

    var activeWrap = null;   // 当前展开归属的 .hd-more-wrap（互斥，同时至多一个）
    var curLevel = null;     // 当前展开的二级面板类型（prio/mc/eng/cat），切换悬停项时互斥收起其它
    var openTimer = null;
    var closeTimer = null;

    /* 【坐标穿透 v2·左上角冲击波修复】合成/转发 click（hover 展开二级面板等）
       默认 clientX/Y=(0,0)，下游特效（button-fancy 声呐波）会把波纹画到屏幕左上角。
       这里跟踪最近一次真实鼠标位置，转发 click 时补上坐标，让下游特效仍锚在鼠标处。 */
    var lastMX = 0, lastMY = 0;
    document.addEventListener('mousemove', function (ev) {
        if (typeof ev.clientX === 'number' && typeof ev.clientY === 'number') { lastMX = ev.clientX; lastMY = ev.clientY; }
    }, true);

    /* 转发 click 用：带真实坐标派发（回落 el.click() 兜底） */
    function fwdClick(el) {
        try {
            el.dispatchEvent(new MouseEvent('click', {
                bubbles: true, cancelable: true,
                clientX: lastMX, clientY: lastMY
            }));
        } catch (e2) { try { el.click(); } catch (e3) {} }
    }

    function isPointer(e) {
        return e.pointerType && e.pointerType !== 'mouse'; // 触屏：不触发 hover
    }

    function closeAllMenus(except) {
        document.querySelectorAll('.chatbox-header .hd-more-menu').forEach(function (m) {
            if (m === (except ? except.querySelector('.hd-more-menu') : null)) return;
            if (m === except) return;
            m.style.display = 'none';
            closeSecondLevel();
        });
    }

    // 收起所有二级弹层（eng/cat 在菜单内；prio/mc 在 body）
    function closeSecondLevel() {
        document.querySelectorAll('.chatbox-header .eng-menu').forEach(function (m) { m.hidden = true; });
        document.querySelectorAll('.chatbox-header .tool-cat-menu').forEach(function (m) {
            m.hidden = true;
            if (m.__origParent) { try { m.__origParent.insertBefore(m, m.__origNext || null); } catch (e) {} }
        });
        var pm = document.getElementById('prioMenu');
        if (pm) { try { pm.remove(); } catch (e) {} }
        var cm = document.getElementById('ctxMenu');
        if (cm) { try { cm.remove(); } catch (e) {} }
        // 大师集群浮层（body 上的 .mc-menu）随菜单一起收起
        document.querySelectorAll('.mc-menu').forEach(function (m) { m.style.display = 'none'; });
        // 【修复·Git 点不开/背景闪烁】Git 分支浮层（.bm-menu）不在此删除。
        // chatbox-branch-menu.js 明确「面板不随点击外部关闭，仅 ✕/再次点 git 按钮关」；
        // 旧版这里在 hover 收起/切换时 bm.remove()，鼠标从 git 项移向刚弹出的面板穿过
        // 空隙即被判定「离开活动区」→ 面板被立即删掉 → 既点不开又反复闪现（背景闪烁）。
        // 其生命周期完全交回 chatbox-branch-menu.js 自身管理（✕ / 再次点按钮 / _bornAt 去重）。
        curLevel = null;
    }

    // 【互斥】只保留某类二级面板，收起其它所有类型（避免多个浮层同时弹出、互相遮挡无法点）
    function closeOthersExcept(type) {
        if (type !== 'prio') { var pm = document.getElementById('prioMenu'); if (pm) { try { pm.remove(); } catch (e) {} } }
        if (type !== 'ctx') { var cm = document.getElementById('ctxMenu'); if (cm) { try { cm.remove(); } catch (e) {} } }
        if (type !== 'mc') { document.querySelectorAll('.mc-menu').forEach(function (m) { m.style.display = 'none'; }); }
        if (type !== 'eng') { document.querySelectorAll('.chatbox-header .eng-menu').forEach(function (m) { m.hidden = true; }); }
        if (type !== 'cat') { document.querySelectorAll('.chatbox-header .tool-cat-menu').forEach(function (m) { m.hidden = true; }); }
        // 【修复·Git面板打不开/闪烁】不再在 hover 切换二级类型时移除 bm-menu：
        // 旧逻辑会在鼠标从已点开的 Git 面板扫过 eng/cat/prio/mc 任一菜单项时 bm.remove()，
        // 把刚打开的面板立即删掉。bm-menu 的关闭交由其自身 outside-click/✕ 按钮，
        // 以及鼠标彻底离开整个活动区时 closeSecondLevel() 统一负责。
    }

    function clearOpen() { if (openTimer) { clearTimeout(openTimer); openTimer = null; } }
    function clearClose() { if (closeTimer) { clearTimeout(closeTimer); closeTimer = null; } }

    function doOpen(wrap) {
        var menu = wrap.querySelector('.hd-more-menu');
        if (!menu) return;
        if (menu.style.display !== 'none') { activeWrap = wrap; return; }
        closeAllMenus(wrap);
        closeSecondLevel();
        menu.style.display = '';
        activeWrap = wrap;
    }

    function hoverOpen(wrap) {
        clearClose();
        var menu = wrap.querySelector('.hd-more-menu');
        if (!menu) return;
        if (menu.style.display !== 'none') { activeWrap = wrap; return; }
        if (openTimer) return; // 已有待开计时
        openTimer = setTimeout(function () { openTimer = null; doOpen(wrap); }, OPEN_DELAY);
    }

    function scheduleClose(wrap) {
        clearOpen();
        clearClose();
        closeTimer = setTimeout(function () {
            closeTimer = null;
            var menu = wrap && wrap.querySelector('.hd-more-menu');
            if (menu) menu.style.display = 'none';
            closeSecondLevel();
            // 【悬停收起补全】鼠标离开按钮/菜单活动区后，优先级(#prioMenu)与上下文(#ctxMenu)
            // 浮层也一并收起——它们挂在 body 上，不随 hd-more-menu display:none 隐藏。
            // 【修复·Git 点不开/闪烁】.branch-menu(.bm-menu 同一元素) 不在此删除：
            // Git 面板的生命周期由 chatbox-branch-menu.js 自己管（✕/再次点 git 按钮），
            // 旧版这里在「离开活动区」延时里 bm.remove()，鼠标斜移到面板途中穿过空隙
            // 即被判离开 → 刚弹的面板被删 → 点不开 + 反复闪现。
            try {
                var pm = document.getElementById('prioMenu'); if (pm) pm.remove();
                var cm = document.getElementById('ctxMenu'); if (cm) cm.remove();
            } catch (e) {}
            if (activeWrap === wrap) activeWrap = null;
        }, CLOSE_DELAY);
    }

    // 悬停展开二级（分类）：复用既有 trigger 的 click 处理器
    // 【v6.2 引擎唯一化】引擎已无切换二级面板，悬停引擎项不再派发 click
    // （否则悬停会误触「引擎设置」直接打开设置面板），只保留分类的悬停展开。
    function openSecondLevel(itemEl) {
        var trigger = itemEl.matches('.tool-cat-trigger')
            ? itemEl
            : (itemEl.querySelector && itemEl.querySelector('.tool-cat-trigger'));
        if (!trigger) return;
        var sub = trigger.parentElement && trigger.parentElement.querySelector('.tool-cat-menu');
        if (sub && !sub.hidden) return; // 已展开
        try { fwdClick(trigger); } catch (e) {}
        // 优先级(#prioMenu) 的展开由其自身 data-keepopen 触发（click 走 _openPrioMenu），
        // 但鼠标移入 .prio-btn 时这里也补一次 click 展开：
    }

    function openPrioIfHover(itemEl) {
        var pbtn = itemEl.matches('.prio-btn') ? itemEl : (itemEl.querySelector && itemEl.querySelector('.prio-btn'));
        if (!pbtn) return;
        if (document.getElementById('prioMenu')) return; // 已展开
        try { fwdClick(pbtn); } catch (e) {}
    }

    // 上下文档位：悬停 .ctx-btn 即弹出（复用优先级模式：派发 click 走 _openCtxMenu）
    function openCtxIfHover(itemEl) {
        var cbtn = itemEl.matches('.ctx-btn') ? itemEl : (itemEl.querySelector && itemEl.querySelector('.ctx-btn'));
        if (!cbtn) return;
        if (document.getElementById('ctxMenu')) return; // 已展开
        try { fwdClick(cbtn); } catch (e) {}
    }

    // Git 分支：悬停 .cfg-branch-btn 时直接展开分支菜单（不点击），
    // 鼠标离开按钮或 .bm-menu 区域后由活动区机制统一收起。
    function openBranchIfHover(itemEl) {
        var bb = itemEl.matches('.cfg-branch-btn') ? itemEl : (itemEl.querySelector && itemEl.querySelector('.cfg-branch-btn'));
        if (!bb) return;
        // 【修复·点不开】全局查已展开的分支浮层（.bm-menu 挂在 body 上，
        // 旧逻辑在 mousemove 里反复 toggle 导致面板闪烁、点击被反向关掉）
        if (document.querySelector('.bm-menu')) return; // 已展开
        var box = bb.closest('.chatbox');
        if (!box) return;
        var chat = (window.App.chatBoxes || []).find(function (c) { return c && c.el === box; });
        if (chat && typeof App.toggleBranchMenu === 'function') {
            try { App.toggleBranchMenu(box, chat); } catch (e) {}
        }
    }

    // 大师集群：悬停 .mastercluster-btn 时展开其 body 浮层并按鼠标位置摆放
    function openMasterIfHover(itemEl) {
        var mc = itemEl.matches('.mastercluster-btn') ? itemEl : (itemEl.querySelector && itemEl.querySelector('.mastercluster-btn'));
        if (!mc) return;
        if (typeof mc.__hoverOpen === 'function') mc.__hoverOpen();
    }

    // ---- hover（mousemove 驱动·活动区判定，仅鼠标）----
    document.addEventListener('mousemove', function (e) {
        if (isPointer(e)) return;
        var t = e.target;
        if (!t || !t.closest) return;
        var zone = t.closest(KEEP_SELECTOR);
        // 【独立按钮·悬停展开】优先级/上下文/大师 已搬到 ⋯ 左边成为独立按钮（不在 wrap 内），
        // 悬停时直接派发 click 展开各自的 body 浮层；移开由下方离开逻辑统一收起。
        if (!zone) {
            var stdBtn = t.closest && t.closest('.prio-btn, .ctx-btn, .mastercluster-btn');
            if (stdBtn) {
                clearClose();
                // 【修复·展开一个关上一个】独立按钮悬停展开前，先收起其它所有类型的二级
                // 浮层（prio/ctx/mc/eng/cat），并同步 curLevel，避免多个面板同时打开互相遮挡。
                var _t = stdBtn.classList.contains('prio-btn') ? 'prio' : (stdBtn.classList.contains('ctx-btn') ? 'ctx' : 'mc');
                closeOthersExcept(_t);
                curLevel = _t;
                if (_t === 'prio') openPrioIfHover(stdBtn);
                else if (_t === 'ctx') openCtxIfHover(stdBtn);
                else openMasterIfHover(stdBtn);
            }
        }
        if (zone) {
            // 命中任一活动区：保持展开，取消待关/补开计时
            clearClose();
            var wrap = t.closest('.hd-more-wrap');
            if (wrap) {
                activeWrap = wrap;
                hoverOpen(wrap);
                // 二级项悬停（仅在菜单已展开时按需展开）
                var menu = wrap.querySelector('.hd-more-menu');
                if (menu && menu.style.display !== 'none') {
                    var keepItem = t.closest('[data-keepopen]');
                    if (keepItem && wrap.contains(keepItem)) {
                        // 判定当前悬停项属于哪类二级面板，互斥展开
                        var isEng = !!(keepItem.querySelector('.eng-trigger') || (keepItem.matches && keepItem.matches('.eng-trigger')));
                        var isCat = !!(keepItem.querySelector('.tool-cat-trigger') || (keepItem.matches && keepItem.matches('.tool-cat-trigger')));
                        var isPrio = !!(keepItem.querySelector('.prio-btn') || (keepItem.matches && keepItem.matches('.prio-btn')));
                        var isCtx = !!(keepItem.querySelector('.ctx-btn') || (keepItem.matches && keepItem.matches('.ctx-btn')));
                        var isMc = !!(keepItem.querySelector('.mastercluster-btn') || (keepItem.matches && keepItem.matches('.mastercluster-btn')));
                        var isBranch = !!(keepItem.querySelector('.cfg-branch-btn') || (keepItem.matches && keepItem.matches('.cfg-branch-btn')));
                        var type = isPrio ? 'prio' : (isCtx ? 'ctx' : (isMc ? 'mc' : (isBranch ? 'branch' : (isEng ? 'eng' : (isCat ? 'cat' : null)))));
                        if (type) {
                            if (curLevel !== type) {
                                closeOthersExcept(type);   // 收起其它类，只留当前类
                                curLevel = type;
                                if (type === 'cat') openSecondLevel(keepItem); // 【v6.2 引擎唯一化】eng 已无二级面板，悬停不再展开（点击=打开设置）
                                else if (type === 'prio') openPrioIfHover(keepItem);
                                else if (type === 'ctx') openCtxIfHover(keepItem);
                                // 【大师改为悬停展开】鼠标搭上即弹出大师面板（用户要求恢复 hover）
                                else if (type === 'mc') openMasterIfHover(keepItem);
                                // 【Git改为点击展开】branch 不再悬停弹出：鼠标搭上只保持菜单展开，
                                // 由既有 click 委托（toggleBranchMenu）在用户点击时才弹出分支菜单
                                else if (type === 'branch') { /* 点击展开，悬停不弹 */ }
                            }
                    } else if (t.closest && t.closest('.eng-menu, .tool-cat-menu')) {
                        // 【修复·引擎/分类点不到】鼠标正悬停在已展开的二级面板选项上。
                        // 旧逻辑：选项不带 [data-keepopen] → 落入下面 else 分支 closeSecondLevel()，
                        // 面板瞬间收起，鼠标来不及点到 → 表现为"切换引擎/分类没反应"。
                        // eng-menu/tool-cat-menu 可能被定位到 body(fixed)，故不要求 wrap.contains。
                        // 这里只保持当前展开态（clearClose 已在上方执行），不动 curLevel。
                    } else {
                        // 悬停在其它菜单项（非二级触发、非二级面板内）→ 收起所有二级面板
                        if (curLevel) { closeSecondLevel(); curLevel = null; }
                    }
                    }
                }
            }
            return; // 仍在活动区内（含 body 浮层 #prioMenu/.mc-menu/.bm-menu）→ 不收起
        }
        // 离开所有活动区 → 收起当前展开的菜单（延时）
        if (activeWrap) scheduleClose(activeWrap);
    });

    // ---- click 兜底 + 点外部/Esc 收起 ----
    document.addEventListener('click', function (e) {
        var moreBtn = e.target.closest ? e.target.closest('.hd-more-wrap .more-btn') : null;
        if (moreBtn) {
            e.stopPropagation();
            var wrap = moreBtn.closest('.hd-more-wrap');
            var menu = wrap && wrap.querySelector('.hd-more-menu');
            if (menu) {
                clearOpen(); clearClose();
                var willOpen = menu.style.display === 'none';
                closeAllMenus(wrap);
                closeSecondLevel();
                if (willOpen) { menu.style.display = ''; activeWrap = wrap; }
                else { activeWrap = null; }
            }
            return;
        }
        var inMenu = e.target.closest ? e.target.closest('.hd-more-menu') : null;
        if (inMenu) {
            // keepopen 项（二级触发/分支/大师）点击后保持菜单展开；其余项点击后收起
            var keep = e.target.closest ? e.target.closest('[data-keepopen]') : null;
            if (!keep) {
                var w = inMenu.closest('.hd-more-wrap');
                if (w) scheduleClose(w);
                else { inMenu.style.display = 'none'; closeSecondLevel(); }
            }
            return;
        }
        // 点击 body 浮层内（#prioMenu/.mc-menu/.bm-menu）不关菜单（由浮层自身逻辑处理）
        if (e.target.closest && e.target.closest('#prioMenu, .mc-menu, .bm-menu')) return;
        clearOpen(); clearClose();
        closeAllMenus(null);
        closeSecondLevel();
        activeWrap = null;
    }, true);

    document.addEventListener('keydown', function (e) {
        if (e.key === 'Escape') { clearOpen(); clearClose(); closeAllMenus(null); closeSecondLevel(); activeWrap = null; }
    });
})();;;
;

/* ==== chatbox-header-relocate.js ==== */
/* ============================================================
 * chatbox-header-relocate.js —— ①② 控件收纳：运行时把底部 configrow 的控件
 * 搬到「右上角 ⋯ 菜单」和「底部与加号/语音同排」。
 *
 * 设计：DOM 节点整体搬移（appendChild / insertBefore 移动同一节点），
 * 事件绑定（data-act 委托、各注入脚本的 addEventListener）随节点走，不丢失。
 * 幂等：每次跑都先判断目标位置，已在位则跳过；用 MutationObserver + 定时补，
 * 兼容 mastercluster / workbench 延迟注入的按钮。
 *
 * 用户三条诉求对应：
 *  ① ⋯ 菜单收纳：引擎(eng-picker-wrap) / 分类(tool-cat-wrap) / 大师集群(mastercluster-btn) / 优先级(prio-btn，模板已内置)
 *  ② 底部同排：文件项目(cfg-project-btn) / main(cfg-branch-btn) / 选择大模型(model-picker-wrap) / 工作台(wb-toggle-btn)
 *     与 ➕(upload-btn) 🎤(voice-btn) 合并进 chatbox-inputrow，空 configrow 移除。
 *  二级弹层方向：eng-menu / tool-cat-menu 原在底部「向上弹」，搬进顶部菜单后改「向下弹」(opens-down)。
 * ============================================================ */
(function () {
    'use strict';

    // 需要「向下弹」适配的二级菜单类（搬进 header 后触发器在顶部）
    var OPENDOWN_TRIGGERS = ['.eng-picker-wrap', '.tool-cat-wrap'];

    function moveTo(node, parent, refNode) {
        if (!node || !parent) return;
        if (node.parentNode === parent && (!refNode || node.nextSibling === refNode)) return; // 已在位
        if (refNode && refNode.parentNode === parent) parent.insertBefore(node, refNode);
        else parent.appendChild(node);
    }

    // 【修复·⋯下拉两项乱码】引擎名(.eng-name)/工具分类名(.tool-cat-name)的显示文字由后端
    // 字段填充，编码异常时出现乱码（U+FFFD 替换符 / 经典"锟斤拷" / UTF-8 字节被按 GBK-Latin1 误解）。
    // 展示层兜底：命中乱码特征或空文字时回退默认值（引擎→默认，分类→极简）。relocate 周期运行持续校正。
    function isGarbled(s) {
        if (!s) return true;
        if (/\uFFFD/.test(s)) return true;
        if (s.indexOf('锟斤拷') >= 0) return true;
        if (/[\u00C2\u00C3][\u0080-\u00BF]/.test(s)) return true;
        // 【加固】UTF-8 被按 GBK/Latin1 误解会产生"看似正常汉字"的乱码（如 鏈辩泭搴曞眰），
        // 上述特征抓不住 → 白名单校验：引擎名不在合法集合内一律视为乱码。
        try {
            if (typeof DB !== 'undefined' && DB.getEngines) {
                var names = DB.getEngines().map(function (e) { return e.name || ''; });
                // 【守卫】引擎列表尚未加载/为空时跳过白名单判断，避免初始化时序把合法自定义引擎名误判为乱码
                if (names.length > 0) {
                    names.push('默认', '朱峰底层');
                    if (names.indexOf(s) < 0) return true;
                }
            }
        } catch (e) {}
        return false;
    }
    function isGarbledCat(s) {
        if (!s) return true;
        if (/\uFFFD/.test(s)) return true;
        if (s.indexOf('锟斤拷') >= 0) return true;
        if (/[\u00C2\u00C3][\u0080-\u00BF]/.test(s)) return true;
        // 白名单：分类名必须存在于 Tools.categories（含全部注册分类）
        try {
            if (typeof Tools !== 'undefined' && Tools.categories) {
                if (!Tools.categories[s]) return true;
            }
        } catch (e) {}
        return false;
    }
    function fixGarbledName(box) {
        // 【固定文字】触发按钮固定显示「底层引擎/工具分类」，不再显示具体引擎/分类名（乱码兜底已无意义）
        // 【防闪烁·必须相等才写】textContent 赋值即使内容相同也会替换文本节点 → childList 变化
        // → 触发本文件的 MutationObserver → schedule → 再 relocate → 再写……形成自激励循环，
        // 表现为「底层引擎/工具分类」两项不停闪烁（2026-11-03 修复：值相同绝不写）。
        var eng = box.querySelector('.eng-name');
        if (eng && eng.textContent !== '引擎设置') eng.textContent = '引擎设置'; // 【v6.2 引擎唯一化】只设置不切换
        var cat = box.querySelector('.tool-cat-name');
        if (cat && cat.textContent !== '工具分类') cat.textContent = '工具分类';
    }

    function relocateBox(box) {
        var menu = box.querySelector('.hd-more-wrap .hd-more-menu');
        var configrow = box.querySelector('.chatbox-configrow');
        var inputrow = box.querySelector('.chatbox-inputrow');
        // 注意：configrow 搬空后会被 remove，此后定时器/MutationObserver 仍会触发本函数。
        // 不能用 !configrow 直接 return，否则大师集群/工作台延迟注入的「兜底再搬」会永久失效。
        // configrow 缺失时用空节点兜底（其 querySelector 恒返回 null，①②段自然跳过）。
        // 【修复 2026-11-22 · 废弃工具条滞留】原 `if (!menu || !inputrow) return` 会让
        // 没有 ⋯ 菜单栏的对话框连底部收纳一起放弃 → 废弃版 configrow
        // （📁切换项目/git分支/大师/模型）永久滞留，激活时盖在新输入排上方，
        // 表现为"新旧两代对话框并存"。现在只要求 inputrow 存在；①段收纳在
        // menu 缺失时跳过，②段底部收纳照常执行（大师按钮无菜单可收时并入 inputrow）。
        if (!inputrow) return;
        if (!configrow) configrow = document.createElement('div');

        // ---- ① 顶部 ⋯ 菜单收纳：底层对话引擎 / 切换工具分类 / Git分支 / 大师集群 ----
        // 【本次需求】用户要求把「底层对话引擎(eng-picker-wrap)、切换工具分类(tool-cat-wrap)、
        // git分支(cfg-branch-btn)」放进右上角 ⋯ 更多菜单。菜单内它们的二级弹层改为向下弹
        // （样式在 style-chatbox.css 的 .chatbox-header .hd-more-menu .eng-menu 等规则中）。
        if (menu) {
        var engWrap = box.querySelector('.eng-picker-wrap');
        var catWrap = box.querySelector('.tool-cat-wrap');
        var branch = box.querySelector('.cfg-branch-btn');
        var mcBtn = box.querySelector('.mastercluster-btn');
        // 【回改】优先级/上下文/大师 全部收进 ⋯ 下拉菜单内（模板已内置），不再外置常驻
        var hdWrap = menu.closest('.hd-more-wrap');
        var menubar = menu.closest('.hd-menubar') || (hdWrap ? hdWrap.parentNode : null);
        function styleStandalone(btn) {
            if (!btn) return;
            btn.style.background = 'none';
            btn.style.border = 'none';
            btn.style.boxShadow = 'none';
            btn.style.cursor = 'pointer';
            btn.style.padding = '5px 8px';
            btn.style.color = 'inherit';
            btn.style.fontSize = '12px';
            btn.style.fontFamily = 'inherit';
            btn.style.display = 'flex';
            btn.style.alignItems = 'center';
            btn.style.height = 'auto';
        }
        var prioBtn = menu.querySelector('.prio-btn');
        var ctxBtn = menu.querySelector('.ctx-btn');
        var logBtn = menu.querySelector('.log-panel-btn');
        // 菜单项顺序：工具 → 日志 → 优先级 → 上下文 → 引擎 → 工具分类 → Git分支 → 大师集群
        if (engWrap) moveTo(engWrap, menu, ctxBtn ? ctxBtn.nextSibling : (logBtn ? logBtn.nextSibling : menu.firstChild));
        if (catWrap) moveTo(catWrap, menu, engWrap && engWrap.nextSibling);
        // 【v6.2 引擎唯一化】eng-trigger 不再标 data-keepopen：引擎已无二级切换面板，
        // 点击「引擎设置」直接打开设置面板并收起 ⋯ 菜单（chatbox-03 处理器负责）。
        // 仅保留去框样式（纯文字观感）。
        if (engWrap) { var et = engWrap.querySelector('.eng-trigger'); if (et) { et.removeAttribute('data-keepopen'); /* 引擎按钮去框：纯文字观感 */ et.style.background = 'none'; et.style.border = 'none'; et.style.boxShadow = 'none'; et.style.padding = '5px 8px'; } }
        if (catWrap) { var ct = catWrap.querySelector('.tool-cat-trigger'); if (ct) ct.setAttribute('data-keepopen', '1'); }
        if (branch) {
            moveTo(branch, menu, logBtn ? logBtn.nextSibling : (catWrap ? catWrap.nextSibling : null));
            // 分支弹层挂在 body（fixed），与菜单互不影响；标记 keepopen 让菜单保持展开，
            // 方便切完分支直接看到当前分支名刷新
            branch.setAttribute('data-keepopen', '1');
        }
        // 【回改】mcBtn 保持收进 ⋯ 下拉（下方兜底 moveTo 负责），不再外置 menubar
        if (mcBtn) { if (mcBtn.parentNode !== menu) moveTo(mcBtn, menu); mcBtn.setAttribute('data-keepopen', '1'); styleStandalone(mcBtn); }
        } /* end if (menu) */

        // ---- ② 底部同排：项目/大模型/工作台 并入 inputrow 一个大外壳 ----
        // 项目(main)/大模型/工作台 与 ➕ 🎤 留在 chatbox-inputrow，
        // 由「一个大圆角外壳」统一包住；排列顺序与外观（去框去文字、垂直居中一条线）
        // 交给 chatbox-bottom-merge.css 的 order 控制。
        var proj = configrow.querySelector('.cfg-project-btn');
        var modelWrap = configrow.querySelector('.model-picker-wrap');
        [proj, modelWrap].forEach(function (n) { if (n) moveTo(n, inputrow, null); });
        // 【兜底 2026-11-22】无 ⋯ 菜单栏的窗口（chromeless/异常 DOM）：①段收纳被跳过，
        // configrow 里残留的一切（git分支 / 大师集群等延迟注入件）没有菜单可收，
        // 滞留会让"搬空移除"永远完不成 → 全部并入 inputrow 保底，绝不允许废弃工具条滞留
        Array.prototype.slice.call(configrow.children).forEach(function (n) { moveTo(n, inputrow, null); });
        // 工作台按钮（app-workbench 注入；锚点在 inputrow，这里兜底）
        // 【修复 2026-11-24 图标堆积 bug】必须取「同层」按钮（inputrow 直属子节点），
        // 不能用 box.querySelector 深搜：对话框存在嵌套（皮肤/角色节点再包一层 .chatbox），
        // 深搜会命中内层对话框的按钮并搬进本层 inputrow；app-workbench-drawer 的注入守卫
        // 同样深搜发现"内层无按钮"又补注一个 → 外层每 5s 搬入一个 × 内层每轮补注一个
        // = 扳手图标在输入排里无限堆积（用户截图实锤）。改为只认同层直属按钮。
        var wbBtn = null;
        for (var _i = 0; _i < inputrow.children.length; _i++) {
            if (inputrow.children[_i].classList && inputrow.children[_i].classList.contains('wb-toggle-btn')) { wbBtn = inputrow.children[_i]; break; }
        }
        if (wbBtn && !inputrow.contains(wbBtn)) moveTo(wbBtn, inputrow, null);

        // 收尾：configrow 已空则移除
        if (configrow.children.length === 0) { try { configrow.remove(); } catch (e) {} }
    }

    function relocateAll(fullSweep) {
        try {
            if (document.hidden) return; /* 【FPS攻坚 2026-12-05】后台标签零开销：页面不可见时不搬移不查询 */
            // 【防闪烁·hover 保护】鼠标正悬停在 ⋯ 菜单/其二级面板/分支弹层内时跳过本轮
            // relocate：DOM 搬移会让 :hover 高亮瞬间丢失再恢复（表现为条目闪烁）。
            // 鼠标离开后下一轮周期/Observer 触发会正常补跑，功能不受影响。
            try {
                var hovered = document.querySelector(
                    '.hd-more-menu:hover, .hd-more-wrap:hover, ' +
                    '.eng-menu:hover, .tool-cat-menu:hover, .prio-menu:hover'
                );
                if (hovered) return;
            } catch (eH) {}
            /* 【FPS攻坚·batch4 2026-12-05 alpha】增量档门控：live collection 抽查未打标新窗，
               全部已搬则免 querySelectorAll 全树收集直接返回。残余 TOP1 4.8% 元凶=
               300ms 防抖每轮的全树 qsa（7.8万DOM 下毫秒级）；getElementsByClassName
               读内部缓存近似 O(1)，30 窗 dataset 抽查微秒级。
               正确性：新窗必未打标→必处理；一关一开数量抵消也不漏（按标记判断非纯计数）；
               8s 全量档不门控，自愈路径保持。 */
            var liveBoxes = document.getElementsByClassName('chatbox');
            if (!fullSweep) {
                var hasNew = false;
                for (var _d = 0; _d < liveBoxes.length; _d++) {
                    var _ds = liveBoxes[_d].dataset;
                    if (!_ds || _ds.zfRelocated !== '1') { hasNew = true; break; }
                }
                if (!hasNew) return;
            }
            document.querySelectorAll('.chatbox').forEach(function (box) {
                /* 【FPS攻坚·batch3 2026-12-05 alpha】增量/全量双档：MO 路径跳过已完成窗（data 标记），
                   启动首跑与 8s 兜底走全量（重验证+重打标，搬移被外力破坏最多 8s 自愈）。 */
                if (!fullSweep && box.dataset && box.dataset.zfRelocated === '1') return;
                relocateBox(box); fixGarbledName(box);
                if (box.dataset) box.dataset.zfRelocated = '1';
            });
        } catch (e) {}
    }

    // mastercluster / workbench 用 setTimeout/MutationObserver 延迟注入，relocate 同样补跑
    var PENDING = false;
    function schedule() {
        if (PENDING) return; PENDING = true;
        setTimeout(function () { PENDING = false; relocateAll(false); }, 300); /* 【FPS攻坚 2026-12-05】120→300ms 去抖 + batch3 增量档：已搬窗跳过，风暴期只处理新窗 */
    }
    function boot() {
        relocateAll(true);
        try { new MutationObserver(schedule).observe(document.body, { childList: true, subtree: true }); } catch (e) {}
        setInterval(function () { if (!document.hidden) relocateAll(true); }, 8000); /* 【FPS攻坚 2026-12-05】兜底轮询 5s→8s + 隐藏页跳过；batch3 全量档自愈 */
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
    else boot();
})();

/* ==== chatbox-skin.js ==== */
/* ============================================================
 * chatbox-skin.js — 对话框整体风格皮肤切换
 *
 * 10 种风格：默认 / 纸片 paper / 金属 metal / 卡通 cartoon / 酷炫 cool / 极简 minimal / 朴素 plain / 液体 liquid / 科幻 scifi / 玻璃 glass / 霓虹 neon / 木质 wood / 终端 terminal / 像素复古 retro / 折纸 origami / 皮革 leather / 冰晶 ice
 * 颜色不变，只改整体风格（形状/阴影/纹理/描边）。
 * 切换按钮挂在 chatbox-header-row1，选择持久化到 localStorage。
 * ============================================================ */
(function () {
    'use strict';

    var SKINS = [
        { id: '', name: '默认', ico: '◻' },
        { id: 'paper', name: '纸片', ico: '📄' },
        { id: 'metal', name: '金属', ico: '⚙' },
        { id: 'cartoon', name: '卡通', ico: '🎈' },
        { id: 'minimal', name: '极简', ico: '─' },
        /* 大师（跟随系统主题：深色→墨黑，浅色→纸白） */
        { id: 'master', name: '大师', ico: '🖌' },
        { id: 'scifi', name: '科幻', ico: '🛸' },
        { id: 'glass', name: '玻璃', ico: '🧊' },
        { id: 'neon', name: '霓虹', ico: '🌟' },
        { id: 'ice', name: '冰晶', ico: '❄' },
        { id: 'candy', name: '甜蜜', ico: '🍬' },
        { id: 'forest', name: '森系', ico: '🌲' },
    ];
    var KEY = 'zf_chatbox_skin';

    /* 大师皮肤解析：master 本体跟随 html[data-theme]（dark→ink / light→paperwhite）。
       旧值 ink / paperwhite 也迁移为 master，避免老用户停在被淘汰的皮肤上。 */
    function resolveSkin(id) {
        if (id === 'ink' || id === 'paperwhite') id = 'master';
        if (id === 'master') {
            var t = 'dark';
            try { t = document.documentElement.getAttribute('data-theme') || 'dark'; } catch (e) {}
            return t === 'light' ? 'paperwhite' : 'ink';
        }
        return id;
    }

    function getSkin() {
        try {
            /* 优先读服务器持久化设置（UserSettings 双写文件+缓存），保证重启后不丢 */
            if (window.UserSettings && typeof UserSettings.get === 'function') {
                var v = UserSettings.get('zf_chatbox_skin', null);
                if (v !== null && v !== undefined && v !== '') return String(v);
            }
            return localStorage.getItem(KEY) || '';
        } catch (e) { return ''; }
    }

    function applySkin(id, opts) {
        /* 大师皮肤：存储统一归一为 master，落 DOM 时按当前主题解析为 ink/paperwhite */
        var resolved = resolveSkin(id);
        var store = (id === 'ink' || id === 'paperwhite') ? 'master' : (id || '');
        /* 【FPS攻坚·batch3 2026-12-05 alpha】no-op 快路径：body 与全部 .chatbox 已带目标皮肤时
           跳过 DOM 写入遍历（MO 补挂路径常态是「全已涂装」）；持久化仍按 silent 语义执行。 */
        var _noop = false;
        try {
            _noop = resolved
                ? (document.body.getAttribute('data-skin') === resolved &&
                   !document.querySelector('.chatbox:not([data-skin="' + resolved + '"])'))
                : (!document.body.hasAttribute('data-skin') &&
                   !document.querySelector('.chatbox[data-skin]'));
        } catch (eN) { _noop = false; }
        if (_noop) {
            if (!opts || !opts.silent) {
                try { localStorage.setItem(KEY, store); } catch (e) {}
                try { if (window.UserSettings && typeof UserSettings.set === 'function') UserSettings.set('zf_chatbox_skin', store); } catch (e) {}
            }
            return;
        }
        if (resolved) document.body.setAttribute('data-skin', resolved);
        else document.body.removeAttribute('data-skin');
        /* 阶段2: data-skin 下沉——同步挂到每个角色框，全局面板不再经过 body 皮肤 */
        document.querySelectorAll('.chatbox').forEach(function (bx) {
            if (resolved) bx.setAttribute('data-skin', resolved); else bx.removeAttribute('data-skin');
        });
        if (!opts || !opts.silent) {
            try { localStorage.setItem(KEY, store); } catch (e) {}
            /* 双写服务器：private/用户设置/user_settings.json，跨重启/跨浏览器不丢 */
            try { if (window.UserSettings && typeof UserSettings.set === 'function') UserSettings.set('zf_chatbox_skin', store); } catch (e) {}
        }
    }

    /* 主题切换时，大师皮肤跟随重解析（监听 html data-theme 变化） */
    (function watchTheme() {
        var last = null;
        setInterval(function () {
            var t;
            try { t = document.documentElement.getAttribute('data-theme') || ''; } catch (e) { return; }
            if (t === last) return;
            var first = (last === null);
            last = t;
            if (first) return; /* 初次只记录基线 */
            var cur = getSkin();
            if (cur === 'master' || cur === 'ink' || cur === 'paperwhite') applySkin(cur, { silent: true });
        }, 500);
    })();

    function buildMenuHtml() {
        var cur = getSkin();
        var html = '<div class="skin-menu" style="position:absolute;top:100%;right:0;margin-top:6px;z-index:9999;' +
            'background:var(--bg-card,#1e1e2e);border:1px solid var(--border,#444);border-radius:8px;' +
            'padding:6px;display:none;flex-direction:column;gap:2px;min-width:110px;box-shadow:0 8px 24px rgba(0,0,0,.5)">';
        SKINS.forEach(function (s) {
            var sel = s.id === cur;
            html += '<button class="skin-opt" data-skin="' + s.id + '" style="display:flex;align-items:center;gap:8px;' +
                'padding:6px 10px;border:none;border-radius:5px;background:' + (sel ? 'var(--border,#333)' : 'transparent') + ';' +
                'color:var(--text,#ddd);font-size:12px;cursor:pointer;text-align:left;white-space:nowrap">' +
                '<span>' + s.ico + '</span><span>' + s.name + (sel ? ' ✓' : '') + '</span></button>';
        });
        html += '</div>';
        return html;
    }

    function refreshMenus() {
        // 重建所有已打开面板里的菜单 HTML（保持选中态），保持关闭状态
        document.querySelectorAll('.skin-wrap').forEach(function (wrap) {
            var old = wrap.querySelector('.skin-menu');
            var wasOpen = old && old.style.display === 'flex';
            old && old.remove();
            wrap.querySelector('.skin-btn').insertAdjacentHTML('afterend', buildMenuHtml());
            var menu = wrap.querySelector('.skin-menu');
            if (wasOpen) menu.style.display = 'flex';
        });
    }

        function attach(header) {
        // 头部不再注入风格按钮，风格入口统一在主题设置面板
        document.querySelectorAll('.skin-wrap').forEach(function (w) { w.remove(); });
    }

function inject() {
        applySkin(getSkin()); // 应用已保存的皮肤
        document.querySelectorAll('.chatbox-header').forEach(attach);

        // 对话框是动态创建的，监听 DOM 变化持续挂按钮
        // [性能修复] 原实现监听 body 整个子树且每次回调都 querySelectorAll，
        // 聊天流式输出时每秒触发几十次，造成大量 Forced reflow（日志 46ms 重排 / 长任务）。
        // 改为：rAF 节流 + 只监听新增节点（childList 不含 characterData 场景已由 childList 覆盖），
        // 并且仅当新增节点包含/是 .chatbox-header 时才处理。
        var _moPending = false;
        var _lastSkinApply = 0;
        var mo = new MutationObserver(function (muts) {
            if (_moPending) return;
            // 快速过滤：本次变更里若没有任何新增元素节点则直接跳过
            var hasAdded = false;
            for (var i = 0; i < muts.length; i++) {
                if (muts[i].addedNodes.length) { hasAdded = true; break; }
            }
            if (!hasAdded) return;
            _moPending = true;
            requestAnimationFrame(function () {
                _moPending = false;
                /* 【样式一致性修复 2026-12】新建/恢复的对话框补挂当前皮肤 data-skin。
                   根因：applySkin 只在启动时执行一次，之后动态创建的 .chatbox 拿不到
                   data-skin，导致画布上「启动时旧框带皮肤、新框默认」两种样式混存。
                   【FPS攻坚·batch3 2026-12-05 alpha】顺序反转：先查有无新 header，没有就不跑
                   全量 applySkin（3 段查询+每窗写属性）——流式风暴期本回调高频触发而新框稀有，
                   砍掉 95%+ 空转；5s 兜底强制刷一次，防极低速场景（header 未及渲染）漏涂。 */
                var headers = document.querySelectorAll('.chatbox-header:not([data-skin-attached])');
                var _skNow = Date.now();
                if (!headers.length && _skNow - _lastSkinApply < 5000) return;
                try { applySkin(getSkin(), { silent: true }); _lastSkinApply = _skNow; } catch (e) {}
                if (!headers.length) return;
                headers.forEach(function (h) { h.setAttribute('data-skin-attached', '1'); attach(h); });
            });
        });
        mo.observe(document.body, { childList: true, subtree: true });
    }

    function renderPanelGrid() {
        var grid = document.getElementById('skinGrid');
        if (!grid || grid.dataset.done) return;
        grid.dataset.done = '1';
        SKINS.forEach(function (s) {
            var b = document.createElement('button');
            b.className = 'bg-mode-btn';
            b.textContent = s.ico + ' ' + s.name;
            b.title = '对话框风格: ' + s.name;
            b.onclick = function () {
                applySkin(s.id);
                grid.querySelectorAll('.bg-mode-btn').forEach(function (x) { x.style.outline = ''; });
                b.style.outline = '2px solid var(--accent,#0984e3)';
            };
            grid.appendChild(b);
        });
        // 初始选中态
        var cur = getSkin();
        SKINS.forEach(function (s, i) {
            if (s.id === cur && grid.children[i]) grid.children[i].style.outline = '2px solid var(--accent,#0984e3)';
        });
    }

    var pit = setInterval(function () {
        renderPanelGrid();
        var g = document.getElementById('skinGrid');
        if (g && g.dataset.done) clearInterval(pit);
    }, 500);

    window.ChatboxSkin = {
        list: SKINS,
        get: getSkin,
        set: function (id) { applySkin(id); renderPanelGrid(); }
    };

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', inject);
    } else {
        inject();
    }
})();
/* ==== chatbox-panels-template.js ==== */
/* ============================================================
 * chatbox-panels-template.js —— 对话框主体面板模板（唯一出处）
 *
 * 对话框 header 以下的结构：body / toolpanel / logpanel / queue /
 * 导航按钮 / inputrow / configrow / resize。曾在 4 个文件里各复制一份
 * （面板顺序甚至不一致），现统一在这里生成。
 *
 * 依赖：App.buildChatboxHeader（chatbox-header-template.js）
 *
 * 用法：App.buildChatboxPanels({
 *   header:    <header HTML>（必填，通常来自 App.buildChatboxHeader）
 *   bodyHtml:  对话体初始内容（新建路径传欢迎消息，恢复路径传 ''）
 *   panelOrder: 'toolpanel-first'（旧默认）| 'logpanel-first'
 *               兼容历史差异；新代码建议统一 'toolpanel-first'。
 * })
 * ============================================================ */
(function () {
    'use strict';

    window.App = window.App || {};

    function toolPanelHtml() {
        return '<div class="chatbox-toolpanel">' +
            '<div class="chatbox-toolpanel-header">' +
            '<span class="chatbox-toolpanel-title">🔧 工具执行过程</span>' +
            '<span class="chatbox-toolpanel-actions">' +
            '<button class="chatbox-toolpanel-copy" title="复制全部工具执行记录（便于后期排错）">📋 复制记录</button>' +
            '</span>' +
            '<button class="chatbox-toolpanel-close" title="关闭面板">✕</button>' +
            '</div>' +
            '<div class="chatbox-toolpanel-body"></div>' +
            '</div>';
    }

    function logPanelHtml() {
        return '<div class="chatbox-logpanel">' +
            '<div class="logpanel-tabs">' +
            '<span class="logpanel-tab active" data-tab="logs">日志</span>' +
            '<span class="logpanel-tab" data-tab="ctx">上下文</span>' +
            '<span class="logpanel-actions">' +
            '<button class="lp-btn" data-lp-act="copy" title="复制对话和日志">📋 复制</button>' +
            '<button class="lp-btn" data-lp-act="clear" title="清空对话和日志">🗑 清空</button>' +
            '<button class="lp-btn" data-lp-act="close" title="关闭日志面板">✕ 关闭</button>' +
            '</span>' +
            '</div>' +
            '<div class="logpanel-body"></div>' +
            '</div>';
    }

    App.buildChatboxPanels = function (opts) {
        opts = opts || {};
        var header = opts.header || '';
        var bodyHtml = opts.bodyHtml || '';
        var order = opts.panelOrder === 'logpanel-first' ? [logPanelHtml(), toolPanelHtml()] : [toolPanelHtml(), logPanelHtml()];

        return header +
            '<div class="chatbox-body">' + bodyHtml + '</div>' +
            order[0] + order[1] +
            '<div class="chatbox-queue" style="display:none"></div>' +
            '<button class="prev-user-btn" title="定位到上一条用户问题所在的段落"><span>⬆</span></button> ' +
            /* ⚠ 这两个按钮的事件绑定在别处，改这里须同步核对：
               chatbox-03-chat-interaction.js（scroll-bottom-btn / prev-user-btn 绑定）、chatbox-06-chat-actions.js、app.js、app-pipeline.js */
            '<button class="scroll-bottom-btn" title="滚动到底部"><span>▼</span></button>' +
            '<div class="chatbox-inputrow">' +
            '<button class="upload-btn" title="上传文件 / 文件夹">+</button>' +
            '<button class="voice-btn" type="button" title="语音输入"><svg viewBox="0 0 24 24" fill="currentColor" stroke="none" width="16" height="16"><path d="M12 14a3 3 0 0 0 3-3V5a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-3.08A7 7 0 0 0 19 11h-2z"/></svg></button>' +
            '<textarea></textarea>' +
            '<button class="send-btn" title="发送消息"><svg class="send-icon" viewBox="0 0 24 24" fill="currentColor" stroke="none"><line x1="22" y1="2" x2="11" y2="13"></line><polygon points="22 2 15 22 11 13 2 9 22 2"></polygon></svg><svg class="stop-icon" viewBox="0 0 24 24" fill="currentColor" stroke="none"><rect x="6" y="6" width="12" height="12" rx="2"></rect></svg></button>' +
            '</div>' +
            '<div class="chatbox-configrow">' +
            '<button class="cfg-btn cfg-project-btn" data-act="project" title="切换项目">📁<span class="proj-label">切换项目</span></button>' +
            '<button class="cfg-btn cfg-branch-btn" data-act="branch" title="Git 分支：新建 / 选择 / 合并到主分支">git<span class="branch-label">主分支</span></button>' +
            '<div class="model-picker-wrap">' +
            '<button class="model-picker-btn" title="点击选择模型 / 模型ID / 思考强度"><span class="model-picker-name">未选择模型</span><span class="model-picker-arrow">▾</span></button>' +
            '<div class="model-picker-menu mp-horizontal" hidden>' +
            '<div class="mp-cats"></div>' +
            '<div class="mp-row">' +
            '<select class="mp-line-select" title="选择大模型"></select>' +
            '<select class="mp-modelid-input" title="选择模型 ID"></select>' +
            '<select class="mp-re-input" title="思考强度（reasoning_effort）"></select>' +
            '</div>' +
            '</div>' +
            '</div>' +
            '</div>' +
            '<div class="chatbox-resize"><span class="chatbox-resize-handle south-east"></span><span class="chatbox-resize-handle south-west"></span><span class="chatbox-resize-handle south"></span><span class="chatbox-resize-handle east"></span><span class="chatbox-resize-handle west"></span></div>';
    };
})();
;

/* ==== chatbox-input-spark.js ==== */
/* ============================================================
 * chatbox-input-spark.js —— 输入框「灵感召唤」伪 placeholder 浮层
 * 去掉冷冰冰的「输入消息，Enter 发送，Shift+Enter 换行」说明书，
 * 换成会打字、会流光、会轮播的灵感文案，光标一落进输入框即被点燃。
 *
 * 设计要点（对齐本次蜂群收口裁定的技术可行性结论）：
 *  1. 原生 textarea placeholder 已被移除（模板置空），避免 i18n 注入器
 *     (i18n.js translateAttrs 命中 [placeholder]) 把旧句盖回来。
 *  2. 文案用本文件内全局常量数组写入浮层 span，不在任何 i18n 词条表 → 天然豁免。
 *  3. 浮层运行时镜像 textarea 的 font/padding/color 基线，保证与真实光标对齐。
 *  4. 五态：空闲慢轮播 / 聚焦加速 / value 非空立即隐藏退场 / 失焦恢复 / 后台暂停。
 *  5. 按对话实例幂等（_zfSpark 守卫），销毁/重渲染不泄漏定时器。
 * ============================================================ */
(function () {
    'use strict';

    /* ---------- 30 条灵感文案（6 族 × 5，策划定稿版） ---------- */
    var SPARK_LINES = [
        // A 梦想召唤
        '在这里，写下你的第一个梦想吧',
        '你的脑洞，值得被世界看见',
        '把梦里那个画面，说出来',
        '所有伟大的作品，都从一句话开始',
        '别想了，先把它变成现实',
        // B 疯狂创造
        '开始疯狂创造吧！',
        '尽管提，AI 负责把不可能变可能',
        '越离谱越好，这里没有标准答案',
        '给我一句话，我还你一个奇迹',
        '想象力不设限，输入框也不设限',
        // C 悬念挑逗
        '试试输入「我想做个____」',
        '听说点进来的人，都创作出了爆款',
        '你下一个灵感，可能就在这句里',
        '敲点什么？我有点期待',
        '嘘——这里能诞生别人想不到的东西',
        // D 伙伴陪伴
        '我在听，你想聊点什么',
        '别客气，把我当你的创作搭子',
        '今天想一起搞点什么大事情',
        '你不是一个人在创作',
        '说吧，我随时都在状态',
        // E 文艺诗意
        '一字落纸，万象生辉',
        '让灵感像风一样，吹进这里',
        '此刻的空白，是无限的开始',
        '把心跳写成一段提示词',
        '星星落进框里，就成了作品',
        // F 极客行动
        '一句话，召唤一支 AI 工作团',
        '把你的想法，丢进无限画布',
        '别客气，让 AI 替你动手',
        '下一个爆款任务，从这里发出',
        '输入即启动，回车即起飞'
    ];
    // 聚焦态优先池（更有冲劲、更像在对你招手）
    var SPARK_FOCUS_POOL = [1, 5, 6, 8, 9, 13, 17, 25, 28, 29];

    var TYPE_MS = 70;       // 打字机每字间隔
    var HOLD_GAP_MS = 10000; // 整句完成后到下一句的间隔（10秒，避免切换太快）
    var HIDDEN_PROBE_MS = 800; // 宿主窗口被隐藏剔除时的回屏探测间隔（只查 content-visibility，不排版）

    /* ---------- 样式（一次性注入，内联于此以免双副本 CSS 同步） ---------- */
    function ensureStyle() {
        if (document.getElementById('zf-spark-style')) return;
        var css = '' +
            '.chatbox .chatbox-inputrow { position: relative; }' +
            '.zf-input-spark {' +
            '  position:absolute; z-index:2; pointer-events:none;' +
            '  white-space:pre-wrap; overflow:hidden;' +
            '  background:linear-gradient(90deg,#ff6b6b,#ffb347,#ffd93d,#6bcB77,#4d96ff,#9b5de5,#ff6b6b);' +
            '  background-size:300% 100%;' +
            '  -webkit-background-clip:text; background-clip:text;' +
            '  color:transparent; -webkit-text-fill-color:transparent;' +
            '  animation:zfSparkFlow 7s linear infinite;' +
            '  opacity:.92;' +
            '}' +
            '.zf-input-spark .zf-spark-caret {' +
            '  display:inline-block; width:1px; margin-left:1px;' +
            '  transform:translateY(1px);' +
            '  background:currentColor; -webkit-text-fill-color:rgba(160,170,200,.7);' +
            '  animation:zfSparkBlink 1s steps(1) infinite;' +
            '}' +
            '@keyframes zfSparkFlow { to { background-position:300% 0; } }' +
            '@keyframes zfSparkBlink { 50% { -webkit-text-fill-color:transparent; } }' +
            '.qc-sendrow { position: relative; }' +
            '.cs-qs-inputrow { position: relative; }' +
            '[data-theme="light"] .zf-input-spark { opacity:.85; }' +
            /* 硬兜底：强制三处输入框原生 ::placeholder 透明。
               即便 i18n 注入器回填旧"说明书"句，底层灰字也永不可见，
               浮层完全独占显示，杜绝与浮层重叠的体验层风险。 */
            '.chatbox .chatbox-inputrow textarea::placeholder,' +
            '.qc-sendrow textarea::placeholder,' +
            '.cs-qs-inputrow textarea::placeholder' +
            '{ color:transparent !important; opacity:1 !important; }' +
            '.chatbox .chatbox-inputrow textarea::-webkit-input-placeholder,' +
            '.qc-sendrow textarea::-webkit-input-placeholder,' +
            '.cs-qs-inputrow textarea::-webkit-input-placeholder' +
            '{ color:transparent !important; opacity:1 !important; }';
        var s = document.createElement('style');
        s.id = 'zf-spark-style';
        s.textContent = css;
        document.head.appendChild(s);
    }

    /* ---------- 单实例控制器 ---------- */
    function SparkCtl(row, ta) {
        this.row = row;
        this.ta = ta;
        this.bubble = null;
        this.timer = null;
        this.lineIdx = -1;
        this.paused = false;
        this._mkBubble();
        this._bind();
        this._start();
    }

    SparkCtl.prototype._mkBubble = function () {
        if (this.bubble) this.bubble.remove();
        var b = document.createElement('div');
        b.className = 'zf-input-spark';
        b.innerHTML = '<span class="zf-spark-text"></span><span class="zf-spark-caret">&nbsp;</span>';
        this.row.appendChild(b);
        this.bubble = b;
        this.txtEl = b.querySelector('.zf-spark-text');
    };

    // 宿主窗口正被 content-visibility:hidden 跳过渲染（屏外剔除 / i整理关闭态）：其内部任何几何读取
    // 都会逼浏览器强行排版这棵隐藏子树，并每次刷一条 Chrome
    // "Rendering was performed in a subtree hidden by content-visibility."。
    // 灵感文字本就看不见 → 不读几何、打字暂停，低频探测回屏（见 _start）。
    SparkCtl.prototype._hidden = function () {
        return !!(window.zfRenderHidden && this.ta && window.zfRenderHidden(this.ta));
    };

    // 运行时把浮层几何/字体对齐到 textarea，保证与真实光标同位
    SparkCtl.prototype._sync = function () {
        var ta = this.ta, b = this.bubble;
        if (!ta || !b) return;
        if (this._hidden()) return;
        var cs = getComputedStyle(ta);
        b.style.font = cs.font;
        b.style.lineHeight = cs.lineHeight;
        b.style.left = (ta.offsetLeft + parseFloat(cs.paddingLeft)) + 'px';
        b.style.top = (ta.offsetTop + parseFloat(cs.paddingTop)) + 'px';
        b.style.width = (ta.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight)) + 'px';
        b.style.maxHeight = ta.clientHeight + 'px';
    };

    SparkCtl.prototype._nextIdx = function (focus) {
        var pool = focus ? SPARK_FOCUS_POOL : null;
        var n;
        if (pool) {
            do { n = pool[(Math.random() * pool.length) | 0]; } while (n === this.lineIdx && pool.length > 1);
        } else {
            do { n = (Math.random() * SPARK_LINES.length) | 0; } while (n === this.lineIdx);
        }
        this.lineIdx = n;
        return n;
    };

    SparkCtl.prototype._start = function () {
        var self = this;
        this._clear();
        // 仅在未输入文字时显示灵感文字（未聚焦也显示，充当 placeholder），聚焦则切冲劲文案
        var focused = (document.activeElement === this.ta);
        if (this.ta.value || this.paused || !this.bubble.isConnected) {
            if (this.bubble) this.bubble.style.display = 'none';
            return;
        }
        if (this._hidden()) {
            // 宿主窗口被隐藏剔除：不排版、不推进打字；低频探测，回屏后从头开始一句
            this.bubble.style.display = 'none';
            this.timer = setTimeout(function () { self._start(); }, HIDDEN_PROBE_MS);
            return;
        }
        this._sync();
        this.bubble.style.display = '';
        var focus = focused;
        var full = SPARK_LINES[self._nextIdx(focus)];
        var i = 0;
        this.txtEl.textContent = '';
        function step() {
            if (self.paused || !self.bubble.isConnected) return;
            // 打字途中宿主窗口被隐藏剔除 → 转入回屏探测（_start 内判定）
            if (self._hidden()) { self._start(); return; }
            // 有输入内容立即让位停止（未聚焦也继续显示，充当 placeholder）
            if (self.ta.value) {
                self.bubble.style.display = 'none';
                self._clear();
                return;
            }
            self.bubble.style.display = '';
            self._sync();
            if (i <= full.length) {
                self.txtEl.textContent = full.slice(0, i);
                i++;
                self.timer = setTimeout(step, TYPE_MS);
            } else {
                // 整句完成后停留 10 秒再切换下一句
                self.timer = setTimeout(function () { self._start(); }, HOLD_GAP_MS);
            }
        }
        step();
    };

    SparkCtl.prototype._clear = function () {
        if (this.timer) { clearTimeout(this.timer); this.timer = null; }
    };

    SparkCtl.prototype._bind = function () {
        var self = this;
        // focus 立即切冲劲子集 + 加速
        this.ta.addEventListener('focus', function () { if (!self.ta.value) self._start(); });
        // 输入即让位：value 非空隐藏，清空恢复
        this.ta.addEventListener('input', function () {
            if (self.ta.value) { self._clear(); self.bubble.style.display = 'none'; }
            else { self._start(); }
        });
        this.ta.addEventListener('blur', function () {
            if (!self.ta.value && !self.paused) self._start();
        });
        window.addEventListener('resize', function () { self._sync(); });
    };

    SparkCtl.prototype.destroy = function () {
        this._clear();
        this.paused = true;
        if (this.bubble) this.bubble.remove();
        if (this.ta) this.ta._zfSpark = null;
    };

    /* ---------- 扫描所有对话输入框，逐实例幂等挂载 ---------- */
    /* 三处灵感输入框：主对话框 / 快捷创建条 / 任务面板快发条 */
    var SPARK_TARGETS = [
        ['.chatbox .chatbox-inputrow textarea', '.chatbox-inputrow'],
        ['.qc-sendrow textarea', '.qc-sendrow'],
        ['.cs-qs-inputrow textarea', '.cs-qs-inputrow']
    ];
    var SPARK_TA_SELECTOR = SPARK_TARGETS.map(function (t) { return t[0]; }).join(', ');

    function scan(root) {
        ensureStyle();
        var doc = root || document;
        SPARK_TARGETS.forEach(function (t) {
            doc.querySelectorAll(t[0]).forEach(function (ta) {
                var row = ta.closest(t[1]);
                if (!row) return;
                if (ta._zfSpark) {
                    // 重渲染保护：若原实例脱离文档，则重建
                    if (!ta._zfSpark.bubble || !ta._zfSpark.bubble.isConnected) {
                        ta._zfSpark._mkBubble(); ta._zfSpark._start();
                    }
                    return;
                }
                ta._zfSpark = new SparkCtl(row, ta);
            });
        });
    }

    /* ---------- 后台隐藏暂停（省电），回前台恢复 ---------- */
    document.addEventListener('visibilitychange', function () {
        var hidden = document.hidden;
        document.querySelectorAll(SPARK_TA_SELECTOR).forEach(function (ta) {
            var c = ta._zfSpark;
            if (!c) return;
            if (hidden) { c.paused = true; c._clear(); }
            else {
                c.paused = false;
                if (document.contains(ta) && !ta.value) c._start();
            }
        });
    });

    /* ---------- 启动：DOM ready + MutationObserver 监听新建对话 ---------- */
    function boot() {
        scan(document);
        var t = null;
        var mo = new MutationObserver(function () {
            if (t) clearTimeout(t);
            t = setTimeout(function () { scan(document); }, 200); // 节流，防重渲染风暴
        });
        mo.observe(document.body, { childList: true, subtree: true });
        // 对外暴露：对话销毁时可调用 _zfSpark.destroy() 清理
        window.ZfSpark = { scan: scan, lines: SPARK_LINES };
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
    else boot();
})();
;

/* ==== chatbox-font-zoom.js ==== */
/* ============================================================
 * chatbox-font-zoom.js —— 对话框字体缩放快捷键
 *
 * Ctrl + 加号(+)/等号(=) 放大 | Ctrl + 减号(-) 缩小 | Ctrl + 0 还原
 * 档位存 localStorage（key: zf-chatbox-font-zoom），刷新后保持。
 * 作用范围：消息正文 / 输入框 / 时间戳（经 --chatbox-font-scale 变量联动）。
 * 缩放范围 0.7 ~ 2.0，步进 0.1，toast 提示当前百分比。
 * ============================================================ */
(function () {
    'use strict';

    var STORE_KEY = 'zf-chatbox-font-zoom';
    var MIN = 0.7, MAX = 2.0, STEP = 0.1;
    var DEFAULT = 1.0;

    function loadScale() {
        var v = parseFloat(localStorage.getItem(STORE_KEY));
        if (isNaN(v)) return DEFAULT;
        return Math.min(MAX, Math.max(MIN, v));
    }

    function saveScale(s) {
        try { localStorage.setItem(STORE_KEY, String(s)); } catch (e) { /* 忽略 */ }
    }

    // 生效目标：优先鼠标悬停的对话框，其次焦点所在，否则全部对话框
    function targetBoxes() {
        var boxes = Array.prototype.slice.call(document.querySelectorAll('.chatbox'));
        if (!boxes.length) return [];
        var hovered = boxes.filter(function (b) { return b.matches(':hover'); });
        if (hovered.length) return hovered;
        var focused = boxes.filter(function (b) { return b.contains(document.activeElement); });
        if (focused.length) return focused;
        return boxes;
    }

    function applyScale(scale, boxes) {
        (boxes || document.querySelectorAll('.chatbox')).forEach(function (box) {
            box.style.setProperty('--chatbox-font-scale', scale);
        });
    }

    function toast(msg) {
        if (typeof window.zfToast === 'function' && window.zfToast !== toast) { window.zfToast(msg); return; }
        var t = document.createElement('div');
        t.textContent = msg;
        t.style.cssText = 'position:fixed;bottom:80px;left:50%;transform:translateX(-50%);z-index:999999;background:rgba(20,24,32,.92);color:#ffe9a8;font-size:13px;padding:6px 14px;border-radius:8px;border:1px solid rgba(255,220,120,.45);pointer-events:none;transition:opacity .3s;';
        document.body.appendChild(t);
        setTimeout(function () { t.style.opacity = '0'; }, 900);
        setTimeout(function () { t.remove(); }, 1300);
    }

    document.addEventListener('keydown', function (e) {
        if (!(e.ctrlKey || e.metaKey) || e.altKey) return;

        var key = e.key;
        var isPlus = (key === '+' || key === '=' || e.code === 'NumpadAdd' || e.code === 'Equal');
        var isMinus = (key === '-' || e.code === 'NumpadSubtract');
        var isReset = (key === '0' || e.code === 'Numpad0');
        if (!isPlus && !isMinus && !isReset) return;

        var boxes = targetBoxes();
        if (!boxes.length) return; // 没有对话框时不接管

        e.preventDefault();
        e.stopPropagation();

        var scale = loadScale();
        if (isPlus) scale = Math.min(MAX, Math.round((scale + STEP) * 10) / 10);
        else if (isMinus) scale = Math.max(MIN, Math.round((scale - STEP) * 10) / 10);
        else scale = DEFAULT;

        saveScale(scale);
        applyScale(scale, boxes);
        toast('对话框字体 ' + Math.round(scale * 100) + '%' + (scale === DEFAULT ? '（已还原）' : ''));
    }, true);

    function boot() { applyScale(loadScale()); }
    // 【2026-10-23】把样式化 toast 挂为全局 zfToast，替换原生 alert 弹窗（后台任务等页面复用）
    window.zfToast = toast;
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', boot);
    } else {
        boot();
    }
})();
;

/* ==== chatbox-input-wheel-line.js ==== */
/* ============================================================
 * chatbox-input-wheel-line.js
 * 输入框滚轮「整行滚动」优化。
 *
 * 背景：对话框 / 快捷创建条 / 任务面板快发条的 textarea 设置了固定
 * max-height + overflow-y:auto，文字超过可视行数后会出现内部滚动条。
 * 浏览器原生滚轮以「像素」为单位滚动，一次滚轮位移与行高（line-height）
 * 不成整数倍，导致可视区顶部停在半行处，文字被「半截半截」裁剪，阅读体验差。
 *
 * 方案：在这些输入框上拦截 wheel 事件，改为按「整行」滚动，并把 scrollTop
 * 对齐到行高的整数倍，保证每次滚动恰好一行、且始终显示完整行（不出现半截字）。
 * 用 document 级委托监听（capture + passive:false），无需逐实例挂载，
 * 新建对话框 / 动态重建输入框同样生效。
 * ============================================================ */
(function () {
    'use strict';

    // 命中这些输入框才接管滚轮（与 chatbox-input-spark.js 的目标保持一致）
    var TARGETS = [
        '.chatbox .chatbox-inputrow textarea',
        '.qc-sendrow textarea',
        '.cs-qs-inputrow textarea'
    ];

    function matchTarget(el) {
        if (!el || !el.closest) return null;
        for (var i = 0; i < TARGETS.length; i++) {
            var box = el.closest(TARGETS[i]);
            if (box) return box;
        }
        return null;
    }

    // 取单行像素高度：优先 computed line-height，回退 fontSize*1.4
    function lineHeightOf(ta) {
        var lh = parseFloat(getComputedStyle(ta).lineHeight);
        if (!lh || isNaN(lh)) {
            var fs = parseFloat(getComputedStyle(ta).fontSize) || 14;
            lh = fs * 1.4;
        }
        return lh;
    }

    document.addEventListener('wheel', function (e) {
        var ta = matchTarget(e.target);
        if (!ta) return;
        // 内容未超出可视区（无需滚动）时不拦截，保留正常行为
        if (ta.scrollHeight - ta.clientHeight <= 1) return;

        e.preventDefault();
        e.stopPropagation();

        var lh = lineHeightOf(ta);
        var max = ta.scrollHeight - ta.clientHeight;
        var dir = e.deltaY > 0 ? 1 : (e.deltaY < 0 ? -1 : 0);
        if (dir === 0) return;

        // 归一化 deltaMode：0=像素, 1=行(Firefox), 2=页。先把 deltaY 折算成像素，
        // 否则 Firefox 行模式下 deltaY 表示"行数"，除以 lh 会算出 0。
        var factor = e.deltaMode === 1 ? lh : (e.deltaMode === 2 ? ta.clientHeight : 1);
        var deltaPx = Math.abs(e.deltaY) * factor;

        // 一次滚轮约 100~120px，按行高换算滚几行，至少 1 行、最多可视行数
        var visibleLines = Math.max(1, Math.floor(ta.clientHeight / lh));
        var lines = Math.max(1, Math.min(visibleLines, Math.round(deltaPx / lh)));

        // 以「整行」为步进，并把结果对齐到行边界，杜绝半截
        var next = Math.round((ta.scrollTop + dir * lines * lh) / lh) * lh;
        if (next < 0) next = 0;
        if (next > max) next = max;
        ta.scrollTop = next;
    }, { passive: false, capture: true });
})();
;
