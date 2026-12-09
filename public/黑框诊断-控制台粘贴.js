/* 黑框诊断探针 v1（2026-12-06）——粘贴到智能体页面 F12 控制台运行，输出 JSON 一行 */
(function () {
  var out = { vw: innerWidth, vh: innerHeight, suspects: [] };
  var els = document.querySelectorAll('body *');
  for (var i = 0; i < els.length; i++) {
    var el = els[i];
    if (el.tagName === 'SCRIPT' || el.tagName === 'STYLE' || el.tagName === 'LINK') continue;
    var cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden') continue;
    var r = el.getBoundingClientRect();
    var vw = innerWidth, vh = innerHeight;
    var wide = r.width >= vw * 0.9;
    var bottom = r.bottom >= vh - 60;
    var tall = r.height >= 90 && r.height <= 400;
    var hit = null;
    // A. 全宽贴底横条（无论定位方式）
    if (wide && bottom && tall) hit = 'bottom-wide-bar';
    // B. position:fixed 但 left/top 荒谬（NaN/超大值丢给浏览器默认定位）
    if ((cs.position === 'fixed' || cs.position === 'absolute') &&
        (el.style.left && (el.style.left.indexOf('NaN') >= 0 || parseFloat(el.style.left) > 500000)) ) hit = 'bad-inline-pos';
    // C. chatbox 但定位失效（静态流式）
    if (el.classList && el.classList.contains('chatbox') && cs.position !== 'absolute' && cs.position !== 'fixed') hit = 'chatbox-in-flow';
    // D. 最小化 dock 条
    if (el.id === 'cb-dock-bar' && wide && bottom) hit = 'cb-dock-bar-wide';
    if (hit) {
      out.suspects.push({
        hit: hit,
        tag: el.tagName.toLowerCase(),
        id: el.id || '',
        cls: (el.className && el.className.baseVal !== undefined) ? el.className.baseVal : String(el.className || ''),
        pos: cs.position,
        rect: { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) },
        inline: { left: el.style.left || '', top: el.style.top || '', w: el.style.width || '', h: el.style.height || '' }
      });
    }
  }
  // E. body/html 滚动是否被撑高（"背景被抬起来"的直接证据）
  out.bodyScrollH = document.body.scrollHeight;
  out.winInnerH = vh;
  out.docScrollH = document.documentElement.scrollHeight;
  console.log('ZFDIAG=' + JSON.stringify(out));
  return out;
})()
