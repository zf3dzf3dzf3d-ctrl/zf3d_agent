/* zf-app-gameasset.js —— i游戏素材 前端界面 v1（alpha 2026-12-05）
 * 窗口体由 ui.dockapps-gameasset 插件懒加载（window.ZFGameAsset.onOpen(body)）。
 * 数据源（配套插件 route.gameasset）：
 *   GET  /api/gameasset/list                     素材库列表（private/gameassets 代理）
 *   GET  /api/gameasset/file?rel=...             图片读
 *   POST /api/gameasset/generate {track:'local',prompt,steps,width,height,seed,negative}
 *   GET  /api/gameasset/status?job=xxx           本地生成任务轮询
 *   POST /api/gameasset/save {url:'/api/igen/image?rel=...',prompt,model}  云端产物收编
 *   GET  /api/gameasset/comfy                    ComfyUI(127.0.0.1:8188) 探测
 * 云端精绘轨复用 i模型生成：POST /api/igen/generate → GET /api/igen/status?prompt_id=
 * 三轨：本地 sd-turbo 草稿（免费快出图）/ 云端 i模型生成 精绘 / ComfyUI 高级工作流跳转。
 */
(function () {
  'use strict';

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  var S = { root: null, tab: 'gallery', items: [], pollTimer: null, cur: null, models: [] };

  /* ---------- 样式（注入一次） ---------- */
  function ensureStyle() {
    if (document.getElementById('zfga-style')) return;
    var st = document.createElement('style');
    st.id = 'zfga-style';
    st.textContent =
      '.zfga{background:#0f1115;color:#d8dae0;font:13px/1.5 "Segoe UI",sans-serif;display:flex;flex-direction:column;flex:1;min-width:0}' +
      '.zfga-bar{display:flex;align-items:center;gap:8px;padding:8px 12px;border-bottom:1px solid #23262e;flex-wrap:wrap}' +
      '.zfga-tab{padding:4px 14px;border-radius:14px;border:1px solid #2c2f38;background:transparent;color:#9aa0ab;cursor:pointer}' +
      '.zfga-tab.on{background:#2d6cdf;border-color:#2d6cdf;color:#fff}' +
      '.zfga-tag{font-size:12px;color:#8a909b}' +
      '.zfga-main{flex:1;overflow:auto;padding:10px 12px}' +
      '.zfga-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(120px,1fr));gap:10px}' +
      '.zfga-card{background:#171a21;border:1px solid #262a33;border-radius:8px;overflow:hidden;cursor:pointer;position:relative}' +
      '.zfga-card:hover{border-color:#3d6bd0}' +
      '.zfga-card img{width:100%;height:110px;object-fit:cover;display:block;background:#0a0c10}' +
      '.zfga-cap{padding:4px 6px;font-size:11px;color:#9aa0ab;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}' +
      '.zfga-badge{position:absolute;left:6px;top:6px;font-size:10px;padding:1px 6px;border-radius:8px;background:#0009}' +
      '.zfga-badge.local{color:#7fd88f}.zfga-badge.cloud{color:#79b8ff}' +
      '.zfga-empty{color:#6b7180;text-align:center;padding:40px 0}' +
      '.zfga-form{max-width:560px;display:flex;flex-direction:column;gap:8px}' +
      '.zfga-form label{font-size:12px;color:#9aa0ab}' +
      '.zfga-form textarea,.zfga-form input,.zfga-form select{background:#171a21;border:1px solid #2c2f38;color:#d8dae0;border-radius:6px;padding:6px 8px;width:100%;box-sizing:border-box}' +
      '.zfga-form textarea{min-height:64px;resize:vertical}' +
      '.zfga-row{display:flex;gap:8px}.zfga-row>div{flex:1}' +
      '.zfga-btn{padding:6px 18px;border-radius:6px;border:1px solid #2d6cdf;background:#2d6cdf;color:#fff;cursor:pointer}' +
      '.zfga-btn:disabled{opacity:.5;cursor:default}' +
      '.zfga-btn.gray{background:#2c2f38;border-color:#3a3f4a}' +
      '.zfga-msg{font-size:12px;color:#8a909b;min-height:18px;white-space:pre-wrap}' +
      '.zfga-viewer{position:fixed;inset:0;background:#000d;z-index:9999;display:none;align-items:center;justify-content:center}' +
      '.zfga-viewer.show{display:flex}' +
      '.zfga-viewer img{max-width:92vw;max-height:88vh;border-radius:6px}' +
      '.zfga-viewer .zfga-x{position:absolute;right:18px;top:14px;font-size:26px;color:#fff;cursor:pointer}';
    document.head.appendChild(st);
  }

  /* ---------- 主界面 ---------- */
  function build(root) {
    /* 【innerHTML豁免】面板骨架为纯静态字面量，无任何数据插值 */
    root.innerHTML =
      '<div class="zfga">' +
        '<div class="zfga-bar">' +
          '<button class="zfga-tab" data-tab="gallery">素材库</button>' +
          '<button class="zfga-tab" data-tab="gen">生成</button>' +
          '<span class="zfga-tag">本地sd-turbo草稿 · 云端i模型生成精绘 · ComfyUI工作流</span>' +
          '<span style="flex:1"></span>' +
          '<button class="zfga-btn gray" id="zfga-comfy" title="检测本机 127.0.0.1:8188">ComfyUI</button>' +
        '</div>' +
        '<div class="zfga-main" id="zfga-main"></div>' +
        '<div class="zfga-viewer" id="zfga-viewer"><span class="zfga-x">×</span><img alt=""></div>' +
      '</div>';
    root.querySelectorAll('.zfga-tab').forEach(function (b) {
      b.addEventListener('click', function () { switchTab(b.dataset.tab); });
    });
    var vx = root.querySelector('#zfga-viewer .zfga-x');
    vx.addEventListener('click', closeViewer);
    root.querySelector('#zfga-viewer img').addEventListener('click', closeViewer);
    root.querySelector('#zfga-comfy').addEventListener('click', openComfy);
  }

  function switchTab(tab) {
    S.tab = tab;
    S.root.querySelectorAll('.zfga-tab').forEach(function (b) {
      b.classList.toggle('on', b.dataset.tab === tab);
    });
    renderMain();
  }

  function renderMain() {
    var m = S.root.querySelector('#zfga-main');
    if (S.tab === 'gallery') renderGallery(m); else renderGen(m);
  }

  /* ---------- 素材库 ---------- */
  function renderGallery(m) {
    /* 【innerHTML豁免】纯静态字面量 */
    m.innerHTML = '<div class="zfga-empty">加载中…</div>';
    fetch('/api/gameasset/list').then(function (r) { return r.json(); }).then(function (j) {
      /* 【innerHTML豁免】j.err 经 esc() 剥毒 */
      if (!j.ok) { m.innerHTML = '<div class="zfga-empty">✗ ' + esc(j.err) + '</div>'; return; }
      S.items = j.items || [];
      if (!S.items.length) {
        /* 【innerHTML豁免】纯静态字面量 */
        m.innerHTML = '<div class="zfga-empty">素材库还是空的。到「生成」页用本地草稿轨或云端精绘轨出第一张图吧。</div>';
        return;
      }
      var g = document.createElement('div');
      g.className = 'zfga-grid';
      S.items.forEach(function (it) {
        var c = document.createElement('div');
        c.className = 'zfga-card';
        /* 【innerHTML豁免】track/prompt 经 esc()、文件路径经 encodeURIComponent 剥毒 */
        c.innerHTML =
          '<span class="zfga-badge ' + esc(it.track || '') + '">' + (it.track === 'cloud' ? '云端' : '本地') + '</span>' +
          '<img loading="lazy" src="/api/gameasset/file?rel=' + encodeURIComponent(it.file) + '" alt="">' +
          '<div class="zfga-cap" title="' + esc(it.prompt) + '">' + esc(it.prompt || it.name) + '</div>';
        c.addEventListener('click', function () { openViewer(it); });
        g.appendChild(c);
      });
      m.textContent = '';
      m.appendChild(g);
    }).catch(function (e) {
      /* 【innerHTML豁免】e 经 esc() 剥毒 */
      m.innerHTML = '<div class="zfga-empty">✗ 网络错误：' + esc(e) + '</div>';
    });
  }

  function openViewer(it) {
    var v = S.root.querySelector('#zfga-viewer');
    v.querySelector('img').src = '/api/gameasset/file?rel=' + encodeURIComponent(it.file);
    v.classList.add('show');
    S.cur = it;
  }
  function closeViewer() {
    var v = S.root.querySelector('#zfga-viewer');
    if (v) v.classList.remove('show');
  }

  /* ---------- 生成页 ---------- */
  function renderGen(m) {
    var opt = S.models.map(function (x) {
      return '<option value="' + esc(x.id) + '">' + esc(x.name || x.id) + '</option>';
    }).join('');
    /* 【innerHTML豁免】表单骨架为纯静态字面量；插值 opt 已在 esc() 内逐字段剥毒 */
    m.innerHTML =
      '<div class="zfga-form">' +
        '<label>画面描述（prompt，英文效果更佳）</label>' +
        '<textarea id="zfga-prompt" placeholder="例：2D game asset, pixel art sword, white background"></textarea>' +
        '<label>生成轨道</label>' +
        '<div class="zfga-row">' +
          '<div><select id="zfga-track">' +
            '<option value="local">本地 sd-turbo 草稿（免费，几秒~1分钟）</option>' +
            '<option value="cloud">云端 i模型生成 精绘（走模型计费）</option>' +
          '</select></div>' +
        '</div>' +
        '<div id="zfga-local-opts">' +
          '<div class="zfga-row">' +
            '<div><label>步数(1~8)</label><input id="zfga-steps" type="number" min="1" max="8" value="4"></div>' +
            '<div><label>尺寸</label><select id="zfga-size">' +
              '<option value="512x512">512×512</option><option value="512x768">512×768</option><option value="768x512">768×512</option>' +
            '</select></div>' +
            '<div><label>种子(0=随机)</label><input id="zfga-seed" type="number" value="0"></div>' +
          '</div>' +
          '<label>负面词（可选）</label><input id="zfga-neg" placeholder="blurry, low quality">' +
        '</div>' +
        '<div id="zfga-cloud-opts" style="display:none">' +
          '<div class="zfga-row">' +
            '<div><label>模型</label><select id="zfga-model">' + (opt || '<option value="">加载中…</option>') + '</select></div>' +
            '<div><label>步数</label><input id="zfga-csteps" type="number" min="1" max="50" value="20"></div>' +
            '<div><label>种子(0=随机)</label><input id="zfga-cseed" type="number" value="0"></div>' +
          '</div>' +
        '</div>' +
        '<div class="zfga-row">' +
          '<button class="zfga-btn" id="zfga-go">生成</button>' +
          '<span class="zfga-msg" id="zfga-msg"></span>' +
        '</div>' +
      '</div>';
    S.root.querySelector('#zfga-track').addEventListener('change', function () {
      var t = this.value;
      S.root.querySelector('#zfga-local-opts').style.display = t === 'local' ? '' : 'none';
      S.root.querySelector('#zfga-cloud-opts').style.display = t === 'cloud' ? '' : 'none';
    });
    S.root.querySelector('#zfga-go').addEventListener('click', doGenerate);
    if (!S.models.length) loadModels();
  }

  function loadModels() {
    fetch('/api/igen/models').then(function (r) { return r.json(); }).then(function (j) {
      if (!j.ok) return;
      S.models = j.models || j.list || [];
      var sel = S.root && S.root.querySelector('#zfga-model');
      if (sel && S.models.length) {
        /* 【innerHTML豁免】id/name 经 esc() 剥毒 */
        sel.innerHTML = S.models.map(function (x) {
          return '<option value="' + esc(x.id) + '">' + esc(x.name || x.id) + '</option>';
        }).join('');
      }
    }).catch(function () {});
  }

  function setMsg(t, isErr) {
    var el = S.root && S.root.querySelector('#zfga-msg');
    if (el) { el.textContent = t || ''; el.style.color = isErr ? '#f88' : '#8a909b'; }
  }

  function stopPoll() {
    if (S.pollTimer) { clearInterval(S.pollTimer); S.pollTimer = null; }
  }

  function doGenerate() {
    var prompt = (S.root.querySelector('#zfga-prompt').value || '').trim();
    if (!prompt) { setMsg('请先写画面描述', true); return; }
    var track = S.root.querySelector('#zfga-track').value;
    var btn = S.root.querySelector('#zfga-go');
    btn.disabled = true;
    stopPoll();
    if (track === 'local') {
      var size = (S.root.querySelector('#zfga-size').value || '512x512').split('x');
      fetch('/api/gameasset/generate', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          track: 'local', prompt: prompt,
          steps: parseInt(S.root.querySelector('#zfga-steps').value, 10) || 4,
          width: parseInt(size[0], 10), height: parseInt(size[1], 10),
          seed: parseInt(S.root.querySelector('#zfga-seed').value, 10) || 0,
          negative: S.root.querySelector('#zfga-neg').value
        })
      }).then(function (r) { return r.json(); }).then(function (j) {
        if (!j.ok) { setMsg('✗ ' + (j.err || '提交失败'), true); btn.disabled = false; return; }
        setMsg('本地生成中（首次加载模型约需 1~2 分钟）…');
        pollLocal(j.job, btn);
      }).catch(function (e) { setMsg('✗ ' + e, true); btn.disabled = false; });
    } else {
      var payload = {
        prompt: prompt,
        steps: parseInt(S.root.querySelector('#zfga-csteps').value, 10) || 20,
        seed: parseInt(S.root.querySelector('#zfga-cseed').value, 10) || 0
      };
      var mv = S.root.querySelector('#zfga-model');
      if (mv && mv.value) payload.model = mv.value;
      fetch('/api/igen/generate', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }).then(function (r) { return r.json(); }).then(function (j) {
        if (!j.ok || !j.prompt_id) { setMsg('✗ ' + (j.err || '提交失败'), true); btn.disabled = false; return; }
        setMsg('云端生成中…');
        pollCloud(j.prompt_id, btn, payload);
      }).catch(function (e) { setMsg('✗ ' + e, true); btn.disabled = false; });
    }
  }

  function pollLocal(job, btn) {
    var n = 0;
    S.pollTimer = setInterval(function () {
      if (++n > 300) { stopPoll(); setMsg('✗ 轮询超时（任务可能仍在后台）', true); btn.disabled = false; return; }
      fetch('/api/gameasset/status?job=' + encodeURIComponent(job)).then(function (r) { return r.json(); }).then(function (j) {
        if (!j.ok) return;
        if (j.status === 'done') {
          stopPoll(); btn.disabled = false;
          setMsg('✓ 本地生成完成（' + (j.seconds || '?') + 's），已入素材库');
          switchTab('gallery');
        } else if (j.status === 'error') {
          stopPoll(); btn.disabled = false;
          setMsg('✗ 本地生成失败：' + (j.err || '未知'), true);
        }
      }).catch(function () {});
    }, 2000);
  }

  function pollCloud(pid, btn, payload) {
    var n = 0;
    S.pollTimer = setInterval(function () {
      if (++n > 300) { stopPoll(); setMsg('✗ 轮询超时', true); btn.disabled = false; return; }
      fetch('/api/igen/status?prompt_id=' + encodeURIComponent(pid)).then(function (r) { return r.json(); }).then(function (j) {
        if (j.ok && j.done && j.file) {
          stopPoll();
          setMsg('云端图已出，收编入素材库…');
          fetch('/api/gameasset/save', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ url: '/api/igen/image?rel=' + encodeURIComponent(j.file), prompt: payload.prompt, model: payload.model || '' })
          }).then(function (r) { return r.json(); }).then(function (sv) {
            btn.disabled = false;
            if (sv.ok) { setMsg('✓ 云端精绘完成，已入素材库'); switchTab('gallery'); }
            else setMsg('△ 生成完成但收编失败：' + (sv.err || '?'), true);
          }).catch(function (e) { btn.disabled = false; setMsg('△ 收编失败：' + e, true); });
        } else if (j.ok && j.err) {
          stopPoll(); btn.disabled = false; setMsg('✗ ' + j.err, true);
        }
      }).catch(function () {});
    }, 2000);
  }

  /* ---------- ComfyUI ---------- */
  function openComfy() {
    var btn = S.root.querySelector('#zfga-comfy');
    btn.disabled = true; btn.textContent = '探测中…';
    fetch('/api/gameasset/comfy').then(function (r) { return r.json(); }).then(function (j) {
      btn.disabled = false; btn.textContent = 'ComfyUI';
      if (j.ok && j.running) {
        window.open(j.url, '_blank');
        setMsg('✓ ComfyUI 在线，已新窗打开');
      } else {
        setMsg('✗ 本机 8188 未检测到 ComfyUI 在运行（先启动 ComfyUI 再点）', true);
      }
    }).catch(function () { btn.disabled = false; btn.textContent = 'ComfyUI'; setMsg('✗ 探测失败', true); });
  }

  /* ---------- 生命周期 ---------- */
  function onKey(e) { if (e.key === 'Escape') closeViewer(); }

  window.ZFGameAsset = {
    onOpen: function (body) {
      ensureStyle();
      if (!body.dataset.zfgaBuilt) {
        body.dataset.zfgaBuilt = '1';
        S.root = body;
        build(body);
        document.addEventListener('keydown', onKey);
      }
      switchTab(S.tab === 'gen' ? 'gen' : 'gallery');
    },
    onClose: function () {
      stopPoll();
      closeViewer();
      document.removeEventListener('keydown', onKey);
    }
  };
})();
