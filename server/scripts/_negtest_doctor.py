# -*- coding: utf-8 -*-
# 负向测试：注入异常参数后 doctor 检查必须产生 FAIL（用后即删）
# 【盘符治理 2026-12-05 alpha】旧版针对 5.7.0 旧 API（PATHS/check_paths）编写已失效，
# 重写为适配合并版 doctor 的负测：disk 荒谬下限必产生 FAIL 结果。
import importlib.util, os, sys

spec = importlib.util.spec_from_file_location(
    'doctor', os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'doctor.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

fails = []
r = m.check_disk(min_gb=10**12)  # 荒谬下限 → 必 FAIL
ok_fail = isinstance(r, dict) and r.get('ok') is False and r.get('level') == 'fail'
if not ok_fail:
    fails.append(('FAIL', 'disk_space 负测未产生 FAIL', repr(r)[:120]))

print('NEG_TEST_FAIL_COUNT=', len(fails))
for f in fails:
    print(f[1], '->', f[2][:100])
print('NEG_TEST_PASS' if not fails else 'NEG_TEST_FAIL')
sys.exit(0 if not fails else 1)
