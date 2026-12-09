# -*- coding: utf-8 -*-
"""Mixin: API 代理（自动拆分自 handler_routes.py，方法体未改动）"""

def _dbg(where, e):
    """受控调试钩子【吞异常治理 2026-12-02 bravo】：默认 no-op（行为等价 pass）；
    设 ZF_DEBUG=1 时打印被吞掉的异常，供排查。不引入日志洪水。
    【吞异常治理 2026-12-06 charlie】logging 自带 handler 异常隔离（不向调用方抛），
    去 try 直调。【拷贝同步 2026-12-07 delta】全路由 72 份受控钩子对齐唯一真源 _shared.py。"""
    import os
    if os.environ.get("ZF_DEBUG"):
        log.info(f"[zf-dbg] {where}: {type(e).__name__}: {e}")

from routes._shared import *
import logging
import sqlite3  # 【治理v2措施3】异常收窄显式依赖，不依赖星号导入带来
from util_log import get_logger

log = get_logger('proxy_stream')


# ===== egress 出域内容扫描开关（四级隐私防护 P1-2，2026-11-23）=====
# 默认关：LLM 请求体常含用户文本（密钥样例、正则示例、教程代码等），敏感模式扫描易误伤正常对话；
# 仅高敏环境显式设环境变量 ZF_EGRESS_SCAN=1 开启。读一次即模块级缓存，进程内不热更新；
# 未开启时代码路径零开销（不 import、不扫描、直接放行）。
_EGRESS_SCAN_ON = (str(os.environ.get('ZF_EGRESS_SCAN') or '') == '1')


# ==== 以下方法体原样搬移（无改动），仅按职责拆分文件 ====


class MixinProxyStream:
    def _handle_proxy_stream_impl(self):
        try:
            body = self._read_body()
            target_url = body.get('_target_url', '')
            # [2026-10-26 修复2] 自建模型走朱峰中转：只带 _relay 未带 _target_url 时自动补中转地址
            if not body.get('_target_url') and body.get('_relay'):
                try:
                    _cache_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'zf_models_cache.json')
                    with open(_cache_path, 'r', encoding='utf-8') as _f:
                        _cache = json.load(_f)
                    _items = _cache if isinstance(_cache, list) else (_cache.get('models') or _cache.get('list') or _cache.get('lines') or [])
                    if isinstance(_items, dict):
                        _items = list(_items.values())
                    _rid = str(body.get('_relay'))
                    def _norm_id(s):
                        return ''.join(ch for ch in str(s).lower() if ch.isalnum())
                    _line = next((m for m in _items if isinstance(m, dict) and str(m.get('id')) == _rid), None)
                    if not _line:
                        # [2026-10-26 修复4] id 归一化匹配（与非流式路径对齐）：前端线路 id(如 zfglm-flash)
                        # 与官方缓存 id(如 zf-glm-flash) 去分隔符模糊匹配，避免 Missing _target_url 400。
                        _rn = _norm_id(_rid)
                        _rm = (_rn or '').replace('zf', '', 1)
                        for _m in _items:
                            if not isinstance(_m, dict):
                                continue
                            _mn = _norm_id(_m.get('id'))
                            if not _mn:
                                continue
                            # [2026-10-26 修复4b] 收紧匹配：仅允许 去分隔符等值 / 去zf前缀等值，
                            # 弃用过宽的双向子串包含（多条 zf- 系线路 id 互为子串时可能补错线路）
                            if _mn == _rn or _mn == _rm:
                                _line = _m
                                break
                    if _line:
                        _model_ids = _line.get('modelIds') or []
                        _first_model = (_model_ids[0].get('id') if _model_ids and isinstance(_model_ids[0], dict) else '') or _line.get('modelId') or ''
                        if _first_model:
                            import urllib.parse as _up
                            body['_target_url'] = 'https://www.zf3d.com/api/zf_models_relay.asp?model=' + _up.quote(str(_first_model))
                            # [2026-10-26 修复5] 平铺格式归一：model/messages 直接在顶层时，组装 _body
                            if not isinstance(body.get('_body'), dict) and isinstance(body.get('messages'), list):
                                body['_body'] = {k: v for k, v in body.items() if not str(k).startswith('_')}
                            if isinstance(body.get('_body'), dict) and not body['_body'].get('model'):
                                body['_body']['model'] = str(_first_model)
                            target_url = body['_target_url']
                            log.info('[Proxy][relay-fix][stream] _target_url auto-filled from _relay=%s' % _rid)
                except (TypeError, ValueError, KeyError, AttributeError) as _rf_e:
                    log.info('[Proxy][relay-fix][stream] skip: %r' % _rf_e)
            method = body.get('_method', 'POST')
            headers = body.get('_headers', {})
            payload = body.get('_body', {})

            # 【2026-10-26 修复3】官方中转线路（zf_models_relay）需要 X-ZF-Key + X-ZF-User 鉴权，
            # 流式路径原先未注入，导致 relay 返回 401 unauthorized [diag] no-key | loginUid=0（与 mixin_proxy.py 非流式路径对齐）
            # 【P0-2 修复 2026-11-23】子串判定改固定域名精确匹配（防 evil.com/?x=zf_models_relay 骗凭据）
            if _is_zf_relay_url(target_url):
                try:
                    import sys as _sys
                    _srv = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                    if _srv not in _sys.path:
                        _sys.path.insert(0, _srv)
                    from zf3d_commands import _get_api_key as _zf_gk
                    _zf_key = _zf_gk() or ''
                    if _zf_key:
                        headers['X-ZF-Key'] = _zf_key
                        try:
                            from zf3d_heartbeat import _get_login_status as _zf_gls
                            _ls, _lu, _zf_uid = _zf_gls()
                            if _zf_uid and int(_zf_uid) > 0:
                                headers['X-ZF-User'] = str(_zf_uid)
                        except (ImportError, TypeError, ValueError) as e:  # 吞异常治理 2026-12-02 bravo
                            _dbg("server/routes/mixin_proxy_stream.py:L91", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
                except Exception as _zf_e:  # 宽捕理由：relay 状态未知时降级不注入，任何失败不得阻断代理主链（治理v2措施3登记）
                    log.info('[Proxy][stream] relay header inject failed: %r' % _zf_e)

            # ===== 朱峰通道计费网关：预检身份+余额（2026-09-20）=====
            try:
                import zf_proxy_billing as _zpb
                _reject = _zpb.precheck(target_url, headers, payload)
                if _reject:
                    self._send_json({'ok': False, 'error': _reject['err']}, status=_reject['status'])
                    return
            except Exception as _zpb_e:
                logging.debug('[zf_proxy_billing] precheck skip: %s' % _zpb_e)

            # ===== kill_switch 总闸接线（四级隐私防护 P1-3，2026-11-23）=====
            # 位置：计费 precheck 之后、真正出网之前；覆盖本函数后续所有出网路径
            # （agent_loop 引擎循环、SSE 直转、非SSE 透传）。
            # 注：上游响应内容扫描仍不在此拦截（误伤面大）；请求体摘要扫描见下方（默认关，ZF_EGRESS_SCAN=1 才启用）。
            try:
                import kill_switch as _ks
                _ks_on = _ks.is_on()
            except Exception as _ks_e:
                # 【fix2跨车道·2026-12-04 charlie】总闸检查异常改 fail-closed：与 mixin_proxy.py
                # L374-383（delta P2#67）口径对齐——kill_switch 读取失灵即当开启处理（拒绝出网），
                # 绝不静默放行。流式通道是主出网路径，闸失灵即总闸失效（foxtrot 审票 17:16 发现）。
                log.warning('[ProxyStream] kill_switch check error -> fail-closed 拒绝出网: %r' % _ks_e)
                _ks_on = True
            if _ks_on:
                log.info('[ProxyStream] kill_switch ON, 拒绝出网 -> %s' % str(target_url or '')[:80])
                self._send_json({'ok': False, 'error': 'kill_switch 已开启,AI 出网代理已停止'}, 503)
                return
            # ===== egress 内容扫描（四级隐私防护 P1-2，默认关：ZF_EGRESS_SCAN=1 才启用）=====
            # 位置：kill_switch 之后、真正出网之前：对请求体（payload）摘要做敏感信息扫描。
            # 命中 block → 503 拒绝（文案含 reason）；扫描异常/egress 模块不可用 → 放行
            # （fail-open，与 egress_gate 自身纪律一致）。默认关的原因：LLM 请求体常含用户文本
            # （密钥样例/正则/教程代码等）易误伤，开启适用于高敏环境。
            if _EGRESS_SCAN_ON:
                try:
                    import egress_gate as _eg
                    _eg_body = payload if isinstance(payload, dict) else body
                    _eg_summary = json.dumps(_eg_body, ensure_ascii=False)[:4000]
                    _eg_ret = _eg.check('net', target_url, _eg_summary, actor='proxy_stream')
                    if isinstance(_eg_ret, dict) and _eg_ret.get('decision') == 'block':
                        log.info('[ProxyStream] egress scan block -> %s | %s' % (str(target_url or '')[:80], _eg_ret.get('reason', '')))
                        self._send_json({'ok': False, 'error': '出网内容扫描拦截: %s' % _eg_ret.get('reason', '')}, 503)
                        return
                except Exception as _eg_e:
                    log.info('[ProxyStream] egress scan skip (fail-open): %r' % _eg_e)

            # ===== 角色注入：把本对话选中角色的提示词作为 system 消息注入（每次请求跟随上下文）=====
            try:
                import roles_db as _rdb
                _rdb.inject_role_into_payload(payload, str(body.get('_box_id') or body.get('box_id') or payload.get('_box_id') or payload.get('box_id') or ''))
            except (ImportError, OSError, AttributeError, TypeError, ValueError, KeyError) as _re_err:
                log.info('[RolesDB] stream inject skip: %s' % _re_err)

            if not target_url:
                self._send_error('Missing _target_url', 400)
                return

            # ===== 安全：SSRF 防护 =====
            if not _ssrf_check_url(target_url):
                log.info('[Security] blocked SSRF attempt (stream) -> %s' % target_url[:100])
                self._send_json({'ok': False, 'error': 'Forbidden: 内网地址不允许通过代理访问'}, 403)
                return

            # ===== 底层引擎预处理（流式路径，与 /api/proxy 保持一致）=====
            # 【P1-2 施工队】先做 race worktree 强绑定（在 project_ctx 之前，防 DB 权威覆盖回主线）
            try:
                from engines.common.project_ctx import resolve_race_worktree as _rrw
                _rrw(body)
            except RuntimeError as _rw_err:
                log.error('[Security][race] worktree 校验失败: %s' % _rw_err)
                self._send_json({'ok': False, 'error': str(_rw_err)}, 400)
                return
            # ===== 底层引擎预处理（流式路径，与 /api/proxy 保持一致）=====
            # 【阶段C步骤2】先按 body._project_id 从 DB 查权威项目根，覆盖 _project_path（工具路径白名单基点）
            try:
                from engines.common.project_ctx import resolve_project_root_from_body as _rp
                _rp(body)
            except (ImportError, OSError, AttributeError, TypeError, ValueError, KeyError) as _pe:
                logging.debug('project_ctx skip: %s' % _pe)
            try:
                import engines_loader
                _eng_id = str(body.get('_engine') or '') or engines_loader.DEFAULT_ENGINE
                try:
                    from routes.mixin_base import db_write_log
                    db_write_log('info', str(body.get('_box_id') or ''), 'engine-request-stream',
                                 '流式请求进入引擎: %s | target=%s' % (_eng_id, str(target_url)[:80]))
                except (ImportError, sqlite3.Error, OSError, TypeError): logging.debug("swallow", exc_info=True)
                _eng_ctx = {'payload': payload, 'headers': headers,
                            'target_url': target_url, 'project_path': body.get('_project_path')}
                _eng_ret = engines_loader.run_engine(_eng_id, (payload or {}).get('messages'), _eng_ctx)
                # ===== 自动派发：对端版本的修复请求注入到本次 AI 对话（流式路径） =====
                try:
                    import repair_inject as _rinj
                    _rinj.inject_into_payload(payload)
                except Exception as _rinj_err:
                    log.error('[RepairInject] 流式路径注入异常: %s' % _rinj_err)
                if isinstance(_eng_ret, dict):
                    if isinstance(_eng_ret.get('payload'), dict):
                        payload = _eng_ret['payload']
                    if isinstance(_eng_ret.get('headers'), dict):
                        headers = _eng_ret['headers']
                    if _eng_ret.get('target_url'):
                        target_url = _eng_ret['target_url']
            except Exception as _ee:
                log.info('[Engine] stream preprocess error (fallback passthrough): %s' % _ee)

            # ===== local_loop 引擎（流式路径）：服务端 agent 循环 =====
            # 循环内为非流式调用；结束后把最终文本包装成一次 SSE chunk 回给前端，
            # 前端无需改动即可收到完整回答。
            if isinstance(payload, dict) and engines_loader.engine_owns_tools(_eng_id):
                try:
                    # own_tools 风格引擎：只认引擎自有工具集，前端全局工具分类的工具必须清掉
                    # 【修复】先备份，agent_loop 失败回退透传时必须还原，否则模型收不到任何工具定义
                    _saved_tools = payload.pop('tools', None)
                    _saved_choice = payload.pop('tool_choice', None)
                    _eng_mod = engines_loader.get_module(_eng_id)
                    if _eng_mod is not None:
                        try:
                            from engines.common import agent_loop as _agent_loop
                        except ImportError:
                            import agent_loop as _agent_loop
                        _headers = dict(headers)
                        try:
                                                        self._unmask_auth_headers(_headers, target_url)
                        except (KeyError, TypeError, ValueError, AttributeError):
                            logging.debug("swallow", exc_info=True)
                        if not any(k.lower() == 'user-agent' for k in _headers):
                            _headers['User-Agent'] = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
                        _loop_ctx = {'payload': payload, 'headers': _headers,
                                     'target_url': target_url,
                                     'project_path': body.get('_project_path'),
                                     '_session_id': str(body.get('_session_id') or body.get('session_id') or body.get('_box_id') or ''),
                                     '_box_id': str(body.get('_box_id') or '')}
                        # 【新增】敏感工具等引擎事件实时转发：先发 SSE 头，再以 on_event 回调
                        # 把 tool_event 事件逐条推给前端（自定义 event: tool_event 行）
                        _sse_headers_sent = [False]
                        _ev_buf = []
                        def _eng_on_event(ev):
                            try:
                                if not isinstance(ev, dict):
                                    return
                                # ===== L5 trace 镜像（alpha 2026-12-06 组 collab_1796559924270_f5f0）=====
                                # 引擎事件同步镜像进 run_journal（journal+trace 双落盘）；
                                # seq 用 _ev_buf 长度近似，失败静默不伤流式主链路。
                                try:
                                    import run_journal as _rj_ev
                                    _rj_ev.run_event(_loop_ctx.get('_trace_id') or '', 'agent_loop',
                                                     len(_ev_buf), str(ev.get('event') or ev.get('kind') or 'engine_event'),
                                                     {k: ev[k] for k in ev if k not in ('event', 'kind')} if isinstance(ev, dict) else {},
                                                     session=_loop_ctx.get('_session_id') or '')
                                except Exception:
                                    pass
                                # 暂不支持提前 flush（引擎循环是同步的），先缓存，
                                # 循环结束后随最终 chunk 一起发（对提示类事件足够）
                                _ev_buf.append(ev)
                            except (TypeError, ValueError): logging.debug("swallow", exc_info=True)
                        # ===== L5 trace 生命周期（alpha 2026-12-06）：流式路径同款单点包裹 =====
                        try:
                            import run_journal as _rj
                            _loop_ctx['_trace_id'] = _rj.run_started(
                                'al-%d' % int(time.time() * 1000), 'agent_loop',
                                session=_loop_ctx.get('_session_id') or '',
                                meta={'engine': _eng_id, 'box': str(body.get('_box_id') or ''), 'stream': True})
                        except Exception:
                            _loop_ctx['_trace_id'] = ''
                        _final = _agent_loop.run_agent_loop(
                            _eng_id, _eng_mod, (payload or {}).get('messages'), _loop_ctx, on_event=_eng_on_event)
                        try:
                            import run_journal as _rj2
                            _msg0 = ((_final or {}).get('choices') or [{}])[0].get('message') or {}
                            _rj2.run_finished(_loop_ctx.get('_trace_id') or '', 'agent_loop', 'done',
                                              result_snip=str(_msg0.get('content') or '')[:400],
                                              trace_id=_loop_ctx.get('_trace_id') or '')
                        except Exception:
                            pass
                        _msg = ((_final or {}).get('choices') or [{}])[0].get('message') or {}
                        _content = _msg.get('content') or ''
                        # 【新增】把循环中收集的 tool_event（如 sensitive_tool 提示）以 SSE 事件发给前端
                        if _ev_buf:
                            try:
                                _send_sse_headers()
                                _sse_headers_sent[0] = True
                                for _ev in _ev_buf:
                                    _line = ('event: tool_event\ndata: %s\n\n' % json.dumps(_ev, ensure_ascii=False)).encode('utf-8')
                                    self.wfile.write(_line)
                                    self.wfile.flush()
                            except (OSError, TypeError, ValueError): logging.debug("swallow", exc_info=True)
                        try:
                            from routes.mixin_base import db_write_log
                            _n_tool = sum(1 for _m in (payload or {}).get('messages') or []
                                          if isinstance(_m, dict) and _m.get('role') == 'tool')
                            db_write_log('info', str(body.get('_box_id') or ''), 'engine-loop-done-stream',
                                         '引擎 %s 流式agent循环完成 | 工具结果数=%d | 最终文本=%d字' % (_eng_id, _n_tool, len(_content)))
                        except (TypeError, KeyError, AttributeError, sqlite3.Error, OSError): logging.debug("swallow", exc_info=True)
                        _sse = ('data: ' + json.dumps({
                            'id': 'chatcmpl-agent-loop',
                            'object': 'chat.completion.chunk',
                            'choices': [{'index': 0, 'delta': {'role': 'assistant', 'content': _content},
                                         'finish_reason': 'stop'}],
                        }, ensure_ascii=False) + '\n\ndata: [DONE]\n\n')
                        if _sse_headers_sent[0]:
                            # 头已发过（前面写了 tool_event），直接追加，避免重复发响应头
                            self.wfile.write(_sse.encode('utf-8'))
                            self.wfile.flush()
                        else:
                            self._send_sse_raw(_sse)
                        return
                except Exception as _le:
                    log.info('[Engine] stream agent_loop error (fallback to passthrough): %s' % _le)
                    try:
                        from routes.mixin_base import db_write_log
                        db_write_log('error', str(body.get('_box_id') or ''), 'engine-loop-error-stream',
                                     '引擎 %s 流式agent循环异常回退透传: %s' % (_eng_id, str(_le)[:200]))
                    except (ImportError, sqlite3.Error, OSError, TypeError): logging.debug("swallow", exc_info=True)
                    # 【修复】还原被清掉的前端全局工具定义，否则回退后模型收不到任何工具
                    if _saved_tools is not None:
                        payload['tools'] = _saved_tools
                    if _saved_choice is not None:
                        payload['tool_choice'] = _saved_choice

            # 强制 stream=true（payload 是 _body 内层）
            try:
                if isinstance(payload, dict):
                    payload['stream'] = True
            except TypeError: logging.debug("swallow", exc_info=True)
            # 剥离对话级私有字段（下划线开头：_engine/_project_id/_project_path 等，不发给上游模型 API）
            _relay_target = str(body.get('_target_url') or '') if isinstance(body, dict) else ''
            if isinstance(payload, dict):
                try:
                    if not _relay_target:
                        _relay_target = str(payload.get('_target_url') or '')
                    for _k in [k for k in payload if k.startswith('_')]:
                        payload.pop(_k, None)
                except (TypeError, AttributeError):
                    logging.debug("swallow", exc_info=True)
            # 先尝试将掩码密钥（••••xxxx）还原为真实密钥（密钥—端点绑定：只对本线路主机还原），
            # 仍无法编码才报错。
            try:
                self._unmask_auth_headers(headers, target_url)
            except (KeyError, TypeError, ValueError, AttributeError) as _um:
                log.info('[Proxy] unmask headers error: %s' % _um)

            # 【charlie 2026-11-29 课题A·辅助模型池韧性】同非流式：跨请求 key 轮换
            _kp_reqid = ''
            try:
                import key_pool as _kp
                _kp_reqid = _kp.pick_for_request(
                    _kp.model_host(str(payload.get('model') or ''),
                                   str(target_url or '')))
                if _kp_reqid:
                    _newk = _kp.pick_key(_kp_reqid)
                    if _newk:
                        headers['Authorization'] = 'Bearer ' + _newk
                        log.info('[ProxyStream][KeyPool] rotated key ...%s for %s'
                                 % (_newk[-4:], _kp_reqid))
            except Exception as _kpe:
                _kp_reqid = ''
                logging.debug('[KeyPool] rotate skip: %s' % _kpe)


            # 【2026-10-26 密钥健康闸门】空 key 前置拦截（单线路拒绝，无全局熔断）：
            # 密钥为空时直接报人话错误，不再打到上游换回 401 转圈（根因：api_keys.json 中某线路 key 解密后为空串，测通≠发送通）。
            _auth_hdr = ''
            for _hk in headers:
                if str(_hk).lower() == 'authorization':
                    _auth_hdr = str(headers.get(_hk) or '')
                    break
            _auth_stripped = _auth_hdr.replace('Bearer', '').replace('bearer', '').strip()
            # 【P0-2 收口 20261123】relay 识别改 hostname 判定：原子串('zf_models_relay.asp' in
            # _relay_target / 'xiaomimimo.com' in target_url)以客户端可控 URL 为输入。本处仅影响
            # 无 Authorization 时的日志分级（放行语义不变），仍统一域名精确匹配。
            try:
                import urllib.parse as _up_kg
                _kg_tgt_host = (_up_kg.urlparse(str(target_url or '')).hostname or '').lower()
            except (ValueError, TypeError):
                _kg_tgt_host = ''
            _is_relay = (_is_zf_relay_url(_relay_target)
                         or str(payload.get('model') or '').startswith('zf-')
                         or _kg_tgt_host == 'xiaomimimo.com'
                         or _kg_tgt_host.endswith('.xiaomimimo.com'))
            if len(_auth_stripped) == 0 and not _is_relay:
                _model_name = str(payload.get('model') or '') or '未知模型'
                # 【2026-10-26 放行】不再拦截：自定义模型可能用非 Authorization 鉴权（如 x-api-key、query key），
                # 误拦会锁死用户自配模型。降级为仅日志提示，放行到上游由上游返回真实结果。
                log.info('[ProxyStream][KeyGuard] 无Authorization头，放行 model=%s（如上游401请检查Key）' % _model_name)
            # 【v5.1.3】Anthropic 协议线路：转换请求体 + 换协议头
            _anth_hit = False
            try:
                from common.anthropic_adapter import adapt_proxy_request
                target_url, payload, headers, _anth_hit = adapt_proxy_request(target_url, payload, headers)
                if _anth_hit:
                    log.info('[ProxyStream] anthropic adapter -> %s' % target_url)
            except ImportError: logging.debug("swallow", exc_info=True)
            except Exception as _anth_e:
                log.info('[ProxyStream] anthropic adapter error: %r' % _anth_e)

            # 【2026-09-30 修复】官方中转线路（zf_models_relay）需要 X-ZF-Key + X-ZF-User 鉴权，
            # 流式直转路径原先未注入，导致 relay 返回 401 unauthorized [diag] no-key
            # 【P0-2 修复 2026-11-23】子串判定改固定域名精确匹配（防 evil.com/?x=zf_models_relay 骗凭据）
            if _is_zf_relay_url(target_url):
                try:
                    import sys as _sys
                    _srv = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
                    if _srv not in _sys.path:
                        _sys.path.insert(0, _srv)
                    from zf3d_commands import _get_api_key as _zf_gk
                    _zf_key = _zf_gk() or ''
                    if _zf_key:
                        headers['X-ZF-Key'] = _zf_key
                        try:
                            from zf3d_heartbeat import _get_login_status as _zf_gls
                            _ls, _lu, _zf_uid = _zf_gls()
                            if _zf_uid and int(_zf_uid) > 0:
                                headers['X-ZF-User'] = str(_zf_uid)
                        except Exception as e:  # 吞异常治理 2026-12-02 bravo
                            _dbg("server/routes/mixin_proxy_stream.py:L376", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
                except Exception as _zf_e:
                    log.info('[ProxyStream] relay header inject failed: %r' % _zf_e)

            data = json.dumps(payload, ensure_ascii=True).encode('utf-8')
            req = urllib.request.Request(target_url, data=data, method=method)
            for hk, hv in headers.items():
                try:
                    str(hv).encode('latin-1')
                except UnicodeEncodeError:
                    self._send_json({'ok': False, 'status': 0, 'error':
                        '请求头「%s」包含中文或特殊字符，无法发送。请到「设置大模型」检查该模型的 API Key 是否误粘贴了中文。' % hk})
                    return
                req.add_header(hk, hv)
            if not any(k.lower() == 'user-agent' for k in headers):
                req.add_header('User-Agent', 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')
                req.add_header('Accept', 'text/event-stream, application/json, */*')
            # 默认补 Content-Type（上游 API 一律 JSON；缺失会被部分平台 500 拒绝）
            if not any(k.lower() == 'content-type' for k in headers):
                req.add_header('Content-Type', 'application/json')

            sock_errs = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError)

            def _send_sse_raw(raw_text):
                """agent_loop 路径用：直接发一段 SSE 原文。"""
                _send_sse_headers()
                self.wfile.write(raw_text.encode('utf-8'))
                self.wfile.flush()

            def _send_sse_headers():
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
                self.send_header('Cache-Control', 'no-cache')
                # [20261017 fix] SSE 流结束必须关连接：keep-alive 不关连接导致前端 reader 永远等不到结束
                self.send_header('Connection', 'close')
                self.close_connection = True
                # [20261106 安全收敛] 移除 Access-Control-Allow-Origin: *：本端点与前端同源，无需 CORS 放行
                self.send_header('X-Accel-Buffering', 'no')
                self.end_headers()

            def _write_event(event, obj):
                line = ('event: %s\ndata: %s\n\n' % (event, json.dumps(obj, ensure_ascii=False))).encode('utf-8')
                self.wfile.write(line)
                self.wfile.flush()

            try:
                _mls_t0 = time.time()   # 【链路统计】起点
                _mls_ttft = None        # 【链路统计】首字延迟（局部变量，避免并发串数据）
                resp = _urlopen_retry(req, timeout=300, tag='ProxyStream')
            except urllib.error.HTTPError as e:
                err_body = ''
                try:
                                        err_body = e.read().decode('utf-8', errors='replace')[:2000]
                except (OSError, AttributeError, ValueError):
                    logging.debug("swallow", exc_info=True)
                log.info(f'[ProxyStream] HTTP {e.code}: {err_body[:500]}')
                try:
                    import model_link_stats as _mls
                    _mls.record(str(payload.get('model') or 'unknown'), False,
                                dur_ms=(time.time() - _mls_t0) * 1000.0,
                                err='HTTP %d' % e.code)
                except (sqlite3.Error, OSError, TypeError, ValueError):
                    logging.debug('[model_link_stats] skip', exc_info=True)
                try:
                    import network_guard
                    network_guard.report(True)  # HTTP 有响应 = 网络通
                except (ImportError, OSError, AttributeError, TypeError): logging.debug("swallow", exc_info=True)
                _send_sse_headers()
                _write_event('error', {'ok': False, 'status': e.code, 'error': err_body})
                return
            except (OSError, ValueError) as e:
                log.info(f'[ProxyStream] connect error: {e}')
                self._gate_net_err = str(e)   # 【v4.2让道】打标：闸门据此记账触发休整让道
                try:
                    import model_link_stats as _mls
                    _mls.record(str(payload.get('model') or 'unknown'), False,
                                dur_ms=(time.time() - _mls_t0) * 1000.0,
                                err='connect: %s' % str(e)[:80])
                except (sqlite3.Error, OSError, TypeError, ValueError):
                    logging.debug('[model_link_stats] skip', exc_info=True)
                try:
                    import network_guard
                    network_guard.report(False, str(e))  # 连接失败 → 断网计时
                except (ImportError, OSError, AttributeError, TypeError): logging.debug("swallow", exc_info=True)
                _send_sse_headers()
                _write_event('error', {'ok': False, 'status': 0, 'error': str(e)})
                return

            try:
                import network_guard
                network_guard.report(True)  # 连接成功 → 计时清零
            except (ImportError, OSError, AttributeError, TypeError): logging.debug("swallow", exc_info=True)
            status = resp.getcode()
            ctype = (resp.headers.get('Content-Type') or '').lower()
            is_sse = ('text/event-stream' in ctype) or ('event-stream' in ctype)

            _send_sse_headers()
            _zpb_sse_lines = []   # 朱峰计费：累积 SSE 行用于结算

            # 非 SSE 上游：一次性读完，包装成 done 事件发回（前端按聚合 JSON 处理）
            if not is_sse:
                try:
                    body_txt = resp.read().decode('utf-8', errors='replace')
                    try:
                        resp_data = json.loads(body_txt)
                        # 【v5.1.3】Anthropic JSON 响应转回 OpenAI 格式
                        if _anth_hit and isinstance(resp_data, dict) and isinstance(resp_data.get('content'), list):
                            try:
                                from common.anthropic_adapter import from_anthropic_response
                                resp_data = from_anthropic_response(resp_data)
                            except (ImportError, AttributeError, TypeError, ValueError, KeyError) as _cve2:
                                log.info('[ProxyStream] anthropic convert error: %r' % _cve2)
                    except (ValueError, TypeError):
                        resp_data = {'raw': body_txt}
                    # ===== 朱峰通道计费：非SSE上游结算 =====
                    try:
                        import zf_proxy_billing as _zpb3
                        _uid, _ = _zpb3.identify_user(headers, payload)
                        _usage = _zpb3.extract_usage(resp_data)
                        if _usage is None:
                            _usage = _zpb3.estimate_usage_fallback(payload, resp_data)
                        _zpb3.settle(_uid, _usage, model=str(payload.get('model') or ''),
                                     request_id=str(body.get('_request_id') or ''), meta={'via': 'proxy_stream'})
                    except Exception as _zpb_e:
                        logging.debug('[zf_proxy_billing] nonsse settle skip: %s' % _zpb_e)
                    _write_event('done', {'ok': status == 200, 'status': status, 'data': resp_data})
                except sock_errs: logging.debug("swallow", exc_info=True)
                finally:
                    try:
                        resp.close()
                    except OSError:
                        logging.debug("swallow", exc_info=True)
                return

            # SSE 上游：逐块透传（尽量保真转发 data 行；每写必 flush）
            buf = b''
            try:
                while True:
                    # read1: 有多少读多少、立即返回（read(4096) 会等凑满才返回，导致 SSE 攒批卡顿）
                    try:
                        chunk = resp.read1(4096)
                    except AttributeError:
                        chunk = resp.read(4096)
                    if not chunk:
                        break
                    buf += chunk
                    # 按空行切分完整 SSE 事件转发
                    while b'\n' in buf:
                        idx = buf.find(b'\n')
                        line_b = buf[:idx]
                        buf = buf[idx + 1:]
                        line = line_b.decode('utf-8', errors='replace').rstrip('\r')
                        if line.strip() == '':
                            continue
                        # 【v5.1.3】Anthropic SSE -> OpenAI SSE 逐行转换
                        if _anth_hit and line.startswith('data:'):
                            try:
                                from common.anthropic_adapter import anthropic_sse_line_to_openai_chunk
                                _ck = anthropic_sse_line_to_openai_chunk(line)
                                if _ck is None or _ck == 'DONE':
                                    continue
                                line = 'data: ' + json.dumps(_ck, ensure_ascii=False)
                            except (ImportError, AttributeError, TypeError, ValueError, KeyError) as _sae:
                                log.info('[ProxyStream] anthropic sse convert error: %r' % _sae)
                        self.wfile.write((line + '\n').encode('utf-8'))
                        if line.startswith('data:'):
                            self.wfile.write(b'\n')
                            self.wfile.flush()
                            _zpb_sse_lines.append(line)
                            # 【链路统计】首个 data 块到达 = 首字时间
                            if '_mls_first' not in dir():
                                _mls_first = True
                                _mls_ttft = (time.time() - _mls_t0) * 1000.0
                # 冲刷残余
                rest = buf.decode('utf-8', errors='replace').strip()
                if rest:
                    self.wfile.write((rest + '\n\n').encode('utf-8'))
                self.wfile.write(b'data: [DONE]\n\n')
                self.wfile.flush()
                # ===== 朱峰通道计费：流结束后按 usage 结算（2026-09-20）=====
                try:
                    import zf_proxy_billing as _zpb2
                    _uid, _ = _zpb2.identify_user(headers, payload)
                    _usage = _zpb2.extract_usage_from_sse('\n'.join(_zpb_sse_lines))
                    if _usage is None:
                        # 流式无 usage：按最后聚合 chunk 粗估回复长度
                        _zpb2.settle(_uid, {'prompt_tokens': 0, 'completion_tokens': min(200000, len(''.join(_zpb_sse_lines)) // 40)},
                                     model=str(payload.get('model') or ''),
                                     request_id=str(body.get('_request_id') or ''), meta={'via': 'proxy_stream', 'est': True},
                                     target_url=str(target_url or ''))
                    else:
                        _zpb2.settle(_uid, _usage, model=str(payload.get('model') or ''),
                                     request_id=str(body.get('_request_id') or ''), meta={'via': 'proxy_stream'},
                                     target_url=str(target_url or ''))
                except Exception as _zpb_e:
                    logging.debug('[zf_proxy_billing] stream settle skip: %s' % _zpb_e)
                # 【链路统计】流式完成：记录首字延迟 + 完成速率
                try:
                    import model_link_stats as _mls
                    _mls_ctok = None
                    try:
                        _mls_u = _zpb2.extract_usage_from_sse('\n'.join(_zpb_sse_lines))
                        if isinstance(_mls_u, dict):
                            _mls_ctok = _mls_u.get('completion_tokens')
                    except (AttributeError, TypeError, ValueError) as e:  # 吞异常治理 2026-12-02 bravo
                        _dbg("server/routes/mixin_proxy_stream.py:L581", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
                    if _mls_ctok is None:
                        _mls_ctok = max(1, len(''.join(_zpb_sse_lines)) // 40)
                    _mls.record(str(payload.get('model') or 'unknown'), True,
                                ttft_ms=_mls_ttft,
                                dur_ms=(time.time() - _mls_t0) * 1000.0,
                                completion_tokens=_mls_ctok)
                except (sqlite3.Error, OSError, TypeError, ValueError):
                    logging.debug('[model_link_stats] stream skip', exc_info=True)
            except sock_errs: logging.debug("swallow", exc_info=True)
            except (OSError, ValueError, TypeError) as e:
                log.info(f'[ProxyStream] stream error: {e}')
            finally:
                try:
                    resp.close()
                except OSError:
                    logging.debug("swallow", exc_info=True)
        except Exception as e:  # 宽捕理由：流式实现顶层边界，任何异常需转错误响应而非断连（治理v2措施3登记）
            log.error(f'[ProxyStream] 异常: {e}')
            try:
                                self._send_json({'ok': False, 'error': str(e), 'status': 0})
            except OSError:
                logging.debug("swallow", exc_info=True)
    # ===== 鍋ュ悍妫€鏌?=====

    def _load_loop_mode_system(self, loop_mode, project_root=None):
        """根据 loop_mode 读取 public/prompts/模式X_XXX/ 下所有 .txt 拼接成 system prompt。
        返回 None 表示不注入。带 mtime 缓存,文件改动自动失效。
        project_root: 对话关联项目的真实路径(projects.folder_path),
                      用于把提示词模板里的 {PROJECT_ROOT} 替换为项目路径;缺省回落 BASE_DIR。"""
        mode_key = str(loop_mode).strip()

        # ===== 插件模式优先：modes/<id>/ 的 manifest 注册了系统提示词 =====
        try:
            import mode_loader
            _p = mode_loader.get_prompt(mode_key)
            if _p:
                root_for_prompt = (project_root or BASE_DIR).replace('\\', '\\\\')
                _p = _p.replace('{PROJECT_ROOT}', root_for_prompt)
                base_for_prompt = BASE_DIR.replace('\\\\', '\\\\\\\\')
                return _p.replace('{BASE_ROOT}', base_for_prompt)
        except (TypeError, ValueError, AttributeError) as _me:
            log.info('[ModeLoader] prompt lookup failed for %s: %s' % (mode_key, _me))

        mode_dir_name = _LOOP_MODE_DIR.get(mode_key)
        if not mode_dir_name:
            return None
        mode_dir = os.path.join(_PUBLIC_DIR, 'prompts', mode_dir_name)
        if not os.path.isdir(mode_dir):
            return None

        # 收集所有 .txt 文件,按文件名排序保证顺序稳定
        try:
            files = sorted(f for f in os.listdir(mode_dir) if f.lower().endswith('.txt'))
        except OSError:
            return None
        if not files:
            return None

        # 计算提示词指纹(所有 .txt 的 mtime+size)。
        # 修复:原实现用目录 mtime 做缓存键,Windows 上修改文件内容不更新目录 mtime,
        # 导致改提示词后不重启服务器缓存永不失效
        fingerprint_parts = []
        for fname in files:
            fpath = os.path.join(mode_dir, fname)
            try:
                st = os.stat(fpath)
                fingerprint_parts.append('%s:%d:%d' % (fname, int(st.st_mtime), st.st_size))
            except OSError:
                continue
        fingerprint = '|'.join(fingerprint_parts)

        # 缓存键加入项目路径:不同项目 {PROJECT_ROOT} 替换结果不同,
        # 只按 mode_key 缓存会导致第二个项目复用第一个项目的替换结果(错路径 bug)
        cache_key = mode_key + '::' + str(project_root or '')
        with _PROMPTS_CACHE_LOCK:
            cached = _PROMPTS_CACHE.get(cache_key)
            if cached and cached[0] == fingerprint:
                return cached[1]

        # 拼装所有 .txt,用文件名作为小标题分隔
        parts = []
        for fname in files:
            fpath = os.path.join(mode_dir, fname)
            try:
                with open(fpath, 'r', encoding='utf-8-sig') as f:
                    content = f.read().strip()
            except (OSError, UnicodeDecodeError):
                continue
            if not content:
                continue
            # 提取文件名主名作为小标题(去掉 .txt 和数字前缀)
            title = os.path.splitext(fname)[0]
            if len(title) > 3 and title[2] == '_' and title[:2].isdigit():
                title = title[3:]
            parts.append(f"【{title}】\n{content}")

        if not parts:
            return None
        full = "\n\n---\n\n".join(parts)

        # ===== {PROJECT_ROOT} 替换:用对话关联项目的真实路径,缺省回落 BASE_DIR =====
        root_for_prompt = (project_root or BASE_DIR).replace('\\', '\\\\')
        full = full.replace('{PROJECT_ROOT}', root_for_prompt)
        # ===== {BASE_ROOT} 替换:恒为软件安装根目录(含盘符),不随项目变化 =====
        base_for_prompt = BASE_DIR.replace('\\\\', '\\\\\\\\')
        full = full.replace('{BASE_ROOT}', base_for_prompt)

        with _PROMPTS_CACHE_LOCK:
            _PROMPTS_CACHE[cache_key] = (fingerprint, full)
        return full


