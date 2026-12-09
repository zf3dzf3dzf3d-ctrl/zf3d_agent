#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_innerhtml_ratchet_gate.py — innerHTML 棘轮门禁单测（alpha 车道 2026-12-07）。

策略：照抄同仓 test_tool_meta_gate.py 范式——不启动子进程、不改门禁源码，
import 门禁模块并 monkeypatch BASELINE / _git_blob_hashes / _blob_text 三个接缝，
逐行为断言。覆盖：基线缺失自建（播种）、无增量绿、增量拦截(1)、新文件带增量拦截、
棘轮落齿自动下调、文件删除落齿、基线损坏 fail-closed、--reset 重建、
blob 缓存复用（未变文件不重读）、_in_scope 纯函数边界。

用法：python\\python.exe tools\\quality\\test_innerhtml_ratchet_gate.py  # 全绿打印 ALL_GREEN
"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import innerhtml_ratchet_gate as G

_checks = []


def ok(cond, msg):
    _checks.append((bool(cond), msg))
    assert cond, f'FAIL: {msg}'


class _Sandbox:
    """隔离沙箱：临时基线文件 + 假 git 元数据（blob id → 文本映射）。"""

    def __init__(self, files, staged=False):
        # files: {rel: 文本}；rel 需在扫描范围内才生效
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / 'innerHTML_baseline.json'
        self.files = dict(files)
        self.staged = staged
        self.blob_calls = []          # 记录批量读取请求，验证缓存复用
        self._orig = (G.BASELINE, G._git_blob_hashes, G._count_blobs)

    def __enter__(self):
        G.BASELINE = self.path

        def blob_id(txt):
            import hashlib
            return 'fb_' + hashlib.sha1(txt.encode('utf-8')).hexdigest()[:10]

        def fake_hashes(staged):
            ok(staged == self.staged, f'staged 传参不符: 期望{self.staged} 实得{staged}')
            # blob id 从当前内容派生（贴近 git 内容寻址：内容变→blob 变→必重读）
            return {rel: blob_id(txt) for rel, txt in sorted(self.files.items())}

        def fake_count(blobs):
            self.blob_calls.extend(blobs)
            by_blob = {blob_id(txt): txt for txt in self.files.values()}
            return {b: by_blob[b].count('innerHTML') for b in blobs}

        G._git_blob_hashes = fake_hashes
        G._count_blobs = fake_count
        return self

    def __exit__(self, *exc):
        (G.BASELINE, G._git_blob_hashes, G._count_blobs) = self._orig
        self.dir.cleanup()

    def baseline(self):
        if not self.path.exists():
            return None
        return json.loads(self.path.read_text(encoding='utf-8'))


A_TXT = "a.innerHTML = x; el.innerHTML += y;"        # 2 处
B_TXT = "const h = b.innerHTML;"                     # 1 处
V_TXT = "v.innerHTML = 1;"                           # vendor 语义由 _in_scope 拦，文本随意


def run_main(args=()):
    """捕获 main() 退出码与 stdout（不重启进程）。"""
    import contextlib
    import io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = G.main(list(args))
    return rc, buf.getvalue()


def test_in_scope():
    ok(G._in_scope('public/js/app.js'), 'public/js 根级 js 应在范围内')
    ok(not G._in_scope('public/js/bundles/x.js'), 'bundles 打包衍生品必须排除（文件名轮换会误判增量）')
    ok(not G._in_scope('public/js/vendor/lib.js'), 'vendor 必须排除')
    ok(not G._in_scope('public/js/_generated/bundle.js'), '_generated 必须排除')
    ok(not G._in_scope('public/css/x.css'), '非 js 排除')
    ok(not G._in_scope('public/jsx/no.js'), '非 public/js 前缀排除')
    ok(not G._in_scope('public/js/notes.txt'), '非 .js 后缀排除')


def test_seed():
    with _Sandbox({'public/js/a.js': A_TXT, 'public/js/b.js': B_TXT}) as sb:
        rc, out = run_main([])
        ok(rc == 0, '基线缺失首次播种应通过')
        ok('首次播种' in out, '播种提示语应在输出中')
        b = sb.baseline()
        ok(b is not None and b['total'] == 3, f'播种 total 应=3，实得 {b and b["total"]}')
        ok(b['files']['public/js/a.js']['count'] == 2, 'a.js 应计 2 处')
        ok(b['files']['public/js/b.js']['blob'].startswith('fb_'), '应记录 blob 指纹')


def test_no_regression_green():
    with _Sandbox({'public/js/a.js': A_TXT, 'public/js/b.js': B_TXT}) as sb:
        run_main([])                       # 先播种
        sb.blob_calls.clear()
        rc, out = run_main([])
        ok(rc == 0, '无增量应绿')
        ok('无增量' in out, '无增量提示应在')
        ok(len(sb.blob_calls) == 0, 'blob 全未变时应零重读（缓存复用）')


def test_regression_blocked():
    with _Sandbox({'public/js/a.js': A_TXT, 'public/js/b.js': B_TXT}) as sb:
        run_main([])
        sb.files['public/js/a.js'] = A_TXT + " c.innerHTML = 1;"   # 2→3
        rc, out = run_main([])
        ok(rc == 1, '增量必须拦截（退出码1）')
        ok('[拦截]' in out and 'public/js/a.js (2 -> 3)' in out, f'应点名文件与增量，实得: {out}')


def test_new_file_with_needle_blocked():
    with _Sandbox({'public/js/a.js': A_TXT}) as sb:
        run_main([])
        sb.files['public/js/new.js'] = "n.innerHTML = 9;"
        rc, out = run_main([])
        ok(rc == 1, '新文件带 innerHTML 必须拦截')
        ok('新文件' in out and 'public/js/new.js' in out, '应标注新文件')


def test_new_file_clean_ok():
    with _Sandbox({'public/js/a.js': A_TXT}) as sb:
        run_main([])
        sb.files['public/js/clean.js'] = "const t = document.createTextNode('x');"
        rc, out = run_main([])
        ok(rc == 0, '新文件零 innerHTML 应绿（棘轮地板不动）')
        ok(sb.baseline()['total'] == 2, '零增量新文件不应改变 total')


def test_ratchet_lowers():
    with _Sandbox({'public/js/a.js': A_TXT, 'public/js/b.js': B_TXT}) as sb:
        run_main([])
        sb.files['public/js/a.js'] = "a.innerHTML = x;"            # 2→1
        rc, out = run_main([])
        ok(rc == 0, '缩减应放行')
        ok('棘轮落齿' in out, '应提示落齿')
        ok(sb.baseline()['total'] == 2, '地板应自动下调 3→2')


def test_removed_file_lowers():
    with _Sandbox({'public/js/a.js': A_TXT, 'public/js/b.js': B_TXT}) as sb:
        run_main([])
        del sb.files['public/js/b.js']
        rc, out = run_main([])
        ok(rc == 0, '删除文件应放行')
        ok('文件已删除' in out, '应点名删除文件')
        ok(sb.baseline()['total'] == 2, '地板应自动下调 3→2')
        ok('public/js/b.js' not in sb.baseline()['files'], '基线应移除已删文件')


def test_corrupt_baseline_failclosed():
    with _Sandbox({'public/js/a.js': A_TXT}) as sb:
        run_main([])
        sb.path.write_text('{broken json!!', encoding='utf-8')
        rc, out = run_main([])
        ok(rc == 1, '基线损坏必须 fail-closed')
        ok('基线损坏' in out, '应提示基线损坏')


def test_reset_rebuilds():
    with _Sandbox({'public/js/a.js': A_TXT}) as sb:
        run_main([])
        sb.path.write_text('{broken json!!', encoding='utf-8')
        rc, out = run_main(['--reset'])
        ok(rc == 0, '--reset 应重建基线')
        ok('reset 重建' in out, '应留痕 reset')
        ok(sb.baseline()['total'] == 2, '重建后 total=2')


def test_staged_mode_flag():
    with _Sandbox({'public/js/a.js': A_TXT}, staged=True) as sb:
        rc, out = run_main(['--staged'])
        ok(rc == 0 and '索引区' in out, 'staged 模式应在输出标注索引区口径')


def main():
    test_in_scope()
    test_seed()
    test_no_regression_green()
    test_regression_blocked()
    test_new_file_with_needle_blocked()
    test_new_file_clean_ok()
    test_ratchet_lowers()
    test_removed_file_lowers()
    test_corrupt_baseline_failclosed()
    test_reset_rebuilds()
    test_staged_mode_flag()
    total = len(_checks)
    passed = sum(1 for c, _ in _checks if c)
    print(f'[RESULT] {passed}/{total} assertions passed')
    if passed == total:
        print('ALL_GREEN')
        return 0
    for c, msg in _checks:
        if not c:
            print(f'[FAILED] {msg}')
    return 1


if __name__ == '__main__':
    sys.exit(main())
