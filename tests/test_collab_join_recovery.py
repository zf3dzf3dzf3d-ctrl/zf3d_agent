# -*- coding: utf-8 -*-
"""
join 同窗重启死锁根治单测（echo 2026-12-04）：
背景：同窗重启后上下文压缩把协议头（含耳令牌）压掉 → join 提示「带 token 重试」
物理上不可能完成，成员被永久锁在自己代号外（echo 实录）。修复：join_team 新增
「调用方 chat_id 与槽绑定 id 一致且窗活 → 判定同一物理窗，复用旧令牌放行」分支。
验证四场景：
1) 同 chat_id + 活窗 + 无 token → 放行且令牌复用（核心修复场景）
2) 异 chat_id（冒名窗）+ 无 token → 仍被拒（防串号防线不松动）
3) 同 chat_id + 窗已死 → 放行 + 死窗解绑置空（死信根治语义对齐）
4) 异 chat_id 碰死绑槽 + 无 token → 仍被拒
独立脚本风格（对齐 tests/test_collab_deadletter.py），手动跑：
    py tests/test_collab_join_recovery.py
全绿输出 ALL_PASS 并退出码 0。
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'plugins', 'route.collab'))   # 被测通道
sys.path.insert(0, ROOT)                                            # 项目根

_TMP = tempfile.mkdtemp(prefix='zf_joinrec_ut_')   # 每次唯一目录：防残留 STATE 污染
os.environ['ZF_CC_TEST_ARCHIVE_DIR'] = _TMP        # 测试隔离钩子：档案落临时目录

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
    cc.create_team('jr1', task='同窗恢复单测', members=[])
    r1 = cc.join_team('jr1', 'alpha')
    tok = str(r1.get('token') or '')
    check('setup: alpha 首 join 签发耳令牌', bool(tok))

    # ---------- 场景1：同 chat_id + 活窗 + 无 token → 放行复用 ----------
    with cc._lock:
        cc.teams['jr1']['members']['alpha']['chat_id'] = 'cb_live_1'
    cc._chat_alive = lambda cid: cid == 'cb_live_1'   # 只有 cb_live_1 是活窗
    r2 = cc.join_team('jr1', 'alpha', new_chat_id='cb_live_1')
    check('场景1: 同chat_id活窗无token放行', r2.get('ok') is True)
    check('场景1: 令牌复用（协议头无缝衔接）', str(r2.get('token') or '') == tok)
    with cc._lock:
        check('场景1: chat_id 保持回绑',
              cc.teams['jr1']['members']['alpha'].get('chat_id') == 'cb_live_1')

    # ---------- 场景2：异 chat_id（冒名窗）+ 无 token → 拒 ----------
    try:
        cc.join_team('jr1', 'alpha', new_chat_id='cb_evil_2')
        check('场景2: 异窗冒名无token仍被拒', False)
    except PermissionError:
        check('场景2: 异窗冒名无token仍被拒', True)

    # ---------- 场景3：同 chat_id + 窗已死 → 放行+死窗解绑 ----------
    cc._chat_alive = lambda cid: False   # 全部窗视为已死
    r3 = cc.join_team('jr1', 'alpha', new_chat_id='cb_live_1')
    check('场景3: 同chat_id死窗放行', r3.get('ok') is True)
    check('场景3: 令牌复用', str(r3.get('token') or '') == tok)
    with cc._lock:
        check('场景3: 死窗解绑置空（死信语义对齐）',
              cc.teams['jr1']['members']['alpha'].get('chat_id') == '')

    # ---------- 场景4：异 chat_id 碰死绑槽 + 无 token → 拒 ----------
    try:
        cc.join_team('jr1', 'alpha', new_chat_id='cb_evil_4')
        check('场景4: 异窗碰死绑槽无token仍被拒', False)
    except PermissionError:
        check('场景4: 异窗碰死绑槽无token仍被拒', True)

    print('ALL_PASS (%d checks)' % len(PASS))
    sys.exit(0)


if __name__ == '__main__':
    main()
