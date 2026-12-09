#!/usr/bin/env node
// ============================================================
// 前端静态校验网关 verify_frontend.js v1.3
// 适用：无构建系统的多脚本前端（index.html 外链 script + 少量内联块）
// 检查项：
//   A. 语法网关   —— node --check 全量扫描 public/js 全树（含 vendor）
//   B. 引用完整性 —— 按真实标签走查（不受内联串里"幻影标签"欺骗）：缺失=FAIL / 重复=FAIL /
//                    bundle成员又被单独加载(双重执行)=FAIL
//   C. 孤儿脚本   —— 顶层 .js 既不被 index.html 引用也不属任何 bundle 组（WARN，白名单可配）
//   D. 全局顺序   —— 深度感知：剥离字符串/注释后，只有「顶层(深度0)裸消费 App」且排在首个
//                    定义者之前 = 顺序倒挂 FAIL；函数体内引用(运行时才执行)只 WARN。
//                    v1.1 教训：把函数体引用也判 FAIL 会产生 4 个误报（探针4 实证全为深度>0）。
//   E. 标签对账   —— 内联块体剥离字符串后计数：开标签数 vs (外链+内联) 不一致 = WARN
//                    v1.1 教训：内联脚本字符串里写着 '<script src=...>'（如 dialog-shim 动态
//                    注入代码）会把开标签计数虚增 1（241 vs 真实 240）。
// 用法：node scripts/verify_frontend.js [--html public/index.html] [--json 落盘路径]
// 退出码：0=PASS；1=存在 FAIL（可直接当交付门禁）；2=环境错误
// 零依赖纯 Node。FAIL 拦交付，WARN 只提示不拦。
// 已知局限：正则字面量不剥离（宁可漏报不误报）；模板串 ${} 内代码不检测。
// ============================================================
'use strict';
var fs = require('fs');
var path = require('path');
var cp = require('child_process');

var args = process.argv.slice(2);
function argOf(name, dft) { var i = args.indexOf(name); return (i >= 0 && args[i + 1]) ? args[i + 1] : dft; }
var ROOT = process.cwd();
var HTML = argOf('--html', path.join('public', 'index.html'));
var JSONOUT = argOf('--json', '');
var HTML_PATH = path.isAbsolute(HTML) ? HTML : path.join(ROOT, HTML);

var ORPHAN_EXEMPT_FILES = []; // 显式豁免：'js/xxx.js  由 yyy 动态加载'——逐个实测后加

var findings = { fail: [], warn: [], info: [] };
function fail(sec, msg, detail) { findings.fail.push({ section: sec, msg: msg, detail: detail || '' }); }
function warn(sec, msg, detail) { findings.warn.push({ section: sec, msg: msg, detail: detail || '' }); }
function info(sec, msg) { findings.info.push({ section: sec, msg: msg, detail: '' }); }

// ---------- 剥离字符串与注释（保留换行与代码结构；sq/dq/tpl 内容变空格，含其中的 <script 字样） ----------
function stripJs(src) {
  var out = '';
  var i = 0, n = src.length;
  var mode = 'code';
  while (i < n) {
    var c = src[i], d = i + 1 < n ? src[i + 1] : '';
    if (mode === 'code') {
      if (c === '/' && d === '/') { mode = 'line'; out += '  '; i += 2; continue; }
      if (c === '/' && d === '*') { mode = 'block'; out += '  '; i += 2; continue; }
      if (c === "'") { mode = 'sq'; out += ' '; i++; continue; }
      if (c === '"') { mode = 'dq'; out += ' '; i++; continue; }
      if (c === '`') { mode = 'tpl'; out += ' '; i++; continue; }
      out += c; i++; continue;
    }
    if (mode === 'line') { if (c === '\n') { mode = 'code'; out += '\n'; } else out += ' '; i++; continue; }
    if (mode === 'block') { if (c === '*' && d === '/') { mode = 'code'; out += '  '; i += 2; } else { out += c === '\n' ? '\n' : ' '; i++; } continue; }
    if (mode === 'sq' || mode === 'dq') {
      if (c === '\\') { out += '  '; i += 2; continue; }
      if ((mode === 'sq' && c === "'") || (mode === 'dq' && c === '"')) { mode = 'code'; out += ' '; i++; continue; }
      out += c === '\n' ? '\n' : ' '; i++; continue;
    }
    if (mode === 'tpl') {
      if (c === '\\') { out += '  '; i += 2; continue; }
      if (c === '`') { mode = 'code'; out += ' '; i++; continue; }
      out += c === '\n' ? '\n' : ' '; i++; continue;
    }
  }
  return out;
}

// ---------- 读 HTML：真实标签走查（外链 src 序列 + 内联块） ----------
var html = '';
try { html = fs.readFileSync(HTML_PATH, 'utf8'); }
catch (e) { console.error('[FATAL] 读不到 HTML: ' + HTML_PATH + ' :: ' + e.message); process.exit(2); }
// v1.3 修复：先剥 HTML 注释再走查标签——「CSP 评估」注释里写着 '<script>' 字样会把
// 真标签 zf-dialog-shim 吞进假内联块（v1.2 实证 235/5 假数）；浏览器不执行注释内标签，剥掉语义也正确。
// 已知局限：若内联 JS 字符串里恰含 '<!--' 与远处 '-->' 配对会误吞——本项目 index.html 实测无此形态。
html = html.replace(/<!--[\s\S]*?-->/g, ' ');
var srcs = [], inlineCount = 0, inlineDefApp = 0;
var htmlStrippedForCount = []; // 逐段重建：标签文本保留，内联体换成剥离后文本
var lastEnd = 0;
var reTag = /<script\b([^>]*)>([\s\S]*?)<\/script>/gi, mt;
while ((mt = reTag.exec(html)) !== null) {
  htmlStrippedForCount.push(html.slice(lastEnd, mt.index));
  var attrs = mt[1], body = mt[2];
  var sm = /src\s*=\s*["']([^"']+)["']/i.exec(attrs);
  if (sm) { srcs.push(sm[1]); htmlStrippedForCount.push(mt[0]); }
  else {
    inlineCount++;
    var bodyClean = stripJs(body);
    if (/window\.App\s*=(?!=)/.test(bodyClean)) inlineDefApp++;
    htmlStrippedForCount.push('<script' + attrs + '>' + bodyClean + '</script>');
  }
  lastEnd = mt.index + mt[0].length;
}
htmlStrippedForCount.push(html.slice(lastEnd));
var htmlCounting = htmlStrippedForCount.join('');
var tagOpenCount = (htmlCounting.match(/<script\b/gi) || []).length;

var localSrcs = [];
srcs.forEach(function (s) {
  if (/^(https?:)?\/\//i.test(s) || /^(data|blob):/i.test(s)) return;
  localSrcs.push(s.split('?')[0].split('#')[0].replace(/^\//, ''));
});

// ---------- bundle 组成员（真源 tools/quality/bundle_groups.json，取 basename 匹配） ----------
var bundleMembers = {};
var bgPath = path.join(ROOT, 'tools', 'quality', 'bundle_groups.json');
var bgLoaded = false;
try {
  var bg = JSON.parse(fs.readFileSync(bgPath, 'utf8'));
  var groups = bg.groups || bg;
  Object.keys(groups).forEach(function (g) {
    var arr = groups[g];
    (Array.isArray(arr) ? arr : (arr && arr.files) || []).forEach(function (f) {
      bundleMembers[path.basename(String(f).split('?')[0])] = g;
    });
  });
  bgLoaded = Object.keys(bundleMembers).length > 0;
} catch (e) { /* 读不到则退化 */ }
if (!bgLoaded) info('C', 'bundle_groups.json 不可读（' + bgPath + '），孤儿判定未排除 bundle 成员');

// ---------- B. 引用完整性 ----------
var seen = {}, missing = [], dup = [], doubleExec = [];
localSrcs.forEach(function (p) {
  if (seen[p]) { dup.push(p); return; }
  seen[p] = true;
  if (!fs.existsSync(path.join(ROOT, 'public', p))) missing.push(p);
  if (p.indexOf('bundles/') < 0 && bundleMembers[path.basename(p)]) doubleExec.push(p);
});
missing.forEach(function (p) { fail('B', '引用缺失: ' + p, 'index.html 引用了不存在的文件'); });
dup.forEach(function (p) { fail('B', '重复引用: ' + p, '同一 src 出现多次，代码被执行两遍'); });
doubleExec.forEach(function (p) { fail('B', '双重执行: ' + p, '该文件属 bundle 组 ' + bundleMembers[path.basename(p)] + '，bundle 已含其内容，单独加载=跑两遍'); });

// ---------- A. 语法网关 ----------
function walkJs(dir, out) {
  var es; try { es = fs.readdirSync(dir, { withFileTypes: true }); } catch (e) { return; }
  es.forEach(function (e) {
    var fp = path.join(dir, e.name);
    if (e.isDirectory()) walkJs(fp, out);
    else if (e.isFile() && e.name.endsWith('.js')) out.push(fp);
  });
}
var allJs = [];
walkJs(path.join(ROOT, 'public', 'js'), allJs);
var syntaxBad = [], syntaxOk = 0;
allJs.forEach(function (fp) {
  var r = cp.spawnSync('node', ['--check', fp], { encoding: 'utf8', windowsHide: true });
  if (r.status !== 0) syntaxBad.push({ file: path.relative(ROOT, fp), err: ((r.stderr || r.stdout || 'unknown') + '').trim().split(/\r?\n/).slice(-3).join(' | ').slice(0, 300) });
  else syntaxOk++;
});
syntaxBad.forEach(function (b) { fail('A', '语法错误: ' + b.file, b.err); });

// ---------- C. 孤儿脚本（排除 bundle 成员） ----------
var jsTop = fs.readdirSync(path.join(ROOT, 'public', 'js'), { withFileTypes: true })
  .filter(function (e) { return e.isFile() && e.name.endsWith('.js'); })
  .map(function (e) { return 'js/' + e.name; });
var referenced = {};
localSrcs.forEach(function (p) { referenced[p] = true; });
var orphans = jsTop.filter(function (p) {
  if (referenced[p]) return false;
  if (bgLoaded && bundleMembers[path.basename(p)]) return false;
  for (var i = 0; i < ORPHAN_EXEMPT_FILES.length; i++) if (ORPHAN_EXEMPT_FILES[i] === p) return false;
  return true;
});
orphans.forEach(function (p) { warn('C', '孤儿脚本: ' + p, '未被 index.html 引用' + (bgLoaded ? '、不属任何 bundle 组' : '') + '（确属动态加载请加 ORPHAN_EXEMPT_FILES 并注明依据）'); });

// ---------- D. 全局顺序体检（深度感知） ----------
var RE_DEFINER = /window\.App\s*=(?!=)/;
var RE_CONS = /(^|[^\w.$])App\s*(\.|\[)/; // 剥离后；window.App 因前导 . 被排除
function analyzeFile(raw) {
  var clean = stripJs(raw);
  var isDefiner = RE_DEFINER.test(clean);
  var topLevel = 0, bodyLevel = 0; // 消费点计数（按深度）
  var depth = 0, i = 0, n = clean.length;
  while (i < n) {
    var m = RE_CONS.exec(clean.slice(i, i + 12));
    if (m && m.index === 0) {
      if (depth === 0) topLevel++; else bodyLevel++;
      i += m[0].length; continue;
    }
    var c = clean[i];
    if (c === '{') depth++;
    else if (c === '}') { if (depth > 0) depth--; }
    i++;
  }
  return { isDefiner: isDefiner, topLevel: topLevel, bodyLevel: bodyLevel };
}
var ordered = localSrcs.filter(function (p) { return p.indexOf('js/') === 0; }).map(function (p) {
  var raw = '';
  try { raw = fs.readFileSync(path.join(ROOT, 'public', p), 'utf8'); } catch (e) { raw = ''; }
  var a = analyzeFile(raw); a.p = p; return a;
});
var idxDef = -1;
for (var i = 0; i < ordered.length; i++) { if (ordered[i].isDefiner) { idxDef = i; break; } }
var earlyTop = [], earlyBody = [], unguarded = [];
if (inlineDefApp > 0) {
  info('D', 'index.html 内联块定义 window.App x' + inlineDefApp + '（视为最早定义者，src 序列倒挂检查跳过）');
} else if (idxDef === -1) {
  warn('D', '未发现任何 window.App 定义者（内联+外链均无）', '若前端确用 App 命名空间，定义逻辑可能在动态加载链里，请人工确认');
} else {
  for (var j = 0; j < idxDef; j++) {
    var o = ordered[j];
    if (o.topLevel > 0) earlyTop.push(o.p + '(顶层x' + o.topLevel + ')');
    else if (o.bodyLevel > 0) earlyBody.push(o.p);
  }
  earlyTop.forEach(function (p) { fail('D', '顺序倒挂: ' + p, '顶层裸消费 App 却排在首个定义者 ' + ordered[idxDef].p + ' (src第' + (idxDef + 1) + '个) 之前——脚本一加载即崩'); });
  earlyBody.forEach(function (p) { warn('D', '早期函数体引用: ' + p, '排在定义者前加载，函数体内引用 App（运行时调用才触发）——若可能在定义前被调用仍有风险'); });
  ordered.forEach(function (o) { if ((o.topLevel + o.bodyLevel) > 0 && !o.isDefiner) unguarded.push(o.p); });
  if (unguarded.length) warn('D', '无守卫消费者 ' + unguarded.length + ' 个', '裸用 App 且本文件无 window.App= 兜底，全靠加载顺序（清单见 JSON unguardedApp）');
}

// ---------- E. 标签对账（用剥离后的 html 计数） ----------
if (tagOpenCount !== srcs.length + inlineCount) {
  warn('E', '剥离后开标签 ' + tagOpenCount + ' 个，但解析出 外链' + srcs.length + '+内联' + inlineCount + '=' + (srcs.length + inlineCount), '可能存在未闭合标签或属性异常，请人工核对 index.html');
}

// ---------- 汇总 ----------
var jsTotalBytes = 0;
allJs.forEach(function (fp) { try { jsTotalBytes += fs.statSync(fp).size; } catch (e) {} });
var line = Array(62).join('=');
console.log(line);
console.log('前端静态校验网关 v1.3  @ ' + new Date().toISOString());
console.log('HTML: ' + HTML_PATH);
console.log(line);
console.log('[A·语法]   node --check 全量: OK ' + syntaxOk + ' / FAIL ' + syntaxBad.length + ' (扫描 ' + allJs.length + ' 个 .js)');
console.log('[B·引用]   外链 src ' + srcs.length + ' 个（本地 ' + localSrcs.length + '）：缺失 ' + missing.length + ' / 重复 ' + dup.length + ' / 双重执行 ' + doubleExec.length + (bgLoaded ? ' (bundle成员在册: ' + Object.keys(bundleMembers).length + ')' : ''));
console.log('[C·孤儿]   顶层 .js ' + jsTop.length + '，真孤儿(排除bundle成员): ' + orphans.length);
console.log('[D·顺序]   首个App定义者: ' + (idxDef >= 0 ? ordered[idxDef].p + ' (src第' + (idxDef + 1) + '个)' : (inlineDefApp > 0 ? '内联块x' + inlineDefApp : '未发现')) + '；顶层倒挂: ' + earlyTop.length + '；早期函数体引用: ' + earlyBody.length + '；无守卫消费者: ' + unguarded.length);
console.log('[E·对账]   剥离后开标签 ' + tagOpenCount + ' = 外链 ' + srcs.length + ' + 内联 ' + inlineCount + (tagOpenCount === srcs.length + inlineCount ? ' ✓' : ' ✗'));
console.log('[规模]     public/js 合计 ' + allJs.length + ' 个 .js / ' + (jsTotalBytes / 1048576).toFixed(2) + ' MB');
if (findings.fail.length) {
  console.log(line); console.log('FAIL (' + findings.fail.length + '):');
  findings.fail.forEach(function (f) { console.log('  [' + f.section + '] ' + f.msg + (f.detail ? '\n         ' + f.detail : '')); });
}
if (findings.warn.length) {
  console.log(line); console.log('WARN (' + findings.warn.length + ') 前 30 条:');
  findings.warn.slice(0, 30).forEach(function (f) { console.log('  [' + f.section + '] ' + f.msg + (f.detail ? '\n         ' + f.detail : '')); });
}
if (findings.info.length) {
  console.log(line); console.log('INFO (' + findings.info.length + '):');
  findings.info.forEach(function (f) { console.log('  [' + f.section + '] ' + f.msg); });
}
if (JSONOUT) {
  var jpath = path.isAbsolute(JSONOUT) ? JSONOUT : path.join(ROOT, JSONOUT);
  fs.writeFileSync(jpath, JSON.stringify({
    version: '1.3', generatedAt: new Date().toISOString(), html: HTML_PATH,
    stats: {
      scriptOpenTagsStripped: tagOpenCount, scriptTags: srcs.length, inlineBlocks: inlineCount, inlineDefApp: inlineDefApp,
      localScripts: localSrcs.length, jsFiles: allJs.length, jsBytes: jsTotalBytes,
      syntaxOk: syntaxOk, syntaxFail: syntaxBad.length,
      missing: missing, dup: dup, doubleExec: doubleExec, orphans: orphans,
      bundleLoaded: bgLoaded, bundleMemberCount: Object.keys(bundleMembers).length,
      firstAppDefiner: idxDef >= 0 ? ordered[idxDef].p : null,
      earlyTopLevel: earlyTop, earlyBodyLevel: earlyBody, unguardedApp: unguarded
    },
    fail: findings.fail, warn: findings.warn, info: findings.info
  }, null, 2), 'utf8');
  console.log('[JSON] ' + jpath);
}
console.log(line);
var verdict = findings.fail.length ? 'FAIL' : 'PASS';
console.log('结论: ' + verdict + '  (FAIL=' + findings.fail.length + ' WARN=' + findings.warn.length + ')');
process.exit(findings.fail.length ? 1 : 0);
