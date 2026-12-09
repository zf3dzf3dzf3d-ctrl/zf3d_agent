# -*- coding: utf-8 -*-
"""跨平台部署自检 server/doctor.py 验收测试（charlie，2026-12-05）。

跑法：python\python.exe tests\test_platform_doctor.py   → 期望末行 ALL PASS
覆盖：①全项检查结构合法 ②关键项在本机通过 ③JSON 可序列化 ④退出码语义 ⑤硬编码盘符检测行为 ⑥ stub 检测行为。
"""
import io
import json
import os
import sys
import tempfile

_SERVER = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'server'))
sys.path.insert(0, _SERVER)

import doctor  # noqa: E402

# ① 全项检查结构合法 + 汇总字段齐全
report = doctor.run_all_checks()
assert isinstance(report, dict), 'report 应为 dict'
for key in ('ok', 'fail', 'warn', 'python', 'os', 'checks'):
    assert key in report, '缺少汇总字段 %s' % key
ids = []
for c in report['checks']:
    for k in ('id', 'ok', 'level', 'detail'):
        assert k in c, '检查项缺字段 %s: %r' % (k, c)
    assert c['level'] in ('info', 'warn', 'fail'), '非法 level %r' % c['level']
    ids.append(c['id'])
# 16 项检查全在且无重复（11 部署自检 + 5 环境体检）
assert len(ids) == len(set(ids)) == 16, '检查项数量/去重异常: %r' % ids

# ② 关键项在本机（开发环境）应通过
by_id = {c['id']: c for c in report['checks']}
assert by_id['python_version']['ok'], '本机 Python 版本应达标: %r' % by_id['python_version']
assert by_id['compat_layer']['ok'], '兼容层检查应通过: %r' % by_id['compat_layer']
assert by_id['write_perm']['ok'], '写入权限应通过: %r' % by_id['write_perm']
assert by_id['requirements_locks']['ok'], '依赖清单三件套应在位: %r' % by_id['requirements_locks']
assert by_id['chinese_paths']['ok'], '中文路径探针应通过: %r' % by_id['chinese_paths']
assert by_id['server_online']['ok'], '探活应恒 ok=True（未在线不算失败）: %r' % by_id['server_online']

# ③ JSON 可序列化 + --json 主流程 exit 语义
js = json.dumps(report, ensure_ascii=False)
assert 'checks' in js and len(js) > 200, 'JSON 序列化异常'
rc_json = doctor.main(['--json'])
assert rc_json == (1 if report['fail'] else 0), '--json 退出码语义错误: %r' % rc_json

# ④ 退出码语义：人为注入 fail/warn 验证 strict 开关
fake_fail = {'ok': False, 'fail': 1, 'warn': 0, 'python': 'x', 'os': 'x',
             'checks': [{'id': 'x', 'ok': False, 'level': 'fail', 'detail': 'x'}]}
fake_warn = {'ok': False, 'fail': 0, 'warn': 1, 'python': 'x', 'os': 'x',
             'checks': [{'id': 'y', 'ok': False, 'level': 'warn', 'detail': 'y'}]}
_orig = doctor.run_all_checks
try:
    doctor.run_all_checks = lambda: fake_fail
    assert doctor.main([]) == 1 and doctor.main(['--strict']) == 1, 'fail 场景退出码应恒为 1'
    doctor.run_all_checks = lambda: fake_warn
    assert doctor.main([]) == 0, '纯 warn 非严格模式应放行 exit 0'
    assert doctor.main(['--strict']) == 1, '纯 warn 严格模式应 exit 1'
finally:
    doctor.run_all_checks = _orig

# ⑤ 硬编码盘符检测：临时目录内造正/反样本（不改仓库任何文件）
td = tempfile.mkdtemp(prefix='zf_doctor_test_')
try:
    bad = os.path.join(td, 'bad.py')
    with io.open(bad, 'w', encoding='utf-8') as f:
        f.write('P = "E:\\somewhere"\n')
    _orig_root = doctor.SERVER
    try:
        doctor.SERVER = td
        r = doctor.check_hardpath()
        assert not r['ok'] and r['level'] == 'warn', '硬编码样本应命中 warn: %r' % r
        good = os.path.join(td, 'good.py')
        with io.open(good, 'w', encoding='utf-8') as f:
            f.write('P = os.path.join(a, b)\n')
        os.remove(bad)
        r2 = doctor.check_hardpath()
        assert r2['ok'], '干净样本不应命中: %r' % r2
        # 【攻坚二期】白名单范式：env 优先盘符兜底 / 整行注释 → 不算债
        with io.open(os.path.join(td, 'envok.py'), 'w', encoding='utf-8') as f:
            f.write("P = os.environ.get('K', r'C:\\x\\y')\n")
        with io.open(os.path.join(td, 'cmt.py'), 'w', encoding='utf-8') as f:
            f.write('# r"C:\\x\\y" 注释盘符不算债\n')
        r3 = doctor.check_hardpath()
        assert r3['ok'], 'env兜底/注释样本不应命中: %r' % r3
    finally:
        doctor.SERVER = _orig_root
finally:
    try:
        for fn in os.listdir(td):
            os.remove(os.path.join(td, fn))
        os.rmdir(td)
    except Exception:
        pass

# ⑥ stub 检测：非 WindowsApps 路径不误报
r = doctor.check_stub()
assert isinstance(r, dict) and r['id'] == 'python_stub', 'stub 检查结构异常: %r' % r

print('DOCTOR 6/6 ALL PASS')
