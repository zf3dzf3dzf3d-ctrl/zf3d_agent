# -*- coding: utf-8 -*-
"""插件五维声明 schema 回归测试（bravo 车道 2026-12-06）

锁定首批迁移成果：46 个存量 manifest 全部带 risk/tools/zfVersion，
能力校验零错误，hash 白名单同步，kernel scan 全 discovered 无 invalid。
后续任何人改 manifest / 能力闸 / 白名单流程，跑本测试防回归。

跑法：python tests\\test_plugin_manifest_schema_bravo.py
"""
import json, io, glob, os, sys, hashlib, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'server'))

import plugin_caps

HIGH_ONLY_CAPS = {'store.rw', 'plugin.manage'}          # high 档触发能力
ALL_CAPS = ['log.write', 'event.use', 'ui.mount', 'http.route',
            'tool.register', 'schedule.every', 'store.rw', 'plugin.manage']


def load_manifests():
    out = []
    for p in sorted(glob.glob(os.path.join(ROOT, 'plugins', '*', 'manifest.json'))):
        d = os.path.basename(os.path.dirname(p))
        if d == '_template':
            continue
        with io.open(p, 'r', encoding='utf-8-sig') as f:
            out.append((d, json.load(f), p))
    return out


def file_sha(p):
    with io.open(p, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


class TestManifestSchema(unittest.TestCase):

    def test_01_all_parse(self):
        ms = load_manifests()
        self.assertGreaterEqual(len(ms), 46)

    def test_02_new_fields_present(self):
        for d, m, _ in load_manifests():
            self.assertIn(m.get('risk', {}).get('level'), ('low', 'medium', 'high'),
                          '%s risk.level 非法' % d)
            self.assertIsInstance(m.get('tools'), list, '%s 缺 tools[]' % d)
            self.assertTrue(m.get('zfVersion'), '%s 缺 zfVersion' % d)

    def test_03_caps_validate_zero_errors(self):
        for d, m, _ in load_manifests():
            self.assertEqual(plugin_caps.validate_caps_manifest(m), [], '%s 能力校验失败' % d)

    def test_04_risk_level_consistent(self):
        """声明档位不得低于其能力应有的档位（少报风险防回归）。"""
        tier = {'log.write': 0, 'event.use': 0, 'ui.mount': 0, 'http.route': 1,
                'tool.register': 1, 'schedule.every': 1, 'store.rw': 2, 'plugin.manage': 2}
        lv2n = {'low': 0, 'medium': 1, 'high': 2}
        for d, m, _ in load_manifests():
            caps = m.get('capabilities') or []
            want = max([tier.get(c, 1) for c in caps], default=0)
            got = lv2n[m['risk']['level']]
            self.assertGreaterEqual(got, want, '%s risk 少报：声明 %s，能力要求更高' % (d, m['risk']['level']))

    def test_05_high_risk_has_reasons(self):
        for d, m, _ in load_manifests():
            if m['risk']['level'] == 'high':
                self.assertTrue(m['risk'].get('reasons'), '%s high 无 reasons' % d)

    def test_06_tool_register_has_tools_field(self):
        hits = 0
        for d, m, _ in load_manifests():
            if 'tool.register' in (m.get('capabilities') or []):
                hits += 1
                self.assertIsInstance(m.get('tools'), list)
        self.assertGreaterEqual(hits, 7, 'tool.register 插件数量异常')

    def test_07_hash_allow_in_sync(self):
        """白名单确认制等价检查：每件 manifest 的 sha256 必须与 plugin_hash_allow.json 一致。"""
        allow_p = os.path.join(ROOT, 'server', 'data', 'plugin_hash_allow.json')
        with io.open(allow_p, 'r', encoding='utf-8') as f:
            allow = json.load(f)
        checked = 0
        for d, m, p in load_manifests():
            if d not in allow:
                continue  # 扩展目录件由 kernel 扫描兜底（scan 断言覆盖）
            h = file_sha(p)
            self.assertEqual(allow[d], h, '%s manifest 已改但白名单未刷新（跑 tools/gen_plugin_hash_allow.py）' % d)
            checked += 1
        self.assertGreaterEqual(checked, 40)

    def test_08_kernel_scan_all_discovered(self):
        from kernel_mgr import Kernel
        lst = Kernel().scan()
        bad = [it.get('id') for it in lst if it.get('status') != 'discovered']
        self.assertEqual(bad, [], 'kernel scan 出现非 discovered：%s' % bad)
        self.assertGreaterEqual(len(lst), 46)


if __name__ == '__main__':
    unittest.main(verbosity=2)
