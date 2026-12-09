# -*- coding: utf-8 -*-
"""编辑精度三期 G6：edit_history 只读查询工具单测（bravo 2026-12-06）"""
import io
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

from tools.coding.backend import _editjournal

PASS = 0
FAIL = 0


def check(name, cond, detail=''):
    global PASS, FAIL
    if cond:
        PASS += 1
        print('PASS', name)
    else:
        FAIL += 1
        print('FAIL', name, detail)


class _Ctx:
    """ToolContext 最小替身：捕获 send_json/send_error。"""

    def __init__(self):
        self.json = None
        self.err = None

    def send_json(self, obj):
        self.json = obj
        return obj

    def send_error(self, msg):
        self.err = msg
        return {'ok': False, 'error': msg}


def main():
    from tools.coding.backend import edit_history

    # 独立 journal，防污染真实编辑历史
    tmpd = tempfile.mkdtemp(prefix='zf_g6_')
    jp = os.path.join(tmpd, 'journal.jsonl')
    _editjournal._JOURNAL = jp

    tf = os.path.join(tmpd, 'hello.py')
    with open(tf, 'w', encoding='utf-8') as f:
        f.write('x = 1\n')

    # 预置两条编辑记录（用真实 record_edit，覆盖 _flock 跨进程锁代码路径）
    bk1 = tf + '.bak1'
    bk2 = tf + '.bak2'
    with open(bk1, 'w', encoding='utf-8') as f:
        f.write('old1')
    with open(bk2, 'w', encoding='utf-8') as f:
        f.write('old2')
    _editjournal.record_edit(tf, bk1)
    time.sleep(0.01)
    _editjournal.record_edit(tf, bk2)

    # 1. 单文件查询
    ctx = _Ctx()
    edit_history.handle({'path': tf}, ctx)
    r = ctx.json
    check('single.ok', r and r.get('ok') is True, str(r))
    rr = r['results'][0] if r and r.get('results') else {}
    check('single.count2', rr.get('count') == 2, str(rr))
    hist = rr.get('history') or []
    check('single.newest_first', len(hist) == 2 and str(hist[0].get('backup', '')).endswith('bak2'), str(hist))
    check('single.has_ts', all('ts' in h for h in hist), str(hist))

    # 2. 批量查询（含一个无记录文件）
    other = os.path.join(tmpd, 'never_touched.py')
    ctx = _Ctx()
    edit_history.handle({'paths': [tf, other]}, ctx)
    r = ctx.json
    check('batch.ok', r and r.get('ok') is True, str(r))
    res = r.get('results') if r else []
    check('batch.two', res and len(res) == 2, str(res))
    check('batch.empty_ok', res and res[1].get('ok') is True and res[1].get('count') == 0, str(res[1] if res else None))

    # 3. limit 钳制
    ctx = _Ctx()
    edit_history.handle({'path': tf, 'limit': 999}, ctx)
    check('limit.clamp', ctx.json['results'][0]['count'] <= 50, str(ctx.json))
    ctx = _Ctx()
    edit_history.handle({'path': tf, 'limit': 'junk'}, ctx)
    check('limit.junk_default', ctx.json and ctx.json.get('ok') is True, str(ctx.json))

    # 4. 无参 → send_error
    ctx = _Ctx()
    edit_history.handle({}, ctx)
    check('noargs.error', ctx.err is not None, str(ctx.json))

    # 5. 无效路径类型
    ctx = _Ctx()
    edit_history.handle({'paths': [123]}, ctx)
    check('badpath.flagged', ctx.json and ctx.json['results'][0].get('ok') is False, str(ctx.json))

    # 6. 只读性：查询后 journal 原样（条目数不变）
    n_before = sum(1 for _ in open(jp, encoding='utf-8'))
    edit_history.handle({'path': tf}, _Ctx())
    n_after = sum(1 for _ in open(jp, encoding='utf-8'))
    check('readonly.journal_untouched', n_before == n_after == 2, '%d->%d' % (n_before, n_after))
    check('readonly.src_untouched', open(tf, encoding='utf-8').read() == 'x = 1\n')

    print('SUMMARY PASS=%d FAIL=%d' % (PASS, FAIL))
    sys.exit(0 if FAIL == 0 else 1)


if __name__ == '__main__':
    main()
