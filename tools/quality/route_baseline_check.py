# -*- coding: utf-8 -*-
"""路由基线门禁（类9 Phase0 安全网，strangler 蓝图 B 步落地件）。

作用：
- 全量导入 server/routes/* 域模块，dump 精确路由注册表 + 冲突清单
- 与基线 tests/route_baseline.json 对账：精确路由键集必须完全一致（增/删都算漂移）；
  冲突只许减少不许新增（白名单收敛方向单调）
用法：
- python tools/quality/route_baseline_check.py            # 校验，漂移 exit 1
- python tools/quality/route_baseline_check.py --update   # 重建基线（需在 commit 说明中给理由）
退出码：0=通过 1=漂移 2=环境错误
作者：hotel（2026-12-07，类9 64-mixin 拆除第一阶段）
"""
import io, sys, os, glob, importlib, json

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'server'))
BASELINE = os.path.join(ROOT, 'tests', 'route_baseline.json')


def dump():
    from routes import dispatcher
    n_bad = 0
    for mp in sorted(glob.glob(os.path.join(ROOT, 'server', 'routes', '*.py'))):
        try:
            importlib.import_module('routes.' + os.path.splitext(os.path.basename(mp))[0])
        except Exception as e:
            n_bad += 1
            print('[FAIL-IMPORT]', os.path.basename(mp), type(e).__name__, str(e)[:100])
    if n_bad:
        print('module import failures: %d (视为漂移)' % n_bad)
    cf = dispatcher.route_conflicts() or []
    return {
        'post_exact': sorted(dispatcher._POST_ROUTES.keys()),
        'get_exact': sorted(dispatcher._GET_ROUTES.keys()),
        'conflicts': [{'path': c.get('path'), 'method': c.get('method'),
                       'current': c.get('current')} for c in cf],
    }, n_bad


def main():
    upd = '--update' in sys.argv
    cur, n_bad = dump()
    if upd:
        os.makedirs(os.path.dirname(BASELINE), exist_ok=True)
        with open(BASELINE, 'w', encoding='utf-8') as f:
            json.dump(cur, f, ensure_ascii=False, indent=1, sort_keys=True)
        print('[update] baseline written: post=%d get=%d conflicts=%d -> %s' % (
            len(cur['post_exact']), len(cur['get_exact']), len(cur['conflicts']), BASELINE))
        return 0 if not n_bad else 2
    if n_bad:
        return 1
    if not os.path.exists(BASELINE):
        print('[FAIL] baseline missing:', BASELINE, '（先 --update 建基线）')
        return 2
    with open(BASELINE, encoding='utf-8') as f:
        base = json.load(f)
    errs = []
    bp, cp = set(base['post_exact']), set(cur['post_exact'])
    bg, cg = set(base['get_exact']), set(cur['get_exact'])
    if bp != cp:
        errs.append('POST 路由漂移: +%s -%s' % (sorted(cp - bp)[:8], sorted(bp - cp)[:8]))
    if bg != cg:
        errs.append('GET 路由漂移: +%s -%s' % (sorted(cg - bg)[:8], sorted(bg - cg)[:8]))
    bconf = {(c['path'], c['method']): c['current'] for c in base['conflicts']}
    cconf = {(c['path'], c['method']): c['current'] for c in cur['conflicts']}
    newc = set(cconf) - set(bconf)
    if newc:
        errs.append('新增遮蔽冲突(不许): %s' % sorted(newc)[:8])
    for k in set(cconf) & set(bconf):
        if cconf[k] != bconf[k]:
            print('[warn] 冲突胜者变更(键集未变): %s %s: %s -> %s' % (k[1], k[0], bconf[k], cconf[k]))
    if errs:
        print('[FAIL] 路由基线漂移:')
        for e in errs:
            print('  ', e)
        return 1
    print('[OK] 路由基线一致: post=%d get=%d conflicts=%d（较基线已收敛 %d 条）' % (
        len(cur['post_exact']), len(cur['get_exact']), len(cur['conflicts']),
        len(set(bconf) - set(cconf))))
    return 0


if __name__ == '__main__':
    sys.exit(main())
