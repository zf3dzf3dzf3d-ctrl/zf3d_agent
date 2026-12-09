/* ui.dockapps-gameasset —— Dock 程序「i游戏素材」（alpha 2026-12-05）
 * 与主文件解耦：只经 window.ZFDockBridge {register, createAppWindow, zfVerSrc}
 * 交互；由 ui-mounts 装载器在 DOMContentLoaded 后注入（晚于 zf-app-dock.js，
 * 桥必然就绪）。窗口体懒加载 public/js/zf-app-gameasset.js（window.ZFGameAsset）。
 */
(function () {
  'use strict';
  var b = window.ZFDockBridge;
  if (!b || !b.register || !b.createAppWindow) {
    console.warn('[ui.dockapps-gameasset] ZFDockBridge 未就绪，跳过');
    return;
  }
  var register = b.register, createAppWindow = b.createAppWindow, zfVerSrc = b.zfVerSrc;

  var ICON_GA = '<svg viewBox="0 0 24 24" width="34" height="34" fill="none" stroke="#fff" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><rect x="2.5" y="8" width="19" height="11" rx="4.5"/><path d="M7.5 12v3M6 13.5h3"/><circle cx="15.5" cy="12.6" r="0.7" fill="#fff" stroke="none"/><circle cx="18.3" cy="14.6" r="0.7" fill="#fff" stroke="none"/></svg>';

  var gaWin = null;
  function openGA() {
    if (!gaWin) {
      gaWin = createAppWindow({
        id: 'zfGameAssetWin',
        title: 'i游戏素材',
        icon: ICON_GA,
        bodyHtml: '<div id="zfGameAssetBody" style="flex:1;overflow:hidden;display:flex;"></div>',
        onClose: function (w) {
          if (window.ZFGameAsset && window.ZFGameAsset.onClose) window.ZFGameAsset.onClose();
          w.classList.remove('open');
        }
      });
      document.body.appendChild(gaWin);
    }
    gaWin.classList.add('open');
    var body = gaWin.querySelector('#zfGameAssetBody');
    if (body) {
      if (!body.dataset.zfgaMounted) {
        body.dataset.zfgaMounted = '1';
        var s = document.createElement('script');
        s.src = zfVerSrc('js/zf-app-gameasset.js');
        s.onload = function () { if (window.ZFGameAsset && window.ZFGameAsset.onOpen) window.ZFGameAsset.onOpen(body); };
        s.onerror = function () { body.innerHTML = '<div style="margin:auto;color:#f88">i游戏素材界面加载失败（js/zf-app-gameasset.js）</div>'; };
        document.head.appendChild(s);
      } else if (window.ZFGameAsset) {
        window.ZFGameAsset.onOpen(body);
      }
    }
  }

  register({
    id: 'gameasset-app',
    name: 'i游戏素材',
    icon: ICON_GA,
    onClick: openGA
  });
})();
