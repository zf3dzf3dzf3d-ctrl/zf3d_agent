// ZFRich v2.2 渲染引擎端到端断言（Node VM 沙箱直跑，bravo 2026-12-03 修订版）
// 真实管线：extract(text)→{text,pid} →(模拟 marked 包 <p>)→ restore(html)
const fs = require('fs'), vm = require('vm');
const src = fs.readFileSync('public/js/app-zfrich.js', 'utf8');
const sandbox = {
  console, URL, fetch: async () => ({ ok: false, json: async () => ({}) }),
  setTimeout, clearTimeout, setInterval, clearInterval,
  document: {
    getElementById: () => null,
    createElement: () => ({ style: {}, setAttribute() {}, appendChild() {}, textContent: '' }),
    head: { appendChild() {} }, documentElement: { appendChild() {} },
    addEventListener() {}, querySelectorAll: () => [],
  },
};
sandbox.window = sandbox;
sandbox.location = { href: 'http://127.0.0.1:8630/' };
vm.createContext(sandbox);
vm.runInContext(src, sandbox);
const ZF = sandbox.window.ZFRich;
if (!ZF) { console.log('FAIL: ZFRich 未导出'); process.exit(1); }
console.log('[0] ZFRich version =', ZF.version);

const sample = [
  ':::zfrich[type=chart height=300]',
  '{"xAxis":{"type":"category","data":["A","B"]},"yAxis":{"type":"value"},"series":[{"type":"bar","data":[1,2]}]}',
  ':::',
  ':::zfrich[type=chart nozoom=1]',
  '{"xAxis":{"type":"category","data":["C"]},"series":[{"type":"line","data":[3]}],"dataZoom":[{"type":"inside"}]}',
  ':::',
  ':::zfrich[type=chart]',
  'chart.setOption({"series":[{"type":"pie","data":[{"value":1,"name":"x"}]}]});',
  ':::',
  ':::zfrich[type=image src=https://example.com/pic.jpg]',
  ':::',
  ':::zfrich[type=video src=https://www.bilibili.com/video/BV1GJ411x7h7]',
  ':::',
  ':::zfrich[type=video src=https://www.youtube.com/watch?v=dQw4w9WgXcQ]',
  ':::',
  ':::zfrich[type=video src=https://example.com/movie.mp4]',
  ':::',
  ':::zfrich[type=controls]',
  'slider 标签=透明度 min=0 max=1 step=0.1 value=0.6 key=opacity',
  'button 标签=切暗色 payload={"backgroundColor":"#1a1a2e"} key=theme',
  ':::zfrich[type=chart height=280]',
  '{"xAxis":{"type":"category","data":["A"]},"series":[{"type":"bar","data":[5]}]}',
  ':::',
  ':::',
  ':::zfrich[type=webpage src=https://example.com height=420]',
  ':::',
  ':::zfrich[type=ppt autoplay=1]',
  '## 第一页',
  '内容A',
  '',
  '## 第二页',
  '内容B',
  ':::',
  ':::zfrich[type=timeline animation=fade-in]',
  '[delay=0.5s] 第一步',
  '[delay=1s] 第二步',
  ':::',
].join('\n');

let pass = 0, fail = 0;
function T(name, cond, extra) {
  if (cond) { pass++; console.log('[PASS]', name); }
  else { fail++; console.log('[FAIL]', name, extra || ''); }
}

const ex = ZF.extract(sample);
T('1 extract 返回 {text,pid}', ex && ex.pid && typeof ex.text === 'string', JSON.stringify(ex).slice(0, 80));
const phTokens = (ex.text.match(/ZFRICHPID\d+XR?\d*/g) || []);
T('2 提取出11个占位块', phTokens.length === 11, '实际=' + phTokens.length);
const htmlIn = ex.text.replace(/(ZFRICHPID\d+XR?\d*)/g, '<p>$1</p>');
const R = String(ZF.restore(htmlIn));
const dec = R.replace(/&quot;/g, '"');   // attr() 转义还原，用于 srcdoc 内部断言

T('3 chart 本地echarts库', R.indexOf('js/vendor/echarts.min.js') >= 0);
T('4 chart 自动注入dataZoom滑块', /dataZoom:\[\{type:"inside"\},\{type:"slider",height:18,bottom:6\}\]/.test(dec));
T('5 chart controls联动桥(zfrichCtl)', R.indexOf('zfrichCtl') >= 0);
T('6 nozoom=1不注入滑块(恰3处滑块注入:chart1/chart3/controls嵌套)', (dec.match(/dataZoom:\[\{type:"inside"\},\{type:"slider",height:18,bottom:6\}\]/g) || []).length === 3, '次数=' + (dec.match(/dataZoom:\[\{type:"inside"\},\{type:"slider",height:18,bottom:6\}\]/g) || []).length);
T('7 setOption整段写法兼容(unwrap后注入)', dec.indexOf('setOption({"series":[{"type":"pie","data":[{"value":1,"name":"x"}]}],dataZoom:') >= 0);
T('7b 无脏参(4个chart各恰一个,true收尾:chart1/nozoom/chart3/controls嵌套)', (dec.match(/,true\)/g) || []).length === 4, '次数=' + (dec.match(/,true\)/g) || []).length);
T('8 image 点击放大lightbox', R.indexOf('zfrich-lightbox') >= 0);
T('9 bilibili BV直嵌播放器', R.indexOf('player.bilibili.com/player.html?bvid=BV1GJ411x7h7') >= 0);
T('10 YouTube直嵌embed', R.indexOf('youtube.com/embed/dQw4w9WgXcQ') >= 0);
T('11 mp4原生video标签', R.indexOf('<video') >= 0);
T('12 controls滑块key=opacity', R.indexOf('data-key="opacity"') >= 0);
T('13 controls按钮payload', R.indexOf('backgroundColor') >= 0);
T('14 controls嵌套chart', /zfrich-controls[\s\S]*zfrich-chart/.test(R));
T('15 webpage走/api/zfrich_fetch', R.indexOf('/api/zfrich_fetch?url=') >= 0);
T('16 webpage剥script逻辑', /replace\(\/<script/.test(R));
T('17 ppt两页', /zp-slide[\s\S]*zp-slide/.test(R));
T('18 timeline+animation宏', R.indexOf('zf-tl-item') >= 0 && R.indexOf('zffa-fadein') >= 0);
T('19 无裸露围栏残留', R.indexOf(':::zfrich') < 0);

console.log('==== RESULT: PASS=' + pass + ' FAIL=' + fail + ' ====');
process.exit(fail ? 2 : 0);
