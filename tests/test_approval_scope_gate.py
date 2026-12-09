# -*- coding: utf-8 -*-
"""审批作用域扩展冒烟测试（loop_s._approval_engine，alpha 2026-12-06 组8c70）

验证点（全部 mock registry，确定性，不依赖 AST 扫描真实数据）：
- S1 白名单 + risk=high  → 强制票据审批；无审批人轮 → hard timeout → 拒绝性结果
- S2 白名单 + risk=low   → 白名单放行（v2.1 兼容语义），基座 mock 返回 _ok=True
- S3 registry 查询链路异常 → fail-closed 转审批 → 拒绝
- S4 ZF_APPROVAL_SCOPE_GATE=0 → 一键回退 v2.1：白名单高危也直接放行
- S5 非白名单工具 → 原有 request_approval 路径不受影响（回归锚）
"""
import json
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(_HERE), 'server'))

# 先压超时再 import loop_s（APPROVAL_TIMEOUT 为模块级读取）：
# pending 审批 1s 后转 queued，2s hard timeout 后 auto_rejected。
os.environ['ZF_APPROVAL_TIMEOUT'] = '1'
os.environ['ZF_APPROVAL_HARD_TIMEOUT'] = '2'
os.environ.pop('ZF_APPROVAL_SCOPE_GATE', None)  # 补丁默认开

import loop_s  # noqa: E402
import tool_registry_meta as trm  # noqa: E402


def _tc(name, args=None):
    return {'id': 'call_' + name,
            'function': {'name': name, 'arguments': json.dumps(args or {})}}


class _Base:
    """mock 基座引擎：放行的工具打到此处，回 _ok=True 占位"""
    @staticmethod
    def execute_tool_calls(tool_calls, ctx, **kw):
        return [{'tool_call_id': tc.get('id'), '_ok': True,
                 'content': 'mock-exec'} for tc in (tool_calls or [])]


class _FakeReg:
    def __init__(self, meta):
        self._m = meta

    def get(self, name):
        return self._m


CTX = {'_run_id': 'smoke-scope-1',
       '_approval_whitelist': ['run_code', 'write_file', 'read_file']}


class ScopeGateSmoke(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.engine = loop_s._approval_engine(_Base)

    def _patch_reg(self, meta):
        trm.get_registry = lambda: _FakeReg(meta)

    def _unpatch_reg(self):
        trm.get_registry = trm.__dict__.get('_orig_get_registry',
                                            trm.get_registry)

    def test_s1_high_risk_whitelisted_forced_approval(self):
        """S1: 白名单高危 → 强制审批 → 无审批人超时 → 拒绝"""
        orig = trm.get_registry
        self._patch_reg({'risk': 'high', 'rw': 'w'})
        try:
            out = self.engine.execute_tool_calls(
                [_tc('run_code', {'code': 'echo hi'})], CTX)
            self.assertEqual(len(out), 1)
            self.assertFalse(out[0].get('_ok', True))
            self.assertIn('审批拒绝', out[0].get('content', ''))
        finally:
            trm.get_registry = orig

    def test_s2_low_risk_whitelisted_passthrough(self):
        """S2: 白名单低危 → 放行（v2.1 兼容）"""
        orig = trm.get_registry
        self._patch_reg({'risk': 'low', 'rw': 'r'})
        try:
            out = self.engine.execute_tool_calls(
                [_tc('read_file', {'path': 'x.txt'})], CTX)
            self.assertEqual(len(out), 1)
            self.assertTrue(out[0].get('_ok', True),
                            '低危白名单应放行: %r' % (out[0],))
        finally:
            trm.get_registry = orig

    def test_s3_registry_broken_fail_closed(self):
        """S3: registry 查询链路异常 → fail-closed 转审批 → 拒绝"""
        orig = trm.get_registry

        def _boom():
            raise RuntimeError('mock registry broken')

        trm.get_registry = _boom
        try:
            out = self.engine.execute_tool_calls(
                [_tc('run_code', {'code': 'echo hi'})], CTX)
            self.assertFalse(out[0].get('_ok', True))
            self.assertIn('审批拒绝', out[0].get('content', ''))
        finally:
            trm.get_registry = orig

    def test_s4_env_switch_off_restores_v21(self):
        """S4: ZF_APPROVAL_SCOPE_GATE=0 → 白名单高危也直接放行（回退 v2.1）"""
        orig = trm.get_registry
        self._patch_reg({'risk': 'high', 'rw': 'w'})
        try:
            os.environ['ZF_APPROVAL_SCOPE_GATE'] = '0'
            out = self.engine.execute_tool_calls(
                [_tc('run_code', {'code': 'echo hi'})], CTX)
            self.assertEqual(len(out), 1)
            self.assertTrue(out[0].get('_ok', True),
                            '开关关闭后白名单应放行: %r' % (out[0],))
        finally:
            os.environ.pop('ZF_APPROVAL_SCOPE_GATE', None)
            trm.get_registry = orig

    def test_s5_non_whitelisted_still_goes_approval(self):
        """S5: 非白名单工具 → 原有审批路径不受补丁影响（回归锚）"""
        ctx = {'_run_id': 'smoke-scope-1', '_approval_whitelist': []}
        out = self.engine.execute_tool_calls(
            [_tc('run_code', {'code': 'echo hi'})], ctx)
        self.assertEqual(len(out), 1)
        self.assertFalse(out[0].get('_ok', True))
        self.assertIn('审批拒绝', out[0].get('content', ''))


if __name__ == '__main__':
    unittest.main()
