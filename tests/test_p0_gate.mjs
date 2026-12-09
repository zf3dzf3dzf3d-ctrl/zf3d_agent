// 验证 p0-stress-test.html 新门槛逻辑：提取页面真实 <script>，stub DOM/canvas，脚本时钟驱动。
// 场景A：持续16.7ms + 第600帧一次30ms抖动 → 应 PASS（稳健口径，单次抖动不否决）
// 场景B：持续25ms（40FPS）→ 应 FAIL（持续卡顿必须拦住）
import { readFileSync } from 'fs';

const html = readFileSync('public/p0-stress-test.html', 'utf8');
const m = html.match(/<script>([\s\S]*?)<\/script>/);
if (!m) { console.error('FAIL: 未找到 <script>'); process.exit(2); }
const src = m[1];

function run(deltas, label) {
  let t = 1000000, idx = 0;
  const raf = [];
  const sandbox = {
    performance: { now: () => t },
    requestAnimationFrame: (cb) => raf.push(cb),
    document: {
      title: '',
      getElementById: (id) => id === 'cv'
        ? { width: 1920, height: 1080, getContext: () => new Proxy({}, { get: () => () => {} }) }
        : {},
    },
    addEventListener: () => {},
    innerWidth: 1920, innerHeight: 1080,
  };
  sandbox.window = sandbox;
  const fn = new Function('performance','requestAnimationFrame','document','addEventListener','innerWidth','innerHeight','window', src);
  fn(sandbox.performance, sandbox.requestAnimationFrame, sandbox.document, sandbox.addEventListener, sandbox.innerWidth, sandbox.innerHeight, sandbox.window);
  let ticks = 0;
  while (sandbox.document.title !== 'P0-DONE' && ticks < 3000) {
    t += deltas[idx % deltas.length]; idx++; ticks++;
    for (const cb of raf.splice(0)) cb(t);
  }
  const r = sandbox.window.P0_REPORT;
  if (!r) { console.error(`FAIL[${label}]: 30s 未出报告`); return null; }
  console.log(`[${label}] avg=${r.fpsAvg} postWarm=${r.fpsAvgPostWarm} 1%low=${r.fps1Low} instMin=${r.fpsMinInst} hit=${r.hitMsAvg}ms vis=${r.visNodes} lod=${r.lod} gate=${JSON.stringify(r.gate)}`);
  if (r.lod !== (r.visNodes <= 300 ? 0 : 1)) { console.error(`FAIL[${label}]: LOD不变量破坏 lod=${r.lod} vis=${r.visNodes}`); pass = false; }
  return r;
}

const A = []; for (let i = 0; i < 2500; i++) A.push(i === 600 ? 30 : 16.7);
const B = []; for (let i = 0; i < 2500; i++) B.push(25);

const ra = run(A, 'A流畅+偶发抖动');
const rb = run(B, 'B持续40FPS');

let pass = true;
if (!ra || !rb) pass = false;
if (ra && ra.gate.fps55_30s !== true) { console.error('FAIL: 场景A应放行（均值+1%低帧双达标）'); pass = false; }
if (ra && !(ra.fps1Low >= 55 && ra.fpsAvgPostWarm >= 55)) { console.error('FAIL: A统计口径异常'); pass = false; }
if (rb && rb.gate.fps55_30s !== false) { console.error('FAIL: 场景B应拦截（持续卡顿）'); pass = false; }
if (rb && rb.fpsMinInst > 55) { console.error('FAIL: B瞬时最低应<55（展示字段仍如实）'); pass = false; }

console.log(pass ? 'ALL PASS' : 'HAS FAIL');
process.exit(pass ? 0 : 1);
