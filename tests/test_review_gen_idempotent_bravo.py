# -*- coding: utf-8 -*-
"""
缺陷#11 回归测试（bravo 值守轮 2026-12-02）：审票幂等键不分交付物代次。
真实事故（git cd181ff3 三次复现）：被审人修复后交新交付，同伴对新交付投的新票
被上一任务的旧票吞掉（服务端返回 idempotent:true、prev_ts=旧任务票），
新票计不进 done 门禁、被审人干等无法收口。
修复：幂等键升维——票上记录交付代次锚 gen_done_at（被审人每次「新结论 done」刷新，
复活/纯重复 done 不刷新），仅当「票上锚==被审人当前锚」才视为同一交付重复票吞掉。

独立脚本风格（与 tests/test_collab_channel.py 一致），手动跑：
    python tests/test_review_gen_idempotent_bravo.py
全绿输出 ALL_PASS 并退出码 0。
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                'plugins', 'route.collab'))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_TEST_TMP = tempfile.mkdtemp(prefix='zf_cc_test_')
os.environ['ZF_CC_TEST_ARCHIVE_DIR'] = _TEST_TMP  # 测试隔离钩子：档案+STATE_FP 全落临时目录

import collab_channel as cc  # noqa: E402

PASS = []


def check(name, cond):
    if not cond:
        print('FAIL: %s' % name)
        sys.exit(1)
    PASS.append(name)
    print('PASS: %s' % name)


def main():
    tmp = tempfile.mkdtemp(prefix='collab_ut11_')
    cc.ARCHIVE_DIR = tmp
    cc.enable()

    snap = cc.create_team('ut11', task='缺陷#11 回归：审票幂等吞新票',
                          members=[{'codename': 'alpha', 'chat_id': 'box-a'},
                                   {'codename': 'bravo', 'chat_id': 'box-b'}])
    check('建组: alpha+bravo', set(snap['members']) == {'alpha', 'bravo'})

    # ===== 轮1：正常交付流 =====
    # alpha 首票（此时 bravo 尚未 done，锚=None，票上 gen_done_at=None）
    r1 = cc.review('ut11', 'alpha', 'bravo', 'pass', text='交付A 审过')
    check('轮1: alpha 首票落档', r1.get('ok') and not r1.get('idempotent'))
    # bravo 新结论 done → 记个人代次锚
    cc.done('ut11', 'bravo', '交付A：xxx 完成')
    bravo = cc.team_snapshot('ut11')['members']['bravo']
    a1 = bravo.get('_gen_done_at')
    check('轮1: done 记代次锚', a1 is not None)

    # done 后 alpha 重复同向票（锚 None→tsA 变化）→ 属锚变化，落新票（覆盖），不吞
    r2 = cc.review('ut11', 'alpha', 'bravo', 'pass', text='交付A 再审一遍')
    check('轮1: done 后同向票=锚变化落新票', r2.get('ok') and not r2.get('idempotent'))
    # 同一轮再重复（锚 tsA==tsA）→ 幂等吞（防刷语义保留）
    r3 = cc.review('ut11', 'alpha', 'bravo', 'pass', text='交付A 又投一遍')
    check('轮1: 同交付重复票仍被幂等吞（防刷保留）',
          r3.get('ok') and r3.get('idempotent') is True and r3.get('prev_ts') is not None)

    # ===== 轮2：缺陷#11 主场景——新交付的新票不得被旧票吞 =====
    # 修复前：这里返回 idempotent:true、prev_ts=轮1旧票，新票计不进
    cc.done('ut11', 'bravo', '交付B：按审核意见修复后再交，结论不同')
    bravo = cc.team_snapshot('ut11')['members']['bravo']
    a2 = bravo.get('_gen_done_at')
    check('轮2: 新 done 刷新锚', a2 is not None and a2 != a1)
    r4 = cc.review('ut11', 'alpha', 'bravo', 'pass', text='交付B 新票')
    check('轮2:【缺陷#11 主断言】新交付的新票正常落档不吞',
          r4.get('ok') and not r4.get('idempotent'))
    tick = cc.team_snapshot('ut11')['review_log']['alpha']['bravo']
    check('轮2: 票上新锚已记录', tick.get('gen_done_at') == a2 and tick.get('ts') > 0)
    # 轮2 同交付重复票 → 照旧吞
    r5 = cc.review('ut11', 'alpha', 'bravo', 'pass', text='交付B 又投')
    check('轮2: 新交付的重复票仍被幂等吞', r5.get('idempotent') is True)

    # ===== 改判语义不受影响：fail→pass 属 verdict 变化，正常覆盖 =====
    rf = cc.review('ut11', 'alpha', 'bravo', 'fail', text='打回：有问题')
    check('改判: fail 落档', rf.get('ok') and not rf.get('idempotent'))
    rp = cc.review('ut11', 'alpha', 'bravo', 'pass', text='修复后通过')
    check('改判: fail→pass 正常覆盖不吞', rp.get('ok') and not rp.get('idempotent'))

    # ===== 轮3：组复活跨代——复活清锚后新票不吞（跨任务代次根治） =====
    cc.review('ut11', 'bravo', 'alpha', 'pass', text='alpha 的活也过了')  # 让 alpha 能 done
    cc.done('ut11', 'alpha', 'alpha 交付：xxx')
    w = cc.wakeup('ut11', 'alpha')  # 全员 done → 复活：代次+1、全员锚清空
    with cc._lock:
        _gen = cc.teams['ut11'].get('_deliver_gen')
    check('复活: revived 且代次+1', w.get('revived') is True and _gen == 1)
    check('复活: 全员锚清空',
          all(m.get('_gen_done_at') is None
              for m in cc.team_snapshot('ut11')['members'].values()))
    # 【v41 对齐 2026-12-03 charlie 席】v41 多数决语义：复活前旧票=陈票不计多数（1 人组
    # needed=1），done 前需 alpha 复活后预审票（走 v41a 预审期 None==None 等值路径）过门禁；
    # 下方 r6 仍是「跨代新票不吞」主断言（done 刷锚 None→tsC，新票不吞）。
    cc.review('ut11', 'alpha', 'bravo', 'pass', text='交付C 复活后预审票')
    cc.done('ut11', 'bravo', '交付C：复活后新一轮结论')
    a3 = cc.team_snapshot('ut11')['members']['bravo'].get('_gen_done_at')
    check('复活: 新轮 done 重新记锚', a3 is not None)
    r6 = cc.review('ut11', 'alpha', 'bravo', 'pass', text='交付C 复活后新票')
    check('复活: 跨代新票不吞【缺陷#11 跨代断言】',
          r6.get('ok') and not r6.get('idempotent'))

    # ===== 兼容性：旧格式票（无 gen_done_at 字段）不炸 =====
    # 模拟重启恢复的旧账本票：票上无锚字段（None），被审人当前锚 a3 → 不匹配 → 落新票，不抛异常
    with cc._lock:
        cc.teams['ut11']['review_log']['alpha']['bravo'].pop('gen_done_at')
    r7 = cc.review('ut11', 'alpha', 'bravo', 'pass', text='旧格式票后重投')
    check('兼容: 旧格式票(无锚字段)不炸且正常落票', r7.get('ok') is True)

    # ===== 零残留收尾 =====
    cc.purge_all_teams()
    check('零残留: 注册表清空', cc.team_snapshot('ut11') is None)
    cc.disable()

    print('ALL_PASS (%d checks)' % len(PASS))


if __name__ == '__main__':
    main()
