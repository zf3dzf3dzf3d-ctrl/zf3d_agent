/* bundle_assets.py 生成（fix4 白屏税治理）：勿手改，改源文件后重跑 --apply */
/* ==== zf-arrow-core.js ==== */
/* ============================================================
 * zf-arrow-core.js —— 全队箭头公共内核 v1.2
 * 职责（所有箭头壳文件共用，禁止各壳再自造）：
 *   1. SVG 箭头绘制（杆 + 三角头 + 反旋转徽标胶囊）
 *   2. 统一 rAF 跟随循环（合帧：全队箭头一个 tick，空载停机防掉帧）
 *   3. 尺寸分级注册表：main(大) / sub(小) / swarm(总箭头) / manual(手动)
 *   4. z-index 收敛枚举（BASE/HOVER 只在这里定义）
 *   5. 熔断型持久化恢复：对端 chatbox 已删 → 直接清档终止，杜绝无限恢复循环（thinker v27/v28 OOM 实锤）
 *   6. 悬停提升互斥：同一时刻只有一只箭头处于 HOVER 层
 *   7. 类型注册表 ZFArrow.registerType：新角色零内核改动接入
 * 用法：
 *   ZFArrow.create({ srcId, dstId, type, statuses, getStatus,
 *                    onClick, noteInput, persistKey, restore, onChange })
 * 历史教训已内建：
 *   - 【空载停机】pairs.length===0 时不再续帧（race L636 同款语义）
 *   - 【缩放保底】canvasScale 夹取 0.35~1，缩放帧不清 scale 防回跳
 *   - 【角度插值】±180 归一化防绕圈跳变
 * ============================================================ */
(function () {
  'use strict';
  if (window.ZFArrow) return; /* 防热更新重复注册 */

  var SVG_NS = 'http://www.w3.org/2000/svg';

  /* ---------- 类型注册表（尺寸分级核心） ---------- */
  var TYPES = {
    /* main：主对话派出的角色箭头（大号） */
    main:   { w: 240, h: 72, stem: 162, headX: 162, headTip: 234, headHalf: 30,
              stroke: 9, badgeFs: 18, badgeH: 30, badgeRy: 15, zBase: 5000, zHover: 9300 },
    /* sub：主对话 ↔ 子对话之间的小箭头（约 main 的 60%） */
    sub:    { w: 144, h: 44, stem: 96,  headX: 96,  headTip: 140, headHalf: 18,
              stroke: 5, badgeFs: 12, badgeH: 20, badgeRy: 10, zBase: 5000, zHover: 9300 },
    /* swarm：1:N 蜂群总箭头（大号 + 粗杆） */
    swarm:  { w: 240, h: 72, stem: 162, headX: 162, headTip: 234, headHalf: 30,
              stroke: 11, badgeFs: 18, badgeH: 30, badgeRy: 15, zBase: 5000, zHover: 9300 },
    /* manual：画布手动拖拽箭头（中号）。注：app-canvas-arrows.js 为画布连线层非箭头体系，未迁内核，此型作为注册表预留档位保留 */
    manual: { w: 190, h: 56, stem: 128, headX: 128, headTip: 186, headHalf: 24,
              stroke: 7, badgeFs: 15, badgeH: 25, badgeRy: 12, zBase: 4000, zHover: 9300 }
  };
  var Z_BASE = 5000, Z_HOVER = 9300;
  var _hovered = null; /* 悬停互斥：同一时刻只有一只箭头在 HOVER 层 */

  function registerType(name, cfg) {
    /* 允许新角色/协议注入新尺寸类型（_isTeam_ 协议化接入点），零内核改动 */
    TYPES[name] = Object.assign({ zBase: Z_BASE, zHover: Z_HOVER }, TYPES.main, cfg);
  }

  /* ---------- 全部箭头实例（内核唯一清单，统一循环驱动） ---------- */
  var instances = []; /* [{ cfg, el, svg, badge, noteEl, pair data..., _lx,_ly,_ang,_tf }] */

  function scaleOf() {
    try {
      return (window.App && App.canvasScale) ? Math.max(0.35, Math.min(1, App.canvasScale())) : 1;
    } catch (e) { return 1; }
  }
  function centerOf(chat) {
    var r = chat.el.getBoundingClientRect();
    /* 兜底：元素不可见/宽高为 0（如总结框已关闭但连线未清档）→ 返回 null，
       tick 里据此跳过定位，避免箭头被钉在 (0,0) 左上角 */
    if (!r.width && !r.height) return null;
    return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
  }

  /* ---------- SVG 构造（杆 + 头 + 徽标，徽标胶囊居中线段中点） ---------- */
  function buildSvg(t, colors, badgeInit, extraDefs) {
    var cx = (6 + t.stem) / 2; /* 徽标中心 = 杆（线段）正中点 */
    var svg = '<svg width="' + t.w + '" height="' + t.h + '" viewBox="0 0 ' + t.w + ' ' + t.h +
      '" xmlns="' + SVG_NS + '" style="overflow:visible">' +
      '<line class="zfa-line" x1="6" y1="' + (t.h / 2) + '" x2="' + t.stem + '" y2="' + (t.h / 2) +
      '" stroke="' + colors.line + '" stroke-width="' + t.stroke + '" stroke-linecap="round"/>' +
      '<polygon class="zfa-head" points="' + t.headX + ',' + (t.h / 2 - t.headHalf) + ' ' + t.headTip + ',' + (t.h / 2) + ' ' + t.headX + ',' + (t.h / 2 + t.headHalf) +
      '" fill="' + colors.line + '" stroke="' + (colors.headStroke || colors.line) + '" stroke-width="' + Math.max(2, t.stroke / 3) + '"/>' +
      '<g class="zfa-badge">' +
      '<rect class="zfa-badge-rect" x="' + (cx - 34) + '" y="' + (t.h / 2 - t.badgeH / 2) + '" width="68" height="' + t.badgeH + '" rx="' + t.badgeRy + '" fill="' + colors.line + '" opacity="0.95"/>' +
      '<text class="zfa-badge-text" x="' + cx + '" y="' + (t.h / 2) + '" dominant-baseline="central" text-anchor="middle" font-size="' + t.badgeFs +
      '" font-weight="bold" fill="' + (colors.badgeText || '#1a0a2e') + '" font-family="sans-serif">' + (badgeInit || '') + '</text>' +
      '</g>' + (extraDefs || '') +
      '<style>.zfa-flow{animation:zfaFlow 1s linear infinite;}@keyframes zfaFlow{to{stroke-dashoffset:-24;}}</style>' +
      '</svg>';
    return svg;
  }

  /* ---------- 状态应用（颜色/徽标/流动/悬浮提示） ---------- */
  function applyStatus(inst) {
    var t = TYPES[inst.type] || TYPES.main;
    var st = (inst.statuses && inst.statuses[inst.status]) || { color: '#9e9e9e', text: '未知', flow: false };
    var svg = inst.svg;
    if (!svg) return;
    var line = svg.querySelector('.zfa-line');
    var head = svg.querySelector('.zfa-head');
    var badgeRect = svg.querySelector('.zfa-badge-rect');
    var badgeText = svg.querySelector('.zfa-badge-text');
    if (line) line.setAttribute('stroke', st.color);
    if (head) { head.setAttribute('fill', st.color); head.setAttribute('stroke', st.color); }
    if (badgeRect) badgeRect.setAttribute('fill', st.color);
    var label = (typeof st.label === 'function' ? st.label(inst) : (st.text + (inst.rounds > 0 ? '·第' + inst.rounds + '轮' : '')));
    if (badgeText) {
      badgeText.textContent = label;
      if (badgeRect) {
        var tw = 0;
        try { tw = badgeText.getComputedTextLength(); } catch (e) {}
        if (!tw || !isFinite(tw)) {
          var cw = 0;
          for (var ci = 0; ci < label.length; ci++) cw += label.charCodeAt(ci) > 255 ? t.badgeFs : t.badgeFs * 0.55;
          tw = cw;
        }
        var w = Math.max(40, Math.round(tw + t.badgeFs));
        badgeRect.setAttribute('width', w);
        var cx = (6 + t.stem) / 2; /* 与 buildSvg 一致：线段正中点 */
        badgeRect.setAttribute('x', cx - w / 2);
      }
    }
    if (st.flow) { line.setAttribute('stroke-dasharray', '14 10'); line.classList.add('zfa-flow'); }
    else { line.removeAttribute('stroke-dasharray'); line.classList.remove('zfa-flow'); }
    inst.el.style.filter = 'drop-shadow(0 0 8px ' + st.color + ')';
    if (inst.getTitle) {
      try { inst.el.title = inst.getTitle(inst, st); } catch (e) {}
    }
    inst.el.dataset.status = inst.status;
    inst.el.dataset.type = inst.type;
  }

  function setStatus(inst, status) {
    var _from = inst.status;
    inst.status = status;
    applyStatus(inst);
    /* 【bugfix 2026-11-22】原 if (inst.cfg.persistKey) 恒抛 TypeError：create() 只把 cfg
       展开到 inst 自身（Object.assign），从未挂 .cfg 属性 → 本行必抛且被上层 try/catch
       静默吞掉 → 送出/回注的 sendTo（壳内紧跟 setStatus 之后）从未执行、箭头状态机瘫痪。
       改读 inst 自身属性（shell 均传 persistKey+persist，展开后就在 inst 上） */
    if (inst.persistKey && inst.persist) { try { inst.persist(); } catch (e) {} }
    notifyMinimap();
    /* 【v1.1 受击特效钩子】状态迁移统一广播：zf-arrow-fx.js 软引用接入（策划案
       docs/策划案-父子箭头受击特效-v1.md §5.1），fx 未加载/报错零影响 */
    try { if (window.__zfArrowFxHook) window.__zfArrowFxHook(inst, _from, status); } catch (e) {}
  }

  /* ---------- 悬停提升（互斥） ---------- */
  function hoverUp(inst) {
    if (_hovered && _hovered !== inst && _hovered.el) _hovered.el.style.zIndex = TYPES[_hovered.type].zBase;
    _hovered = inst;
    inst.el.style.zIndex = TYPES[inst.type].zHover;
  }
  function hoverDown(inst) {
    if (_hovered === inst) _hovered = null;
    inst.el.style.zIndex = TYPES[inst.type].zBase;
  }

  /* ---------- 箭头创建 ---------- */
  /*
   * cfg = {
   *   srcId, dstId        : 两端 chatbox id
   *   type                : 'main'|'sub'|'swarm'|'manual'|注册的任意类型
   *   colors              : { line, headStroke?, badgeText? }
   *   statuses            : { statusName: {color, text, flow, label?} }
   *   badge               : 初始徽标文字
   *   state               : 'toDst' | 'toSrc'（初始方向）
   *   noteInput           : true → 悬停出现补充说明输入框（内核托管 show/hide/z 层）
   *   onClick(inst)       : 点击回调（传参取 takeNote()/方向切换由壳自己决定）
   *   persistKey          : localStorage key（壳提供 persist/restore 时才用）
   *   persist(insts)      : 壳的存档函数
   *   getTitle(inst, st)  : title 提示
   *   extraDefs           : 额外 svg defs 字符串
   * }
   */
  function create(cfg) {
    if (!cfg || !cfg.srcId || !cfg.dstId) return null;
    var t = TYPES[cfg.type] || TYPES.main;
    var el = document.createElement('div');
    el.className = 'zf-arrow-core';
    el.style.cssText = 'position:fixed;left:0;top:0;z-index:' + t.zBase + ';cursor:pointer;pointer-events:auto;' +
      'filter:drop-shadow(0 0 8px rgba(179,136,255,.9));user-select:none;transition:transform .25s;';
    el.innerHTML = buildSvg(t, cfg.colors || { line: '#90a4ae' }, cfg.badge, cfg.extraDefs) +
      (cfg.noteInput ?
        '<div class="zfa-note" style="position:absolute;left:10px;top:' + (t.h + 12) + 'px;width:' + (t.w - 20) + 'px;opacity:0;pointer-events:none;transition:opacity .2s;z-index:2;">' +
        '<input type="text" placeholder="✎ 补充说明（点箭头时一并送达）" style="width:100%;box-sizing:border-box;background:rgba(20,8,40,.92);border:1px solid rgba(179,136,255,.55);border-radius:10px;color:#f3eaff;font-size:12px;padding:6px 9px;outline:none;box-shadow:0 0 12px rgba(179,136,255,.35);" />' +
        '</div>' : '');
    document.body.appendChild(el);

    var inst = Object.assign({}, cfg);
    inst.el = el;
    inst.svg = el.querySelector('svg');
    inst.badge = el.querySelector('.zfa-badge');
    inst.type = cfg.type || 'main';
    inst.state = cfg.state || 'toDst';
    inst.status = cfg.status || (cfg.statuses && Object.keys(cfg.statuses)[0]) || 'pending';
    inst.rounds = cfg.rounds || 0;

    /* 补充说明输入框：内核统一托管（含 v37 防遮挡悬停提升） */
    if (cfg.noteInput) {
      (function () {
        var note = el.querySelector('.zfa-note');
        var inp = el.querySelector('.zfa-note input');
        if (!note || !inp) return;
        inp.addEventListener('mousedown', function (e) { e.stopPropagation(); });
        inp.addEventListener('click', function (e) { e.stopPropagation(); });
        inp.addEventListener('keydown', function (e) {
          e.stopPropagation();
          if (e.key === 'Enter' && inp.value.trim()) {
            e.preventDefault();
            inst.note = inp.value.trim();
            try { cfg.onClick(inst); } catch (e2) {}
            inp.value = ''; inst.note = '';
            hideNow();
          } else if (e.key === 'Enter') { e.preventDefault(); hideNow(); }
        });
        inp.addEventListener('input', function () { inst.note = inp.value; });
        var docDown = function (e) {
          if (!el.isConnected) { document.removeEventListener('mousedown', docDown); return; }
          if (!el.contains(e.target) && !note.contains(e.target)) hideNow();
        };
        document.addEventListener('mousedown', docDown);
        var hideTimer = null;
        function showNote() {
          if (hideTimer) { clearTimeout(hideTimer); hideTimer = null; }
          hoverUp(inst);
          note.style.opacity = '1'; note.style.pointerEvents = 'auto';
        }
        function hideNote() {
          if (document.activeElement === inp) return;
          hideTimer = setTimeout(function () {
            if (document.activeElement === inp) return;
            note.style.opacity = '0'; note.style.pointerEvents = 'none'; inp.blur();
            hoverDown(inst);
          }, 350);
        }
        function hideNow() {
          if (hideTimer) { clearTimeout(hideTimer); hideTimer = null; }
          note.style.opacity = '0'; note.style.pointerEvents = 'none'; inp.blur();
          hoverDown(inst);
        }
        el.addEventListener('mouseenter', showNote);
        el.addEventListener('mouseleave', hideNote);
        note.addEventListener('mouseenter', showNote);
        note.addEventListener('mouseleave', hideNote);
        inp.addEventListener('focus', showNote);
        inp.addEventListener('blur', hideNote);
        inst._hideNoteNow = hideNow;
        inst._takeNote = function () {
          var v = '';
          try {
            if (inp.value.trim()) { v = inp.value.trim(); inp.value = ''; inst.note = ''; }
            else if (inst.note && String(inst.note).trim()) { v = String(inst.note).trim(); inst.note = ''; }
          } catch (e) {}
          return v ? '\n\n【补充说明】\n' + v : '';
        };
      })();
    }

    el.addEventListener('click', function (ev) {
      ev.stopPropagation();
      if (cfg.onClick) { try { cfg.onClick(inst); } catch (e) {} }
    });

    /* 去重：同 src/dst/type 已有存活箭头 → 移除刚创建的多余 DOM（防孤儿钉在左上角 (0,0)）+ 返回旧实例 */
    for (var i = 0; i < instances.length; i++) {
      var o = instances[i];
      if (o.srcId === cfg.srcId && o.dstId === cfg.dstId && o.type === inst.type &&
          o.el && o.el.isConnected) { el.remove(); return o; }
    }
    instances.push(inst);
    applyStatus(inst);
    /* 【v1.2 创建广播】派出小队=建箭头即送出（crew-actions 派单路径不经过 setStatus），
       from=null 供 fx 区分于状态迁移（fx 自行抑制页面刷新 restore 风暴） */
    try { if (window.__zfArrowFxHook) window.__zfArrowFxHook(inst, null, inst.status); } catch (e) {}
    if (cfg.persistKey && cfg.persist) { try { cfg.persist(); } catch (e) {} }
    ensureLoop();
    notifyMinimap();
    return inst;
  }

  function findInst(srcId, dstId, type) {
    for (var i = 0; i < instances.length; i++) {
      var o = instances[i];
      if (o.srcId === srcId && o.dstId === dstId && (!type || o.type === type) && o.el && o.el.isConnected) return o;
    }
    return null;
  }

  function remove(inst) {
    var i = instances.indexOf(inst);
    if (i >= 0) instances.splice(i, 1);
    hoverDown(inst);
    if (inst.el) inst.el.remove();
    ensureLoop();
  }

  function notifyMinimap() {
    try {
      if (App._minimapDraw) App._minimapDraw();
      else if (App.updateMinimap) App.updateMinimap();
    } catch (e) {}
  }

  /* ---------- 统一 rAF 循环（合帧：全队一个 tick） ---------- */
  var _rafId = 0;
  function tick() {
    _rafId = 0;
    try {
      var sc = scaleOf();
      for (var i = instances.length - 1; i >= 0; i--) {
        var p = instances[i];
        var src = findChat(p.srcId), dst = findChat(p.dstId);
        if (!p.el || !p.el.isConnected || !src || !dst) {
          /* 【v1.4 宽限熔断 2026-11-28 alpha】落空不再立即熔断——哨兵重建协作窗时序为
             「旧窗真删 → createChatBox 换新 id → mapId(旧,新) 登记」（app-monitor L102/L338），
             重建窗口期内 findChat(旧id) 必然落空，v1.3 的立即清档会删掉存档记录，
             mapId 登记后 restore 无档可复 = 箭头永久消失（换个马甲重现「重启后子箭头没了」）。
             改为 10s 宽限钟：落空只隐藏（onMissing(true) 只隐藏不删，thinker/verify/collab 壳语义已核），
             两端任一恢复 → 清钟复活；超过 10s（600 帧）仍落空 → 真熔断清档（v1.3 僵尸清理语义保留）。 */
          if (p.el && !p.el.isConnected) {
            /* 元素被外力拔除（壳 dispose/真删）→ 无宽限直接熔断，防僵尸 DOM */
            if (p.onGone) { try { p.onGone(p); } catch (e) {} }
            instances.splice(i, 1);
            if (p.persistKey && p.persist) { try { p.persist(); } catch (e) {} }
            continue;
          }
          var _nowMiss = Date.now();
          if (!p._fuseAt) p._fuseAt = _nowMiss;
          if (_nowMiss - p._fuseAt < 10000) {
            /* 宽限期内：只隐藏保活（激活原死代码 onMissing(true) 语义），不定位不熔断 */
            if (p.onMissing) { try { p.onMissing(p, true); } catch (e) {} }
            continue;
          }
          /* 宽限期已过仍落空 → 真熔断清档 */
          if (p.onGone) { try { p.onGone(p); } catch (e) {} }
          instances.splice(i, 1);
          if (p.persistKey && p.persist) { try { p.persist(); } catch (e) {} }
          continue;
        }
        /* 两端都在 → 清宽限钟 + 复活（原重查死代码删除：src/dst 已非空，重查恒非空恒 missing=false） */
        if (p._fuseAt) {
          p._fuseAt = 0;
          if (p.onMissing) { try { p.onMissing(p, false); } catch (e) {} }
        }
        if (p.detect) { try { p.detect(p); } catch (e) {} }
        var a = centerOf(src), b = p.getDst ? p.getDst(p) : centerOf(dst);
        if (!a || !b) {
          /* 任一端坐标无效（隐藏/0尺寸）→ 隐藏箭头并跳过本帧定位，防止钉在左上角 (0,0) */
          if (p.el && p.el.style.display !== 'none') p.el.style.display = 'none';
          continue;
        }
        if (p.el && p.el.style.display === 'none') p.el.style.display = '';
        var t = TYPES[p.type] || TYPES.main;
        var mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2;
        var lx = mx - t.w / 2, ly = my - t.h / 2;
        if (p._lx !== lx || p._ly !== ly) {
          p.el.style.left = lx + 'px';
          p.el.style.top = ly + 'px';
          p._lx = lx; p._ly = ly;
        }
        /* 缩放跟随（保底 0.35，围绕中点缩放） */
        p.el.style.transformOrigin = (t.w / 2) + 'px ' + (t.h / 2) + 'px';
        var ang = Math.atan2(b.y - a.y, b.x - a.x) * 180 / Math.PI;
        if (p.state === 'toSrc') ang += 180;
        if (typeof p._ang === 'number') {
          var d = ang - p._ang;
          while (d > 180) { ang -= 360; d = ang - p._ang; }
          while (d < -180) { ang += 360; d = ang - p._ang; }
        }
        p._ang = ang;
        var tf = 'rotate(' + ang + 'deg)';
        var tfBadge = 'rotate(' + (-ang) + 'deg)';
        var baseTf = sc < 0.99 ? 'scale(' + sc + ')' : '';
        if (p._tf !== tf || p._tfSc !== baseTf) {
          p.el.style.transform = baseTf; /* 恢复本帧 scale，避免清掉缩放导致回跳闪烁 */
          var svg = p.svg;
          if (svg) {
            svg.style.transformOrigin = (t.w / 2) + 'px ' + (t.h / 2) + 'px';
            svg.style.transition = 'transform .25s';
            svg.style.transform = tf;
          }
          if (p.badge) {
            /* 【v5 修复·压线】徽标中心在杆中点 (6+stem)/2 而非 SVG 中心 w/2，
               反向旋转必须围绕徽标自身中心，否则旋转后文字胶囊会飘离线段压到箭头上 */
            var _bcx = (6 + t.stem) / 2;
            p.badge.style.transformOrigin = _bcx + 'px ' + (t.h / 2) + 'px';
            p.badge.style.transition = 'none';
            p.badge.style.transform = tfBadge;
          }
          p._tf = tf; p._tfSc = baseTf;
        }
      }
    } finally {
      /* 【空载停机】无箭头不再无条件续帧（race L636 同款语义，防 60fps 空转掉帧） */
      _rafId = instances.length ? requestAnimationFrame(tick) : 0;
    }
  }
  function ensureLoop() {
    if (!_rafId) _rafId = requestAnimationFrame(tick);
  }
  setInterval(ensureLoop, 1000); /* 兜底：实例被外部 create 后循环自愈 */

  function findChat(id) {
    try {
      if (window.App && App.findChatBox) return App.findChatBox(id);
      var list = (window.App && App.chatBoxes) || [];
      for (var i = 0; i < list.length; i++) { if (String(list[i].id) === String(id)) return list[i]; }
    } catch (e) {}
    return null;
  }

  /* ---------- 熔断型恢复 + 宽限期（v7.2.1 bravo 防重启误删） ---------- */
  /*
   * restore({ key, type, rebuild(data) → inst | null })
   * rebuild 返回 null（如 findChat 落空）→ 该条不再立即剔除！
   * 【v7.2.1】记录首次落空时间戳 _missAt 进存档，宽限期（30分钟）内保留：
   *   服务器重启后对话池异步恢复常慢于本模块首次 restore，旧逻辑立即回写剔除
   *   会把还活着的箭头永久误删（用户痛点「重启后箭头丢失」实锤根因）。
   *   持续落空超 30 分钟才判真死剔除——真删除场景语义保留，恢复慢场景不再误删。
   * 壳层重试循环每轮调 restore 即自然重试，无需额外机制。
   */
  function restore(opts) {
    var raw = null;
    try { raw = localStorage.getItem(opts.key); } catch (e) { return 0; }
    if (!raw || raw === '[]' || raw === 'null') return 0;
    var arr = null;
    try { arr = JSON.parse(raw); } catch (e) { return 0; }
    if (!Array.isArray(arr)) return 0;
    var kept = [], restored = 0;
    var _now = Date.now();
    var GRACE_MS = 7 * 24 * 60 * 60 * 1000; /* 【v7.6 charlie】30min→7天：跨关机 _missAt 残留场景（上次落空未及复活就关机，次日开机已超30min直接真死）是「重启后箭头消失」主根因之一；7天=窗真删语义保留 */
    arr.forEach(function (d) {
      var inst = null;
      try { inst = opts.rebuild(d); } catch (e) { inst = null; }
      if (inst && inst.el && inst.el.isConnected) {
        restored++;
        if (d && typeof d === 'object') { delete d._missAt; delete d._fuseAt; /* 复活清宽限戳（_fuseAt=v1.4 tick 侧宽限钟） */ }
        kept.push(d);
        return;
      }
      if (!d || typeof d !== 'object') return; /* 脏数据直接剔 */
      if (!d._missAt) d._missAt = _now;        /* 首次落空：起宽限钟 */
      if (_now - d._missAt < GRACE_MS) { kept.push(d); return; } /* 宽限期内：保住 */
      /* 宽限期已过仍未复活：真死，熔断剔除 */
    });
    var _out = JSON.stringify(kept);
    if (_out !== raw) { try { localStorage.setItem(opts.key, _out); } catch (e) {} }
    if (restored) ensureLoop();
    return restored;
  }

  /* ---------- 公开 API ---------- */
  /* 【v7.6 charlie·id 迁移映射】v7.5 哨兵重建协作窗用 createChatBox 生成新 id，
     箭头存档记的是旧 id → findChat 永远落空 → 宽限期后被真死剔除=箭头消失。
     重建方调 mapId(旧,新) 登记，三壳 findChat 经 resolveId 自动换算。链式映射防二跳。 */
  var IDMAP_KEY = 'zf_arrow_id_map';
  function _loadIdMap() { try { return JSON.parse(localStorage.getItem(IDMAP_KEY) || '{}') || {}; } catch (e) { return {}; } }
  function mapId(oldId, newId) {
    if (!oldId || !newId || String(oldId) === String(newId)) return;
    try {
      var m = _loadIdMap();
      /* 链压平：若 oldId 本身已是别人映射的目标，把指向 oldId 的链条直接改指 newId */
      var _flat = String(resolveId(oldId));
      m[String(oldId)] = String(newId);
      if (_flat !== String(oldId)) m[_flat] = String(newId);
      localStorage.setItem(IDMAP_KEY, JSON.stringify(m));
      try { console.log('[ZFArrow] id 映射登记: ' + oldId + ' → ' + newId); } catch (eL) {}
    } catch (e) {}
  }
  function resolveId(id) {
    var s = String(id);
    try {
      var m = _loadIdMap();
      var seen = {};
      while (m[s] && !seen[s]) { seen[s] = 1; s = m[s]; } /* 防环 */
    } catch (e) {}
    return s;
  }
  window.ZFArrow = {
    TYPES: TYPES,
    registerType: registerType,
    create: create,
    remove: remove,
    find: findInst,
    restore: restore,
    applyStatus: applyStatus,
    setStatus: setStatus,
    notifyMinimap: notifyMinimap,
    mapId: mapId,
    resolveId: resolveId,
    count: function () { return instances.length; },
    all: function () { return instances.slice(); }
  };
  // 启动日志已移除（降噪）
})();
;

/* ==== zf-arrow-fx.js ==== */
/* ============================================================
 * zf-arrow-fx.js —— 父子箭头「受击」特效（v1，2026-11-22）
 * 策划案：docs/策划案-父子箭头受击特效-v1.md
 * 出招 → 弹道 → 命中受击演出 + WebAudio 合成音效：
 *  - 送出（→pending/reviewing/discussing）   ：能量弹飞向子框 + arrowLaunch 嗖 + 徽标脉冲
 *  - 答案落定（→clarified/passed/gathered）  ：dst 端 sparkle（无声，回复完成时 app-sfx 已有 done 音）
 *  - 回注（→done/applied/modified/revising） ：能量弹飞回主框 + 命中四件套
 *  - 命中四件套：受击抖动（CSS translate 属性，不碰 left/top/transform）
 *    + 状态色闪光 + 火花粒子 + 伤害浮字（子对话分数≥90 → 暴击金字）
 *  - 失效（→failed）：dst 端灰色暗粒子（无声）
 * 接入：内核 zf-arrow-core.js setStatus 广播 window.__zfArrowFxHook（软引用），
 *       本模块注册钩子即全队箭头生效，五个箭头壳零改动。
 * 音效：注册进 app-sfx.js 的 __zfSfx.SFX 表（arrowLaunch/arrowHit/arrowCrit），
 *       自动继承 zf3d_sfx_off 总开关与 60ms 节流；app-sfx 缺失时自足降级。
 * 开关：localStorage zf3d_arrowfx_off='1' 只关视觉；zf3d_arrowsfx_off='1' 只关本组音效。
 * 调试：window.ZFArrowFX.demo() 在画布第一条箭头上试放整套演出。
 * 性能：无常驻 rAF（WAAPI+CSS animation）、粒子并发上限 3、document.hidden 跳过、
 *       定时回收零泄漏，事件驱动空闲零 CPU。
 * 依赖：zf-arrow-core.js（内核钩子）、app-sfx.js（音效底座，可缺失）。
 * 加载顺序：zf-arrow-core.js 之后即可。
 * 同步：改动后必须 copy 对齐 server/public/js/ 副本（双目录唯一同步项）。
 * ============================================================ */
(function () {
  'use strict';
  if (window.ZFArrowFX) return;

  /* ---------- 开关 ---------- */
  function fxOn() { try { return localStorage.getItem('zf3d_arrowfx_off') !== '1'; } catch (e) { return true; } }
  function sfxOn() { try { return localStorage.getItem('zf3d_arrowsfx_off') !== '1'; } catch (e) { return true; } }

  /* ---------- 样式注入（幂等；样式内联于 JS，避免双副本 CSS 同步） ---------- */
  function ensureStyle() {
    if (document.getElementById('zf-arrow-fx-style')) return;
    var st = document.createElement('style');
    st.id = 'zf-arrow-fx-style';
    st.textContent =
      /* 特效层：fixed 全屏，pointer-events 放行点击，z-index 高于箭头悬停层 9300 */
      '#zf-arrow-fx-layer{position:fixed;inset:0;pointer-events:none;z-index:9500;overflow:hidden;}' +
      /* 受击抖动+闪光合一动画（抖动用 translate 独立属性，与 left/top 定位、transform 缩放零冲突） */
      '.zf-hit-fx{animation:zafHitCombo .34s cubic-bezier(.36,.07,.19,.97) both;}' +
      '@keyframes zafHitCombo{' +
      '0%{translate:0 0;box-shadow:0 0 0 0 transparent;}' +
      '12%{translate:var(--zf-hx) var(--zf-hy);box-shadow:0 0 26px 8px var(--zf-fxc);}' +
      '26%{translate:calc(var(--zf-hx)*-.7) calc(var(--zf-hy)*-.7);box-shadow:0 0 16px 4px var(--zf-fxc);}' +
      '42%{translate:calc(var(--zf-hx)*.45) calc(var(--zf-hy)*.45);box-shadow:0 0 10px 2px var(--zf-fxc);}' +
      '60%{translate:calc(var(--zf-hx)*-.25) calc(var(--zf-hy)*-.25);}' +
      '78%{translate:calc(var(--zf-hx)*.12) calc(var(--zf-hy)*.12);box-shadow:0 0 4px 0 var(--zf-fxc);}' +
      '100%{translate:0 0;box-shadow:0 0 0 0 transparent;}}' +
      /* 能量弹 + 残影 */
      '.zaf-bolt{position:absolute;width:16px;height:16px;margin:-8px 0 0 -8px;border-radius:50%;' +
      'background:radial-gradient(circle,#fff 0%,var(--pc) 42%,rgba(255,255,255,0) 72%);' +
      'box-shadow:0 0 14px 5px var(--pc);animation:zafBolt var(--bdur) linear both;}' +
      '@keyframes zafBolt{0%{translate:0 0;}100%{translate:var(--bx) var(--by);}}' +
      '.zaf-ghost1{opacity:.45;scale:.7;}.zaf-ghost2{opacity:.28;scale:.55;}.zaf-ghost3{opacity:.16;scale:.4;}' +
      /* 火花粒子 */
      '.zaf-particle{position:absolute;left:0;top:0;width:var(--ps);height:var(--ps);border-radius:50%;' +
      'background:var(--pc);box-shadow:0 0 6px var(--pc);animation:zafFly var(--pdur) cubic-bezier(.2,.5,.45,1) forwards;}' +
      '@keyframes zafFly{0%{translate:0 0;opacity:1;scale:1;}60%{opacity:.85;}' +
      '100%{translate:var(--px) var(--py);opacity:0;scale:.35;}}' +
      /* 冲击光环 */
      '.zaf-ring{position:absolute;width:64px;height:64px;margin:-32px 0 0 -32px;border-radius:50%;' +
      'border:3px solid var(--pc);box-shadow:0 0 12px var(--pc),inset 0 0 8px var(--pc);' +
      'animation:zafRing .5s ease-out forwards;}' +
      '@keyframes zafRing{0%{scale:.25;opacity:.9;}100%{scale:1.6;opacity:0;}}' +
      /* 伤害浮字（独立 translate/rotate/scale 通道，centering 走 transform 互不打架） */
      '.zaf-float{position:absolute;transform:translate(-50%,-100%);' +
      "font:italic 900 20px/1.15 system-ui,'Segoe UI',sans-serif;letter-spacing:.5px;color:#fff;" +
      'text-shadow:0 2px 0 rgba(0,0,0,.6),0 0 10px var(--fc),0 0 20px var(--fc);' +
      'white-space:nowrap;animation:zafFloatRise .78s ease-out forwards;}' +
      '.zaf-float-big{font-size:28px;}' +
      '.zaf-float-gold{color:#ffd54f;text-shadow:0 2px 0 rgba(80,40,0,.7),0 0 12px #ffb300,0 0 26px #ff9800;}' +
      '@keyframes zafFloatRise{0%{translate:0 10px;scale:.5;opacity:0;rotate:-8deg;}' +
      '16%{translate:0 -4px;scale:1.15;opacity:1;}32%{scale:1;}' +
      '100%{translate:0 -40px;opacity:0;rotate:4deg;}}';
    document.head.appendChild(st);
  }

  /* ---------- 特效层 ---------- */
  var _layer = null;
  function layer() {
    if (_layer && _layer.isConnected) return _layer;
    _layer = document.createElement('div');
    _layer.id = 'zf-arrow-fx-layer';
    document.body.appendChild(_layer);
    return _layer;
  }

  /* ---------- 音效合成（自足 ctx+手势解锁；函数注册进 __zfSfx.SFX 复用其总开关/节流） ---------- */
  var _actx = null, _unlocked = false;
  function _armUnlock() { _unlocked = true; }
  ['pointerdown', 'keydown', 'touchstart'].forEach(function (ev) { document.addEventListener(ev, _armUnlock, { once: true, capture: true }); });
  function ctx() {
    if (!_unlocked) return null;
    if (!_actx) {
      var AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      try { _actx = new AC(); } catch (e) { return null; }
    }
    if (_actx.state === 'suspended') { try { _actx.resume(); } catch (e) {} }
    return _actx;
  }
  function _tone(freq, dur, type, vol, delay, slideTo) {
    var c = ctx(); if (!c) return;
    var t0 = c.currentTime + (delay || 0);
    var o = c.createOscillator(), g = c.createGain();
    o.type = type || 'sine';
    o.frequency.setValueAtTime(freq, t0);
    if (slideTo) o.frequency.exponentialRampToValueAtTime(Math.max(20, slideTo), t0 + dur);
    g.gain.setValueAtTime(0.0001, t0);
    g.gain.exponentialRampToValueAtTime(vol || 0.15, t0 + 0.012);
    g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
    o.connect(g); g.connect(c.destination);
    o.start(t0); o.stop(t0 + dur + 0.05);
  }
  function _noise(dur, vol, f0, f1, type) {
    var c = ctx(); if (!c) return;
    var t0 = c.currentTime;
    var n = Math.floor(c.sampleRate * dur);
    var buf = c.createBuffer(1, n, c.sampleRate);
    var d = buf.getChannelData(0);
    for (var i = 0; i < n; i++) d[i] = (Math.random() * 2 - 1) * (1 - i / n);
    var src = c.createBufferSource(); src.buffer = buf;
    var f = c.createBiquadFilter(); f.type = type || 'bandpass'; f.Q.value = 0.9;
    f.frequency.setValueAtTime(f0, t0);
    if (f1) f.frequency.exponentialRampToValueAtTime(f1, t0 + dur);
    var g = c.createGain(); g.gain.value = vol || 0.08;
    src.connect(f); f.connect(g); g.connect(c.destination);
    src.start(t0);
  }
  var SYNTH = {
    arrowLaunch: function () { _noise(0.18, 0.05, 400, 3200, 'bandpass'); _tone(320, 0.16, 'sine', 0.09, 0, 720); },
    arrowHit:    function () { _noise(0.06, 0.10, 1200, null, 'lowpass'); _tone(165, 0.12, 'sine', 0.17, 0, 55); _tone(1150, 0.05, 'triangle', 0.07, 0.02); },
    arrowCrit:   function () { SYNTH.arrowHit(); [880, 1320, 1760].forEach(function (f, i) { _tone(f, 0.07, 'triangle', 0.10, 0.05 + i * 0.06); }); }
  };
  (function registerSfx(tries) { /* app-sfx.js 先于本文件加载，兜底重试仅防异常加载序 */
    try {
      var S = window.__zfSfx && window.__zfSfx.SFX;
      if (S) { S.arrowLaunch = SYNTH.arrowLaunch; S.arrowHit = SYNTH.arrowHit; S.arrowCrit = SYNTH.arrowCrit; return; }
    } catch (e) {}
    if (tries < 10) setTimeout(function () { registerSfx(tries + 1); }, 400);
  })(0);
  function playSnd(name) {
    if (!sfxOn()) return;
    try { if (window.__zfSfx && window.__zfSfx.play) { window.__zfSfx.play(name); return; } } catch (e) {}
    try { if (localStorage.getItem('zf3d_sfx_off') === '1') return; } catch (e2) {}
    try { if (SYNTH[name]) SYNTH[name](); } catch (e3) {}
  }

  /* ---------- 几何 ---------- */
  function findChat(id) {
    try {
      if (window.App && App.findChatBox) return App.findChatBox(id);
      var list = (window.App && App.chatBoxes) || [];
      for (var i = 0; i < list.length; i++) { if (String(list[i].id) === String(id)) return list[i]; }
    } catch (e) {}
    return null;
  }
  function centerOfRect(r) { return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; }
  /* 矩形中心指向 (tx,ty) 的射线与矩形边（略外扩 6px）的交点=命中点；附带中心→命中点的单位向量 */
  function edgePoint(r, tx, ty) {
    var cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    var dx = tx - cx, dy = ty - cy;
    var len = Math.hypot(dx, dy);
    if (!len) return { x: cx, y: cy, ux: 0, uy: -1 };
    var ux = dx / len, uy = dy / len;
    var hx = r.width / 2 + 6, hy = r.height / 2 + 6;
    var t = Math.min(
      Math.abs(ux) > 1e-4 ? hx / Math.abs(ux) : Infinity,
      Math.abs(uy) > 1e-4 ? hy / Math.abs(uy) : Infinity);
    if (!isFinite(t)) t = Math.min(hx, hy);
    return { x: cx + ux * t, y: cy + uy * t, ux: ux, uy: uy };
  }
  function hexAlpha(color, a) {
    var m = /^#([0-9a-f]{6})$/i.exec(String(color || ''));
    if (!m) return color;
    var n = parseInt(m[1], 16);
    return 'rgba(' + (n >> 16) + ',' + ((n >> 8) & 255) + ',' + (n & 255) + ',' + a + ')';
  }

  /* ---------- 视觉原语 ---------- */
  var _bursts = []; /* 并发上限 3，超出回收最旧 */
  function burst(x, y, color, n) {
    if (!fxOn() || document.hidden) return;
    var L = layer();
    while (_bursts.length >= 3) { var old = _bursts.shift(); if (old) old.remove(); }
    var box = document.createElement('div');
    box.style.cssText = 'position:absolute;left:' + x + 'px;top:' + y + 'px;';
    for (var i = 0; i < n; i++) {
      var p = document.createElement('div');
      p.className = 'zaf-particle';
      var ang = Math.random() * Math.PI * 2;
      var d = 16 + Math.random() * 30;
      p.style.setProperty('--px', (Math.cos(ang) * d).toFixed(1) + 'px');
      p.style.setProperty('--py', (Math.sin(ang) * d * 0.75 + 12).toFixed(1) + 'px'); /* 重力下坠偏置 */
      p.style.setProperty('--ps', (2 + Math.random() * 3).toFixed(1) + 'px');
      p.style.setProperty('--pc', (i % 3 === 0) ? '#ffffff' : color);
      p.style.setProperty('--pdur', (380 + Math.random() * 240).toFixed(0) + 'ms');
      box.appendChild(p);
    }
    L.appendChild(box); _bursts.push(box);
    setTimeout(function () { var ix = _bursts.indexOf(box); if (ix >= 0) _bursts.splice(ix, 1); box.remove(); }, 700);
  }
  function ring(x, y, color) {
    if (!fxOn() || document.hidden) return;
    var r = document.createElement('div');
    r.className = 'zaf-ring';
    r.style.left = x + 'px'; r.style.top = y + 'px';
    r.style.setProperty('--pc', color);
    layer().appendChild(r);
    setTimeout(function () { r.remove(); }, 540);
  }
  function floatText(x, y, text, color, big, gold) {
    if (!fxOn() || document.hidden) return;
    var el = document.createElement('div');
    el.className = 'zaf-float' + (big ? ' zaf-float-big' : '') + (gold ? ' zaf-float-gold' : '');
    el.style.left = Math.max(60, Math.min(window.innerWidth - 60, x)) + 'px';
    el.style.top = (y - 14) + 'px';
    el.style.setProperty('--fc', color);
    el.textContent = text;
    layer().appendChild(el);
    setTimeout(function () { el.remove(); }, 820);
  }
  /* 能量弹：光核 + 3 枚负延迟残影，纯 CSS 动画，到点回调 onHit */
  function travel(x0, y0, x1, y1, color, onHit) {
    var dx = x1 - x0, dy = y1 - y0;
    var dist = Math.hypot(dx, dy) || 1;
    var dur = Math.max(150, Math.min(260, dist * 0.45));
    var L = layer();
    function mk(cls) {
      var el = document.createElement('div');
      el.className = cls;
      el.style.left = x0 + 'px'; el.style.top = y0 + 'px';
      el.style.setProperty('--pc', color);
      el.style.setProperty('--bx', dx + 'px');
      el.style.setProperty('--by', dy + 'px');
      el.style.setProperty('--bdur', dur + 'ms');
      L.appendChild(el);
      return el;
    }
    var el = mk('zaf-bolt');
    var ghosts = [mk('zaf-bolt zaf-ghost1'), mk('zaf-bolt zaf-ghost2'), mk('zaf-bolt zaf-ghost3')];
    ghosts.forEach(function (g, i) { g.style.animationDelay = (-(i + 1) * 55) + 'ms'; });
    setTimeout(function () { el.remove(); ghosts.forEach(function (g) { g.remove(); }); if (onHit) onHit(); }, dur + 20);
  }
  /* 受击抖动+闪光：目标 chatbox 加 class，setTimeout 收尾（子元素 animationend 会冒泡误判，故不用事件收尾） */
  function shakeAndFlash(boxEl, dx, dy, color) {
    if (!boxEl || !boxEl.isConnected || boxEl.dataset.zafHit === '1') return;
    boxEl.dataset.zafHit = '1';
    var amp = 4;
    boxEl.style.setProperty('--zf-hx', (dx * amp).toFixed(1) + 'px');
    boxEl.style.setProperty('--zf-hy', (dy * amp * 0.5).toFixed(1) + 'px');
    boxEl.style.setProperty('--zf-fxc', hexAlpha(color, 0.55));
    boxEl.classList.add('zf-hit-fx');
    setTimeout(function () {
      boxEl.classList.remove('zf-hit-fx');
      delete boxEl.dataset.zafHit;
    }, 380);
  }
  /* 箭头本体亮度脉冲（替代鞭梢：inline filter 被 WAAPI 短暂覆盖后自动还原） */
  function arrowFlash(inst, color) {
    if (!inst || !inst.el || !inst.el.isConnected) return;
    try {
      inst.el.animate(
        [{ filter: 'drop-shadow(0 0 8px ' + color + ')' },
         { filter: 'drop-shadow(0 0 20px ' + color + ') brightness(1.8)' },
         { filter: 'drop-shadow(0 0 8px ' + color + ')' }],
        { duration: 300, easing: 'ease-out' });
    } catch (e) {}
  }
  /* 徽标脉冲：composite:'add' 把均匀 scale 追加在 rotate 之后（rotate×均匀scale 可交换）；
     不支持 additive 的浏览器跳过，避免 replace 覆盖 inline 旋转导致箭头瞬回 0° */
  var _addOk = null;
  function additiveOk() {
    if (_addOk !== null) return _addOk;
    try {
      var k = new KeyframeEffect(document.body, [{ transform: 'scale(1)' }], { composite: 'add' });
      _addOk = (k.composite === 'add');
    } catch (e) { _addOk = false; }
    return _addOk;
  }
  function badgePulse(inst) {
    if (!additiveOk() || !inst || !inst.svg || !inst.svg.isConnected) return;
    try {
      inst.svg.animate(
        [{ transform: 'scale(1)' }, { transform: 'scale(1.2)' }, { transform: 'scale(1)' }],
        { duration: 260, easing: 'ease-out', composite: 'add' });
    } catch (e) {}
  }

  /* ---------- 分数/暴击/连击 ---------- */
  function childScore(inst) {
    try {
      var c = findChat(inst.dstId);
      if (c && window.ZFChildRel && ZFChildRel.scoreOf) return ZFChildRel.scoreOf(c);
    } catch (e) {}
    return null;
  }
  var _combo = {};
  function comboTag(key) {
    var now = Date.now();
    var c = _combo[key];
    if (c && now - c.t < 2000) { c.n++; c.t = now; return c.n >= 2 ? ' x' + c.n : ''; }
    _combo[key] = { t: now, n: 1 };
    return '';
  }

  /* ---------- 状态迁移 → 演出映射 ---------- */
  var MAP = {
    pending: 'launch', reviewing: 'launch', discussing: 'launch',
    clarified: 'arrive', passed: 'arrive', gathered: 'arrive',
    done: 'return', applied: 'return', modified: 'return', revising: 'return',
    failed: 'fail'
  };
  var ARRIVE_TEXT = { passed: '审核通过！', gathered: '已汇总！', clarified: '结论落定！' };
  var FX_BOOT = Date.now(); /* 启动时刻：create 广播的 restore 风暴抑制窗口起点 */

  function onStatusChange(inst, from, to) {
    try {
      if (!inst || !to) return;
      var act = MAP[to];
      if (!act) return;
      /* 同状态去重，但 launch / return 放行：壳建箭头初始即 pending，首轮点箭头送出是
         pending→pending；回注同理，上一轮已回注过的箭头（done/applied）再次点箭头回注
         新结论是 done→done / applied→applied，都是真实操作必须演出
         （复用 60ms 音效节流防连点刷屏） */
      if (from === to && act !== 'launch' && act !== 'return') return;
      /* 创建广播（from=null，内核 v1.2）：页面刷新后 restore 会在数秒内批量重建
         全部箭头并逐个广播创建，启动窗口内忽略，避免每次刷新都全队齐射 */
      if (from === null && Date.now() - FX_BOOT < 12000) return;
      if (act === 'fail') {
        var fc = findChat(inst.dstId);
        if (fc && fc.el) {
          var fr = fc.el.getBoundingClientRect();
          if (fr.width) { var fcx = centerOfRect(fr); burst(fcx.x, fcx.y, '#9e9e9e', 6); }
        }
        return;
      }
      var fromChat = findChat(act === 'return' ? inst.dstId : inst.srcId);
      var toChat = findChat(act === 'return' ? inst.srcId : inst.dstId);
      if (!fromChat || !toChat || !fromChat.el || !toChat.el) return;
      var rFrom = fromChat.el.getBoundingClientRect(), rTo = toChat.el.getBoundingClientRect();
      if (!rFrom.width || !rTo.width) return;
      var a = centerOfRect(rFrom), b = centerOfRect(rTo);
      var color = (inst.statuses && inst.statuses[to] && inst.statuses[to].color) || '#b388ff';
      var vis = fxOn() && !document.hidden;

      if (act === 'arrive') {
        if (vis) {
          var ep = edgePoint(rTo, a.x, a.y);
          burst(ep.x, ep.y, color, 8);
          ring(ep.x, ep.y, color);
          floatText(ep.x, ep.y - 8, ARRIVE_TEXT[to] || '已送达！', color, false, to === 'passed');
        }
        return;
      }

      /* launch / return：出招（弹丸+嗖声+徽标脉冲）→ 命中四件套 */
      if (vis) badgePulse(inst);
      playSnd('arrowLaunch');
      if (!vis) return;
      var epTo = edgePoint(rTo, a.x, a.y);
      var epFrom = edgePoint(rFrom, b.x, b.y);
      travel(epFrom.x, epFrom.y, epTo.x, epTo.y, color, function () {
        hitFX(toChat, epTo, color, inst, act);
      });
    } catch (e) {}
  }

  /* ---------- 命中四件套：抖动+闪光 / 粒子 / 光环 / 浮字 / 命中音 ---------- */
  function hitFX(toChat, ep, color, inst, act) {
    var boxEl = toChat.el;
    if (!boxEl || !boxEl.isConnected) return;
    shakeAndFlash(boxEl, -ep.ux, -ep.uy, color); /* 沿弹道方向推入 */
    burst(ep.x, ep.y, color, 12);
    ring(ep.x, ep.y, color);
    arrowFlash(inst, color);
    var text = act === 'launch' ? '任务送达！' : (to === 'modified' ? '修改完成 ✓' : '结论命中！');
    var crit = false, big = false, gold = false;
    if (act === 'return') {
      var sc = childScore(inst);
      if (sc != null) {
        text = sc >= 90 ? '暴击 ' + sc + ' 分！' : (sc + ' 分！');
        crit = sc >= 90; big = crit; gold = crit;
      }
    }
    if (act === 'launch') {
      var tag = comboTag(String(inst.srcId));
      if (tag) text += tag;
    }
    floatText(ep.x, ep.y - 10, text, color, big, gold);
    playSnd(crit ? 'arrowCrit' : 'arrowHit');
  }

  /* ---------- 接入内核钩子 + 对外 API ---------- */
  window.__zfArrowFxHook = onStatusChange;
  ensureStyle();
  window.ZFArrowFX = {
    isFxOn: fxOn,
    isSfxOn: sfxOn,
    toggleFx: function () { var v = fxOn(); try { localStorage.setItem('zf3d_arrowfx_off', v ? '1' : '0'); } catch (e) {} return !v; },
    toggleSfx: function () { var v = sfxOn(); try { localStorage.setItem('zf3d_arrowsfx_off', v ? '1' : '0'); } catch (e) {} return !v; },
    /* 调试：在画布第一条存活箭头上试放一次「送出」演出 */
    demo: function () {
      var list = (window.ZFArrow && ZFArrow.all()) || [];
      var p = list[0];
      if (!p) { try { console.warn('[ZFArrowFX] 画布上没有箭头，demo 跳过'); } catch (e) {} return false; }
      onStatusChange({ srcId: p.srcId, dstId: p.dstId, statuses: p.statuses, el: p.el, svg: p.svg }, p.status, 'pending');
      return true;
    }
  };
})();
;
