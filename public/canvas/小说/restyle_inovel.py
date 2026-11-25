# -*- coding: utf-8 -*-
"""重写 inovel.html 视觉层：大师墨黑/纸白双主题（保留全部 JS 逻辑与 API）"""
import re, io, os

# 数据源动态推导：本脚本在 public\canvas\小说\ 下，向上 4 级到项目根，inovel.html 在项目根的 public\ 下
FP = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))), 'public', 'inovel.html')
src = io.open(FP, encoding='utf-8').read()

NEW_CSS = '''  * { margin:0; padding:0; box-sizing:border-box; }
  /* ================= 大师双主题 =================
     纸白：宣纸米白 + 浓墨字 + 朱砂点睛（钤印之美）
     墨黑：玄墨夜色 + 月白字 + 鎏金点睛（墨拓之美）
     data-theme=auto 时跟随系统 prefers-color-scheme */
  :root, body[data-theme="paper"], body[data-theme="auto"] {
    --bg:#efe9da; --head:#e7dfcc; --shelf:#e9e2d0; --card:#f8f4e9; --border:#cfc4aa; --line:#d9cfb8;
    --text:#2b2620; --muted:#7d7362; --content-bg:#f4efe1; --content-tx:#2e2a24;
    --accent:#9e3b2c; --accent-soft:#e9d9c4; --h3:#7a2f22; --btn:#efe9db; --sel-bg:#f8f4e9;
    --shadow:0 2px 14px rgba(60,45,20,.10); --seal:#9e3b2c;
  }
  body[data-theme="ink"] {
    --bg:#101012; --head:#17171a; --shelf:#141416; --card:#1c1c20; --border:#35353c; --line:#26262c;
    --text:#ddd8cc; --muted:#7c7a72; --content-bg:#151517; --content-tx:#d3cec2;
    --accent:#c9a35f; --accent-soft:#2b2618; --h3:#d8b877; --btn:#202024; --sel-bg:#1c1c20;
    --shadow:0 2px 14px rgba(0,0,0,.5); --seal:#c9a35f;
  }
  @media (prefers-color-scheme: dark) {
    body[data-theme="auto"] {
      --bg:#101012; --head:#17171a; --shelf:#141416; --card:#1c1c20; --border:#35353c; --line:#26262c;
      --text:#ddd8cc; --muted:#7c7a72; --content-bg:#151517; --content-tx:#d3cec2;
      --accent:#c9a35f; --accent-soft:#2b2618; --h3:#d8b877; --btn:#202024; --sel-bg:#1c1c20;
      --shadow:0 2px 14px rgba(0,0,0,.5); --seal:#c9a35f;
    }
  }
  body {
    font-family:"Noto Serif SC","Source Han Serif SC","STZhongsong","KaiTi","SimSun",serif;
    background:var(--bg); color:var(--text); height:100vh; display:flex; flex-direction:column; overflow:hidden;
  }
  header {
    padding:14px 24px; background:var(--head); border-bottom:1px solid var(--line);
    display:flex; align-items:center; gap:16px; flex-shrink:0;
  }
  header h1 { font-size:19px; color:var(--accent); letter-spacing:6px; font-weight:700; }
  header h1::before { content:""; display:inline-block; width:8px; height:19px; background:var(--accent); margin-right:12px; border-radius:1px; transform:translateY(3px); }
  header .spacer { flex:1; }
  button {
    background:var(--btn); color:var(--text); border:1px solid var(--border); border-radius:4px;
    padding:8px 16px; cursor:pointer; font-size:14px; font-family:inherit; letter-spacing:1px;
    transition:border-color .15s, color .15s;
  }
  button:hover { border-color:var(--accent); color:var(--accent); }
  button.primary { background:var(--accent); border-color:var(--accent); color:#f8f4e9; }
  button.primary:hover { filter:brightness(1.1); color:#f8f4e9; }
  button.primary:disabled { opacity:.5; cursor:wait; }
  main { flex:1; display:flex; overflow:hidden; }

  /* ---- 书架：立轴书签风 ---- */
  #shelf { width:288px; background:var(--shelf); border-right:1px solid var(--line); overflow-y:auto; padding:18px 16px; }
  #shelf h2 { font-size:13px; color:var(--muted); margin-bottom:14px; letter-spacing:4px; }
  #shelf h2::after { content:""; display:block; width:28px; height:2px; background:var(--accent); margin-top:6px; opacity:.6; }
  .book {
    display:flex; gap:12px; align-items:center; padding:12px; background:var(--card);
    border:1px solid var(--border); border-radius:4px; margin-bottom:12px; cursor:pointer;
    box-shadow:var(--shadow); transition:transform .15s, border-color .15s;
  }
  .book:hover { transform:translateX(3px); border-color:var(--accent); }
  .book.active { border-color:var(--accent); }
  .book.active::before { content:""; width:3px; align-self:stretch; background:var(--accent); border-radius:2px; margin:-12px 0 -12px -12px; }
  .book .cover {
    width:52px; height:72px; flex-shrink:0; border-radius:2px; border:1px solid var(--border);
    background:linear-gradient(160deg, var(--accent-soft), var(--card));
    writing-mode:vertical-rl; font-size:17px; font-weight:700; letter-spacing:2px; color:var(--h3);
    display:flex; align-items:center; justify-content:center; overflow:hidden; padding:4px;
  }
  .book .t { font-size:15px; font-weight:700; letter-spacing:1px; }
  .book .d { font-size:12px; color:var(--muted); margin-top:5px; }

  /* ---- 阅读区：书页 ---- */
  #reader { flex:1; display:flex; flex-direction:column; overflow:hidden; }
  #readerHead { padding:12px 28px; border-bottom:1px solid var(--line); display:flex; gap:12px; align-items:center; flex-shrink:0; background:var(--head); }
  #bookTitle { font-size:17px; font-weight:700; letter-spacing:2px; }
  #content {
    flex:1; overflow-y:auto; padding:44px max(15%, 48px); font-size:17px; line-height:2.15;
    background:var(--content-bg); color:var(--content-tx); letter-spacing:.4px;
  }
  #content p { margin-bottom:1.3em; text-indent:2em; }
  #content h3 {
    color:var(--h3); margin:2em 0 1.2em; text-indent:0; font-size:1.25em; letter-spacing:2px;
    text-align:center; position:relative; padding-bottom:12px;
  }
  #content h3::after { content:""; display:block; width:42px; height:2px; background:var(--accent); margin:10px auto 0; opacity:.75; }
  .empty { color:var(--muted); text-align:center; margin-top:20vh; font-size:15px; letter-spacing:2px; }

  /* ---- 底部控制条 ---- */
  #controls { flex-shrink:0; background:var(--head); border-top:1px solid var(--line); padding:12px 28px; display:flex; align-items:center; gap:14px; }
  #progress { flex:1; -webkit-appearance:none; height:5px; background:var(--border); border-radius:3px; cursor:pointer; }
  #progress::-webkit-slider-thumb { -webkit-appearance:none; width:15px; height:15px; background:var(--accent); border-radius:50%; }
  #pos { font-size:12px; color:var(--muted); min-width:44px; text-align:center; font-variant-numeric:tabular-nums; }
  #fontUp,#fontDown { padding:6px 12px; }

  /* ---- 弹层 ---- */
  #panel { position:fixed; inset:0; background:rgba(10,8,4,.55); display:none; align-items:center; justify-content:center; z-index:99; }
  #panel.show { display:flex; }
  #panelBox, #importBox { background:var(--card); border:1px solid var(--border); border-radius:6px; box-shadow:var(--shadow); }
  #panelBox { width:540px; max-width:92vw; padding:28px; }
  #panelBox h3 { margin-bottom:18px; color:var(--accent); letter-spacing:2px; }
  #panelBox label { display:block; font-size:13px; color:var(--muted); margin:14px 0 6px; letter-spacing:1px; }
  #panelBox textarea, #panelBox input, #panelBox select {
    width:100%; background:var(--content-bg); color:var(--content-tx); border:1px solid var(--border);
    border-radius:4px; padding:10px; font-size:14px; font-family:inherit;
  }
  #panelBox textarea { height:90px; resize:vertical; }
  #panelBtns { display:flex; gap:10px; justify-content:flex-end; margin-top:20px; }
  #genStatus { color:var(--h3); font-size:13px; display:none; }
  .tag { display:inline-block; background:var(--btn); border:1px solid var(--border); border-radius:3px; padding:4px 12px; font-size:12px; margin:0 6px 6px 0; cursor:pointer; letter-spacing:1px; }
  .tag:hover, .tag.on { background:var(--accent); border-color:var(--accent); color:#f8f4e9; }'''

# 1) 整体替换 <style>…</style>
src = re.sub(r'<style>.*?</style>', '<style>\n' + NEW_CSS.replace('\\', '\\\\') + '\n</style>', src, count=1, flags=re.S)

# 2) 硬编码亮橙 → 主题变量
src = src.replace('color:#ffb86c', 'color:var(--accent)')
# 3) 导入面板样式收敛（去掉内联旧风格冲突）
src = src.replace(
  '<div id="importBox" style="width:560px;max-width:92vw;max-height:80vh;display:flex;flex-direction:column;background:var(--card);border:1px solid var(--border);border-radius:12px;padding:24px">',
  '<div id="importBox" style="width:600px;max-width:92vw;max-height:80vh;display:flex;flex-direction:column;padding:28px">')
src = src.replace('<h3 style="margin-bottom:16px;color:var(--accent)">🌐 网络书库 · 古登堡公版精选</h3>',
                  '<h3 style="margin-bottom:18px;color:var(--accent);letter-spacing:2px">🌐 网络书库 · 古登堡公版精选</h3>')

# 4) 书架封面：竖排书名（取前4字），替代 emoji 轮换
old_cover = "const coverChars = ['📖','📕','📗','📘','📙','📓'];"
new_cover = "const vtitle = (b.title||b.file||'书').replace(/\\.novel\\.json$/,'').slice(0,4);"
assert old_cover in src
src = src.replace(old_cover, new_cover)
old_bk = 'return `<div class="book" onclick="openBook(${i})" id="bk${i}"><div class="cover">${coverChars[i%6]}</div>'
new_bk = 'return `<div class="book" onclick="openBook(${i})" id="bk${i}"><div class="cover">${vtitle}</div>'
assert old_bk in src
src = src.replace(old_bk, new_bk)

# 5) 章节标题 "第X章" 渲染统一衬线已由 CSS 负责；空态文案微调
src = src.replace('从左侧书架选一本，或点右上角「✨ 点播一本」让 AI 现写一本给你',
                  '选一册开卷，或点右上角「点播一本」，由 AI 为你现著一部')

io.open(FP, 'w', encoding='utf-8').write(src)
print('OK, size:', os.path.getsize(FP))
