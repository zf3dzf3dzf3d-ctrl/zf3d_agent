# -*- coding: utf-8 -*-
"""M2 TTS failover 回归测试（离线、无网络依赖）。

覆盖：provider 注册表、FAILOVER 链常量、chain(prefer) 插队/去重/不可用过滤、
停止令牌透传。网络合成路径由手工 E2E 验收（见 public/项目记录/第10组-M2-*.md）。

运行：python tests/test_tts_failover.py   （退出码 0=全过）
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'server'))

from tts_stream import providers
from tts_stream.providers import BaseProvider, register


class _Up(BaseProvider):
    """恒可用假 provider（测插队）。"""
    name = 'testup'

    def available(self):
        return True


class _Down(BaseProvider):
    """恒不可用假 provider（测过滤）。"""
    name = 'testdown'

    def available(self):
        return False


def test_failover_order():
    assert providers.FAILOVER == ('volc', 'edge', 'null'), providers.FAILOVER


def test_registry_builtin():
    names = set(providers.names())
    assert {'volc', 'edge', 'null'} <= names, names


def test_edge_available():
    p = providers.get('edge')
    assert p is not None, 'edge provider 未注册'
    assert p.available(), 'edge-tts 模块不可导入（requirements 未装？）'


def test_chain_degrade_without_key():
    """无 volc key 环境（CI/本机默认）：chain 应正确降级，edge 必在链中。"""
    chain = [p.name for p in providers.chain()]
    assert 'edge' in chain, chain
    for i, nm in enumerate(chain):
        if nm == 'edge':
            break
    else:
        assert False, 'edge 不在链中'


def test_chain_prefer_insert_and_dedup():
    register(_Up())
    chain = [p.name for p in providers.chain(prefer='testup')]
    assert chain[0] == 'testup', chain
    assert chain.count('testup') == 1, 'prefer 去重失败: %s' % chain
    assert 'edge' in chain, '链尾兜底丢失: %s' % chain


def test_chain_unavailable_prefer_filtered():
    register(_Down())
    chain = [p.name for p in providers.chain(prefer='testdown')]
    assert 'testdown' not in chain, chain


def test_chain_explicit_name_get():
    p = providers.get('edge')
    assert p is not None and p.name == 'edge'
    assert providers.get('nonexistent__x') is None


def test_stop_requested_default_false():
    """队列未消费时停止令牌应为 False（供 provider 生成器自查）。"""
    assert providers.stop_requested() is False


def main():
    tests = [(k, v) for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    failed = []
    for name, fn in tests:
        try:
            fn()
            print('PASS: %s' % name)
        except AssertionError as e:
            print('FAIL: %s -> %s' % (name, e))
            failed.append(name)
    print('SUMMARY: %d/%d PASS' % (len(tests) - len(failed), len(tests)))
    return 0 if not failed else 1


if __name__ == '__main__':
    sys.exit(main())
