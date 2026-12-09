/* ============================================================
 * i新手村 · 课程数据（village-courses.js）
 * 供引擎 public/js/zf-newbie-village.js 消费：window.ZF_VILLAGE_COURSES
 * 契约（charlie 定，delta 落）：见每课字段注释。
 * 数据作者：delta 车道 · 2026-12-07
 * ============================================================ */
(function () {
  'use strict';

  /* ---------- 动作钩子注册表：引擎 advance/action 通过 ZF_VILLAGE_ACTIONS.exec(name) 调用 ----------
   * 内置钩子优先；自定义钩子若引擎未内置，引擎找不到时静默跳过不报错。
   */
  window.ZF_VILLAGE_ACTIONS = window.ZF_VILLAGE_ACTIONS || {};
  var ACT = window.ZF_VILLAGE_ACTIONS;
  ACT._reg = ACT._reg || {};
  ACT.exec = function (name, ctx) {
    var fn = ACT._reg[name];
    if (typeof fn === 'function') { try { fn(ctx); return true; } catch (e) { console.warn('[i新手村] 钩子执行失败:', name, e); return false; } }
    /* 引擎内置钩子兜底映射（引擎若已实现同名钩子则不会走到这里） */
    var builtin = {
      'open-settings': function () { var o = document.getElementById('settingsOverlay'); if (o) o.classList.add('show'); if (window.App && App.switchSettingsTab) { try { App.switchSettingsTab('models'); } catch (e) {} } else if (window.App && App.openSettingsPanel) { try { App.openSettingsPanel('models'); } catch (e) {} } },
      'open-manga': function () { if (window.ZFDock) ZFDock.open ? ZFDock.open('manga') : (ZFDock.launch && ZFDock.launch('manga')); },
      'open-village': function () { if (window.ZFNewbieVillage) ZFNewbieVillage.open(); },
      'open-canvas-overview': function () { var b = document.getElementById('mo-canvas-dock'); if (b) b.click(); },
      'focus-mode': function () { var b = document.getElementById('topbarFocusBtn'); if (b) b.click(); },
      'noop': function () {}
    };
    if (builtin[name]) { builtin[name](); return true; }
    return false;
  };
  ACT.reg = function (name, fn) { ACT._reg[name] = fn; };

  /* 钩子实现：打开模型下拉（charlie 引擎已有 open-settings；此处留自愈版兜底） */
  ACT.reg('open-model-select', function () {
    var el = document.querySelector('#modelSelectBtn, [data-model-select], .model-selector-btn');
    if (el) el.click();
  });

  /* ============================================================
   * 课程定义
   * ============================================================ */
  window.ZF_VILLAGE_COURSES = [
    /* ---------- 新手篇 ---------- */
    {
      id: 'c1-community-chat', level: 'basic', icon: '💬', title: '第一课 · 和朱峰大模型说第一句话',
      desc: '登录朱峰社区账号，用官方大模型发出你的第一条 AI 对话。',
      steps: [
        { target: null, title: '欢迎来到 i新手村！', content: '接下来带你用 1 分钟发出人生第一条 AI 对话。准备好了就点「下一步」。', arrow: 'none', advance: 'button', tip: '每一步都可以点右上角 ✕ 随时退出，进度会保存。' },
        { target: '#zf3dUserEntry,#zf3dLoginEntry', title: '第 1 步：登录朱峰社区', content: '点击右上角头像，用你的朱峰社区账号登录。登录后才能使用朱峰提供的官方大模型。', arrow: 'down', advance: 'button', tip: '还没有账号？社区注册完全免费。' },
        { target: '.chatbox-inputrow', title: '第 2 步：在这里输入', content: '这是对话输入框，就像聊天软件一样：打字、贴图、发文件都行。', arrow: 'up', advance: 'button', tip: '输入框支持 Shift+Enter 换行。' },
        { target: '.chatbox-inputrow', title: '第 3 步：发送你的第一句话', content: '输入「你好，介绍一下你自己」然后回车发送，等 AI 回复你就毕业第一课啦！', arrow: 'up', advance: 'input', tip: '看到 AI 开始打字就说明成功了。' }
      ]
    },
    {
      id: 'c2-custom-model', level: 'basic', icon: '🔌', title: '第二课 · 接上自己的大模型',
      desc: '在设置里填入智谱等自配模型的 API Key，用你自己的模型对话。',
      steps: [
        { target: null, title: '为什么要自配模型？', content: '朱峰官方模型免费额度有限；接入自己的智谱/GLM API Key 后可以不限量畅聊。这一课带你填一次。', arrow: 'none', advance: 'button' },
        { action: 'open-settings', target: '#settingsOverlay', title: '第 1 步：打开设置面板', content: '已经帮你打开了设置面板，当前就在「模型设置」页签。', arrow: 'auto', advance: 'button', tip: '以后也可以从各窗口右上角 ⚙ 齿轮进入。' },
        { target: '#settingsOverlay', title: '第 2 步：在「模型设置」里接入智谱', content: '面板里找到「模型设置」页签（已自动切好），选择「智谱」服务商，把你的 API Key 粘贴到对应输入框保存。', arrow: 'auto', advance: 'button', tip: '智谱 API Key 在 open.bigmodel.cn 免费申请。' },
        { target: '.chatbox-inputrow', title: '第 3 步：用自己的模型再聊一句', content: '回到对话输入框，再发一句话。顶部显示智谱模型名就说明切换成功！', arrow: 'up', advance: 'input', tip: '如果报错，检查 Key 是否复制完整。' }
      ]
    },
    {
      id: 'c3-image-chat', level: 'basic', icon: '🖼️', title: '第三课 · 发一张图，让 AI 看图说话',
      desc: '把图片粘贴进输入框，体验多模态识图。',
      steps: [
        { target: null, title: 'AI 不但会读，还会「看」', content: '朱峰大模型支持识图：截图后 Ctrl+V 直接粘贴进输入框就能发图。', arrow: 'none', advance: 'button' },
        { target: '.chatbox-inputrow', title: '第 1 步：粘贴一张图', content: '按 PrtSc 或截图工具截任意画面，然后在输入框里按 Ctrl+V。看到缩略图出现就成功了。', arrow: 'up', advance: 'button', tip: '也可以把图片文件直接拖进输入框。' },
        { target: '.chatbox-inputrow', title: '第 2 步：问它图里有什么', content: '随图片输入「这张图里有什么？」发送。AI 会描述图片内容——这就是识图能力！', arrow: 'up', advance: 'input', tip: '图纸、报错截图、手写笔记都能识别。' }
      ]
    },
    {
      id: 'c4-manga', level: 'basic', icon: '📚', title: '第四课 · 第一个 i程序：i漫画',
      desc: '打开 i漫画，让 AI 帮你找第一部漫画。',
      steps: [
        { target: null, title: '什么是 i程序？', content: 'i程序是挂在无限桌面上的小应用：i漫画、i视频、i音乐……这一课先用 i漫画。', arrow: 'none', advance: 'button' },
        { target: '#zfAppDock .zf-dock-item[data-app-id="manga"]', title: '第 1 步：点开 i无限桌面上的 i漫画', content: '点击这个图标打开 i漫画窗口。找不到就点 dock 栏「更多」找 i漫画。', arrow: 'auto', advance: 'button', action: 'open-manga', tip: '打开后窗口标题为「i漫画」，可在其中搜索或让 AI 推荐。' },
        { target: '#zfmSearch', title: '第 2 步：让 AI 帮你找漫画', content: '在搜索框输入想看的漫画名（如「海贼王」），或直接问 AI 推荐。搜到就点开看！', arrow: 'auto', advance: 'input', tip: '支持中文名模糊搜索。' }
      ]
    },
    {
      id: 'c5-dock-sort', level: 'basic', icon: '🗂️', title: '第五课 · 打造你的 i桌面：拖拽排序',
      desc: '按住 i无限桌面的图标拖一拖，把常用的排前面。',
      steps: [
        { target: '#zfAppDock', title: '这就是 i无限桌面 dock 栏', content: '所有 i程序图标都住在这里，顺序完全由你决定。', arrow: 'auto', advance: 'button' },
        { target: '#zfAppDock', title: '第 1 步：按住图标拖动', content: '鼠标按住任意 i程序图标不放，往左或往右拖，其他图标会自动让位。松手完成排序！', arrow: 'up', advance: 'button', tip: '排序结果自动保存，下次打开还是这个顺序。' }
      ]
    },
    {
      id: 'c6-custom-iapps', level: 'basic', icon: '✨', title: '第六课 · 定制你的新 i无限功能',
      desc: '对话里说一句需求，就能长出一个新的 i程序。',
      steps: [
        { target: null, title: 'i无限是「会长功能」的桌面', content: '想要的功能没有？直接对 AI 说：「帮我做一个 i程序，用来XX」。AI 会自动生成并装上桌面。', arrow: 'none', advance: 'button' },
        { target: '.chatbox-inputrow', title: '动手试一句', content: '输入：「帮我做一个i程序，每天给我一句诗词日历」发送。稍等片刻，新图标就会出现在桌面上！', arrow: 'up', advance: 'input', tip: '生成的新程序同样可拖拽排序、可卸载。' }
      ]
    },
    {
      id: 'c7-mode-switch', level: 'basic', icon: '🌀', title: '第七课 · 三种形态随心切',
      desc: 'i专注、i缩小整理、无限画布，三种形态一键切换。',
      steps: [
        { target: '#topbarFocusBtn', title: '形态一：i专注模式', content: '点击顶栏这个按钮（或按 F11），进入无干扰专注模式，再点一次退出。', arrow: 'down', advance: 'button', action: 'noop', tip: '写长文、跑长任务时特别好用。' },
        { target: '#mo-canvas-dock', title: '形态二：i缩小整理模式', content: '点左下角这个按钮，所有对话窗口缩小成卡片浮在画布上，随意整理布局。', arrow: 'up', advance: 'button', action: 'open-canvas-overview', tip: '整理模式=总览视图，拖卡片即整布局。' },
        { target: null, title: '形态三：无限画布', content: '整理模式下点击任意卡片即可放大回正常对话；画布可以无限延伸缩放。三种形态随时一键互切！', arrow: 'none', advance: 'button', tip: '新手村毕业！进阶篇等你解锁。' }
      ]
    },

    /* ---------- 进阶篇 ---------- */
    {
      id: 'a1-collab', level: 'advanced', icon: '👥', title: '进阶一 · 多人协作模式',
      desc: '创建协作组，多个 AI 窗口同时开工。',
      steps: [
        { target: null, title: '一个 AI 干活慢？开个组！', content: '多人协作=多个 AI 窗口加入同一个任务组，互相播报、分工干活。入口：对话中让 AI「建组协作」或使用协作报话。', arrow: 'none', advance: 'button' },
        { target: '.chatbox-inputrow', title: '动手创建协作组', content: '输入：「建一个3人协作组，一起整理我的项目文件」发送，观察多个窗口自动开工！', arrow: 'up', advance: 'input', tip: '组内成员可互相插话、审核交付。' }
      ]
    },
    {
      id: 'a2-interject', level: 'advanced', icon: '⚡', title: '进阶二 · 中途插话与拖拽改派',
      desc: '任务跑着也能插话调整，还能把任务拖到别的对话框。',
      steps: [
        { target: null, title: 'AI 干活时你说了算', content: '长任务执行中，直接在输入框输入新指令以「（用户插话·务必响应）」开头发送——AI 会立即调整方向，不用等任务结束。', arrow: 'none', advance: 'button' },
        { target: '.chatbox-inputrow', title: '插话排序与拖拽改派', content: '发出去的插话会排在任务队列里按序执行；也可以按住消息气泡拖到另一个对话框，把任务改派给别的窗口。', arrow: 'up', advance: 'button', tip: '插话优先级最高，AI 必须响应。' }
      ]
    },
    {
      id: 'a3-appearance', level: 'advanced', icon: '🎨', title: '进阶三 · 界面颜色风格与字号',
      desc: '换主题、调字号，打造顺眼的自己的工作台。',
      steps: [
        { action: 'open-settings', target: '#settingsOverlay', title: '第 1 步：打开设置面板', content: '进入设置面板，找到「外观/主题」页签。', arrow: 'auto', advance: 'button', tip: '浅色/深色/跟随系统任你选。' },
        { target: '#settingsOverlay', title: '第 2 步：挑一个主题色', content: '点选喜欢的主题色与风格，整个界面立刻变色。', arrow: 'auto', advance: 'button' },
        { target: '#settingsOverlay', title: '第 3 步：调字号', content: '在设置里滑动字号，从界面文字到对话内容大小全局生效。调到看着最舒服为止！', arrow: 'auto', advance: 'button', tip: '字号修改即时生效，不用重启。' }
      ]
    }
  ];

  /* 引擎探测通道：charlie 的引擎可用来判断课程数据是否就绪 */
  window.ZF_VILLAGE_DATA_READY = true;
})();
