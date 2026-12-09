/* 计划任务面板（设置 → 计划任务）：查询/启停本软件自建的 Windows 计划任务。
 * 2026-12-01 bravo。后端：server/routes/domain_schtasks.py（白名单 3 任务）。
 * 这些任务是正常现象（RSS抓取/卫生巡检/RSI体检），帮助文档有专章说明。 */
(function () {
    function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
        });
    }
    function fetchJson(url, opts) {
        return fetch(url, opts).then(function (r) { return r.json(); });
    }
    function load() {
        return fetchJson('/api/schtasks/list').catch(function () { return { ok: false, error: '网络错误' }; });
    }
    function render() {
        var box = document.getElementById('schedTaskList');
        if (!box) return;
        box.innerHTML = '<div class="settings-fs-12" style="color:var(--text2)">加载中…</div>';
        load().then(function (d) {
            if (!d || !d.ok) {
                var errmsg = (d && d.error) || '未知错误';
                var tip = String(errmsg).indexOf('File not found') >= 0
                    ? '后端路由尚未加载（本功能需重启软件后生效）'
                    : errmsg;
                box.innerHTML = '<div class="settings-fs-12" style="color:#e67e22">' + esc(tip) + '</div>';
                return;
            }
            var rows = (d.items || []).map(function (it) {
                var status;
                if (!it.exists) status = '<span style="color:#e67e22">未找到（可能本机未重建任务）</span>';
                else if (it.enabled) status = '<span style="color:#2ecc71">已启用</span>';
                else status = '<span style="color:#95a5a6">已停用</span>';
                var last = it.lastTime ? ('上次运行 ' + esc(it.lastTime) + (it.lastResult != null ? '，结果 ' + it.lastResult : '')) : '从未运行';
                var btn = it.exists
                    ? '<button class="btn btn-xs" data-sched-toggle="' + esc(it.name) + '" data-enable="' + (it.enabled ? '0' : '1') + '">' + (it.enabled ? '停用' : '启用') + '</button>'
                    : '';
                return '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:8px 10px;border:1px solid var(--line,#333);border-radius:6px;margin-bottom:8px;">'
                    + '<div style="min-width:0"><b>' + esc(it.name) + '</b> <span style="color:var(--text2)">' + esc(it.desc || '') + '</span><br>'
                    + '<span style="color:var(--line,#333)">' + status + ' · ' + last + '</span></div>'
                    + '<div style="flex-shrink:0">' + btn + '</div></div>';
            }).join('');
            box.innerHTML = rows || '<div class="settings-fs-12">没有已登记的计划任务。</div>';
            box.querySelectorAll('[data-sched-toggle]').forEach(function (btn) {
                btn.addEventListener('click', toggleHandler);
            });
        });
    }
    function toggleHandler() {
        var btn = this;
        var name = btn.getAttribute('data-sched-toggle');
        var enable = btn.getAttribute('data-enable') === '1';
        btn.disabled = true;
        fetchJson('/api/schtasks/toggle', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name: name, enable: enable })
        }).then(function (d2) {
            btn.disabled = false;
            if (!d2 || !d2.ok) { _dlgAlert('操作失败：' + ((d2 && d2.error) || '未知错误')); return; }
            render();
        }).catch(function () { btn.disabled = false; _dlgAlert('网络错误'); });
    }
    window.SchedTasksPanel = { render: render, load: load };
})();
