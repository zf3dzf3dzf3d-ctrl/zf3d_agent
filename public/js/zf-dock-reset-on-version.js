/* zf-dock-reset-on-version.js 【v42 2026-12-09】
 * 作用：跨版本覆盖安装后，浏览器 localStorage 里按 origin 隔离的旧版本
 * 桌面/dock 状态（旧程序名单、旧窗口几何、旧面板几何）会污染新版本
 * （实报：i无限桌面只剩 1 个图标、窗口位置尺寸错乱、0/10 空位、面板错位）。
 * 方案：版本锚三取——window.ZF_VERSION_ANCHOR（服务端可注入）→
 * meta[name=zf-version] → 硬编码兜底（发新版时随版本更新）。
 * 与上次锚定版本不同则一次性清理全部 dock 相关键并记录新版本。
 * 只动 dock 相关键，不碰 API Key、对话记录等其他数据。 */
(function () {
  try {
    var ver = String(window.ZF_VERSION_ANCHOR || '');
    if (!ver) {
      var m = document.querySelector('meta[name="zf-version"]');
      if (m) ver = String(m.getAttribute('content') || '');
    }
    if (!ver) ver = '6.3.0';   /* 兜底锚：发新版时同步更新此处 */
    var ANCHOR_KEY = 'zfVersionAnchor';
    var last = localStorage.getItem(ANCHOR_KEY);
    if (last === ver + '@v45') return;   /* 【v45】BUILD_TAG 锚升级：v42~v44 锚值恒为 6.3.0 导致重置永不触发，@v45 强制老用户重置一次（发新版须同步换 TAG） */               /* 版本没变，什么都不做 */

    /* 【v43 2026-12-09 echo】几何类键（zf_more_panel_geom_v1 / zfAppWinPos@*）移出重置清单：
       名单类键（哪些App、什么顺序）跨版本重置防打包机毒化；几何类键是本机视口数据
       （用户拖的窗口位置/大小），保留=升级后记忆不丢（用户反馈#7「无法记住拖拽位置大小」真因之一）。
       云端 dock_state.json 的 panelGeom 回灌入口已在 zf-app-dock.js 同步掐断，双保险。 */
    var DOCK_KEYS = [
      'zfDockAppOrder', 'zfDockHiddenApps', 'zfDockDesktopApps',
      'zfDockDeskDismissed', 'zfDockPanelOrder'
    ];
    DOCK_KEYS.forEach(function (k) { try { localStorage.removeItem(k); } catch (e) {} });
    localStorage.setItem(ANCHOR_KEY, ver + '@v45');
    try { console.info('[zf-dock-reset] 版本锚定变更 ' + last + ' → ' + ver + '，dock 状态已重置'); } catch (e) {}
  } catch (e) {}
})();
