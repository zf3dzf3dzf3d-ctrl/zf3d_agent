# -*- coding: utf-8 -*-
"""
死信根治单测（charlie 2026-11-28，修「救援消息投给已删窗→死信积压」）：
1) collab_channel._chat_alive：无 DB 环境（查询失败）放行 True（宁可误投不可误杀）
2) join_team 带正确 token 恢复 + 旧窗已删 → 自动解绑置空（死信根源切除）
3) 防顶替防线不松动：伪造 token 仍被拒（PermissionError）
4) watchdog._nudge：目标窗已死 → 拒投返回 False，不触碰 DB
5) watchdog._purge_dead_queue：无 DB 环境降级不炸（except 吞掉）
独立脚本风格（对齐 tests/test_collab_channel.py），手动跑：
    py tests/test_collab_deadletter.py
全绿输出 ALL_PASS 并退出码 0。
"""
import os
import sys
import importlib.util
import shutil
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'plugins', 'route.collab'))   # 被测通道
sys.path.insert(0, ROOT)                                            # 项目根

_TMP = tempfile.mkdtemp(prefix='zf_deadletter_ut_')   # 每次唯一目录：防上次失败残留 STATE 污染本次（首跑实踩）
os.environ['ZF_CC_TEST_ARCHIVE_DIR'] = _TMP   # 测试隔离钩子：档案落临时目录，不碰真实协作档案

import collab_channel as cc  # noqa: E402

PASS = []


def check(name, cond):
    if not cond:
        print('FAIL: %s' % name)
        sys.exit(1)
    PASS.append(name)
    print('PASS: %s' % name)


def main():
    cc.enable()

    # ---------- 1) _chat_alive 放行语义 ----------
    check('chat_alive: 无DB环境查询失败放行True（fail-open）',
          cc._chat_alive('whatever-id') is True)

    # ---------- 2) join 恢复 + 死窗解绑 ----------
    # 真实流程模拟：建组 → alpha 首 join（此时签发耳令牌）→ 模拟窗侧 bind 到窗 cb_dead_x
    # → 该窗被用户删除 → alpha 重启后带 token join 恢复 → 应自动解绑死窗
    cc.create_team('dl1', task='死信单测', members=[])
    r1 = cc.join_team('dl1', 'alpha')
    tok = str(r1.get('token') or '')
    check('setup: alpha 首 join 签发耳令牌', bool(tok))
    with cc._lock:
        cc.teams['dl1']['members']['alpha']['chat_id'] = 'cb_dead_x'
    check('setup: chat_id 绑在(模拟)死窗上',
          cc.teams['dl1']['members']['alpha'].get('chat_id') == 'cb_dead_x')

    cc._chat_alive = lambda cid: False   # monkeypatch：模拟所有窗已被删
    r = cc.join_team('dl1', 'alpha', rejoin_token=tok)
    check('join恢复: ok 且 token 复用', r.get('ok') is True and r.get('token') == tok)
    with cc._lock:
        cid1 = (cc.teams['dl1']['members']['alpha'] or {}).get('chat_id')
    check('join恢复: 死窗已解绑置空（死信根源切除）', cid1 == '')

    # ---------- 3) 防顶替防线不松动 ----------
    try:
        cc.join_team('dl1', 'alpha', rejoin_token='fake-token')
        check('防顶替: 伪造token仍被拒', False)
    except PermissionError:
        check('防顶替: 伪造token仍被拒', True)

    # ---------- 4) watchdog._nudge 死窗拒投 ----------
    spec = importlib.util.spec_from_file_location(
        'wd', os.path.join(ROOT, 'plugins', 'collab-watchdog', 'main.py'))
    wd = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(wd)

    class _Log:
        def info(self, *a):
            pass

        def error(self, *a):
            pass

    class _Ctx:
        log = _Log()

    wd._chat_alive = lambda cid: False   # monkeypatch：目标窗已死
    ok = wd._nudge(_Ctx(), None, 'dl1', 'alpha', 'cb_dead_x', 700)
    check('nudge: 死窗拒投返回False（不触DB不产生死信）', ok is False)

    # ---------- 5) _purge_dead_queue 无DB环境降级 ----------
    try:
        wd._purge_dead_queue(_Ctx())
        check('purge: 无DB环境except降级不炸', True)
    except Exception as e:  # noqa: BLE001
        check('purge: 无DB环境except降级不炸（炸了 %r）' % e, False)

    # ---------- 清理 ----------
    try:
        cc.disable()   # 对齐旧测试零残留语义
    except Exception:
        pass
    print('ALL_PASS (%d checks)' % len(PASS))


if __name__ == '__main__':
    main()
