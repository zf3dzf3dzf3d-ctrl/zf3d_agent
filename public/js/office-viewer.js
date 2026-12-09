// -*- coding: utf-8 -*-
// 【办公文档预览工具】独立前端模块 tools/office-viewer/office-viewer.js
// PPTX 内置预览弹窗（高保真渲染 → 大纲降级）。不依赖主程序 app-filetree，
// 仅要求页面已有 window.Toast（可选）。
// 用法：OfficeViewer.open(path, name, esq)  esq 为 HTML 转义函数（可传 null，用内置）。
// 后续 Word/Excel 等预览也放本模块，统一由 window.OfficeViewer 提供。
// 【alpha 2026-12-05 文档处理攻坚】新增：DOCX 文档视图 / XLSX 网格视图（公式重算值显示）
//   + PDF 导出按钮 + open() 统一分发 docx/xlsx/pptx。

(function () {
    'use strict';

    function _esq(s) {
        return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;')
            .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    // ===== 通用弹窗骨架（docx/xlsx 复用；pptx 保留原 ftPptxMask 逻辑不动）=====
    function _officeMask(id, titleHtml) {
        var old = document.getElementById(id);
        if (old) old.remove();
        var mask = document.createElement('div');
        mask.id = id;
        mask.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.6);z-index:100000;display:flex;align-items:center;justify-content:center;';
        mask.onclick = function (e) { if (e.target === mask) mask.remove(); };
        var box = document.createElement('div');
        box.style.cssText = 'background:#1e1e1e;color:#d4d4d4;border-radius:10px;width:min(1120px,96vw);height:min(820px,92vh);display:flex;flex-direction:column;box-shadow:0 8px 40px rgba(0,0,0,.5);overflow:hidden;';
        var head = document.createElement('div');
        head.style.cssText = 'padding:8px 14px;display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid #333;background:#252526;';
/* 【innerHTML豁免】titleHtml 静态按钮模板，无用户数据插值 */
        head.innerHTML = titleHtml +
            '<span><button class="ovSysOpen" style="margin-right:8px;padding:3px 10px;background:#0e639c;color:#fff;border:none;border-radius:4px;cursor:pointer;font-size:12px;">用系统程序打开</button>' +
            '<button class="ovClose" style="padding:3px 10px;background:#333;color:#ccc;border:none;border-radius:4px;cursor:pointer;font-size:12px;">\u2715 关闭</button></span>';
        var stage = document.createElement('div');
        stage.className = 'ovStage';
        stage.style.cssText = 'flex:1;overflow:auto;padding:16px;background:#111;';
        box.appendChild(head); box.appendChild(stage);
        mask.appendChild(box);
        document.body.appendChild(mask);
        head.querySelector('.ovClose').onclick = function () { mask.remove(); };
        return mask;
    }

    // ===== DOCX 文档视图（段落+表格轻量渲染，白纸样式）=====
    function openDocxPreview(path, name, esqFn) {
        var esq = esqFn || _esq;
        var mask = _officeMask('ftDocxMask',
            '<span style="font-size:14px;font-weight:bold;">\uD83D\uDCD6 ' + esq(name) +
            '<span id="docxInfo" style="font-weight:normal;color:#999;margin-left:10px;font-size:12px;"></span></span>');
        mask.querySelector('.ovSysOpen').onclick = function () {
            fetch('/api/fs/open?path=' + encodeURIComponent(path));
        };
        var stage = mask.querySelector('.ovStage');
/* 【innerHTML豁免】纯静态占位字符串 */
        stage.innerHTML = '<div style="text-align:center;color:#888;padding:40px;font-size:14px;">\u23F3 正在解析文档…</div>';
        fetch('/api/fs/docx?path=' + encodeURIComponent(path))
            .then(function (r) { return r.json().catch(function () { return { ok: false, error: 'HTTP ' + r.status }; }); })
            .then(function (d) {
                if (!d || d.ok !== true) throw new Error(d && d.error || '解析失败');
                var info = document.getElementById('docxInfo');
                if (info) info.textContent = '（' + d.blocks.length + ' 个内容块）';
                var html = '<div style="background:#fff;color:#222;border-radius:8px;max-width:860px;margin:0 auto;min-height:70%;padding:44px 56px;box-shadow:0 6px 24px rgba(0,0,0,.45);font-family:Microsoft YaHei,system-ui,sans-serif;line-height:1.75;">';
                var tblCount = 0;
                d.blocks.forEach(function (b) {
                    if (b.type === 'p') {
                        html += '<p style="margin:8px 0;font-size:15px;">' + esq(b.text) + '</p>';
                    } else if (b.type === 'h') {
                        html += '<h3 style="margin:18px 0 10px;font-size:19px;color:#111;border-bottom:1px solid #eee;padding-bottom:4px;">' + esq(b.text) + '</h3>';
                    } else if (b.type === 'table' && b.rows && b.rows.length) {
                        tblCount++;
                        html += '<table style="border-collapse:collapse;margin:12px 0;width:100%;font-size:13.5px;">';
                        b.rows.forEach(function (row, ri) {
                            html += '<tr>';
                            row.forEach(function (cell) {
                                var st = 'border:1px solid #bbb;padding:6px 10px;';
                                if (ri === 0) st += 'background:#f0f3f7;font-weight:bold;';
                                html += '<td style="' + st + '">' + esq(cell == null ? '' : cell) + '</td>';
                            });
                            html += '</tr>';
                        });
                        html += '</table>';
                    }
                });
                html += '</div>';
/* 【innerHTML豁免】html 由 esq() 逐格消毒构建（DOCX 段落+表格） */
                stage.innerHTML = html;
            })
            .catch(function (err) {
/* 【innerHTML豁免】静态模板+esq(err.message)消毒 */
                stage.innerHTML = '<div style="color:#e06c75;padding:30px;text-align:center;">DOCX 预览失败: ' + esq(err.message) + '</div>';
                if (window.Toast && window.Toast.show) window.Toast.show('DOCX 预览失败: ' + err.message, 'error');
            });
    }

    // ===== XLSX 网格视图（含公式重算值显示）=====
    function openXlsxPreview(path, name, esqFn) {
        var esq = esqFn || _esq;
        var mask = _officeMask('ftXlsxMask',
            '<span style="font-size:14px;font-weight:bold;">\uD83D\uDCCA ' + esq(name) +
            '<span id="xlsxInfo" style="font-weight:normal;color:#999;margin-left:10px;font-size:12px;"></span></span>');
        mask.querySelector('.ovSysOpen').onclick = function () {
            fetch('/api/fs/open?path=' + encodeURIComponent(path));
        };
        var stage = mask.querySelector('.ovStage');
/* 【innerHTML豁免】纯静态占位字符串 */
        stage.innerHTML = '<div style="text-align:center;color:#888;padding:40px;font-size:14px;">\u23F3 正在解析工作簿…</div>';
        fetch('/api/fs/xlsx?path=' + encodeURIComponent(path))
            .then(function (r) { return r.json().catch(function () { return { ok: false, error: 'HTTP ' + r.status }; }); })
            .then(function (d) {
                if (!d || d.ok !== true) throw new Error(d && d.error || '解析失败');
                var sheet = (d.sheets && d.sheets[0]) || null;
                if (!sheet) throw new Error('无工作表');
                var info = document.getElementById('xlsxInfo');
                if (info) info.textContent = '（' + (sheet.name || 'sheet') + ' · ' + sheet.rows.length + ' 行 · 公式重算 ' + Object.keys(sheet.recalculated || {}).length + ' 个）';
                // 公式单元格：显示重算值 + 原式悬浮提示
                var recaled = sheet.recalculated || {};
                // 【v6.2.1 演进·④图表渲染】后端提取的 charts 数组 → 纯 CSS 条形图（零依赖）
                var chartsHtml = '';
                (d.charts || []).forEach(function (ch) {
                    var colors = ['#4fc3f7', '#aed581', '#ffcc80', '#ce93d8', '#90a4ae'];
                    ch.series.slice(0, 5).forEach(function (ser, si) {
                        var pts = [];
                        var n = Math.max(ser.cats.length, ser.vals.length);
                        for (var k = 0; k < n; k++) pts.push([ser.cats[k] || ('#' + (k + 1)), parseFloat(ser.vals[k])]);
                        var nums = pts.map(function (p) { return p[1]; }).filter(function (v) { return !isNaN(v); });
                        var mx = Math.max.apply(null, nums.concat([0]));
                        if (!nums.length || mx <= 0) return;
                        var rowsHtml = pts.map(function (p, k) {
                            var v = p[1];
                            var w = (isNaN(v) || v < 0) ? 0 : Math.round(v / mx * 100);
                            return '<div style="display:flex;align-items:center;margin:2px 0;">' +
                                '<span style="width:90px;color:#9aa0a6;font-size:11px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;text-align:right;padding-right:6px;">' + esq(p[0]) + '</span>' +
                                '<div style="flex:1;background:#222;border-radius:3px;height:16px;"><div style="width:' + w + '%;height:100%;background:' + colors[si % colors.length] + ';border-radius:3px;"></div></div>' +
                                '<span style="width:70px;color:#ddd;font-size:11px;padding-left:6px;">' + (isNaN(v) ? esq(p[1]) : v) + '</span></div>';
                        }).join('');
                        chartsHtml += '<div style="background:#1a1a1a;border:1px solid #333;border-radius:8px;padding:10px 14px;margin-bottom:10px;">' +
                            '<div style="color:#e8eaed;font-size:13px;margin-bottom:6px;">📊 ' + esq(ch.title || ser.name || ('图表 ' + (si + 1))) + ' <span style="color:#5f6368;font-size:11px;">(' + ch.type + ' · ' + esq(ser.name || '') + ')</span></div>' +
                            rowsHtml + '</div>';
                    });
                });
                var html = (chartsHtml ? '<div style="margin-bottom:12px;">' + chartsHtml + '</div>' : '') +
                    '<div style="overflow:auto;max-height:100%;background:#161616;border-radius:8px;padding:1px;">';
                html += '<table style="border-collapse:collapse;font-size:13px;min-width:100%;">';
                sheet.rows.forEach(function (row) {
                    html += '<tr>';
                    html += '<td style="position:sticky;left:0;background:#252526;color:#888;border:1px solid #333;padding:4px 8px;text-align:center;font-size:11px;min-width:36px;">' + row.no + '</td>';
                    (row.cells || []).forEach(function (pair) {
                        var ref = pair[0], val = pair[1];
                        var isFormula = Object.prototype.hasOwnProperty.call(recaled, ref) && recaled[ref] !== null;
                        var st = 'border:1px solid #333;padding:5px 10px;background:#1e1e1e;white-space:nowrap;max-width:340px;overflow:hidden;text-overflow:ellipsis;';
                        if (isFormula) { st += 'color:#98c379;'; val = recaled[ref]; }
                        var title = isFormula ? ' title="' + esq(ref + ' = ' + (recaled[ref] !== null ? recaled[ref] : '?')) + '"' : '';
                        html += '<td' + title + ' style="' + st + '">' + (val === '' ? '&nbsp;' : esq(val)) + '</td>';
                    });
                    html += '</tr>';
                });
                html += '</table></div>';
/* 【innerHTML豁免】html 由 esq() 逐格消毒构建（工作簿表格） */
                stage.innerHTML = html;
                if (Object.keys(recaled).length) {
                    if (window.Toast && window.Toast.show) window.Toast.show('已重算 ' + Object.keys(recaled).length + ' 个公式（绿色值，悬浮看原式）', 'info');
                }
            })
            .catch(function (err) {
/* 【innerHTML豁免】静态模板+esq(err.message)消毒 */
                stage.innerHTML = '<div style="color:#e06c75;padding:30px;text-align:center;">XLSX 预览失败: ' + esq(err.message) + '</div>';
                if (window.Toast && window.Toast.show) window.Toast.show('XLSX 预览失败: ' + err.message, 'error');
            });
    }

    // ===== PDF 导出（office_pdf 通道：返回可打印 HTML，新窗打开后 Ctrl+P）=====
    function exportPdf(path, name) {
        fetch('/api/fs/office_pdf?path=' + encodeURIComponent(path))
            .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.text(); })
            .then(function (html) {
                var w = window.open('', '_blank');
                if (!w) { if (window.Toast && window.Toast.show) window.Toast.show('弹窗被拦截，请允许弹窗后重试', 'error'); return; }
                w.document.write(html);
                w.document.close();
            })
            .catch(function (err) {
                if (window.Toast && window.Toast.show) window.Toast.show('PDF 导出失败: ' + err.message, 'error');
            });
    }

    // ===== 惰性加载 pptx-preview.js（1.3MB 大库不进 index.html，点击时按需加载一次）=====
    function ensurePptxPreviewLib(cb) {
        if (window.pptxPreview && window.pptxPreview.init) { cb(true); return; }
        var pend = document.getElementById('pptxPreviewLibScript');
        if (pend) { // 已在加载：轮询等待（5s 超时降级）
            var t = setInterval(function () {
                if (window.pptxPreview && window.pptxPreview.init) { clearInterval(t); cb(true); }
            }, 100);
            setTimeout(function () { clearInterval(t); cb(!!(window.pptxPreview && window.pptxPreview.init)); }, 5000);
            return;
        }
        var s = document.createElement('script');
        s.id = 'pptxPreviewLibScript';
        s.src = 'js/pptx-preview.js';
        s.onload = function () { cb(true); };
        s.onerror = function () { cb(false); };
        document.head.appendChild(s);
    }

    // ===== PPTX 高保真预览入口 =====
    function openPptxPreview(path, name, esqFn) {
        var esq = esqFn || _esq;
        // 遮罩 + 弹窗骨架
        var old = document.getElementById('ftPptxMask');
        if (old) old.remove();
        var mask = document.createElement('div');
        mask.id = 'ftPptxMask';
        mask.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.6);z-index:100000;display:flex;align-items:center;justify-content:center;';
        mask.onclick = function (e) { if (e.target === mask) mask.remove(); };
        var box = document.createElement('div');
        box.style.cssText = 'background:#1e1e1e;color:#d4d4d4;border-radius:10px;width:min(1120px,96vw);height:min(820px,92vh);display:flex;flex-direction:column;box-shadow:0 8px 40px rgba(0,0,0,.5);overflow:hidden;';
        var head = document.createElement('div');
        head.style.cssText = 'padding:8px 14px;display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid #333;background:#252526;';
/* 【innerHTML豁免】静态模板+esq(文件名)消毒，无用户输入面 */
        head.innerHTML = '<span style="font-size:14px;font-weight:bold;">\uD83D\uDDCF ' + esq(name) + '<span id="pptxPageInfo" style="font-weight:normal;color:#999;margin-left:10px;font-size:12px;"></span></span>' +
            '<span><button id="pptxSysOpen" style="margin-right:8px;padding:3px 10px;background:#0e639c;color:#fff;border:none;border-radius:4px;cursor:pointer;font-size:12px;">用系统程序打开</button>' +
            '<button id="pptxClose" style="padding:3px 10px;background:#333;color:#ccc;border:none;border-radius:4px;cursor:pointer;font-size:12px;">\u2715 关闭</button></span>';
        // 幻灯片区
        var stage = document.createElement('div');
        stage.style.cssText = 'flex:1;overflow:auto;padding:16px;background:#111;';
        box.appendChild(head); box.appendChild(stage);
        mask.appendChild(box);
        document.body.appendChild(mask);
        document.getElementById('pptxClose').onclick = function () { mask.remove(); };
        document.getElementById('pptxSysOpen').onclick = function () {
            fetch('/api/fs/open?path=' + encodeURIComponent(path));
        };
        var loading = document.createElement('div');
        loading.style.cssText = 'text-align:center;color:#888;padding:40px;font-size:14px;';
        loading.textContent = '\u23F3 正在加载幻灯片…';
        stage.appendChild(loading);

        function destroy() {
            try { if (mask.__previewer && mask.__previewer.destroy) mask.__previewer.destroy(); } catch (e) {}
            mask.__previewer = null;
        }
        var mo = new MutationObserver(function () {
            if (!document.getElementById('ftPptxMask')) { destroy(); mo.disconnect(); }
        });
        mo.observe(document.body, { childList: true });

        // 方案一：pptx-preview 高保真渲染（懒加载大库 → 失败降级大纲预览）
        ensurePptxPreviewLib(function (libOk) {
            if (!libOk || !document.getElementById('ftPptxMask')) {
                openPptxOutlinePreview(path, name, esq);
                return;
            }
            fetch('/api/fs/file?path=' + encodeURIComponent(path))
                .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.arrayBuffer(); })
                .then(function (buf) {
                    if (!document.getElementById('ftPptxMask')) return;
                    loading.remove();
                    var previewer = window.pptxPreview.init(stage, {
                        width: Math.min(960, stage.clientWidth - 40 || 960),
                        height: 540,
                        mode: 'list'
                    });
                    mask.__previewer = previewer;
                    return Promise.resolve(previewer.preview(buf)).then(function () {
                        var info = document.getElementById('pptxPageInfo');
                        if (info) info.textContent = '共 ' + previewer.slideCount + ' 页';
                    });
                })
                .catch(function (err1) {
                    console.warn('[PptxPreview] 高保真渲染失败，降级大纲预览:', err1);
                    destroy();
                    openPptxOutlinePreview(path, name, esq);
                });
        });
    }

    // ===== PPTX 大纲降级预览 =====
    function openPptxOutlinePreview(path, name, esqFn) {
        var esq = esqFn || _esq;
        fetch('/api/fs/pptx?path=' + encodeURIComponent(path))
            .then(function (r) { return r.json().catch(function () { return { ok: false, error: 'HTTP ' + r.status }; }); })
            .then(function (d) {
                if (!d || d.ok !== true) {
                    // 降级：尝试系统程序打开
                    if (window.Toast && window.Toast.show) window.Toast.show('内置预览失败，尝试系统程序打开…', 'info');
                    fetch('/api/fs/open?path=' + encodeURIComponent(path));
                    return;
                }
                var mask = document.getElementById('ftPptxMask');
                if (!mask) return; // 上层弹窗已被关闭
                var box = mask.querySelector('div');
                box.style.width = 'min(1060px,94vw)'; box.style.height = 'min(800px,90vh)';
                // 重置头部标题
                var head = box.firstChild;
/* 【innerHTML豁免】静态模板+esq(文件名)消毒+数字页数，无用户输入面 */
                head.innerHTML = '<span style="font-size:14px;font-weight:bold;">\uD83D\uDDCF ' + esq(name) + '（' + d.count + ' 页 · 简版预览）</span>' +
                    '<span><button id="pptxSysOpen2" style="margin-right:8px;padding:3px 10px;background:#0e639c;color:#fff;border:none;border-radius:4px;cursor:pointer;font-size:12px;">用系统程序打开</button>' +
                    '<button id="pptxClose2" style="padding:3px 10px;background:#333;color:#ccc;border:none;border-radius:4px;cursor:pointer;font-size:12px;">\u2715 关闭</button></span>';
                // 重置舞台：左列表 + 右视图
                var stage = box.lastChild;
/* 【innerHTML豁免】清空占位，静态空串 */
                stage.innerHTML = '';
                stage.style.display = 'flex'; stage.style.padding = '0'; stage.style.overflow = 'hidden';
                var nav = document.createElement('div');
                nav.style.cssText = 'width:230px;overflow:auto;background:#181818;border-right:1px solid #2a2a2a;padding:6px;';
                var view = document.createElement('div');
                view.style.cssText = 'flex:1;overflow:auto;display:flex;align-items:flex-start;justify-content:center;padding:20px;';
                stage.appendChild(nav); stage.appendChild(view);

                function showSlide(i) {
                    var sl = d.slides[i];
                    if (!sl) return;
                    var items = '';
                    sl.lines.forEach(function (line) {
                        var isTitle = items === '';
                        items += '<div style="' + (isTitle
                            ? 'font-size:22px;font-weight:bold;color:#fff;margin-bottom:14px;'
                            : 'font-size:15px;color:#ccc;margin:6px 0 6px 18px;') + '">' + esq(line) + '</div>';
                    });
                    if (!sl.lines.length) items = '<div style="color:#666;">（空白页）</div>';
                    var imgHtml = sl.hasImage
                        ? '<div style="margin-top:14px;text-align:center;"><img src="/api/fs/pptx?path=' + encodeURIComponent(path) + '&slide=' + sl.no + '" style="max-width:100%;max-height:340px;border-radius:6px;box-shadow:0 4px 16px rgba(0,0,0,.4);" onerror="this.style.display=\'none\'" /></div>'
                        : '';
/* 【innerHTML豁免】items 源自 esq(line) 消毒；imgHtml 用 encodeURIComponent(path)+数字 slide，无原始插值 */
                    view.innerHTML = '<div style="background:#fff;color:#222;border-radius:8px;width:100%;max-width:860px;min-height:60%;padding:34px 40px;box-shadow:0 6px 24px rgba(0,0,0,.45);">' +
                        items + imgHtml + '</div>';
                    nav.querySelectorAll('.pptx-nav-item').forEach(function (el, j) {
                        el.style.background = j === i ? '#0e639c' : 'transparent';
                        el.style.color = j === i ? '#fff' : '#bbb';
                    });
                }
                d.slides.forEach(function (sl, i) {
                    var it = document.createElement('div');
                    it.className = 'pptx-nav-item';
                    it.style.cssText = 'padding:8px 10px;cursor:pointer;font-size:12px;border-bottom:1px solid #2a2a2a;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;';
                    it.textContent = (i + 1) + '. ' + ((sl.lines && sl.lines[0]) || '第 ' + sl.no + ' 页');
                    it.title = it.textContent;
                    it.onclick = function () { showSlide(i); };
                    nav.appendChild(it);
                });
                document.getElementById('pptxClose2').onclick = function () { mask.remove(); };
                document.getElementById('pptxSysOpen2').onclick = function () {
                    fetch('/api/fs/open?path=' + encodeURIComponent(path));
                };
                if (d.slides.length) showSlide(0);
            })
            .catch(function (err) {
                if (window.Toast && window.Toast.show) window.Toast.show('PPTX 预览失败: ' + err.message, 'error');
            });
    }

    // 对外 API：docx / xlsx / pptx 统一分发 + PDF 导出
    window.OfficeViewer = {
        open: function (path, name, esq) {
            var ext = String(name || path).toLowerCase().split('.').pop();
            if (ext === 'pptx') { openPptxPreview(path, name, esq); return true; }
            if (ext === 'docx') { openDocxPreview(path, name, esq); return true; }
            if (ext === 'xlsx' || ext === 'xls') { openXlsxPreview(path, name, esq); return true; }
            return false; // 不支持的类型
        },
        openPptx: openPptxPreview,
        openPptxOutline: openPptxOutlinePreview,
        openDocx: openDocxPreview,
        openXlsx: openXlsxPreview,
        exportPdf: exportPdf
    };
})();
