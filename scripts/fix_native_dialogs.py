# -*- coding: utf-8 -*-
"""P2：原生弹窗替换为项目现有 _dlgAlert/_dlgConfirm/_dlgPrompt（zf-dialog-shim.js 公共层）"""
import sys, io, os
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

ROOT = r'E:\朱峰智能体无限\朱峰智能体无限_6.3.0\public\js'

# (文件, 旧串, 新串) —— 旧串须在文件内唯一
PATCHES = [
    # --- zf-app-home.js: 删除设备 confirm ---
    ('zf-app-home.js',
     "    box.querySelector('#ihomeDel').onclick = function () {\n      if (!confirm('确定删除「' + d.name + '」？')) return;\n      apiPost({ id: d.id, deleted: true }).then(function (res) {\n        if (res.ok) { selId = null; load(); }\n      });\n    };",
     "    box.querySelector('#ihomeDel').onclick = function () {\n      _dlgConfirm('确定删除「' + d.name + '」？').then(function (ok) {\n        if (!ok) return;\n        apiPost({ id: d.id, deleted: true }).then(function (res) {\n          if (res.ok) { selId = null; load(); }\n        });\n      });\n    };"),
    # --- zf-app-notes.js: 删除笔记 confirm ---
    ('zf-app-notes.js',
     "      it.querySelector('.zfn-del').addEventListener('click', function () {\n        if (!confirm('删除「' + (n.title || '未命名') + '」？')) return;\n        apiSave({ id: n.id, deleted: true }).then(function () {\n          notes = notes.filter(function (x) { return x.id !== n.id; });\n          if (curId === n.id) curId = notes.length ? notes[0].id : null;\n          renderAll();\n        });\n      });",
     "      it.querySelector('.zfn-del').addEventListener('click', function () {\n        _dlgConfirm('删除「' + (n.title || '未命名') + '」？').then(function (ok) {\n          if (!ok) return;\n          apiSave({ id: n.id, deleted: true }).then(function () {\n            notes = notes.filter(function (x) { return x.id !== n.id; });\n            if (curId === n.id) curId = notes.length ? notes[0].id : null;\n            renderAll();\n          });\n        });\n      });"),
    # --- zf-app-game.js: 保存失败 alert ---
    ('zf-app-game.js',
     "      if (!r.ok) { alert('保存失败：' + r.err); return; }",
     "      if (!r.ok) { _dlgAlert('保存失败：' + r.err); return; }"),
    # --- zf-app-hardware.js: 打开失败 alert ---
    ('zf-app-hardware.js',
     "        if (!r || !r.ok) alert('打开失败：' + ((r && r.err) || '未知错误'));",
     "        if (!r || !r.ok) _dlgAlert('打开失败：' + ((r && r.err) || '未知错误'));"),
    # --- zf-applock.js: 锁定提示 alert ---
    ('zf-applock.js',
     "          alert('该应用因多次密码错误被锁定，请 ' + Math.ceil(res.wait / 60) + ' 分钟后再试');",
     "          _dlgAlert('该应用因多次密码错误被锁定，请 ' + Math.ceil(res.wait / 60) + ' 分钟后再试');"),
    # --- zf-app-web.js: 书签两连 prompt → Promise 链 ---
    ('zf-app-web.js',
     "    function addPrompt() {\n      var url = prompt('书签 URL：');\n      if (!url) return;\n      var name = prompt('书签名称：', url.replace(/^https?:\\/\\//, '').split('/')[0]);\n      if (!name) return;\n      fetch('/api/webmarks', {\n        method: 'POST',\n        headers: { 'Content-Type': 'application/json' },\n        body: JSON.stringify({ action: 'add', name: name, url: url })\n      }).then(function (r) { return r.json(); }).then(function (d) {\n        if (d.ok) { state.marks = d.list || []; renderMarks(); }\n      });\n    }",
     "    function addPrompt() {\n      _dlgPrompt('书签 URL：', '').then(function (url) {\n        if (!url) return;\n        _dlgPrompt('书签名称：', url.replace(/^https?:\\/\\//, '').split('/')[0]).then(function (name) {\n          if (!name) return;\n          fetch('/api/webmarks', {\n            method: 'POST',\n            headers: { 'Content-Type': 'application/json' },\n            body: JSON.stringify({ action: 'add', name: name, url: url })\n          }).then(function (r) { return r.json(); }).then(function (d) {\n            if (d.ok) { state.marks = d.list || []; renderMarks(); }\n          });\n        });\n      });\n    }"),
    # --- zf-app-engineering.js: 改名 prompt ---
    ('zf-app-engineering.js',
     "          row.querySelector('[data-act=\"rename\"]').onclick = function () {\n            var nn = prompt('新名称：', p.name);\n            if (!nn || nn === p.name) return;\n            fetch('/api/engineering/project/rename', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: p.id, name: nn }) })\n              .then(function (r) { return r.json(); })\n              .then(function (j2) {\n                if (j2 && j2.ok) { if (cur && cur.id === p.id) engSetCurProject({ id: p.id, name: nn }); loadList(); window.showToast && showToast('已改名', 'ok'); }\n                else window.showToast && showToast('改名失败' + (j2 && j2.err ? '：' + j2.err : ''), 'err');\n              });\n          };",
     "          row.querySelector('[data-act=\"rename\"]').onclick = function () {\n            _dlgPrompt('新名称：', p.name).then(function (nn) {\n              if (!nn || nn === p.name) return;\n              fetch('/api/engineering/project/rename', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: p.id, name: nn }) })\n                .then(function (r) { return r.json(); })\n                .then(function (j2) {\n                  if (j2 && j2.ok) { if (cur && cur.id === p.id) engSetCurProject({ id: p.id, name: nn }); loadList(); window.showToast && showToast('已改名', 'ok'); }\n                  else window.showToast && showToast('改名失败' + (j2 && j2.err ? '：' + j2.err : ''), 'err');\n                });\n            });\n          };"),
    # --- zf-app-engineering.js: 删除工程 confirm ---
    ('zf-app-engineering.js',
     "          row.querySelector('[data-act=\"del\"]').onclick = function () {\n            if (!confirm('删除工程「' + p.name + '」？（只删工程记录，不删节点）')) return;\n            fetch('/api/engineering/project/delete', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: p.id }) })\n              .then(function (r) { return r.json(); })\n              .then(function (j2) {\n                if (j2 && j2.ok) { if (cur && cur.id === p.id) engSetCurProject(null); loadList(); window.showToast && showToast('已删除工程', 'ok'); }\n                else window.showToast && showToast('删除失败' + (j2 && j2.err ? '：' + j2.err : ''), 'err');\n              });\n          };",
     "          row.querySelector('[data-act=\"del\"]').onclick = function () {\n            _dlgConfirm('删除工程「' + p.name + '」？（只删工程记录，不删节点）').then(function (ok) {\n              if (!ok) return;\n              fetch('/api/engineering/project/delete', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: p.id }) })\n                .then(function (r) { return r.json(); })\n                .then(function (j2) {\n                  if (j2 && j2.ok) { if (cur && cur.id === p.id) engSetCurProject(null); loadList(); window.showToast && showToast('已删除工程', 'ok'); }\n                  else window.showToast && showToast('删除失败' + (j2 && j2.err ? '：' + j2.err : ''), 'err');\n                });\n            });\n          };"),
    # --- zf-app-engineering.js: 分配工程 prompt 选择器 ---
    ('zf-app-engineering.js',
     "      var names = ps.map(function (p) { return p.name; }).concat(['— 取消分配 —']);\n      var pick = prompt('分配到哪个工程？输入序号：\\n' + names.map(function (nm, i) { return (i + 1) + '. ' + nm; }).join('\\n'));\n      var idx = parseInt(pick, 10) - 1;\n      if (isNaN(idx) || idx < 0 || idx >= names.length) return;\n      var board = (idx === names.length - 1) ? '' : names[idx];\n      api('node/upsert', { id: n.id, boardId: board }, function (j2) {\n        if (j2 && j2.ok) { n.boardId = board; window.showToast && showToast(board ? ('已分配到 ' + board) : '已取消分配', 'ok'); refresh(); }\n        else window.showToast && showToast('分配失败', 'err');\n      });",
     "      var names = ps.map(function (p) { return p.name; }).concat(['— 取消分配 —']);\n      _dlgPrompt('分配到哪个工程？输入序号：\\n' + names.map(function (nm, i) { return (i + 1) + '. ' + nm; }).join('\\n'), '').then(function (pick) {\n        var idx = parseInt(pick, 10) - 1;\n        if (isNaN(idx) || idx < 0 || idx >= names.length) return;\n        var board = (idx === names.length - 1) ? '' : names[idx];\n        api('node/upsert', { id: n.id, boardId: board }, function (j2) {\n          if (j2 && j2.ok) { n.boardId = board; window.showToast && showToast(board ? ('已分配到 ' + board) : '已取消分配', 'ok'); refresh(); }\n          else window.showToast && showToast('分配失败', 'err');\n        });\n      });"),
    # --- app-minimap-organize.js: 改名 prompt ---
    ('app-minimap-organize.js',
     "                var nn = prompt('自定义标题（留空恢复原题）', b.extTitle || b.title || '');\n                if (nn === null) return;\n                if (nn) { _orgTitles[_vid] = nn; b.extTitle = nn; _extPost({ id: _vid, title_ext: nn, src: 'org' }); }\n                else { delete _orgTitles[_vid]; delete b.extTitle; _extPost({ id: _vid, title_ext: '', src: 'org' }); }\n                try { var P1 = window.MinimapOrganize && window.MinimapOrganize.P1; if (P1 && P1.index && P1.index[_vid]) P1.index[_vid].title = nn || b.title; } catch (e) {}\n                render();",
     "                _dlgPrompt('自定义标题（留空恢复原题）', b.extTitle || b.title || '').then(function (nn) {\n                  if (nn === null) return;\n                  if (nn) { _orgTitles[_vid] = nn; b.extTitle = nn; _extPost({ id: _vid, title_ext: nn, src: 'org' }); }\n                  else { delete _orgTitles[_vid]; delete b.extTitle; _extPost({ id: _vid, title_ext: '', src: 'org' }); }\n                  try { var P1 = window.MinimapOrganize && window.MinimapOrganize.P1; if (P1 && P1.index && P1.index[_vid]) P1.index[_vid].title = nn || b.title; } catch (e) {}\n                  render();\n                });"),
    # --- chatbox-wb-open.js: alert ---
    ('chatbox-wb-open.js',
     "        else alert(msg);",
     "        else _dlgAlert(msg);"),
    # --- panel-plugins.js: alert ---
    ('panel-plugins.js',
     "                    if (e2) { alert('操作失败：' + e2.message); }",
     "                    if (e2) { _dlgAlert('操作失败：' + e2.message); }"),
    # --- sched-tasks-panel.js: 2 处 alert ---
    ('sched-tasks-panel.js',
     "            if (!d2 || !d2.ok) { alert('操作失败：' + ((d2 && d2.error) || '未知错误')); return; }",
     "            if (!d2 || !d2.ok) { _dlgAlert('操作失败：' + ((d2 && d2.error) || '未知错误')); return; }"),
    ('sched-tasks-panel.js',
     "        }).catch(function () { btn.disabled = false; alert('网络错误'); });",
     "        }).catch(function () { btn.disabled = false; _dlgAlert('网络错误'); });"),
    # --- focus-collab.js: toast 兜底 alert → _dlgAlert ---
    ('focus-collab.js',
     "  function toast (m) { try { if (typeof window.toast === 'function') window.toast(m); else alert(m); } catch (e) {} }",
     "  function toast (m) { try { if (typeof window.toast === 'function') window.toast(m); else _dlgAlert(m); } catch (e) {} }"),
]

fail = []
for fn, old, new in PATCHES:
    fp = os.path.join(ROOT, fn)
    with open(fp, 'r', encoding='utf-8') as f:
        src = f.read()
    if old not in src:
        fail.append((fn, 'NOT FOUND', old[:60]))
        continue
    if src.count(old) > 1:
        fail.append((fn, 'AMBIGUOUS x%d' % src.count(old), old[:60]))
        continue
    with open(fp, 'w', encoding='utf-8', newline='') as f:
        f.write(src.replace(old, new))
    print(f'OK  {fn}')

print()
if fail:
    print('FAILED:')
    for fn, why, head in fail:
        print(f'  {fn}: {why} | {head}')
else:
    print('ALL PASS')
