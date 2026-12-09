
/* 自研对话框 shim 已抽取至公共 zf-dialog-shim.js（S4 去重 2026-11-22），本文件不再重复注入 */

// ========== app-quick-create.js - Tab/双击 快速创建条 =========
// 【重构 2026-11-23 第2轮】照抄对话框底部输入壳的极简形态（用户参考图）：
// 一个输入框独占首行 + 下面一排按钮（＋上传图片/文件夹菜单 / 🎤语音 …… 右下角 模型选择器 + 发送）。
// 【用户令 2026-11-23】① 不再单设 📁 图标：文件夹路径走「＋」菜单，直接附带上次使用的路径
//（全局记忆 UserSettings.lastFolderPath，首次无记录时选一次并记住）。
// ② 模型选择不重复造轮子：直接复用对话框同款 _initModelPicker（挂桩 chat 对象，
//    默认模型跟随上一个对话的选择，点开可调 模型线路/模型ID/思考强度，习惯记忆全继承）。
// 发送后：用所选模型走 App.createChatBox + sendToModel 全套原有流程，然后自动聚焦新对话输入框。
// 呼出通道：Tab / 画布空白右键（非总览态）/ 总览(缩小整理)态左键双击空白。总览态右键=批量问题面板（zf-organize-batch-entry.js 接管）。
(function () {
  'use strict';

  let bar = null;           // 快速创建条 DOM
  let overlay = null;       // 聚焦遮罩
  let inputEl = null;       // 输入框
  // 【2026-11-29 用户令】快速输入框示例文案池：30 条随机轮换，每次打开换一条（不与上次重复），替代固定文案
  const QC_PLACEHOLDERS = [
    '帮我找一下这段代码的 bug…（可直接粘贴报错）',
    '画一张赛博朋克城市夜景…',
    '写一首关于秋天的小诗',
    '总结这个网页的要点…（贴链接）',
    '把这段中文翻译成英文…',
    '帮我写一封请假邮件',
    '分析这张截图的 UI 问题…（贴图）',
    '出 10 个产品名，要带「峰」字',
    '用 Python 写个批量重命名脚本',
    '帮我润色这段文案…',
    '制定一份一周健身计划',
    '解释一下量子纠缠，说人话',
    '帮我想 5 个短视频脚本开头',
    '把 PDF 里的表格整理成 Excel',
    '写个正则：匹配手机号',
    '复盘这次上线事故，列个时间线',
    '帮孩子出 10 道口算题',
    '把这段对话整理成会议纪要',
    '给我的 README 写个英文版',
    '随机讲一个冷知识',
    '帮我起个抓眼球的公众号标题',
    '写个 SQL：查近 7 天活跃用户',
    '评价一下这个 LOGO 设计…（贴图）',
    '用一句话介绍我的项目',
    '列个东京旅行清单',
    '生成一张极简主义头像…（可贴参考图）',
    '把这篇长文压缩成 3 句话',
    '写个爬虫抓豆瓣 Top250',
    '今天吃什么？帮我随机决定',
    '帮我想 3 个周末去哪儿玩的方案'
  ];
  let _qcLastPh = -1;
  function qcPickPlaceholder() {
    let i;
    do { i = Math.floor(Math.random() * QC_PLACEHOLDERS.length); } while (i === _qcLastPh && QC_PLACEHOLDERS.length > 1);
    _qcLastPh = i;
    return QC_PLACEHOLDERS[i];
  }
  let sending = false;      // 防重复提交
  let qcDraft = '';         // 【2026-12-04 任务4】快速创建草稿：发送失败/误关不丢稿，成功发送才清
  let pendingImgs = [];     // 待发送图片 [{ dataUrl, name }]
  /* 【fix 2026-12-25「粘贴图片第一次发送不上去」】仍在 FileReader 读取中的图片计数：
     粘贴/选图→立即点发送时读取尚未完成，pendingImgs 还是空的，首送不带图、二送才带。
     submit() 发送前等待该计数清零（对齐主对话框 app-upload.js 的 waitForPendingImages 防护）。 */
  let qcImgReading = 0;
  let pendingTexts = [];    // 待附加附件文本（文件夹路径等）
  let mpChat = null;        // 桩对话对象：模型选择器状态容器（复用对话框 _initModelPicker）

  function esc(s) {
    return String(s == null ? '' : s).replace(/[<>&"]/g, function (c) {
      return ({ '<': '&lt;', '>': '&gt;', '&': '&amp;', '"': '&quot;' })[c];
    });
  }
  // 上一个对话使用的模型（默认选中项）
  // 优先级：用户习惯（持久化保存的上次选择）> 上一个对话的模型
  function getLastUsedModelId() {
    try {
      if (window.UserSettings && UserSettings.get) {
        var h = UserSettings.get('lastModelSelection', null);
        if (h && h.modelId) return String(h.modelId);
      }
      var App = window.App;
      var boxes = App && App.chatBoxes;
      if (boxes && boxes.length) {
        var b = boxes[boxes.length - 1];
        if (b && b.modelId) return String(b.modelId);
      }
    } catch (e) {}
    return '';
  }

  // ---------- 样式注入 ----------
  function injectStyles() {
    if (document.getElementById('qcStyles')) return;
    const st = document.createElement('style');
    st.id = 'qcStyles';
    st.textContent = `
/* ---------- 遮罩：让整个画面只聚焦这一个输入框 ---------- */
#qcOverlay {
  position: fixed; inset: 0; z-index: 99999; display: none;
  /* 半透明遮罩：轻微压暗四周，聚焦输入框；不用 blur（避免大画布重绘卡顿），透明度够低不影响透视画布 */
  background: rgba(8, 10, 16, .35);
}
#qcOverlay.open { display: block; }

#qcQuickBar {
  position: fixed; left: 50%; top: calc(34% + 50px); transform: translate(-50%, -50%);
  z-index: 100000; display: none; flex-direction: column; gap: 0;
  /* 【收敛 2026-11-23 第4轮】面板本体退化为纯定位容器：透明无边框无投影，全场只留输入壳一个框 */
  background: transparent; border: none; box-shadow: none;
  border-radius: 18px; padding: 0;
  width: min(620px, calc(100vw - 48px));
}
#qcQuickBar.open { display:flex; }

/* ---------- 输入外壳：全场唯一的框——包住 3 行输入区 + 底部图标排，无边框，靠渐变底+深投影显形 ---------- */
#qcQuickBar .qc-inputwrap {
  border-radius: 18px;
  background: linear-gradient(180deg, rgba(30, 32, 44, .85), rgba(15, 16, 24, .78));
  backdrop-filter: blur(18px) saturate(1.25); -webkit-backdrop-filter: blur(18px) saturate(1.25);
  border: none;
  box-shadow:
    0 10px 28px rgba(0,0,0,.45),
    0 26px 68px rgba(0,0,0,.40);
  padding: 2px 10px 6px;
  display: flex; flex-direction: column;
}
/* 聚焦不加描边框：只把投影略微加深 */
#qcQuickBar .qc-inputwrap:focus-within {
  box-shadow:
    0 10px 30px rgba(0,0,0,.50),
    0 26px 72px rgba(0,0,0,.44);
}

/* ---------- 输入框：独占首行，默认 3 行高；去一切框感（防全局皮肤给 textarea 加底/框） ---------- */
#qcQuickBar .qc-input {
  display: block; width: 100%; box-sizing: border-box;
  border: none !important; outline: none !important; background: transparent !important; box-shadow: none !important;
  font-size: 15px; color: #fff; padding: 10px 6px 6px; letter-spacing: .2px;
  font-family: "Segoe UI", "Microsoft YaHei", system-ui, sans-serif;
  text-shadow: 0 1px 2px rgba(0,0,0,.3);
  resize: none; overflow-y: auto; min-height: 76px; max-height: 200px; line-height: 1.5;
}
#qcQuickBar .qc-input::placeholder { color: rgba(255,255,255,.35); }

/* ---------- 按钮排：＋ 🎤 📁 ……（右下角）模型名▾ 发送 ---------- */
#qcQuickBar .qc-btnrow {
  display: flex; align-items: center; gap: 2px;
}
#qcQuickBar .qc-btnrow .qc-spacer { flex: 1; }

#qcQuickBar .qc-icon-btn {
  flex-shrink: 0; cursor: pointer; padding: 5px;
  background: transparent !important; border: none !important; box-shadow: none !important; color: rgba(255,255,255,.62);
  display: inline-flex; align-items: center; justify-content: center;
  width: 28px; height: 28px; border-radius: 8px;
  transition: color .15s, background .15s;
}
#qcQuickBar .qc-icon-btn:hover { color: #fff; background: transparent !important; }
#qcQuickBar .qc-icon-btn svg { width: 17px; height: 17px; pointer-events: none; }

/* ---------- 模型选择器：复用对话框同款 _initModelPicker（.model-picker-wrap/btn/menu 全局样式直接生效），
   这里只做外观融入：透明底融入按钮排，与对话框底部同待遇 ---------- */
#qcQuickBar .model-picker-wrap {
  margin-left: auto;                 /* 模型靠右，发送紧随其后（与对话框底部同布局） */
  position: relative; max-width: 60%;
}
#qcQuickBar .model-picker-btn {
  background: transparent !important; border: none !important; box-shadow: none !important;
  color: rgba(255,255,255,.72); font-size: 12px;
  padding: 5px 8px; border-radius: 8px; max-width: 220px;
  gap: 3px;
  transition: background-color .15s, color .15s;
}
#qcQuickBar .model-picker-btn:hover { background: transparent !important; color: #fff; }
#qcQuickBar .model-picker-name { font-size: 12px; }
#qcQuickBar .model-picker-arrow { font-size: 10px; opacity: .7; }
/* 浮层挂到 body 时（mp-floating）层级必须压过创建条本体（z 100000） */
.model-picker-menu.mp-floating { z-index: 100002; }

/* ---------- 发送：对话框同款「小茶壶(神灯)」图标，第5轮去底色——与其余图标一致裸显，仅悬停淡底 ---------- */
#qcQuickBar .qc-send {
  flex-shrink: 0; border: none !important; cursor: pointer; margin-left: 4px;
  width: 28px; height: 28px; border-radius: 8px;
  background: transparent !important;
  color: rgba(255,255,255,.62) !important; line-height: 1;
  display: flex; align-items: center; justify-content: center;
  box-shadow: none !important;
  transition: color .15s, background .15s, transform .15s;
}
#qcQuickBar .qc-send svg { pointer-events: none; }
#qcQuickBar .qc-send:hover { color: #fff !important; background: transparent !important; box-shadow: none !important; }
#qcQuickBar .qc-send:active { transform: scale(.97); }
#qcQuickBar .qc-send:disabled { opacity: .5; cursor: default; }
/* 神灯火焰/烟雾粒子动画（缺级时静置不破型） */
#qcQuickBar .qc-send .a-flame { animation: qcFlame 1.6s ease-in-out infinite; transform-origin: 8px 10px; }
#qcQuickBar .qc-send .a-smoke { animation: qcSmoke 2.4s ease-in infinite; }
@keyframes qcFlame {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: .75; transform: scale(1.12) translateY(-.4px); }
}
@keyframes qcSmoke {
  0% { opacity: 0; transform: translateY(1px); }
  30% { opacity: .7; }
  100% { opacity: 0; transform: translateY(-2.5px); }
}

/* ---------- 下拉修正：模型线路的自绘下拉（mp-custom-drop）必须压过创建条本体 ---------- */
/* 创建条 z=100000、选择器浮层 mp-floating z=100001；drop 原默认 99999 会被创建条盖住 */
.mp-custom-drop { z-index: 100003 !important; }

/* ---------- 语音录音中：红色脉动 ---------- */
#qcQuickBar .voice-btn--rec { color: #ff6b6b !important; animation: qcVoicePulse 1.2s ease-in-out infinite; }
@keyframes qcVoicePulse {
  0%, 100% { opacity: 1; }
  50% { opacity: .45; }
}

/* ---------- ＋弹出菜单：上传图片 / 上传文件夹（上次路径直用） ---------- */
.qc-plus-menu {
  position: fixed; z-index: 100001; min-width: 190px;
  background: rgba(30,30,46,.85); border: none; /* 毛玻璃透明化，呼应主框风格 */
  backdrop-filter: blur(14px) saturate(1.2); -webkit-backdrop-filter: blur(14px) saturate(1.2);
  border-radius: 12px; padding: 6px; box-shadow: 0 12px 40px rgba(0,0,0,.5);
  opacity: 0; transform: translateY(6px); transition: opacity .15s, transform .15s;
  pointer-events: none;
}
.qc-plus-menu.show { opacity: 1; transform: translateY(0); pointer-events: auto; }
.qc-plus-menu .qc-menu-item {
  display: flex; align-items: center; gap: 8px; width: 100%;
  border: none; background: transparent; color: #ddd; cursor: pointer;
  font-size: 13px; padding: 8px 10px; border-radius: 8px; text-align: left;
}
.qc-plus-menu .qc-menu-item:hover { background: rgba(255,255,255,.1); color: #fff; }
.qc-plus-menu .qc-menu-item .qc-menu-sub { font-size: 10px; color: rgba(255,255,255,.4); margin-left: auto; max-width: 90px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

/* ---------- 待发送附件条（输入框与按钮排之间） ---------- */
#qcQuickBar .qc-attach-bar {
  display: none; flex-wrap: wrap; gap: 6px; align-items: center;
  padding: 2px 6px 4px;
}
#qcQuickBar .qc-attach-bar.has-items { display: flex; }
#qcQuickBar .qc-attach-item {
  display: inline-flex; align-items: center; gap: 5px;
  padding: 3px 8px; border: 1px solid rgba(255,255,255,.16); border-radius: 10px;
  background: rgba(255,255,255,.07); font-size: 11px; color: #ddd; max-width: 220px;
}
#qcQuickBar .qc-attach-item img { width: 20px; height: 20px; object-fit: cover; border-radius: 3px; }
#qcQuickBar .qc-attach-item .qc-attach-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 56px; font-size: 10px; }
#qcQuickBar .qc-attach-del {
  border: none; background: none; color: rgba(255,255,255,.55); cursor: pointer;
  font-size: 13px; padding: 0 2px; line-height: 1;
}
#qcQuickBar .qc-attach-del:hover { color: #ff6b6b; }

/* ---------- 主题适配（2026-11-23 第7轮）：纸白/亮主题联动——白纸壳墨字，与大师纸白一致 ---------- */
/* 壳：白纸渐变 + 淡墨投影（深投影换墨色，亮底上黑影才显形） */
[data-theme="light"] #qcQuickBar .qc-inputwrap,
[data-theme="paper"] #qcQuickBar .qc-inputwrap {
  background: linear-gradient(180deg, rgba(255,255,255,.94), rgba(246,245,240,.90));
  box-shadow:
    0 10px 28px rgba(38,36,31,.18),
    0 26px 68px rgba(38,36,31,.14);
}
[data-theme="light"] #qcQuickBar .qc-inputwrap:focus-within,
[data-theme="paper"] #qcQuickBar .qc-inputwrap:focus-within {
  box-shadow:
    0 10px 30px rgba(38,36,31,.22),
    0 26px 72px rgba(38,36,31,.16);
}
/* 文字/图标：墨色（base 的 !important 底色护甲只管 background，色字用同权重+更高特异度覆盖） */
[data-theme="light"] #qcQuickBar .qc-input,
[data-theme="paper"] #qcQuickBar .qc-input {
  color: #26241f !important; text-shadow: none !important;
}
[data-theme="light"] #qcQuickBar .qc-input::placeholder,
[data-theme="paper"] #qcQuickBar .qc-input::placeholder { color: rgba(38,36,31,.38); }
[data-theme="light"] #qcQuickBar .qc-icon-btn,
[data-theme="paper"] #qcQuickBar .qc-icon-btn,
[data-theme="light"] #qcQuickBar .model-picker-btn,
[data-theme="paper"] #qcQuickBar .model-picker-btn,
[data-theme="light"] #qcQuickBar .qc-send,
[data-theme="paper"] #qcQuickBar .qc-send { color: rgba(38,36,31,.62) !important; }
[data-theme="light"] #qcQuickBar .qc-icon-btn:hover,
[data-theme="paper"] #qcQuickBar .qc-icon-btn:hover,
[data-theme="light"] #qcQuickBar .model-picker-btn:hover,
[data-theme="paper"] #qcQuickBar .model-picker-btn:hover,
[data-theme="light"] #qcQuickBar .qc-send:hover,
[data-theme="paper"] #qcQuickBar .qc-send:hover { color: #26241f !important; }
/* 附件卡：墨描边淡墨底 */
[data-theme="light"] #qcQuickBar .qc-attach-item,
[data-theme="paper"] #qcQuickBar .qc-attach-item {
  border-color: rgba(38,36,31,.18); background: rgba(38,36,31,.05); color: #26241f;
}
[data-theme="light"] #qcQuickBar .qc-attach-del,
[data-theme="paper"] #qcQuickBar .qc-attach-del { color: rgba(38,36,31,.55); }
/* ＋弹出菜单：白纸底墨字 */
[data-theme="light"] .qc-plus-menu,
[data-theme="paper"] .qc-plus-menu {
  background: rgba(252,251,248,.96); box-shadow: 0 12px 40px rgba(38,36,31,.25);
}
[data-theme="light"] .qc-plus-menu .qc-menu-item,
[data-theme="paper"] .qc-plus-menu .qc-menu-item { color: #26241f; }
[data-theme="light"] .qc-plus-menu .qc-menu-item:hover,
[data-theme="paper"] .qc-plus-menu .qc-menu-item:hover { background: rgba(38,36,31,.08); color: #111; }
[data-theme="light"] .qc-plus-menu .qc-menu-item .qc-menu-sub,
[data-theme="paper"] .qc-plus-menu .qc-menu-item .qc-menu-sub { color: rgba(38,36,31,.4); }
    `;
    document.head.appendChild(st);
  }

  // ---------- 构建 UI ----------
  function build() {
    if (bar) return;
    injectStyles();
    overlay = document.createElement('div');
    overlay.id = 'qcOverlay';
    document.body.appendChild(overlay);
    overlay.addEventListener('mousedown', hide);
    bar = document.createElement('div');
    bar.id = 'qcQuickBar';

    // 【重构 2026-11-23 第3轮】照抄对话框底部输入壳布局：上=输入框独占首行（默认3行高），下=图标排包在壳内
    // ＋上传菜单 / 🎤语音 ……（spacer）…… 模型选择器(对话框同款) 发送(对话框同款小茶壶·神灯)
    // 【用户令 2026-11-23】① 不设 📁 图标：文件夹路径收进 ＋ 菜单，直接用上次路径
    // ② 模型选择器直接复用对话框 _initModelPicker（同款 DOM 结构 + 桩 chat）
    // 隐藏 .chatbox-body：模型选择器切换线路/ID/强度时会 addMsg 系统提示，这里作为静默接收槽
    bar.innerHTML =
      '<div class="chatbox-body" hidden style="display:none"></div>' +
      '<div class="qc-inputwrap">' +
        '<textarea class="qc-input" rows="3" placeholder="输入内容，可直接粘贴图片 / 文字…"></textarea>' +
        '<div class="qc-attach-bar"></div>' +
        '<div class="qc-btnrow">' +
          '<div class="qc-team-ctr" title="创建数量：1 窗（单窗）—— 左键 +1 / 右键 −1（2~10 窗发送即自动建组，组档案重启不丢）" style="display:inline-flex;align-items:center;gap:3px;background:none;border:none;padding:2px 4px;cursor:pointer;user-select:none;">' +
            '<span class="qc-tc-avatar" style="font-size:13px;line-height:1;">👥</span>' +
            '<span class="qc-tc-n" style="min-width:14px;text-align:center;font-size:12px;font-weight:600;color:rgba(223,232,255,.75);">2</span>' +
          '</div>' +
          '<button class="qc-icon-btn qc-plus" type="button" title="上传图片 / 附带上次文件夹路径"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" width="17" height="17"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg></button>' +
          '<button class="qc-icon-btn voice-btn qc-voice" type="button" title="语音输入"><svg viewBox="0 0 24 24" fill="currentColor" stroke="none" width="16" height="16"><path d="M12 14a3 3 0 0 0 3-3V5a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-3.08A7 7 0 0 0 19 11h-2z"/></svg></button>' +
          '<div class="qc-proj-pill" id="qcProjPill" title="归属项目（悬停显示完整路径 · 点击更换）" style="display:inline-flex;align-items:center;gap:4px;max-width:180px;padding:2px 8px;border-radius:10px;background:rgba(120,150,255,.12);border:1px solid rgba(120,150,255,.35);cursor:pointer;user-select:none;flex-shrink:0;">📁 <span class="qc-proj-name" style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:12px;color:rgba(223,232,255,.8);">…</span></div>' +
          '<span class="qc-spacer"></span>' +
          '<div class="model-picker-wrap">' +
            '<button class="model-picker-btn" title="点击选择模型 / 模型ID / 思考强度（与对话框同款）"><span class="model-picker-name">未选择模型</span><span class="model-picker-arrow">▾</span></button>' +
            '<div class="model-picker-menu mp-horizontal" hidden>' +
              '<div class="mp-cats"></div>' +
              '<div class="mp-row">' +
                '<select class="mp-line-select" title="选择大模型"></select>' +
                '<select class="mp-modelid-input" title="选择模型 ID"></select>' +
                '<select class="mp-re-input" title="思考强度（reasoning_effort）"></select>' +
              '</div>' +
            '</div>' +
          '</div>' +
          '<button class="qc-send" type="button" title="发送"><svg viewBox="0 0 24 24" fill="currentColor" width="18" height="18" aria-hidden="true"><path d="M4.6 13.8c0-2.9 3.1-4.7 7.4-4.7 2.1 0 4 .5 5.4 1.3.9-.6 1.7-1.5 2.1-2.5.15-.4.75-.35.85.05.35 1.5-.1 3.2-1.2 4.4.3.5.45 1 .45 1.5 0 2.6-3.2 4.3-7.6 4.3s-7.4-1.7-7.4-4.3z"/><path d="M12 7.4c.5-1.2 1.7-2 3-2h1.2c.4 0 .4.6 0 .6H15c-1 0-2 .7-2.3 1.7l-.7-.3z"/><path d="M4.2 12.2c-1.3.3-2.2 1.2-2.2 2.3 0 1.1.9 2 2.2 2.3l.4-.9c-.9-.2-1.5-.8-1.5-1.4s.6-1.2 1.5-1.4l-.4-.9z"/><circle cx="12" cy="8" r="1.3"/><g class="aladdin-fx"><path class="a-flame" d="M4.6 11.2c-1.1-1-1.2-2.6-.2-4 .2 1 .8 1.5 1.6 1.4-.5-1.4.1-2.6 1.3-3.3-.4 1.2.1 1.9.9 2.6.8.7 1.2 1.7.8 2.8-.5 1.3-1.5 1.9-2.7 1.9-.7 0-1.3-.5-1.7-1.4z"/><circle class="a-smoke" cx="6.5" cy="6" r="1.1"/><circle class="a-smoke" cx="8" cy="4.6" r=".9" style="animation-delay:.15s"/><circle class="a-smoke" cx="4.8" cy="4.4" r=".8" style="animation-delay:.3s"/></g></svg></button>' +
        '</div>' +
      '</div>';
    document.body.appendChild(bar);
    inputEl = bar.querySelector('.qc-input');
    const sendBtn = bar.querySelector('.qc-send');
    const plusBtn = bar.querySelector('.qc-plus');
    const teamCtr = bar.querySelector('.qc-team-ctr');

    // 【v10.4 简约化 2026-11-29 用户令】去掉 [−][+] 按钮框：只留 👥 头像 + 数字，左键点击 = 加一窗，右键 = 减一窗；
    // 组队态仅数字变亮蓝区分（无框无底色，简约风）。v10.3 显性按钮版作废（用户嫌按钮框不够简约）。
    const tcN = teamCtr.querySelector('.qc-tc-n');
    /* 【默认 2 窗 2026-11-30 用户令「快速新建默认就给2个人」】未设置过(qcTeamMode 为 null)=新默认 2；用户显式右键减到 1 会持久化 'solo'，尊重用户选择显示 1 */
    function tcRead() { try { const raw = localStorage.getItem('qcTeamMode'); if (raw === 'solo') return 1; const v = parseInt(raw, 10); return (v >= 2 && v <= 10) ? v : 2; } catch (e) { return 2; } }
    function tcPaint(n) {
      tcN.textContent = String(n);
      tcN.style.color = n >= 2 ? '#8fb3ff' : 'rgba(223,232,255,.75)';
      teamCtr.title = '创建数量：' + n + ' 窗' + (n >= 2 ? '（组队态，发送即自动建组）' : '（单窗）') + ' —— 左键 +1 / 右键 −1';
    }
    function tcWrite(n) {
      try { localStorage.setItem('qcTeamMode', n >= 2 ? String(n) : 'solo'); } catch (e) {}
      tcPaint(n);
      toastQuick(n >= 2 ? '👥 创建数量：' + n + ' 窗协作师（发送即自动建组）' : '🪟 创建数量：1 窗（单窗模式）');
    }
    tcPaint(tcRead());
    // 【v10.4】左键点击 = 加一窗；右键 = 减一窗（无按钮框，整块可点）
    teamCtr.addEventListener('click', function (e) {
      e.stopPropagation();
      const n = tcRead();
      if (n >= 10) { toastQuick('👥 最多 10 窗（协作师上限）'); return; }
      tcWrite(n + 1);
    });
    teamCtr.addEventListener('contextmenu', function (e) {
      e.preventDefault(); e.stopPropagation();
      const n = tcRead();
      if (n <= 1) { toastQuick('🪟 已是最少：1 窗'); return; }
      tcWrite(n - 1);
    });

    ensureModelPicker();

    sendBtn.addEventListener('click', submit);
    plusBtn.addEventListener('click', function (e) {
      e.stopPropagation();
      togglePlusMenu(plusBtn);
    });
    inputEl.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.isComposing && !e.shiftKey) { e.preventDefault(); submit(); }
      if (e.key === 'Escape') { e.preventDefault(); hide(); }
    });
    // 【2026-11-28】粘贴图片 -> 产生浮动附件卡片（复用 pickQuickImages 的入列逻辑）
    inputEl.addEventListener('paste', function (e) {
      const items = e.clipboardData && e.clipboardData.items;
      if (!items) return;
      let hasImg = false;
      for (let i = 0; i < items.length; i++) {
        const it = items[i];
        if (it.kind === 'file' && /^image\//.test(it.type || '')) {
          hasImg = true;
          const f = it.getAsFile();
          if (!f) continue;
          const MAX_IMAGES = 4, MAX_BYTES = 8 * 1024 * 1024;
          if (pendingImgs.length >= MAX_IMAGES) { toastQuick('⚠️ 最多附带 ' + MAX_IMAGES + ' 张图片'); break; }
          if (f.size > MAX_BYTES) { toastQuick('❌ 图片过大（>8MB）: ' + (f.name || '粘贴图片')); continue; }
          const fr = new FileReader();
          qcImgReading++;
          fr.onload = function () {
            qcImgReading--;
            if (typeof fr.result === 'string' && fr.result.indexOf('data:image/') === 0) {
              pendingImgs.push({ dataUrl: fr.result, name: f.name || ('粘贴图片' + Date.now() + '.png') });
              renderAttachBar();
            }
          };
          fr.onerror = function () { qcImgReading--; };
          fr.readAsDataURL(f);
        }
      }
      if (hasImg) e.preventDefault(); // 图片走附件卡片，不往输入框塞乱码
    });
    // 自动长高：随内容增加最多 200px，超出滚动（默认 3 行高，与对话框一致）
    inputEl.addEventListener('input', () => {
      inputEl.style.height = 'auto';
      inputEl.style.height = Math.min(inputEl.scrollHeight, 200) + 'px';
      qcDraft = inputEl.value; // 【fix2#98】输入即同步草稿：原仅失败恢复路径回写，打开期间键入不同步，误关面板即丢稿
    });
    // 阻止面板内按键冒泡，避免触发画布快捷键
    ['keydown', 'keyup', 'keypress'].forEach(t =>
      bar.addEventListener(t, e => e.stopPropagation()));
    // mousedown/click 不再全局拦截：语音按钮依赖 document 级委托（voice-input.js），
    // 只拦截非语音按钮区域的点击冒泡
    bar.addEventListener('mousedown', e => {
      if (!e.target.closest('.voice-btn')) e.stopPropagation();
    });
    bar.addEventListener('click', e => {
      if (!e.target.closest('.voice-btn')) e.stopPropagation();
    });
  }

  // ---------- 模型选择器：复用对话框同款 _initModelPicker（不重复造轮子） ----------
  // 桩对话 mpChat 只是选择器的状态容器（modelId / _modelIdOverride / _reasoningEffort / 分类记忆），
  // 打/关菜单、渲染三列下拉、分层记忆、习惯保存全部由对话框同款代码完成。
  // _closed=true：Store.saveChatBox 的关闭守卫会拦截一切落库，桩状态绝不污染持久层。
  function ensureModelPicker() {
    if (!bar || mpChat) return;
    const App = window.App;
    if (!App || typeof App._initModelPicker !== 'function') return; // App 未就绪：show() 时会重试
    mpChat = {
      id: '',                          // addLog 的 boxId 留空，日志面板永不显示
      _closed: true,                   // 关键：saveChatBox 守卫直接拒绝，桩不落库
      el: bar,
      modelId: '',
      _modelIdOverride: '',
      _reasoningEffort: '',
      _mpCategory: 'language',
      _mpCatModels: {},
      /* 【修复 2026-12-07】补齐 _cleanup 结构：_initModelPicker 内部把 MutationObserver/窗口监听
         登记进 chat._cleanup.hooks/.listeners（QC 桩常驻不销毁，只备好容器不做清算）。
         此前桩对象无此字段，MP 内部登记全靠 `chat._cleanup &&` 短路——虽不炸但登记全丢。 */
      _cleanup: { hooks: [], listeners: [] }
    };
    try { App._initModelPicker(bar, mpChat); } catch (e) { console.warn('[QuickCreate] 模型选择器初始化失败', e); }
    /* 【模型选择不好使·根因修复 2026-12-07】Models 是异步加载的：打开 QC 条时 Models.list 若仍为空，
       ① syncModelFromLastDialog 会把 last 误判成「已下架」清空（Models.get 空表查无≠下架）；
       ② refreshBtn 读 chat.modelId 为空 → 按钮永远停在「未选择模型」。
       普通对话框不受影响（模型 ID 持久化在 chat 对象上），这正是「抄了同款却不好使」的差异点。
       修法：Models.list 就绪后补跑一次 syncModelFromLastDialog（最长等 12s，就绪即停）。 */
    try {
      if (!(window.Models && Array.isArray(Models.list) && Models.list.length)) {
        var _mpReadyN = 0;
        var _mpReadyT = setInterval(function () {
          if (bar && window.Models && Array.isArray(Models.list) && Models.list.length) {
            clearInterval(_mpReadyT);
            syncModelFromLastDialog();   // 就绪后重同步：按用户习惯/上一对话回填并刷新按钮
          } else if (++_mpReadyN > 40 || !bar) { clearInterval(_mpReadyT); }
        }, 300);
      }
    } catch (eM) {}
  }

  // 每次打开：默认模型跟随上一个对话的选择（习惯 > 最近对话），并回填该线路记住的模型ID/思考强度
  function syncModelFromLastDialog() {
    ensureModelPicker();
    if (!mpChat) return;
    try {
      var last = getLastUsedModelId();
      /* 【修复 2026-12-07「模型选择不好使」】仅当模型表【已就绪】时才校验下架：
         Models 是异步加载，空表时 Models.get(last) 查无 ≠ 下架，原逻辑直接清空 last，
         导致按钮永远显示「未选择模型」且菜单打开时无选中项。空表时保留 last，
         ensureModelPicker 里的 Models-ready 补偿会在表就绪后重跑本函数再校验。 */
      if (window.Models && Array.isArray(Models.list) && Models.list.length && Models.get && last && !Models.get(last)) last = ''; // 已下架线路作废
      mpChat.modelId = last;
      mpChat._mpCategory = 'language';
      // 与对话框 _initModelPicker.memRestore 同源：回填该线路记住的模型ID/思考强度
      if (last && window.UserSettings && UserSettings.get) {
        var mem = UserSettings.get('modelSelectionMemory', null) || {};
        var rec = (mem['language'] && mem['language'][last]) || null;
        mpChat._modelIdOverride = (rec && rec.modelIdOverride) ? String(rec.modelIdOverride) : '';
        mpChat._reasoningEffort = (rec && rec.reasoningEffort) ? String(rec.reasoningEffort) : '';
      } else {
        mpChat._modelIdOverride = '';
        mpChat._reasoningEffort = '';
      }
      if (typeof mpChat._refreshModelPickerBtn === 'function') mpChat._refreshModelPickerBtn();
    } catch (e) { console.warn('[QuickCreate] 模型跟随同步失败', e); }
  }

  // ---------- ＋菜单：上传图片 / 附带上次文件夹路径 ----------
  function togglePlusMenu(anchorBtn) {
    const existing = document.querySelector('.qc-plus-menu');
    if (existing) { existing.remove(); return; }
    var lastPath = getLastFolderPath();
    const rect = anchorBtn.getBoundingClientRect();
    const menu = document.createElement('div');
    menu.className = 'qc-plus-menu';
    menu.innerHTML =
      '<button class="qc-menu-item" data-act="image"><span>🖼️</span><span>上传图片</span></button>' +
      '<button class="qc-menu-item" data-act="folder"><span>📂</span><span>上传文件夹</span>' +
      '<span class="qc-menu-sub" title="' + esc(lastPath || '尚未使用过，首次将弹出选择') + '">' + esc(lastPath ? lastPath : '用上次路径') + '</span></button>';
      // 【用户令 2026-11-29】「选择项目文件夹…」项已移除：归属项目统一走左下角项目 pill（点击打开文件树面板）
    document.body.appendChild(menu);
    const mw = menu.offsetWidth || 190;
    let left = rect.left;
    if (left + mw > window.innerWidth - 8) left = window.innerWidth - mw - 8;
    menu.style.left = left + 'px';
    menu.style.top = (rect.bottom + 6) + 'px';
    requestAnimationFrame(() => menu.classList.add('show'));

    menu.querySelector('[data-act="image"]').addEventListener('click', function () {
      menu.remove();
      pickQuickImages();
    });
    menu.querySelector('[data-act="folder"]').addEventListener('click', function () {
      menu.remove();
      attachLastOrPickFolder();
    });
    // 【用户令 2026-11-29】pickproj 监听已随菜单项一并移除
    setTimeout(function () {
      const close = function (e) {
        if (!menu.contains(e.target)) {
          menu.classList.remove('show');
          setTimeout(() => menu.remove(), 160);
          document.removeEventListener('mousedown', close, true);
        }
      };
      document.addEventListener('mousedown', close, true);
    }, 10);
  }

  // 全局「上次文件夹路径」记忆（主对话框/快速创建条选过的路径都会写入，见 app-upload.js 与 pickQuickFolder）
  function getLastFolderPath() {
    try {
      if (window.UserSettings && UserSettings.get) return String(UserSettings.get('lastFolderPath') || '').trim();
    } catch (e) {}
    return '';
  }
  // 【用户令 2026-11-23】不再弹路径选择器：直接附带上次使用的文件夹路径；从未用过才退回选一次（之后一直走记忆）
  function attachLastOrPickFolder() {
    var last = getLastFolderPath();
    if (last) {
      addFolderAttachment(last);
      toastQuick('已附带上次的文件夹路径: ' + last);
    } else {
      pickQuickFolder();
    }
  }

  // 【2026-11-23】加号弹出菜单已移除：＋=上传图片、📁=服务器文件夹路径 两个直连按钮
  //（原 togglePlusMenu 的「上传图片/上传文件夹」二选一菜单拆成两颗独立图标，与参考图一致）

  // 选择本地图片 → 转成待发送缩略卡（发送时随消息走识图通道）
  function pickQuickImages() {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = 'image/png,image/jpeg,image/webp,image/gif';
    input.multiple = true;
    input.style.display = 'none';
    input.addEventListener('change', function (e) {
      const files = e.target.files;
      if (!files || !files.length) return;
      const MAX_IMAGES = 4, MAX_BYTES = 8 * 1024 * 1024;
      Array.prototype.slice.call(files).forEach(function (f) {
        if (!/^image\//.test(f.type || '') && !/\.(png|jpe?g|webp|gif)$/i.test(f.name || '')) return;
        if (f.size > MAX_BYTES) { toastQuick('❌ 图片过大（>8MB）: ' + f.name); return; }
        if (pendingImgs.length >= MAX_IMAGES) { toastQuick('⚠️ 最多附带 ' + MAX_IMAGES + ' 张图片'); return; }
        const fr = new FileReader();
        qcImgReading++;
        fr.onload = function () {
          qcImgReading--;
          if (typeof fr.result === 'string' && fr.result.indexOf('data:image/') === 0) {
            pendingImgs.push({ dataUrl: fr.result, name: f.name });
            renderAttachBar();
          } else {
            toastQuick('❌ 图片读取失败: ' + f.name);
          }
        };
        fr.onerror = function () { qcImgReading--; };
        fr.readAsDataURL(f);
      });
    });
    document.body.appendChild(input);
    input.click();
    setTimeout(function () { if (input.parentNode) input.parentNode.removeChild(input); }, 5000);
  }

  // 选择服务器文件夹路径（复用 App._pickFolder 的服务器目录浏览器）
  function pickQuickFolder() {
    const App = window.App;
    if (App && typeof App._pickFolder === 'function') {
      // 传入一个假的 box/chat 引导：借一个临时桥接，回调里把路径塞进待发附件
      const fakeBox = {
        querySelector: function () { return null; }, // 阻止 _handleFolderPath 直接写输入框
        id: '__qc__'
      };
      const fakeChat = { id: '__qc__' };
      // 直接调用文件夹浏览器，确认后走 _handleFolderPath -> 会尝试写 textarea（拿不到则忽略），
      // 因此这里包一层：从 _handleFolderPath 的行为里截获路径。
      // 【2026-11-23 分流式包装】不再"打枪即换"：包装函数只在 box === fakeBox（本函数自建桩）时
      // 走快速创建逻辑；其余调用（主对话框选路径等）立即透传 origHandle 并原样返回，
      // 消除补丁安装窗口内对主对话框 _handleFolderPath 的污染与嵌套补丁。
      const origHandle = App._handleFolderPath;
      const qcHandle = function (box, chat, folderPath) {
        if (box !== fakeBox) {
          return origHandle.apply(this, arguments);
        }
        // 【上次路径记忆】选过一次就全局记住，之后 ＋菜单「上传文件夹」直接用，不再弹选择器
        try { if (window.UserSettings && UserSettings.set) UserSettings.set('lastFolderPath', String(folderPath || '')); } catch (eSave) {}
        addFolderAttachment(folderPath);
      };
      App._handleFolderPath = qcHandle;
      App._pickFolder(fakeBox, fakeChat, 'upload');
      // 兜底恢复：万一用户长期不确认，5 分钟后强制还原（只还原自己装的这层，不误伤更新的包装）
      setTimeout(function () {
        if (App._handleFolderPath === qcHandle) App._handleFolderPath = origHandle;
      }, 5 * 60 * 1000);
    } else {
      // 兜底：手动输入路径
      const p = _dlgPrompt('请输入文件夹路径：');
      if (p && p.trim()) addFolderAttachment(p.trim());
    }
  }

  // 【用户令 2026-11-29 v31b】openFileTreeProjectPicker 及其「选择项目文件夹」菜单项已删除：归属项目统一走左下角项目 pill

  function addFolderAttachment(folderPath) {
    pendingTexts.push({ type: 'folder', path: folderPath });
    renderAttachBar();
  }

  // 【用户令 2026-11-29】项目按钮独立到话筒右侧：悬停(title)显示具体项目+完整路径，点击打开文件树选择器更换
  function _qcSyncProjPill() {
    if (!bar) return;
    var pill = bar.querySelector('#qcProjPill');
    if (!pill) return;
    var name = '', path = '';
    try {
      if (window.App && typeof App.getActiveProject === 'function') {
        var p = App.getActiveProject();
        if (p) { name = p.name || p.title || ''; path = p.path || p.dir || ''; }
      }
      if (!name && window.App && App.activeProject) { name = App.activeProject.name || ''; path = App.activeProject.path || ''; }
    } catch (e) {}
    if (!name) {
      try {
        if (window.UserSettings && UserSettings.get) {
          path = String(UserSettings.get('lastFolderPath') || '');
          if (path) name = path.replace(/[\\/]+$/, '').split(/[\\/]/).pop() || path;
        }
      } catch (e2) {}
    }
    var nm = pill.querySelector('.qc-proj-name');
    if (nm) {
      var full = String(name || '未选择项目');
      nm.textContent = (name && full.length > 4) ? full.slice(0, 4) : full; // 【用户令 2026-11-29】项目名只留前 4 字；全名见悬停 title
    }
    pill.title = path ? ('归属项目：' + name + '\n路径：' + path + '\n点击更换') : '归属项目（点击选择项目文件夹）';
  }
  setTimeout(_qcSyncProjPill, 1200);
  setInterval(_qcSyncProjPill, 3000);
  /* 【v31 2026-11-29 用户令】点击项目 pill → 打开文件树面板。
     修复两个真凶：① 旧版 setTimeout(1300ms) 一次性绑定——快捷条若晚于 1.3s 才 show()/build()，
     绑定时 bar 为 null 直接 return，监听器永久丢失（点了没反应）；
     ② 裸调 openFileTreePanel 后面板 z-index 9700 被快捷条遮罩 99999 盖住（面板开了看不见）。
     现改 document 事件委托（bar 何时创建都有效）+ 打开面板即提层护栏（关闭时还原）。 */
  function _qcOpenTreeWithGuard() {
    const App = window.App;
    if (!App || typeof App.openFileTreePanel !== 'function') {
      try { toastQuick('📁 文件树组件未就绪，请稍后再试'); } catch (e) {}
      return;
    }
    try {
      /* 【v40 定位已选项目·用户令 2026-12-01】此前裸调 openFileTreePanel()：filetree 内部 projId 为空
         → 不走 _loadRoot() 项目加载分支 → 面板停在钉住/首页，不定位到快捷条上已选的归属项目。
         修法：与 _qcSyncProjPill 同口径取当前活动项目（App.activeProject > App.getActiveProject()),
         显式传入 projId/projName，面板即加载该项目根并高亮定位。 */
      var _qcPid = null, _qcPname = '';
      try {
        if (window.App && App.activeProject && (App.activeProject.id || App.activeProject.name)) {
          _qcPid = App.activeProject.id || null; _qcPname = App.activeProject.name || '';
        }
        if (!_qcPid && window.App && typeof App.getActiveProject === 'function') {
          var _p = App.getActiveProject();
          if (_p) { _qcPid = _p.id || null; _qcPname = _p.name || _p.title || ''; }
        }
      } catch (eProj) {}
      App.openFileTreePanel(_qcPid, _qcPname);
    } catch (eOpen) { try { toastQuick('❌ 面板打开失败: ' + eOpen.message); } catch (e2) {} return; }
    // 提层护栏：文件树原生 9700 < 快捷条遮罩 99999；延迟执行等面板 DOM 就绪，面板已开则跳过
    setTimeout(function () {
      var panel = document.getElementById('ftPanel');
      if (!panel || !(window.App && App._ftPanelOpen)) return;
      panel.style.zIndex = '100010';
      var ov = document.getElementById('ftPanelOverlay');
      if (ov) ov.style.zIndex = '100009';
    }, 150);
    // 面板关闭时还原层级：包装 App.closeFileTreePanel（qc-ft-picker-closed 全项目无派发方，是死事件）
    if (App && typeof App.closeFileTreePanel === 'function' && !App.__qcZGuard) {
      App.__qcZGuard = true;
      var _close = App.closeFileTreePanel;
      App.closeFileTreePanel = function () {
        try {
          var r = _close.apply(this, arguments);
          var pn = document.getElementById('ftPanel');
          if (pn) pn.style.zIndex = '';
          var ov2 = document.getElementById('ftPanelOverlay');
          if (ov2) ov2.style.zIndex = '';
          return r;
        } catch (eC) { throw eC; }
      };
    }
  }
  document.addEventListener('click', function (ev) {
    var pill = ev.target && ev.target.closest && ev.target.closest('#qcProjPill');
    if (!pill) return;
    ev.stopPropagation();
    _qcOpenTreeWithGuard();
  }, true);

  function renderAttachBar() {
    if (!bar) return;
    _qcSyncProjPill();
    const barEl = bar.querySelector('.qc-attach-bar');
    if (!barEl) return;
    let html = '';
    pendingImgs.forEach(function (it, i) {
      html += '<span class="qc-attach-item" title="' + esc(it.name) + '（点击查看大图）">' +
        '<img src="' + it.dataUrl + '" alt="img" title="点击查看大图">' +
        '<span class="qc-attach-name">' + esc(it.name) + '</span>' +
        '<button type="button" class="qc-attach-del" data-kind="img" data-idx="' + i + '" title="移除">×</button></span>';
    });
    /* 【fix 2026-12-25 首送带图】读取中的图片显示占位卡：用户能看到"图已在处理"，
       发送按钮此刻按下会被 submit 的等待逻辑接管，就绪后自动发出 */
    for (var _ri = 0; _ri < qcImgReading; _ri++) {
      html += '<span class="qc-attach-item" title="图片读取中，发送时将自动等待其就绪">' +
        '<span style="font-size:13px;">⏳</span>' +
        '<span class="qc-attach-name">图片读取中…</span></span>';
    }
    pendingTexts.forEach(function (it, i) {
      html += '<span class="qc-attach-item" title="' + esc(it.path) + '">' +
        '<span>📁</span>' +
        '<span class="qc-attach-name">' + esc(it.path) + '</span>' +
        '<button type="button" class="qc-attach-del" data-kind="folder" data-idx="' + i + '" title="移除">×</button></span>';
    });
    barEl.innerHTML = html;
    barEl.classList.toggle('has-items', pendingImgs.length + pendingTexts.length > 0);
    barEl.querySelectorAll('.qc-attach-del').forEach(function (btn) {
      btn.addEventListener('click', function (e) {
        e.stopPropagation();
        const kind = btn.getAttribute('data-kind');
        const idx = parseInt(btn.getAttribute('data-idx'), 10);
        if (kind === 'img') pendingImgs.splice(idx, 1);
        else pendingTexts.splice(idx, 1);
        renderAttachBar();
      });
    });
    // 【点击查看大图】与主对话/批量对话共用全局灯箱 App._openImageLightbox（不重复造轮子）
    barEl.querySelectorAll('.qc-attach-item img').forEach(function (imgEl) {
      imgEl.style.cursor = 'zoom-in';
      imgEl.addEventListener('click', function (e) {
        e.stopPropagation();
        if (window.App && typeof App._openImageLightbox === 'function') App._openImageLightbox(imgEl.src);
        else if (window.ImageViewer && ImageViewer.show) ImageViewer.show(imgEl.src);
      });
    });
  }

  function toastQuick(msg) {
    try { if (window.App && App._toast) return void App._toast(msg); } catch (e) {}
    try { console.log('[QuickCreate]', msg); } catch (e2) {}
  }

  // ---------- 打开 / 关闭 ----------
    // 【兜底精确还原】minimap 原始位置持久化：异常中断后仍能 insertBefore 回到原兄弟位
  function _qcSaveOrigin(el) {
    try {
      var next = el.nextSibling;
      sessionStorage.setItem('zf_qc_mm_origin', JSON.stringify({
        parent: el.parentElement.id || '',
        nextId: next && next.id || '',
        nextCls: next && next.className || '',
        idx: Array.prototype.indexOf.call(el.parentElement.children, el)
      }));
    } catch (e) {}
  }
  function _qcRestoreOrigin(el) {
    try {
      var o = JSON.parse(sessionStorage.getItem('zf_qc_mm_origin') || 'null');
      if (!o) return false;
      var parent = o.parent ? document.getElementById(o.parent) : null;
      if (!parent) return false;
      var next = null;
      if (o.nextId) next = document.getElementById(o.nextId);
      else if (o.nextCls) next = parent.querySelector('.' + String(o.nextCls).trim().split(/\s+/).join('.'));
      if (next && next.parentElement === parent) parent.insertBefore(el, next);
      else parent.insertBefore(el, parent.children[o.idx] || null);
      sessionStorage.removeItem('zf_qc_mm_origin');
      return true;
    } catch (e) { return false; }
  }
  /* 【黑条修复 2026-12-05】minimap 还原后统一卫生检查：要求「完整可见」。
     minimap 是画布右下角视口导航图，正常态（CSS 默认右下角或 clamp 后拖拽位）必完整可见；
     若还原时残留 body 期的视口坐标进了画布坐标系（远离当前视口/部分露出），
     任一边越界即清内联 left/top/right/bottom，让 CSS 默认规则放回右下角，并清拖拽记忆。 */
  function _qcMmSanitize(el) {
    try {
      if (!el || !el.parentElement) return;
      var r = el.getBoundingClientRect();
      if (!r.width || !r.height) return; // display:none 时不判定
      var vw = window.innerWidth, vh = window.innerHeight;
      var dirty = r.left < -1 || r.top < -1 || r.right > vw + 1 || r.bottom > vh + 1;
      if (dirty) {
        el.style.left = ''; el.style.top = ''; el.style.right = ''; el.style.bottom = '';
        try { localStorage.removeItem('zf_minimap_pos'); } catch (_e) {}
        if (window.App && App._minimapDraw) App._minimapDraw(true);
      }
    } catch (e) {}
  }
function show() {
    build();
    bar.classList.add('open');
    if (overlay) overlay.classList.add('open');
    document.body.classList.add('qc-open'); // 标记快速创建面板打开：minimap 只显示不可点，防误触导航
    // 【修复】minimap 位于带 transform 的 #canvasContent 内，其 fixed/z-index 无法越过 body 层遮罩。
    // 这里直接把 #minimap DOM 临时搬到 body 下（脱离 transform 层叠上下文），关闭面板时移回原位。
    // 【bug修复·位置下推10px】注意：qc-open 类的 CSS `position:fixed` 不能在测量前生效——
    // 在 transform 父级内 fixed 的包含块是该元素的 padding box，与原 absolute 定位基准相差
    // 边框/内边距（实测约 10px），先加类再测量 getBoundingClientRect 会把偏移固化成内联坐标，
    // 导致每次开面板缩略图被下推、且小地图反推摄像机随之偏移。因此测量搬移完成后再加标记类。
    // （改为在下方搬移逻辑结束后统一 add）
    (function () {
      var mm = document.getElementById('minimap');
      if (!mm) { // minimap 尚未初始化（页面刚加载就开面板）：稍后重试搬移，避免它困在画布上下文被遮罩盖住
        var _retry = 0;
        var _t = setInterval(function () {
          var el = document.getElementById('minimap');
          if (el && el.parentElement && el.parentElement !== document.body) {
            clearInterval(_t);
            try {
              el._qcOriginParent = el.parentElement; el._qcOriginNext = el.nextSibling;
              el._qcOriginInline = { left: el.style.left, top: el.style.top, right: el.style.right, bottom: el.style.bottom };
              // 【加固】与主路径一致：按当前视口坐标（夹紧到视口内）fixed 定位，不依赖 CSS 默认规则
              var _r = el.getBoundingClientRect();
              var _vw = window.innerWidth, _vh = window.innerHeight;
              var _l = Math.min(Math.max(_r.left, 0), Math.max(_vw - _r.width, 0));
              var _top = Math.min(Math.max(_r.top, 0), Math.max(_vh - _r.height, 0));
              el.style.left = el.style.top = el.style.right = el.style.bottom = '';
              _qcSaveOrigin(el);
              document.body.appendChild(el);
              el.style.left = Math.round(_l) + 'px';
              el.style.top = Math.round(_top) + 'px';
            } catch (e) {}
          } else if (++_retry > 20 || !(bar && bar.classList.contains('open'))) { clearInterval(_t); }
        }, 150);
        return;
      }
      if (mm && mm.parentElement && mm.parentElement !== document.body) {
        mm._qcOriginParent = mm.parentElement;
        mm._qcOriginNext = mm.nextSibling;
        // 【修复】拖拽过的 minimap 带有内联 left/top（画布坐标系像素值），
        // 搬到 body 下后 fixed 定位会拿这套坐标当视口坐标 → 位置跳到别处/看不到。
        // 先备份内联定位并清空，交给 CSS 的 fixed right/bottom 规则稳定显示在右下角。
        mm._qcOriginInline = {
          left: mm.style.left, top: mm.style.top,
          right: mm.style.right, bottom: mm.style.bottom
        };
        // 【修复】面板打开期间保持 minimap 原地不动：先记录当前视口坐标，
        // 搬到 body 下后用同样的视口坐标 fixed 定位，而不是套用 CSS 写死的右下角。
        // 【加固】极端窗口尺寸下（刚改窗口/首帧渲染）getBoundingClientRect 可能给出
        // 视口外或贴边异常坐标，先夹紧到视口内再固化，避免面板期间跑到屏幕外。
        var _r = mm.getBoundingClientRect();
        var _vw = window.innerWidth, _vh = window.innerHeight;
        var _l = Math.min(Math.max(_r.left, 0), Math.max(_vw - _r.width, 0));
        var _top = Math.min(Math.max(_r.top, 0), Math.max(_vh - _r.height, 0));
        mm.style.left = ''; mm.style.top = ''; mm.style.right = ''; mm.style.bottom = '';
        _qcSaveOrigin(mm);
        document.body.appendChild(mm);
        mm.style.left = Math.round(_l) + 'px';
        mm.style.top = Math.round(_top) + 'px';
        mm.style.right = 'auto'; mm.style.bottom = 'auto';
      }
      // 搬移与坐标固化全部完成后才打 qc-open 标记：避免 fixed 定位提前生效
      // 使 getBoundingClientRect 读到「含边框偏移」的错误坐标，导致缩略图每次开面板被下推 ~10px
      document.body.classList.add('qc-open');
    })();
    inputEl.value = qcDraft; // 【2026-12-04 任务4】打开回填草稿：发送失败/误关不丢稿（成功发送时清稿）
    inputEl.style.height = 'auto';
    inputEl.placeholder = qcPickPlaceholder(); // 【2026-11-29 用户令】每次打开随机换一条示例文案（30 条池，不与上次重复）
    syncModelFromLastDialog(); // 每次打开：模型跟随上一个对话的选择并回填该线路记忆
    inputEl.focus();
    const _h = document.getElementById('canvasHint');
    if (_h && _h.style.display !== 'none') { _h.style.display = 'none'; _h._hiddenByDualPanel = true; }
  }
  function hide() {
    // 关闭时若语音正在对本条录音，静默停止
    if (bar && bar.classList.contains('open') && window.VoiceInput) {
      try { VoiceInput.stop(); } catch (err) {}
    }
    if (bar) bar.classList.remove('open');
    if (overlay) overlay.classList.remove('open');
    document.body.classList.remove('qc-open');
    // 关闭面板：把临时搬到 body 下的 #minimap 移回画布原位
    (function () {
      let mm = document.getElementById('minimap'); // let：兜底①处理完需置 null 跳过主路径（const+严格模式会在 mm=null 处抛 TypeError，minimap 永久滞留 body 层盖在背景上）
      // 兜底①：搬移发生过但备份丢失（异常中断/面板期间刷新残留），minimap 滞留 body 下时送回画布
      if (mm && !mm._qcOriginParent && mm.parentElement === document.body) {
        const cc = document.getElementById('canvasContent');
        if (cc) {
          mm.style.left = mm.style.top = mm.style.right = mm.style.bottom = '';
          if (!_qcRestoreOrigin(mm)) cc.appendChild(mm); // sessionStorage 也丢失才退回末尾
          // 【黑条修复 2026-12-05】兜底路径同样要做完整可见性校验：sessionStorage 只存父级/兄弟
          // 不存坐标，若搬回时残留了 body 期的视口坐标（如 top:1248px），minimap 会横在画布
          // 坐标系里远离当前视口，平移时从视口底部露出一条黑带（canvasArea.scrollHeight 被
          // 撑大实测 923→1398）。还原后统一走 _qcMmSanitize 归位。
          _qcMmSanitize(mm);
          mm = null;
        }
      }
      if (mm && mm._qcOriginParent) {
        try { mm._qcOriginParent.insertBefore(mm, mm._qcOriginNext || null); } catch (e) { mm._qcOriginParent.appendChild(mm); }
        // 【修复】还原拖拽保存的内联定位（画布坐标系），恢复原显示位置
        if (mm._qcOriginInline) {
          mm.style.left = mm._qcOriginInline.left;
          mm.style.top = mm._qcOriginInline.top;
          mm.style.right = mm._qcOriginInline.right;
          mm.style.bottom = mm._qcOriginInline.bottom;
          mm._qcOriginInline = null;
        }
        mm._qcOriginParent = null; mm._qcOriginNext = null;
        // 【黑条修复 2026-12-05】还原后校验从「完全出界才清」升级为「完整可见性校验」：
        // 原判定只拦 top>innerHeight 这类完全出界；脏值若只部分露出（如 top=850、高150
        // → 底部露出一条黑边），4 条判定全不命中，黑色小地图就横在视口底边=用户看到的
        // 「最下面的黑色条」。minimap 正常态必完整可见，任一边越界即清内联坐标归位。
        requestAnimationFrame(function () {
          if (mm && mm.parentElement) _qcMmSanitize(mm);
          if (window.App && App._minimapDraw) App._minimapDraw(true);
        });
      }
    })();
    const plusMenu = document.querySelector('.qc-plus-menu');
    if (plusMenu) plusMenu.remove();
    // 关闭对话框同款模型选择器弹层（若开着；打开期间菜单可能挂在 body 下，两处都查）
    try {
      const mpMenu = (bar && bar.querySelector('.model-picker-menu')) || document.querySelector('.model-picker-menu');
      if (mpMenu && !mpMenu.hidden) mpMenu.hidden = true;
    } catch (e) {}
  }
  function toggle() {
    if (bar && bar.classList.contains('open')) hide(); else show();
  }

  // ---------- 发送 ----------
  function submit() {
    const text = (inputEl.value || '').trim();
    /* 【fix 2026-12-25 首送带图】粘贴/选图后立刻点发送时，FileReader 可能尚未读完（qcImgReading>0），
       此时 pendingImgs 为空 → 首送只带文字、图要第二次发送才上去（用户报障根因）。
       现发送前先等图片读取完成（最长 3s 兜底），就绪后真正提交。 */
    if (!text && !pendingImgs.length && !pendingTexts.length && !qcImgReading) { inputEl.focus(); return; }
    if (sending) return;
    if (qcImgReading > 0) {
      sending = true;   // 等待期间锁按钮防双击双发
      let waited = 0;
      (function _waitImg() {
        if (qcImgReading <= 0 || waited > 3000) {
          qcImgReading = 0;
          sending = false;
          submit();     // 图片已就绪（或 3s 超时兜底），重新走完整提交流程
          return;
        }
        waited += 60;
        setTimeout(_waitImg, 60);
      })();
      return;
    }
    sending = true;
    // 模型：优先用选择器选中的线路（须在模型表中）；否则沿用上一个对话的模型
    const selModelId = (mpChat && mpChat.modelId && window.Models && Models.get && Models.get(mpChat.modelId))
      ? mpChat.modelId : null;
    const theImages = pendingImgs.slice();
    const theTexts = pendingTexts.slice();
    /* 【修复 2026-12-04 任务4「输入一大堆话点发送后消失了没有产生对话框」】
       原"发送即清空"在创建对话框之前执行——App 不可用/限流拒绝/组队建组失败等任何失败路径
       都会把用户长文本永久吞掉且无对话框可看。改为"成功才清空、失败即恢复"：
       清空动作移到各成功点（单窗 chat 创建成功后 / 组队建组成功回调内），
       失败路径统一走 _qcRestore 把文本与附件放回输入框，用户可直接重发。 */
    const _qcRestore = function () {
      try {
        inputEl.value = text;
        /* 同步草稿变量：失败后 finally 必然 hide()，用户再打开时 show() 回填 qcDraft——
           不同步的话恢复的文本会被旧 qcDraft 覆盖，恢复等于白做 */
        qcDraft = text;
        inputEl.dispatchEvent(new Event('input', { bubbles: true }));
        pendingImgs = theImages.slice();
        pendingTexts = theTexts.slice();
        renderAttachBar();
        inputEl.focus();
      } catch (eR) {}
    };

    const App = window.App;
    if (!App || typeof App.createChatBox !== 'function') {
      console.warn('[QuickCreate] App.createChatBox 不可用');
      _qcRestore();
      sending = false;
      return;
    }

    /* 【v9 组队化 2026-11-28 charlie】创建形态选择（用户令：创建对话框默认可选双/多对话框，多框自动分组）：
       qcTeamMode：'solo'=单窗（原行为默认）| 2~10=组队 N 路（走 ZFCollab.spawnStandalone 无父建组）。
       记忆在 localStorage——用户选过组队后，默认保持组队方式（默认就是组队的）。 */
    const teamMode = (() => {
      try { const raw = localStorage.getItem('qcTeamMode'); if (raw === 'solo') return 'solo'; const v = parseInt(raw, 10); return (v >= 2 && v <= 10) ? String(v) : '2'; } catch (e) { return '2'; }
    })();

    /* 组队模式分流【v10 计数器适配】：qcTeamMode 1/'solo'=单窗，2~10=协作师 N 窗。
       文本即任务，直接派 N 路（无父，协作师本体即主体），自动建组+自动分窗落位；
       带图/文件夹附件已支持组队派发（v46）：图片随组分发每席，文件夹路径拼入任务文本。 */
    const nTeam = (() => { const v = parseInt(teamMode, 10); return (v >= 2 && v <= 10) ? v : 1; })();
    if (nTeam >= 2 && window.ZFCollab && typeof window.ZFCollab.spawnStandalone === 'function') {
      /* 【v46 带图组队 2026-12-06 bravo】修复用户报「快速创建粘贴图片后选多人只出 1 个窗」：
         旧逻辑 theImages/theTexts 非空即回退单窗（设计性降级），带图必单窗。
         现配合 collab.js v45 spawnStandalone(note, n, images) 第三参：带图照常按人数派组，
         图片随组分发到每席识图暂存区（stealth 注入 60ms 后 sendToModel 自动带图首送）；
         文件夹路径附件（theTexts）拼进任务文本随组下发。 */
      const _teamTask = (() => {
        let t = (text || '').trim();
        (theTexts || []).forEach(function (it) {
          const line = '文件夹路径: ' + ((it && it.path) || '');
          t = t ? (t + '\n' + line) : line;
        });
        return t;
      })();
      if (!_teamTask && !theImages.length) {
        toastQuick('组队模式需要输入一句话任务描述（将作为全组任务派发）');
        sending = false;
        return;
      }
      /* 纯图无文字：沿用单窗同款兜底任务文案（口径对齐下方单窗 finalText 兜底） */
      const _finalTask = _teamTask || '请查看以上图片，告诉我你的分析或处理意见。';
      /* 【2026-12-04 任务4】spawnStandalone 返回 Promise（resolve team_id / null）：
         建组成功才清草稿+清附件（图片已随组分发到各席，不清会残留到下次单窗发送重复带图）；
         fetch 失败/建组失败（toast 已提示）恢复草稿+附件可直接重发 */
      const _p = window.ZFCollab.spawnStandalone(_finalTask, nTeam, theImages);
      if (_p && typeof _p.then === 'function') {
        _p.then(function (tid) {
          if (tid) {
            qcDraft = '';
            pendingImgs = [];
            pendingTexts = [];
            renderAttachBar();
          } else { _qcRestore(); }
        }).catch(function () { _qcRestore(); });
      }
      sending = false;
      hide();
      return;
    }

    // 模型：优先用下拉选择的模型；否则沿用上一个对话的模型
    const lastBox = App.chatBoxes && App.chatBoxes.length ? App.chatBoxes[App.chatBoxes.length - 1] : null;
    const modelId = selModelId || (lastBox ? lastBox.modelId : null);

    // 【修复 2026-12-03 用户令「选1个也应在鼠标位置」】快速创建选 1 个时新框必须落在鼠标位置；
    // 此前只要画布上有旧对话(lastBox)就贴它右侧创建（旧框在左侧远处 → 新框跑到左侧远处），
    // 且坐标 +cRect.left 后又被 createChatBox(trustedSpawn=true) 当画布逻辑坐标直用，
    // 画布平移/缩放后位置漂移更远。口径对齐 spawnStandalone（collab.js v19）：
    // 鼠标屏幕坐标 → 画布逻辑坐标 (client - cRect) / scale，trustedSpawn 直用不再加回偏移。
    const canvas = document.getElementById('canvasContent') || document.getElementById('canvasArea');
    const cRect = canvas.getBoundingClientRect();
    let _sc = 1;
    try { _sc = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1; } catch (eS) { _sc = 1; }
    if (!(_sc > 0)) _sc = 1;
    const _m = window.__zfLastMouse || {};
    const clientX = (_m.clientX != null) ? Math.round((_m.clientX - cRect.left) / _sc) : 100;
    const clientY = (_m.clientY != null) ? Math.round((_m.clientY - cRect.top) / _sc) : 60;

    const chat = App.createChatBox(clientX, clientY, modelId, true);
    if (!chat) {
      /* 【v27 用户反馈 2026-11-29「点发送后有时不弹出对话框」】快速创建是用户主动行为，传 trustedSpawn=true，
         频率闸放宽 5 倍配额（fix2#99：不再无条件豁免，真风暴仍拦）；闸门仍可能因总量上限拒绝 →
         此前静默 return 表现为"点了没反应"，现补 toast 反馈 */
      try { toastQuick('⚠️ 窗口创建被限流（总量/频率保护），请稍候再发'); } catch (eT) {}
      /* 【2026-12-04 任务4】失败不清稿：文本与附件放回，可直接重发 */
      _qcRestore();
      sending = false; return;
    }
    /* 【2026-12-04 任务4】单窗创建成功=文字已落地新对话框，此时才允许清稿+清附件条 */
    qcDraft = '';
    pendingImgs = [];
    pendingTexts = [];
    renderAttachBar();

    // 模型 ID / 思考强度：选择器（对话框同款）里的当前值写入新对话（与主对话框 _modelIdOverride 同机制）
    // 选择器自身修改时已保存用户习惯（lastModelSelection + 分层记忆），这里只管落进新对话
    if (mpChat && mpChat._modelIdOverride) {
      try { chat._modelIdOverride = String(mpChat._modelIdOverride).trim(); if (window.Store && Store.saveChatBox) Store.saveChatBox(chat, true); } catch (err) {}
    }
    if (mpChat && mpChat._reasoningEffort && typeof ReasoningLevels !== 'undefined') {
      try {
        chat._reasoningEffort = mpChat._reasoningEffort;
        if (window.Store && Store.addLog) Store.addLog('info', chat.id, 'reasoning-switch', '快速创建思考强度: ' + (ReasoningLevels.labelOf(mpChat._reasoningEffort) || mpChat._reasoningEffort) + ' (' + mpChat._reasoningEffort + ')');
      } catch (err) { console.warn('[QuickCreate] 思考强度写入失败', err); }
    }

    // 项目：不再提供下拉，走 createChatBox 的默认归属（当前活动项目，与其他对话框一致）

    // 组装最终消息文本：用户文字 + 文件夹路径附件
    let finalText = text;
    theTexts.forEach(function (it) {
      const line = '📁 文件夹路径: ' + it.path;
      finalText = finalText ? (finalText + '\n' + line) : (line + '\n请查看以上文件夹路径信息，告诉我你的分析或处理意见。');
    });
    if (!finalText) finalText = '请查看以上图片，告诉我你的分析或处理意见。';

    // 与 chat_manage auto_send 完全一致的发送流程
    const input = chat.el.querySelector('textarea');
    if (input) input.value = finalText;
    // 图片：写入识图暂存区，随消息以 base64 发给模型
    if (theImages.length) {
      try {
        var arr = App._pendingImages = App._pendingImages || {};
        /* 【fix 2026-12-25 首送带图】双 key 兜底：取图端 takePendingImages 按 box.id 取，
           此处按 chat.id 写入——两者不一致时首送取不到暂存图（模型收不到图）。
           两个 key 都写，后者覆盖前者时 take 到的数组相同，多余 key 由 takePendingImages 的
           delete arr[box.id] 自然回收，无泄漏。 */
        var _imgPayload = theImages.map(function (it) { return { dataUrl: it.dataUrl, name: it.name }; });
        if (chat.id) arr[chat.id] = _imgPayload.slice();
        if (chat.el && chat.el.id && chat.el.id !== chat.id) arr[chat.el.id] = _imgPayload.slice();
        if (typeof App.renderPendingImages === 'function') App.renderPendingImages(chat.el);
      } catch (err) { console.warn('[QuickCreate] 图片附加失败', err); }
    }
    App.addMsg(chat.el, finalText, 'user', chat.modelId);
    if (typeof App.showQueryPin === 'function') App.showQueryPin(chat.el, finalText);
    if (typeof App.updateChatTitle === 'function') App.updateChatTitle(chat.el, text || '图片/文件夹对话');
    chat.history.push({ role: 'user', content: finalText });
    if (window.Store && Store.addLog) Store.addLog('info', chat.id, 'send', 'Tab 快速创建并发送');
    App.sendToModel(chat.el, chat);
    // 发送完成后清空新对话框输入框（sendToModel 可能不会清这条路径写入的值），文字已发出不应残留
    if (input && (input.value === finalText || input.value.trim() === finalText.trim())) {
      input.value = '';
      input.dispatchEvent(new Event('input', { bubbles: true }));
      input.style.height = 'auto';
    }

    // 关闭快速创建条，焦点交给新对话输入框（try/catch/finally 保证无论发送链路是否报错，菜单都隐藏）
    if (input) setTimeout(() => input.focus(), 60);
  }
  // 用 finally 包裹发送主流程：hide 必执行，防止异常导致快捷发送菜单残留
  const _origSubmit = submit;
  submit = function () {
    try {
      _origSubmit.apply(this, arguments);
    } catch (err) {
      console.error('[QuickCreate] 发送流程异常，强制关闭快捷条', err);
      sending = false;
    } finally {
      sending = false;
      if (bar && bar.classList.contains('open')) hide();
    }
  };

  // ---------- 全局按键：Tab 呼出（与右键并存） ----------
  // 仅当焦点不在输入框/文本域/可编辑元素上时拦截 Tab 并呼出/关闭快速创建条，
  // 并 preventDefault 阻止默认焦点跳转（避免引发右侧导航小地图频繁重绘）。
  // 输入框内部按 Tab 不拦截，保留浏览器默认行为。
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Tab' || e.ctrlKey || e.altKey || e.metaKey) return;
    const t = e.target;
    if (t) {
      const tag = (t.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select' || t.isContentEditable) return;
    }
    e.preventDefault();
    toggle();
  }, true);

  // ---------- 全局右键：右键呼出/关闭切换 ----------
  // 仅在无限画布空白区域右键时生效；标题栏/工具条/语音按钮等上方区域不触发
  document.addEventListener('contextmenu', (e) => {
    // 只在画布空白处判定（排除标题栏、工具条、语音按钮、文件树等）
    const canvas = document.getElementById('canvasArea');
    const onCanvasBlank = canvas && canvas.contains(e.target)
      && (!App || !App._isCanvasBlankTarget || App._isCanvasBlankTarget(e.target));
    // 缩小整理模式（总览态）：右键仍用于平移画布（app-canvas.js 处理），需抑制浏览器原生右键菜单
    // （否则松开右键会弹系统菜单打断平移）。
    // 【v2 改动】总览态右键"未拖动"（快速右键）也呼出创建条——拖没拖的标志 __ovPanMoved 由 app-canvas.js 维护：
    //   mousedown 时复位 false，mousemove 位移>6px 置 true。拖动平移 = 不呼出；原地快速右键 = 呼出。
    if (document.body.classList.contains('zf-overview-mode')) {
      if (onCanvasBlank) {
        e.preventDefault();
        if (!window.__ovPanMoved) {
          /* 【总览右键通道 2026-11-23 更新】总览态快速右键由 zf-organize-batch-entry.js 在 window 捕获层
             接管（改呼出本快速创建条并 stopPropagation），本监听收不到该事件。
             保留旧语义兜底：创建条开着时右键=先关它；双击空白 / Tab 单发通道不变。 */
          if (bar && bar.classList.contains('open')) { hide(); }
          else toggle();
        }
        window.__ovPanMoved = false;
      }
      return;
    }
    // 右键点在快速创建条内部的输入框等位置时，保留默认右键菜单
    if (bar && bar.classList.contains('open') && e.target && bar.contains(e.target)) return;
    // 右键点在小狗守卫上不呼出快速创建条（小狗右键是调出聊天面板）
    var dg = App && App._dogGuardEl;
    if (dg && e.target && dg.contains(e.target)) return;
    if (!onCanvasBlank) return;
    e.preventDefault();
    // 【手势统一 v1·用户令 2026-11-29】普通态右键空白不再呼出快捷条，改为「📚 批量问题」面板
    // （与总览态右键语义完全一致）；快捷条改由双击/Tab 呼出。ZFQuickCtxBatch 是本文件底部
    // 总览右键接管块的对外出口，同函数供两态共用。
    if (window.ZFQuickCtxBatch && typeof ZFQuickCtxBatch.openBatch === 'function') {
      ZFQuickCtxBatch.openBatch(); return;
    }
    toggle();
  }, true);

  // ---------- 总览态：单击画布空白处关闭已打开的快速创建条 ----------
  // 【用户令 2026-11-27】空白处单击（非拖动）应隐藏创建条，否则只能靠 Tab/右键切换，很麻烦。
  document.addEventListener('click', (e) => {
    if (!bar || !bar.classList.contains('open')) return;
    if (!document.body.classList.contains('zf-overview-mode')) return;
    if (e.target && bar.contains(e.target)) return;
    if (window.__ovPanMoved) return; // 拖动平移结束产生的 click 不算单击
    // 【修复 2026-11-21·根因】创建条打开时 #qcOverlay 全屏遮罩盖住画布，单击空白 e.target 是遮罩本身，
    // 不在 canvasArea 内 → 下面 canvas.contains 判定恒 false，hide 永不执行（只能 Esc 关）。
    // 遮罩命中 = 用户意图点空白 → 直接关闭。
    if (e.target && e.target.id === 'qcOverlay') { hide(); return; }
    const canvas = document.getElementById('canvasArea');
    const onCanvasBlank = canvas && canvas.contains(e.target)
      && (!App || !App._isCanvasBlankTarget || App._isCanvasBlankTarget(e.target));
    if (onCanvasBlank) hide();
  }, true);

  // ---------- 缩小整理模式（总览态）：双击空白处呼出/关闭快速创建条 ----------
  // 【用户拍板 2026-11-20】i缩小模式下：双击空白、右键空白（未拖动）、Tab 三通道均可呼出创建条。
  // 注意：总览态单击/拖动空白=平移画布（app-canvas.js），双击天然由两次单击触发——
  // 单击本身无副作用（不选中不创建），因此双击不会留下残留状态，可放心呼出。
  document.addEventListener('dblclick', (e) => {
    if (!document.body.classList.contains('zf-overview-mode')) return;
    const canvas = document.getElementById('canvasArea');
    const onCanvasBlank = canvas && canvas.contains(e.target)
      && (!App || !App._isCanvasBlankTarget || App._isCanvasBlankTarget(e.target));
    if (!onCanvasBlank) return;
    // 双击点在创建条内部/小狗守卫上不处理
    if (bar && bar.classList.contains('open') && e.target && bar.contains(e.target)) return;
    var dg = App && App._dogGuardEl;
    if (dg && e.target && dg.contains(e.target)) return;
    e.preventDefault();
    toggle();
  }, true);

  // ---------- 导出 ----------
  window.QuickCreate = { show: show, hide: hide, toggle: toggle, submit: submit };

  // ---------- 【手势统一 v1·用户令 2026-11-29】普通态右键空白 → 批量问题面板 ----------
  // 与总览态右键（zf-organize-batch-entry.js）语义完全一致：右键空白 = 「📚 批量问题」。
  // 出口 ZFQuickCtxBatch.openBatch 供本文件普通态右键监听与 zf-organize-batch-entry 共用。
  // 注意：QuickCreate 的 contextmenu 监听在 document 捕获层；总览态右键由 window 捕获层
  // 的 zf-organize-batch-entry 先行 stopPropagation 接管，此处不会双开面板。
  window.ZFQuickCtxBatch = {
    openBatch: function () {
      try {
        if (window.ZfBatchQuestions && typeof ZfBatchQuestions.open === 'function') {
          ZfBatchQuestions.open();   // 无参 = 继承当前活动对话的模型/项目
        } else {
          console.warn('[普通态右键批量] ZfBatchQuestions 未加载');
        }
      } catch (err) { console.warn('[普通态右键批量] 打开失败', err); }
    }
  };
})();
