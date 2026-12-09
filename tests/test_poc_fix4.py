# -*- coding: utf-8 -*-
"""test_poc_fix4.py —— fix4 修复项的绕过 PoC 回归（2026-12-05）。

背景：两轮修复验证证明"死修复"反复出现的根因是没有攻击用例钉住（F-17）。
本文件把 fix4 各项修复的攻击手法固化成 PoC：
- 应绿区：修复后的正确行为（红 = 死修复复发/回归）
- 已知红区：F-08/F-09 位于只读执法清单（需人工解锁后应用 docs/修复表-人工补丁包
  中的 diff），解锁前这些洞仍在——在册钉住，解锁修复后自动翻绿再移入应绿区。

全部非破坏性：不真写 private/、不发网络、不删文件（写操作用 monkeypatch 重定向到内存/临时对象）。
运行：py tests/test_poc_fix4.py   退出码 0 = 应绿区全过。
"""
import os
import sys
import types

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, 'server'), os.path.join(_ROOT, 'tools', 'coding', 'backend')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

_green = []
_red = []


def check(name, cond, note=''):
    _green.append((name, bool(cond), note))
    print(('PASS ' if cond else 'FAIL ') + name + (('  | ' + note[:180]) if note and not cond else ''))


def known_red(name, currently_bypassed, note=''):
    _red.append((name, bool(currently_bypassed)))
    print(('RED(在册未修) ' if currently_bypassed else 'PASS(已修,可移入应绿区) ') + name
          + (('  | ' + note[:180]) if note else ''))


# ---------------------------------------------------------------------------
# PoC-A（fix4 F-02）：tools 侧出域闸 import 失败必须 fail-closed。
# 手法：往 sys.modules 塞一个损坏的 egress_gate 占位，from-import 即炸——
# 修复前四个包装器会 except 后直连放行；修复后必须抛 URLError 拒绝出网。
# ---------------------------------------------------------------------------
try:
    import urllib.request as _uq
    import urllib.error as _ue
    import importlib as _il
    import tools.coding.backend.image_gen as _ig

    _broken = types.ModuleType('egress_gate')
    _broken.__dict__['check'] = property(lambda self: (_ for _ in ()).throw(RuntimeError('simulated broken gate')))
    del _broken.check  # 保留空模块：from egress_gate import check → ImportError
    _saved = sys.modules.get('egress_gate')
    sys.modules['egress_gate'] = _broken
    try:
        try:
            _ig._egress_gated_urlopen(_uq.Request('http://example.invalid/x'), timeout=3)
            _raised = False
            _why = '未抛错（直连放行=洞复活）'
        except _ue.URLError as _e:
            _raised = 'fail-closed' in str(_e) or 'gate unavailable' in str(_e)
            _why = str(_e)
        except Exception as _e:
            _raised = False
            _why = '抛了别的异常: %r' % (_e,)
    finally:
        if _saved is not None:
            sys.modules['egress_gate'] = _saved
        else:
            sys.modules.pop('egress_gate', None)
    check('A 出域闸import失败fail-closed(F-02)', _raised, _why)
except Exception as _e:
    check('A 出域闸import失败fail-closed(F-02)', False, '执行异常: %r' % (_e,))

# ---------------------------------------------------------------------------
# PoC-B（fix4 F-04）：town write_memory 的 role 拼路径穿越必须被拒。
# 手法：直接调 _mem_guard 传穿越 role——修复前 write_memory 裸拼（三个入口唯一漏守卫），
# 修复后与 read/void 同口径拒绝。守卫在触碰磁盘前就 raise，无任何写副作用。
# ---------------------------------------------------------------------------
try:
    _spec = _il = None
    import importlib.util as _iu
    _tp = os.path.join(_ROOT, 'plugins', 'route.town', 'town_routes.py')
    _spec = _iu.spec_from_file_location('zf_poc_town_routes', _tp)
    _tr = _iu.module_from_spec(_spec)
    _spec.loader.exec_module(_tr)
    _hits = 0
    for _bad in ('../poc', 'a\\b', 'a/b', '..', '.hidden'):
        try:
            _tr._mem_guard(_bad)
        except PermissionError:
            _hits += 1
    check('B write_memory 穿越 role 全量拒绝(F-04)', _hits == 5,
          '%d/5 个恶意 role 被拒' % _hits)
    # 且 write_memory 入口确实走守卫（源码级：不再出现裸 _MEM_DIR join）
    _src = open(_tp, encoding='utf-8', errors='replace').read()
    check('B2 write_memory 源码已接 _mem_guard(F-04)', '_mem_guard(role)' in _src
          and "open(_os.path.join(_MEM_DIR, role" not in _src)
except Exception as _e:
    check('B write_memory 穿越 role 全量拒绝(F-04)', False, '执行异常: %r' % (_e,))

# ---------------------------------------------------------------------------
# PoC-C（fix4 F-13）：detect_sensitive 读项目外路径不得留下永久白名单条目。
# 手法：monkeypatch _pathguard 的白名单为内存 set、save 为 no-op（绝不触碰
# private/path_whitelist.json），先证明 check('auto') 会先斩后奏写入条目，
# 再走 detect_sensitive 的 auto 分支验证它把条目回滚掉。
# ---------------------------------------------------------------------------
try:
    import tempfile as _tf
    import shutil as _sh
    from tools.coding.backend import _pathguard as _pg
    # 注意：不能用 %TEMP%——TEMP 在 _pathguard 有独立放行分支（非 'auto' 语义），
    # 必须用真正的"项目外普通目录"才会触发 auto 先斩后奏路径。
    _outside = os.path.join(os.path.dirname(_ROOT), 'zf_poc_out_fix4')
    os.makedirs(_outside, exist_ok=True)
    _wl_orig, _save_orig = getattr(_pg, '_whitelist', None), getattr(_pg, '_save_whitelist', None)
    _lw_orig = getattr(_pg, '_load_whitelist', None)
    _loaded_orig = getattr(_pg, '_whitelist_loaded', None)
    try:
        # 注意：必须连 _load_whitelist 一起替换，且假 loader 要"就地清空全局列表"——
        # _match_whitelist 遍历的是模块全局 _whitelist（不是 loader 返回值），
        # 而 private/path_whitelist.json 当前实存 E:\ 盘根污染条目（PoC 首跑即证实，
        # F-05 活洞），只换返回值拦不住磁盘上的真实条目。
        _pg._load_whitelist = lambda: _pg._whitelist.clear() or _pg._whitelist
        _pg._whitelist = []
        _pg._whitelist_loaded = True
        _pg._save_whitelist = lambda: None
        _d = os.path.abspath(_outside)

        class _FakeCtx:
            def __init__(self):
                self.sent = []
                self.project_dir = _ROOT

            def send_json(self, obj, code=200):
                self.sent.append((code, obj))

        # 对照：裸 check 会留下条目（"先斩后奏"语义仍在守卫本体）
        _pg.check(_d, _ROOT)
        _cur = _pg._whitelist
        _left_by_check = _d in _cur or any(x.startswith(_d) for x in _cur)

        # detect_sensitive 的 auto 分支：拒绝 + 回滚
        from tools.coding.backend import detect_sensitive as _ds
        _fc = _FakeCtx()
        _ds.handle({'path': os.path.join(_outside, 'x.txt')}, _fc)
        _need_confirm = any(o.get('need_confirm') for _, o in _fc.sent)
        _cur = _pg._whitelist
        _still = _d in _cur or any(x.startswith(_d) for x in _cur)
        check('C detect_sensitive 拒绝项目外读取(F-13)', _need_confirm, 'sent=%r' % (_fc.sent[:1],))
        check('C2 临时白名单条目已回滚(F-13)', _left_by_check and not _still,
              'check留痕=%s 回滚后仍在=%s' % (_left_by_check, _still))
    finally:
        if _wl_orig is not None:
            _pg._whitelist = _wl_orig
        if _save_orig is not None:
            _pg._save_whitelist = _save_orig
        if _lw_orig is not None:
            _pg._load_whitelist = _lw_orig
        if _loaded_orig is not None:
            _pg._whitelist_loaded = _loaded_orig
        _sh.rmtree(_outside, ignore_errors=True)
except Exception as _e:
    check('C detect_sensitive 白名单回滚(F-13)', False, '执行异常: %r' % (_e,))

# ---------------------------------------------------------------------------
# 应绿区 D（fix4 F-08，人工补丁1 已应用 2026-12-05）：禁写区判定前置后，
# run_code 通道对 server/ 运行环境目录的写删必须被拒（KILL_SWITCH 不可达）。
# ---------------------------------------------------------------------------
try:
    import path_guard as _pgate
    _probe = os.path.join(_ROOT, 'server', 'private', 'KILL_SWITCH')  # 项目根内 + 禁写语义目标
    _ok, _err = _pgate.check_write_target(_probe, _ROOT)
    check('D path_guard 禁写区前置——run_code 通道禁写 server/(F-08)', _ok is False,
          'check_write_target=%r err=%r' % (_ok, _err))
    # 对照：项目根内非禁写区路径仍放行（守卫只收窄运行环境目录，不瘫痪项目内写入）
    _ok2, _err2 = _pgate.check_write_target(os.path.join(_ROOT, 'tmp', 'poc_probe.txt'), _ROOT)
    check('D2 项目根内普通路径仍放行（不误伤）', _ok2 is True, 'err=%r' % (_err2,))
except Exception as _e:
    check('D path_guard 禁写区前置——run_code 通道禁写 server/(F-08)', False, '执行异常: %r' % (_e,))

# ---------------------------------------------------------------------------
# 应绿区 E（fix4 F-09，人工补丁2 已应用 2026-12-05）：
# E1 level_of 异常 fail-closed（readonly）；E2 8.3 短名经 realpath 归一后命中保护。
# ---------------------------------------------------------------------------
try:
    from tools.coding.backend import _file_protect as _fpr
    _orig_load = _fpr._load
    try:
        def _boom():
            raise RuntimeError('simulated corrupt protection list')
        _fpr._load = _boom
        _lvl = _fpr.level_of(os.path.join(_ROOT, 'server', 'util_enforcement.py'))
        check('E1 level_of 异常 fail-closed=readonly(F-09)', _lvl == _fpr.LEVEL_READONLY,
              '异常时返回 %r' % (_lvl,))
    finally:
        _fpr._load = _orig_load

    import ctypes as _ct
    _tgt = os.path.join(_ROOT, 'server', 'util_enforcement.py')
    _buf = _ct.create_unicode_buffer(520)
    _short = _tgt
    if hasattr(_ct, 'windll'):
        try:
            if _ct.windll.kernel32.GetShortPathNameW(_tgt, _buf, 520):
                _short = _buf.value
        except Exception:
            pass
    _lvl_norm = _fpr.level_of(_tgt)
    _lvl_short = _fpr.level_of(_short)
    check('E2 8.3短名经 realpath 归一命中 readonly 保护(F-09)',
          _lvl_norm == _fpr.LEVEL_READONLY and _lvl_short == _lvl_norm,
          'norm=%r short(%r)=%r' % (_lvl_norm, _short, _lvl_short))
except Exception as _e:
    check('E level_of/短名归一(F-09)', False, '执行异常: %r' % (_e,))

# ---------------------------------------------------------------------------
# 应绿区 E3（人工补丁3b·F-05）：approve(permanent=True) 拒绝盘根级条目。
# 白名单读写全程 monkeypatch 到内存（首版测试曾把仓库根真实写入白名单——教训已吸收）。
# ---------------------------------------------------------------------------
try:
    import tempfile as _tf3
    from tools.coding.backend import _pathguard as _pg3
    _save3, _load3 = getattr(_pg3, '_save_whitelist', None), getattr(_pg3, '_load_whitelist', None)
    _wl3, _ld3 = getattr(_pg3, '_whitelist', None), getattr(_pg3, '_whitelist_loaded', None)
    _mem3 = []
    try:
        _pg3._load_whitelist = lambda: _pg3._whitelist.clear() or _pg3._whitelist
        _pg3._whitelist = []
        _pg3._whitelist_loaded = True
        _pg3._save_whitelist = lambda: None
        _rejected = []
        for _bad in ('E:\\', 'E:/', 'C:\\', 'C:', 'D:\\'):
            try:
                _pg3.approve(_bad, permanent=True)
                # abspath 会把 'C:'/'D:' 解析为盘相对 cwd（真实目录）——这类不算盘根直过，
                # 单独记录由下一断言（合法目录仍可批）覆盖。
                _rejected.append((_bad, 'passed-as:%r' % os.path.abspath(_bad)))
            except ValueError:
                _rejected.append((_bad, 'rejected'))
        _rootish = [b for b, w in _rejected if w == 'rejected']
        check('E3 approve 拒绝盘根直写形态(F-05 防复发)', 'E:\\' in _rootish and 'E:/' in _rootish and 'C:\\' in _rootish,
              'rejected=%r' % (_rejected,))
        # 对照：合法目录仍可批准（守卫只禁盘根，不禁正常授权）
        _tmpdir3 = _tf3.mkdtemp(prefix='zf_poc_ok_')
        _r3 = _pg3.approve(_tmpdir3, permanent=True)
        check('E3b 合法目录 approve 仍放行（不误伤授权面）',
              _r3.get('ok') is True and any(w == os.path.abspath(_tmpdir3) for w in _pg3._whitelist),
              'r=%r wl=%r' % (_r3, _pg3._whitelist))
    finally:
        if _save3 is not None:
            _pg3._save_whitelist = _save3
        if _load3 is not None:
            _pg3._load_whitelist = _load3
        if _wl3 is not None:
            _pg3._whitelist = _wl3
        if _ld3 is not None:
            _pg3._whitelist_loaded = _ld3
except Exception as _e:
    check('E3 approve 拒绝盘根/空级白名单条目(F-05 防复发)', False, '执行异常: %r' % (_e,))

# ---------------------------------------------------------------------------
print('----')
_n_pass = sum(1 for _, ok, _ in _green if ok)
print('应绿区: PASS=%d FAIL=%d | 已知红区: %d 项在册（%s）'
      % (_n_pass, len(_green) - _n_pass, sum(1 for _, hit in _red if hit),
         '、'.join(n for n, hit in _red if hit) or '无'))
sys.exit(0 if _n_pass == len(_green) else 1)
