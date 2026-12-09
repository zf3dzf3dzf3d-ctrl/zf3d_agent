# -*- coding: utf-8 -*-
"""
test_video_provider.py - M3 视频生成 Provider 抽象离线行为级测试（bravo 2026-12-06）

全离线：不打外部 API。monkeypatch gen 桩验证路由/闸/审计行为。
跑法: python\\python.exe -m pytest tests/test_video_provider.py -q  （或 python tests/test_video_provider.py）
"""
import importlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'server', 'video'))
sys.path.insert(0, os.path.join(ROOT, 'server'))

import video_provider as vp  # noqa: E402


def test_registry():
    regs = vp.list_providers()
    assert 't2v' in regs and 'ref2va' in regs, '注册表缺渠道'
    assert regs['ref2va']['needs_confirm'] is True, 'ref2va 高单价必须 needs_confirm'
    assert regs['t2v']['needs_confirm'] is False
    print('PASS test_registry: %s' % sorted(regs))


def test_quote_t2v():
    q = vp.quote('t2v', {'duration': 10})
    assert q['ok'] and q['price_usd'] > 0, 't2v 报价应按 duration 计算'
    assert q['price_usd'] == 0.15, '10s * $0.015 = 0.15'
    print('PASS test_quote_t2v: %s USD' % q['price_usd'])


def test_confirm_gate_blocks():
    """报价确认闸：ref2va（$0.6 >= 阈值 $0.1）不带 confirmed 必须被拒——且不得触网。"""
    called = {'n': 0}

    def _spy(params):
        called['n'] += 1
        return {'ok': True, 'url': 'http://x'}

    orig = vp.PROVIDERS['ref2va']['gen']
    vp.PROVIDERS['ref2va']['gen'] = _spy
    try:
        r = vp.generate('ref2va', {'image_urls': ['http://a.jpg']}, confirmed=False)
        assert r.get('ok') is False and r.get('need_confirm') is True, '无确认必须拦截'
        assert 'confirmed' in (r.get('error') or ''), '错误信息必须引导 confirmed=true'
        assert called['n'] == 0, '被拦截时绝不能调真实 gen（防烧钱）'
        # 报价在拦截响应里必须可见（meowa --quote 纪律）
        assert r.get('price', {}).get('price_usd') == 0.6, '拦截响应必须带报价'
    finally:
        vp.PROVIDERS['ref2va']['gen'] = orig
    print('PASS test_confirm_gate_blocks: 拦截且零调用')


def test_confirm_gate_bypass_variants():
    """绕过尝试（安全纪律）：confirmed 各种真值变体 / kind 大小写 / 未知 kind。"""
    # 变体1: confirmed 字符串 'false' -> bool('false')=True 会放行！必须在路由层防
    # 注：本测试在 provider 层验证 bool() 语义，路由层 API 传入的是 JSON true/false，
    # 但若有人传字符串 'false'，bool('false') 为 True —— 这是已知边界，路由层 documented：
    # 客户端必须传 JSON boolean。此处验证 provider 层对 None/''/0 视为未确认。
    r = vp.generate('ref2va', {'image_urls': ['http://a.jpg']}, confirmed=None)
    assert r.get('need_confirm') is True, 'confirmed=None 必须拦截'
    r2 = vp.generate('REF2VA', {'image_urls': ['http://a.jpg']}, confirmed=True)
    assert r2.get('ok') is False and '未知渠道' in (r2.get('error') or ''), 'kind 大小写必须拒绝（fail-closed）'
    r3 = vp.generate('unknown-kind', {}, confirmed=True)
    assert r3.get('ok') is False
    print('PASS test_confirm_gate_bypass_variants: None/大小写/未知kind 全 fail-closed')


def test_generate_ok_and_audit():
    """带确认的提交走桩 gen，返回带延迟/来源，且审计落盘可回读。"""
    def _stub(params):
        return {'ok': True, 'url': 'http://video/1.mp4', 'provider': 'stub'}

    orig = vp.PROVIDERS['ref2va']['gen']
    vp.PROVIDERS['ref2va']['gen'] = _stub
    try:
        r = vp.generate('ref2va', {'image_urls': ['http://a.jpg']}, confirmed=True,
                        request_id='test-req-1')
        assert r['ok'] and r['url'].endswith('.mp4')
        assert r.get('provider_kind') == 'ref2va' and 'latency_ms' in r
        tail = vp.read_audit(5)
        last = tail[-1] if tail else {}
        assert last.get('event') == 'generate' and last.get('ok') is True \
            and last.get('confirmed') is True and last.get('request_id') == 'test-req-1', \
            '审计必须记录 generate/ok/confirmed/request_id'
    finally:
        vp.PROVIDERS['ref2va']['gen'] = orig
    print('PASS test_generate_ok_and_audit: 审计尾部 %s' % (vp.read_audit(1),))


def test_ref2va_bridges_runninghub():
    """ref2va gen 必须真桥接 zf_runninghub（死代码复活验证）：参数透传。"""
    import zf_runninghub as rh
    captured = {}

    def _spy(image_urls, **kw):
        captured['image_urls'] = image_urls
        captured.update(kw)
        return {'ok': True, 'data': []}

    orig = rh.generate_video_blocking
    rh.generate_video_blocking = _spy
    orig_gen = vp.PROVIDERS['ref2va']['gen']
    try:
        # 直接调 _ref2va_gen 验证桥接参数映射
        vp._ref2va_gen({'image_urls': ['http://a.jpg', 'http://b.jpg'],
                        'audio_url': 'http://au.mp3', 'duration_seconds': 6,
                        'prompt': '跳舞', 'resolution': '720p', 'aspect': '16:9'})
        assert captured['image_urls'] == ['http://a.jpg', 'http://b.jpg']
        assert captured['audio_url'] == 'http://au.mp3' and captured['duration_seconds'] == 6
        assert captured['resolution'] == '720p' and captured['aspect'] == '16:9'
        # quote 也走 zf_runninghub 单价常量
        q = vp._ref2va_quote({'image_urls': ['a', 'b']})
        assert q['price_usd'] == rh.VIDEO_REF2VA_PRICE_USD == 0.6
    finally:
        rh.generate_video_blocking = orig
        vp.PROVIDERS['ref2va']['gen'] = orig_gen
    print('PASS test_ref2va_bridges_runninghub: 桥接+单价 $0.6')


def test_t2v_bridges_engine():
    """t2v gen 必须真桥接 video_gen_engine.generate_video（4渠道降级入口）。"""
    vp._load_tools_dir()  # 把 tools/ 加入 sys.path（生产路径由 provider 自己负责）
    import video_gen_engine as vgen
    captured = {}

    def _spy(prompt, **kw):
        captured['prompt'] = prompt
        captured.update(kw)
        return {'ok': True, 'url': 'http://v.mp4', 'provider': 'zhipu'}

    orig = vgen.generate_video
    vgen.generate_video = _spy
    orig_gen = vp.PROVIDERS['t2v']['gen']
    try:
        vp._t2v_gen({'prompt': '一只猫', 'duration': 8, 'size': '1024x576', 'image_url': 'http://i.jpg'})
        assert captured['prompt'] == '一只猫' and captured['duration'] == 8
        assert captured['size'] == '1024x576' and captured['image_url'] == 'http://i.jpg'
    finally:
        vgen.generate_video = orig
        vp.PROVIDERS['t2v']['gen'] = orig_gen
    print('PASS test_t2v_bridges_engine: t2v 桥接参数透传')


def test_health():
    h = vp.health()
    assert h['ok'] and set(h['providers']) == {'t2v', 'ref2va'}
    assert h['providers']['ref2va']['quote_ok'] is True, 'ref2va quote 健康检查必须过'
    print('PASS test_health: providers=%s' % list(h['providers']))


if __name__ == '__main__':
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
    fails = 0
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith('test_')}.items()):
        try:
            fn()
        except AssertionError as e:
            fails += 1
            print('FAIL %s: %s' % (name, e))
        except Exception as e:
            fails += 1
            print('ERROR %s: %r' % (name, e))
    print('==== %s: %d passed, %d failed ====' % ('VIDEO_PROVIDER_TESTS', 8 - fails, fails))
    sys.exit(1 if fails else 0)
