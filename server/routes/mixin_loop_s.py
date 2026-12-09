# -*- coding: utf-8 -*-
"""Mixin: 循环内核化·阶段B —— Loop-S 内核循环 API

路由：
  POST /api/loop_s/start           发起一次 Loop-S 运行（立即返回 run_id，后台线程执行）
  GET  /api/loop_s/events          SSE 订阅事件流（?run_id=&cursor=N 断点续读）
  GET  /api/loop_s/status          运行状态快照（?run_id=）

阶段B约束：默认 loop_host=browser，本组端点不接入任何现有前端路径，
仅作内核循环的独立通道；浏览器断开订阅不影响循环执行（与 chat_pool 同规约）。
"""
import json
import time
from routes._shared import *
from routes.mixin_base import MixinBase
import loop_s


class MixinLoopS(MixinBase):
    def _loop_s_run_id(self):
        try:
            qs = parse_qs(urlparse(self.path).query or '')
            return (qs.get('run_id') or [''])[0]
        except Exception:
            return ''

    # ===== 阶段C：审批状态机 =====
    def _handle_approval_resolve(self, req_id):
        try:
            body = self._read_body() or {}
        except Exception as e:
            self._send_json({'ok': False, 'err': 'read body: %s' % e}, 400)
            return
        action = str(body.get('action') or '')
        if action not in ('approve', 'reject'):
            self._send_json({'ok': False, 'err': "action must be 'approve' or 'reject'"}, 400)
            return
        # 【票据强化 2026-12-06 bravo】决议入口接线：凭证 ticket + 绑定声明 bind
        # 直通 resolve_approval（票据模块在 loop_s 侧内置闸门：不符即拒+审计落链）。
        # legacy 兼容：不带 ticket 的旧客户端仍可决议（票据模块未启用/未签发票据时）；
        # 票据在位但凭证不符 -> 403（与"不存在/已决议"的 404 语义区分）。
        _bind = None
        if isinstance(body.get('bind'), dict):
            # v2 透传四字段：run_id/tool + args_hash（TOCTOU 防换包复核）+
            # scope（作用域复核防降级重批）；票据模块按声明复核，不符即拒。
            _bind = {'run_id': str(body['bind'].get('run_id') or ''),
                     'tool': str(body['bind'].get('tool') or ''),
                     'args_hash': str(body['bind'].get('args_hash') or ''),
                     'scope': str(body['bind'].get('scope') or '')}
        ok, a = loop_s.resolve_approval(
            req_id, action, str(body.get('reason') or ''),
            ticket=str(body.get('ticket') or ''),
            bind=_bind)
        if not ok:
            # 【票据强化】区分 404（不存在/已决议）与 403（凭证/绑定不符）
            _tk_err = None
            try:
                _at = loop_s.__dict__.get('_ticket_mod')
                if _at is not None and _at.peek(req_id) is None:
                    _tk_err = 'consumed-or-unknown'
            except (AttributeError, OSError) as _e:
                loop_s._log.debug('票据状态探查失败 req=%s: %s', req_id, _e)
            self._send_json({'ok': False, 'err': 'req not found, resolved, '
                             'bad ticket/bind or expired',
                             'ticket_state': _tk_err}, 403 if _tk_err == 'consumed-or-unknown' else 404)
            return
        self._send_json({'ok': True, 'req_id': req_id, 'status': a['status'],
                         **({'ticket': a['ticket_consumed']} if a.get('ticket_consumed') else {})})

    def _handle_approval_list(self):
        try:
            qs = parse_qs(urlparse(self.path).query or '')
            status = (qs.get('status') or [''])[0] or None
        except (ValueError, KeyError):
            status = None
        self._send_json({'ok': True, 'items': loop_s.list_approvals(status)})

    def _handle_loop_s_start(self):
        try:
            body = self._read_body() or {}
        except Exception as e:
            self._send_json({'ok': False, 'err': 'read body: %s' % e}, 400)
            return
        messages = body.get('messages') or []
        ctx = body.get('ctx') or {}
        dry = bool(body.get('dry_run'))
        if dry:
            # 自检通道：假模型脚本 + 假引擎，无外呼
            script = body.get('dry_script') or []
            model_call = loop_s.dry_model_call_factory(script)
            engine_mod = loop_s._dry_engine()
            # D3：dry_gate=True 时给假引擎包审批闸门（联调审批兜底，不外呼）
            if body.get('dry_gate'):
                engine_mod = loop_s._approval_engine(engine_mod)
                ctx.setdefault('_approval_whitelist',
                               body.get('approval_whitelist') or
                               ['read_file', 'search_in_files', 'find_files', 'file_info',
                                'tree_dir', 'read_lines', 'list_dir'])
        else:
            if not ctx.get('_target_url'):
                self._send_json({'ok': False, 'err': 'Missing _target_url'}, 400)
                return
            model_call = None  # 生产默认路径
            engine_mod = loop_s.get_production_engine()
            # 默认审批白名单：纯只读工具不拦（可由 body.approval_whitelist 覆盖）
            ctx.setdefault('_approval_whitelist',
                           body.get('approval_whitelist') or
                           ['read_file', 'search_in_files', 'find_files', 'file_info',
                            'tree_dir', 'read_lines', 'list_dir'])
        # 【会话意图级执行档 gz01 alpha 2026-12-06】body.exec_tier: plan|build|full
        # 白名单单源 = loop_s.session_tier_whitelist 纯函数；未知档 fail-closed 400 拒绝
        # （绝不静默降级放行），并在 ctx 落 _exec_tier 供审批闸档位豁免判定（双闸并联）。
        # 保留键净化：body.ctx 直塞 _exec_tier/_approval_whitelist 属保留键污染
        # （伪档位会污染审计语义），一律先剥除，档位态只能经 body.exec_tier 这个门。
        ctx.pop('_exec_tier', None)
        if str(body.get('exec_tier') or '').strip().lower():
            ctx.pop('_approval_whitelist', None)
        _tier = str(body.get('exec_tier') or '').strip().lower()
        if _tier:
            try:
                ctx['_approval_whitelist'] = loop_s.session_tier_whitelist(_tier)
            except ValueError:
                self._send_json({'ok': False,
                                 'err': "exec_tier must be one of: plan, build, full"}, 400)
                return
            ctx['_exec_tier'] = _tier
        rid = loop_s.start_async(engine_mod, messages, ctx, model_call=model_call)
        self._send_json({'ok': True, 'run_id': rid})

    def _handle_loop_s_events(self):
        rid = self._loop_s_run_id()
        qs = parse_qs(urlparse(self.path).query or '')
        try:
            cursor = int((qs.get('cursor') or ['0'])[0])
        except ValueError:
            cursor = 0
        run = loop_s.get_run(rid)
        if run is None:
            # ===== L13 SSE 历史回放兜底（alpha 2026-12-06 组 collab_1796559924270_f5f0）=====
            # 内存 run 已被 TTL 清扫/进程重启蒸发 → 从落盘 journal 回放全程事件再收流，
            # SSE 历史回放从「不可能」变为可行。journal 无记录才报 404。
            try:
                import run_journal as _rj
                _hist = _rj.replay(rid, after_seq=cursor - 1)
            except Exception:
                _hist = []
            if not _hist:
                self._send_json({'ok': False, 'err': 'run not found (no journal history)'}, 404)
                return
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
            self.send_header('Cache-Control', 'no-cache')
            self.end_headers()
            for ev in _hist:
                self.wfile.write(('event: %s\ndata: %s\n\n' % (
                    ev.get('kind'), json.dumps(ev, ensure_ascii=False))).encode('utf-8'))
            self.wfile.write(('event: done\ndata: %s\n\n' % json.dumps(
                {'seq': _hist[-1].get('seq'), 'state': _hist[-1].get('kind') == 'run_finished' and 'replayed' or 'unknown',
                 'replayed': True, 'trace_id': _hist[-1].get('trace_id') or ''})).encode('utf-8'))
            self.wfile.flush()
            self.close_connection = True
            return

        def _write(b):
            self.wfile.write(b)
            self.wfile.flush()

        last = cursor
        idle = 0
        while True:
            batch = loop_s.events_since(rid, last)
            if batch is None:
                _write(('event: gone\ndata: {}\n\n').encode('utf-8'))
                break
            for ev in batch:
                _write(('event: %s\ndata: %s\n\n' % (
                    ev['kind'], json.dumps(ev, ensure_ascii=False))).encode('utf-8'))
                last = ev['seq']
            run = loop_s.get_run(rid)
            if run and run.get('state') != 'running' and not loop_s.events_since(rid, last):
                _write(('event: done\ndata: %s\n\n' % json.dumps(
                    {'seq': last, 'state': run.get('state')})).encode('utf-8'))
                break
            # 断线保护：客户端断开时写入会抛异常，让 ThreadingHTTPServer 收尾
            try:
                _write(b': ping\n\n')
            except Exception:
                break
            time.sleep(0.5)
            idle += 1
            if idle > 2400:  # ~20 分钟无消费即收流
                break
        self.close_connection = True

    def _handle_loop_s_status(self):
        rid = self._loop_s_run_id()
        run = loop_s.get_run(rid)
        if run is None:
            self._send_json({'ok': False, 'err': 'run not found'}, 404)
            return
        with run['lock']:
            self._send_json({'ok': True, 'run_id': rid, 'state': run['state'],
                             'seq': run['seq'], 'events': len(run['events']),
                             'result': (run['result'] or '')[:2000],
                             'trace_id': run.get('trace_id') or ''})

    def _handle_loop_s_stop(self):
        """A10 停止通道：POST {run_id}，置 stop_flag 下一轮检查后终止。"""
        try:
            body = self._read_body() or {}
        except Exception as e:
            self._send_json({'ok': False, 'err': 'read body: %s' % e}, 400)
            return
        rid = str(body.get('run_id') or '')
        ok = loop_s.request_stop(rid)
        self._send_json({'ok': bool(ok)})

