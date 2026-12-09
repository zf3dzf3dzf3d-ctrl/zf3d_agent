/* bundle_assets.py 生成（fix4 白屏税治理）：勿手改，改源文件后重跑 --apply */
/* ==== chatbox-verify-arrow.js ==== */
/* ============================================================
 * chatbox-verify-arrow.js —— 审核员青色方向箭头（v3 薄壳·内核版）
 * 渲染/定位/rAF循环/z-index/悬停提升/隐藏保活/恢复熔断 全部委托 zf-arrow-core.js
 * 本壳只保留业务：7态审核状态机 + 评分管线 + G1指纹护栏 + 齐步上色 + 账本守卫 + autoloop 编排器
 * 用法：window.ZFVerifyArrow.create(srcChat, qcChat) → type:'sub'（派出小队，小号）
 * ============================================================ */
(function () {
  'use strict';
  if (window.ZFVerifyArrow) return;

  var CYAN = '#00e5ff';
  var KEY = 'zf_verify_pairs';
  var pairsOf = function () { return window.ZFArrow.all().filter(function (p) { return p.kind === 'verify'; }); };

  var STATUS = {
    pending:   { color: CYAN, text: '审核中',  flow: true },
    revising:  { color: '#ffab40', text: '返回中',  flow: false },
    modified:  { color: '#00e676', text: '返回完成', flow: false },
    reviewing: { color: CYAN, text: '复审中',  flow: true },
    passed:    { color: '#00e676', text: '审核完成',  flow: false },
    failed:    { color: '#9e9e9e', text: '已失效',  flow: false },
    suspended: { color: '#ff5c8a', text: '待人工',  flow: false }
  };
  var PASS_RE = /(✅|通过|合格|没问题|符合要求|可以交付|验收通过|approved|passed|合格品)/i;
  var FAIL_RE = /(不通过|未通过|有问题|存在问题|发现(问题|错误)|存在(遗漏|缺陷|隐患)|需要修改|需修改|待修改|需要修复|待修复|需修复|有问题点|需要补充|待补充|有遗漏|存在.*遗漏|未覆盖|未实现|没有实现|缺少|缺失|建议修复|建议修改|需要完善|待完善|报错|出错了|运行失败|执行失败|测试未通过|不合格|不及格|未达标|有错误|错误点|⚠️|❌|✗|×)/i;
  var NEG_RE = /(没有(任何)?(问题|错误|遗漏|缺陷|毛病)|没(有)?问题|无问题|没毛病|没有发现(问题|错误|遗漏|缺陷)|未(发现|存在|出现)(问题|错误|遗漏|缺陷)|不存在(问题|错误|遗漏|缺陷|毛病)|(不需要|无需|不必)(修改|修复|补充|完善)|没有需要修改的地方|没有明显问题|没有问题)/g;

  /* ===== 评分机制（原样保留） ===== */
  var SCORE_ANCHOR = /【审核评分】[^\d]{0,6}(\d{1,3})\s*(?:\/\s*100)?/;
  var SCORE_ANCHOR_POLISHER = /【优化评分】[^\d]{0,6}(\d{1,3})\s*(?:\/\s*100)?/;
  var SCORE_ANCHOR_SECURITY = /【安全评分】[^\d]{0,6}(\d{1,3})\s*(?:\/\s*100)?/;
  function _vaClampScore(v) { var n = parseInt(v, 10); return (isNaN(n) || n < 0 || n > 100) ? null : n; }
  function vaParseRoleScore(ans) {
    var s = String(ans || ''), m;
    if ((m = s.match(SCORE_ANCHOR_POLISHER))) return { role: 'polisher', score: _vaClampScore(m[1]) };
    if ((m = s.match(SCORE_ANCHOR_SECURITY))) return { role: 'security', score: _vaClampScore(m[1]) };
    if ((m = s.match(SCORE_ANCHOR))) return { role: 'qc', score: _vaClampScore(m[1]) };
    return null;
  }
  function vaPassLine() {
    var v = (typeof window !== 'undefined') ? window.ZF_PASS_LINE : null;
    return (typeof v === 'number' && v >= 0 && v <= 100) ? v : 60;
  }
  function vaParseScore(ans) {
    var s = String(ans || ''), m;
    m = s.match(SCORE_ANCHOR);
    if (!m) m = s.match(/审核评分[^\d]{0,6}(\d{1,3})\s*(?:\/\s*100)?/);
    if (!m) m = s.match(/(?:总分|得分|评分|打分|最终得分|综合评分|本轮评分)[^\d]{0,4}(\d{1,3})/);
    if (!m) m = s.match(/(\d{1,3})\s*[\/／]\s*100/);
    if (!m) return null;
    var n = parseInt(m[1], 10);
    return (isNaN(n) || n < 0 || n > 100) ? null : n;
  }
  var SCORE_LOG_KEY = 'zf_verify_score_log_v1';
  function vaAppendScoreLog(rec) {
    try {
      var arr = JSON.parse(localStorage.getItem(SCORE_LOG_KEY) || '[]');
      arr.push(rec);
      if (arr.length > 500) arr = arr.slice(arr.length - 500);
      localStorage.setItem(SCORE_LOG_KEY, JSON.stringify(arr));
    } catch (e) {}
  }
  /* 优化师/安全师评分落日志轮询（原样保留） */
  var _roleScoreSeen = {};
  setInterval(function () {
    try {
      var boxes = (typeof App !== 'undefined' && App.chatBoxes) || [];
      boxes.forEach(function (c) {
        if (!c || !c.el || !c.history || c.isSending) return;
        var isP = c.el._isPolisherChat, isS = c.el._isSecurityChat;
        if (!isP && !isS) return;
        var role = isP ? 'polisher' : 'security';
        var cnt = 0;
        c.history.forEach(function (h) { if (h && h.role === 'assistant' && !h._meta) cnt++; });
        if (cnt <= (_roleScoreSeen[c.id] || 0)) return;
        _roleScoreSeen[c.id] = cnt;
        var ans = '';
        for (var i = c.history.length - 1; i >= 0; i--) {
          var h2 = c.history[i];
          if (h2 && h2.role === 'assistant' && !h2._meta) { ans = String(h2.content || ''); break; }
        }
        var rs = vaParseRoleScore(ans);
        if (rs && rs.role === role && typeof rs.score === 'number') {
          vaAppendScoreLog({ t: Date.now(), srcId: (isP ? c.el._polisherSrcId : c.el._securitySrcId) || '', qcId: c.id, round: cnt, score: rs.score, passLine: 60, pass: rs.score >= 60, role: role });
        } else {
          console.warn('[ZFVerifyArrow] ' + (isP ? '优化师' : '安全师') + '窗(' + c.id + ')最新回复缺少评分锚点，评分链路可能断流');
        }
      });
    } catch (e) {}
  }, 5000);
  function vaScoreSummary() {
    var arr = [];
    try { arr = JSON.parse(localStorage.getItem(SCORE_LOG_KEY) || '[]'); } catch (e) { return { total: 0, rounds: 0, avg: null, tasks: 0 }; }
    var scored = arr.filter(function (r) { return typeof r.score === 'number'; });
    var sum = scored.reduce(function (a, r) { return a + r.score; }, 0);
    var byTask = {};
    arr.forEach(function (r) { (byTask[r.srcId] || (byTask[r.srcId] = [])).push(r); });
    var finals = Object.keys(byTask).map(function (k) {
      var rs = byTask[k]; var lastS = null;
      for (var i = rs.length - 1; i >= 0; i--) { if (typeof rs[i].score === 'number') { lastS = rs[i].score; break; } }
      return { srcId: k, rounds: rs.length, finalScore: lastS };
    });
    var passLine = vaPassLine();
    return {
      rounds: arr.length, scoredRounds: scored.length, total: sum,
      avg: scored.length ? Math.round(sum / scored.length) : null,
      tasks: Object.keys(byTask).length,
      passLine: passLine,
      failedRounds: scored.filter(function (r) { return r.score < passLine; }).length,
      byTask: finals
    };
  }
  function autoGatherOn() { return false; }

  function cleanQuestionText(c) {
    try {
      var idx8 = c.indexOf('【当前项目上下文】');
      if (idx8 > 0) c = c.slice(0, idx8);
      else {
        var m = c.match(/-{2,}\s*上下文结束\s*-{2,}/);
        if (m && m.index !== undefined) c = c.slice(m.index + m[0].length);
      }
      c = c.replace(/^[（(][^（）()]*[)）]\s*/g, '');
      c = c.replace(/^@[^\s@]{1,20}\s*/g, '');
      c = c.replace(/^(【[^】]{1,20}】|#[^\s#]{1,20}\s*|\[[^\]]{1,20}\])\s*/g, '');
      return c.trim();
    } catch (e) { return c; }
  }
  function firstQuestion(chat) {
    try {
      var h = (chat && chat.history) || [];
      for (var i = 0; i < h.length; i++) {
        if (h[i].role !== 'user') continue;
        var c = String(h[i].content || '').trim();
        if (!c) continue;
        if (c.indexOf('（策划师素材包') === 0) continue;
        if (c.indexOf('（审核员素材包') === 0) continue;
        if (/^【?(系统|系统提示|守卫|安全|注入)|^\[?(SYSTEM|GUARD|INJECT)\b/i.test(c)) continue;
        if (h[i]._guardInject || h[i]._verifyRound || h[i]._continueRound || h[i]._thinkerRound) continue;
        c = cleanQuestionText(c);
        if (!c) continue;
        c = c.replace(/\s+/g, ' ').trim();
        return c.length > 60 ? c.slice(0, 60) + '…' : c;
      }
    } catch (e) {}
    return '';
  }
  function findChat(id) {
    /* 【v7.6 charlie】先过 id 迁移映射（resolveId 不依赖 DOM，早于 try 内调用防被吞） */
    try { if (window.ZFArrow && ZFArrow.resolveId) id = ZFArrow.resolveId(id); } catch (e) {}
    try {
      if (window.App && App.findChatBox) return App.findChatBox(id);
      var list = (window.App && App.chatBoxes) || [];
      for (var i = 0; i < list.length; i++) { if (String(list[i].id) === String(id)) return list[i]; }
    } catch (e) {}
    return null;
  }
  function lastAnswer(chat) {
    var META = '\u23F1__TASKMETA__';
    if (!chat || !chat.history) return '';
    for (var i = chat.history.length - 1; i >= 0; i--) {
      if (chat.history[i].role === 'assistant') {
        var c = String(chat.history[i].content || '');
        if (c.indexOf(META) === 0) continue;
        if (c.trim()) return c;
      }
    }
    return '';
  }
  function assistantCount(chat) {
    if (!chat || !chat.history) return 0;
    var n = 0;
    for (var i = 0; i < chat.history.length; i++) {
      if (chat.history[i].role === 'assistant' && String(chat.history[i].content || '').trim()) n++;
    }
    return n;
  }
  function sendTo(chat, text) {
    try {
      App.addMsg(chat.el, text, 'user', chat.modelId);
      chat.history.push({ role: 'user', content: text });
      App.sendToModel(chat.el, chat);
    } catch (e) {
      try { Store.addLog('error', chat.id, 'verify-arrow', '发送失败: ' + e.message); } catch (e2) {}
    }
  }
  function toast(msg, ok) {
    try { if (App._stepToast) App._stepToast(msg, !!ok); } catch (e) {}
  }
  function isChatBusy(chat) {
    return !!(chat && (chat.isSending || chat._thinking || chat.abortController || (chat.queue && chat.queue.length)));
  }
  function labelOf(p, st) {
    var rounds = p.rounds || 0;
    var hasScore = (typeof p.score === 'number');
    var _passLine = (typeof p.passLine === 'number') ? p.passLine : vaPassLine();
    var _stText = st.text;
    if (hasScore && (p.status === 'pending' || p.status === 'reviewing' || p.status === 'passed')) {
      _stText = (p.score >= _passLine) ? '审核完成' : '返回完成';
    }
    if (p.state === 'toSrc') {
      _stText = (p.status === 'modified' || (hasScore && p.score >= _passLine)) ? '返回完成' : '返回中';
    }
    return _stText + (rounds > 0 ? ('·第' + rounds + '轮') : '');
  }
  function getTitleOf(p, st) {
    return (p.question ? '【' + p.question + '】\n' : '') + '当前状态：' + st.text + '（已审核 ' + (p.rounds || 0) + ' 轮）（点击：把答案传给箭头指向的对话）';
  }

  /* ===== 持久化（数据本壳持有，含服务器双写） ===== */
  function persist() {
    var raw = null;
    try {
      var _mem = pairsOf().map(function (p) {
        return { srcId: p.srcId, qcId: p.dstId, state: p.state === 'toSrc' ? 'toSrc' : 'toQC', status: p.status, qcCount: p.qcCount || 0, rounds: p.rounds || 0, question: p.question || '',
          autoloop: !!p.autoloop, fpHistory: p.fpHistory || [], lastFailAns: p._lastFailAns || '', srcCount: p.srcCount || 0,
          score: (typeof p.score === 'number' ? p.score : null), passLine: p.passLine || vaPassLine(), scoreHistory: p.scoreHistory || [],
          lastHasFail: !!p._lastHasFail };
      });
      /* 【v7.2.2 宽限合并】内核 restore 保留的 _missAt 宽限条目不在内存实例里（对端框尚未恢复），
         persist 直接覆写会把它们洗掉 → 重启慢恢复场景箭头被永久误删。写盘前先合并回来。 */
      try {
        var _prev = JSON.parse(localStorage.getItem(KEY) || '[]');
        if (Array.isArray(_prev)) {
          var _exist = {};
          _mem.forEach(function (x) { _exist[String(x.srcId) + '|' + String(x.qcId)] = 1; });
          _prev.forEach(function (d) {
            if (d && d._missAt && !_exist[String(d.srcId) + '|' + String(d.qcId)]) _mem.push(d);
          });
        }
      } catch (_eM) {}
      raw = JSON.stringify(_mem);
      localStorage.setItem(KEY, raw);
    } catch (e) {}
    if (raw !== null) {
      try {
        fetch('/api/verify-pairs', { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ pairs: raw }) }).catch(function () {});
      } catch (e) {}
    }
  }

  /* ===== 点击状态机（业务原样保留） ===== */
  function onArrowClick(pair, fromAuto) {
    var src = findChat(pair.srcId);
    var qc = findChat(pair.dstId);
    if (!src || !qc) { ZFArrow.remove(pair); return; }
    if (!fromAuto) {
      var _busyTarget = (pair.state === 'toDst') ? src : qc;
      if (isChatBusy(_busyTarget)) {
        toast('对方还在忙，等空闲后再点箭头传送', false);
        return;
      }
    }
    var note = pair._takeNote ? pair._takeNote() : '';
    if (pair.state === 'toDst') {
      /* 审核员 → 原对话：把审核建议送回 */
      var ans = lastAnswer(qc);
      if (!ans) { toast('审核员还没有答案，无法传送', false); return; }
      pair.state = 'toSrc';
      pair.srcCount = assistantCount(src);
      ZFArrow.setStatus(pair, 'revising');
      sendTo(src, '这是审核员给你的建议你去改一下：\n\n' + ans + note);
      toast('已把审核员的建议发给原对话（返回中）', true);
    } else {
      /* 原对话 → 审核员复审（重申评分协议） */
      var ans2 = lastAnswer(src);
      if (!ans2) { toast('原对话还没有答案，无法传送', false); return; }
      pair.state = 'toDst';
      pair.qcCount = assistantCount(qc);
      ZFArrow.setStatus(pair, 'reviewing');
      sendTo(qc, '他已经改好了请审核员再次审核（本轮复审同样必须输出评分）：\n\n【评分输出协议·强制】回复的最后一行必须单独输出：【审核评分】NN（NN 为 0-100 整数，例：【审核评分】85）。该行用于机器判定与记录，缺失会被视为未评分。\n\n' + ans2 + note);
      toast('已发给审核员复审（复审中）', true);
    }
  }

  /* ===== G1 指纹护栏（原样保留） ===== */
  function vaFingerprint(ans) {
    var s = String(ans || '').toLowerCase()
      .replace(/[\s\u3000]+/g, '')
      .replace(/[，。、；：""''（）()\[\]【】!！?？.,;:*#\-—~·`]/g, '');
    s = s.slice(0, 240);
    var h = 5381;
    for (var i = 0; i < s.length; i++) h = ((h << 5) + h + s.charCodeAt(i)) >>> 0;
    return 'f' + h.toString(36);
  }
  /* 箭头齐步 v5：同源全组都出结论后才统一上色（原样保留） */
  function _syncGroupStatus(pair) {
    try {
      var _all = pairsOf().filter(function (q) {
        return !q.dead && q.el && q.el.isConnected &&
               String(q.srcId) === String(pair.srcId) &&
               q.status !== 'suspended' && q.status !== 'failed' && !q._loopDone;
      });
      var _allDone = _all.every(function (q) {
        return q._pendingStatus || q.status === 'passed' || q.status === 'revising' || q.status === 'modified';
      });
      if (!_allDone) return;
      _all.forEach(function (q) {
        var _ps = q._pendingStatus;
        if (!_ps) return;
        q._pendingStatus = '';
        if (q.status !== _ps) { q.status = _ps; }
        ZFArrow.applyStatus(q);
      });
      ZFArrow.notifyMinimap(); persist();
    } catch (e) {}
  }

  /* ===== 回复自动检测（内核 detect 钩子） ===== */
  function detectReply(pair) {
    if (pair.status !== 'reviewing' && pair.status !== 'pending') return;
    var qc = findChat(pair.dstId);
    if (!qc) return;
    if (qc.isSending) return; /* v27 卡顿防误判 */
    var nowCount = assistantCount(qc);
    if (nowCount <= (pair.qcCount || 0)) return;
    var ans = lastAnswer(qc);
    if (!ans) return;
    pair.qcCount = nowCount;
    pair.rounds = (pair.rounds || 0) + 1;
    /* 一票否决判定 v3 [审计修复·5-5]：无分数且无失败词时不再默认放行——
       用 PASS_RE 兜底判「未明确通过=打回」（修复 fail-open），分数线判定优先级不变 */
    var ansCheck = String(ans).replace(NEG_RE, '');
    var _score = vaParseScore(ans);
    var _pass = vaPassLine();
    var hasFail;
    if (_score !== null && _score < _pass) { hasFail = true; }
    else if (_score !== null) { hasFail = false; }
    else if (FAIL_RE.test(ansCheck)) { hasFail = true; }
    else { hasFail = !PASS_RE.test(ansCheck); }
    pair.score = _score;
    pair.passLine = _pass;
    if (_score !== null) {
      if (!Array.isArray(pair.scoreHistory)) pair.scoreHistory = [];
      pair.scoreHistory.push({ round: pair.rounds, score: _score, pass: _score >= _pass });
      try { vaAppendScoreLog({ t: Date.now(), srcId: pair.srcId, qcId: pair.dstId, round: pair.rounds, score: _score, passLine: _pass, pass: _score >= _pass, role: 'qc' }); } catch (e) {}
    }
    pair._lastHasFail = hasFail;
    pair._pendingStatus = hasFail ? 'revising' : 'passed';
    /* [⑤ 审核窗闲置自回收 2026-12-03 delta·d954收敛项⑤] 裁决时间戳：
       巡回按「审核员最新裁决以来的静默时长」计闲置；autoloop 分支的 _verdictAt 复用同名字段 */
    pair._verdictAt = Date.now();
    _syncGroupStatus(pair);
    ZFArrow.notifyMinimap(); persist();
    var _tip = '';
    if (_score !== null) _tip = '（评分 ' + _score + '/' + _pass + (hasFail && _score < _pass ? ' 不及格' : '') + '）';
    toast(hasFail ? ('审核员已回复' + _tip + '，点击箭头把建议传回原对话') : ('审核员已回复' + _tip + '，点击箭头即可传话'), !hasFail);
    /* autoloop G1/G4 护栏（原样保留） */
    if (pair.autoloop) {
      pair._verdictAt = Date.now();
      if (!hasFail) {
        pair.fpHistory = []; pair._lastFailAns = '';
        pair._autoPending = 'gather';
      } else {
        var _fp = vaFingerprint(ans);
        var _prev = pair.fpHistory || [];
        if (_prev.length && _prev[_prev.length - 1] === _fp && String(ans).trim() === String(pair._lastFailAns || '').trim()) {
          pair._autoPending = 'gather';
          pair._suspendAfterGather = true;
          return;
        }
        _prev.push(_fp);
        if (_prev.length > 3) _prev.shift();
        pair.fpHistory = _prev;
        pair._lastFailAns = String(ans).trim();
        pair._autoPending = 'gather';
      }
    }
    pair._replied = true;
    /* 收口权唯一化：账本上报 + 事件派发（原样保留） */
    try {
      var Ld = window.ZFDispatchLedger;
      if (Ld && typeof Ld.markReturned === 'function') Ld.markReturned(pair.srcId, pair.dstId);
    } catch (eRD) {}
    try { document.dispatchEvent(new CustomEvent('zf:crew-member-done', { detail: { srcId: String(pair.srcId), memberId: String(pair.dstId), src: 'verify-arrow' } })); } catch (eRE) {}
  }
  /* 原对话修改完成检测（v38 稳定窗口判据，原样保留） */
  var _srcSettleMs = 3500;
  function detectSrcModified(pair) {
    if (pair.status !== 'revising') return;
    var src = findChat(pair.srcId);
    if (!src) return;
    var _srcBusy = !!(src.isSending || src._thinking || src.abortController || (src.queue && src.queue.length));
    if (_srcBusy) { pair._srcSettleAt = 0; return; }
    var nowCount = assistantCount(src);
    if (nowCount <= (pair.srcCount || 0)) return;
    if (pair._srcCountSeen !== nowCount) {
      pair._srcCountSeen = nowCount;
      pair._srcSettleAt = Date.now();
      return;
    }
    if ((Date.now() - (pair._srcSettleAt || 0)) < _srcSettleMs) return;
    pair.srcCount = nowCount;
    pair._srcSettleAt = 0;
    pair._srcCountSeen = 0;
    ZFArrow.setStatus(pair, 'modified');
    ZFArrow.notifyMinimap(); persist();
    if (pair.autoloop) pair._autoPending = 'review';
    else toast('原对话已修改完成，点击箭头可发审核员复审', true);
  }
  /* 隐藏保活（内核 onMissing 钩子） */
  function onMissing(pair, missing) {
    if (!pair.el) return;
    if (missing) {
      if (pair.el.style.display !== 'none') { pair.el.style.display = 'none'; persist(); }
    } else {
      if (pair.el.style.display === 'none') {
        pair.el.style.display = '';
        ZFArrow.applyStatus(pair);
        persist();
        try { if (!pair._restoredToast) { pair._restoredToast = true; toast('箭头已随对话恢复（状态保留）', true); } } catch (eT) {}
      }
    }
  }

  /* ===== 自动回收编排器（保留结构；autoGatherOn 恒 false 即每帧早退） ===== */
  function p_hasConverge(srcId) {
    try {
      var g = window.ZFConvergeArrow && window.ZFConvergeArrow.getPairs ? window.ZFConvergeArrow.getPairs() : [];
      for (var i = 0; i < g.length; i++) if (String(g[i].srcId) === String(srcId)) return true;
    } catch (e) {}
    return false;
  }
  var _groupGatherTs = 0;
  function tryGroupAutoGather() {
    if (!autoGatherOn()) return;
    /* 自动回收已按用户要求停用（2026-11-01），保留结构与守卫供未来恢复 */
  }
  /* autoloop 闭环编排器：已停用（同上），保留钩位 */
  function autoLoopGather() { return; }

  /* ===== 创建（薄壳：渲染全委托内核） ===== */
  function create(srcChat, qcChat) {
    if (!srcChat || !qcChat || !srcChat.el || !qcChat.el) return;
    var inst = window.ZFArrow.create({
      srcId: srcChat.id, dstId: qcChat.id,
      kind: 'verify',
      type: 'sub', /* 派出小队箭头 → sub 小号 */
      colors: { line: CYAN, headStroke: '#7ff3ff', badgeText: '#00222a' },
      statuses: STATUS,
      badge: '审核中',
      state: 'toDst', status: 'pending',
      noteInput: true,
      persistKey: KEY, persist: persist,
      onClick: onArrowClick,
      detect: function (p) { detectReply(p); detectSrcModified(p); },
      onMissing: onMissing,
      getStatus: labelOf,
      getTitle: getTitleOf
    });
    if (inst) {
      inst.state = 'toDst';
      inst.question = firstQuestion(srcChat);
      inst.qcCount = assistantCount(qcChat);
      inst.autoloop = false;
      inst.fpHistory = [];
      inst.score = null;
      inst.scoreHistory = [];
      inst._gathered = false;
      persist();
    }
    return inst;
  }

  /* ===== 恢复（内核熔断 + 状态回填） ===== */
  function restorePairs(silent) {
    var n = window.ZFArrow.restore({
      key: KEY,
      rebuild: function (d) {
        var src = findChat(d.srcId), qc = findChat(d.qcId);
        if (!src || !qc) return null; /* 熔断 */
        var p = create(src, qc);
        if (!p) return null;
        p.state = d.state === 'toSrc' ? 'toSrc' : 'toDst';
        p.status = STATUS[d.status] ? d.status : 'pending';
        p.qcCount = d.qcCount || assistantCount(qc);
        p.rounds = d.rounds || 0;
        p.question = d.question || firstQuestion(src);
        p.fpHistory = d.fpHistory || [];
        p._lastFailAns = d.lastFailAns || '';
        p.score = (typeof d.score === 'number' ? d.score : null);
        p.passLine = d.passLine || vaPassLine();
        p.scoreHistory = d.scoreHistory || [];
        if (d.srcCount) p.srcCount = d.srcCount;
        p._lastHasFail = !!d.lastHasFail;
        ZFArrow.applyStatus(p);
        return p;
      }
    });
    if (n) {
      ZFArrow.notifyMinimap();
      if (!silent) toast('已恢复 ' + n + ' 条审核员箭头（含状态）', true);
      persist();
    }
    return n;
  }

  /* ===== 事件同步（multi 收口/发散联动，原样保留） ===== */
  document.addEventListener('zf-multi-gathered', function (ev) {
    try {
      var sid = ev.detail && ev.detail.srcId;
      pairsOf().forEach(function (p) {
        if (String(p.srcId) !== String(sid)) return;
        if (p.state !== 'toDst') return;
        if (p.status === 'suspended') return;
        var _wasPassed = (p.status === 'passed');
        p._autoPending = '';
        p.state = 'toSrc';
        p.srcCount = assistantCount(findChat(p.srcId) || {});
        p._autoPending = '';
        if (!_wasPassed) p.status = 'revising';
        ZFArrow.applyStatus(p); persist();
      });
    } catch (e) {}
  });
  document.addEventListener('zf-multi-scattered', function (ev) {
    try {
      var sid2 = ev.detail && ev.detail.srcId;
      pairsOf().forEach(function (p) {
        if (String(p.srcId) !== String(sid2)) return;
        if (p.state !== 'toSrc') return;
        p.state = 'toDst';
        p.status = 'pending';
        ZFArrow.applyStatus(p); persist();
      });
    } catch (e) {}
  });

  /* ===== 公开 API（签名不变，外部调用方零改动） ===== */
  window.ZFVerifyArrow = {
    create: function (s, q) { var r = create(s, q); ZFArrow.notifyMinimap(); return r; },
    /* 【v7.6.1 charlie】补暴露 restore（converge/thinker/summarizer 三壳均已暴露，唯独本壳漏了）：
       哨兵重建窗后 app-monitor._reviveArrowBonds 按 sh.restore(true) 触发各壳补恢复，无此键则审核箭头救不回来 */
    restore: function (silent) { restorePairs(silent); },
    getPairs: function () {
      return pairsOf().map(function (p) {
        return { srcId: p.srcId, qcId: p.dstId, state: p.state, status: p.status };
      });
    },
    /* 输入防丢（id 漂移兜底，原样保留） */
    takeNoteFor: function (boxId) {
      var arr = pairsOf();
      function takeOf(p) { return p._takeNote ? p._takeNote() : ''; }
      for (var i = 0; i < arr.length; i++) {
        var p = arr[i];
        if (String(p.dstId) === String(boxId) && p.el && p.el.isConnected) return takeOf(p);
        if (String(p.srcId) === String(boxId) && p.el && p.el.isConnected) { var _n = takeOf(p); if (_n) return _n; }
      }
      var _hitAny = false;
      for (var k = 0; k < arr.length; k++) {
        var pk = arr[k];
        if (pk.el && pk.el.isConnected && (String(pk.dstId) === String(boxId) || String(pk.srcId) === String(boxId))) { _hitAny = true; break; }
      }
      if (!_hitAny) {
        var _cands = [];
        for (var j = 0; j < arr.length; j++) {
          var q = arr[j];
          if (!q.el || !q.el.isConnected) continue;
          var _n2 = '';
          try { var ip = q.el.querySelector('.zfa-note input'); _n2 = (ip && ip.value.trim()) || (q.note && String(q.note).trim()) || ''; } catch (e) {}
          if (_n2) _cands.push(q);
        }
        if (_cands.length === 1) return takeOf(_cands[0]);
      }
      return '';
    },
    /* 批量回收（整理面板调用） */
    recallChild: function (boxId) {
      var arr = pairsOf();
      for (var i = 0; i < arr.length; i++) {
        var p = arr[i];
        if (String(p.dstId) === String(boxId) && p.el && p.el.isConnected && p.state === 'toDst') {
          try { onArrowClick(p, true); return true; } catch (e) { return false; }
        }
      }
      return false;
    },
    listAutoLoops: function () {
      return pairsOf().filter(function (p) { return p.autoloop; }).map(function (p) {
        return { srcId: p.srcId, qcId: p.dstId, status: p.status, rounds: p.rounds || 0, active: !p.dead && !p._loopDone };
      });
    },
    pauseAutoLoop: function (srcId) {
      var n = 0;
      pairsOf().forEach(function (p) {
        if (p.autoloop && (!srcId || String(p.srcId) === String(srcId))) { p._autoPending = ''; try { p.el.dataset.autoloop = 'paused'; } catch (e) {} p.autoloop = false; n++; }
      });
      persist(); ZFArrow.notifyMinimap();
      return n;
    },
    resumeAutoLoop: function (srcId) {
      var n = 0;
      pairsOf().forEach(function (p) {
        if ((!srcId || String(p.srcId) === String(srcId)) && (p.status === 'suspended' || (!p.autoloop && p.el && p.el.dataset.autoloop === 'paused'))) {
          p.autoloop = true; p.fpHistory = []; p._lastFailAns = ''; p._loopDone = false; p._verdictAt = Date.now();
          try { p.el.dataset.autoloop = 'on'; } catch (e) {}
          if (p.status === 'suspended') ZFArrow.setStatus(p, p.state === 'toDst' ? 'revising' : 'reviewing');
          n++;
        }
      });
      persist(); ZFArrow.notifyMinimap();
      return n;
    },
    autoGatherActive: function () { return autoGatherOn(); },
    getScoreLog: function () { try { return JSON.parse(localStorage.getItem(SCORE_LOG_KEY) || '[]'); } catch (e) { return []; } },
    scoreSummary: function () { return vaScoreSummary(); },
    getScoreHistory: function (srcId) {
      var arr = pairsOf();
      for (var i = 0; i < arr.length; i++) {
        if (String(arr[i].srcId) === String(srcId)) return (arr[i].scoreHistory || []).slice();
      }
      return [];
    }
  };

  /* ===== 启动恢复（localStorage + 服务器双源，内核熔断） ===== */
  (function waitRestore() {
    var tries = 0, serverFetched = false;
    var timer = setInterval(function () {
      tries++;
      var raw = null;
      try { raw = localStorage.getItem(KEY); } catch (e) { raw = null; }
      var hasSaved = raw && raw !== '[]' && raw !== 'null';
      var anyBox = window.App && App.chatBoxes && App.chatBoxes.length > 0;
      if (tries > 600) { clearInterval(timer); return; }
      if (hasSaved && anyBox) {
        restorePairs(true);
        var _total = 0, _done = 0;
        try { _total = (JSON.parse(raw) || []).length; } catch (e) {}
        _done = pairsOf().filter(function (p) { return p.el && p.el.isConnected; }).length;
        if (!_total || _done >= _total) clearInterval(timer);
        return;
      }
      /* 本地无档 → 尝试服务器双写恢复一次 */
      if (!hasSaved && !serverFetched && anyBox && tries > 3) {
        serverFetched = true;
        fetch('/api/verify-pairs').then(function (r) { return r.json(); }).then(function (j) {
          try {
            if (j && j.pairs) { localStorage.setItem(KEY, j.pairs); restorePairs(true); }
          } catch (eS) {}
        }).catch(function () {});
      }
    }, 1000);
  })();
  // [verify-arrow] v3 薄壳已加载（内核版）

  /* ===== [⑤ 审核窗闲置自回收 2026-12-03 delta·d954收敛项⑤] =====
     目标：审核完成（passed）且无人再动的审核窗，闲置 10 分钟后自动折叠到标题条，防画布窗堆积。
     安全护栏（缺省安全，逐条有守卫）：
     - 回收动作走 App.closeChatBox：其 P1 守卫把默认关闭折叠为「最小化到标题」，数据零丢失，
       本功能绝不设置 _realDeleteConfirmed，永不真删；
     - 只处理 kind==='verify' 配对且终态 passed；流动态/失效/待人工一律不碰；
     - 任何窗口忙碌（isSending/_thinking/abortController/队列非空）即跳过；
     - 用户交互（点击该窗）即续命：_userTouchAt 刷新，静默计时重新起算；
     - autoloop 挂起中的下一步（_autoPending）不抢，等编排器走完；
     - localStorage 开关 zf_verify_idle_recycle（默认开，'0' 关）。 */
  (function installIdleRecycler() {
    var IDLE_MS = 10 * 60 * 1000;          /* 闲置阈值：10 分钟 */
    var TICK_MS = 60 * 1000;               /* 巡回周期：1 分钟 */
    var LS_SW = 'zf_verify_idle_recycle';
    function swOn() {
      try { return localStorage.getItem(LS_SW) !== '0'; } catch (e) { return true; }
    }
    function markTouch(boxId) {
      var arr = pairsOf();
      for (var i = 0; i < arr.length; i++) {
        var p = arr[i];
        if (String(p.dstId) === String(boxId) || String(p.srcId) === String(boxId)) {
          p._userTouchAt = Date.now();
        }
      }
    }
    /* 用户交互即续命：捕获阶段挂 body，点中任何 verify 配对两端窗口才登记 */
    try {
      document.body.addEventListener('click', function (ev) {
        try {
          var t = ev.target;
          var _boxEl = null;
          while (t && t !== document.body) {
            if (t.classList && t.classList.contains('chatbox') && t.id) { _boxEl = t; break; }
            t = t.parentNode;
          }
          if (_boxEl) markTouch(_boxEl.id);
        } catch (e) {}
      }, true);
    } catch (e) {}
    setInterval(function () {
      try {
        if (!swOn()) return;
        if (typeof App === 'undefined' || typeof App.closeChatBox !== 'function') return;
        var now = Date.now();
        var arr = pairsOf();
        for (var i = 0; i < arr.length; i++) {
          var p = arr[i];
          if (p.status !== 'passed') continue;                 /* 终态闸：只收审核完成 */
          if (!p._verdictAt) continue;                         /* 无裁决时间宁可不收 */
          if (p._autoPending) continue;                        /* 编排器有挂起下一步不抢 */
          var qc = findChat(p.dstId);
          if (!qc || !qc.el || !qc.el.isConnected) continue;   /* 已折叠/已关，无可收 */
          if (isChatBusy(qc)) continue;                        /* 忙碌守卫 */
          if (p._userTouchAt && (now - p._userTouchAt) < IDLE_MS) continue; /* 交互续命闸 */
          if ((now - p._verdictAt) >= IDLE_MS) {
            try {
              App.closeChatBox(qc);
              toast('审核窗闲置超 10 分钟，已自动折叠到标题（数据保留，点标题可展开）', true);
            } catch (eR) {}
          }
        }
      } catch (e) {}
    }, TICK_MS);
  })();
})();
;

/* ==== chatbox-thinker-arrow.js ==== */
/* ============================================================
 * chatbox-thinker-arrow.js —— 策划师紫色方向箭头（v2 薄壳·内核版）
 * 渲染/定位/rAF循环/z-index/悬停提升/恢复熔断 全部委托 zf-arrow-core.js
 * 本壳只保留业务：策划/讨论/反驳/进化/验证 五种角色文案分表 + 结论回注 + 隐藏保活
 * 状态：pending(策划中·紫·流动) / clarified(已策划·紫罗兰) / applied(已策划·绿) / failed(失效·灰)
 * 用法：window.ZFThinkerArrow.create(srcChat, thinkerChat) → type:'sub'（派出小队，小号）
 * ============================================================ */
(function () {
  'use strict';
  if (window.ZFThinkerArrow) return;

  var PURPLE = '#b388ff';
  var VIOLET = '#7c4dff';
  var KEY = 'zf_thinker_pairs';

  var STATUS = {
    modified:  { color: '#00e676', text: '修改完成', flow: false },
    done:      { color: '#00e676', text: '策划完成', flow: false },
    pending:   { color: PURPLE, text: '策划中', flow: true },
    clarified: { color: VIOLET, text: '已策划', flow: false },
    applied:   { color: '#00e676', text: '已策划', flow: false },
    failed:    { color: '#9e9e9e', text: '已失效', flow: false }
  };
  /* 【自定义角色·讨论文案】自定义角色复用紫色箭头时，「策划中/已策划」名不副实，改用「讨论中」系文案 */
  var STATUS_DISCUSS = {
    modified:  { color: '#00e676', text: '修改完成', flow: false },
    done:      { color: '#00e676', text: '讨论完成', flow: false },
    pending:   { color: PURPLE, text: '讨论中', flow: true },
    clarified: { color: VIOLET, text: '已讨论', flow: false },
    applied:   { color: '#00e676', text: '已讨论', flow: false },
    failed:    { color: '#9e9e9e', text: '已失效', flow: false }
  };
  /* 【反驳师·红队文案】反驳师复用紫色箭头时，文案改用「反驳中」系（与策划/审核并列的第三种角色） */
  var STATUS_OBJECTOR = {
    modified:  { color: '#00e676', text: '修改完成', flow: false },
    done:      { color: '#00e676', text: '反驳完成', flow: false },
    pending:   { color: PURPLE, text: '反驳中', flow: true },
    clarified: { color: VIOLET, text: '已反驳', flow: false },
    applied:   { color: '#00e676', text: '已反驳', flow: false },
    failed:    { color: '#9e9e9e', text: '已失效', flow: false }
  };
  /* 【进化师·进化文案】进化师复用反驳师链路时，箭头文案用「进化中」系（判定优先级：进化 > 反驳 > 自定义） */
  var STATUS_EVOLUTION = {
    modified:  { color: '#00e676', text: '修改完成', flow: false },
    done:      { color: '#00e676', text: '进化完成', flow: false },
    pending:   { color: PURPLE, text: '进化中', flow: true },
    clarified: { color: VIOLET, text: '已进化', flow: false },
    applied:   { color: '#00e676', text: '已进化', flow: false },
    failed:    { color: '#9e9e9e', text: '已失效', flow: false }
  };
  /* 【验证师·终验文案】验证师窗（_isVerifierChat）用「验证中」系（判定优先级：验证 > 进化 > 反驳 > 自定义） */
  var STATUS_VERIFIER = {
    modified:  { color: '#00e676', text: '修改完成', flow: false },
    done:      { color: '#00e676', text: '验证完成', flow: false },
    pending:   { color: PURPLE, text: '验证中', flow: true },
    clarified: { color: VIOLET, text: '已验证', flow: false },
    applied:   { color: '#00e676', text: '已验证', flow: false },
    failed:    { color: '#9e9e9e', text: '已失效', flow: false }
  };
  /* 兼容结论标记：策划师/思想家（旧）/自定义角色（自定义·结论）/反驳师/进化师/验证师 */
  var CONCLUSION_RE = /【(?:策划师|思想家|自定义·?|反驳师|进化师|验证师)结论】/;

  function findChat(id) {
    var boxes = (window.App && App.chatBoxes) || [];
    for (var i = 0; i < boxes.length; i++) {
      var c = boxes[i];
      if (c && String(c.id) === String(id) && c.el && c.el.isConnected) return c;
    }
    return null;
  }
  function lastAnswer(chat) {
    /* 跳过 ⏱__TASKMETA__ 元数据消息，避免把 meta 行当结论回注 */
    var META = '\u23F1__TASKMETA__';
    if (!chat || !chat.history) return '';
    for (var i = chat.history.length - 1; i >= 0; i--) {
      if (chat.history[i].role === 'assistant') {
        var c = String(chat.history[i].content || '');
        if (c.indexOf(META) === 0) continue;
        if (c.trim()) return c;
      }
    }
    return '';
  }
  function lastUserMsg(chat) {
    try {
      var h = (chat && chat.history) || [];
      for (var i = h.length - 1; i >= 0; i--) {
        if (h[i].role !== 'user') continue;
        var c = String(h[i].content || '').trim();
        if (!c) continue;
        if (c.indexOf('（策划师素材包') === 0 || c.indexOf('（审核员素材包') === 0) continue;
        if (c.indexOf('这是策划师') === 0 || c.indexOf('原对话有了新进展') === 0) continue;
        if (c.indexOf('请针对以下内容做任务扩展') === 0) continue;
        if (h[i]._guardInject || h[i]._verifyRound || h[i]._thinkerRound) continue;
        var _full = c.length > 3000;
        return _full ? c.slice(0, 3000) + '\n\n【提示】原消息超过 3000 字，已截断，仅保留前 3000 字。' : c;
      }
    } catch (e) {}
    return '';
  }
  function assistantCount(chat) {
    if (!chat || !chat.history) return 0;
    var n = 0;
    for (var i = 0; i < chat.history.length; i++) {
      if (chat.history[i].role === 'assistant' && String(chat.history[i].content || '').trim()) n++;
    }
    return n;
  }
  function sendTo(chat, text) {
    try {
      App.addMsg(chat.el, text, 'user', chat.modelId);
      chat.history.push({ role: 'user', content: text });
      App.sendToModel(chat.el, chat);
    } catch (e) {
      try { Store.addLog('error', chat.id, 'thinker-arrow', '发送失败: ' + e.message); } catch (e2) {}
    }
  }
  function toast(msg, ok) {
    try { if (App._stepToast) App._stepToast(msg, !!ok); } catch (e) {}
  }
  function cleanQuestionText(c) {
    try {
      var idx8 = c.indexOf('【当前项目上下文】');
      if (idx8 > 0) c = c.slice(0, idx8);
      else {
        var m = c.match(/-{2,}\s*上下文结束\s*-{2,}/);
        if (m && m.index !== undefined) c = c.slice(m.index + m[0].length);
      }
      c = c.replace(/^[（(][^（）()]*[)）]\s*/g, '');
      c = c.replace(/^@[^\s@]{1,20}\s*/g, '');
      c = c.replace(/^(【[^】]{1,20}】|#[^\s#]{1,20}\s*|\[[^\]]{1,20}\])\s*/g, '');
      return c.trim();
    } catch (e) { return c; }
  }
  function firstQuestion(chat) {
    try {
      var h = (chat && chat.history) || [];
      for (var i = 0; i < h.length; i++) {
        if (h[i].role !== 'user') continue;
        var c = String(h[i].content || '').trim();
        if (!c) continue;
        if (c.indexOf('（策划师素材包') === 0) continue;
        if (c.indexOf('（审核员素材包') === 0) continue;
        if (/^【?(系统|系统提示|守卫|安全|注入)|^\[?(SYSTEM|GUARD|INJECT)\b/i.test(c)) continue;
        if (h[i]._guardInject || h[i]._verifyRound || h[i]._continueRound || h[i]._thinkerRound) continue;
        c = cleanQuestionText(c);
        if (!c) continue;
        c = c.replace(/\s+/g, ' ').trim();
        return c.length > 60 ? c.slice(0, 60) + '…' : c;
      }
    } catch (e) {}
    return '';
  }
  // 提取最新结论行（兼容策划师/思想家/自定义/反驳师/进化师/验证师标记），无则返回 ''
  function lastConclusion(chat) {
    var ans = lastAnswer(chat);
    if (!ans) return '';
    var idx = Math.max(ans.lastIndexOf('【策划师结论】'), ans.lastIndexOf('【思想家结论】'), ans.lastIndexOf('【自定义·结论】'), ans.lastIndexOf('【自定义结论】'), ans.lastIndexOf('【反驳师结论】'), ans.lastIndexOf('【进化师结论】'), ans.lastIndexOf('【验证师结论】'));
    if (idx < 0) return '';
    var tail = String(ans).slice(idx);
    var lines = tail.split('\n');
    var first = (lines[0] || '').trim();
    if (first.length > '【策划师结论】'.length || first.length > '【思想家结论】'.length) return first;
    var collected = [lines[0]];
    for (var li = 1; li < lines.length; li++) {
      var ln = lines[li].trim();
      if (!ln) { if (collected.length > 1) break; continue; }
      if (/^#{1,3}\s/.test(ln) && collected.length > 1) break;
      collected.push(lines[li]);
    }
    return collected.join('\n').trim();
  }

  /* ---------- 角色文案表选择 ---------- */
  function tableOf(p) {
    var useDiscuss = !!p.custom && !p.objector && !p.evolution && !p.verifier;
    return p.verifier ? STATUS_VERIFIER : (p.evolution ? STATUS_EVOLUTION : (p.objector ? STATUS_OBJECTOR : (useDiscuss ? STATUS_DISCUSS : STATUS)));
  }

  /* ---------- 存档（数据本壳持有） ---------- */
  function persist() {
    try {
      var _mem = window.ZFArrow.all().filter(function (p) { return p.kind === 'thinker'; }).map(function (p) {
        return { srcId: p.srcId, tkId: p.dstId, state: p.state, status: p.status, phase: p.phase || '', tkCount: p.tkCount || 0, rounds: p.rounds || 0, question: p.question || '', custom: !!p.custom, objector: !!p.objector, evolution: !!p.evolution, verifier: !!p.verifier };
      });
      /* 【v7.2.3 宽限合并·charlie】内核 restore 保留的 _missAt 宽限条目不在内存实例里（对端框尚未恢复），
         persist 直接覆写会把它们洗掉 → 重启慢恢复场景箭头被永久误删；restorePairs 的 if(n)persist() 在
         部分恢复成功时也会触发此洗档。写盘前先合并回来。 */
      try {
        var _prev = JSON.parse(localStorage.getItem(KEY) || '[]');
        if (Array.isArray(_prev)) {
          var _exist = {};
          _mem.forEach(function (x) { _exist[String(x.srcId) + '|' + String(x.tkId)] = 1; });
          _prev.forEach(function (d) {
            if (d && d._missAt && !_exist[String(d.srcId) + '|' + String(d.tkId)]) _mem.push(d);
          });
        }
      } catch (eM) {}
      localStorage.setItem(KEY, JSON.stringify(_mem));
    } catch (e) {}
  }

  /* ---------- 点击状态机（业务原样保留） ---------- */
  function onArrowClick(pair, fromAuto) {
    var src = findChat(pair.srcId);
    var tk = findChat(pair.dstId);
    /* 【修复·2026-11 子对话收不到父消息】对端临时关闭（el 已断连）时旧逻辑直接 ZFArrow.remove(pair)，导致箭头被误删、消息丢失；改为保留档案并提示用户重新打开对应窗口 */
    if (!src && !tk) { toast('父对话与子对话均已关闭，箭头暂无法使用（保留待恢复）', false); return; }
    if (!src) { toast('父对话窗口已关闭，无法传送；请先重新打开父对话', false); return; }
    if (!tk) { toast('子对话窗口已关闭，消息暂未送达；请重新打开该子对话后再点箭头', false); return; }
    var note = pair._takeNote ? pair._takeNote() : '';

    // 状态机（pair.phase）：
    //  - 未送出/已回注完（phase 为空或 'injected'）：点击 → 把原对话最新内容送策划师扩展
    //  - 'sent'（已送策划师，等回复）：点击 → 回注策划师结论到原对话
    if (pair.phase === 'sent') {
      var concl = lastConclusion(tk);
      var ans = lastAnswer(tk);
      if (!ans) { toast(pair.objector ? '反驳师还没有结论，无法回注' : (pair.custom ? '自定义角色还没有结论，无法回注' : '策划师还没有结论，无法回注'), false); return; }
      var msg;
      if (pair.custom) {
        msg = pair.objector
          ? ('（反驳结论·回注）\n这是反驳师（红队）的攻击性意见，逐条列出前提漏洞/隐藏风险/可行性问题及严重度，仅供你参考，是否据此修正方案由用户决定：\n\n' + (concl || ans))
          : ('（自定义结论·回注）\n这是自定义角色的结论，仅供你参考，是否采纳由用户决定：\n\n' + (concl || ans));
      } else {
        msg = concl
        ? ('（策划方案·陈列）\n这是策划师回笼的方案结论，仅供汇总对比与用户裁决，【禁止直接开工】：在用户明确下达开工指令（主对话执行或派施工队）之前，不得修改任何代码文件、不得调用 plan_batch.claim 执行计划。请先做多方案对比陈列（各自目标/涉及文件/风险），并标出各方案末行的 plan_id 供派单。\n【参数已确认】以下结论中的参数与口径视为用户已确认，严禁再次 ask_user 追问这些信息：\n\n' + concl)
        : ('（策划方案·陈列）\n这是策划师的扩展思考，仅供参考对比，【禁止直接开工】——用户未明确下令前不得改代码文件。请参考并把任务清晰化后继续（其中已明确的参数视为已确认，不要重复追问）：\n\n' + ans);
        msg += '\n【落盘与定稿规则】① 若上述结论含「【策划案路径：…】」标记：请 read_file 读取该 md 存为「待定稿策划案」，向用户陈列要点并等待定稿（用户说「定稿/开工/按方案做」等明确指令才放行）；未定稿前禁止修改任何业务代码文件。② 若结论没有路径标记：请提示策划师补落盘 md 并在结论行末尾补「【策划案路径：…】」标记后再定稿。③ 定稿后：施工派单时把该 md 路径随任务上下文带给施工队（施工队按策划书施工）。';
        if (concl && ans && ans !== concl) {
          msg += '\n\n<details>\n<summary>📄 策划师完整思考（点击展开）</summary>\n\n' + ans.slice(0, 20000) + '\n\n</details>';
        }
      }
      pair.phase = 'injected';
      pair.state = 'toSrc';
      pair.tkCount = assistantCount(tk);
      ZFArrow.setStatus(pair, concl ? 'done' : 'applied');
      sendTo(src, msg + note);
      toast('已回注原对话；在原对话补充意见后点击箭头即可送回' + (pair.objector ? '反驳师' : (pair.custom ? '自定义角色' : '策划师')), true);
      return;
    }

    // 初始段：原对话 → 策划师（首轮扩展，或用户在原对话补充修改意见后送回）
    var userNew = lastUserMsg(src);
    var ans2 = lastAnswer(src);
    if (!userNew && !ans2) { toast('原对话还没有内容，无法传送', false); return; }
    var body = userNew ? userNew : ans2;
    pair.state = 'toDst';
    pair.phase = 'sent';
    pair.tkCount = assistantCount(tk);
    ZFArrow.setStatus(pair, 'pending');
    sendTo(tk, pair.objector
      ? ('请针对以下内容做反驳（红队方案攻击）：攻击前提假设、隐藏风险、可行性漏洞。每条反驳标注严重度【高/中/低】，无实质问题则明说，不许为反驳而反驳。最终在结论行给出【反驳师结论】标记：\n\n' + body)
      : (pair.custom
        ? ('请针对以下内容按你的角色职责处理（多轮追问也可），最终在结论行给出【自定义结论】标记：\n\n' + body)
        : ('请针对以下内容做任务策划与澄清（多轮追问也可），最终给出【策划师结论】：\n\n' + body)) + note);
    toast(pair.objector ? '已送反驳师反驳（进行中）' : (pair.custom ? '已送自定义角色处理（进行中）' : '已送策划师策划（策划中）'), true);
  }

  /* ---------- 回复自动检测（内核 tick detect 钩子） ---------- */
  function detectReply(pair) {
    if (pair.status !== 'pending') return;
    var tk = findChat(pair.dstId);
    if (!tk) return;
    /* 策划师仍在发送/流式/重试中时不判定"已回复"（v27 卡顿防误判） */
    if (tk.isSending) return;
    var nowCount = assistantCount(tk);
    if (nowCount <= (pair.tkCount || 0)) return;
    var ans = lastAnswer(tk);
    if (!ans) return;
    pair.tkCount = nowCount;
    pair.rounds = (pair.rounds || 0) + 1;
    if (CONCLUSION_RE.test(ans)) {
      pair.phase = 'sent';
      ZFArrow.setStatus(pair, 'clarified');
      toast('策划师已给出结论，点击箭头即可传回原对话', true);
      pair._replied = true;
    } else {
      ZFArrow.setStatus(pair, 'pending');
    }
  }
  function detectSrcModified(pair) {
    if (pair.status !== 'applied' && pair.status !== 'done') return;
    var src = findChat(pair.srcId);
    if (!src) return;
    var nowCount = assistantCount(src);
    if (nowCount <= (pair.srcCount || 0)) return;
    pair.srcCount = nowCount;
    ZFArrow.setStatus(pair, 'modified');
    toast('原对话已按策划结论修改完成', true);
  }

  /* ---------- 隐藏保活：对端临时关闭只隐藏不删（内核 tick hide/show 钩子） ---------- */
  function onMissing(pair, missing) {
    if (!pair.el) return;
    if (missing) {
      if (pair.el.style.display !== 'none') { pair.el.style.display = 'none'; persist(); }
    } else {
      if (pair.el.style.display === 'none') {
        pair.el.style.display = '';
        ZFArrow.applyStatus(pair);
        persist();
        try { if (!pair._restoredToast) { pair._restoredToast = true; toast('箭头已随对话恢复（状态保留）', true); } } catch (e) {}
      }
    }
  }

  /* ---------- 创建（薄壳） ---------- */
  function create(srcChat, tkChat) {
    if (!srcChat || !tkChat || !srcChat.el || !tkChat.el) return;
    var inst = window.ZFArrow.create({
      srcId: srcChat.id, dstId: tkChat.id,
      kind: 'thinker',
      /* 派出小队箭头（主↔子角色）→ sub 小号（约 main 60%），减少同屏拥挤；swarm 汇聚总箭头保持大号 */
      type: 'sub',
      colors: { line: PURPLE, headStroke: '#d9c2ff', badgeText: '#1a0a2e' },
      statuses: STATUS, /* 运行时按角色分表重选（见 refreshTable） */
      badge: '策划中',
      state: 'toDst', status: 'pending',
      noteInput: true,
      persistKey: KEY, persist: persist,
      onClick: onArrowClick,
      detect: function (p) { detectReply(p); detectSrcModified(p); },
      onMissing: onMissing,
      getTitle: function (p, st) {
        var useDiscuss = !!p.custom && !p.objector && !p.evolution && !p.verifier;
        return (p.question ? '【' + p.question + '】\n' : '') + '当前状态：' + st.text + (useDiscuss ? '（已讨论 ' : '（已策划 ') + (p.rounds || 0) + ' 轮）（点击：把' + (useDiscuss ? '自定义角色' : '策划师') + '结论回注箭头指向的对话）';
      }
    });
    if (inst) {
      /* 角色标志判定（优先级：验证 > 进化 > 反驳 > 自定义） */
      try { inst.verifier = !!(tkChat.el && tkChat.el._isVerifierChat); } catch (e) { inst.verifier = false; }
      try { inst.evolution = !!(tkChat.el && tkChat.el._isEvolutionChat); } catch (e) { inst.evolution = false; }
      try { inst.objector = !!(tkChat.el && tkChat.el._isObjectorChat); } catch (e) { inst.objector = false; }
      try { inst.custom = !!(tkChat.el && tkChat.el._isCustomChat); } catch (e) { inst.custom = false; }
      /* 【协议化接入·反驳师⑤建议】新角色只需 _isTeam_ 前缀标志，零内核改动：
         el._isTeam_<角色名>=true → 自动生成该角色的文案表（「<角色名>中」系），注册一次即可 */
      try {
        if (!inst.verifier && !inst.evolution && !inst.objector && !inst.custom && tkChat.el) {
          for (var k in tkChat.el) {
            if (k.indexOf('_isTeam_') === 0 && tkChat.el[k]) {
              var rn = k.slice(8);
              var tKey = 'team_' + rn;
              if (!ZFArrow.TYPES._teamTables) ZFArrow.TYPES._teamTables = {};
              if (!ZFArrow.TYPES._teamTables[tKey]) {
                ZFArrow.TYPES._teamTables[tKey] = {
                  modified: { color: '#00e676', text: '修改完成', flow: false },
                  done: { color: '#00e676', text: rn + '完成', flow: false },
                  pending: { color: PURPLE, text: rn + '中', flow: true },
                  clarified: { color: VIOLET, text: '已' + rn, flow: false },
                  applied: { color: '#00e676', text: '已' + rn, flow: false },
                  failed: { color: '#9e9e9e', text: '已失效', flow: false }
                };
              }
              inst.teamRole = tKey;
              break;
            }
          }
        }
      } catch (eT) {}
      inst.question = firstQuestion(srcChat);
      inst.tkCount = assistantCount(tkChat);
      applyStatusThin(inst);
      persist();
    }
    return inst;
  }
  /* 按角色分表重刷状态（statuses 替换后重应用） */
  function applyStatusThin(p) {
    var t = tableOf(p);
    if (p.teamRole && ZFArrow.TYPES._teamTables && ZFArrow.TYPES._teamTables[p.teamRole]) t = ZFArrow.TYPES._teamTables[p.teamRole];
    p.statuses = t;
    ZFArrow.applyStatus(p);
  }
  function refreshAll() {
    window.ZFArrow.all().forEach(function (p) { if (p.kind === 'thinker') applyStatusThin(p); });
  }

  /* ---------- 恢复（内核熔断） ---------- */
  function restorePairs(silent) {
    var n = window.ZFArrow.restore({
      key: KEY,
      rebuild: function (d) {
        var src = findChat(d.srcId), tk = findChat(d.tkId);
        if (!src || !tk) return null; /* 熔断 */
        try { if (tk.el && tk.el._isSummarizerChat) return null; } catch (e) {} /* 防串扰 */
        var p = create(src, tk);
        if (!p) return null;
        p.state = d.state === 'toSrc' ? 'toSrc' : 'toDst';
        p.status = STATUS[d.status] ? d.status : 'pending';
        p.phase = d.phase || '';
        p.tkCount = d.tkCount || assistantCount(tk);
        p.rounds = d.rounds || 0;
        p.question = d.question || firstQuestion(src);
        /* 标志持久化：优先存档值，老数据按 DOM 重判 */
        try { p.custom = (d.custom === true || d.custom === false) ? d.custom : !!(tk.el && tk.el._isCustomChat); } catch (e) {}
        try { p.objector = (d.objector === true || d.objector === false) ? d.objector : !!(tk.el && tk.el._isObjectorChat); } catch (e) {}
        try { p.evolution = (d.evolution === true || d.evolution === false) ? d.evolution : !!(tk.el && tk.el._isEvolutionChat); } catch (e) {}
        try { p.verifier = (d.verifier === true || d.verifier === false) ? d.verifier : !!(tk.el && tk.el._isVerifierChat); } catch (e) {}
        applyStatusThin(p);
        return p;
      }
    });
    if (n && !silent) toast('已恢复 ' + n + ' 条策划师箭头（含状态）', true);
    if (n) persist();
    return n;
  }

  /* ---------- 事件同步（multi 收口/发散联动，原样保留） ---------- */
  document.addEventListener('zf-multi-gathered', function (ev) {
    try {
      var sid = ev.detail && ev.detail.srcId;
      window.ZFArrow.all().forEach(function (p) {
        if (p.kind !== 'thinker' || String(p.srcId) !== String(sid)) return;
        if (p.state !== 'toDst') return;
        p.state = 'toSrc'; p.phase = 'injected';
        p.tkCount = assistantCount(findChat(p.dstId) || {});
        p.status = 'applied';
        applyStatusThin(p); persist();
      });
    } catch (e) {}
  });
  document.addEventListener('zf-multi-scattered', function (ev) {
    try {
      var sid2 = ev.detail && ev.detail.srcId;
      window.ZFArrow.all().forEach(function (p) {
        if (p.kind !== 'thinker' || String(p.srcId) !== String(sid2)) return;
        if (p.state !== 'toSrc') return;
        p.state = 'toDst'; p.phase = 'sent'; p.status = 'pending';
        applyStatusThin(p); persist();
      });
    } catch (e) {}
  });

  window.ZFThinkerArrow = {
    create: create,
    restore: restorePairs,
    refreshAll: refreshAll,
    getPairs: function () {
      return window.ZFArrow.all().filter(function (p) { return p.kind === 'thinker'; })
        .map(function (p) { return { srcId: p.srcId, tkId: p.dstId, state: p.state, status: p.status, custom: !!p.custom, objector: !!p.objector, evolution: !!p.evolution, verifier: !!p.verifier }; });
    },
    /* 【输入防丢】收口箭头回收时取走输入框补充文字（取走即清空；含 id 漂移兜底） */
    takeNoteFor: function (boxId) {
      var list = window.ZFArrow.all().filter(function (p) { return p.kind === 'thinker'; });
      function takeOf(p) { return p._takeNote ? p._takeNote() : ''; }
      for (var i = 0; i < list.length; i++) {
        var p = list[i];
        if (String(p.dstId) === String(boxId) && p.el && p.el.isConnected) return takeOf(p);
        if (String(p.srcId) === String(boxId) && p.el && p.el.isConnected) { var _n = takeOf(p); if (_n) return _n; }
      }
      var _hitAny = false;
      for (var k = 0; k < list.length; k++) {
        var pk = list[k];
        if (pk.el && pk.el.isConnected && (String(pk.dstId) === String(boxId) || String(pk.srcId) === String(boxId))) { _hitAny = true; break; }
      }
      if (!_hitAny) {
        var _cands = [];
        for (var j = 0; j < list.length; j++) {
          var q = list[j];
          if (!q.el || !q.el.isConnected) continue;
          var _n2 = '';
          try { var ip = q.el.querySelector('.zfa-note input'); _n2 = (ip && ip.value.trim()) || (q.note && String(q.note).trim()) || ''; } catch (e) {}
          if (_n2) _cands.push(q);
        }
        if (_cands.length === 1) return takeOf(_cands[0]);
      }
      return '';
    },
    recallChild: function (boxId) {
      var list = window.ZFArrow.all().filter(function (p) { return p.kind === 'thinker'; });
      for (var i = 0; i < list.length; i++) {
        var p = list[i];
        if (String(p.dstId) === String(boxId) && p.el && p.el.isConnected && p.phase === 'sent') {
          try { onArrowClick(p, true); return true; } catch (e) { return false; }
        }
      }
      return false;
    }
  };

  /* ---------- 启动恢复（含挂载重试 + OOM 治理：无进展即停） ---------- */
  (function waitRestore() {
    var tries = 0;
    var timer = setInterval(function () {
      tries++;
      var raw = null;
      try { raw = localStorage.getItem(KEY); } catch (e) { raw = null; }
      var hasSaved = raw && raw !== '[]' && raw !== 'null';
      var anyBox = window.App && App.chatBoxes && App.chatBoxes.length > 0;
      if (tries > 600) {
        if (tries % 5 !== 0) return; /* 600 秒后降频 5 秒一试 */
      }
      if ((hasSaved && anyBox) || tries > 60) {
        if (hasSaved) restorePairs(true);
        var _total = 0, _done = 0;
        try { _total = (JSON.parse(raw) || []).length; } catch (e) { _total = 0; }
        _done = window.ZFArrow.all().filter(function (p) { return p.kind === 'thinker' && p.el && p.el.isConnected; }).length;
        if (_total && _done >= _total) { clearInterval(timer); return; }
        if (_done > (timer._lastDone || 0)) { timer._lastDone = _done; timer._stagnant = 0; }
        else if (tries > 600) { timer._stagnant = (timer._stagnant || 0) + 1; if (timer._stagnant >= 60) { clearInterval(timer); return; } }
        if (!hasSaved && _total === 0) { clearInterval(timer); }
      }
    }, 1000);
  })();
  // [thinker-arrow] v2 薄壳已加载（内核版）
})();
;

/* ==== chatbox-summarizer-arrow.js ==== */
/* ============================================================
 * chatbox-summarizer-arrow.js —— 总结师琥珀色方向箭头（v2 薄壳·内核版）
 * 渲染/定位/rAF循环/z-index/悬停提升/恢复熔断 全部委托 zf-arrow-core.js
 * 本壳只保留业务：总结状态机 + 沉淀提取 + 回注原对话
 * 状态：pending(总结中·琥珀·流动) / clarified(已总结·深琥珀) / applied(已沉淀·绿) / failed(失效·灰)
 * 用法：window.ZFSummarizerArrow.create(srcChat, thinkerChat) → type:'sub'（派出小队，小号）
 * ============================================================ */
(function () {
  'use strict';
  if (window.ZFSummarizerArrow) return;

  var AMBER = '#ffb300';
  var AMBER_D = '#ff8f00';
  var KEY = 'zf_summarizer_pairs';
  var CONCLUSION_RE = /【总结师沉淀】/;

  var STATUS = {
    modified:  { color: '#00e676', text: '修改完成', flow: false },
    done:      { color: '#00e676', text: '总结完成', flow: false },
    pending:   { color: AMBER, text: '总结中', flow: true },
    clarified: { color: AMBER_D, text: '已总结', flow: false },
    applied:   { color: '#00e676', text: '已沉淀', flow: false },
    failed:    { color: '#9e9e9e', text: '已失效', flow: false }
  };

  function findChat(id) {
    try {
      if (window.App && App.findChatBox) return App.findChatBox(id);
      var list = (window.App && App.chatBoxes) || [];
      for (var i = 0; i < list.length; i++) { if (String(list[i].id) === String(id)) return list[i]; }
    } catch (e) {}
    return null;
  }
  function lastAnswer(chat) {
    try {
      var h = (chat && chat.history) || [];
      for (var i = h.length - 1; i >= 0; i--) {
        if (h[i].role === 'assistant' && String(h[i].content || '').trim()) return String(h[i].content);
      }
    } catch (e) {}
    return '';
  }
  function lastUserMsg(chat) {
    try {
      var h = (chat && chat.history) || [];
      for (var i = h.length - 1; i >= 0; i--) {
        if (h[i].role !== 'user') continue;
        var c = String(h[i].content || '').trim();
        if (!c || c.indexOf('（策划师素材包') === 0 || c.indexOf('（审核员素材包') === 0 || c.indexOf('（总结师素材包') === 0) continue;
        if (/^【?(系统|系统提示|素材包)/.test(c)) continue;
        return c;
      }
    } catch (e) {}
    return '';
  }
  function firstQuestion(chat) {
    try {
      var h = (chat && chat.history) || [];
      for (var i = 0; i < h.length; i++) {
        if (h[i].role !== 'user') continue;
        var c = String(h[i].content || '').trim();
        if (!c) continue;
        if (c.indexOf('（策划师素材包') === 0) continue;
        if (c.indexOf('（审核员素材包') === 0) continue;
        if (c.indexOf('（总结师素材包') === 0) continue;
        if (/^【?(系统|系统提示|素材包)/.test(c)) continue;
        /* 【v8 上下文后置】取【当前项目上下文】之前正文 */
        var idx8 = c.indexOf('【当前项目上下文】');
        if (idx8 > 0) c = c.slice(0, idx8);
        else {
          var m = c.match(/-{2,}\s*上下文结束\s*-{2,}/);
          if (m && m.index !== undefined) c = c.slice(m.index + m[0].length);
        }
        c = c.replace(/^[（(][^（）()]*[)）]\s*/g, '');
        c = c.replace(/^@[^\s@]{1,20}\s*/g, '');
        c = c.replace(/^(【[^】]{1,20}】|#[^\s#]{1,20}\s*|\[[^\]]{1,20}\])\s*/g, '');
        return c.trim().slice(0, 40);
      }
    } catch (e) {}
    return '';
  }
  function assistantCount(chat) {
    if (!chat || !chat.history) return 0;
    var n = 0;
    for (var i = 0; i < chat.history.length; i++) {
      if (chat.history[i].role === 'assistant' && String(chat.history[i].content || '').trim()) n++;
    }
    return n;
  }
  function sendTo(chat, text) {
    try {
      App.addMsg(chat.el, text, 'user', chat.modelId);
      chat.history.push({ role: 'user', content: text });
      App.sendToModel(chat.el, chat);
    } catch (e) {
      try { Store.addLog('error', chat.id, 'thinker-arrow', '发送失败: ' + e.message); } catch (e2) {}
    }
  }
  function toast(msg, ok) {
    try { if (App._stepToast) App._stepToast(msg, !!ok); } catch (e) {}
  }

  // 提取总结师最新沉淀段落（【总结师沉淀】…），无则返回 ''
  function lastConclusion(chat) {
    var ans = lastAnswer(chat);
    if (!ans) return '';
    var idx = ans.lastIndexOf('【总结师沉淀】');
    if (idx < 0) return '';
    var tail = String(ans).slice(idx);
    var lines = tail.split('\n');
    var first = (lines[0] || '').trim();
    if (first.length > '【总结师沉淀】'.length) return first;
    var collected = [lines[0]];
    for (var li = 1; li < lines.length; li++) {
      var ln = lines[li].trim();
      if (!ln) { if (collected.length > 1) break; continue; }
      if (/^#{1,3}\s/.test(ln) && collected.length > 1) break;
      collected.push(lines[li]);
    }
    return collected.join('\n').trim();
  }

  /* ---------- 存档（数据仍本壳持有，序列化简单干净） ---------- */
  function persist() {
    try {
      var _mem = window.ZFArrow.all().filter(function (p) { return p.kind === 'summarizer'; }).map(function (p) {
        return { srcId: p.srcId, tkId: p.dstId, state: p.state, status: p.status, phase: p.phase || '', tkCount: p.tkCount || 0, rounds: p.rounds || 0, question: p.question || '' };
      });
      /* 【v7.2.3 宽限合并·charlie】内核 restore 保留的 _missAt 宽限条目不在内存实例里（对端框尚未恢复），
         persist 直接覆写会把它们洗掉 → 重启慢恢复场景箭头被永久误删；restorePairs 的 if(n)persist() 在
         部分恢复成功时也会触发此洗档。写盘前先合并回来。 */
      try {
        var _prev = JSON.parse(localStorage.getItem(KEY) || '[]');
        if (Array.isArray(_prev)) {
          var _exist = {};
          _mem.forEach(function (x) { _exist[String(x.srcId) + '|' + String(x.tkId)] = 1; });
          _prev.forEach(function (d) {
            if (d && d._missAt && !_exist[String(d.srcId) + '|' + String(d.tkId)]) _mem.push(d);
          });
        }
      } catch (eM) {}
      localStorage.setItem(KEY, JSON.stringify(_mem));
    } catch (e) {}
  }

  /* ---------- 点击状态机（业务原样保留） ---------- */
  function onArrowClick(p) {
    var src = findChat(p.srcId), tk = findChat(p.dstId);
    if (!src || !tk) { ZFArrow.remove(p); return; }
    var note = p._takeNote ? p._takeNote() : '';

    if (p.phase === 'sent') {
      var concl = lastConclusion(tk);
      var ans = lastAnswer(tk);
      if (!ans) { toast('总结师还没有沉淀结论，无法回注', false); return; }
      var msg = concl
        ? ('这是总结师对本任务的沉淀结论，请作为经验参考：可复用要点纳入后续做法、遗留事项可考虑跟进；本条仅为参考信息，不需要执行新任务，严禁 ask_user 追问：\n\n' + concl)
        : ('这是总结师对本任务的整体总结思考，请作为经验参考归档（不需要执行新任务，不要追问）：\n\n' + ans);
      p.phase = 'injected';
      p.state = 'toSrc';
      p.tkCount = assistantCount(tk);
      ZFArrow.setStatus(p, concl ? 'done' : 'applied');
      sendTo(src, msg + note);
      toast('已回注沉淀到原对话；原对话可继续任务或直接结束', true);
      return;
    }
    var userNew = lastUserMsg(src);
    var ans2 = lastAnswer(src);
    if (!userNew && !ans2) { toast('原对话还没有内容，无法传送', false); return; }
    var body = userNew ? userNew : ans2;
    p.state = 'toDst';
    p.phase = 'sent';
    p.tkCount = assistantCount(tk);
    ZFArrow.setStatus(p, 'pending');
    sendTo(tk, '请针对以下内容做任务总结与沉淀（提炼技能方法：这个问题依靠什么方法解决的、下次如何复用该方法/可复用经验/改动清单/遗留事项），最终给出【总结师沉淀】：\n\n' + body + note);
    toast('已送总结师总结（总结中）', true);
  }

  /* ---------- 回复自动检测（挂在内核 tick 的 detect 钩子） ---------- */
  function detectReply(p) {
    if (p.status !== 'pending') return;
    var tk = findChat(p.dstId);
    if (!tk) return;
    var nowCount = assistantCount(tk);
    if (nowCount <= (p.tkCount || 0)) return;
    var ans = lastAnswer(tk);
    if (!ans) return;
    p.tkCount = nowCount;
    p.rounds = (p.rounds || 0) + 1;
    if (CONCLUSION_RE.test(ans)) {
      p.phase = 'sent';
      ZFArrow.setStatus(p, 'clarified');
      toast('总结师已给出沉淀结论，点击箭头即可回注原对话', true);
    } else {
      ZFArrow.setStatus(p, 'pending');
    }
  }
  function detectSrcModified(p) {
    if (p.status !== 'applied' && p.status !== 'done') return;
    var src = findChat(p.srcId);
    if (!src) return;
    var nowCount = assistantCount(src);
    if (nowCount <= (p.srcCount || 0)) return;
    p.srcCount = nowCount;
    ZFArrow.setStatus(p, 'modified');
    toast('原对话已按策划结论修改完成', true);
  }

  /* ---------- 创建（薄壳：只传配置，渲染全在内核） ---------- */
  function create(srcChat, tkChat) {
    if (!srcChat || !tkChat || !srcChat.el || !tkChat.el) return;
    var inst = window.ZFArrow.create({
      srcId: srcChat.id, dstId: tkChat.id,
      kind: 'summarizer',
      type: 'sub', /* 派出小队箭头 → sub 小号 */
      colors: { line: AMBER, badgeText: '#1a0a2e' },
      statuses: STATUS,
      badge: '总结中',
      state: 'toDst', status: 'pending',
      noteInput: true,
      persistKey: KEY, persist: persist,
      onClick: onArrowClick,
      detect: function (p) { detectReply(p); detectSrcModified(p); },
      getTitle: function (p, st) {
        return (p.question ? '【' + p.question + '】\n' : '') + '当前状态：' + st.text + '（已总结 ' + (p.rounds || 0) + ' 轮）（点击：把总结师沉淀回注箭头指向的对话）';
      }
    });
    if (inst) {
      inst.question = firstQuestion(srcChat);
      inst.tkCount = assistantCount(tkChat);
      persist();
    }
    return inst;
  }

  /* ---------- 恢复（内核熔断：对端已删直接清档，杜绝无限循环 OOM） ---------- */
  function restorePairs(silent) {
    var n = window.ZFArrow.restore({
      key: KEY,
      rebuild: function (d) {
        var src = findChat(d.srcId), tk = findChat(d.tkId);
        if (!src || !tk) return null; /* 熔断：对端已删 → null → 内核剔档 */
        var p = create(src, tk);
        if (!p) return null;
        p.state = d.state === 'toSrc' ? 'toSrc' : 'toDst';
        p.status = STATUS[d.status] ? d.status : 'pending';
        p.phase = d.phase || '';
        p.tkCount = d.tkCount || assistantCount(tk);
        p.rounds = d.rounds || 0;
        p.question = d.question || firstQuestion(src);
        window.ZFArrow.applyStatus(p);
        return p;
      }
    });
    if (n && !silent) toast('已恢复 ' + n + ' 条总结师箭头（含状态）', true);
    if (n) persist();
    return n;
  }

  /* ---------- 事件同步（multi 总箭头收口/发散联动，原样保留） ---------- */
  document.addEventListener('zf-multi-gathered', function (ev) {
    try {
      var sid = ev.detail && ev.detail.srcId;
      window.ZFArrow.all().forEach(function (p) {
        if (p.kind !== 'summarizer' || String(p.srcId) !== String(sid)) return;
        if (p.state !== 'toDst') return;
        p.state = 'toSrc'; p.phase = 'injected';
        p.tkCount = assistantCount(findChat(p.dstId) || {});
        p.status = 'applied';
        window.ZFArrow.applyStatus(p); persist();
      });
    } catch (e) {}
  });
  document.addEventListener('zf-multi-scattered', function (ev) {
    try {
      var sid2 = ev.detail && ev.detail.srcId;
      window.ZFArrow.all().forEach(function (p) {
        if (p.kind !== 'summarizer' || String(p.srcId) !== String(sid2)) return;
        if (p.state !== 'toSrc') return;
        p.state = 'toDst'; p.phase = 'sent'; p.status = 'pending';
        window.ZFArrow.applyStatus(p); persist();
      });
    } catch (e) {}
  });

  window.ZFSummarizerArrow = {
    create: create,
    restore: restorePairs,
    getPairs: function () {
      return window.ZFArrow.all().filter(function (p) { return p.kind === 'summarizer'; })
        .map(function (p) { return { srcId: p.srcId, tkId: p.dstId, state: p.state, status: p.status }; });
    },
    recallChild: function (boxId) {
      var list = window.ZFArrow.all().filter(function (p) { return p.kind === 'summarizer'; });
      for (var i = 0; i < list.length; i++) {
        var p = list[i];
        if (String(p.dstId) === String(boxId) && p.el && p.el.isConnected && p.phase === 'sent') {
          try { onArrowClick(p); return true; } catch (e) { return false; }
        }
      }
      return false;
    }
  };

  /* ---------- 启动恢复（含 DOM 异步挂载重试，最多 600 秒，恢复满即停） ---------- */
  (function waitRestore() {
    var tries = 0;
    var timer = setInterval(function () {
      tries++;
      var raw = null;
      try { raw = localStorage.getItem(KEY); } catch (e) { raw = null; }
      var hasSaved = raw && raw !== '[]' && raw !== 'null';
      var anyBox = window.App && App.chatBoxes && App.chatBoxes.length > 0;
      if (tries > 600) { clearInterval(timer); return; }
      if (hasSaved && anyBox) {
        restorePairs(true);
        var total = 0;
        try { total = (JSON.parse(raw) || []).length; } catch (e) {}
        var done = window.ZFArrow.all().filter(function (p) { return p.kind === 'summarizer' && p.el && p.el.isConnected; }).length;
        if (!total || done >= total) clearInterval(timer);
      }
    }, 1000);
  })();
  // [summarizer-arrow] v2 薄壳已加载（内核版）
})();
;

/* ==== chatbox-multi-arrow.js ==== */
/* ============================================================
 * chatbox-multi-arrow.js — 多角色探讨 1:N 橙金总箭头（v2 薄壳·内核版）
 * 渲染/定位/rAF循环/z-index/悬停提升/恢复 全部委托 zf-arrow-core.js
 * 本壳只保留业务：回收汇总回注 / 再分发 / 自动回收开关 / 8分钟超时兜底
 * 方向：原对话 ↔ 成员质心（内核 getDst 钩子多点质心）
 * 用法：window.ZFMultiArrow.create(srcChat, memberChats, groupName) → type:'swarm'（大号粗杆）
 * ============================================================ */
(function () {
  'use strict';
  if (window.ZFMultiArrow) return;

  var GOLD = '#ffb74d';
  var GOLD_DARK = '#ff9800';
  var KEY = 'zf_multi_pairs';

  var STATUS = {
    discussing: { color: GOLD, text: '讨论中', flow: true },
    gathered:   { color: '#00e676', text: '已汇总', flow: false },
    failed:     { color: '#9e9e9e', text: '已失效', flow: false }
  };

  function findChat(id) {
    /* 【v7.6 charlie】先过 id 迁移映射：v7.5 哨兵重建协作窗换新 id 后，箭头存档旧 id 自动换算 */
    try { if (window.ZFArrow && ZFArrow.resolveId) id = ZFArrow.resolveId(id); } catch (e) {}
    var boxes = (window.App && App.chatBoxes) || [];
    for (var i = 0; i < boxes.length; i++) {
      var c = boxes[i];
      if (c && String(c.id) === String(id) && c.el && c.el.isConnected) return c;
    }
    return null;
  }
  function toast(msg, ok) {
    try { if (App._stepToast) App._stepToast(msg, !!ok); } catch (e) {}
  }
  function messagesOf(chat) {
    try { if (Array.isArray(chat.messages) && chat.messages.length) return chat.messages; } catch (e) {}
    try { if (Array.isArray(chat.history)) return chat.history; } catch (e) {}
    return [];
  }
  function assistantCount(chat) {
    var n = 0;
    try {
      var ms = messagesOf(chat);
      for (var i = 0; i < ms.length; i++) if (ms[i].role === 'assistant') n++;
    } catch (e) {}
    return n;
  }
  function lastAnswer(chat) {
    /* 跳过 ⏱__TASKMETA__ 元数据消息，防 meta 行被当结论回注 */
    var META = '\u23F1__TASKMETA__';
    try {
      var ms = messagesOf(chat);
      for (var i = ms.length - 1; i >= 0; i--) {
        if (ms[i].role !== 'assistant') continue;
        var c = String(ms[i].content || '').trim();
        if (!c) continue;
        if (c.indexOf(META) === 0) continue;
        return c;
      }
    } catch (e) {}
    return '';
  }
  function sendTo(chat, text) {
    try {
      var app = (typeof App !== 'undefined') ? App : null;
      if (app && typeof app.addMsg === 'function' && typeof app.sendToModel === 'function' && chat) {
        app.addMsg(chat.el, text, 'user', chat.modelId);
        chat.history.push({ role: 'user', content: text, _multiRound: true });
        app.sendToModel(chat.el, chat);
      } else if (chat && typeof chat.send === 'function') {
        chat.send(text);
      }
    } catch (e) {}
  }
  function centerOf(chat) {
    var r = chat.el.getBoundingClientRect();
    return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
  }
  function membersOf(p) {
    return (p.memberIds || []).map(findChat).filter(function (c) { return c && c.el; });
  }
  /* 内核 getDst 钩子：终点 = 全体成员中心质心 */
  function centroidOf(p) {
    var members = membersOf(p);
    if (!members.length) return null;
    var ax = 0, ay = 0;
    members.forEach(function (m) { var c = centerOf(m); ax += c.x; ay += c.y; });
    return { x: ax / members.length, y: ay / members.length };
  }

  /* ---------- 持久化 ---------- */
  function persist() {
    try {
      var _mem = window.ZFArrow.all().filter(function (p) { return p.kind === 'multi'; }).map(function (p) {
        return { srcId: p.srcId, memberIds: p.memberIds, groupName: p.groupName, state: p.state, status: p.status, rounds: p.rounds || 0, auto: !!p.auto, _sentAt: p._sentAt || 0, _autoTicket: p._autoTicket || 0 };
      });
      /* 【v7.2.3 宽限合并·charlie】restore 保留的 _missAt 宽限条目不在内存实例里（对端框尚未恢复），
         persist 直接覆写会把它们洗掉 → 重启慢恢复场景箭头被永久误删。写盘前先合并回来。 */
      try {
        var _prev = JSON.parse(localStorage.getItem(KEY) || '[]');
        if (Array.isArray(_prev)) {
          var _exist = {};
          _mem.forEach(function (x) { _exist[String(x.srcId) + '|' + (x.memberIds || []).join(',')] = 1; });
          _prev.forEach(function (d) {
            if (d && d._missAt && !_exist[String(d.srcId) + '|' + (d.memberIds || []).join(',')]) _mem.push(d);
          });
        }
      } catch (eM) {}
      localStorage.setItem(KEY, JSON.stringify(_mem));
    } catch (e) {}
  }

  /* ---------- 补充说明（读取后清空） ---------- */
  function takeNote(pair) {
    try {
      var input = pair.el && pair.el.querySelector('.zfa-note input');
      if (!input) return '';
      var t = (input.value || '').trim().slice(0, 2000);
      input.value = '';
      pair.note = '';
      if (!t) return '';
      return '\n\n【补充说明】\n' + t;
    } catch (e) { return ''; }
  }

  /* ---------- 点击：回收汇总 / 再分发（业务原样保留） ---------- */
  function onArrowClick(pair) {
    try { clearTimeout(pair._autoTimer); } catch (e) {}
    pair._autoTimer = null; pair._timeoutAt = null;
    var src = findChat(pair.srcId);
    if (!src) { ZFArrow.remove(pair); return; }
    var members = membersOf(pair);
    if (!members.length) { toast('角色对话已全部关闭，箭头失效', false); pair.status = 'failed'; ZFArrow.applyStatus(pair); return; }

    if (pair.phase === 'sent') {
      var noteBack = takeNote(pair);
      var lines = [];
      members.forEach(function (m) {
        var ans = lastAnswer(m);
        var name = (m.el && m.el._multiRoleName) || (m.id || '角色');
        if (ans) lines.push('▶ ' + name + '：\n' + ans.trim());
      });
      if (!lines.length) { toast('角色们还没有回复，无法汇总', false); return; }
      var msg = '这是「' + pair.groupName + '」分组给您的多角色观点汇总（第' + (pair.rounds + 1) + '轮），请参考以上多方观点继续推进任务，不要重复向用户追问已确认信息：\n\n' + lines.join('\n\n') + noteBack;
      sendTo(src, msg);
      pair.rounds++;
      pair.phase = 'injected';
      pair.state = 'toSrc';
      pair.status = 'gathered';
      ZFArrow.applyStatus(pair); persist();
      try { document.dispatchEvent(new CustomEvent('zf-multi-gathered', { detail: { srcId: pair.srcId } })); } catch (eE) {}
      toast('已汇总 ' + lines.length + ' 个角色观点回注原对话', true);
    } else {
      var srcAns = lastAnswer(src);
      if (!srcAns) { toast('原对话还没有新内容可分发', false); return; }
      var noteFwd = takeNote(pair);
      members.forEach(function (m) {
        sendTo(m, '【原对话最新进展 · 第' + (pair.rounds + 1) + '轮】\n' + srcAns.slice(0, 6000) + '\n\n请以你的角色视角，针对上述进展继续输出你的看法（以【XX观点】开头，简洁有锐度）。' + noteFwd);
        pair.memberCounts[m.id] = assistantCount(m);
      });
      pair.phase = 'sent';
      pair.state = 'toGroup';
      pair.status = 'discussing';
      pair._sentAt = Date.now();
      pair._ready = false;
      if (pair.auto) pair._timeoutAt = Date.now() + 8 * 60 * 1000;
      ZFArrow.applyStatus(pair); persist();
      try { document.dispatchEvent(new CustomEvent('zf-multi-scattered', { detail: { srcId: pair.srcId } })); } catch (eE) {}
      toast('已把原对话进展分发给 ' + members.length + ' 个角色', true);
    }
  }

  /* ---------- 内核 detect 钩子：就绪检测 + 超时兜底（业务原样保留） ---------- */
  function detectMulti(p) {
    if (p.status !== 'discussing' || p.phase !== 'sent') return;
    var members = membersOf(p);
    var all = true;
    members.forEach(function (m) {
      if (assistantCount(m) <= (p.memberCounts[m.id] || 0)) all = false;
    });
    if (all && p._sentAt && (Date.now() - p._sentAt) > 3000) {
      p._ready = true;
      /* 2026-11-01 按用户要求：彻底移除自动返回，只保留手动点箭头回收 */
      var bt = p.svg && p.svg.querySelector('.zfa-badge-text');
      if (bt) bt.textContent = '已就绪·点回收';
    }
    if (p.auto && p._timeoutAt && Date.now() > p._timeoutAt) {
      p._timeoutAt = null;
      try { clearTimeout(p._autoTimer); } catch (e) {}
      p._autoTimer = null;
      var done = members.filter(function (m) { return assistantCount(m) > (p.memberCounts[m.id] || 0); }).length;
      if (done < members.length) toast('⏱ 自动回收超时：' + done + '/' + members.length + ' 个角色已回复，回收已完成部分', false);
      onArrowClick(p);
    }
  }
  /* 徽标文案钩子：就绪态显示「已就绪·点回收」 */
  function labelOf(p, st) {
    if (p.status === 'discussing' && p._ready) return '已就绪·点回收' + (p.rounds > 0 ? ' · 第' + p.rounds + '轮' : '');
    return st.text + (p.rounds > 0 ? ' · 第' + p.rounds + '轮' : '');
  }
  function getTitleOf(p, st) {
    return '【' + (p.groupName || '多角色') + '】' + st.text + '（第' + (p.rounds || 0) + '轮）（点击：' + (p.phase === 'sent' ? '回收汇总回注原对话' : '再分发给角色组') + '）';
  }

  /* ---------- 创建 1:N 箭头（薄壳） ---------- */
  function create(srcChat, memberChats, groupName, saved) {
    if (!srcChat || !srcChat.el || !memberChats || !memberChats.length) return null;
    /* 去重 */
    var exist = window.ZFArrow.all().filter(function (p) { return p.kind === 'multi'; });
    for (var i = 0; i < exist.length; i++) {
      if (String(exist[i].srcId) === String(srcChat.id) && exist[i].groupName === groupName && exist[i].el && exist[i].el.isConnected) return exist[i];
    }
    var inst = window.ZFArrow.create({
      srcId: srcChat.id,
      dstId: memberChats[0].id, /* 内核熔断检测用；真实终点走 getDst 质心 */
      kind: 'multi',
      type: 'swarm',
      colors: { line: GOLD, headStroke: '#ffe0b2', badgeText: '#ffffff' },
      statuses: STATUS,
      badge: '讨论中',
      state: (saved && saved.state === 'toSrc') ? 'toSrc' : 'toDst',
      status: (saved && saved.status) || 'discussing',
      phase: (saved && saved.state === 'toSrc') ? 'injected' : 'sent',
      noteInput: true,
      persistKey: KEY, persist: persist,
      onClick: onArrowClick,
      detect: detectMulti,
      getDst: centroidOf,
      getStatus: labelOf,
      getTitle: getTitleOf
    });
    if (!inst) return null;
    inst.memberIds = memberChats.map(function (c) { return c.id; });
    inst.groupName = groupName || '多角色';
    inst.rounds = (saved && saved.rounds) || 0;
    inst.auto = !!(saved && saved.auto);
    inst._autoTicket = (saved && saved._autoTicket) || 0;
    inst._sentAt = (saved && saved._sentAt) || Date.now();
    inst.memberCounts = {};
    memberChats.forEach(function (c) { inst.memberCounts[c.id] = assistantCount(c); });
    try {
      var _t0 = window._zfAutoGatherNext || 0;
      if (_t0 && (Date.now() - _t0) < 60000 && !inst._autoTicket) inst._autoTicket = _t0;
    } catch (e) {}
    if (inst.auto && inst.phase === 'sent') {
      var sentBase = (saved && saved._sentAt) || inst._sentAt;
      inst._timeoutAt = sentBase + 8 * 60 * 1000;
      if (inst._timeoutAt - Date.now() < 0) inst._timeoutAt = Date.now() + 30 * 1000;
    }
    ZFArrow.applyStatus(inst);
    persist();
    return inst;
  }

  /* ---------- 恢复（内核同款熔断+宽限期：落空不即剔，30 分钟内保档防重启慢恢复误删） ---------- */
  function restorePairs(silent) {
    try {
      var arr = JSON.parse(localStorage.getItem(KEY) || '[]');
      if (!Array.isArray(arr)) return;
      var kept = [], restored = 0;
      var _now = Date.now();
      var GRACE_MS = 7 * 24 * 60 * 60 * 1000; /* 【v7.6 charlie】30min→7天，与内核对齐：跨关机 _missAt 残留不再真死 */
      arr.forEach(function (s) {
        var src = findChat(s.srcId);
        var members = (s.memberIds || []).map(findChat).filter(function (c) { return c && c.el; });
        if (!src || !members.length) {
          /* v7.2.2 宽限期：对端框还没恢复（重启后异步慢）不即剔，记录首落时间戳保 30 分钟 */
          if (!s || typeof s !== 'object') return;
          if (!s._missAt) s._missAt = _now;
          if (_now - s._missAt < GRACE_MS) { kept.push(s); return; }
          return; /* 宽限期已过仍未复活：真死剔除 */
        }
        var p = create(src, members, s.groupName || '多角色', s);
        if (p) { restored++; if (s && typeof s === 'object') delete s._missAt; kept.push(s); }
        else if (s && typeof s === 'object') {
          if (!s._missAt) s._missAt = _now;
          if (_now - s._missAt < GRACE_MS) kept.push(s);
        }
      });
      try { localStorage.setItem(KEY, JSON.stringify(kept)); } catch (e) {}
      if (restored && !silent) toast('已恢复 ' + restored + ' 条多角色总箭头', true);
    } catch (e) {}
  }

  /* ---------- 启动恢复（600 秒重试，恢复满即停） ---------- */
  (function waitRestore() {
    var tries = 0;
    var timer = setInterval(function () {
      tries++;
      var raw = null;
      try { raw = localStorage.getItem(KEY); } catch (e) { raw = null; }
      var hasSaved = raw && raw !== '[]' && raw !== 'null';
      var anyBox = window.App && App.chatBoxes && App.chatBoxes.length > 0;
      if (tries > 600) { clearInterval(timer); return; }
      if (hasSaved && anyBox) {
        restorePairs(true);
        var _total = 0, _done = 0;
        try { _total = (JSON.parse(raw) || []).length; } catch (e) { _total = 0; }
        try { _done = window.ZFArrow.all().filter(function (p) { return p.kind === 'multi' && p.el && p.el.isConnected; }).length; } catch (e) {}
        if (_total && _done >= _total) clearInterval(timer);
        if (_total === 0) clearInterval(timer);
      }
    }, 1000);
  })();

  window.ZFMultiArrow = {
    create: create,
    restore: restorePairs,
    get pairs() { return window.ZFArrow.all().filter(function (p) { return p.kind === 'multi'; }); }
  };
  // [multi-arrow] v2 薄壳已加载（内核版）
})();
;

/* ==== chatbox-group-follow.js ==== */
/* =====================================================================
 * chatbox-group-follow.js  v2.0
 * 【多角色窗口跟随移动】+【按角色规模记忆最佳阵型】
 *
 * 设计（策划收口结论）：
 *  - 数据源：复用 window.ZFMultiArrow.pairs（srcId + memberIds），不另造关系
 *  - 策略：拖父窗 → 整棵子树（子窗及其派生窗）跟随平移；拖子窗 → 只动自己
 *  - 阵型：按角色签名（如"多角色x3"）存相对父窗偏移槽位，localStorage 持久化
 *  - 拖拽检测：document 级 pointerdown/move（冒泡阶段，不改各模块拖拽代码），
 *    平时父子脱钩；仅拖拽实时跟随或整理面板 panelMoved 时子树跟随一次（v2.0 停用后台轮询）
 * ===================================================================== */
(function () {
  'use strict';
  if (window.ZFGroupFollow) return;

  var KEY = 'zf_formation_presets_v1';

  /* ---------- 工具 ---------- */
  function findChat(id) {
    try {
      var boxes = (window.App && window.App.chatBoxes) || [];
      for (var i = 0; i < boxes.length; i++) if (boxes[i] && boxes[i].id === id) return boxes[i];
    } catch (e) {}
    return null;
  }
  function posOf(chat) {
    if (!chat || !chat.el) return null;
    var l = parseFloat(chat.el.style.left), t = parseFloat(chat.el.style.top);
    if (isNaN(l) || isNaN(t)) return null;
    return { x: l, y: t };
  }
  function setPos(chat, x, y) {
    if (!chat || !chat.el) return;
    chat.el.style.left = Math.round(x) + 'px';
    chat.el.style.top = Math.round(y) + 'px';
    /* 【双倍跳转修复 v7】同步内存态，保证落库/刷新模块读到新坐标 */
    try { chat.x = Math.round(x); chat.y = Math.round(y); } catch (e) {}
  }

  /* ---------- 聚合边表 v1.1：兼容四类关系数据源，归一为 {parent, child} ----------
   * 1) ZFMultiArrow.pairs (srcId + memberIds, 需 p.el 存活)
   * 2) ZFVerifyArrow / ZFThinkerArrow / ZFSummarizerArrow 的 getPairs() (srcId↔qcId/tkId)
   * 3) ZFConvergeArrow.pairs (srcId 字段) —— 保险兜底
   * 4) ZFSwarm 注册表（converge 汇总窗：el._qcSrcId/_thinkerSrcId → 父）
   *    方向统一：父(原对话/派单窗) → 子(审核/策划/汇总/总结窗)          */
  function collectEdges() {
    var edges = [];
    function add(pid, cid) {
      if (!pid || !cid || pid === cid) return;
      edges.push({ parent: String(pid), child: String(cid) });
    }
    /* 多角色 */
    try {
      var mp = (window.ZFMultiArrow && window.ZFMultiArrow.pairs) || [];
      mp.forEach(function (p) {
        if (!p.el || !p.el.isConnected) return;
        (p.memberIds || []).forEach(function (mid) { add(p.srcId, mid); });
      });
    } catch (e) {}
    /* verify / thinker / summarizer */
    [[window.ZFVerifyArrow, 'qcId'], [window.ZFThinkerArrow, 'tkId'], [window.ZFSummarizerArrow, 'tkId']].forEach(function (m) {
      try {
        if (!m[0] || !m[0].getPairs) return;
        m[0].getPairs().forEach(function (p) { add(p.srcId, p[m[1]]); });
      } catch (e) {}
    });
    /* race（施工队）：ZFRaceArrow 连线（源对话 → 施工队窗）也纳入父子跟随 */
    try {
      if (window.ZFRaceArrow && window.ZFRaceArrow.getPairs) {
        window.ZFRaceArrow.getPairs().forEach(function (p) {
          if (p && !p.dead && p.srcId && p.raceId) add(p.srcId, p.raceId);
        });
      }
    } catch (e) {}
    /* converge：pairs 有 srcId 字段则直接用；否则从 ZFSwarm 注册表归一 */
    try {
      var cp = (window.ZFConvergeArrow && window.ZFConvergeArrow.pairs) || [];
      var seenSrc = {};
      cp.forEach(function (p) { if (p && p.srcId != null) { seenSrc[String(p.srcId)] = true; add(p.srcId, p.tkId || p.qcId); } });
      if (window.ZFSwarm && window.ZFSwarm.membersOf) {
        Object.keys(seenSrc).forEach(function (sid) {
          window.ZFSwarm.membersOf(sid).forEach(function (mid) { add(sid, typeof mid === 'object' ? (mid && mid.id) : mid); });
        });
      }
    } catch (e) {}
    /* ZFSwarm 兜底：有汇总窗但 converge pairs 未覆盖的父窗（从窗口 el 标记反查） */
    try {
      if (window.ZFSwarm && window.ZFSwarm.membersOf) {
        var boxes = (window.App && window.App.chatBoxes) || [];
        boxes.forEach(function (b) {
          if (!b || !b.el || !b.el.isConnected || !b.id) return;
          var sid = b.el._qcSrcId || b.el._thinkerSrcId;
          if (sid) add(sid, b.id);
        });
      }
    } catch (e) {}
    return edges;
  }

  /* ---------- 收集以 rootId 为根的整棵子树（聚合边表 BFS，防成环） ---------- */
  function collectSubtree(rootId) {
    var set = {}, chain = [String(rootId)], out = [];
    set[String(rootId)] = true;
    var edges = collectEdges();
    var guard = 0;
    while (chain.length && guard++ < 50) {
      var pid = chain.shift();
      for (var i = 0; i < edges.length; i++) {
        var e = edges[i];
        if (e.parent !== pid) continue;
        var mid = e.child;
        if (set[mid]) continue;
        set[mid] = true;
        var c = findChat(mid);
        if (c && c.el && c.el.isConnected) { out.push(c); chain.push(mid); }
      }
    }
    return out; // 不含 root 本身
  }

  /* ---------- 拖拽来源判定 ---------- */
  function boxFromEvent(e) {
    var el = e.target && e.target.closest ? e.target.closest('.chatbox') : null;
    if (!el) return null;
    var boxes = (window.App && window.App.chatBoxes) || [];
    for (var i = 0; i < boxes.length; i++) {
      var c = boxes[i];
      if (c && c.el === el) return c;
    }
    return null;
  }

  /* ---------- 阵型签名：按成员数（多角色组签名 = 组名+数量） ---------- */
  function signature(pair) {
    return (pair.groupName || '多角色') + '×' + (pair.memberIds || []).length;
  }
  function loadPresets() {
    try { return JSON.parse(localStorage.getItem(KEY) || '{}'); } catch (e) { return {}; }
  }
  function savePresets(o) {
    try { localStorage.setItem(KEY, JSON.stringify(o)); } catch (e) {}
  }

  /* 记录阵型：各成员相对父窗偏移（按 memberIds 顺序即槽位序） */
  function recordFormation(pair) {
    var src = findChat(pair.srcId);
    if (!src || !src.el) return;
    var sp = posOf(src); if (!sp) return;
    var slots = [];
    var ok = 0;
    (pair.memberIds || []).forEach(function (mid) {
      var c = findChat(mid);
      var cp = posOf(c);
      if (cp) { slots.push({ dx: Math.round(cp.x - sp.x), dy: Math.round(cp.y - sp.y) }); ok++; }
      else slots.push(null);
    });
    if (!ok) return;
    var presets = loadPresets();
    presets[signature(pair)] = slots;
    savePresets(presets);
  }

  /* 应用阵型：命中按槽位摆，溢出沿最后有效槽位向量线性外推；未命中返回 false */
  function applyFormation(pair) {
    var src = findChat(pair.srcId);
    if (!src || !src.el) return false;
    var sp = posOf(src); if (!sp) return false;
    var presets = loadPresets();
    var slots = presets[signature(pair)];
    if (!slots || !slots.length) return false;
    var last = null;
    (pair.memberIds || []).forEach(function (mid, idx) {
      var c = findChat(mid);
      if (!c || !c.el) return;
      var s = idx < slots.length ? slots[idx] : null;
      if (!s && last) s = { dx: last.dx + 72, dy: last.dy + 44 }; /* 线性外推 */
      if (!s) s = { dx: 60, dy: 200 }; /* 兜底 */
      last = s;
      /* 越界回拉：不出画布 */
      var nx = sp.x + s.dx, ny = sp.y + s.dy;
      var ca = document.getElementById('canvasContent');
      var maxX = (ca ? ca.clientWidth : window.innerWidth) - 160;
      var maxY = (ca ? ca.clientHeight : window.innerHeight) - 120;
      nx = Math.min(Math.max(0, nx), Math.max(0, maxX));
      ny = Math.min(Math.max(0, ny), Math.max(0, maxY));
      setPos(c, nx, ny);
    });
    return true;
  }

  /* ---------- 核心：拖动 root → 子树整体平移 ---------- */
  var following = null; // { rootChat, startRootPos, subs: [{chat, dx, dy}] }

  function beginFollow(rootChat) {
    /* 【专注模式守卫】专注模式下被 host 的父窗 inline 坐标是舞台基准(0,0)，不是画布坐标；
       此时 beginFollow 拍的子树相对快照全是脏值，pointermove 一旦触发 moveFollow 会把
       画布上的子窗整树平移到错误位置——退出专注后父窗按快照还原、子窗留在错位处
       （父子对话偏离的直接来源之一）。专注期间一律禁用拖拽跟随。 */
    if (document.body.classList.contains('zf-focus')) return;
    var subs = collectSubtree(rootChat.id);
    if (!subs.length) return;
    var rp = posOf(rootChat); if (!rp) return;
    following = {
      rootChat: rootChat,
      startPos: rp,
      subs: subs.map(function (c) {
        var p = posOf(c);
        return p ? { chat: c, dx: p.x - rp.x, dy: p.y - rp.y } : null;
      }).filter(Boolean)
    };
  }

  function moveFollow() {
    if (!following) return;
    var np = posOf(following.rootChat);
    if (!np) return;
    var dx = np.x - following.startPos.x, dy = np.y - following.startPos.y;
    if (!dx && !dy) return;
    following.subs.forEach(function (s) {
      setPos(s.chat, np.x + s.dx, np.y + s.dy);
    });
  }

  function endFollow() {
    if (!following) return;
    /* 防抖 250ms 后记录该组阵型（微调即保存，多角色组专属） */
    var root = following.rootChat;
    var pairs = (window.ZFMultiArrow && window.ZFMultiArrow.pairs) || [];
    var owned = pairs.filter(function (p) { return p.srcId === root.id && p.el && p.el.isConnected; });
    setTimeout(function () {
      owned.forEach(recordFormation);
    }, 250);
    /* 关键：拖拽结束立即刷新 lastSeen 基准快照，
       防止兜底轮询把本轮 dx/dy 再平移一次（二次位移）。
       子窗也可能是更深层链的父（孙窗链），本轮跟随已把它们整体平移过，
       必须清掉其 lastSeen 基准，否则 snapshotAll 会按同一 dx/dy 对后代再移一次 */
    try {
      var subs = (following.subs || []);
      lastSeen[root.id] = null;
      subs.forEach(function (s) { lastSeen[s.chat.id] = null; });
      following = null; /* 先退出拖拽态，让下方 snapshotAll 不被自家门禁挡掉 */
      snapshotAll();
    } catch (e) { following = null; }
  }

  /* ---------- 事件接线（冒泡阶段，兼容各模块自管拖拽） ---------- */
  document.addEventListener('pointerdown', function (e) {
    if (e.button !== 0) return;
    var box = boxFromEvent(e);
    if (!box) return;
    var t = e.target;
    /* 只响应标题栏区发起的拖动（与主拖拽行为一致，排除输入区/按钮） */
    if (t.closest && (t.closest('textarea') || t.closest('input') || t.closest('button'))) return;
    beginFollow(box);
  }, true); /* 捕获阶段记录起始快照（在模块重排 zIndex 前拿准目标） */

  /* 【滞后修复】原：pointermove 捕获阶段同步 moveFollow() → 本监听先于拖拽模块执行，
     读到的主窗位置是上一帧旧值，子窗/箭头整体慢一帧（快速拖动时肉眼可见滞后）。
     现：rAF 合帧——rAF 回调在本帧所有 pointermove 处理器（含拖拽模块写回主窗新位置）
     之后执行，读到的是最新位置；且高频 move 每帧最多计算一次，拖动更流畅省载 */
  var _followRaf = 0;
  function scheduleFollow() {
    if (_followRaf) return;
    _followRaf = 1;
    requestAnimationFrame(function () { _followRaf = 0; moveFollow(); });
  }
  document.addEventListener('pointermove', scheduleFollow, true);
  document.addEventListener('pointerup', endFollow, true);
  document.addEventListener('pointercancel', endFollow, true);

  /* ---------- 兜底轮询【v2.0 已停用】（应用户裁决） ----------
   * 原逻辑：后台每 2s 扫描父窗位置，发现变化就让子树跟着平移（400ms 高频窗口）。
   * 问题：现场画布里父窗位置被系统微调（落库/恢复时序、布局抖动）时，
   *       轮询跟随与实时跟随叠加 → 子对话被"双倍移动"。
   * 新策略：平时父子完全脱钩，各停各的位置；只有拖拽（pointer 实时跟随）
   *       或整理面板明确调用 panelMoved 时子树才跟随一次，松手即脱钩。
   * lastSeen 保留仅作 panelMoved 基准刷新用，不再驱动任何自动平移。 */
  var lastSeen = {}, lastMoveTs = 0;
  function snapshotAll() {
    /* 【2倍移动修复】拖拽进行中直接跳过：实时跟随(moveFollow)已按绝对位置摆好子窗，
       此时轮询再按 lastSeen 增量叠加会让子窗瞬移约 2 倍距离（松手后 endFollow 会重建基准） */
    if (following) return;
    /* 【平移门禁】主画布平移进行中跳过：平移只改 canvasContent transform、不改窗口
       left/top，但平移引起的 layout/reflow 可能让本轮快照读到写回中间态 → 按残差
       二次平移（父子双倍跳）。松手后 pointerup 会重建基准，无需此处补偿 */
    try {
      var _cc = document.getElementById('canvasContent');
      if (_cc && _cc.classList.contains('dragging')) return;
    } catch (e) {}
    /* 聚合边表 v1.1：盯所有关系里的父窗（多角色/审核/策划/汇总/总结） */
    var parentIds = {};
    collectEdges().forEach(function (e) { parentIds[e.parent] = true; });
    Object.keys(parentIds).forEach(function (sid) {
      var src = findChat(sid);
      var sp = posOf(src);
      if (!sp) return;
      var prev = lastSeen[sid];
      if (prev && (prev.x !== sp.x || prev.y !== sp.y)) {
        /* 父窗被外部移动（非 pointer 拖拽）→ 子树跟随 */
        var dx = sp.x - prev.x, dy = sp.y - prev.y;
        collectSubtree(sid).forEach(function (c) {
          var cp = posOf(c);
          if (cp) setPos(c, cp.x + dx, cp.y + dy);
        });
        lastMoveTs = Date.now();
      }
      lastSeen[sid] = sp;
    });
  }
  /* ---------- 对外 API ---------- */
  window.ZFGroupFollow = {
    collectSubtree: collectSubtree,
    /* 【暴露边表】供 fit-viewport 等模块识别子对话（避免窗口变化时子窗被独立校准脱钩） */
    collectEdges: collectEdges,
    applyFormation: function (srcId) {
      var pairs = (window.ZFMultiArrow && window.ZFMultiArrow.pairs) || [];
      for (var i = 0; i < pairs.length; i++) {
        if (pairs[i].srcId === srcId) return applyFormation(pairs[i]);
      }
      return false;
    },
    getPresets: function () { return loadPresets(); },
    deletePreset: function (sig) { var p = loadPresets(); delete p[sig]; savePresets(p); },
    recordFormation: recordFormation,
    /* 供整理面板拖卡片后调用：父卡片位移 → 真实窗口子树跟随 */
    panelMoved: function (srcId, dx, dy) {
      collectSubtree(srcId).forEach(function (c) {
        var cp = posOf(c);
        if (cp) setPos(c, cp.x + dx, cp.y + dy);
      });
      /* 刷新整棵子树的 lastSeen 基准：子窗也可能是 pair 的父（孙窗链），
         否则兜底轮询会按同一 dx/dy 对后代再平移一次 */
      /* 【双倍跳转修复 v7】setPos 已同步 chat.x/y，落库/刷新模块读到新坐标 */
      collectSubtree(srcId).forEach(function (c) { lastSeen[c.id] = null; });
      lastSeen[srcId] = null;
    },
    /* 【中键拖拽实时跟随】外部（小地图中键拖拽）每帧调用：按绝对位置实时摆好子树，
       替代 2s/400ms 漂移轮询兜底，子窗不再滞后约 0.5s */
    liveFollow: function (rootChat) {
      if (!rootChat || !rootChat.id) return;
      if (!following || following.rootChat !== rootChat) beginFollow(rootChat);
      moveFollow();
    },
    /* 【中键拖拽结束】外部松手时调用：复用 endFollow 刷新 lastSeen 基准，防止轮询二次位移 */
    endLiveFollow: function () {
      endFollow();
    },
    _test: { signature: signature, applyFormation: applyFormation }
  };
})();
;

/* ==== chatbox-dispatch-ledger.js ==== */
/* chatbox-dispatch-ledger.js  v1
 * 【派发登记账本】派出团队（专家团/审核/校验等）时在服务器持久化登记：
 *   - register(srcId, memberIds)：派发时登记「派出 N 份」
 *   - canGather(srcId)：已回收(returned) + 用户已关闭核销(closed) ≥ 派出数 才允许收口汇总
 *   - autoCloseMissing(srcId, findChat)：用户已关闭的成员窗口 → 核销一份（closed）
 *   - finish(srcId)：收口完成后清空该源对话的登记
 * 持久化：localStorage 秒读 + UserSettings（private/用户设置/user_settings.json，重启/换机不丢）
 * 目的：修复「派 6 份只收回 1 份就提前汇总」——不齐就一直等，用户关一个核销一个。
 */
(function () {
  'use strict';
  var LS_KEY = 'zf_dispatch_ledger';
  var US_KEY = 'zf_dispatch_ledger';
  var _cache = null;
  var _saveTimer = null;

  function _load() {
    if (_cache) return _cache;
    try { _cache = JSON.parse(localStorage.getItem(LS_KEY) || '{}'); } catch (e) { _cache = {}; }
    if (!_cache || typeof _cache !== 'object') _cache = {};
    return _cache;
  }

  function _saveNow() {
    try { localStorage.setItem(LS_KEY, JSON.stringify(_cache || {})); } catch (e) {}
    try {
      if (window.UserSettings && typeof window.UserSettings.set === 'function') {
        window.UserSettings.set(US_KEY, JSON.stringify(_cache || {}));
      }
    } catch (e) {}
  }

  function _save() {
    if (_saveTimer) return;
    _saveTimer = setTimeout(function () { _saveTimer = null; _saveNow(); }, 300); /* 防抖：错峰派出时只落一次盘 */
  }

  function register(srcId, memberIds) {
    try {
      var c = _load(); var key = String(srcId);
      var ids = (memberIds || []).map(String);
      var old = c[key];
      if (old) {
        /* 【2026-11-14 修复·再派出秒回收】合并前必须清掉上一轮残账 returnedIds/closed/missingSince，
           并刷新 createdAt（重置最短守护期）。否则再派出瞬间旧账即满足 canGather → 一秒内自动回收+弹卡 */
        old.returnedIds = {}; old.closed = {}; old.missingSince = {}; old.createdAt = Date.now();
        /* 【v2 修复·4派2收】错峰开窗时收口箭头可能先于全部成员建起（memberIds 只含已开出的窗），
           后续 register 一律合并：expected 取 max、memberIds 取并集，绝不缩小已登记规模 */
        var seen = {}; var union = [];
        (old.memberIds || []).concat(ids).forEach(function (id) { if (!seen[id]) { seen[id] = 1; union.push(id); } });
        old.memberIds = union;
        old.expected = Math.max(old.expected || 0, union.length);
        /* 【v6 修复·误核销】新窗并入时记 seen，防 autoCloseMissing 对「尚未开出」的窗误核销 */
        old.seen = old.seen || {};
        ids.forEach(function (id) { if (!old.seen[id]) old.seen[id] = 1; });
        _saveNow(); /* 【v6】关键路径立即持久化 */
        return true;
      }
      c[key] = { expected: ids.length, memberIds: ids, returnedIds: {}, closed: {}, seen: {}, createdAt:Date.now()
      };
      _save();
      return true;
    } catch (e) { return false; }
  }

  /* 【v6 修复·跨派次污染】重置式登记：同源再次派发即开新账，清掉上一轮残账 returnedIds/closed，
     防止上一轮未走完收口的残账让本轮 canGather 开局即放行 */
  function registerExpected(srcId, n) {
    try {
      var c = _load(); var key = String(srcId);
      c[key] = { expected: Number(n) || 0, memberIds: [], returnedIds: {}, closed: {}, seen: {}, createdAt: Date.now() };
      _saveNow(); /* 【v6】关键路径立即持久化，消 300ms 防抖窗口 */
      return true;
    } catch (e) { return false; }
  }

  /* 【v9 对账收敛·防幻影死锁】registerExpected(n=5) 先登记 5 份，但实际只有 3 个窗成功 register
     （窗口开出失败/被拦截）→ expected=5 永远凑不齐 → canGather 恒 false → 自动回收不触发、
     手动点击也报「收齐前不汇总，点箭头无效」永久死锁（2026-10-30 实账本实锤：cb645 expected=5
     在册仅3）。收敛规则：派出满 RECONCILE_MS 后，若在册成员数 < expected，说明差额部分永远不会
     开窗，把 expected 收缩到实际在册数。防抖：只收缩一次（记 reconciled）。 */
  var RECONCILE_MS = 60000;
  function _reconcile(srcId, rec) {
    try {
      if (!rec || rec.reconciled) return;
      if (!rec.createdAt || (Date.now() - rec.createdAt) < RECONCILE_MS) return;
      var n = (rec.memberIds || []).length;
      if (n < (rec.expected || 0)) {
        /* n=0（全员未开出，如孤儿账）→ 账目无意义，直接清掉放行；n>0 → 收缩到实际数 */
        if (n === 0) { var _c = _load(); delete _c[String(srcId)]; }
        else rec.expected = n;
        rec.reconciled = true;
        _saveNow();
      } else {
        rec.reconciled = true; /* 无差额也只判一次，防每帧空转 */
        _saveNow();
      }
    } catch (e) {}
  }

  /* 【v2 新增】尚待开窗的成员数 = expected - 已核销 - 已实际开窗的在册成员；无登记返回 -1（放行） */
  function outstanding(srcId, findChat) {
    try {
      var rec = _load()[String(srcId)];
      if (!rec) return -1;
      _reconcile(srcId, rec);
      var closed = rec.closed || {};
      var closedN = 0; for (var k in closed) if (closed[k]) closedN++;
      var openN = 0;
      (rec.memberIds || []).forEach(function (id) {
        if (closed[id]) return;
        try { var ch = findChat ? findChat(id) : null; if (ch && ch.el) openN++; } catch (e) {}
      });
      return Math.max((rec.expected || 0) - closedN - openN, 0);
    } catch (e) { return -1; }
  }

  /* 【v2 接线】某成员确已回复完成 → 记入 returnedIds（幂等），canGather 按 returned∪closed 计数 */
  function markReturned(srcId, chatId) {
    try {
      var c = _load(); var rec = c[String(srcId)];
      if (!rec) return false;
      rec.returnedIds = rec.returnedIds || {};
      rec.returnedIds[String(chatId)] = 1;
      _save();
      return true;
    } catch (e) { return false; }
  }

  /* 用户关闭成员窗口 → 核销一份：closed[id]=1（幂等） */
  function markClosed(srcId, chatId) {
    try {
      var c = _load(); var rec = c[String(srcId)];
      if (!rec) return false;
      rec.closed[String(chatId)] = 1;
      _save();
      return true;
    } catch (e) { return false; }
  }

  /* 【v7 修复·手动发送误核销】派发时不知道谁已关闭：按 findChat 实测，找不到的成员自动核销。
     但用户在成员窗手动点发送会触发聊天区重渲染，窗口短暂脱离 DOM 一帧即被永久核销
     （closed 不可逆）→ 全员被误核销 → canGather 提前放行 → 提前收口。
     修复：首次发现消失只记 missingSince 时间戳，连续消失超过 GRACE_MS 才真正核销；
     窗口渲染回来即撤销计时。 */
  var GRACE_MS = 8000; /* 【v11】5s→8s：渲染抖动窗口放宽，防刚派出即被误核销 */
  function autoCloseMissing(srcId, findChat) {
    try {
      var c = _load(); var rec = c[String(srcId)];
      if (!rec || !rec.memberIds) return;
      var _now = Date.now();
      var _dirty = false;
      rec.missingSince = rec.missingSince || {}; /* 【v8】兜底：旧账本记录无此字段时，L127 delete undefined[id] 会 TypeError 且被 catch 吞掉中断整帧 */
      for (var i = 0; i < rec.memberIds.length; i++) {
        var id = rec.memberIds[i];
        if (rec.closed[id]) { delete rec.missingSince[id]; continue; }
        var ch = null;
        try { ch = findChat(id); } catch (e) {}
        if (!ch || !ch.el) {
          /* 【v7】宽限期：消失满 GRACE_MS 才核销；瞬时重渲染不误杀 */
          rec.missingSince = rec.missingSince || {};
          if (!rec.missingSince[id]) { rec.missingSince[id] = _now; _dirty = true; }
          else if (_now - rec.missingSince[id] >= GRACE_MS) { rec.closed[id] = 1; delete rec.missingSince[id]; _dirty = true; }
        } else {
          /* 窗口回来了 → 撤销消失计时 */
          if (rec.missingSince && rec.missingSince[id]) { delete rec.missingSince[id]; _dirty = true; }
        }
      }
      if (_dirty) _save();
    } catch (e) {}
  }

  /* 收口门槛：回收数 + 核销数 ≥ 派出数。无登记（非登记派发）→ 放行走旧逻辑 */
  /* 【v11·防刚派出就回收 2026-11-14】用户实测：刚派出瞬间就触发收口，判断不准。
     根因：派出瞬间窗口渲染抖动 → GRACE_MS 内被核销 + 残留 returnedIds → 开局即满足。
     修复：最短守护期 20s——派出未满 20s 一律不放行（真实子对话回复至少需数秒~数十秒）。 */
  var MIN_DISPATCH_GUARD_MS = 20000;
  function canGather(srcId) {
    try {
      var rec = _load()[String(srcId)];
      if (!rec) return true;
      if (rec.createdAt && (Date.now() - rec.createdAt) < MIN_DISPATCH_GUARD_MS) return false; /* 守护期 */
      _reconcile(srcId, rec);
      var closedN = 0; var closed = rec.closed || {};
      for (var k in closed) if (closed[k]) closedN++;
      var ret = rec.returnedIds || {};
      var retN = 0; var seen = {};
      for (var r in ret) if (ret[r] && !seen[r]) { seen[r] = 1; retN++; }
      for (var k2 in closed) if (closed[k2] && !seen[k2]) { seen[k2] = 1; retN++; } /* 并集防重复计数 */
      return retN >= (rec.expected || 0);
    } catch (e) { return true; }
  }

  function progressText(srcId) {
    try {
      var rec = _load()[String(srcId)];
      if (!rec) return '';
      var closedN = 0; var closed = rec.closed || {};
      for (var k in closed) if (closed[k]) closedN++;
      var ret = rec.returnedIds || {};
      var retN = 0; var seen = {};
      for (var r in ret) if (ret[r] && !seen[r]) { seen[r] = 1; retN++; }
      for (var k2 in closed) if (closed[k2] && !seen[k2]) { seen[k2] = 1; retN++; }
      return '已回收 ' + retN + '/' + rec.expected + (closedN ? '（含关闭核销 ' + closedN + '）' : '') + '，收齐前不汇总';
    } catch (e) { return ''; }
  }

  /* 收口成功：全员计为已回收并清空登记 */
  function finish(srcId) {
    try {
      var c = _load();
      delete c[String(srcId)];
      _save();
      return true;
    } catch (e) { return false; }
  }

  /* 【v8 全局数组变量库·方向入账】箭头方向（up=已收口朝上/down=已分发朝下）记入账本，
     外部可随时查「这个源对话派了几份/回了几份/箭头朝哪」——一次派出对应一次收回的最终裁判 */
  function setArrow(srcId, dir) {
    try {
      var c = _load(); var key = String(srcId); var rec = c[key];
      if (!rec) return false;
      rec.arrowDir = (dir === 'down') ? 'down' : 'up';
      rec.arrowAt = Date.now();
      _save();
      return true;
    } catch (e) { return false; }
  }

  /* 【v8 全局快照】返回该源对话完整账目：派出/已回/已核销/尚缺/方向。无登记返回 null */
  function getSnapshot(srcId) {
    try {
      var rec = _load()[String(srcId)];
      if (!rec) return null;
      var closedN = 0; var closed = rec.closed || {};
      for (var k in closed) if (closed[k]) closedN++;
      var ret = rec.returnedIds || {}; var retN = 0; var seen = {};
      for (var r in ret) if (ret[r] && !seen[r]) { seen[r] = 1; retN++; }
      return {
        srcId: String(srcId),
        expected: rec.expected || 0,
        returned: retN,
        closed: closedN,
        pending: Math.max((rec.expected || 0) - retN - closedN, 0),
        memberIds: (rec.memberIds || []).slice(),
        arrowDir: rec.arrowDir || null,
        canGather: retN + closedN >= (rec.expected || 0),
        createdAt: rec.createdAt || 0
      };
    } catch (e) { return null; }
  }

  /* 【P1-1 只读诊断 v9】dumpAll：全账本 dump（含 missingSince 宽限期字段，`||{}` 防线兼容
     旧记录无该字段——6086d12f TypeError 教训）。纪律红线：严格只读，无任何写操作；
     输出只进 console，禁止落档/外发（安全约束见三件套定义档）。触发=显式用户在
     console 执行 ZFDispatchLedger.dumpAll()，无定时自动 dump。
     安全提示：输出含对话窗 id 与派发内容片段，公网/多人暴露前须审查暴露面（安全师第4轮）。 */
  var _SECRET_RE=/(sk-[A-Za-z0-9_-]{8,}|eyJ[A-Za-z0-9_-]{20,}|(?:api[_-]?key|token|secret|bearer)["\']?\s*[:=]\s*["\']?[A-Za-z0-9+_.\-]{6,})/gi;
  function _mask(x){return String(x).replace(_SECRET_RE,"[已打码]");}
  function dumpAll() {
    var c = _load();
    var out = [];
    var keys = Object.keys(c);
    for (var i = 0; i < keys.length; i++) {
      var rec = c[keys[i]] || {};
      var closed = rec.closed || {};
      var closedIds = Object.keys(closed).filter(function (k) { return closed[k]; });
      var ms = rec.missingSince || {}; /* 旧记录可能无此字段 */
      var msKeys = Object.keys(ms).filter(function (k) { return ms[k]; });
      out.push({
        srcId: keys[i],
        expected: rec.expected || 0,
        memberIds: (rec.memberIds || []).slice(),
        returnedIds: Object.keys(rec.returnedIds || {}).filter(function (k) { return rec.returnedIds[k]; }),
        closedIds: closedIds,
        missingSince: msKeys.map(function (k) { return { id: k, since: ms[k] }; }),
        arrowDir: rec.arrowDir || null,
        createdAt: rec.createdAt || 0
      });
    }
    /* 样本摘要：宽限期现场（险情候选）直接可读 */
    console.log('[ledger-dump] ' + new Date().toISOString() + ' 共 ' + out.length + ' 条登记');
    console.log(_mask(JSON.stringify(out, null, 2)));
    return out;
  }

  window.ZFDispatchLedger = {
    register: register,
    registerExpected: registerExpected,
    outstanding: outstanding,
    markReturned: markReturned,
    markClosed: markClosed,
    autoCloseMissing: autoCloseMissing,
    canGather: canGather,
    progressText: progressText,
    finish: finish,
    setArrow: setArrow,
    getSnapshot: getSnapshot,
    dumpAll: dumpAll
  };
})();
;

/* ==== chatbox-converge-arrow.js ==== */
/* ==========================================================================
 * chatbox-converge-arrow.js — 多角色探讨 1:N 橙金总箭头
 * 原对话 ? 角色分组(N个子对话)：点击=回收汇总回注 / 再次点击=再分发，无限往复
 * ========================================================================== */
(function () {
  'use strict';
  if (window.ZFConvergeArrow) return;

  /* 【S1重构】收口箭头成员门槛统一常量（此前魔法数字散落5处，2→1修复曾漏改风险）。
     ≥1：单成员（如只派一个推进师）也保留收口箭头。
     注意：L236 混合箭头 _kindN>=2 是"角色种类数"门槛，语义不同，勿用此常量 */
  var MIN_CONVERGE_MEMBERS = 1;

  /* ---------- 多视角蜂群辅助：序号/视角查询（供 agent-01 调用） ---------- */
  var THINKER_VIEWS = ['技术可行性', '成本效率', '用户体验', '风险备选'];
  var QC_VIEWS = ['严谨性', '性能', '安全', '边界', '体验'];
  function srcCount(srcId, flag, srcFlag) {
    var n = 0;
    var boxes = (window.App && App.chatBoxes) || [];
    for (var i = 0; i < boxes.length; i++) {
      var b = boxes[i];
      if (b && b.el && b.el[flag] && String(b.el[srcFlag]) === String(srcId)) n++;
    }
    return n;
  }
  function viewName(srcId, boxId, flag, srcFlag, pool) {
    /* 【蜂群持久化】优先读注册表固化的视角序号（刷新/关窗后不重排），兜底按当前顺序推算 */
    try {
      var _rec = regLoad()[String(boxId)];
      if (_rec && typeof _rec.viewIdx === 'number' && _rec.viewIdx >= 0) return pool[_rec.viewIdx % pool.length];
    } catch (eR) {}
    var boxes = (window.App && App.chatBoxes) || [];
    var idx = 0;
    for (var i = 0; i < boxes.length; i++) {
      var b = boxes[i];
      if (b && b.el && b.el[flag] && String(b.el[srcFlag]) === String(srcId)) {
        idx++;
        if (b.id === boxId) return pool[(idx - 2 + pool.length * 10) % pool.length];
      }
    }
    return '';
  }
  var REG_KEY = 'zf_swarm_registry';
  function regLoad() { try { return JSON.parse(localStorage.getItem(REG_KEY) || '{}'); } catch (e) { return {}; } }
  function regSave(r) { try { localStorage.setItem(REG_KEY, JSON.stringify(r)); } catch (e) {} }
  function regApply(box, aliveIds) {
    /* 刷新后 el 标记丢失：从注册表回写蜂群身份，收口箭头/视角/计数即可恢复。
       源对话已删除（不在 aliveIds）时不恢复，避免残留窗口拿过期身份建假箭头 */
    if (!box || !box.el || !box.id) return;
    var r = regLoad()[String(box.id)];
    if (!r) return;
    if (aliveIds && !aliveIds[String(r.srcId)]) return;
    if (r.role === 'qc') { box.el._isQcChat = true; box.el._qcSrcId = r.srcId; }
    else if (r.role === 'thinker') { box.el._isThinkerChat = true; box.el._thinkerSrcId = r.srcId; }
    else if (r.role === 'custom') { box.el._isCustomChat = true; box.el._customSrcId = r.srcId; }
    else if (r.role === 'expert') { box.el._isExpertChat = true; box.el._expertSrcId = r.srcId; }
    else if (r.role === 'polisher') { box.el._isPolisherChat = true; box.el._polisherSrcId = r.srcId; }
    else if (r.role === 'security') { box.el._isSecurityChat = true; box.el._securitySrcId = r.srcId; }
    /* 恢复命中即续期，防止长期活跃窗被 7 天超龄清理误删 */
    try {
      var reg = regLoad();
      if (reg[String(box.id)] && reg[String(box.id)].t) {
        reg[String(box.id)].t = Date.now();
        regSave(reg);
      }
    } catch (eT) {}
  }
  window.ZFSwarm = {
    /* 【v7.6.1 charlie】按 boxId 查注册表条目（哨兵重建协作窗时迁移旧条目到新 id 用） */
    recordOf: function (boxId) { try { return regLoad()[String(boxId)] || null; } catch (e) { return null; } },
    register: function (boxId, role, srcId, viewIdx) { var r = regLoad(); r[String(boxId)] = { role: role, srcId: String(srcId), viewIdx: typeof viewIdx === 'number' ? viewIdx : null, t: Date.now() }; regSave(r); },
    unregister: function (boxId) { var r = regLoad(); delete r[String(boxId)]; regSave(r); },
    thinkerCountFor: function (srcId) { return srcCount(srcId, '_isThinkerChat', '_thinkerSrcId'); },
    qcCountFor: function (srcId) { return srcCount(srcId, '_isQcChat', '_qcSrcId'); },
    /* 【多窗排布修复】同步批量派单时 App.chatBoxes 尚未登记，实时计数会全部返回 0 导致多窗叠点。
       改用蜂群注册表（spawn 后同步写入、localStorage 持久化）计数，与实时计数取较大者 */
    nextIdxFor: function (srcId, role) {
      var n = 0;
      try {
        var r = regLoad();
        var boxes = (window.App && App.chatBoxes) || [];
        var alive = {};
        for (var i = 0; i < boxes.length; i++) { alive[String(boxes[i].id)] = true; }
        var now = Date.now();
        for (var k in r) {
          if (r[k] && r[k].role === role && String(r[k].srcId) === String(srcId)) {
            /* 【陈旧条目过滤】已关闭的窗（不在 chatBoxes 且注册超 7 天）不计入，防 idx 虚增 */
            if (!alive[k] && (!r[k].t || now - r[k].t > 7 * 864e5)) continue;
            n++;
          }
        }
      } catch (e) {}
      var flag = role === 'qc' ? '_isQcChat' : '_isThinkerChat';
      var srcFlag = role === 'qc' ? '_qcSrcId' : '_thinkerSrcId';
      return Math.max(n, srcCount(srcId, flag, srcFlag));
    },
    /* 取同源同类中最新的兄弟窗（注册时间 t 最大者），供新窗基于上一个的位置阶梯排布 */
    lastSibling: function (srcId, role) {
      var flag = role === 'qc' ? '_isQcChat' : '_isThinkerChat';
      var srcFlag = role === 'qc' ? '_qcSrcId' : '_thinkerSrcId';
      var best = null, bestT = -1, reg = {};
      try { reg = regLoad(); } catch (e) {}
      var boxes = (window.App && App.chatBoxes) || [];
      for (var i = 0; i < boxes.length; i++) {
        var b = boxes[i];
        if (b && b.el && b.el[flag] && String(b.el[srcFlag]) === String(srcId)) {
          var rec = reg[String(b.id)];
          var t = (rec && rec.t) || 0;
          if (t >= bestT) { bestT = t; best = b; }
        }
      }
      return best;
    },
    thinkerViewName: function (srcId, boxId) { return viewName(srcId, boxId, '_isThinkerChat', '_thinkerSrcId', THINKER_VIEWS); },
    qcViewName: function (srcId, boxId) { return viewName(srcId, boxId, '_isQcChat', '_qcSrcId', QC_VIEWS); },
    /* 【v27 修复·异角色混入】可选 role 过滤：只统计同角色成员。不传 role 时保持旧行为（兼容旧调用），
       收口箭头创建处必须传 role，否则"2 策划 + 1 残留审核窗"会把审核窗算进成员，
       收口永远等不到审核成员就绪 → gatherFor 恒 false 又回到干等兜底的原症状 */
    membersOf: function (srcId, role) {
      var boxes = (window.App && App.chatBoxes) || [];
      var out = [];
      for (var i = 0; i < boxes.length; i++) {
        var b = boxes[i];
        if (!b || !b.el) continue;
        if (role === 'thinker') { if (b.el._isThinkerChat && String(b.el._thinkerSrcId) === String(srcId)) out.push(b); }
        else if (role === 'qc') { if (b.el._isQcChat && String(b.el._qcSrcId) === String(srcId)) out.push(b); }
        else if (role === 'custom') { if (b.el._isCustomChat && String(b.el._customSrcId) === String(srcId)) out.push(b); }
        else if (role === 'expert') { if (b.el._isExpertChat && String(b.el._expertSrcId) === String(srcId)) out.push(b); }
        else if (role === 'polisher') { if (b.el._isPolisherChat && String(b.el._polisherSrcId) === String(srcId)) out.push(b); }
        else if (role === 'security') { if (b.el._isSecurityChat && String(b.el._securitySrcId) === String(srcId)) out.push(b); }
        else if ((b.el._isThinkerChat && String(b.el._thinkerSrcId) === String(srcId)) || (b.el._isQcChat && String(b.el._qcSrcId) === String(srcId))) out.push(b);
        else if (role === 'mixed') {
          /* 【混合团队总箭头】小队面板一次派出多个不同角色：所有指向同一源对话的子窗都算成员 */
          if ((b.el._isThinkerChat && String(b.el._thinkerSrcId) === String(srcId)) ||
              (b.el._isQcChat && String(b.el._qcSrcId) === String(srcId)) ||
              (b.el._isCustomChat && String(b.el._customSrcId) === String(srcId)) ||
              (b.el._isExpertChat && String(b.el._expertSrcId) === String(srcId)) ||
              (b.el._isPolisherChat && String(b.el._polisherSrcId) === String(srcId)) ||
              (b.el._isSecurityChat && String(b.el._securitySrcId) === String(srcId))) out.push(b);
        }
      }
      return out;
    },
    /* 【接力式微移排布】第一个窗不动，第 i 个窗只比第 i-1 个窗微微错开一点；
       槽位号固化保存（localStorage），只对策划师/审核员蜂群窗生效，已排过的不重排 */
    _slotsKey: 'zf_swarm_ladder_slots',
    _slotsLoad: function () { try { return JSON.parse(localStorage.getItem(this._slotsKey) || '{}'); } catch (e) { return {}; } },
    _slotsSave: function (r) { try { localStorage.setItem(this._slotsKey, JSON.stringify(r)); } catch (e) {} },
    /* 【v27 修复·异角色混入】role 可选：收口箭头排布必须传本窗角色，避免残留异角色窗混入排布/占槽位 */
    ladderArrange: function (srcId, role) {
      try {
        /* 【专注模式守卫】host 进舞台的窗 offsetLeft/offsetTop 是舞台基准(0,0)而非画布坐标，
           接力排布按"前窗位置+46"计算，会把新成员摆到画布左上角——退出专注后该子窗
           相对父窗/兄弟窗整体偏离（又一处父子偏离来源）。专注期间跳过排布；
           退出后成员数变化时 tick 会自然补排（新窗槽位未固化，仍会排）。 */
        if (document.body.classList.contains('zf-focus')) return;
        var self = this;
        var members = this.membersOf(srcId, role).filter(function (c) { return c && c.el && c.el.isConnected; });
        if (!members.length) return;
        var slots = self._slotsLoad();
        var key = String(srcId);
        if (!slots[key]) slots[key] = {};
        /* 找当前已固化槽位的最大号，后到窗接着往下排 */
        var maxSlot = 0;
        for (var k in slots[key]) { if (slots[key][k] > maxSlot) maxSlot = slots[key][k]; }
        var STEP = 46; /* 每个窗相对前一个的错开量 */
        /* 【用户拖拽保护】只给本轮新分配槽位的窗定位；已固化槽位的窗（含被用户
           手动拖过的）不再重复排位。原实现每次触发（箭头重建/成员数变化补排）
           都按"前窗位置+STEP"把全部成员重排一遍，会覆盖用户拖后的位置——
           表现为「派出去的团队对话框，拖完过一会位置自己变回去」。 */
        var _newlyPlaced = {};
        var _newSeq = 0;
        members.forEach(function (m) {
          var id = String(m.id);
          if (typeof slots[key][id] !== 'number') {
            slots[key][id] = maxSlot + 1 + (_newSeq++);
            _newlyPlaced[id] = true;
          }
        });
        self._slotsSave(slots);
        members.forEach(function (m, i) {
          var id = String(m.id);
          if (!_newlyPlaced[id]) return; /* 旧窗不重排，尊重用户拖放位置 */
          var slot = slots[key][id];
          /* 目标位置 = 当前 members 中排在前一个的窗位置 + 错开量（接力式，只微移一点） */
          var prev = null;
          for (var p = 0; p < members.length; p++) {
            if (p !== i && slots[key][String(members[p].id)] === slot - 1) { prev = members[p]; break; }
          }
          if (!prev) return;
          /* 坐标系统一：style.left/top 是相对定位父容器的坐标，必须用 offsetLeft/offsetTop
             （视口坐标 getBoundingClientRect 会丢容器偏移，接力后越排越偏左上，被钳到 0 点） */
          var nl = Math.round(prev.el.offsetLeft + STEP);
          var nt = Math.round(prev.el.offsetTop + Math.round(STEP * 0.6));
          /* 【飞窗根治】原实现把 nl/nt 钳到 offsetParent 的 clientWidth/Height（可视区尺寸），
             画布可无限平移、窗口逻辑坐标可达几万，一钳就把窗口硬拉回容器原点附近——
             表现为"两窗重叠的一刹那，其中一个被移到很远处"。接力排布本就只相对前窗微移 46px，
             不会跑出屏，故只防 NaN/异常值，不做容器钳制 */
          if (!isFinite(nl) || nl < 0) nl = Math.round(prev.el.offsetLeft);
          if (!isFinite(nt) || nt < 0) nt = Math.round(prev.el.offsetTop);
          m.el.style.transition = 'left .25s, top .25s';
          m.el.style.left = nl + 'px';
          m.el.style.top = nt + 'px';
          /* 【动画后清理】移除常驻 transition，避免用户手动拖窗出现滑动迟滞 */
          setTimeout(function (el) { try { el.style.transition = ''; } catch (eT) {} }, 300, m.el);
        });
      } catch (e) {}
    }
  };

  /* ---------- 收口箭头自动管理：同源挂 ≥2 个蜂群窗时出现青色总箭头 ---------- */
  var convergeArrows = {}; // srcId -> pair
  var _lastMemberCount = {}; // srcId -> 上轮成员数（分批补排用）
  setInterval(function () {
    try {
      var boxes = (window.App && App.chatBoxes) || [];
      var seen = {};
      var aliveIds = {};
      for (var ai = 0; ai < boxes.length; ai++) { if (boxes[ai] && boxes[ai].id) aliveIds[String(boxes[ai].id)] = true; }
      for (var i = 0; i < boxes.length; i++) {
        var b = boxes[i];
        if (!b || !b.el) continue;
        regApply(b, aliveIds); // 【蜂群持久化】刷新后从注册表恢复 el 标记（源对话已删则跳过）
        var isT = b.el._isThinkerChat, isQ = b.el._isQcChat, isC = b.el._isCustomChat, isE = b.el._isExpertChat;
        if (!isT && !isQ && !isC && !isE) continue;
        var srcId = isT ? b.el._thinkerSrcId : (isQ ? b.el._qcSrcId : (isC ? b.el._customSrcId : b.el._expertSrcId));
        if (!srcId) continue;
        /* 【v27 修复·异角色混入】按本窗角色取同角色成员，残留异角色窗不再混入收口箭头；自定义/专家角色同样参与收口 */
        var _role = isT ? 'thinker' : (isQ ? 'qc' : (isC ? 'custom' : 'expert'));
        /* 【混角色保护】同 srcId 下同时有策划窗+审核窗时取最大计数，避免后遍历角色覆盖前者 */
        var _cnt = window.ZFSwarm.membersOf(srcId, _role).length;
        seen[srcId] = Math.max(seen[srcId] || 0, _cnt);
        var members = window.ZFSwarm.membersOf(srcId, _role);
        /* 【混合团队总箭头】同源角色种类 ≥2（如小队面板一次派出策划+验证）时，
           同角色计数各为 1 不满足 ≥2 门槛，改用跨角色 union 成员建总箭头 */
        var _mixedKey = 'mixed:' + srcId;
        var _mixed = window.ZFSwarm.membersOf(srcId, 'mixed');
        var _kinds = {};
        _mixed.forEach(function (c) {
          if (c.el._isThinkerChat) _kinds.t = 1;
          else if (c.el._isQcChat) _kinds.q = 1;
          else if (c.el._isCustomChat) _kinds.c = 1;
          else if (c.el._isExpertChat) _kinds.e = 1;
          else if (c.el._isPolisherChat) _kinds.p = 1;
          else if (c.el._isSecurityChat) _kinds.s = 1;
        });
        var _kindN = Object.keys(_kinds).length;
        if (_kindN >= 2 && _mixed.length >= 2 && !convergeArrows[_mixedKey]) {
          var srcM = null;
          for (var jm = 0; jm < boxes.length; jm++) if (String(boxes[jm].id) === String(srcId)) { srcM = boxes[jm]; break; }
          if (srcM && srcM.el) {
            convergeArrows[_mixedKey] = ZFConvergeArrow.create(srcM, _mixed, '小队收口');
            /* 【单总箭头补刀】混合总箭头建起后，拆除此前先到的按角色总箭头（子窗分批到位时按角色分支会抢建） */
            if (convergeArrows[srcId]) { try { if (convergeArrows[srcId].el) convergeArrows[srcId].el.remove(); } catch (eRm) {} delete convergeArrows[srcId]; }
            try { setTimeout(function () { try { window.ZFSwarm.ladderArrange(srcId, 'mixed'); } catch (eL2m) {} }, 60); } catch (eLm) {}
          }
        }
        /* 【单总箭头】同源已出现 ≥2 种角色（或混合总箭头已建）时跳过按角色分支，保证同源只有一根总箭头 */
        if (members.length >= MIN_CONVERGE_MEMBERS && _kindN < 2 && !convergeArrows[srcId] && !convergeArrows[_mixedKey]) {
          var src = null;
          for (var j = 0; j < boxes.length; j++) if (boxes[j].id === srcId) { src = boxes[j]; break; }
          if (src && src.el) {
            convergeArrows[srcId] = ZFConvergeArrow.create(src, members, '蜂群收口');
            /* 【箭头锚点排布】全部子窗出现后，以箭头位置为锚统一阶梯排开，避免叠在一起 */
            try { setTimeout(function () { try { window.ZFSwarm.ladderArrange(srcId, _role); } catch (eL2) {} }, 60); } catch (eL) {}
          }
        }
        /* 【分批补排】子窗分批陆续出现时，成员数变化即补排一次，防后到窗与已排窗重叠 */
        if (members.length >= MIN_CONVERGE_MEMBERS && seen[srcId] !== _lastMemberCount[srcId]) {
          _lastMemberCount[srcId] = seen[srcId];
          try { setTimeout(function () { try { window.ZFSwarm.ladderArrange(srcId, _role); } catch (eL3) {} }, 120); } catch (eL4) {}
        }
      }
      // 清理失效箭头（【混合团队】key 为 'mixed:srcId' 的按 union 成员数判断，且需 ≥2 种角色）
      for (var k in convergeArrows) {
        var _keep = false;
        if (seen[k] && seen[k] >= MIN_CONVERGE_MEMBERS && convergeArrows[k] && convergeArrows[k].el && convergeArrows[k].el.isConnected) _keep = true;
        if (k.indexOf('mixed:') === 0) {
          var _mk = k.slice(6);
          var _mm = window.ZFSwarm.membersOf(_mk, 'mixed');
          if (_mm.length >= MIN_CONVERGE_MEMBERS && convergeArrows[k] && convergeArrows[k].el && convergeArrows[k].el.isConnected) _keep = true;
        }
        if (!_keep) { try { if (convergeArrows[k] && convergeArrows[k].el) convergeArrows[k].el.remove(); } catch (eC) {} delete convergeArrows[k]; }
      }
      /* 【注册表对账】① 窗口已关闭/删除 → 清注册表条目（仅 chatBoxes 非空时启用存活判断，空表保护防整表误清）；
         ② 超龄条目（7 天）兜底清除，防 localStorage 无限累积 */
      var reg = regLoad();
      var regDirty = false, now = Date.now(), MAX_AGE = 7 * 24 * 3600 * 1000;
      for (var rk in reg) {
        if (boxes.length > 0 && !aliveIds[rk]) { delete reg[rk]; regDirty = true; continue; }
        if (reg[rk] && reg[rk].t && now - reg[rk].t > MAX_AGE) { delete reg[rk]; regDirty = true; }
      }
      if (regDirty) regSave(reg);
      /* 【槽位对账】窗已关闭 → 同步清掉该窗的排布槽位，防后续新窗接历史最大槽位越排越远（空表保护） */
      var slotsReg = window.ZFSwarm._slotsLoad();
      var slotsDirty = false;
      for (var sk in slotsReg) {
        for (var mk in slotsReg[sk]) {
          if (boxes.length > 0 && !aliveIds[mk]) { delete slotsReg[sk][mk]; slotsDirty = true; }
        }
        var hasAny = false;
        for (var mk2 in slotsReg[sk]) { hasAny = true; break; }
        if (!hasAny) { delete slotsReg[sk]; }
      }
      if (slotsDirty) window.ZFSwarm._slotsSave(slotsReg);
    } catch (e) {}
  }, 1500);


  /* ============================================================
   * 蜂群收口箭头本体（v2 薄壳·内核版）
   * 渲染/定位/rAF循环/z-index/悬停/恢复 全部委托 zf-arrow-core.js
   * 本壳只保留业务：账本门槛收口 / 防半截 / 缺员兜底 / 草稿带回 / 错误占位判定
   * ============================================================ */
  var GOLD = '#4dd0e1';
  var GOLD_DARK = '#26c6da';
  var KEY = 'zf_converge_pairs';

  var STATUS = {
    discussing: { color: GOLD, text: '讨论中', flow: true },
    gathered:   { color: '#00e676', text: '已汇总', flow: false },
    failed:     { color: '#9e9e9e', text: '已失效', flow: false }
  };

  function findChat(id) {
    /* 【v7.6 charlie】先过 id 迁移映射：v7.5 哨兵重建协作窗换新 id 后，箭头存档旧 id 自动换算 */
    try { if (window.ZFArrow && ZFArrow.resolveId) id = ZFArrow.resolveId(id); } catch (e) {}
    var boxes = (window.App && App.chatBoxes) || [];
    for (var i = 0; i < boxes.length; i++) {
      var c = boxes[i];
      if (c && String(c.id) === String(id) && c.el && c.el.isConnected) return c;
    }
    return null;
  }
  function toast(msg, ok) {
    try { if (App._stepToast) App._stepToast(msg, ok !== false); } catch (e) {}
  }
  function messagesOf(chat) {
    try { if (Array.isArray(chat.messages) && chat.messages.length) return chat.messages; } catch (e) {}
    try { if (Array.isArray(chat.history)) return chat.history; } catch (e) {}
    return [];
  }
  /* 【W1·报错占位不算已回复】 */
  function lastAssistantIsError(chat) {
    try {
      var ms = messagesOf(chat);
      for (var i = ms.length - 1; i >= 0; i--) {
        if (ms[i] && ms[i].role === 'assistant') {
          var t = String(ms[i].content || ms[i].text || '');
          if (/（网络错误，发送失败|⚠️\s*请求失败|请求超时|模型未配置|发送失败）/.test(t)) return true;
          var head = t.slice(0, 60);
          if (/^\s*(❌|⚠|⚠️|💰|⛔)/.test(t)) return true;
          if (/调用失败：|失败原因：|仍失败|无法完成/.test(head)) return true;
          return false;
        }
      }
    } catch (e) {}
    return false;
  }
  function assistantCount(chat) {
    var n = 0;
    try {
      var ms = messagesOf(chat);
      for (var i = 0; i < ms.length; i++) if (ms[i].role === 'assistant') n++;
    } catch (e) {}
    return n;
  }
  function lastAnswer(chat) {
    var META = '\u23F1__TASKMETA__';
    try {
      var ms = messagesOf(chat);
      for (var i = ms.length - 1; i >= 0; i--) {
        if (ms[i].role !== 'assistant') continue;
        var c = String(ms[i].content || '');
        if (c.indexOf(META) === 0) continue;
        return c;
      }
    } catch (e) {}
    return '';
  }
  function draftOf(chat) {
    try {
      var input = chat.el && chat.el.querySelector('textarea');
      var v = input ? String(input.value || '').trim() : '';
      return v.slice(0, 1000);
    } catch (e) { return ''; }
  }
  function sendTo(chat, text) {
    try {
      var app = (typeof App !== 'undefined') ? App : null;
      if (app && typeof app.addMsg === 'function' && typeof app.sendToModel === 'function' && chat) {
        app.addMsg(chat.el, text, 'user', chat.modelId);
        chat.history.push({ role: 'user', content: text, _multiRound: true });
        app.sendToModel(chat.el, chat);
      } else if (chat && typeof chat.send === 'function') {
        chat.send(text);
      }
    } catch (e) {}
  }
  function centerOf(chat) {
    var r = chat.el.getBoundingClientRect();
    return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
  }
  function membersOf(p) {
    return (p.memberIds || []).map(findChat).filter(function (c) { return c && c.el; });
  }
  /* 内核 getDst 钩子：终点 = 全体成员质心 */
  function centroidOf(p) {
    var members = membersOf(p);
    if (!members.length) return null;
    var ax = 0, ay = 0;
    members.forEach(function (m) { var c = centerOf(m); ax += c.x; ay += c.y; });
    return { x: ax / members.length, y: ay / members.length };
  }
  /* 徽标文案钩子 */
  function labelOf(p, st) {
    if (p.status === 'discussing' && p._ready) return '已就绪·点回收' + (p.rounds > 0 ? ' · 第' + p.rounds + '轮' : '');
    return st.text + (p.rounds > 0 ? ' · 第' + p.rounds + '轮' : '');
  }
  function getTitleOf(p, st) {
    return '【' + (p.groupName || '多角色') + '·收口】' + st.text + '（第' + (p.rounds || 0) + '轮）（点击：' + (p.phase === 'sent' ? '收口汇总回注原对话' : '再分发给角色组') + '）';
  }

  /* ---------- 持久化 ---------- */
  function persist() {
    try {
      var _mem = window.ZFArrow.all().filter(function (p) { return p.kind === 'converge'; }).map(function (p) {
        return { srcId: p.srcId, memberIds: p.memberIds, groupName: p.groupName, state: p.state, status: p.status, rounds: p.rounds || 0, _autoTicket: p._autoTicket || 0, memberCounts: p.memberCounts || {}, _sentAt: p._sentAt || 0, collabTeam: p.collabTeam || '' };
      });
      /* 【v7.2.3 宽限合并·charlie】restore 保留的 _missAt 宽限条目不在内存实例里（对端框尚未恢复），
         persist 直接覆写会把它们洗掉 → 重启慢恢复场景箭头被永久误删（v7.2.2 只给 verify 壳补了合并，此处补齐）。写盘前先合并回来。 */
      try {
        var _prev = JSON.parse(localStorage.getItem(KEY) || '[]');
        if (Array.isArray(_prev)) {
          var _exist = {};
          _mem.forEach(function (x) { _exist[String(x.srcId) + '|' + (x.memberIds || []).join(',')] = 1; });
          _prev.forEach(function (d) {
            if (d && d._missAt && !_exist[String(d.srcId) + '|' + (d.memberIds || []).join(',')]) _mem.push(d);
          });
        }
      } catch (eM) {}
      localStorage.setItem(KEY, JSON.stringify(_mem));
    } catch (e) {}
  }

  /* 【S1重构·消重复】成员收集三段（名字提取/最新回复/草稿带回）在主收集块与v12缺员兜底块原为两份拷贝，
     收敛为单函数 _collectMemberLine；返回该成员贡献的行数组。零行为变更：兜底块原本不含
     箭头输入框补充逻辑，该段仍保留在主收集块独有部分（见 onArrowClick gather 分支）。 */
  function _collectMemberLine(ch, srcId, lines) {
    var name = (ch.el && (ch.el._swarmLabel || (ch.el.querySelector('.title') && ch.el.querySelector('.title').textContent) || '子窗'));
    var ans = lastAnswer(ch).slice(0, 2000);
    try { if (window.ZFDispatchLedger && ZFDispatchLedger.markReturned) ZFDispatchLedger.markReturned(srcId, ch.id); } catch (eMR) {}
    if (ans) lines.push('▶ ' + name + '：\n' + ans.trim());
    var draft = draftOf(ch);
    if (draft) {
      lines.push('✎ ' + name + '（用户手动补充，未发送）：\n' + _clipNote(draft, 2000));
    }
  }
  function _clipNote(t, max) { t = String(t == null ? '' : t).trim(); return t.length > max ? t.slice(0, max) + '…（超长已截断）' : t; }

  /* ---------- 点击：收口汇总 / 再分发（业务原样保留） ---------- */
  function onArrowClick(pair, fromAuto) {
    var src = findChat(pair.srcId);
    if (!src) { ZFArrow.remove(pair); return false; }
    var members = membersOf(pair);
    if (!members.length) { toast('角色对话已全部关闭，箭头失效', false); pair.status = 'failed'; ZFArrow.applyStatus(pair); return false; }

    /* 【v4.1 协作组收口】带 collabTeam 标记的箭头走服务器 done 账本（collect 接口），不走本地消息收集 */
    if (pair.collabTeam) return _doCollabGather(pair, members, src, fromAuto);

    if (pair.phase === 'sent') {
      /* 【防半截·v2】任一成员仍在流式生成 → 不能收口 */
      var _busyGather = false;
      try { members.forEach(function (m) { if (m.isSending) _busyGather = true; }); } catch (eBG) {}
      if (_busyGather) {
        if (!fromAuto) toast('还有角色正在回复，等全员结束后再收口', false);
        return false;
      }
      /* 【v8 全局账本·手动收口同门槛】 */
      try {
        var L8 = window.ZFDispatchLedger;
        if (L8 && typeof L8.autoCloseMissing === 'function') L8.autoCloseMissing(pair.srcId, findChat);
        if (L8 && typeof L8.canGather === 'function' && !L8.canGather(pair.srcId)) {
          var _ids = (pair.memberIds || []);
          _ids.forEach(function (m2) {
            var c2 = findChat(m2);
            var _base = pair.memberCounts ? pair.memberCounts[m2] : null;
            var _cnt = assistantCount(c2);
            var _err2 = lastAssistantIsError(c2);
            var _done = (_base != null) && ((_cnt > _base) || (_cnt === _base && _err2));
            if (c2 && c2.el && !c2.isSending && _done) L8.markReturned(pair.srcId, m2);
          });
          if (!L8.canGather(pair.srcId)) {
            toast((L8.progressText ? L8.progressText(pair.srcId) : '还有成员未完成') + '，点箭头无效', false);
            return false;
          }
        }
      } catch (eL8) {}
    }
    /* S2重构：gather/scatter 拆为 _doGather/_doScatter，本函数只做前置守卫与派发，零行为变更 */
    if (pair.phase === 'sent') return _doGather(pair, members, src, fromAuto);
    return _doScatter(pair, members, src);
  }

  /* 【v18·缺员可见化补丁】派发登记的 memberIds 里没被收集到的成员，补一条可见占位，
     防止"窗已关/重开消息不在内存"的成员被静默丢弃，主对话误以为全员已审阅。
     依据：_collectMemberLine 与 v12 兜底对 findChat 失败/lastAnswer 为空均静默跳过（2026-11-19 五窗丢四人事故根因）。 */
  function _patchMissingMemberPlaceholders(pair, lines) {
    try {
      var _text = lines.join('\n');
      /* 【v18.1】待检成员 = 派发登记 memberIds ∪ localStorage 账本 memberIds：
         v12 兜底可从账本额外捞回成员，占位集合若只看 pair.memberIds 仍会漏账本独有成员（审核员2026-11-19复核指出的边缘缺口）。 */
      var _ids = {};
      (pair.memberIds || []).forEach(function (id) { _ids[String(id)] = 1; });
      try {
        var _recP = JSON.parse(localStorage.getItem('zf_dispatch_ledger') || '{}')[String(pair.srcId)] || null;
        (_recP && _recP.memberIds || []).forEach(function (id) { _ids[String(id)] = 1; });
      } catch (eLP) {}
      Object.keys(_ids).forEach(function (sid) {
        if (_text.indexOf('id=' + sid + '：') >= 0) return;
        var chX = findChat(sid);
        if (chX && lastAnswer(chX)) return;
        lines.push('▶ 成员（id=' + sid + '）：⚠️ 未收集到本轮回复（窗口已关闭或消息不在内存）。该成员结论缺失，请主对话按调查黑板落盘记录自查（project_record search 任务关键词），勿将其视为已审阅。');
        if (!pair._missingIds) pair._missingIds = [];
        if (pair._missingIds.indexOf(sid) < 0) pair._missingIds.push(sid);
      });
      if (pair._missingIds && pair._missingIds.length) {
        try { toast('⚠️ ' + pair._missingIds.length + ' 个成员窗已关闭/未加载，结论未能带回，已以占位标注', false); } catch (eT2) {}
      }
    } catch (ePM) {}
  }

  /* S2重构：回收——账本校验 + 成员结论收集 + 汇总回注（原 onArrowClick gather 分支原样搬移） */
  function _doGather(pair, members, src, fromAuto) {
    if (pair.phase !== 'sent') return _doScatter(pair, members, src);
    if (pair.phase === 'sent') {
      /* 回收：收集全部成员最新回复 → 汇总回注（S1重构：收集逻辑收敛到 _collectMemberLine） */
      var lines = [];
      members.forEach(function (m) {
        _collectMemberLine(m, pair.srcId, lines);
        if (m.el) { try { m.el.querySelector('textarea').value = ''; } catch (eD) {}
          var draft2 = draftOf(m);
          if (draft2) { try { toast('「' + (m.el._swarmLabel || '子窗') + '」输入框草稿已带草稿回注', true); } catch (eT) {} }
        }
        /* 【输入防丢】单体箭头输入框补充一并带回 */
        try {
          var arrowNote = (window.ZFVerifyArrow && typeof ZFVerifyArrow.takeNoteFor === 'function' && ZFVerifyArrow.takeNoteFor(m.id)) ||
                          (window.ZFThinkerArrow && typeof ZFThinkerArrow.takeNoteFor === 'function' && ZFThinkerArrow.takeNoteFor(m.id)) || '';
          if (arrowNote) {
            var nameM = (m.el && (m.el._swarmLabel || (m.el.querySelector('.title') && m.el.querySelector('.title').textContent) || '子窗'));
            lines.push('✎ ' + nameM + '（用户在箭头输入框补充的新要求）：\n' + _clipNote(arrowNote.replace(/^\s*\n\n【[^】]*】\n/, ''), 2000));
            try { toast('「' + nameM + '」箭头输入框补充已带回', true); } catch (eA) {}
          }
        } catch (eAN) {}
      });
      /* 【v12·缺员兜底】账本登记但本 pair 未含的成员结论一并带回 */
      try {
        var _recG = JSON.parse(localStorage.getItem('zf_dispatch_ledger') || '{}')[String(pair.srcId)] || null;
        if (_recG && (_recG.memberIds || []).length) {
          var _have = {};
          pair.memberIds.forEach(function (id) { _have[String(id)] = 1; });
          (_recG.memberIds || []).forEach(function (id) {
            var sid = String(id);
            if (_have[sid]) return;
            var chX = findChat(sid);
            if (!chX || !chX.el) return;
            _have[sid] = 1;
            _collectMemberLine(chX, pair.srcId, lines);
          });
        }
      } catch (eLU) {}
      /* 【v18】缺员占位：登记成员未收集到的补可见标注（防静默丢人） */
      _patchMissingMemberPlaceholders(pair, lines);
      if (!lines.length) {
        if (!fromAuto) toast('角色们还没有回复，无法汇总', false);
        return false;
      }
      var msg = '这是「' + pair.groupName + '」多视角蜂群的收口汇总（第' + (pair.rounds + 1) + '轮），包含多个审核员/策划师窗的独立视角结论。请逐条对比各方观点，明确说明采纳哪些、不采纳哪些及理由，然后继续推进任务，不要重复向用户追问已确认信息。汇总格式要求：①每位成员的结论段只保留一行索引式摘要（角色+一句话核心结论+落盘记录名），不要复述全文；②若策划师窗本轮产出只是复述既有策划案而未吸收其他成员的反驳意见做出修订，须明确指出其无增量；③对多位成员重复提到的同一问题，合并为一条并注明共同来源：\n\n' + lines.join('\n\n');
      sendTo(src, msg);
      try { if (window.ZFDispatchLedger && ZFDispatchLedger.finish) ZFDispatchLedger.finish(pair.srcId); } catch (eLF) {}
      try { if (window.ZFDispatchLedger && ZFDispatchLedger.setArrow) ZFDispatchLedger.setArrow(pair.srcId, 'up'); } catch (eLA) {}
      pair.rounds++;
      pair.phase = 'injected';
      pair.state = 'toSrc';
      pair.status = 'gathered';
      ZFArrow.applyStatus(pair); persist();
      try { document.dispatchEvent(new CustomEvent('zf-multi-gathered', { detail: { srcId: pair.srcId, manual: !fromAuto } })); } catch (eE) {}
      toast('已汇总 ' + lines.length + ' 个角色观点回注原对话', true);
      return true;
    }
  }

  /* S2重构：发散——把原对话最新回复再分发给每个角色（原 onArrowClick scatter 分支原样搬移） */
  function _doScatter(pair, members, src) {
      /* 发散：把原对话最新回复再分发给每个角色 */
      var srcAns = lastAnswer(src);
      if (!srcAns) { toast('原对话还没有新内容可分发', false); return false; }
      members.forEach(function (m) {
        sendTo(m, '【原对话最新进展 · 第' + (pair.rounds + 1) + '轮】\n' + srcAns.slice(0, 6000) + '\n\n请以你的角色视角，针对上述进展继续输出你的看法（以【XX观点】开头，简洁有锐度）。');
        pair.memberCounts[m.id] = assistantCount(m);
      });
      pair.phase = 'sent';
      pair.state = 'toGroup';
      pair.status = 'discussing';
      pair._sentAt = Date.now();
      pair._ready = false;
      ZFArrow.applyStatus(pair); persist();
      try { if (window.ZFDispatchLedger && ZFDispatchLedger.register) ZFDispatchLedger.register(pair.srcId, pair.memberIds); } catch (eLR2) {}
      try { if (window.ZFDispatchLedger && ZFDispatchLedger.setArrow) ZFDispatchLedger.setArrow(pair.srcId, 'down'); } catch (eLB) {}
      try { document.dispatchEvent(new CustomEvent('zf-multi-scattered', { detail: { srcId: pair.srcId, manual: true } })); } catch (eE) {}
      toast('已把原对话进展分发给 ' + members.length + ' 个角色', true);
      return true;
  }

  /* ═══ v4.1 协作父子收口（2026-11-24 用户令「默认开箭头」）═══
     _doCollabGather：点击协作组箭头 → GET collect 拿服务器 done 账本 → 回注父对话审judgment模板。
     pollCollabDone：detect 钩子轮询 done 进度 → 箭头提示/badge 实时刷新（不自动收口，M2 归二期）。 */
  function _clipCollab(t, max) { t = String(t == null ? '' : t).trim(); return t.length > max ? t.slice(0, max) + '…（超长已截断）' : t; }

  function pollCollabDone(p) {
    if (p._collabPolling) return;
    p._collabPolling = true;
    var tid = encodeURIComponent(String(p.collabTeam || ''));
    fetch('/api/plugin/collab/collect?team_id=' + tid).then(function (x) { return x.json(); }).then(function (r) {
      p._collabPolling = false;
      if (!r || !r.ok) return;
      var tip = '协作收口箭头：' + (r.done_count || 0) + '/' + (r.member_count || 0) + ' 成员已上报完成';
      if (!r.all_done) tip += '（未齐也可手动点箭头强收，未完成成员会以占位标注）';
      try { if (p.el) p.el.title = tip; } catch (eT) {}
      var badgeEl = p.el && p.el.querySelector && p.el.querySelector('.badge');
      if (badgeEl && r.member_count) badgeEl.textContent = (r.all_done ? '✓全员完成 ' : '协作中 ') + r.done_count + '/' + r.member_count;
    }).catch(function () { p._collabPolling = false; });
  }

  function _doCollabGather(pair, members, src, fromAuto) {
    var busy = false;
    try { members.forEach(function (m) { if (m.isSending) busy = true; }); } catch (eB) {}
    if (busy) { if (!fromAuto) toast('还有协作师正在回复，等全员结束后再收口', false); return false; }
    var tid = encodeURIComponent(String(pair.collabTeam || ''));
    fetch('/api/plugin/collab/collect?team_id=' + tid).then(function (x) { return x.json(); }).then(function (r) {
      if (!r || !r.ok) { toast('❌ 收口汇总失败：' + ((r && r.error) || '通道异常'), false); return; }
      var lines = String(r.summary || '').split('\n').map(function (ln) { return ln.trim(); }).filter(Boolean)
        .map(function (ln) { return '▶ ' + ln; });
      if (!lines.length) { if (!fromAuto) toast('组内还没有任何完成上报（done），稍后再点', false); return; }
      var msg = '这是协作组「' + pair.groupName + '」的父子收口汇总（' + r.done_count + '/' + r.member_count + ' 已上报完成）。'
        + '请逐条核对各协作师的结论是否真的完成了原始任务，明确判断对错；'
        + '标注「未上报完成」的成员按缺员处理，不要视为已审阅；'
        + '核对后给出最终裁决与下一步修正指令：\n\n' + lines.join('\n\n');
      sendTo(src, msg);
      try { if (window.ZFDispatchLedger && ZFDispatchLedger.setArrow) ZFDispatchLedger.setArrow(pair.srcId, 'up'); } catch (eLA) {}
      pair.rounds = (pair.rounds || 0) + 1;
      pair.phase = 'injected'; pair.state = 'toSrc'; pair.status = 'gathered';
      ZFArrow.applyStatus(pair); persist();
      try { document.dispatchEvent(new CustomEvent('zf-multi-gathered', { detail: { srcId: pair.srcId, manual: !fromAuto } })); } catch (eE) {}
      toast('协作组收口：已按 done 账本汇总 ' + lines.length + ' 条回注父对话（' + pair.collabTeam + '）', true);
    }).catch(function (e) { toast('❌ 收口请求失败：' + (e.message || e), false); });
    return true;
  }

  /* ---------- 内核 detect 钩子：就绪检测（成员<2 溶解由内核熔断+这里补提示） ---------- */
  function detectConverge(p) {
    /* 【v4.1 协作组箭头】轮询 done 进度刷提示（默认开箭头；不自动收口——M2 归二期） */
    if (p.collabTeam) { pollCollabDone(p); return; }
    if (p.status !== 'discussing' || p.phase !== 'sent') return;
    var members = membersOf(p);
    if (members.length < 2) return;
    /* 【v14 防提前收口】以派发登记的 memberIds 为准：任一登记成员当前不在 DOM（重渲染脱帧/
       关闭中）→ 视为未完成，禁止放行。否则流式中的成员窗短暂脱离 DOM 一帧即被跳过，
       剩余成员判完 → 提前 emit zf:converge-ready → 右侧卡片提前报「全部完成」。
       （与账本 autoCloseMissing 的 GRACE_MS 宽限思路对齐：缺席≠完成） */
    var regIds = p.memberIds || [];
    if (regIds.length && members.length < regIds.length) return;
    var all = true;
    members.forEach(function (m) {
      /* 【isSending 防误判】流式生成中不能判已回复；【严格判定】基线缺失一律视为未回复 */
      if (m.isSending) { all = false; return; }
      if (p.memberCounts[m.id] == null) { all = false; return; }
      if (assistantCount(m) <= (p.memberCounts[m.id] || 0)) all = false;
      /* 【v15 防提前收口】assistantCount 可能被空壳/错误占位 assistant 消息虚增：
         成员最新一条实质回答为空（只有 META 或没有正文）→ 视为未完成，禁止放行 */
      try { if (!lastAnswer(m) || !String(lastAnswer(m)).trim()) all = false; } catch (eLA2) { all = false; }
    });
    if (all && p._sentAt && (Date.now() - p._sentAt) > 3000) {
      /* 【v17 S3 门禁】_ready 只置一次：detect 钩子高频轮询，就绪后重复进入会导致
         zf:converge-ready 重复派发 / gatherFor 失败时 toast 重复弹；scatter 再派发时
         下方 _doScatter L551 已复位 _ready=false，天然支持下一轮重新武装 */
      if (p._ready) return;
      p._ready = true;
      autoGatherIfReady(p);
    }
  }
  /* 【v17 S3】自动回收动作段（自 detectConverge 迁出，检测/动作解耦）：
     全员答完 → 复用 gatherFor 同一条回收路径（与手动点箭头 100% 等价）。
     轮数是唯一用户可控项：pair.rounds < 自动上限 → 自动回收并进入下一轮；
     达上限 → 不再自动派发，只提示用户当前轮数与上限 */
  function autoGatherIfReady(p) {
    try {
      /* 【v25 2026-11-XX】回收永远全自动（用户拍板：只有再派出是手动的），取消轮数上限门。
         旧逻辑：轮数达 ZF_CONVERGE_AUTO_ROUNDS(默认3) 上限 → 不再自动回收 → 用户被迫手动点。
         新口径：每次全员答完都直接自动回收；继续多轮讨论由用户手动「再派出」触发，
         再派出本身是显式动作，天然构成轮数闸门，无需在回收侧设上限。 */
      try {
        document.dispatchEvent(new CustomEvent('zf:converge-ready', {
          detail: { srcId: String(p.srcId), tkId: String(p.tkId || p.srcId) }
        }));
      } catch (eRQ) {}
      if (typeof window.ZFConvergeArrow.gatherFor === 'function') {
        var _ok = window.ZFConvergeArrow.gatherFor(String(p.srcId));
        if (_ok) toast('⟳ 第' + ((p.rounds || 0) + 1) + '轮 全员回答完毕 → 已自动回收汇总（回收全自动，如需继续讨论请再派出）', true);
      }
    } catch (eAG) { try { ZFConvergeArrow.toast && ZFConvergeArrow.toast('自动收口失败，请手动点击箭头', 'warn'); } catch (eT) {} }
  }
  /* 【修复·单成员箭头】成员=1（如只派一个推进师）时不再自动溶解，箭头保留可返回 */
  function checkDissolve(p) {
    var members = membersOf(p);
    if (members.length < MIN_CONVERGE_MEMBERS) {
      ZFArrow.remove(p);
      persist();
      return true;
    }
    return false;
  }

  /* ---------- 创建收口箭头（薄壳） ---------- */
  function create(srcChat, memberChats, groupName, saved) {
    if (!srcChat || !srcChat.el || !memberChats || !memberChats.length) return null;
    var exist = window.ZFArrow.all().filter(function (p) { return p.kind === 'converge'; });
    for (var i = 0; i < exist.length; i++) {
      if (String(exist[i].srcId) === String(srcChat.id) && exist[i].groupName === groupName && exist[i].el && exist[i].el.isConnected) return exist[i];
    }
    var inst = window.ZFArrow.create({
      srcId: srcChat.id,
      dstId: memberChats[0].id,
      kind: 'converge',
      type: 'swarm',
      colors: { line: GOLD, headStroke: '#b2ebf2', badgeText: '#ffffff' },
      statuses: STATUS,
      badge: '讨论中',
      state: (saved && saved.state === 'toSrc') ? 'toSrc' : 'toDst',
      status: (saved && saved.status) || 'discussing',
      phase: (saved && saved.state === 'toSrc') ? 'injected' : 'sent',
      persistKey: KEY, persist: persist,
      onClick: onArrowClick,
      detect: function (p) { if (!checkDissolve(p)) detectConverge(p); },
      getDst: centroidOf,
      getStatus: labelOf,
      getTitle: getTitleOf
    });
    if (!inst) return null;
    inst.memberIds = memberChats.map(function (c) { return c.id; });
    inst.groupName = groupName || '多角色';
    inst.rounds = (saved && saved.rounds) || 0;
    inst._autoTicket = (saved && saved._autoTicket) || 0;
    inst.collabTeam = (saved && saved.collabTeam) || ''; /* v4.1 协作组收口标记（恢复用） */
    inst._sentAt = Date.now();
    /* 【v11】恢复优先：persist 存了基线就用存档 */
    inst.memberCounts = (function () {
      if (saved && saved.memberCounts && Object.keys(saved.memberCounts).length) return JSON.parse(JSON.stringify(saved.memberCounts));
      var _mc = {};
      memberChats.forEach(function (c) { _mc[c.id] = assistantCount(c); });
      return _mc;
    })();
    try {
      var _t0 = window._zfAutoGatherNext || 0;
      if (_t0 && (Date.now() - _t0) < 60000 && !inst._autoTicket) inst._autoTicket = _t0;
    } catch (e) {}
    /* 【派发登记】派出即登记 N 份到服务器账本 */
    try { if (window.ZFDispatchLedger && ZFDispatchLedger.register) ZFDispatchLedger.register(srcChat.id, inst.memberIds); } catch (eLR) {}
    ZFArrow.applyStatus(inst);
    persist();
    return inst;
  }

  /* ---------- 恢复（内核同款熔断+宽限期：落空不即剔，30 分钟内保档防重启慢恢复误删） ---------- */
  function restorePairs(silent) {
    try {
      var arr = JSON.parse(localStorage.getItem(KEY) || '[]');
      if (!Array.isArray(arr)) return;
      var kept = [], restored = 0;
      var _now = Date.now();
      var GRACE_MS = 7 * 24 * 60 * 60 * 1000; /* 【v7.6 charlie】30min→7天，与内核对齐：跨关机 _missAt 残留不再真死 */
      arr.forEach(function (s) {
        var src = findChat(s.srcId);
        var members = (s.memberIds || []).map(findChat).filter(function (c) { return c && c.el; });
        if (!src || members.length < MIN_CONVERGE_MEMBERS) {
          /* v7.2.2 宽限期：对端框还没恢复不即剔，保 30 分钟（门槛=MIN_CONVERGE_MEMBERS） */
          if (!s || typeof s !== 'object') return;
          if (!s._missAt) s._missAt = _now;
          if (_now - s._missAt < GRACE_MS) { kept.push(s); return; }
          return; /* 宽限期已过仍未复活：真死剔除 */
        }
        var p = create(src, members, s.groupName || '多角色', s);
        if (p) { restored++; if (s && typeof s === 'object') delete s._missAt; kept.push(s); }
        else if (s && typeof s === 'object') {
          if (!s._missAt) s._missAt = _now;
          if (_now - s._missAt < GRACE_MS) kept.push(s);
        }
      });
      try { localStorage.setItem(KEY, JSON.stringify(kept)); } catch (e) {}
      if (restored && !silent) toast('已恢复 ' + restored + ' 条收口总箭头', true);
    } catch (e) {}
  }

  /* ---------- 启动恢复 ---------- */
  (function waitRestore() {
    var tries = 0;
    var timer = setInterval(function () {
      tries++;
      var raw = null;
      try { raw = localStorage.getItem(KEY); } catch (e) { raw = null; }
      var hasSaved = raw && raw !== '[]' && raw !== 'null';
      var anyBox = window.App && App.chatBoxes && App.chatBoxes.length > 0;
      if (tries > 600) { clearInterval(timer); return; }
      if (hasSaved && anyBox) {
        restorePairs(true);
        var _total = 0, _done = 0;
        try { _total = (JSON.parse(raw) || []).length; } catch (e) { _total = 0; }
        try { _done = window.ZFArrow.all().filter(function (p) { return p.kind === 'converge' && p.el && p.el.isConnected; }).length; } catch (e) {}
        if (_total && _done >= _total) clearInterval(timer);
        if (_total === 0) clearInterval(timer);
      }
    }, 1000);
  })();

  /* ---------- 事件同步（multi 收口/发散联动，原样保留） ---------- */
  document.addEventListener('zf-multi-gathered', function (ev) {
    try {
      var sid = ev.detail && ev.detail.srcId;
      window.ZFArrow.all().forEach(function (p) {
        if (p.kind !== 'converge' || String(p.srcId) !== String(sid)) return;
        if (p.state !== 'toDst') return;
        if (p.status === 'failed') return;
        p.state = 'toSrc';
        p.phase = 'injected';
        p.status = 'gathered';
        ZFArrow.applyStatus(p); persist();
      });
    } catch (e) {}
  });
  document.addEventListener('zf-multi-scattered', function (ev) {
    try {
      var sid2 = ev.detail && ev.detail.srcId;
      window.ZFArrow.all().forEach(function (p) {
        if (p.kind !== 'converge' || String(p.srcId) !== String(sid2)) return;
        if (p.state !== 'toSrc') return;
        p.state = 'toDst';
        p.phase = 'sent';
        p.status = 'discussing';
        ZFArrow.applyStatus(p); persist();
      });
    } catch (e) {}
  });

  window.ZFConvergeArrow = {
    create: create,
    restore: restorePairs,
    get pairs() { return window.ZFArrow.all().filter(function (p) { return p.kind === 'converge'; }); },
    getPairs: function () {
      var out = [];
      try {
        window.ZFArrow.all().forEach(function (p) {
          if (p.kind === 'converge' && p.el && p.el.isConnected) out.push({ srcId: String(p.srcId), tkId: String(p.dstId) });
        });
      } catch (e) {}
      return out;
    }
  };

  window.ZFConvergeArrow.gatherFor = function (srcId, opts) {
    /* 【服务器账本收口】找该源对话的收口箭头执行收口（保留原入口签名） */
    try {
      var list = window.ZFArrow.all().filter(function (p) { return p.kind === 'converge'; });
      for (var i = 0; i < list.length; i++) {
        var p = list[i];
        if (String(p.srcId) === String(srcId) && p.el && p.el.isConnected && p.phase === 'sent') {
          var ok = false;
          try { ok = onArrowClick(p, true); } catch (e) { ok = false; }
          return ok;
        }
      }
    } catch (e) {}
    return false;
  };

  /* 【返回（再分发）】phase=injected（已回收反转）的箭头 → 把源对话最新结论再分发给角色组。
     右侧队列 discuss 阶段「➡ 返回」按钮走这里，与点箭头本体 100% 等价 */
  window.ZFConvergeArrow.scatterFor = function (srcId, opts) {
    try {
      var list = window.ZFArrow.all().filter(function (p) { return p.kind === 'converge'; });
      for (var i = 0; i < list.length; i++) {
        var p = list[i];
        if (String(p.srcId) === String(srcId) && p.el && p.el.isConnected && p.phase === 'injected') {
          var ok = false;
          try { ok = onArrowClick(p, true); } catch (e) { ok = false; }
          return ok;
        }
      }
    } catch (e) {}
    return false;
  };
  /* 【修复·提前收口】成员完成事件 ≠ 全组完成：verify-arrow 每个成员答完都广播
     zf:crew-member-done，旧逻辑无条件 gatherFor → 任务未到回收时机就提前收口，
     回注源对话后再派发 → 「又派又收」乱象。此处加全员就绪守卫（与 detectConverge
     同判据：全员不在流式、基线存在且有实质新回答），不满足则不收口，等 detectConverge
     常规轮询放行。 */
  function allMembersDoneForGather(p) {
    if (p.status !== 'discussing' || p.phase !== 'sent') return false;
    var members = membersOf(p);
    if (!members.length) return false;
    var regIds = p.memberIds || [];
    if (regIds.length && members.length < regIds.length) return false; /* 有成员脱帧 → 未完成 */
    var all = true;
    members.forEach(function (m) {
      if (!all) return;
      if (m.isSending) { all = false; return; }
      if (p.memberCounts[m.id] == null) { all = false; return; }
      if (assistantCount(m) <= (p.memberCounts[m.id] || 0)) all = false;
      try { if (!lastAnswer(m) || !String(lastAnswer(m)).trim()) all = false; } catch (eLA) { all = false; }
    });
    return all && p._sentAt && (Date.now() - p._sentAt) > 3000;
  }
  document.addEventListener('zf:crew-member-done', function (ev) {
    try {
      var d = ev.detail || {};
      var sid = d.srcId;
      if (!sid) return;
      /* 守卫：只有全组成员都实质完成才允许触发收口 */
      var list = window.ZFArrow.all().filter(function (p) { return p.kind === 'converge' && String(p.srcId) === String(sid); });
      var ready = list.some(function (p) { return allMembersDoneForGather(p); });
      if (!ready) return;
      if (typeof window.ZFConvergeArrow.gatherFor === 'function') {
        try { window.ZFConvergeArrow.gatherFor(sid); } catch (eG) {}
      }
    } catch (e) {}
  });
  // [converge-arrow] v2 薄壳已加载（内核版）
})();
;
