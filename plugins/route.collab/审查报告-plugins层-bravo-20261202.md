# bravo · plugins/ 插件层代码审查报告（组 collab_1796171182960_501b）

审查范围：plugins/ 全部 41 个插件目录，74 个 .py/.js 文件，20,813 行。方法：全量模式扫描（eval/exec/shell=True/pickle/yaml.load/verify=False/硬编码密钥/subprocess/innerHTML/SQL拼接）→ 高危点逐个上下文实判 → 精读 route.collab 核心（collab_channel.py 3166 行 / collab.js 3178 行）。

---

## 一、安全隐患

### 【严重】S1 · 用户上传图片无 MIME 校验，恶意内容落盘可达浏览器（collab_channel.py L3050-3071）
```python
ext = _os.path.splitext(name)[1].lower()
if ext not in ('.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp'):
    ext = '.png'
fn = 'u%d_%d%s' % (int(_now() * 1000), i + 1, ext)
with open(_os.path.join(updir, fn), 'wb') as f:
    f.write(raw)
```
文件名不可控（服务端生成）、扩展名白名单正确——路径穿越无门。但内容零校验：任意字节（HTML/SVG/EXE 头）都可存为 .png。本服务静态托管若以 Content-Type: image/png 直出且浏览器嗅探，可执行脚本。**本机单用户场景危害有限（一般），若暴露局域网则升级为严重**。建议加魔数校验：
```python
_MAGICS = ((b'\x89PNG', '.png'), (b'\xff\xd8\xff', '.jpg'), (b'GIF8', '.gif'),
           (b'RIFF', '.webp'), (b'BM', '.bmp'))
ok = any(raw.startswith(m) for m, _ in _MAGICS)
if not ok:
    raise ValueError('第 %d 张图片内容不是合法图片（魔数校验失败）' % (i + 1))
```

### 【严重→建议】S2 · collab.js 35 处 innerHTML，静态注入为主，1 处动态键有注入面（ui/collab.js L1275-1278）
```js
head.innerHTML = codes.map(function (cn) {
  return '<span class="zf-lb-dot" data-code="' + cn + '" title="协作师·' + cn + '" ...>' + cn.charAt(0).toUpperCase() + '</span>';
}).join('');
```
`cn` 来自服务端成员名册代号（join 时代码限定北约音标池，正常不可控）；但 codename 可由 join 携带任意字符串，若有人以恶意代号入组即注入 title/data-code 属性。**实际利用前提苛刻（要入组且其它 UI 已用 textContent 转义同类内容），建议防御性修复**：
```js
var safe = String(cn).replace(/[<>&"']/g, function(c){
  return {'<':'&lt;','>':'&gt;','&':'&amp;','"':'&quot;',"'":'&#39;'}[c]; });
return '<span class="zf-lb-dot" data-code="' + safe + '" title="协作师·' + safe + '" ...';
```
其余 innerHTML（LB_CSS/模板/图标 SVG）均为常量，textContent 已覆盖用户文本渲染（L443/588/1289），整体 XSS 面控制良好。

### 【一般】S3 · _flag_lock/_mono_lock 职责不明（collab_channel.py L93/100）
两把 Lock 与主 _lock(RLock) 并存，注释缺失。锁混用是本项目历史死锁根源（免疫卡在案），建议补注释说明各自保护对象，或统一收敛到 _lock。

---

## 二、正确性

### 【一般】C1 · route.igen L117-120：HTTP 线程内阻塞等 ComfyUI 启动最长 180 秒
```python
subprocess.Popen(bat, cwd=COMFY_DIR, creationflags=subprocess.CREATE_NEW_CONSOLE)
for _ in range(60):  # 最多等 180 秒
    time.sleep(3)
```
单线程 HTTPServer 下全服务停摆 3 分钟；ThreadingHTTPServer 下仅该请求挂 180s（无超时上限响应）。建议后台线程轮询 + 立即返回"启动中"状态，前端轮询进度。

### 【一般】C2 · collab-watchdog 与 route.collab 目录残留 12 个 .bak 文件被 git 跟踪（仓库卫生）
`collab-watchdog/main.py.bak.20261201_*` ×5、`test_watchdog.py.bak.*` ×3、route.collab 下 ×4+。历史 .bak 应清理出库（.gitignore 已有 *.bak 规则，这些是入库早于规则的历史遗留），建议 `git rm --cached`。

### 【建议】C3 · route.music L121/139 curl 子进程 timeout 硬编码 +5/+30 秒
外部网络抖动下最长挂 30+ 秒，建议配置化或缩短兜底。

### 【建议】C4 · evolution_watchdog_kick.py L22-30 Popen 后不 join、不检查 returncode
守护拉起失败静默（仅 print），建议记录日志文件。

---

## 三、可读性

### 【建议】R1 · collab_channel.py 3166 行单文件巨型模块
say/inject/done/review/collect/wakeup 等全部处理器 + 持久化 + 门禁挤在一个文件，圈复杂度高。建议按职责拆分为 channel_core / channel_gate / channel_persist，或至少补模块级目录注释。

### 【建议】R2 · _plugins 根 evolution_watchdog_kick.py 游离在插件目录规范外
其他均为「目录+main.py+manifest.json」结构，此文件裸放 plugins/ 根，建议移入目录化结构或移出 plugins/。

---

## 总体结论
**可以合入（有条件）**：无致命安全洞、无 SQL 注入（全部参数化或 f-string 拼接对象为服务端白名单值，实判无注入面）、subprocess 全部列表传参无 shell=True。S1/S2 建议在下次触碰对应文件时顺手修复；C1 建议排期。

---
*审查方法存档：全量扫描+上下文实判双轮法；危险模式全量清单与行号证据见本报告；生成于 2026-12-02 组任务「项目路径是6.2」协作审查*
