# -*- coding: utf-8 -*-
"""charlie 值守轮 2026-12-03 单测：钉区满/无效 nid 报错内联钉区清单（_pin_manifest）。
独立脚本风格（与 tests/test_collab_channel.py 一致），手动跑：
    python\\python.exe tests/test_pin_manifest_charlie.py
全绿输出 ALL_PASS 并退出码 0。
痛点素材：协作组实战中钉区满 5/5 时报错只说「先 unpin nid=旧钉id」却不给 nid 清单，
协作师必须再发一次 peek 才能挪钉；同理 unpin 传错 nid 报错也要求去 peek 查。
修复：note() 钉满 raise 与 unpin() 无效 nid raise 均内联 _pin_manifest 清单。
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'plugins', 'route.collab'))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_TEST_TMP = tempfile.mkdtemp(prefix='zf_cc_pin_test_')
os.environ['ZF_CC_TEST_ARCHIVE_DIR'] = _TEST_TMP  # 测试隔离：档案+STATE_FP 全落临时目录

import collab_channel as cc  # noqa: E402

PASS = 0


def check(name, cond):
    global PASS
    if not cond:
        print('FAIL: %s' % name)
        sys.exit(1)
    PASS += 1
    print('PASS: %s' % name)


def main():
    tmp = tempfile.mkdtemp(prefix='collab_pin_ut_')
    cc.ARCHIVE_DIR = tmp
    cc.enable()

    snap = cc.create_team('utp', task='钉区清单单测', members=[
        {'codename': 'alpha', 'chat_id': 'box-a'},
        {'codename': 'bravo', 'chat_id': 'box-b'}])
    assert set(snap['members']) == {'alpha', 'bravo'}

    # 钉满 5 条（NOTE_PIN_MAX=5）
    for i in range(cc.NOTE_PIN_MAX):
        r = cc.note('utp', 'alpha', '钉内容%d——占位状态声明' % i, pin=True)
        assert r.get('pinned'), '第%d钉应成功' % (i + 1)
    check('钉区: 5/5 钉满成功', len(cc._pins_brief(cc.teams['utp'])) == 5)

    # 第 6 钉 → ValueError 且消息内联 pins 清单（nid/钉者/摘要）
    # nid 序列从真实钉区取（分配基于 note_log 序号，勿硬编码）
    real_nids = [p['nid'] for p in cc._pins_brief(cc.teams['utp'])]
    try:
        cc.note('utp', 'alpha', '第6钉必炸', pin=True)
        check('钉满: 第6钉被拒', False)
    except ValueError as e:
        msg = str(e)
        check('钉满: 第6钉 ValueError', True)
        check('钉满: 报错含 5/5', '5/5' in msg)
        check('钉满: 报错含全部现存nid', all(n in msg for n in real_nids) and len(real_nids) == 5)
        check('钉满: 报错含钉者代号', '钉者alpha' in msg)
        check('钉满: 报错含内容摘要', '钉内容0' in msg and '钉内容4' in msg)
    except Exception as e:  # noqa: BLE001
        print('FAIL: 钉满抛了 %r 应为 ValueError' % e)
        sys.exit(1)

    # unpin 一个 nid（取真实存在的第一个）腾位 → 成功
    target_nid = real_nids[0]
    r = cc.unpin('utp', 'bravo', target_nid)
    check('unpin: 挪钉成功', r['ok'] and r['pin_left'] == 4)

    # 挪掉后能钉第6钉（nid 由 seq+1 分配，断言拿到新钉且 nid 全新即可，勿硬编码）
    r = cc.note('utp', 'alpha', '腾位后的新钉', pin=True)
    check('腾位: 再钉成功', r.get('pinned') and r['pinned']['nid'] not in real_nids)

    # unpin 无效 nid → KeyError 且内联当前清单（被挪钉不在、现存钉在）
    try:
        cc.unpin('utp', 'alpha', 'p999')
        check('无效nid: 被拒', False)
    except KeyError as e:
        msg = str(e)
        check('无效nid: KeyError', True)
        check('无效nid: 报错含 p999', 'p999' in msg)
        live_nids = [p['nid'] for p in cc._pins_brief(cc.teams['utp'])]
        check('无效nid: 报错含全部现存钉', all(n in msg for n in live_nids) and len(live_nids) == 5)  # 挪1+补1=5
        check('无效nid: 报错不含已挪钉', target_nid not in msg)
    except Exception as e:  # noqa: BLE001
        print('FAIL: 无效nid抛了 %r 应为 KeyError' % e)
        sys.exit(1)

    # 钉满实测后清理（不污染其他 ut 组：pin_log 清回但 note_log 保留无碍）
    with cc._lock:
        cc.teams['utp']['pin_log'] = []
    print('ALL_PASS %d' % PASS)


if __name__ == '__main__':
    main()
