
/* 自研对话框 shim 已抽取至公共 zf-dialog-shim.js（S4 去重 2026-11-22），本文件不再重复注入 */

/* =====================================================================
 * model-config-rewrite.js - Settings model configuration panel
 * Model types are stored in the existing models API through modelType.
 * Only language models participate in the conversational model picker.
 * ===================================================================== */
(function (global) {
  'use strict';

  var SCOPE = '[模型配置]';
  var TYPES = [
    { id: 'language', label: '语言' },
    { id: 'embedding', label: '向量化' },
    { id: 'vision', label: '图片' },
    { id: 'video', label: '视频' },
    { id: 'types_vision', label: '识图' },
    { id: 'speech', label: '语音' },
    { id: 'model3d', label: '3D' }
  ];

  // ===== 分类可见性（眼睛开关）：语言分类不可关闭，其余分类关闭后全站隐藏 =====
  // 持久化在 UserSettings['mcHiddenTypes']；关闭的分类在设置面板、
  // 对话框模型选择器分类栏、快捷创建中同步隐藏
  var hiddenTypes = [];
  function loadHiddenTypes() {
    try {
      var v = (global.UserSettings && UserSettings.get) ? UserSettings.get('mcHiddenTypes', null) : null;
      hiddenTypes = Array.isArray(v) ? v : [];
    } catch (e) { hiddenTypes = []; }
  }
  function saveHiddenTypes() {
    try { if (global.UserSettings && UserSettings.set) UserSettings.set('mcHiddenTypes', hiddenTypes); } catch (e) {}
    try { document.dispatchEvent(new CustomEvent('mc-type-visibility-changed', { detail: { hidden: hiddenTypes.slice() } })); } catch (e) {}
  }
  function typeHidden(id) { return id !== 'language' && hiddenTypes.indexOf(id) > -1; }
  function toggleType(id) {
    if (id === 'language') return;
    var i = hiddenTypes.indexOf(id);
    if (i > -1) hiddenTypes.splice(i, 1); else hiddenTypes.push(id);
    saveHiddenTypes();
  }
  // 全站统一入口：其他模块（对话框选择器 / 快捷创建）通过它查询分类是否被隐藏
  global.McTypeVisibility = {
    isHidden: typeHidden,
    hidden: function () { return hiddenTypes.slice(); }
  };
  loadHiddenTypes();
  // Each category owns its own filtered configuration list in the panel.
  // Model type remains persisted on the model record as `modelType`.
  var ARK_BASE = 'https://ark.cn-beijing.volces.com/api/plan/v3';
  var PRESETS = {
    language: { name: '', endpoint: ARK_BASE + '/chat/completions', modelId: '', provider: 'ark' },
    embedding: { name: '火山方舟向量化', endpoint: ARK_BASE, modelId: 'doubao-embedding-vision', provider: 'ark' },
    vision: { name: '火山方舟视觉', endpoint: ARK_BASE + '/images/generations', modelId: 'doubao-seedream-5.0-lite', provider: 'ark' },
    video: { name: '火山方舟视频', endpoint: ARK_BASE + '/contents/generations/tasks', modelId: 'doubao-seedance-2.0', provider: 'ark' },
    speech: { name: '火山方舟语音', endpoint: 'https://openspeech.bytedance.com/api/v3/plan/tts/unidirectional', modelId: 'seed-tts-2.0', provider: 'ark' },
    model3d: { name: 'Tripo 3D 生成', endpoint: 'https://openapi.tripo3d.com/v3/generation/text-to-model', modelId: 'v3.1-20260211', provider: 'tripo' }
  };
  // 3D 服务商预设（面板内可分别新建配置，各填各家的 API Key）
  var MODEL3D_PROVIDERS = [
    { id: 'tripo', name: 'Tripo 3D 生成', endpoint: 'https://openapi.tripo3d.com/v3/generation/text-to-model', modelId: 'v3.1-20260211', desc: '性价比高，注册 tripo3d.ai 申请 Key' },
    { id: 'meshy', name: 'Meshy 3D 生成', endpoint: 'https://api.meshy.ai/openapi/v2/text-to-3d', modelId: 'meshy-5', desc: '免费额度友好，注册 meshy.ai 申请 Key' },
    { id: 'rodin', name: 'Rodin 3D 生成', endpoint: 'https://api.hyper3d.com/api/v2/rodin', modelId: 'rodin-v2', desc: '雕刻级高精度，注册 hyper3d.ai 申请 Key' },
    { id: 'hunyuan', name: 'Hunyuan3D 生成', endpoint: 'https://hunyuan.tencentcloudapi.com', modelId: 'hunyuan3d-v2', desc: '腾讯云按量计费，Key 填 SecretId:SecretKey' }
  ];
  var SPEECH_MODELS = ['seed-tts-2.0', 'volc.seedasr.sauc.duration'];
  var MODEL3D_MODELS = [
    { id: 'tripo|v3.1-20260211', label: 'Tripo H3.1（推荐）' },
    { id: 'tripo|v2.5-20250923', label: 'Tripo v2.5' },
    { id: 'tripo|v2.5-sketch-20250612', label: 'Tripo Sketch（草图转3D）' },
    { id: 'tripo|v1.4-20240625', label: 'Tripo v1.4（旧版稳定）' },
    { id: 'tripo|latest', label: 'Tripo latest' },
    { id: 'meshy|meshy-5', label: 'Meshy-5（图生/文生3D）' },
    { id: 'meshy|meshy-4', label: 'Meshy-4（旧版稳定）' },
    { id: 'meshy|meshy-2-turbo', label: 'Meshy Turbo（快速预览）' },
    { id: 'rodin|rodin-v2', label: 'Rodin v2（雕刻级精度）' },
    { id: 'rodin|rodin-detail', label: 'Rodin Detail（细节增强）' },
    { id: 'hunyuan|hunyuan3d-v2', label: '混元3D v2（腾讯云按量计费）' }
  ];
  var activeType = 'language';
  var editingId = null;
  var focusId = null;         // 【v6.2 焦点式布局】当前分类下选中的模型配置 id（null=尚未选中，自动选第一个）
  var addMode = false;        // 【v6.2 焦点式布局】true=焦点区显示「添加模型」空表单
  var editingModelIds = [];   // 新建（未保存）编辑器会话内的临时模型 ID 列表
  var listCache = [];
  var mountedRoot = null;
  var searchQuery = '';       // 低调搜索框当前词（跨分类过滤名称/模型ID/接口地址）
  var activeGroup = '全部';   // 【v6 分组标签】当前分类下的模型标题分组（智谱/火山方舟/…），'全部'=不分组

  // 朱峰官方线路判定（模块级）：groupsForType/ensureGroupTitles 会在 renderList 内被调用，
  // 但此前 isZfOfficial 只在 renderList 里以局部 var 定义 → 这两个辅助函数一调用就 ReferenceError，
  // renderList 整体中断于分类计数更新之前，所有分类 tab 计数永远停在初始 "0"（2026-12-05 修复：提升为模块级）
  function isZfOfficial(m) { return !!(m && (m.zfManaged || m.zfPinned || m.zfLine || m.keyRef === 'zf_token')); } // 朱峰官方线路：锁定不可编辑（但仍展示，visible:false 才隐藏）

  // ---------- 【v6 分组标签】按「模型标题」给当前分类的模型分组 ----------
  // 分组来源：优先用模型自带 title 字段；老数据没有 title 时从名称启发式提取
  //（已知服务商名直接识别，否则取名称首个词），并在 renderList 时回写 m.title 一次性固化。
  var KNOWN_PROVIDERS = ['智谱', '火山方舟', '火山', '豆包', 'DeepSeek', 'kimi', 'moonshot', '通义', 'qwen', '千问', 'gemini', 'openai', 'claude', '硅基流动', 'siliconflow', 'grok', 'ollama', 'openrouter', 'tripo', 'meshy', 'rodin', '混元', 'hunyuan'];
  function providerNameOf(name) {
    var n = String(name || '').toLowerCase();
    for (var i = 0; i < KNOWN_PROVIDERS.length; i++) {
      if (n.indexOf(String(KNOWN_PROVIDERS[i]).toLowerCase()) > -1) return KNOWN_PROVIDERS[i];
    }
    return null;
  }
  function groupTitleOf(m) {
    if (m.title && String(m.title).trim()) return String(m.title).trim();
    var p = providerNameOf(m.name);
    if (p) return p;
    var n = String(m.name || '').trim();
    // 无已知服务商名：取名称首个词（中文取前几字，英文取首个 - _ 空格 前的段）作为分组
    var zh = n.match(/^[\u4e00-\u9fff]{1,4}/);
    if (zh) return zh[0];
    var en = n.split(/[\s\-_·]/)[0];
    return en || '未分组';
  }
  // 分组名列表（按 Models.list 顺序去重，首项恒为「全部」）
  function groupsForType(type) {
    var out = ['全部'];
    listCache.forEach(function (m) {
      if (modelType(m) !== type) return;
      if (isZfOfficial(m) || m.isOfficial) return;
      var g = groupTitleOf(m);
      if (g && out.indexOf(g) < 0) out.push(g);
    });
    return out;
  }
  // 把启发式提取的分组名回写为持久 title 字段（Models.update 全字段透传并持久化，见 models.js）
  function ensureGroupTitles(type) {
    if (!global.Models || typeof global.Models.update !== 'function') return;
    listCache.forEach(function (m) {
      if (modelType(m) !== type) return;
      if (isZfOfficial(m) || m.isOfficial) return;
      var g = groupTitleOf(m);
      if (g && m.title !== g) global.Models.update(m.id, { title: g });
    });
  }

  function $(sel, root) { return (root || document).querySelector(sel); }
  function esc(s) { return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;'); }
  function toast(msg, type) {
    var kind = type || 'success';
    if (global.toast) { try { global.toast(msg, kind); return; } catch (e) {} }
    // 兜底：项目未注册全局 toast 时，用 ToastStack 自绘提示条（否则用户看不到任何反馈）
    if (global.ToastStack && typeof global.ToastStack.show === 'function') {
      try {
        var colors = {
          success: ['#e8f7ee', '#1a7f4b', '#2ecc71'],
          error:   ['#fdeaea', '#a12622', '#e74c3c'],
          info:    ['#eaf2fd', '#1d5fbf', '#3b82f6']
        }[kind] || ['#eee', '#333', '#666'];
        var el = document.createElement('div');
        el.textContent = SCOPE + ' ' + msg;
        el.style.cssText =
          'padding:10px 16px;border-radius:8px;font-size:13px;line-height:1.5;' +
          'max-width:380px;word-break:break-all;box-shadow:0 4px 16px rgba(0,0,0,.18);' +
          'background:' + colors[0] + ';color:' + colors[1] + ';' +
          'border-left:4px solid ' + colors[2] + ';';
        global.ToastStack.show(el, kind === 'error' ? 5000 : 3000);
        return;
      } catch (e) {}
    }
    (kind === 'error' ? console.error : console.log)(SCOPE, msg);
  }  function modelType(model) { return model.modelType || 'language'; }
  function typeLabel(type) { var item = TYPES.find(function (x) { return x.id === type; }); return item ? item.label : type; }
  function modelIdsForType(type) {
    var items = listCache.filter(function (model) {
      return modelType(model) === type;
    });
    var ids = [];
    items.forEach(function (model) {
      var values = Array.isArray(model.modelIdOptions) ? model.modelIdOptions : [];
      values.concat([model.modelId]).forEach(function (value) {
        value = String(value || '').trim();
        if (value && ids.indexOf(value) < 0) ids.push(value);
      });
    });
    return ids;
  }
  // ---------- 【v6.1 JSON 自动匹配导入】粘贴别人分享的模型 JSON，一键识别字段建配置 ----------
  // 兼容多种常见分享格式：单对象 / {list:[…]} / {models:[…]} / 裸数组 / openai sdk 嵌套形状；
  // 密钥字段自动映射（apiKey/api_key/key），endpoint 自动补 https:// 与 /v1/chat/completions，
  // 模型 ID 自动聚合成 主ID + modelIdOptions。
  function _pick(obj, keys) {
    for (var i = 0; i < keys.length; i++) {
      var k = keys[i];
      if (obj[k] !== undefined && obj[k] !== null && String(obj[k]).trim() !== '') return obj[k];
    }
    return '';
  }
  function parseModelJSON(text) {
    var raw = String(text || '').trim();
    if (!raw) return { ok: false, error: '内容为空' };
    // 容错：允许用户带 ```json 围栏 / 前后说明文字，自动截取第一个 { 或 [ 到最后一个 } 或 ]
    var s = raw.indexOf('{'), a = raw.indexOf('[');
    var start = (s === -1) ? a : (a === -1 ? s : Math.min(s, a));
    if (start === -1) return { ok: false, error: '未找到 JSON 内容' };
    var e1 = raw.lastIndexOf('}'), e2 = raw.lastIndexOf(']');
    var end = Math.max(e1, e2);
    if (end <= start) return { ok: false, error: 'JSON 不完整' };
    var data;
    try { data = JSON.parse(raw.slice(start, end + 1)); } catch (err) { return { ok: false, error: 'JSON 解析失败：' + err.message }; }
    var arr = Array.isArray(data) ? data : (Array.isArray(data.list) ? data.list : (Array.isArray(data.models) ? data.models : [data]));
    var out = [];
    arr.forEach(function (item) {
      if (!item || typeof item !== 'object' || Array.isArray(item)) return;
      // openai sdk 嵌套形状拉平：{provider:{baseUrl,apiKey}, model:{id}}
      if (item.provider && typeof item.provider === 'object' && !Array.isArray(item.provider)) {
        item.baseUrl = item.baseUrl || item.provider.baseUrl || '';
        item.apiKey = item.apiKey || item.provider.apiKey || '';
        if (!item.title && item.provider.name) item.title = item.provider.name;
      }
      if (item.model && typeof item.model === 'object' && !Array.isArray(item.model)) {
        item.modelId = item.modelId || item.model.id || '';
      }
      var name = String(_pick(item, ['name', 'title', 'label']) || '').trim();
      var endpoint = String(_pick(item, ['endpoint', 'baseUrl', 'base_url', 'url', 'apiBase', 'api_base']) || '').trim();
      var apiKey = String(_pick(item, ['apiKey', 'api_key', 'key']) || '').trim();
      var modelId = String(_pick(item, ['modelId', 'model', 'model_id', 'resourceId', 'resource_id']) || '').trim();
      var officialUrl = String(_pick(item, ['officialUrl', 'official_url', 'official', 'website', 'homepage']) || '').trim();
      var title = String(_pick(item, ['title', 'providerName', 'group']) || '').trim();
      if (!name && endpoint) name = '导入模型';
      if (!name) return;
      // endpoint 规范化：补 https://；裸域名补 /v1/chat/completions；已带 /v1 结尾的补 /chat/completions；
      // 其他显式路径（azure/gemini 风格等）尊重原样不猜
      if (endpoint && !/^https?:\/\//i.test(endpoint)) endpoint = 'https://' + endpoint;
      if (endpoint && !/\/[a-z]/i.test(String(endpoint).replace(/^https?:\/\//i, ''))) {
        endpoint = String(endpoint).replace(/\/+$/, '') + '/v1/chat/completions';
      } else if (endpoint && /\/v1\/?$/i.test(endpoint)) {
        endpoint = String(endpoint).replace(/\/+$/, '') + '/chat/completions';
      }
      if (!endpoint || !modelId) return;  // 名称必填 + 接口/模型ID缺一不可；字段不全条目计入 skipBroken
      var ids = [modelId].concat(Array.isArray(item.modelIdOptions) ? item.modelIdOptions : []);
      var seen = {};
      ids = ids.filter(function (v) { v = String(v || '').trim(); if (!v || seen[v]) return false; seen[v] = true; return true; });
      out.push({ name: name, title: title || groupTitleOf({ name: name }), endpoint: endpoint, baseUrl: endpoint, officialUrl: officialUrl, apiKey: apiKey, modelId: ids[0], modelIdOptions: ids.slice(1), provider: 'ark', modelType: 'language', visible: true, imported: true });
    });
    if (!out.length) return { ok: false, error: '未识别出有效模型（需含 名称+接口地址+模型ID）' };
    return { ok: true, list: out };
  }
  function importModelJSON(text) {
    var parsed = parseModelJSON(text);
    if (!parsed.ok) { toast('导入失败：' + parsed.error, 'error'); return; }
    var skipSame = 0, added = 0;
    var chain = Promise.resolve();
    parsed.list.forEach(function (item) {
      chain = chain.then(function () {
        // 去重：同分类同接口同模型ID已存在 → 跳过，避免重复导入堆积
        var dup = listCache.filter(function (m) {
          return modelType(m) === item.modelType && String(m.endpoint || m.baseUrl || '') === item.endpoint && String(m.modelId || '') === item.modelId;
        })[0];
        if (dup) { skipSame++; return Promise.resolve(); }
        return Promise.resolve(global.Models.add(item)).then(function (r) {
          if (r && r.ok) added++;
        });
      });
    });
    chain.then(function () {
      return refresh();
    }).then(function () {
      renderList();
      var parts = ['✓ 导入完成：新增 ' + added + ' 个模型'];
      if (skipSame) parts.push('跳过重复 ' + skipSame + ' 个');
      toast(parts.join('，'));
    }).catch(function (err) { toast('导入出错：' + (err && err.message || err), 'error'); });
  }
  function openImportDialog() {
    // 自建轻量导入浮层（不依赖 ConfirmDialog 多行能力）：粘贴 JSON → 实时识别预览 → 一键导入
    var old = document.getElementById('mc-import-mask');
    if (old) old.remove();
    var light = (document.documentElement.getAttribute('data-theme') === 'light');
    var mask = document.createElement('div');
    mask.id = 'mc-import-mask';
    mask.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.45);z-index:100000;display:flex;align-items:center;justify-content:center;';
    var box = document.createElement('div');
    box.style.cssText = light
      ? 'width:min(560px,92vw);background:#fff;color:#1d2b3a;border:1px solid #c9d4dd;border-radius:10px;padding:16px;box-shadow:0 8px 32px rgba(0,0,0,.18);'
      : 'width:min(560px,92vw);background:#151b22;color:#e6eef7;border:1px solid #35414d;border-radius:10px;padding:16px;box-shadow:0 8px 32px rgba(0,0,0,.4);';
    box.innerHTML =
      '<div style="font-size:14px;font-weight:600;margin-bottom:6px;">粘贴 JSON 自动匹配导入</div>' +
      '<div style="font-size:12px;opacity:.75;margin-bottom:8px;">支持单模型对象、{list:[…]}、裸数组，自动识别 名称/接口地址/模型ID/API Key 等字段；同接口同模型ID的重复项自动跳过。他人分享的配置直接粘贴进来即可。</div>' +
      '<textarea id="mc-import-text" placeholder="例如：{&quot;name&quot;:&quot;智谱 GLM&quot;,&quot;endpoint&quot;:&quot;https://open.bigmodel.cn/api/paas/v4/chat/completions&quot;,&quot;modelId&quot;:&quot;glm-5&quot;,&quot;apiKey&quot;:&quot;填你的Key&quot;}" style="width:100%;height:180px;resize:vertical;font-family:Consolas,monospace;font-size:12px;background:rgba(127,127,127,.08);color:inherit;border:1px solid rgba(127,127,127,.35);border-radius:6px;padding:8px;box-sizing:border-box;"></textarea>' +
      '<div id="mc-import-preview" style="font-size:12px;margin:8px 0;min-height:18px;opacity:.85;"></div>' +
      '<div style="display:flex;justify-content:flex-end;gap:8px;">' +
      '<button id="mc-import-cancel" type="button" style="padding:6px 14px;border-radius:6px;border:1px solid rgba(127,127,127,.4);background:transparent;color:inherit;cursor:pointer;">取消</button>' +
      '<button id="mc-import-ok" type="button" style="padding:6px 14px;border-radius:6px;border:none;background:#1890ff;color:#fff;cursor:pointer;">自动匹配并导入</button></div>';
    mask.appendChild(box);
    document.body.appendChild(mask);
    var ta = box.querySelector('#mc-import-text');
    var prev = box.querySelector('#mc-import-preview');
    ta.addEventListener('input', function () {
      var r = parseModelJSON(ta.value);
      prev.textContent = r.ok
        ? ('已识别 ' + r.list.length + ' 个模型：' + r.list.slice(0, 6).map(function (x) { return x.name; }).join('、') + (r.list.length > 6 ? ' 等' : ''))
        : (ta.value.trim() ? ('待识别：' + r.error) : '');
    });
    box.querySelector('#mc-import-cancel').addEventListener('click', function () { mask.remove(); });
    mask.addEventListener('click', function (e) { if (e.target === mask) mask.remove(); });
    box.querySelector('#mc-import-ok').addEventListener('click', function () {
      var v = ta.value;
      mask.remove();
      importModelJSON(v);
    });
    setTimeout(function () { try { ta.focus(); } catch (e) {} }, 50);
  }
  // 【2026-12-06 用户令】原 maskKey() 已删除：唯一调用点「密钥 ****」掩码文本按用户要求移除

  function mount(container) {
    if (!container) return;
    mountedRoot = container;
    container.innerHTML = renderShell();
    // Bind immediately so the panel remains usable while configuration loads.
    // 防重复绑定：同一容器多次 mount 时跳过，避免 click 监听叠加（眼睛按钮点击两次互相抵消、看似无反应）。
    if (container._mcEventsBound) { renderList(container); refresh(container).catch(function () { renderList(container); }); return; }
    container._mcEventsBound = true;
    bind(container);
    // Models.load() may already have completed during app startup. Render that
    // in-memory data immediately so opening settings never shows stale zeroes.
    renderList(container);
    refresh(container).catch(function (error) {
      console.error(SCOPE, '加载模型配置失败:', error);
      var listEl = $('[data-mc-list]', container);
      if (listEl) listEl.innerHTML = '<div class="mc-empty">模型配置加载失败，请检查服务是否已启动。</div>';
      renderList(container);
    });
  }

  function renderShell() {
    // 【v6.3 焦点式布局】顺序：分类tabs → 搜索（紧贴分类行）→ 标题行（最左「＋添加模型」）→ 隐藏分类恢复条 → 焦点配置区
    // 【v6.3 去冗余】①搜索框从列表上方上移到分类 tabs 下（先选分类再过滤更顺）；②去掉分类说明条（纯说明文字，冗余）
    return [
      '<div class="mc-wrap" data-mc-wrap>',
      '  <nav class="mc-category-menu" aria-label="模型分类">',
      '    <div class="mc-type-tabs" role="tablist" aria-label="模型分类"></div>',
      '  </nav>',
      '  <div class="mc-toolbar"><div class="mc-toolbar-left"><input type="text" class="mc-quiet-search" data-mc-search placeholder="搜索模型：名称 / 模型 ID / 接口地址…" autocomplete="off" spellcheck="false" aria-label="搜索模型" value="' + esc(searchQuery) + '" /></div><div class="mc-toolbar-right"></div></div>',
      '  <div class="mc-title-bar" data-mc-title-bar role="tablist" aria-label="模型列表"></div>',
      '  <div class="mc-type-hidden" data-mc-type-hidden style="display:none"></div>',
      '  <div class="mc-list" id="mc-model-list" data-mc-list role="tabpanel"></div>',
      '  <div class="mc-edit-panel" data-mc-edit hidden><div class="mc-edit-inner">',
      '    <h3 data-mc-edit-title>添加配置</h3>',
      '    <form class="mc-form" onsubmit="return false;">',
      '      <label>模型类型 <span class="mc-req">*</span><select data-mc-field="modelType">' + TYPES.map(function (item) { return '<option value="' + item.id + '">' + item.label + '</option>'; }).join('') + '</select></label>',
      '      <label>名称 <span class="mc-req">*</span><input type="text" data-mc-field="name" placeholder="例如：火山方舟向量化" /></label>',
      '      <label>接口地址 <span class="mc-req">*</span><input type="text" data-mc-field="endpoint" placeholder="https://..." autocomplete="url" /></label>',
      '      <label>官网地址<input type="url" data-mc-field="officialUrl" placeholder="https://..." autocomplete="url" /></label>',
      '      <label>API Key<div class="mc-key-row"><input type="password" data-mc-field="apiKey" placeholder="请输入火山方舟 API Key" autocomplete="off"><button class="mc-eye-btn" type="button" data-mc-key-toggle title="显示/隐藏" aria-label="显示或隐藏 API Key">👁</button></div></label>',
      '      <label>模型 / Resource-Id <span class="mc-req">*</span><div class="mc-key-row"><select data-mc-field="modelId" style="flex:1;min-width:0;"><option value="">请选择模型 ID</option></select><button class="mc-eye-btn" type="button" data-mc-id-add title="添加模型 ID" aria-label="添加模型 ID">＋</button><button class="mc-eye-btn" type="button" data-mc-id-del title="删除当前选中的模型 ID" aria-label="删除模型 ID">－</button></div></label>',
      '      <label class="mc-language-only">思考强度<select data-mc-field="reasoningEffort"></select></label>',
      '    <div class="mc-edit-actions"><span class="mc-edit-spacer"></span><button class="mc-btn mc-btn-ghost" type="button" data-mc-cancel>取消</button><button class="mc-btn mc-btn-primary" type="button" data-mc-save>保存修改</button></div>',
      '    </form>',
      '  </div></div>',
      '</div>'
    ].join('\n');
  }

  function refresh(root) {
    var render = function () { renderList(root || mountedRoot); };
    if (global.Models && typeof global.Models.load === 'function') return global.Models.load().then(render);
    return Promise.resolve(render());
  }

  // 分类 tab 行单独渲染：眼睛开关后由 renderList 同步重建，实现"点完立刻见效"，
  // 而不必等关闭再打开设置面板（renderShell 只在 mount 时执行一次）
  function renderTabs(root) {
    var tabsEl = root ? $('.mc-type-tabs', root) : null;
    if (!tabsEl) return;
    tabsEl.innerHTML = TYPES.filter(function (item) { return item.id === 'language' || hiddenTypes.indexOf(item.id) < 0; }).map(function (item) { var eye = item.id === 'language' ? '' : '<span class="mc-type-eye" data-mc-eye="' + item.id + '" title="隐藏该分类（对话框/右键菜单同步隐藏，可从下方恢复）">👁</span>'; return '<button class="mc-type-tab" type="button" data-mc-type="' + item.id + '" role="tab" aria-selected="false" aria-controls="mc-model-list"><strong>' + item.label + '</strong><span class="mc-type-total" data-mc-type-total="' + item.id + '">0</span>' + eye + '</button>'; }).join('');
  }

  function renderList(root) {
    root = root || mountedRoot;
    renderTabs(root);
    listCache = global.Models && Array.isArray(global.Models.list) ? global.Models.list : [];
    // 当前分类若已被眼睛隐藏，回落到语言分类（防止激活中的 tab 不可见）
    if (typeHidden(activeType)) { activeType = 'language'; }
    // 朱峰官方线路判定用模块级 isZfOfficial（原此处局部 var 定义曾导致 groupsForType/ensureGroupTitles 引用未定义而崩溃）
    var items = listCache.filter(function (model) {
      // 【下线保护】zf-builtin（朱峰大模型·免配置）已下线，不再注入设置面板：
      // 后端已过滤，但 Models 后端失败时会降级读 localStorage 旧缓存，这里再硬排除一道
      if (model && (model.id === 'zf-builtin' || model.name === 'zf-builtin' || model.provider === 'zhufeng' && model.noKeyRequired === true && !model.zfManaged)) return false;
      // 【v5.2.5】设置面板只显示本地可配置模型：朱峰官方线路（isOfficial/zfPinned/zfLine）
      // 不在设置面板出现（不可配置），但仍保留在新建对话框面板与模型下拉列表中。
      if (isZfOfficial(model) || (model && model.isOfficial === true)) return false;
      // 【v5.4.6】visible:false 不再从设置面板过滤——这里是要进行配置的地方，
      // 隐藏后仍必须显示出来，否则用户无处恢复可见性（仅对话选择器等处隐藏）
      return modelType(model) === activeType;
    });
    // 【低调搜索】有查询词时跨分类过滤（仍套用上方同一排除规则）；
    // 命中列表替换分类列表，并隐藏底部「添加」卡片，清空后自动恢复
    var searchInputEl = root ? $('[data-mc-search]', root) : null;
    var q = searchInputEl ? String(searchInputEl.value || '').trim() : searchQuery;
    searchQuery = q;
    var searching = !!q;
    // 【2026-12-05 用户令】分组过滤按钮行（全部~MiniMax/✏️重命名/📋JSON导入）已删：界面太挤没必要。
    // JSON导入入口挪至标题行（见下方 importBtn，data-mc-group-import 点击处理保留不变）。
    if (!searching) {
      ensureGroupTitles(activeType);   // 启发式分组名回写持久 title（只写数据不再渲染分组条）
    }
    var gbarGone = document.getElementById('mc-group-bar');
    if (gbarGone && gbarGone.parentNode) gbarGone.parentNode.removeChild(gbarGone);   // 清理可能残留的老节点
    if (searching) {
      var ql = q.toLowerCase();
      var matchSearch = function (model) {
        var hay = [model.name, model.modelId, model.endpoint, model.baseUrl,
          Array.isArray(model.modelIdOptions) ? model.modelIdOptions.join(' ') : '',
          Array.isArray(model.aliases) ? model.aliases.join(' ') : ''].join(' ');
        return String(hay || '').toLowerCase().indexOf(ql) > -1;
      };
      items = listCache.filter(function (model) {
        if (model && (model.id === 'zf-builtin' || model.name === 'zf-builtin' || model.provider === 'zhufeng' && model.noKeyRequired === true && !model.zfManaged)) return false;
        if (isZfOfficial(model) || (model && model.isOfficial === true)) return false;
        return matchSearch(model);
      });
    }
    // 【v6.2 焦点式布局】标题行：最左「＋添加模型」→ 模型标题chips（当前焦点高亮），点击切换焦点配置
    var titleBar = root ? $('[data-mc-title-bar]', root) : null;
    if (titleBar) {
      var addBtn = '<button type="button" class="mc-title-add" data-mc-add="1" title="添加' + typeLabel(activeType) + '">＋ 添加模型</button>';
      var chips = items.map(function (model) {
        var lockFlag = !!(model.zfManaged || model.zfPinned || model.zfLine);
        var on = !addMode && String(model.id) === String(focusId || '');
        return '<button type="button" class="mc-title-chip' + (on ? ' active' : '') + (lockFlag ? ' mc-chip-locked' : '') + '" data-mc-focus="' + esc(model.id) + '" title="' + esc(model.name || '未命名模型') + '">' + (lockFlag ? '⚡ ' : '') + esc(model.name || '未命名模型') + (model.visible === false ? ' <i class="mc-chip-hidden">隐藏</i>' : '') + '</button>';
      }).join('');
      var importBtn = '<button type="button" class="mc-title-add" data-mc-group-import="1" title="粘贴他人分享的模型 JSON，自动匹配导入">📋 导入</button>';
      titleBar.innerHTML = addBtn + importBtn + chips;
    }
    // 焦点归一化：非添加模式下焦点无效或未设置时，自动选第一个模型
    if (!addMode) {
      var _focusOk = focusId && items.some(function (model) { return String(model.id) === String(focusId); });
      if (!_focusOk) focusId = items.length ? String(items[0].id) : null;
    }
    var listEl = root ? $('[data-mc-list]', root) : null;
    var notice = root ? $('[data-mc-notice]', root) : null;
    if (notice) notice.textContent = '';
    (root ? root.querySelectorAll('[data-mc-type]') : []).forEach(function (tab) {
      var selected = tab.getAttribute('data-mc-type') === activeType;
      tab.classList.toggle('active', selected);
      tab.setAttribute('aria-selected', String(selected));
      // 眼睛只挂在当前选中的分类上，避免每个 tab 都挤一个图标
      var eye = tab.querySelector('[data-mc-eye]');
      if (eye) eye.style.display = selected ? '' : 'none';
    });
    TYPES.forEach(function (type) {
      var total = listCache.filter(function (model) {
        if (isZfOfficial(model) || (model && model.isOfficial === true)) return false; // 设置面板不计朱峰官方模型
        // 【v5.4.6】隐藏的配置也计数（面板中可见、可配置），不再排除 visible:false
        return modelType(model) === type.id;
      }).length;
      var totalEl = root ? $('[data-mc-type-total="' + type.id + '"]', root) : null;
      if (totalEl) totalEl.textContent = total;
    });
    // 已隐藏分类恢复条：被眼睛关掉的分类在这里排队，点击即可恢复（否则关掉后无处找回）
    var hiddenBar = root ? $('[data-mc-type-hidden]', root) : null;
    if (hiddenBar) {
      var hiddenItems = TYPES.filter(function (item) { return typeHidden(item.id); });
      if (hiddenItems.length) {
        hiddenBar.style.display = '';
        hiddenBar.innerHTML = '<span class="mc-type-hidden-label">已隐藏：</span>' + hiddenItems.map(function (item) {
          return '<button type="button" class="mc-type-hidden-btn" data-mc-eye-restore="' + item.id + '" title="恢复显示该分类">' + item.label + ' 👁</button>';
        }).join('');
      } else {
        hiddenBar.style.display = 'none';
        hiddenBar.innerHTML = '';
      }
    }
    if (!listEl) return;
    // 【v6.2 焦点式布局】添加模式：焦点区显示空表单（标题行「＋添加模型」按钮已置 addMode=true）
    if (addMode) {
      listEl.innerHTML = renderAddCard();
      _bindSearch(root);
      return;
    }
    if (!items.length) {
      // 【v6.2】搜索无命中：只提示，不进添加模式（清空搜索自动回到焦点模型）
      if (searching) {
        listEl.innerHTML = '<div class="mc-empty">未找到匹配「' + esc(q) + '」的模型配置，换个关键词试试。</div>';
        _bindSearch(root);
        return;
      }
      // 空分类无焦点可选：自动进添加模式渲染空表单（3D 分类附加预置服务商卡片）
      addMode = true;
      focusId = null;
      var emptyHtml = '<div class="mc-empty">暂未配置' + typeLabel(activeType) + '，在下方表单填写即可添加。</div>';
      if (activeType === 'model3d') {
        // 3D 分类为空时，展示预置服务商卡片，点击即填入下方表单
        emptyHtml += '<div class="mc-3d-providers" data-mc-3d-providers>' + MODEL3D_PROVIDERS.map(function (p) {
          return '<button type="button" class="mc-3d-provider-card" data-mc-3d-pick="' + esc(p.id) + '" title="点击填入下方表单">' +
            '<strong>' + esc(p.name) + '</strong><span>' + esc(p.desc) + '</span></button>';
        }).join('') + '</div>';
      }
      listEl.innerHTML = emptyHtml + renderAddCard();
      _bindSearch(root);
      return;
    }
    // 焦点模型渲染：只渲染当前焦点单卡（无添加卡，添加走标题行「＋添加模型」）
    var focusModel = items.filter(function (model) { return String(model.id) === String(focusId); })[0];
    listEl.innerHTML = focusModel ? renderModelItem(focusModel) : '';
    _bindSearch(root);
  }

  // ===== 低调搜索框绑定：挂在这里而非 bind()，重挂载（innerHTML 重建壳）后也能自动恢复 =====
  function _bindSearch(root) {
    var input = root ? $('[data-mc-search]', root) : null;
    if (!input || input._mcSearchBound) return;
    input._mcSearchBound = true;
    input.addEventListener('input', function () {
      searchQuery = String(this.value || '').trim();
      renderList(root);
    });
    input.addEventListener('keydown', function (e) {
      // Esc 第一击清空搜索（拦下不冒泡），已为空时放行给全局（关闭设置面板）
      if (e.key === 'Escape' && this.value) {
        this.value = '';
        searchQuery = '';
        renderList(root);
        e.stopPropagation();
      }
    });
  }

  function languageModelIds() {
    // Use the current line's IDs so free zhipu/siliconflow models are not lost in the panel.
    var current = listCache.filter(function (model) { return modelType(model) === 'language'; })[0];
    if (current && global.Models && typeof global.Models.modelIdsFor === 'function') return global.Models.modelIdsFor(current) || [];
    return [];
  }

  // Model ID options for the add-model editor: language models share a common
  // list (first language model's modelIdOptions); other types use fixed lists.
  function modelIdOptionsFor(type) {
    if (type === 'vision') return modelIdsForType('vision');
    if (type === 'speech') return SPEECH_MODELS.slice();
    if (type === 'model3d') {
      // 下拉用 MODEL3D_MODELS 的「provider|modelId」复合 ID（字符串），selectOptions 只认字符串
      return MODEL3D_MODELS.map(function (m) { return m.id; });
    }
    if (type === 'embedding') return ['doubao-embedding-vision'];
    return languageModelIds();
  }
  function model3dLabel(id) {
    // id 可能是「provider|modelId」复合或纯 modelId
    if (id && id.indexOf('|') > -1) id = id.split('|')[1] || id;
    var hit = MODEL3D_MODELS.filter(function (m) { return m.id === id; })[0];
    if (hit) return hit.label;
    var p = MODEL3D_PROVIDERS.filter(function (x) { return x.modelId === id || x.id === id; })[0];
    return p ? p.name : id;
  }
  function selectOptions(options, selected) {
    var list = (options || []).slice();
    if (selected && list.indexOf(selected) < 0) list.unshift(selected);
    return '<option value="">请选择模型 ID</option>' + list.map(function (value) { return '<option value="' + esc(value) + '"' + (value === selected ? ' selected' : '') + '>' + esc(value) + '</option>'; }).join('');
  }

  function renderModelItem(model) {
    var id = esc(model.id);
    var type = modelType(model);
    var locked = !!(model.zfManaged || model.zfPinned || model.zfLine);  // 朱峰官方管理：锁定编辑（保留渲染，理论上列表已过滤）
    var levels = global.ReasoningLevels && global.ReasoningLevels.listFor ? global.ReasoningLevels.listFor(model.modelId || '', model) : [{ value: 'medium', label: '中' }];
    var reasoning = levels.map(function (item) { return '<option value="' + esc(item.value) + '"' + (item.value === (model.reasoningEffort || 'medium') ? ' selected' : '') + '>' + esc(item.label || item.value) + '</option>'; }).join('');
    var ownIds = (global.Models && typeof global.Models.modelIdsFor === 'function') ? global.Models.modelIdsFor(model) : (Array.isArray(model.modelIdOptions) ? model.modelIdOptions : []);
    var modelField = '<div class="mc-key-row"><select data-inline-field="modelId" style="flex:1;min-width:0;">' + selectOptions(ownIds, model.modelId) + '</select><button class="mc-eye-btn" type="button" data-act="id-add" title="添加模型 ID" aria-label="添加模型 ID">＋</button><button class="mc-eye-btn" type="button" data-act="id-del" title="删除当前选中的模型 ID" aria-label="删除模型 ID">－</button></div>';
    return '<article class="mc-item mc-item-expanded" data-id="' + id + '">' +
      // 【v6.4 去冗余】heading 不再重复模型名称与类型标签（顶部标题行 chips 已展示），只保留状态标识/特性标记
      // 【2026-12-06 用户令】「密钥 ****」掩码文本无用，整体去掉（maskKey 随之删除）
      '<div class="mc-item-heading"><div class="mc-item-status">' + (model.visible === false ? '<span style="color:#999;font-size:12px;">已隐藏·仅面板可见</span> ' : '') + (locked ? '<span style="color:#e6a23c;font-size:12px;">朱峰官方·受保护</span> ' : '') + (model.imageGen ? '<span style="color:#999;font-size:12px;">支持生图</span> ' : '') + (model.visionInput ? '<span style="color:#999;font-size:12px;">支持识图</span> ' : '') + '</div></div>' +
      (locked
        ? '<div class="mc-item-tools"><span style="color:#999;font-size:12px;">官方线路由朱峰统一管理</span></div>'
        : '<div class="mc-item-tools"><button class="mc-icon-btn" type="button" data-act="move-up" title="上移">⬆</button><button class="mc-icon-btn" type="button" data-act="move-down" title="下移">⬇</button><button class="mc-icon-btn" type="button" data-act="visible" title="' + (model.visible === false ? '显示此模型' : '隐藏此模型') + '" style="display:inline-flex;align-items:center;justify-content:center;">' + (model.visible === false
        ? '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" opacity="0.55"><path d="M3 3l18 18"/><path d="M10.6 5.1A9.4 9.4 0 0 1 12 5c6 0 9.5 7 9.5 7a17.9 17.9 0 0 1-2.7 3.5M6.3 6.5A16.6 16.6 0 0 0 2.5 12s3.5 7 9.5 7a9.6 9.6 0 0 0 4.2-1"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/></svg>'
        : '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2.5 12s3.5-6.5 9.5-6.5c1.5 0 2.9.4 4.1 1M21.5 12s-3.5-6.5-9.5-6.5"/><path d="M6.3 7.3A16.6 16.6 0 0 0 2.5 12s3.5 7 9.5 7a9.7 9.7 0 0 0 5.6-1.8"/><circle cx="12" cy="12" r="3" fill="currentColor" stroke="none"/><path d="M19.5 3.5l1.5 1.5-4 4" stroke-width="2"/></svg>') + '</button><button class="mc-icon-btn mc-star-btn' + (model.isDefault ? ' is-default' : '') + '" type="button" data-act="set-default" title="' + (model.isDefault ? '取消默认' : '设为此类型默认') + '" style="display:inline-flex;align-items:center;justify-content:center;">' + (model.isDefault
        ? '<svg width="15" height="15" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.2l2.9 6.1 6.6.9-4.8 4.6 1.2 6.6L12 17.2l-5.9 3.2 1.2-6.6L2.5 9.2l6.6-.9L12 2.2Z" fill="currentColor" stroke="currentColor" stroke-width="1" stroke-linejoin="round"/><path d="M8.6 12.2l2.2 2.2 4.4-4.4" fill="none" stroke="#1a1a1a" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>'
        : '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3.6l2.7 5.6 6.1.8-4.4 4.3 1.1 6.1L12 17.5l-5.5 2.9 1.1-6.1-4.4-4.3 6.1-.8L12 3.6Z"/></svg>') + '</button><button class="mc-icon-btn" type="button" data-act="copy" title="复制配置">📋</button><button class="mc-icon-btn mc-icon-danger" type="button" data-act="del" title="删除配置">❌</button></div></div>' +
      (locked ? '' : '<form class="mc-form mc-inline-form" onsubmit="return false">' +
      '<label>模型类型<select data-inline-field="modelType">' + TYPES.map(function (item) { return '<option value="' + item.id + '"' + (item.id === type ? ' selected' : '') + '>' + item.label + '</option>'; }).join('') + '</select></label>' +
      '<label>名称<input type="text" data-inline-field="name" value="' + esc(model.name) + '" autocomplete="off"></label>' +
      '<label>接口地址<input type="text" data-inline-field="endpoint" value="' + esc(model.endpoint || model.baseUrl) + '" autocomplete="off"></label>' +
      '<label>官网地址<input type="url" data-inline-field="officialUrl" value="' + esc(model.officialUrl) + '" autocomplete="off"></label>' +
      // 【P2 密钥安全·2026-11-23 对齐 panel-models 方案】明文 key 不再回显进 DOM：value 恒空，
      // 已保存时仅占位符提示「已保存(留空保持不变)」；保存时空值=不提交该 key 字段（见 inlineData）。
      // 👁 语义保留：切换明文/掩码查看的是用户新输入的值（原脱敏掩码换真值路径保留但不再触发）。
      '<label>API Key<div class="mc-key-row"><input type="password" data-inline-field="apiKey" value="" placeholder="' + (model.apiKey ? '已保存(留空保持不变)' : 'API Key') + '" autocomplete="new-password"><button class="mc-eye-btn" type="button" data-act="key-toggle" title="显示/隐藏" aria-label="显示或隐藏 API Key">👁</button></div></label>' +
      '<label>模型 / Resource-Id ' + modelField + '</label>' +
      (type === 'language' ? '<label>思考强度<div class="mc-key-row" style="gap:4px;"><select data-inline-field="reasoningEffort" style="flex:1;min-width:0;">' + reasoning + '</select><button class="mc-eye-btn" type="button" data-act="re-add" title="添加一个新的思考强度档位">＋</button><button class="mc-eye-btn" type="button" data-act="re-del" title="删除当前选中的思考强度档位">－</button></div></label>' : '') +
      '</form>' +
      '<div class="mc-edit-actions" style="display:flex;align-items:center;flex-wrap:wrap;gap:6px;margin:8px 0 4px;">' +
      '<button type="button" class="mc-btn mc-btn-primary" data-act="save">提交</button><button type="button" class="mc-btn mc-btn-ghost" data-act="test">测试</button><button type="button" class="mc-btn mc-btn-ghost" data-act="clear" title="清空 API Key">清空</button><button type="button" class="mc-btn mc-btn-ghost" data-act="official">官网</button>' +
      '</div></article>'));

  }
  // ===== 底部「添加」卡片：与上方行内编辑表单完全同款格式（只是空的） =====
  function renderAddCard() {
    var type = activeType;
    var levels = global.ReasoningLevels && global.ReasoningLevels.listFor ? global.ReasoningLevels.listFor('') : [{ value: 'medium', label: '中' }];
    var reasoning = levels.map(function (item, idx) { return '<option value="' + esc(item.value) + '"' + (idx === 0 ? ' selected' : '') + '>' + esc(item.label || item.value) + '</option>'; }).join('');
    return '<article class="mc-item mc-item-expanded mc-add-card" data-mc-add-card style="border-style:dashed;">' +
      '<div class="mc-item-heading"><div><div class="mc-item-name">＋ 添加' + typeLabel(type) + '</div><div class="mc-item-meta"><span>填写后点「💾 保存」即可新增</span></div></div></div>' +
      '<form class="mc-form mc-inline-form" onsubmit="return false">' +
      '<label>名称<input type="text" data-mc-new-field="name" placeholder="例如：火山方舟" autocomplete="off"></label>' +
      '<label>接口地址<input type="text" data-mc-new-field="endpoint" value="' + esc((PRESETS[type] && PRESETS[type].endpoint) || ARK_BASE) + '" autocomplete="off"></label>' +
      '<label>官网地址<input type="url" data-mc-new-field="officialUrl" placeholder="https://..." autocomplete="url"></label>' +
      '<label>API Key<div class="mc-key-row"><input type="password" data-mc-new-field="apiKey" placeholder="请输入 API Key" autocomplete="new-password"><button class="mc-eye-btn" type="button" data-mc-new-key-toggle title="显示/隐藏" aria-label="显示或隐藏 API Key">👁</button></div></label>' +
      '<label>模型 / Resource-Id <span class="mc-req">*</span><div class="mc-key-row"><select data-mc-new-field="modelId" style="flex:1;min-width:0;"><option value="">请选择模型 ID</option></select><button class="mc-eye-btn" type="button" data-mc-new-id-add title="添加模型 ID" aria-label="添加模型 ID">＋</button><button class="mc-eye-btn" type="button" data-mc-new-id-del title="删除当前选中的模型 ID" aria-label="删除模型 ID">－</button></div></label>' +
      (type === 'language' ? '<label>思考强度<div class="mc-key-row" style="gap:4px;"><select data-mc-new-field="reasoningEffort" style="flex:1;min-width:0;">' + reasoning + '</select><button class="mc-eye-btn" type="button" data-mc-new-re-add title="添加一个新的思考强度档位">＋</button><button class="mc-eye-btn" type="button" data-mc-new-re-del title="删除当前选中的思考强度档位">－</button></div></label>' : '') +
      '</form>' +
      '<div class="mc-edit-actions" style="display:flex;align-items:center;flex-wrap:wrap;gap:6px;margin:8px 0 4px;">' +
      '<button type="button" class="mc-btn mc-btn-primary" data-act="add-save">💾 保存</button><button type="button" class="mc-btn mc-btn-ghost" data-act="add-test">测试</button>' +
      '</div></article>';
  }

  function addCardSyncIds(card, selectedValue) {
    var select = card.querySelector('[data-mc-new-field="modelId"]');
    if (select) select.innerHTML = selectOptions(editingModelIds.slice(), selectedValue || '');
  }

  // 从「添加」卡片收集当前填写内容并测试连通性
  function testAddCard(card) {
    function f(name) { var el = card.querySelector('[data-mc-new-field="' + name + '"]'); return el ? el.value.trim() : ''; }
    var data = { name: f('name') || ('新' + typeLabel(activeType)), endpoint: f('endpoint'), apiKey: f('apiKey'), modelId: f('modelId') };
    if (!data.endpoint || !data.modelId || !data.apiKey) { toast('请先填写接口地址、模型 / Resource-Id 和 API Key', 'error'); return; }
    var button = card.querySelector('[data-act="add-test"]');
    var original = button ? button.textContent : '测试';
    if (button) { button.disabled = true; button.textContent = '测试中...'; }
    Promise.resolve(global.Models.test(data)).then(function (result) {
      if (result && result.ok) toast('「' + data.name + '」连通成功（' + (result.latencyMs || 0) + 'ms）');
      else toast('「' + data.name + '」连通失败：' + ((result && result.error) || '未知错误'), 'error');
    }).catch(function (error) { toast('测试出错：' + error.message, 'error'); }).then(function () {
      var btnNow = card.querySelector('[data-act="add-test"]');
      if (btnNow) { btnNow.disabled = false; btnNow.textContent = original; }
    });
  }

  function saveAddCard(card) {
    function f(name) { var el = card.querySelector('[data-mc-new-field="' + name + '"]'); return el ? el.value.trim() : ''; }
    var data = { name: f('name'), endpoint: f('endpoint'), baseUrl: f('endpoint'), officialUrl: f('officialUrl'), apiKey: f('apiKey'), modelId: f('modelId'), modelIdOptions: editingModelIds.filter(function (v) { return v && v !== f('modelId'); }), provider: 'ark', modelType: activeType, reasoningEffort: activeType === 'language' ? (f('reasoningEffort') || 'medium') : '', visible: true, imageGen: activeType === 'vision', visionInput: activeType === 'types_vision', visionInputFormats: activeType === 'types_vision' ? ['url', 'base64'] : [] };
    if (activeType === 'language' && Array.isArray(card.__reLevels) && card.__reLevels.length) data.reasoningLevels = card.__reLevels.slice();
    if (!data.name || !data.endpoint || !data.modelId) { toast('请填写名称、接口地址和模型 / Resource-Id', 'error'); return; }
    var button = card.querySelector('[data-act="add-save"]');
    if (button) { button.disabled = true; button.textContent = '保存中...'; }
    Promise.resolve(global.Models.add(data)).then(function (result) {
      if (!result || !result.ok) { toast((result && result.error) || '添加失败', 'error'); if (button) { button.disabled = false; button.textContent = '💾 保存'; } return; }
      toast('✓ 已添加「' + data.name + '」（' + typeLabel(activeType) + '）');
      // 【v6.2 焦点式布局】添加成功后焦点直落新模型，退出添加模式（拿不到新 id 时由 renderList 自动归一化）
      addMode = false;
      focusId = (result && result.data && result.data.id) ? String(result.data.id) : (result && result.id ? String(result.id) : null);
      renderList();
    }).catch(function (error) { toast('添加出错：' + error.message, 'error'); if (button) { button.disabled = false; button.textContent = '💾 保存'; } });
  }

  function inlineData(item) {
    var data = {};
    item.querySelectorAll('[data-inline-field]').forEach(function (field) { data[field.getAttribute('data-inline-field')] = field.value.trim(); });
    data.baseUrl = data.endpoint;
    // 【P2 密钥安全·2026-11-23 对齐 panel-models】key 输入框 value 恒空（明文不回显进 DOM）：
    // 空值=不提交该 key 字段（Models.update 对缺失字段保留原值，已保存密钥不被覆盖）；
    // 仅当用户点了「清空」按钮（显式打 clearKey 标）时才提交空字符串以清除密钥。
    if (!data.apiKey) {
      var _keyInput = item.querySelector('[data-inline-field="apiKey"]');
      if (_keyInput && _keyInput.dataset.clearKey === '1') {
        data.apiKey = ''; // 显式清空：提交空值以清除已保存密钥
      } else {
        delete data.apiKey; // 留空保持不变：从 payload 中剔除 key 字段
      }
    }
    if (activeType === 'model3d') { data.provider = (data.modelId || '').split('|')[0] || 'tripo'; } else { data.provider = 'ark'; }
    // 【修复】不再按类型强制重置 visible：否则识图等模型一保存眼睛就被自动隐藏。
    // 保存时省略 visible 字段 → Models.update 保留原状态，眼睛由用户自由切换。
    data.imageGen = data.modelType === 'vision';
    data.visionInput = data.modelType === 'types_vision';
    data.visionInputFormats = data.visionInput ? ['url', 'base64'] : [];
    if (data.modelType !== 'language') data.reasoningEffort = '';
    return data;
  }

  function saveInline(item) {
    var data = inlineData(item);
    if (!data.name || !data.endpoint || !data.modelId) { toast('请填写名称、接口地址和模型 / Resource-Id', 'error'); return; }
    var button = item.querySelector('[data-act="save"]');
    if (button) { button.disabled = true; button.textContent = '保存中...'; }
    Promise.resolve(global.Models.update(item.getAttribute('data-id'), data)).then(function (result) {
      if (!result || !result.ok) { toast((result && result.error) || '保存失败', 'error'); return; }
      // 【2026 修复】静默保存：只弹保存成功提示，不做任何会改变对话模型通道的动作
      // （不改 activeId、不改聊天线路的 _modelIdOverride、不动其它行内表单的选中值）。
      var button2 = item.querySelector('[data-act="save"]');
      toast('✓ 已保存「' + (data.name || '') + '」配置');
      renderList();
      if (button2) { button2.disabled = false; button2.textContent = '提交'; }
    }).catch(function (error) { toast('保存出错：' + error.message, 'error'); }).then(function () {
      var btnNow = item.querySelector('[data-act="save"]');
      if (btnNow) { btnNow.disabled = false; btnNow.textContent = '提交'; }
    });
  }

  // ---------- 模型 / Resource-Id 的增加与删除（闭环） ----------
  // target 既可以是已保存配置的 id（持久化到 Models），也可以是临时数组 editingModelIds
  //（新建尚未保存的编辑器会话），保证＋/－在任何状态下都能弹窗/删除。
  function addModelIdPrompt(select, target, onChange) {
    var isTemp = Array.isArray(target);
    var notify = function () { if (typeof onChange === 'function') onChange(); };
    var doAdd = function(id) {
      id = String(id || '').trim();
      if (!id) return;
      // 【改进】模型 ID 一般为英文字母/数字/点/横线/斜线/冒号/下划线，挡住误输入中文或带空格的值
      if (/[\s\u4e00-\u9fff]/.test(id)) { toast('模型 ID 不能包含空格或中文', 'error'); return; }
      if (isTemp) {
        if (target.indexOf(id) >= 0) { toast('该模型 ID 已存在', 'error'); return; }
        target.push(id);
        syncEditorModelIdOptions(id);
        notify();
        toast('✓ 已添加模型 ID：' + id + '（点击「保存修改」后生效）');
        return;
      }
      Promise.resolve(global.Models.addModelIdOption(target, id)).then(function (result) {
        if (!result || !result.ok) { toast((result && result.error) || '添加模型 ID 失败', 'error'); return; }
        toast('✓ 已添加模型 ID：' + id);
        // 【2026 修复】不再 dispatch 合成 change 事件：
        // 该事件会在底层选择器中触发 saveModelIdOverride，把正在编辑的对话线路
        // 立即切到新加的 ID（表现为"提交后窜到另一个大模型通道"）。
        // 这里只更新行内下拉显示，实际通道切换由用户在下拉里主动选择时发生。
        if (select) { select.value = id; }
        renderList();
      }).catch(function (error) { toast('添加模型 ID 出错：' + error.message, 'error'); });
    };
    if (global.ConfirmDialog && global.ConfirmDialog.prompt) {
      global.ConfirmDialog.prompt({ title: '添加模型 ID', message: '请输入要添加的模型 / Resource-Id：', placeholder: '如：glm-5.3' }).then(doAdd);
    } else {
      doAdd(global.prompt('请输入要添加的模型 / Resource-Id:'));
    }
  }
  function removeSelectedModelId(select, target) {
    if (!select) return;
    var id = String(select.value || '').trim();
    if (!id) { toast('请先在下拉列表中选中要删除的模型 ID', 'error'); return; }
    var isTemp = Array.isArray(target);
    var doRemove = function(ok) {
      if (!ok) return;
      if (isTemp) {
        var idx = target.indexOf(id);
        if (idx < 0) { toast('未找到该模型 ID', 'error'); return; }
        target.splice(idx, 1);
        syncEditorModelIdOptions('');
        toast('已删除模型 ID：' + id);
        return;
      }
      Promise.resolve(global.Models.removeModelIdOption(target, id)).then(function (result) {
        if (result && result.ok === false) { toast(result.error || '删除模型 ID 失败', 'error'); return; }
        toast('已删除模型 ID：' + id);
        renderList();
      }).catch(function (error) { toast('删除模型 ID 出错：' + error.message, 'error'); });
    };
    if (global.ConfirmDialog && global.ConfirmDialog.confirm) {
      global.ConfirmDialog.confirm({ title: '删除模型 ID', message: '确认从下拉列表中删除模型 ID「' + id + '」？', danger: true, okText: '删除' }).then(doRemove);
    } else {
      doRemove(global.confirm('确认从下拉列表中删除模型 ID「' + id + '」？'));
    }
  }

  function _askRevealPassword(j) {
    // 输入“查看密钥密码”：用站内输入对话框的密码模式（输入显示为圆点）；组件未加载时退回系统 prompt
    var fails = (j && j.fails) ? j.fails : 0;
    var msg = '查看明文密钥需要验证。请输入你设置的“查看密钥密码”。';
    if (fails) msg += '\n密码不正确，已错 ' + fails + ' 次（连错 5 次将锁定 5 分钟）。';
    if (global.ConfirmDialog && typeof global.ConfirmDialog.prompt === 'function') {
      return global.ConfirmDialog.prompt({ title: '查看密钥密码', message: msg, password: true,
        placeholder: '查看密钥密码', okText: '查看' });
    }
    return Promise.resolve(global.prompt(msg));
  }

  function _revealMaskedKey(input, button) {
    // 眼睛按钮查看全文：若输入框里是脱敏掩码（••••xxxx / ****xxxx），向服务端换回真实 key。
    // 【安全 2026-11-24】明文显钥需要二次验证：改为 POST（密码不进 URL）+ “查看密钥密码”。
    // 首次使用时，服务端会在电脑上弹出原生窗口让用户设置密码。
    // 验证通过后服务端签发 5 分钟会话，期间再点别的眼睛不用重复输入。
    var v = String(input.value || '').trim();
    var isMasked = (v.indexOf('••••') !== -1) || /^\*{4}/.test(v) || /(^|\*)\*{4}/.test(v);
    if (!isMasked) return Promise.resolve();
    var tail = v.slice(-4);
    var password = '';
    var attempt = 0;
    var MAX_ATTEMPTS = 3;
    function tryReveal() {
      attempt += 1;
      return fetch('/api/models/reveal-key', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify({ tail: tail, password: password })
      })
        .then(function (r) { return r.json(); })
        .then(function (j) {
          if (j && j.ok && j.key) { input.value = j.key; return; }
          if (j && j.need_setup) {
            if (button) button.title = '需先在电脑上设置查看密钥密码';
            toast('首次查看明文密钥：请在电脑上完成“查看密钥密码”设置后重试。', 'info');
            return;
          }
          if (j && j.need_password) {
            if (attempt >= MAX_ATTEMPTS) {
              if (button) button.title = '完整密钥不可用';
              toast('未能取回完整密钥：验证未通过。', 'error');
              return;
            }
            return _askRevealPassword(j).then(function (pw) {
              if (pw === null || pw === undefined || pw === '') throw '__cancelled__';
              password = pw;
              return tryReveal();
            });
          }
          if (button) button.title = '完整密钥不可用';
          var msg = (j && (j.err || j.error)) || '未知错误';
          if (j && j.err === 'locked') msg = '尝试次数过多，请 ' + (j.retryAfter || 300) + ' 秒后再试';
          else if (j && j.err === 'wrong_password') msg = '查看密钥密码不正确';
          toast('未能取回完整密钥：' + msg, 'error');
        });
    }
    return tryReveal().catch(function (e) {
      if (e === '__cancelled__') return;
      toast('取回完整密钥出错：' + ((e && e.message) || e), 'error');
    });
  }

  function toggleInlineKey(item, button) {
    var input = item.querySelector('[data-inline-field="apiKey"]');
    if (!input) return;
    if (input.type === 'password') {
      Promise.resolve(_revealMaskedKey(input, button)).then(function () {
        input.type = 'text';
        button.classList.toggle('is-shown', true);
      });
      return;
    }
    input.type = 'password';
    button.classList.remove('is-shown');
  }

  function testInline(item) {
    var data = inlineData(item);
    if (!data.endpoint || !data.modelId) { toast('请先填写接口地址、模型 / Resource-Id 和 API Key', 'error'); return; }
    // 【P2 密钥安全·2026-11-23】key 输入框留空=用已保存密钥测试（对齐 panel-models）；
    // 仅当本地也没有已保存密钥时才提示缺少 API Key。注意不回写 data 进保存链路。
    if (!data.apiKey) {
      var _saved = (global.Models && global.Models.getById) ? global.Models.getById(item.getAttribute('data-id')) : null;
      var _savedKey = (_saved && (_saved.apiKey || _saved.key)) || '';
      if (!_savedKey) { toast('请先填写接口地址、模型 / Resource-Id 和 API Key', 'error'); return; }
      data.apiKey = _savedKey; // 仅用于本次连通测试
    }
    var button = item.querySelector('[data-act="test"]');
    var original = button ? button.textContent : '连通测试';
    if (button) { button.disabled = true; button.textContent = '测试中...'; }
    Promise.resolve(global.Models.test(data)).then(function (result) {
      if (result && result.ok) toast('「' + (data.name || '该模型') + '」连通成功（' + (result.latencyMs || 0) + 'ms）');
      else toast('「' + (data.name || '该模型') + '」连通失败：' + ((result && result.error) || '未知错误'), 'error');
    }).catch(function (error) { toast('测试出错：' + error.message, 'error'); }).then(function () { if (button) { button.disabled = false; button.textContent = original; } });
  }

  /* noticeFor 分类说明文案已废弃（v6.3 去冗余：设置面板不再显示分类说明文字） */

  // ---------- 思考强度档位 ＋/－ 增删 ----------
  // ＋：弹窗输入一个新的档位文本，保存到该模型的 reasoningLevels
  // −：删除当前下拉中选中的档位
  function rebuildReSelect(select, levels, selectedValue) {
    if (!select) return;
    select.innerHTML = levels.map(function (it) {
      return '<option value="' + esc(it.value) + '"' + (it.value === selectedValue ? ' selected' : '') + '>' + esc(it.label || it.value) + '</option>';
    }).join('');
  }

  // 「添加」卡片用的临时档位数组（未保存前挂在该卡片 DOM 上）
  function cardTempLevels(card, select) {
    if (!card.__reLevels) {
      var arr = [];
      if (select) Array.prototype.forEach.call(select.options, function (o) { arr.push({ value: o.value, label: o.textContent }); });
      if (!arr.length) arr = (global.ReasoningLevels && global.ReasoningLevels.listFor ? global.ReasoningLevels.listFor('') : [{ value: 'medium', label: '中' }]).slice();
      card.__reLevels = arr;
    }
    return card.__reLevels;
  }

  function addReasoningLevel(select, target) {
    var isTemp = Array.isArray(target);
    var doAdd = function (text) {
      text = String(text || '').trim();
      if (!text) return;
      if (/\s/.test(text)) { toast('思考强度档位不能包含空格', 'error'); return; }
      var levels;
      if (isTemp) { levels = target; }
      else {
        var m = global.Models && global.Models.getById ? global.Models.getById(target) : null;
        levels = (m && Array.isArray(m.reasoningLevels) && m.reasoningLevels.length)
          ? m.reasoningLevels.slice()
          : (global.ReasoningLevels && global.ReasoningLevels.listFor ? global.ReasoningLevels.listFor('', m) : []).slice();
      }
      for (var i = 0; i < levels.length; i++) {
        if (levels[i] && levels[i].value === text) { toast('档位「' + text + '」已存在', 'error'); return; }
      }
      levels.push({ value: text, label: text });
      if (isTemp) {
        rebuildReSelect(select, levels, text);
        toast('✓ 已添加档位：' + text + '（点击「保存」后生效）');
        return;
      }
      Promise.resolve(global.Models.update(target, { reasoningLevels: levels })).then(function (r) {
        if (!r || !r.ok) { toast((r && r.error) || '添加档位失败', 'error'); return; }
        rebuildReSelect(select, levels, text);
        toast('✓ 已添加思考强度档位：' + text);
      }).catch(function (e) { toast('添加档位出错：' + e.message, 'error'); });
    };
    if (global.ConfirmDialog && global.ConfirmDialog.prompt) {
      global.ConfirmDialog.prompt({ title: '添加思考强度', message: '请输入新的思考强度档位文本（保存后可在下拉中选择）：', placeholder: '如：medium' }).then(doAdd);
    } else {
      doAdd(global.prompt('请输入新的思考强度档位：'));
    }
  }

  function removeSelectedReasoningLevel(select, target) {
    if (!select || !select.value) { toast('请先在思考强度下拉中选中要删除的档位', 'error'); return; }
    var value = select.value;
    var isTemp = Array.isArray(target);
    var doRemove = function (ok) {
      if (!ok) return;
      var levels;
      if (isTemp) { levels = target; }
      else {
        var m = global.Models && global.Models.getById ? global.Models.getById(target) : null;
        levels = (m && Array.isArray(m.reasoningLevels) && m.reasoningLevels.length) ? m.reasoningLevels.slice() : [];
      }
      if (!levels.length) { toast('未找到档位列表', 'error'); return; }
      if (levels.length <= 1) { toast('至少需要保留一个思考强度档位', 'error'); return; }
      var idx = -1;
      for (var i = 0; i < levels.length; i++) { if (levels[i] && levels[i].value === value) { idx = i; break; } }
      if (idx < 0) { toast('未找到档位「' + value + '」', 'error'); return; }
      levels.splice(idx, 1);
      var nextSel = levels[0] ? levels[0].value : '';
      if (isTemp) {
        rebuildReSelect(select, levels, nextSel);
        toast('已删除档位：' + value);
        return;
      }
      Promise.resolve(global.Models.update(target, { reasoningLevels: levels, reasoningEffort: nextSel })).then(function (r) {
        if (!r || !r.ok) { toast((r && r.error) || '删除档位失败', 'error'); return; }
        rebuildReSelect(select, levels, nextSel);
        toast('已删除思考强度档位：' + value);
      }).catch(function (e) { toast('删除档位出错：' + e.message, 'error'); });
    };
    if (global.ConfirmDialog && global.ConfirmDialog.confirm) {
      global.ConfirmDialog.confirm({ title: '删除思考强度', message: '确认删除档位「' + value + '」？', danger: true, okText: '删除' }).then(doRemove);
    } else {
      doRemove(global.confirm('确认删除档位「' + value + '」？'));
    }
  }

  function bind(root) {
    root.addEventListener('click', function (event) {
      // 分类眼睛开关：点击眼睛切换该分类可见性（语言分类不可关），不影响选中分类
      var eyeRestore = event.target.closest('[data-mc-eye-restore]');
      if (eyeRestore) { toggleType(eyeRestore.getAttribute('data-mc-eye-restore')); renderList(); return; }
      var eyeBtn = event.target.closest('[data-mc-eye]');
      if (eyeBtn) { toggleType(eyeBtn.getAttribute('data-mc-eye')); renderList(); return; }
      var typeTab = event.target.closest('[data-mc-type]');
      if (typeTab) { activeType = typeTab.getAttribute('data-mc-type'); editingId = null; editingModelIds = []; activeGroup = '全部'; hideEditor(); addMode = false; focusId = null; renderList(root); return; }
      // 3D 预置服务商卡片：点击把该服务商的名称/接口/模型 ID 填入下方添加表单
      var providerCard = event.target.closest('[data-mc-3d-pick]');
      if (providerCard) {
        var pid = providerCard.getAttribute('data-mc-3d-pick');
        var p = MODEL3D_PROVIDERS.filter(function (x) { return x.id === pid; })[0];
        if (p && PRESETS.model3d) {
          PRESETS.model3d.name = p.name; PRESETS.model3d.endpoint = p.endpoint; PRESETS.model3d.modelId = p.modelId; PRESETS.model3d.provider = p.id;
          var card = $('[data-mc-add-card]', root);
          if (card) {
            var setField = function (name, value) { var el = card.querySelector('[data-mc-new-field="' + name + '"]'); if (el) el.value = value; };
            setField('name', p.name); setField('endpoint', p.endpoint); setField('modelId', p.id + '|' + p.modelId);
            toast('已填入「' + p.name + '」，只需补充 API Key 后保存', 'info');
          }
        }
        return;
      }
      // 【v6.2 焦点式布局】标题行模型chip：点击切换焦点配置（不进编辑器）；
      // 搜索态命中跨分类模型时同步切分类，保证新分类 items 含焦点模型
      var focusChip = event.target.closest('[data-mc-focus]');
      if (focusChip) {
        var fid = focusChip.getAttribute('data-mc-focus');
        if (searchQuery) {
          var crossModel = listCache.filter(function (m) { return String(m.id) === String(fid); })[0];
          if (crossModel) activeType = modelType(crossModel);
        }
        if (addMode || String(fid) !== String(focusId || '')) {
          addMode = false;
          focusId = fid;
          hideEditor();
          renderList(root);
        }
        return;
      }
      // 【v6.2 焦点式布局】「＋添加模型」：焦点区切换为空表单（不再打开顶部编辑面板）
      if (event.target.closest('[data-mc-add]')) { addMode = true; focusId = null; hideEditor(); renderList(root); return; }
      if (event.target.closest('[data-mc-cancel]')) { hideEditor(); addMode = false; focusId = null; renderList(root); return; }
      if (event.target.closest('[data-mc-save]')) { saveEditor(); return; }
      if (event.target.closest('[data-mc-key-toggle]')) { var input = $('[data-mc-field="apiKey"]', root); if (input) { if (input.type === 'password') { Promise.resolve(_revealMaskedKey(input, event.target.closest('[data-mc-key-toggle]'))).then(function () { input.type = 'text'; event.target.closest('[data-mc-key-toggle]').classList.add('is-shown'); }); } else { input.type = 'password'; event.target.closest('[data-mc-key-toggle]').classList.remove('is-shown'); } } return; }
      if (event.target.closest('[data-mc-id-add]')) { var selAdd = $('[data-mc-field="modelId"]', root); addModelIdPrompt(selAdd, editingId || editingModelIds); return; }
      if (event.target.closest('[data-mc-id-del]')) { var selDel = $('[data-mc-field="modelId"]', root); removeSelectedModelId(selDel, editingId || editingModelIds); return; }
      // 模型配置管家：全局浮动聊天窗（不再每个模型一套）
      if (event.target.closest('[data-act="agent-send"], [data-act="agent-send-add"]')) { openAgentChat(); return; }
      var addCard = event.target.closest('[data-act="add-save"]');
      if (addCard) { saveAddCard(event.target.closest('[data-mc-add-card]')); return; }
      var testAdd = event.target.closest('[data-act="add-test"]');
      if (testAdd) { testAddCard(event.target.closest('[data-mc-add-card]')); return; }
      if (event.target.closest('[data-mc-new-key-toggle]')) { var newKeyInput = event.target.closest('.mc-key-row').querySelector('[data-mc-new-field="apiKey"]'); newKeyInput.type = newKeyInput.type === 'password' ? 'text' : 'password'; event.target.closest('[data-mc-new-key-toggle]').classList.toggle('is-shown', newKeyInput.type === 'text'); return; }
      if (event.target.closest('[data-mc-new-id-add]')) { var card1 = event.target.closest('[data-mc-add-card]'); addModelIdPrompt(card1.querySelector('[data-mc-new-field="modelId"]'), editingModelIds, function () { addCardSyncIds(card1); }); return; }
      if (event.target.closest('[data-mc-new-id-del]')) { var card2 = event.target.closest('[data-mc-add-card]'); removeSelectedModelId(card2.querySelector('[data-mc-new-field="modelId"]'), editingModelIds); addCardSyncIds(card2, ''); return; }
      var reStepBtn = event.target.closest('[data-act="re-add"], [data-act="re-del"]');
      if (reStepBtn) { var reItem = reStepBtn.closest('.mc-item-expanded'); if (reItem) { var reSel = reItem.querySelector('select[data-inline-field="reasoningEffort"]'); if (reStepBtn.getAttribute('data-act') === 're-add') addReasoningLevel(reSel, reItem.getAttribute('data-id')); else removeSelectedReasoningLevel(reSel, reItem.getAttribute('data-id')); } return; }
      if (event.target.closest('[data-mc-new-re-add], [data-mc-new-re-del]')) { var reCard = event.target.closest('[data-mc-add-card]'); if (reCard) { var reSel2 = reCard.querySelector('select[data-mc-new-field="reasoningEffort"]'); var tmp = cardTempLevels(reCard, reSel2); if (event.target.closest('[data-mc-new-re-add]')) addReasoningLevel(reSel2, tmp); else removeSelectedReasoningLevel(reSel2, tmp); } return; }
      var action = event.target.closest('button[data-act]');
      // 【v6 分组标签】分组按钮无 data-act，必须放在 data-act 兜底 return 之前处理
      var grpBtn = event.target.closest('[data-mc-group]');
      if (grpBtn) { activeGroup = grpBtn.getAttribute('data-mc-group'); renderList(root); return; }
      if (event.target.closest('[data-mc-group-manage]')) {
        var members = listCache.filter(function (m) { return modelType(m) === activeType && !(isZfOfficial(m) || (m && m.isOfficial === true)) && groupTitleOf(m) === activeGroup; });
        if (activeGroup === '全部' || !members.length) { toast('请先在上方选中一个分组再重命名', 'info'); return; }
        if (global.ConfirmDialog && typeof global.ConfirmDialog.confirm === 'function') {
          global.ConfirmDialog.confirm({ title: '重命名分组「' + activeGroup + '」', message: '将逐个修改该分组 ' + members.length + ' 个模型的「模型标题」。确定开始？' }).then(function (okFlag) {
            if (!okFlag) return;
            renameGroupMembers(members.slice());
          }).catch(function () {});
        } else {
          renameGroupMembers(members.slice());
        }
        return;
      }
      if (event.target.closest('[data-mc-group-import]')) { openImportDialog(); return; }
      if (!action) return;
      if (addCard && action.getAttribute('data-act') === 'save') { /* fallthrough */ }
      var item = action.closest('.mc-item-expanded');
      var id = action.getAttribute('data-id') || (item && item.getAttribute('data-id'));
      var act = action.getAttribute('data-act');
      if (act === 'id-add' && item) addModelIdPrompt(item.querySelector('select[data-inline-field="modelId"]'), item.getAttribute('data-id'));
      else if (act === 'id-del' && item) removeSelectedModelId(item.querySelector('select[data-inline-field="modelId"]'), item.getAttribute('data-id'));
      else if (act === 'save' && item) saveInline(item);
      else if (act === 'test' && item) testInline(item);
      else if (act === 'key-toggle' && item) toggleInlineKey(item, action);
      else if (act === 'clear' && item) clearInlineKey(item);
      else if (act === 'official' && item) openOfficial(item);
      else if (act === 'visible') toggleVisible(id);
      else if (act === 'set-default') toggleDefault(id);
      else if ((act === 'move-up' || act === 'move-down') && item) moveModel(id, act === 'move-up');
      else if (act === 'edit') openEditor(id);
      else if (act === 'copy') copyModel(id);
      else if (act === 'del') deleteModel(id);
      else if (act === 'type') changeModelType(id, action.value);
    });
    root.addEventListener('change', function (event) {
      if (event.target.matches('[data-mc-field="modelType"]')) { updateTypeFields(); return; }
      if (event.target.matches('select[data-act="type"]')) changeModelType(event.target.getAttribute('data-id'), event.target.value);
    });
    root.addEventListener('keydown', function (event) {
      // 管家聊天窗输入框 Enter 发送
      if (event.key === 'Enter' && !event.shiftKey && event.target.matches('[data-mc-agent-input]')) {
        event.preventDefault();
        sendAgentMessage();
        return;
      }
      var tab = event.target.closest('[data-mc-type]');
      if (!tab || (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight')) return;
      event.preventDefault();
      var tabs = Array.prototype.slice.call(root.querySelectorAll('[data-mc-type]'));
      var current = tabs.indexOf(tab);
      var next = event.key === 'ArrowRight' ? (current + 1) % tabs.length : (current - 1 + tabs.length) % tabs.length;
      tabs[next].focus();
      tabs[next].click();
    });
  }

  // 【v6 分组标签】分组重命名执行器：弹系统样式输入弹窗逐个修改成员的模型标题，
  // 全部改完后 activeGroup 跟随新名并重渲染
  function renameGroupMembers(queue) {
    if (!queue || !queue.length) {
      renderList();
      return;
    }
    var m = queue.shift();
    var next = function () { renameGroupMembers(queue); };
    var ask = (typeof ConfirmDialog !== 'undefined' && ConfirmDialog.prompt)
      ? ConfirmDialog.prompt({ title: '分组标题', message: '模型「' + (m.name || '') + '」的分组标题：', value: groupTitleOf(m) })
      : (typeof _dlgPrompt === 'function' ? _dlgPrompt('模型「' + (m.name || '') + '」的分组标题：', groupTitleOf(m)) : null);
    if (!ask) { next(); return; }   // 弹窗组件缺失：沿用原标题跳过弹窗
    ask.then(function (v) {
      if (v === null) { next(); return; }   // 取消 → 跳过该条继续
      v = String(v).trim();
      if (v && v !== groupTitleOf(m) && global.Models && typeof global.Models.update === 'function') {
        Promise.resolve(global.Models.update(m.id, { title: v })).then(next).catch(next);
        return;
      }
      next();
    });
  }

  function openEditor(id) {
    editingId = id;
    // 新建会话：临时 ID 列表置空（新模型默认不带任何模型 ID）；编辑会话：同步已保存列表
    editingModelIds = [];
    if (id && global.Models && typeof global.Models.getById === 'function') {
      var saved = global.Models.getById(id);
      if (saved && typeof global.Models.modelIdsFor === 'function') {
        editingModelIds = (global.Models.modelIdsFor(saved) || []).slice();
      }
    }
    var panel = $('[data-mc-edit]');
    if (!panel) return;
    panel.hidden = false;
    $('[data-mc-edit-title]').textContent = id ? '修改' + typeLabel(activeType) + '配置' : '添加' + typeLabel(activeType) + '配置';
    var model = id && global.Models.getById ? global.Models.getById(id) : null;
    fillForm(model || Object.assign({ modelType: activeType }, PRESETS[activeType]));
  }
  function hideEditor() { editingId = null; editingModelIds = []; var panel = $('[data-mc-edit]'); if (panel) panel.hidden = true; }
  function syncEditorModelIdOptions(selectedValue) {
    // 编辑器打开期间，把 editingModelIds 同步进顶部表单的 modelId 下拉框
    var select = $('[data-mc-field="modelId"]');
    if (select) select.innerHTML = selectOptions(editingModelIds.slice(), selectedValue || '');
  }
  function setField(name, value) { var el = $('[data-mc-field="' + name + '"]'); if (el) el.value = value || ''; }
  function getField(name) { var el = $('[data-mc-field="' + name + '"]'); return el ? el.value.trim() : ''; }
  function updateTypeFields() {
    var selectedType = getField('modelType') || activeType;
    var languageOnly = $('.mc-language-only'); if (languageOnly) languageOnly.hidden = selectedType !== 'language';
    var select = $('[data-mc-field="modelId"]');
    if (select) {
      var current = select.value;
      var options;
      if (editingId) {
        // 编辑已有配置：用该配置自己的 ID 列表
        options = (editingModelIds.length ? editingModelIds.slice() : modelIdOptionsFor(selectedType));
        var editingModel = global.Models && global.Models.getById ? global.Models.getById(editingId) : null;
        if (!editingModel) options = editingModelIds.slice();
      } else {
        // 新建配置：默认为空（不再共享第一个语言模型的 ID 列表），由＋号手动添加
        options = editingModelIds.slice();
      }
      select.innerHTML = selectOptions(options, current);
    }
    var effortSelect = $('[data-mc-field="reasoningEffort"]');
    if (effortSelect && selectedType === 'language') {
      var modelId = getField('modelId');
      var editingM = (typeof editingId !== 'undefined' && editingId && global.Models && global.Models.getById) ? global.Models.getById(editingId) : null;
      var levels = global.ReasoningLevels && global.ReasoningLevels.listFor ? global.ReasoningLevels.listFor(modelId, editingM) : [{ value: 'medium', label: '中' }];
      effortSelect.innerHTML = levels.map(function (item) { return '<option value="' + esc(item.value) + '">' + esc(item.label || item.value) + '</option>'; }).join('');
    }
  }
  function fillForm(model) {
    setField('modelType', modelType(model)); setField('name', model.name); setField('endpoint', model.endpoint || model.baseUrl); setField('officialUrl', model.officialUrl);
    // 【P2 密钥安全·2026-11-23 对齐 panel-models】编辑已有配置时明文 key 不回显进 DOM：
    // 输入框恒空，仅占位符提示是否已保存；保存时空值=不提交 key 字段（见 collectForm）。
    // 清除密钥请用列表行内表单的「清空」按钮。
    var _keyField = $('[data-mc-field="apiKey"]');
    if (_keyField) {
      _keyField.value = '';
      _keyField.placeholder = model.apiKey ? '已保存(留空保持不变)' : '请输入火山方舟 API Key';
    }
    var modelIdSelect = $('[data-mc-field="modelId"]');
    if (modelIdSelect) modelIdSelect.value = model.modelId || '';
    updateTypeFields();
    var select = $('[data-mc-field="reasoningEffort"]');
    if (select && getField('modelType') === 'language') select.value = model.reasoningEffort || select.options[0].value;  }
  function collectForm() {
    var selectedType = getField('modelType') || activeType;
    // 【P2 密钥安全·2026-11-23】编辑已有配置时 key 留空=不提交该字段（undefined → Models.update
    // 跳过，已保存密钥保持不变）；新建路径照常提交输入值。👁 语义保留（查看的是新输入值）。
    var _keyVal = getField('apiKey');
    return { name: getField('name'), endpoint: getField('endpoint'), baseUrl: getField('endpoint'), officialUrl: getField('officialUrl'), apiKey: (editingId && !_keyVal) ? undefined : _keyVal, modelId: getField('modelId'), provider: 'ark', modelType: selectedType, reasoningEffort: selectedType === 'language' ? getField('reasoningEffort') : '', visible: editingId ? ((global.Models.getById(editingId) || {}).visible !== false) : true, imageGen: selectedType === 'vision', visionInput: selectedType === 'types_vision', visionInputFormats: selectedType === 'types_vision' ? ['url', 'base64'] : [] };
  }
  function saveEditor() {
    var data = collectForm();
    if (!data.name || !data.endpoint || !data.modelId) { toast('请填写名称、接口地址和模型 / Resource-Id', 'error'); return; }
    var operation = editingId ? global.Models.update(editingId, data) : global.Models.add(data);
    Promise.resolve(operation).then(function (result) {
      if (!result || !result.ok) { toast((result && result.error) || '保存失败', 'error'); return; }
      // 新建成功后，把编辑器会话里用＋号添加的临时 ID 列表一并落到新配置上
      var savedId = editingId || (result && (result.id || (result.data && result.data.id)));
      if (!savedId) { toast('✓ 已保存「' + (data.name || '') + '」配置'); hideEditor(); renderList(); return; }
      var persistIds = function () {
        if (!editingId && Array.isArray(editingModelIds) && global.Models && typeof global.Models.getById === 'function') {
          var target = global.Models.getById(savedId);
          if (target) {
            var ids = editingModelIds.filter(function (v) { return v && v !== data.modelId; });
            target.modelIdOptions = ids;
            return Promise.resolve(global.Models.save()).catch(function () {});
          }
        }
        return Promise.resolve();
      };
      Promise.resolve(persistIds()).then(function () { toast('✓ 已保存「' + (data.name || '') + '」配置'); hideEditor(); renderList(); });
    }).catch(function (error) { toast('保存出错：' + error.message, 'error'); });
  }
  function toggleDefault(id) {
    var model = global.Models.getById(id);
    if (!model) return;
    var willBeDefault = !model.isDefault;
    var doIt = willBeDefault && typeof global.Models.setDefaultForType === 'function'
      ? Promise.resolve(global.Models.setDefaultForType(id))
      : Promise.resolve(global.Models.update(id, { isDefault: willBeDefault }));
    doIt.then(function (result) {
      if (!result || !result.ok) { toast((result && result.error) || '默认设置失败', 'error'); renderList(); return; }
      toast(willBeDefault ? '已设为默认模型' : '已取消默认');
      renderList();
    }).catch(function (error) { toast('默认设置出错：' + error.message, 'error'); renderList(); });
  }
  function copyModel(id) { Promise.resolve(global.Models.clone(id)).then(function (result) { if (!result || !result.ok) { toast((result && result.error) || '复制失败', 'error'); return; } toast('已复制配置'); renderList(); }).catch(function (error) { toast('复制出错：' + error.message, 'error'); }); }
  function toggleVisible(id) {
    var model = global.Models.getById(id);
    if (!model) return;
    // `visible` only affects the conversational picker; non-language configs stay out of it.
    var next = model.visible === false;
    Promise.resolve(global.Models.setVisible(id, next)).then(function (result) {
      if (!result || !result.ok) { toast((result && result.error) || '切换可见性失败', 'error'); renderList(); return; }
      toast(next ? '已在模型选择器中显示' : '已在模型选择器中隐藏');
      renderList();
    }).catch(function (error) { toast('切换可见性出错：' + error.message, 'error'); renderList(); });
  }
  function moveModel(id, up) {
    // 在当前分类的可见列表中找到本条位置，与上/下一条交换全局顺序
    var items = listCache.filter(function (m) { return modelType(m) === activeType; });
    var idx = items.findIndex(function (m) { return m.id === id; });
    if (idx < 0) return;
    var swapWith = items[up ? idx - 1 : idx + 1];
    if (!swapWith) { toast(up ? '已经是第一个了' : '已经是最后一个了', 'info'); return; }
    var targetIdx = global.Models.list.indexOf(swapWith);
    if (!up) targetIdx++; // Models.move 对向后插入会做 targetIdx-- 补偿，向下移动需 +1 才能真正落到下方模型之后
    Promise.resolve(global.Models.move(id, targetIdx)).then(function (result) {
      if (!result || !result.ok) { toast((result && result.error) || '移动失败', 'error'); renderList(); return; }
      renderList();
    }).catch(function (error) { toast('移动出错：' + error.message, 'error'); renderList(); });
  }
  // ===== 模型配置管家：全局浮动聊天窗（多轮对话直接配置模型，不再每个模型一套输入框） =====
  var agentChat = {
    win: null, body: null, input: null, sendBtn: null,
    history: [],      // [{role, content}]（打开时从数据库长期记忆加载）
    busy: false,
    loaded: false     // 是否已从数据库加载过历史
  };

  // ===== 管家长期记忆：存数据库 config_agent_memory 表（独立于主会话，可后期管理） =====
  function agentMemoryLoad() {
    return fetch('/api/config-agent/memory').then(function (r) { return r.json(); })
      .then(function (res) {
        if (res && res.ok && Array.isArray(res.data)) return res.data;
        return [];
      }).catch(function () { return []; });
  }
  function agentMemorySave(action, role, content) {
    try {
      fetch('/api/config-agent/memory', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: action, role: role, content: content }) }).catch(function () {});
    } catch (e) {}
  }

  // ===== 管家线路下拉框：列出所有可用的语言模型 =====
  function fillAgentModelSelect() {
    try {
      var sel = agentChat.win && agentChat.win.querySelector('[data-agent-model-select]');
      if (!sel || !global.Models || !Array.isArray(global.Models.list)) return;
      var prev = sel.value;
      var langList = global.Models.list.filter(function (m) { return (m.modelType || 'language') === 'language' && m.enabled !== false && m.visible !== false; });
      sel.innerHTML = '';
      langList.forEach(function (m) {
        var opt = document.createElement('option');
        opt.value = m.id;
        opt.textContent = (m.name || m.modelId || '（未命名）') + ((m.apiKey || m.key) ? '' : '（无Key）');
        sel.appendChild(opt);
      });
      // 默认选中：当前活动模型 > 默认模型 > 第一个有 Key 的
      var cur = agentPickModel();
      sel.value = cur ? cur.id : (langList[0] && langList[0].id);
      if (!sel.value && prev) sel.value = prev;
    } catch (e) {}
  }

  function agentPickModel() {
    // 优先：管家聊天窗线路下拉框选中的模型
    try {
      var sel = agentChat.win && agentChat.win.querySelector('[data-agent-model-select]');
      if (sel && sel.value) {
        var picked = global.Models.getById(sel.value);
        if (picked && picked.endpoint && (picked.apiKey || picked.key)) return picked;
      }
    } catch (e) {}
    var model = null;
    try {
      if (global.Models && global.Models.activeId) {
        var active = global.Models.getById(global.Models.activeId);
        if (active && active.endpoint && (active.apiKey || active.key)) model = active;
      }
    } catch (e) { model = null; }
    if (!model && global.Models && typeof global.Models.getDefaultFor === 'function') {
      // 【三级降级】官网下发默认 → 本地默认 → 空白（绝不取列表第一个）
      model = global.Models.getDefaultFor('language') || null;
    }
    return model;
  }

  function agentMsgHtml(role, text) {
    var isUser = role === 'user';
    return '<div style="margin:6px 0;display:flex;justify-content:' + (isUser ? 'flex-end' : 'flex-start') + ';">' +
      '<div style="max-width:86%;padding:7px 10px;border-radius:10px;font-size:12px;line-height:1.6;white-space:pre-wrap;word-break:break-word;' +
      (isUser
        ? 'background:#2b6cb8;color:#fff;'
        : 'background:var(--bg2,rgba(255,255,255,0.06));border:1px solid var(--border,rgba(255,255,255,0.12));color:var(--text,#dfe6ee);') +
      '">' + esc(text).replace(/\n/g, '<br>') + '</div></div>';
  }

  function agentScroll() {
    if (agentChat.body) agentChat.body.scrollTop = agentChat.body.scrollHeight;
  }

  function agentAppend(role, text, skipSave) {
    agentChat.history.push({ role: role, content: text });
    // 持久化到数据库长期记忆（工具提示等临时消息用 skipSave 跳过）
    if (!skipSave) agentMemorySave('append', role, text);
    var node = null;
    if (agentChat.body) { agentChat.body.insertAdjacentHTML('beforeend', agentMsgHtml(role, text)); agentScroll(); node = agentChat.body.lastElementChild; }
    return node;
  }

  function closeAgentChat() {
    if (agentChat.win) agentChat.win.style.display = 'none';
  }

  function openAgentChat() {
    if (agentChat.win) {
      agentChat.win.hidden = false;
      agentChat.win.style.display = 'flex';
      fillAgentModelSelect(); // 每次打开刷新线路列表
      if (agentChat.input) agentChat.input.focus();
      return;
    }
    var win = document.createElement('div');
    win.style.cssText = 'position:fixed;right:18px;top:50%;transform:translateY(-50%);width:340px;max-width:calc(100vw - 36px);height:480px;max-height:calc(100vh - 60px);' +
      'display:flex;flex-direction:column;border-radius:12px;border:1px solid var(--border,rgba(255,255,255,0.15));' +
      'background:var(--bg,#1b1f27);box-shadow:0 8px 30px rgba(0,0,0,.35);z-index:99990;overflow:hidden;';
    win.innerHTML =
      '<div style="display:flex;align-items:center;justify-content:space-between;padding:10px 12px;border-bottom:1px solid var(--border,rgba(255,255,255,0.12));flex:none;">' +
      '  <b style="font-size:13px;">⚙️ 模型配置管家</b>' +
      '  <span style="display:flex;align-items:center;gap:6px;">' +
      '    <select data-agent-model-select title="选择管家使用的模型线路" style="max-width:120px;font-size:11px;padding:3px 4px;border-radius:6px;"></select>' +
      '    <button type="button" data-agent-clear title="清空当前对话（保留长期记忆）" style="border:none;background:transparent;color:var(--text,#dfe6ee);cursor:pointer;font-size:13px;padding:2px 6px;">🧹</button>' +
      '    <button type="button" data-agent-close title="关闭" style="border:none;background:transparent;color:var(--text,#dfe6ee);cursor:pointer;font-size:15px;line-height:1;padding:2px 6px;">×</button>' +
      '  </span>' +
      '</div>' +
      '<div data-agent-body style="flex:1;overflow-y:auto;padding:8px 12px;min-height:0;"></div>' +
      '<div style="flex:none;display:flex;gap:6px;padding:8px 10px;border-top:1px solid var(--border,rgba(255,255,255,0.12));" data-voice-box>' +
      '  <button type="button" class="voice-btn mc-agent-voice" title="语音输入" style="flex:none;border:none;cursor:pointer;padding:6px;border-radius:8px;line-height:0;"><svg viewBox="0 0 24 24" fill="currentColor" stroke="none" width="16" height="16"><path d="M12 14a3 3 0 0 0 3-3V5a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-3.08A7 7 0 0 0 19 11h-2z"/></svg></button>' +
      '  <textarea class="mc-agent-input" data-mc-agent-input rows="3" placeholder="如：帮我加上这家模型…（Enter 发送，Shift+Enter 换行）" style="flex:1;min-width:0;padding:7px 10px;border-radius:8px;border:1px solid var(--border,rgba(255,255,255,0.15));background:var(--bg2,rgba(255,255,255,0.05));color:var(--text,#dfe6ee);font-size:12px;box-sizing:border-box;resize:vertical;line-height:1.5;font-family:inherit;"></textarea>' +
      '  <button type="button" class="mc-btn mc-btn-primary" data-agent-send style="flex:none;">发送</button>' +
      '</div>';
    document.body.appendChild(win);
    agentChat.win = win;
    agentChat.body = win.querySelector('[data-agent-body]');
    agentChat.input = win.querySelector('[data-mc-agent-input]');
    agentChat.sendBtn = win.querySelector('[data-agent-send]');
    fillAgentModelSelect();
    win.querySelector('[data-agent-model-select]').onchange = function () {
      var m = agentPickModel();
      if (m) agentAppend('assistant', '已切换管家线路：' + (m.name || m.modelId || '（未命名）'), true);
    };
    win.querySelector('[data-agent-close]').onclick = function () { win.style.display = 'none'; };
    win.querySelector('[data-agent-clear]').onclick = function () {
      // 只清空当前对话窗口的显示，不删除数据库长期记忆（长期记忆需要跨对话保留）
      agentChat.history = [];
      agentChat.body.innerHTML = '';
      agentAppend('assistant', '已清空当前对话（长期记忆已保留）。你好，我是模型配置管家。直接告诉我要加/改哪个模型即可，我会帮你把名称、接口地址、API Key、模型 ID 写进配置。');
    };
    agentChat.sendBtn.onclick = sendAgentMessage;
    agentChat.input.addEventListener('keydown', function (event) {
      // 聊天窗挂在 body 下，不在设置面板 root 内，需单独监听回车发送
      if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        sendAgentMessage();
      }
    });
    // 打开时从数据库长期记忆加载历史聊天（跨重启保留，不再每次都是新对话）
    if (!agentChat.loaded) {
      agentChat.loaded = true;
      agentMemoryLoad().then(function (rows) {
        if (rows.length) {
          agentChat.history = rows.map(function (r) { return { role: r.role, content: r.content || '' }; });
          if (agentChat.body) {
            agentChat.body.innerHTML = agentChat.history.map(function (m) { return agentMsgHtml(m.role, m.content); }).join('');
            agentScroll();
          }
        } else {
          agentAppend('assistant', '你好，我是模型配置管家。直接告诉我要加/改哪个模型即可，我会帮你把名称、接口地址、API Key、模型 ID 写进配置。当前选中的模型信息会自动带上。');
        }
        if (agentChat.input) agentChat.input.focus();
      });
    } else if (!agentChat.history.length) {
      agentAppend('assistant', '你好，我是模型配置管家。直接告诉我要加/改哪个模型即可，我会帮你把名称、接口地址、API Key、模型 ID 写进配置。当前选中的模型信息会自动带上。');
    }
    if (agentChat.input) agentChat.input.focus();
  }

  var _agentAbortCtrl = null; // 管家聊天窗当前请求的 AbortController，用于「停止」
  function sendAgentMessage() {
    // 请求中点击 = 停止
    if (agentChat.busy) {
      if (_agentAbortCtrl) { try { _agentAbortCtrl.abort(); } catch (e) {} }
      return;
    }
    var input = agentChat.input;
    var text = input ? input.value.trim() : '';
    if (!text) return;
    var model = agentPickModel();
    if (!model || !model.endpoint || !(model.apiKey || model.key)) {
      openAgentChat();
      agentAppend('assistant', '⚠️ 未找到可用的语言模型配置（endpoint / API Key 缺失），请先在对话里选好线路并配置保存。');
      return;
    }
    if (input) input.value = '';
    // 首条消息自动附带当前选中模型信息，方便管家直接配置
    var prompt = text;
    if (!agentChat.history.some(function (m) { return m.role === 'user'; })) {
      prompt = '当前选中的模型信息：\n模型名称：' + (model.name || '（未命名）') +
        '\n接口地址：' + (model.endpoint || '') +
        '\n官网地址：' + (model.officialUrl || '（未填写）') +
        '\n\n用户指令：' + text;
    }
    openAgentChat();
    agentAppend('user', text);
    // 占位「发送中」节点单独记录，finish 时精确替换它（工具提示消息会插到它后面，
    // 旧实现按「最后一个气泡」替换会覆盖错节点，导致界面永远卡在「发送中」）
    var placeholderNode = agentAppend('assistant', '⏳ 发送中，管家正在处理…', true);
    agentChat.busy = true;
    _agentAbortCtrl = (typeof AbortController !== 'undefined') ? new AbortController() : null;
    if (agentChat.sendBtn) { agentChat.sendBtn.disabled = false; agentChat.sendBtn.textContent = '停止'; agentChat.sendBtn.style.background = '#d1242f'; }

    var messages = agentChat.history.slice(0, -1).map(function (m) { return { role: m.role, content: m.content }; });
    messages.push({ role: 'user', content: prompt });

    // ===== 注入朱峰智能体工具（精简白名单 7 个：读文件/写文件/替换/校验等）=====
    var tools = [];
    try {
      if (global.Tools && typeof global.Tools.getDefinitions === 'function') {
        // 临时取极简分类定义（不影响其他对话的分类状态）
        var _savedCid = global.Tools.currentChatId;
        global.Tools.currentChatId = '__config_agent__';
        global.Tools.chatCategories = global.Tools.chatCategories || {};
        var _savedCat = global.Tools.chatCategories['__config_agent__'];
        global.Tools.chatCategories['__config_agent__'] = '极简';
        var _all = global.Tools.getDefinitions({ compact: true }, '__config_agent__') || [];
        // ===== 管家精简白名单：只保留配置 models.json 真正需要的 7 个工具 =====
        var _whitelist = ['read_file', 'read_lines', 'write_file', 'replace_text', 'run_code', 'search_in_files', 'file_info'];
        tools = _all.filter(function (t) {
          var n = t && t.function && t.function.name;
          return n && _whitelist.indexOf(n) !== -1;
        });
        if (_savedCat === undefined) delete global.Tools.chatCategories['__config_agent__'];
        else global.Tools.chatCategories['__config_agent__'] = _savedCat;
        global.Tools.currentChatId = _savedCid;
      }
    } catch (e) { tools = []; }

    // ===== 工具循环：模型调工具 -> 前端执行 -> 结果回传 -> 再请求，直到给出正文 =====
    var MAX_TOOL_ROUNDS = 15;
    var runRound = function (msgs, round) {
      var payload = {
        model: model.modelId,
        messages: msgs,
        stream: false,
        _loop_mode: 'config_agent' // 后端据此注入模型配置管家提示词
      };
      if (tools.length) { payload.tools = tools; payload.tool_choice = 'auto'; }

      return Promise.resolve((global.DB && typeof global.DB.proxy === 'function')
        ? global.DB.proxy(model.endpoint, headers, payload, _agentAbortCtrl ? _agentAbortCtrl.signal : undefined)
        : fetch('/api/proxy', { method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: _agentAbortCtrl ? _agentAbortCtrl.signal : undefined,
            body: JSON.stringify({ endpoint: model.endpoint, headers: headers, payload: payload }) }).then(function (r) { return r.json(); })
      ).then(function (data) {
        var inner = (data && (data.data !== undefined || data.error !== undefined || data.ok !== undefined)) ? data : { ok: true, data: data };
        if (inner.ok === false || inner.error) {
          var errTxt = inner.error || ('HTTP ' + (inner.status || ''));
          return '⚠️ ' + (typeof errTxt === 'string' ? errTxt : JSON.stringify(errTxt));
        }
        var resp = inner.data;
        var reply = resp && resp.choices && resp.choices[0] && resp.choices[0].message;
        if (!reply) return (resp && resp.raw) ? String(resp.raw).slice(0, 500) : '(空回复，模型未返回内容，请重试或换一条线路)';

        var tcs = reply.tool_calls;
        if (tcs && tcs.length && round < MAX_TOOL_ROUNDS && global.Tools && typeof global.Tools.execute === 'function') {
          // 追加 assistant tool_calls 消息
          msgs.push({ role: 'assistant', content: reply.content || '', tool_calls: tcs.map(function (tc) {
            return { id: tc.id, type: 'function', function: tc.function }; }) });
          // 依次执行工具并追加 tool 结果
          var execChain = Promise.resolve();
          tcs.forEach(function (tc) {
            execChain = execChain.then(function () {
              var toolName = tc.function && tc.function.name;
              var args = {};
              try { args = JSON.parse((tc.function && tc.function.arguments) || '{}'); } catch (e) {}
              var resultTxt;
              try {
                var ret = global.Tools.execute(toolName, args, {});
                if (ret && typeof ret.then === 'function') {
                  return ret.then(function (r) { return r; }).catch(function (e) { return { success: false, message: String(e) }; });
                }
                return ret;
              } catch (e) { return { success: false, message: '工具执行异常：' + e }; }
              // 同步结果包装（下一行仅在异步分支外的兜底，实际在 then 中处理）
            }).then(function (ret) {
              var ok = !ret || ret.success !== false && !ret.pending;
              var body = ret ? (ret.message !== undefined ? String(ret.message) : JSON.stringify(ret)) : '（无返回）';
              if (ret && ret.pending) body = '用户尚未回答：' + (ret.question || '');
              else if (ret && ret.content !== undefined && ret.message === undefined) body = String(ret.content);
              msgs.push({ role: 'tool', tool_call_id: tc.id, content: (ret && ret.success === false ? '❌ ' : '') + body.slice(0, 8000) });
              agentAppend('assistant', '🔧 已调用工具：' + (tc.function && tc.function.name) + (ok ? '' : '（执行出错）'), true);
            });
          });
          return execChain.then(function () { return runRound(msgs, round + 1); });
        }

        var txt = reply.content || '';
        if (!txt && reply.reasoning_content) txt = '（模型只输出了思考内容，未给出正文）\n' + reply.reasoning_content;
        if (!txt && resp.raw) txt = String(resp.raw).slice(0, 500);
        if (!txt && tcs && tcs.length) txt = '⚠️ 已达到最大工具调用轮数（15轮）仍未给出最终回复。\n可能原因：模型不支持 Function Calling，或线路响应异常。\n建议在管家窗口顶部下拉框换一条线路后重试。\n\n最近一次工具调用：' + tcs.map(function (t) { return (t.function && t.function.name) || '?'; }).join(', ');
        return txt || '(空回复，模型未返回内容，请重试或换一条线路)';
      });
    };

    var finish = function (txt) {
      agentChat.busy = false;
      _agentAbortCtrl = null;
      if (agentChat.sendBtn) { agentChat.sendBtn.disabled = false; agentChat.sendBtn.textContent = '发送'; agentChat.sendBtn.style.background = ''; }
      // 修正 history：移除占位条目，并把工具提示等临时 assistant 消息从历史里排除，
      // 把最终回复放在最后（与界面一致），再持久化
      var pi = -1;
      for (var h = agentChat.history.length - 1; h >= 0; h--) {
        if (agentChat.history[h].role === 'assistant' && agentChat.history[h].content === '⏳ 发送中，管家正在处理…') { pi = h; break; }
      }
      if (pi >= 0) {
        // 替换占位为最终回复
        agentChat.history[pi].content = txt;
        // 数据库 replace_last 只更新最后一条 assistant；若占位不是最后一条，
        // 先删除占位之后的所有临时条目再写回
        agentChat.history = agentChat.history.slice(0, pi + 1);
      }
      agentMemorySave('replace_last', 'assistant', txt);
      // 界面：优先精确替换占位节点；找不到再退回替换最后一个「发送中」文本节点
      if (agentChat.body) {
        var target = null;
        if (placeholderNode && placeholderNode.parentNode === agentChat.body) target = placeholderNode;
        else {
          var nodes2 = agentChat.body.children;
          for (var n = nodes2.length - 1; n >= 0; n--) {
            if (nodes2[n].textContent.indexOf('⏳ 发送中') !== -1) { target = nodes2[n]; break; }
          }
        }
        if (target) target.outerHTML = agentMsgHtml('assistant', txt);
        else agentAppend('assistant', txt, true);
        agentScroll();
      }
      renderList();
    };

    // 【A5-3 20261123】掩码 key 优先走 keyid 协议（agent-02-loop-core.js 的全局 _zfAuthHeader；
    // typeof 守卫防脚本加载顺序差异），真 key 原样透传不受影响
    var headers = Object.assign({ 'Content-Type': 'application/json' }, model.headers || {},
      { 'Authorization': (typeof _zfAuthHeader === 'function')
          ? _zfAuthHeader(model)
          : 'Bearer ' + (model.apiKey || model.key || '') });

    runRound(messages, 0).then(function (txt) { finish(txt); })
      .catch(function (err) {
        var aborted = err && (err.name === 'AbortError' || /abort/i.test(String(err && err.message || '')));
        finish(aborted ? '⏹ 已停止生成。' : '⚠️ 请求失败：' + (err && err.message ? err.message : err));
      });
  }


  function openOfficial(item) {
    var input = item.querySelector('[data-inline-field="officialUrl"]');
    var url = input ? input.value.trim() : '';
    if (!url) { toast('未填写官网地址，请先在表单中填写', 'error'); return; }
    if (!/^https?:\/\//i.test(url)) url = 'https://' + url;
    try { global.open(url, '_blank', 'noopener'); } catch (error) { toast('打开官网失败：' + error.message, 'error'); }
  }
  function clearInlineKey(item) {
    var input = item.querySelector('[data-inline-field="apiKey"]');
    if (!input) return;
    if (!input.value) { toast('API Key 已经是空的'); return; }
    input.value = '';
    // 【P2 密钥安全·2026-11-23】value 恒空方案下，空输入默认=留空保持不变；
    // 「清空」是显式清除动作：打 clearKey 标，inlineData 看到标记才提交空 key 真正清除。
    input.dataset.clearKey = '1';
    input.focus();
    toast('已清空 API Key，点击「提交」保存生效', 'info');
  }
  function deleteModel(id) {
    var model = global.Models.getById(id);
    // 朱峰官方管理模型：禁止删除
    if (model && (model.zfManaged || model.zfPinned)) { toast('「' + model.name + '」是朱峰官方线路，不可删除', 'error'); return; }
    if (!model || !global.confirm('确认删除「' + model.name + '」？')) return;
    Promise.resolve(global.Models.remove(id)).then(function (result) { if (!result || !result.ok) { toast((result && result.error) || '删除失败', 'error'); return; } renderList(); });
  }
  function changeModelType(id, selectedType) {
    var model = global.Models.getById(id);
    if (!model || !selectedType || selectedType === modelType(model)) return;
    var patch = { modelType: selectedType, imageGen: selectedType === 'vision' ? !!model.imageGen : false, visionInput: selectedType === 'types_vision', visionInputFormats: selectedType === 'types_vision' ? ['url', 'base64'] : [], reasoningEffort: selectedType === 'language' ? (model.reasoningEffort || 'medium') : '' };    Promise.resolve(global.Models.update(id, patch)).then(function (result) {
      if (!result || !result.ok) { toast((result && result.error) || '模型类型切换失败', 'error'); renderList(); return; }
      toast('已切换为' + typeLabel(selectedType));
      renderList();
    }).catch(function (error) { toast('模型类型切换出错：' + error.message, 'error'); renderList(); });
  }

  global.ModelConfigRewrite = { mount: mount, refresh: refresh, render: renderList, openAgentChat: openAgentChat, closeAgentChat: closeAgentChat };
  // Keep the existing settings panel integration point intact.
  global.App = global.App || {};
  global.App.renderModelPanel = mount;

})(window);
