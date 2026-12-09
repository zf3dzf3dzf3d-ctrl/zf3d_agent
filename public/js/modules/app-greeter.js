/* ES Module 试点·入口模块（delta 2026-12-04）
 * 验证链路：index.html 以 type="module" 挂载本文件 → import 同目录工具模块 → DOM 渲染。
 * 渲染全程 textContent（零 innerHTML），与 P0 安全防线同口径。
 * 可见物：右下角一枚低存在感小徽章，证明模块链路活着；不需要时删掉 index.html 挂载行即可。 */
import { nowStamp } from './zfmod-utils.js';

function mount() {
  if (document.getElementById('zf-esm-pilot')) return;
  var chip = document.createElement('div');
  chip.id = 'zf-esm-pilot';
  chip.style.cssText = 'position:fixed;right:10px;bottom:10px;z-index:9999;' +
    'background:rgba(16,110,84,.85);color:#fff;font:12px/1.7 sans-serif;' +
    'padding:2px 10px;border-radius:10px;opacity:.72;pointer-events:none;';
  chip.textContent = 'ESM 试点已生效 · ' + nowStamp();
  document.body.appendChild(chip);
  console.log('[esm-pilot] ES module 链路 OK（import/挂载/渲染全通）');
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', mount);
} else {
  mount();
}
