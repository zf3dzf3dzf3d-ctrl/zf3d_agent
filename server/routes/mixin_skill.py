#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Mixin: 技能路由统计与自学习 API（2026-12-05 技能体系超级进化·bravo 席 B3/B4）

端点（全部只操作 extensions/skills/ 下的 _stats.json / _learned.json，不碰技能资产）：
  GET  /api/skill/stats              全量使用统计+学习触发词计数
  POST /api/skill/stats/record       {id} 技能使用 +1（模型实际用到该技能后调用）
  POST /api/skill/learn              {id, trigger} 触发词回流（自学习闭环）
  GET  /api/skill/route_debug?text=  路由器调试视图：给定文本的四信号评分明细

写操作防滥用：record 每小时同 id 去抖（内存记时间戳），learn 长度/字符白名单校验在
extensions/skill_router.learn_trigger 内做（此处透传错误信息）。
"""

import time
from routes.mixin_base import MixinBase

_RECORD_DEBOUNCE = {}   # sid -> last_record_ts（进程内存去抖）
_DEBOUNCE_SEC = 3600


class MixinSkill(MixinBase):

    # ---------- GET /api/skill/stats ----------
    def _handle_skill_stats(self):
        try:
            from extensions import skill_router as sr
            stats = sr.get_stats()
            out = []
            for sid, ent in sorted(stats.items()):
                if not isinstance(ent, dict):
                    continue
                out.append({
                    'id': sid,
                    'useCount': ent.get('use_count') or 0,
                    'lastUsedAt': ent.get('last_used_at') or 0,
                    'learned': len(sr._learned_triggers(sid)),
                })
            self._send_json({'ok': True, 'total': len(out), 'list': out})
        except Exception as e:
            self._send_json({'ok': False, 'err': str(e)}, 500)

    # ---------- POST /api/skill/stats/record ----------
    def _handle_skill_stats_record(self, body):
        try:
            from extensions import skill_router as sr
            sid = str(body.get('id') or '').strip()
            if not sid:
                self._send_json({'ok': False, 'err': 'id required'}, 400)
                return
            now = time.time()
            last = _RECORD_DEBOUNCE.get(sid, 0)
            if now - last < _DEBOUNCE_SEC:
                self._send_json({'ok': True, 'debounced': True,
                                 'useCount': (sr.get_stats().get(sid) or {}).get('use_count') or 0})
                return
            _RECORD_DEBOUNCE[sid] = now
            ok = sr.record_use(sid)
            st = sr.get_stats().get(sid) or {}
            self._send_json({'ok': bool(ok), 'useCount': st.get('use_count') or 0,
                             'err': '' if ok else 'write failed'})
        except Exception as e:
            self._send_json({'ok': False, 'err': str(e)}, 500)

    # ---------- POST /api/skill/learn ----------
    def _handle_skill_learn(self, body):
        try:
            from extensions import skill_router as sr
            sid = str(body.get('id') or '').strip()
            trigger = str(body.get('trigger') or '').strip()
            if not sid or not trigger:
                self._send_json({'ok': False, 'err': 'id/trigger required'}, 400)
                return
            ok, msg = sr.learn_trigger(sid, trigger)
            self._send_json({'ok': bool(ok), 'msg': msg})
        except Exception as e:
            self._send_json({'ok': False, 'err': str(e)}, 500)

    # ---------- GET /api/skill/route_debug ----------
    def _handle_skill_route_debug(self, qs):
        try:
            from extensions import skill_router as sr
            text = (qs.get('text') or [''])[0]
            limit = int((qs.get('limit') or ['3'])[0] or 3)
            r = sr.route(text, top_k=limit)
            gate = sr.get_gate()   # P2-3：展示当前自适应阈值
            if r is None:
                self._send_json({'ok': True, 'matched': False, 'gate': gate,
                                 'note': 'no skill above gate (or router off)'})
                return
            self._send_json({'ok': True, 'matched': True, 'gate': gate, 'ids': r['ids'],
                             'scores': r['scores'], 'detail': r['detail']})
        except Exception as e:
            self._send_json({'ok': False, 'err': str(e)}, 500)
