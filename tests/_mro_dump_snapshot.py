# -*- coding: utf-8 -*-
# 临时脚本 v3：dump 拼装链 MRO 到 json 快照（charlie 2026-12-04 修复版）
# 修复：v2 把探测类自身（__main__.ProbeHandler）错存进快照第 0 项，
#       导致 tests/test_handler_mro_smoke.py 的
#       test_runtime_dbhandler_matches_snapshot（对拍 DBHandler）结构性必败。
# 口径：快照只存【拼装链】（除被探测类自身、除 object），探测者是谁无关紧要。
import os, sys, json
ROOT = r'E:\朱峰智能体无限\朱峰智能体无限_6.3.0'
SERVER = os.path.join(ROOT, 'server')
# sys.path 顺序说明 2026-12-04（修正早前"影子文件遮蔽"的错误归因）：
# 项目根目录并无同名影子 handler_routes.py（已实查不存在）；(ROOT, SERVER) 头插后
# sys.path[0]=SERVER，与 server.py 启动时的 sys.path 构建一致——两种顺序都能命中
# server/ 正主，真正让测试必败的是快照 v3（不含探测者）与测试 v1（含探测者）的口径差。
for p in (ROOT, SERVER):
    if p not in sys.path:
        sys.path.insert(0, p)

import handler_routes, handler_base
Probe = type('ProbeHandler', (handler_routes.HandlerRoutes, handler_base.HandlerBase), {})
snap = [[c.__module__, c.__name__] for c in Probe.__mro__ if c is not Probe and c is not object]
out = os.path.join(ROOT, 'tests', '_handler_mro_snapshot.json')
with open(out, 'w', encoding='utf-8') as f:
    json.dump({'mro': snap,
               '_note': 'charlie 2026-12-04 P3 拼装链快照（HandlerRoutes×HandlerBase 组装的继承链，'
                        '不含被探测类自身与 object；v3 修复 v2 误存探测者自身的缺陷）'},
              f, ensure_ascii=False, indent=1)
print('SNAP_WRITTEN', out, 'len=', len(snap))
print('head3=', snap[:3])
