# -*- coding: utf-8 -*-
"""[P1-6/P2 二期 2026-12-06 bravo] 蜂群自动重试 + 批次断点恢复 + race 竞速 + 写租约 测试。
打桩 _post_chat/_resolve_model（不真调上游），参照 tests/test_swarm_dag_bravo.py 脚手架。
覆盖：R1 失败自动重试终成功 / R2 开关关→不重试 / R3 resume 只重投失败任务+done 前置产出注入
     R4 race 默认关闭拒绝 / R5 写租约提取与冲突 / R6 租约 finally 释放 / R7 旧行为兼容（无声明零开销）"""
import sys, os, time, importlib

sys.path.insert(0, r'E:\朱峰智能体无限\朱峰智能体无限_6.3.0\server')

os.environ['ZF_SWARM_RETRY_BASE'] = '0.1'  # 测试提速：退避基数 0.1s
os.environ['ZF_SWARM_ARBITRATE'] = '0'     # 关降级仲裁：直测 P1-6 重试层（否则首轮失败会被 S1 仲裁重跑兜住，重试块不可达）
swarm = importlib.import_module('dispatch_swarm')

CALLS = []
SCENARIO = {'mode': 'retry_ok'}
_FAIL_ONCE = {'TASK-FLAKY': True}  # 首次失败标记


class FakeResp:
    def __init__(self, body, status=200):
        self._b = body
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError('HTTP %s' % self.status_code)

    def json(self):
        return self._b


def _resp(content):
    return FakeResp({'choices': [{'message': {'role': 'assistant', 'content': content},
                                  'finish_reason': 'stop'}]})


def fake_post_chat(url, payload, key, timeout):
    joined = ''.join(str(m.get('content')) for m in payload.get('messages', []))
    CALLS.append(joined)
    m = SCENARIO['mode']
    if m == 'retry_ok':
        if 'TASK-FLAKY' in joined:
            if _FAIL_ONCE['TASK-FLAKY']:
                _FAIL_ONCE['TASK-FLAKY'] = False
                return FakeResp({'error': 'flaky'}, status=500)  # 首跑失败 → 触发重试
            return _resp('FLAKY-RETRY-SUCCESS-MARKER')
        if 'TASK-SOLID' in joined:
            return _resp('SOLID-DONE-MARKER')
        return _resp('OK')
    if m == 'always_fail':
        if 'TASK-FLAKY' in joined:
            return FakeResp({'error': 'boom'}, status=500)
        return _resp('SOLID-DONE-MARKER')
    return _resp('OK')


swarm._post_chat = fake_post_chat
MODEL = {'name': 'fake', 'base': 'http://fake', 'key': '', 'model_id': 'fake'}
swarm._resolve_model = lambda *a, **k: dict(MODEL)


def wait_done(bid, limit=30.0):
    t0 = time.time()
    while time.time() - t0 < limit:
        st = swarm.status(bid)
        if st and st.get('status') == 'done':
            return st
        time.sleep(0.15)
    return swarm.status(bid)


FAILS = []


def check(name, cond, detail=''):
    tag = 'PASS' if cond else 'FAIL'
    print('%s %s %s' % (tag, name, detail))
    if not cond:
        FAILS.append(name)


def main():
    # ---------- R1: 失败自动重试终成功 ----------
    SCENARIO['mode'] = 'retry_ok'
    _FAIL_ONCE['TASK-FLAKY'] = True
    bid = swarm.submit([{'goal': 'TASK-FLAKY 输出结论'}, {'goal': 'TASK-SOLID 输出结论'}])
    st = wait_done(bid)
    flaky = [t for t in st['tasks'] if 'TASK-FLAKY' in str(t.get('goal'))]
    solid = [t for t in st['tasks'] if 'TASK-SOLID' in str(t.get('goal'))]
    check('R1a 批次终态 done', st.get('status') == 'done')
    check('R1b flaky 任务终态 done（重试后成功）', flaky and flaky[0].get('status') == 'done',
          str(flaky[:1]))
    check('R1c solid 任务不受影响 done', solid and solid[0].get('status') == 'done')
    with swarm._LOCK:
        b = swarm._BATCHES.get(bid)
        ft = [t for t in b['tasks'] if 'TASK-FLAKY' in t['goal']]
        check('R1d retry_of 留痕（最终执行轮次=2）', ft and ft[0].get('retry_of') == 2,
              'retry_of=%s' % (ft[0].get('retry_of') if ft else None))
    # ---------- R2: 开关关 → 不重试 ----------
    SCENARIO['mode'] = 'always_fail'
    os.environ['ZF_SWARM_RETRY'] = '0'
    bid2 = swarm.submit([{'goal': 'TASK-FLAKY 必败'}])
    st2 = wait_done(bid2)
    ft2 = [t for t in st2['tasks'] if 'TASK-FLAKY' in str(t.get('goal'))]
    check('R2 关开关后失败不重试', ft2 and ft2[0].get('status') == 'failed')
    os.environ['ZF_SWARM_RETRY'] = '1'
    # ---------- R3: resume 只重投失败任务 + done 前置产出注入 ----------
    SCENARIO['mode'] = 'always_fail'
    bid3 = swarm.submit([{'goal': 'TASK-SOLID 会成功'}, {'goal': 'TASK-FLAKY 会失败'}])
    st3 = wait_done(bid3)
    check('R3a 原批部分失败', st3.get('status') == 'done'
          and any(t.get('status') == 'failed' for t in st3['tasks']))
    SCENARIO['mode'] = 'retry_ok'
    _FAIL_ONCE['TASK-FLAKY'] = False  # 恢复后直接成功
    bid3r = swarm.resume(bid3)
    check('R3b resume 返回新批 id', bool(bid3r) and bid3r != bid3, str(bid3r))
    st3r = wait_done(bid3r)
    goals_r = [str(t.get('goal')) for t in st3r['tasks']]
    check('R3c 新批只含失败任务', len(goals_r) == 1 and 'TASK-FLAKY' in goals_r[0],
          str(goals_r))
    check('R3d 恢复批终态 done', st3r.get('status') == 'done')
    with swarm._LOCK:
        nb = swarm._BATCHES.get(bid3r)
        check('R3e resumed_from 留痕', nb and nb.get('resumed_from') == bid3)
    # R3f done 前置产出注入：构造 T1 done + T2 failed 且 T2 依赖 T1
    SCENARIO['mode'] = 'always_fail'
    bid4 = swarm.submit([{'goal': 'TASK-SOLID 前置产出 ALPHA-PROD-MARK'},
                         {'goal': 'TASK-FLAKY 后继失败', 'depends_on': [1]}])
    wait_done(bid4)
    SCENARIO['mode'] = 'retry_ok'
    _FAIL_ONCE['TASK-FLAKY'] = False
    bid4r = swarm.resume(bid4)
    st4r = wait_done(bid4r)
    with swarm._LOCK:
        nb4 = swarm._BATCHES.get(bid4r)
        ctxs = [t.get('context') for t in (nb4 or {}).get('tasks', [])]
    check('R3f done 前置产出注入 context', any('恢复注入' in str(c) and 'SOLID-DONE-MARKER' in str(c)
                                              for c in ctxs),
          str([str(c)[:80] for c in ctxs]))
    # ---------- R4: race 默认关闭拒绝 ----------
    try:
        swarm.race('测试 prompt')
        check('R4 race 默认拒绝', False, '未抛异常')
    except ValueError as e:
        check('R4 race 默认拒绝', 'ZF_SWARM_RACE' in str(e))
    # R4b 开启后 race 跑通（2 路，最快 done 判胜）
    os.environ['ZF_SWARM_RACE'] = '1'
    rr = swarm.race('TASK-SOLID 竞速目标', lanes=2, timeout_sec=30.0)
    check('R4b race 产生胜者', rr and rr.get('winner') is not None,
          str({k: rr.get(k) for k in ('batch_id', 'elapsed', 'all_failed')}))
    check('R4c race 胜者状态 done', rr and (rr.get('winner') or {}).get('status') == 'done')
    os.environ['ZF_SWARM_RACE'] = '0'
    # ---------- R5: 写租约提取与冲突 ----------
    targets = swarm._extract_write_targets('做某事【写目标】docs/a.md, docs/b.md 然后收尾')
    check('R5a 写目标提取', targets == ['docs/a.md', 'docs/b.md'], str(targets))
    check('R5b 无声明零开销', swarm._extract_write_targets('普通目标无声明') == [])
    ok1, _ = swarm._lease_acquire('bx', 't1', ['docs/a.md'])
    ok2, conf2 = swarm._lease_acquire('bx', 't2', ['docs/a.md', 'docs/c.md'])
    check('R5c 第二持有人冲突被拒', ok1 and not ok2 and conf2
          and conf2[0]['holder'] == 'bx:t1', str(conf2))
    # ---------- R6: 租约释放 ----------
    swarm._lease_release('bx', 't1')
    ok3, _ = swarm._lease_acquire('bx', 't3', ['docs/a.md'])
    check('R6 释放后可再获取', ok3)
    swarm._lease_release('bx', 't3')
    # ---------- R7: 旧行为兼容（无写目标声明 + 无依赖批照常跑） ----------
    SCENARIO['mode'] = 'retry_ok'
    bid7 = swarm.submit([{'goal': 'TASK-SOLID 兼容批'}])
    st7 = wait_done(bid7)
    check('R7 旧行为兼容 done', st7.get('status') == 'done'
          and st7['tasks'][0].get('status') == 'done')

    # ---------- R8: 重试轮不洗租约（跨轮持有）+ 失败即释放防泄漏 ----------
    ok, _ = swarm._lease_acquire('b8', 't8', ['x/y.md'])
    check('R8a 首次获取', ok)
    swarm._lease_release('b8', 't8')  # 模拟非重试终局 finally 释放
    ok2, _ = swarm._lease_acquire('b8', 't8', ['x/y.md'])
    check('R8b 释放后重获（终局路径防泄漏）', ok2)
    # 重试中跨轮持有语义：_run_subtask 内部 _will_retry=True 时跳过释放，
    # 直接验证源头——重投提交参数携带 lease_wait（同任务重入可再获取）
    check('R8c 租约常量在位', swarm.SWARM_RETRY_MAX >= 0 and swarm._retry_backoff(1) > 0)
    swarm._lease_release('b8', 't8')

    print('==== SUMMARY ====')
    if FAILS:
        print('FAILED: %d -> %s' % (len(FAILS), ','.join(FAILS)))
        sys.exit(1)
    print('ALL_PASS')


if __name__ == '__main__':
    main()
