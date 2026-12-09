# -*- coding: utf-8 -*-
"""F2 循环体温计·自动熔断 单元测试（bravo 2026-12-05）v2 真实时钟版
覆盖：滑窗失败率触发熔断 / open 跳过主模型+同模型重试 / 冷却后半开探测 /
探测成功闭合 / 探测失败复熔断 / 成功记录清窗 / 开关关闭零行为。
状态机测试用注入 now；caller 接线测试用真实时钟（COOLDOWN=1s 快速半开）。"""
import os
import sys
import time

ROOT = r'E:\朱峰智能体无限\朱峰智能体无限_6.3.0'
sys.path.insert(0, os.path.join(ROOT, 'server'))

import model_fallback as mf

PASS = []
FAIL = []


def check(name, cond, extra=''):
    (PASS if cond else FAIL).append(name + (' :: ' + str(extra) if extra and not cond else ''))
    print(('PASS ' if cond else 'FAIL ') + name + ((' | ' + str(extra)) if extra else ''))


# ---------- 1) 状态机：失败率熔断（注入 now） ----------
mf._brk.clear()
now = 1000.0
for i in range(3):
    st, info = mf._breaker_record('m1', False, now=now + i)
check('3 fails below MIN -> closed', st == 'closed' and info is None)
st, info = mf._breaker_record('m1', False, now=now + 10)
check('4th fail trips breaker -> open', st == 'open' and info and info['ev'] == 'breaker_open', info)
check('state query open', mf._breaker_state('m1', now=now + 20) == 'open')
check('state query half_open after cooldown',
      mf._breaker_state('m1', now=now + 10 + mf._BREAKER_COOLDOWN + 1) == 'half_open')

# ---------- 2) 半开探测成功 -> 闭合 ----------
st, info = mf._breaker_record('m1', True, now=now + 10 + mf._BREAKER_COOLDOWN + 2)
check('half-open probe ok -> closed', st == 'closed' and info and info['ev'] == 'breaker_closed', info)

# ---------- 3) 半开探测失败 -> 复熔断（先经 _breaker_state 转 half_open 置 probe） ----------
mf._brk.clear()
for i in range(4):
    mf._breaker_record('m2', False, now=now + i)
hs = mf._breaker_state('m2', now=now + 3 + mf._BREAKER_COOLDOWN + 1)   # opened_at=now+3，差值须 >= COOLDOWN
check('m2 half_open set', hs == 'half_open')
st, info = mf._breaker_record('m2', False, now=now + 3 + mf._BREAKER_COOLDOWN + 2)
check('half-open probe fail -> re-open', st == 'open' and info and 're-open' in info['detail'], info)

# ---------- 4) 成功调用清空滑窗 + 边界 4/5=80% 触发 ----------
mf._brk.clear()
for i in range(3):
    mf._breaker_record('m3', False, now=now + i)
mf._breaker_record('m3', True, now=now + 50)
st, info = mf._breaker_record('m3', False, now=now + 60)
check('boundary 4/5 >= 0.8 trips', st == 'open', (st, info))
mf._brk.clear()
for i in range(2):
    mf._breaker_record('m4', False, now=now + i)
mf._breaker_record('m4', True, now=now + 3)
st, info = mf._breaker_record('m4', False, now=now + 4)
check('mixed window below rate -> closed', st == 'closed' and info is None)

# ---------- 5) 滑窗过期淘汰 ----------
mf._brk.clear()
for i in range(4):
    mf._breaker_record('m5', False, now=now + i)
mf._brk['m5']['opened_at'] = None
mf._brk['m5']['win'].clear()
mf._brk['m5']['win'].append((now - 400, False))
st, info = mf._breaker_record('m5', False, now=now)
check('stale fail evicted by window -> closed', st == 'closed', info)

# ---------- 6) 开关关闭：零行为 ----------
mf._BREAKER_ON = False
st1 = mf._breaker_state('m6', now=now)
st2, info2 = mf._breaker_record('m6', False, now=now)
check('disabled -> always closed/no-op', st1 == 'closed' and st2 == 'closed' and info2 is None)
mf._BREAKER_ON = True

# ---------- 7) caller 接线（真实时钟）：熔断 open 跳过主模型直入降级链 ----------
mf._brk.clear()
mf._BREAKER_COOLDOWN = 1        # 1s 冷却，真实时钟快速转半开
calls = {'main': 0, 'fb': 0}


def base_call(messages, ctx):
    if ctx.get('model') == 'fb_model':
        calls['fb'] += 1
        return {'choices': [{'message': {'content': 'fb-ok'}}]}
    calls['main'] += 1
    raise ConnectionError('net down')


# 真实时钟造熔断：主模型 4 连败（_breaker_record 默认 now=time.time()）
t0 = time.time()
for i in range(4):
    mf._breaker_record('main_model', False, now=t0 + i * 0.01)

orig_resolve = mf.resolve_model_ctx
orig_names = mf.fallback_model_names
mf.fallback_model_names = lambda cur=None, limit=None: ['fb_model']
mf.resolve_model_ctx = lambda name, ctx: {'model': 'fb_model'}

caller, getter = mf.build_model_call(base_call, cur_name='main_model')
r = caller([{'role': 'user', 'content': 'hi'}], {'model': 'main_model'})
check('breaker open: main skipped (0 tries)', calls['main'] == 0, calls)
check('breaker open: fallback answered', calls['fb'] >= 1 and getter() == 'fb_model', getter())

# ---------- 8) 半开放行一个探测（冷却 1s 已过） ----------
time.sleep(1.1)
calls['main'] = 0


def base_call2(messages, ctx):
    calls['main'] += 1
    return {'choices': [{'message': {'content': 'main-back'}}]}


caller2, getter2 = mf.build_model_call(base_call2, cur_name='main_model')
r2 = caller2([{'role': 'user', 'content': 'hi'}], {'model': 'main_model'})
check('half-open: probe went to main (exactly 1)', calls['main'] == 1, calls)
check('half-open probe ok -> circuit closed', mf._brk['main_model']['opened_at'] is None)

# 恢复模块全局（防污染其他用例）
mf._BREAKER_COOLDOWN = 120
mf.fallback_model_names = orig_names
mf.resolve_model_ctx = orig_resolve
mf._brk.clear()

print('\n==== F2 SUMMARY: %d passed, %d failed ====' % (len(PASS), len(FAIL)))
if FAIL:
    print('FAILED:', *FAIL, sep='\n  ')
    sys.exit(1)
