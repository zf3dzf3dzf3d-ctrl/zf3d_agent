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
from routes.mixin_base import MixinBase


from routes.mixin_proxy_stream import MixinProxyStream
import logging
import sqlite3  # 【治理v2措施3】异常收窄显式依赖，不依赖星号导入带来
from util_log import get_logger

log = get_logger('proxy')

# ===== egress 出域内容扫描开关（四级隐私防护 P1-2，2026-11-23）=====
# 默认关：LLM 请求体常含用户文本（密钥样例、正则示例、教程代码等），敏感模式扫描易误伤正常对话；
# 仅高敏环境显式设环境变量 ZF_EGRESS_SCAN=1 开启。读一次即模块级缓存，进程内不热更新；
# 未开启时代码路径零开销（不 import、不扫描、直接放行）。
_EGRESS_SCAN_ON = (str(os.environ.get('ZF_EGRESS_SCAN') or '') == '1')

# 密钥—端点绑定拒绝的留痕限频（kind -> 上次留痕时刻）；热重载会重置，无碍
_BIND_AUDIT_TS = {}


class MixinProxy(MixinProxyStream, MixinBase):
    # ===== 【掩码密钥修复】前端拿到的 key 是脱敏掩码（••••xxxx），发请求前换回真实 key =====
    # 【A5-3 已落地 20261123 收尾轮】key-id 协议：前端对掩码 key 改发 `Bearer keyid:<线路名>`
    # （encodeURIComponent），服务端按 api_keys.json / models.json 的名称映射换回真 key——
    # 同源脚本枚举掩码尾4位再反查真 key 的凭据出域通道就此关闭。
    # ****尾4位 反查保留为旧前端缓存/第三方调用方的兼容兜底。
    @staticmethod
    def _unmask_auth_headers(headers, target_url=''):
        """若 Authorization 为 keyid 协议或掩码格式（••••/**** 前缀），换回真实密钥。

        【密钥—端点绑定 2026-11-24】反查出的真实密钥只发给该线路 baseUrl/endpoint 配置的主机。
        目标主机对不上、线路查不到端点、或 target_url 缺失时一律不还原——掩码原样转发，
        由上游按 401 处理（宁可少给不可错给）。本机调用方从此无法借代理把真实密钥带去
        该线路配置之外的任意外部地址。"""
        import re
        try:
            import urllib.parse as _up
            tgt_host = (_up.urlparse(str(target_url or '')).hostname or '').lower()
        except ValueError:
            tgt_host = ''
        try:
            import model_config as _mc
        except ImportError:
            return
        auth_k = None
        for k in headers:
            if k.lower() == 'authorization':
                auth_k = k
                break
        if not auth_k:
            return
        val = headers.get(auth_k) or ''
        sval = str(val).strip()

        def _bind_refused(kind, ident):
            # 绑定不通过不还原；限频留痕（同一来源 10 秒内只记一条），防审计链被灌水
            now = time.time()
            if now - _BIND_AUDIT_TS.get(kind, 0) < 10:
                return
            _BIND_AUDIT_TS[kind] = now
            log.info('[Proxy] 密钥—端点绑定拒绝还原(%s)，目标主机=%r，掩码原样转发' % (kind, tgt_host[:60]))
            try:
                import audit_chain
                audit_chain.record('proxy_key_bind', 'refused', {'kind': kind,
                                                                 'target_host': tgt_host[:60]},
                                   actor='local', level='warn')
            except (ImportError, OSError, TypeError) as _ae:
                log.info('[Proxy] 绑定拒绝未入审计链: %s' % _ae)

        # key-id 协议分支：Bearer keyid:<线路名> → 按名称映射换回真 key
        if sval.startswith('Bearer keyid:'):
            try:
                import urllib.parse as _up
                kid = _up.unquote(sval[len('Bearer keyid:'):]).strip()
                if kid:
                    real = ((_mc._load_keys_map() or {}).get(kid)
                            or (_mc._load_model_file_keys() or {}).get(kid))
                    if real and tgt_host and (tgt_host in (_mc.hosts_for_names([kid]) or set())):
                        headers[auth_k] = 'Bearer ' + str(real)
                    elif real:
                        _bind_refused('keyid', kid)
            except (OSError, ValueError, KeyError, TypeError, AttributeError): logging.debug("swallow", exc_info=True)
            return
        is_masked = ('••••' in sval) or bool(re.match(r'^Bearer .{0,8}\*{4}', sval))
        if not is_masked:
            return
        tail = sval[-4:].strip()
        try:
            entries = _mc.find_key_entries_by_tail(tail)
            if not entries:
                # 兜底：末4位大小写/空白不一致时忽略大小写再匹配
                tl = tail.lower()
                entries = [(n, k) for n, k in _mc.find_key_entries_by_tail(tl)
                           if str(k).lower().endswith(tl)]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            entries = []
            logging.debug("swallow", exc_info=True)
        picked = None
        if tgt_host:
            # hosts_for_names 是纯函数（内部自带防护）；这里不再包一层宽泛捕获——
            # 万一有异常，外层调用点的兜底接住，掩码原样转发，方向安全。
            for name, key in entries:
                if tgt_host in (_mc.hosts_for_names([name]) or set()):
                    picked = key
                    break
        if picked:
            headers[auth_k] = 'Bearer ' + picked
        elif entries:
            _bind_refused('tail', tail)

    # =================== [ChatGate] 对话串行管理器接入 ===================
    # 所有发往大模型的请求必须先过闸门（chat_gate.py）：
    #   1) 全局同一时刻至多 1 个请求在与大模型通信（严格串行，不打架）；
    #   2) 相邻两个请求的"起跑时刻"之间至少隔 gap 秒（面板可调，默认 2s）；
    #   3) 每个对话框(_box_id)可在独立面板单独放行/禁用，全程可监控。
    # 面板地址：/gate-panel.html  控制 API：POST /api/gate/control
    def _gate_acquire(self, body, entry):
        """过闸门，返回 ticket；被拒时抛 chat_gate.GateRejected。
        v4：从 _target_url 提取接口域名作为模型分组键（provider），
        闸门据此把不同大模型瓜分到互不相交的车道组。"""
        import chat_gate
        box_id = ''
        try:
            box_id = str(body.get('_box_id') or body.get('box_id') or '')
        except (AttributeError, TypeError):
            box_id = ''
        engine = ''
        model = ''
        provider = ''
        try:
            engine = str(body.get('_engine') or '')
            model = str((body.get('_body') or {}).get('model') or '')
            from urllib.parse import urlparse
            provider = urlparse(str(body.get('_target_url') or '')).hostname or ''
        except (AttributeError, TypeError, ValueError): logging.debug("swallow", exc_info=True)
        return chat_gate.acquire(box_id, engine=engine, model=model,
                                  entry=entry, provider=provider)

    def _gate_reject_response(self, exc):
        """闸门拒绝：统一 JSON 错误响应（流式未握手前也是 JSON，前端可读）。"""
        try:
            code = int(getattr(exc, 'http_code', 503))
        except (TypeError, ValueError):
            code = 503
        self._send_json({'ok': False, 'gate': True, 'error': str(exc)}, code)

    def _handle_proxy(self):
        try:
            body = self._read_body()
        except (ValueError, OSError, AttributeError):
            body = {}
        import chat_gate
        # 【2026-10-16 解耦修复】「测试连通」请求（_connect_test=true）完全绕过闸门：
        # 本地模型测试与朱峰官网线路是两条独立的线，测试不该进对话闸门排队，
        # 否则测试会被官网线路正在处理的请求卡住直到 120s 超时（反之也会卡住官网线路）。
        if (body or {}).get('_connect_test'):
            try:
                return self._handle_proxy_impl()
            except Exception as _e:
                log.info('[ChatGate] 连通测试直通(未过闸): %s' % _e)
                raise
        _ticket = None
        try:
            _ticket = self._gate_acquire(body or {}, 'proxy')
        except chat_gate.GateRejected as _gr:
            self._gate_reject_response(_gr)
            return
        except Exception as _ge:
            # 闸门自身异常不阻断业务（放行直通），避免管理器故障导致整个系统不可用
            log.error('[ChatGate] 闸门异常(直通放行): %s' % _ge)
        _ok, _err = True, ''
        self._gate_net_err = ''   # 【v4.2让道】每请求清零（keep-alive 连接复用安全）
        # 【v4.9 心跳续期】聚合（非流式）路径同样续期：长思考常走此路，曾全被 5 分钟硬杀。
        # 续期有上限（30次×60s=30分钟），上游真挂死时到期后闸门仍会回收，不会永占车道。
        _hb_stop = None
        if _ticket:
            import threading as _th
            _hb_stop = _th.Event()
            def _hb_loop(t=_ticket, stop=_hb_stop, max_beats=30):
                import chat_gate as _cg
                for _ in range(max_beats):
                    if stop.wait(60):
                        return
                    _cg.touch(t)
            _th.Thread(target=_hb_loop, daemon=True,
                       name='gate-hb-%s' % _ticket[:12]).start()
        try:
            return self._handle_proxy_impl()
        except Exception as _e:
            _ok, _err = False, str(_e)
            raise
        finally:
            if _hb_stop:
                _hb_stop.set()
            if _ticket:
                # 【v4.2让道】impl 内网络级失败被消化为正常响应时，靠打标传递给闸门
                _net_err = getattr(self, '_gate_net_err', '')
                try:
                    chat_gate.release(_ticket, ok=_ok and not _net_err,
                                      error=_err or _net_err)
                except Exception: logging.debug("swallow", exc_info=True)
    def _handle_proxy_stream(self):
        try:
            body = self._read_body()
        except (ValueError, OSError, AttributeError):
            body = {}
        import chat_gate
        _ticket = None
        try:
            _ticket = self._gate_acquire(body or {}, 'proxy_stream')
        except chat_gate.GateRejected as _gr:
            self._gate_reject_response(_gr)
            return
        except Exception as _ge:
            log.error('[ChatGate] 闸门异常(直通放行): %s' % _ge)
        _ok, _err = True, ''
        self._gate_net_err = ''   # 【v4.2让道】每请求清零
        # 【v4.8 心跳续期】流式请求运行期间周期性 touch，长思考/长流式不再被 5 分钟硬杀
        _hb_stop = None
        if _ticket:
            import threading as _th
            _hb_stop = _th.Event()
            def _hb_loop(t=_ticket, stop=_hb_stop, max_beats=30):
                import chat_gate as _cg
                for _ in range(max_beats):
                    if stop.wait(60):
                        return
                    _cg.touch(t)
            _th.Thread(target=_hb_loop, daemon=True,
                       name='gate-hb-%s' % _ticket[:12]).start()
        try:
            return self._handle_proxy_stream_impl()
        except Exception as _e:
            _ok, _err = False, str(_e)
            raise
        finally:
            if _hb_stop:
                _hb_stop.set()
            if _ticket:
                _net_err = getattr(self, '_gate_net_err', '')
                try:
                    chat_gate.release(_ticket, ok=_ok and not _net_err,
                                      error=_err or _net_err)
                except Exception: logging.debug("swallow", exc_info=True)
    def _handle_proxy_impl(self):
        try:
            body = self._read_body()
            # [2026-10-26 修复2] 自建模型走朱峰中转：前端只带 _relay=<线路id> 未带 _target_url，
            # 此前直接 400 Missing _target_url。现按 _relay 从 zf_models_cache.json 自动补中转地址。
            if not body.get('_target_url') and body.get('_relay'):
                try:
                    _cache_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'zf_models_cache.json')
                    _cache = None
                    if not os.path.exists(_cache_path):
                        # [2026-10-26 换机兜底] 冷启动缓存缺失：先触发一次官方模型同步，避免首启即 400
                        try:
                            import importlib.util as _ilu
                            _spec = _ilu.spec_from_file_location('zf_model_sync_diag', os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'zf_model_sync.py'))
                            _mod = _ilu.module_from_spec(_spec)
                            _spec.loader.exec_module(_mod)
                            _mod.sync()
                            log.info('[Proxy][relay-fix] 缓存缺失，已触发 zf_model_sync 同步一次')
                        except Exception as _sync_e:
                            log.error('[Proxy][relay-fix] 缓存缺失且同步失败: %r' % _sync_e)
                    if _cache is None:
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
                        # [2026-10-26 修复4] id 归一化匹配：前端线路 id(如 zfglm-flash) 与官方缓存 id(如 zf-glm-flash)
                        # 去除分隔符后模糊匹配，避免精确等值失配导致 Missing _target_url 400。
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
                            for _bb in ('_body',):
                                if isinstance(body.get(_bb), dict) and not body[_bb].get('model'):
                                    body[_bb]['model'] = str(_first_model)
                            target_url = body['_target_url']
                            log.info('[Proxy][relay-fix] _target_url auto-filled from _relay=%s -> %s' % (_rid, target_url[:90]))
                except (TypeError, ValueError, KeyError, AttributeError) as _rf_e:
                    log.info('[Proxy][relay-fix] skip: %r' % _rf_e)
            # [2026-09-11 fix] 兼容 {endpoint, headers, payload} 简化格式（此前 Missing _target_url -> 401）
            if not body.get('_target_url') and body.get('endpoint'):
                body = {'_target_url': body.get('endpoint'),
                        '_method': body.get('method', 'POST'),
                        '_headers': body.get('headers') or {},
                        '_body': body.get('payload') or {}}
            target_url = body.get('_target_url', '')
            method = body.get('_method', 'POST')
            headers = body.get('_headers', {})
            payload = body.get('_body', {})
            # 【P2#64 修复 2026-12-04 delta】/api/proxy 回环自指拦截 + 敏感头收敛：
            # 1) 回环目标且端口==本服务监听端口 → 403（防经代理回打自身管理 API，
            #    绕过 Origin/CSRF 防线；本地模型 Ollama 等端口不受影响）。
            # 2) _headers 前端可控：剥离 hop-by-hop 与伪造头（host/content-length/
            #    connection/transfer-encoding/x-forwarded-* 等），防请求走私与自指伪造。
            try:
                import urllib.parse as _up64
                _tp = _up64.urlsplit(target_url)
                _thost = (_tp.hostname or '').lower()
                _tport = _tp.port or (443 if _tp.scheme == 'https' else 80)
                _own_port = getattr(self.server, 'server_address', (None, None))[1]
                if _thost in ('127.0.0.1', '::1', 'localhost') and _own_port and _tport == _own_port:
                    log.info('[Proxy][P2#64] 拦截回环自指目标 %s:%s' % (_thost, _tport))
                    self._send_json({'ok': False, 'error': '禁止经代理访问本服务自身端口（SSRF 自指防护）'}, 403)
                    return
                _drop = {'host', 'content-length', 'connection', 'transfer-encoding',
                         'keep-alive', 'proxy-authorization', 'proxy-connection',
                         'forwarded', 'x-forwarded-for', 'x-forwarded-host',
                         'x-forwarded-proto', 'x-real-ip'}
                if isinstance(headers, dict):
                    headers = {k: v for k, v in headers.items()
                               if str(k).lower() not in _drop}
            except Exception as _s64_e:
                log.info('[Proxy][P2#64] guard skip: %r' % _s64_e)

            # ===== 朱峰通道计费网关：预检身份+余额（2026-09-20）=====
            # 【解耦】连通测试(_connect_test)不走计费/审核预检，测试只测连通性
            if not body.get('_connect_test'):
                try:
                    import zf_proxy_billing as _zpb
                    _reject = _zpb.precheck(target_url, headers, payload)
                    if _reject:
                        self._send_json({'ok': False, 'error': _reject['err']}, status=_reject['status'])
                        return
                except Exception as _zpb_e:
                    logging.debug('[zf_proxy_billing] precheck skip: %s' % _zpb_e)
            # ===== kill_switch 总闸接线（四级隐私防护 P1-3，2026-11-23）=====
            # 位置：计费 precheck 之后、真正出网之前；总闸开启时连连通测试也一并停（总闸=全停）。
            # 覆盖本函数后续所有出网路径（agent_loop 引擎循环、直连透传）。
            # 注：上游响应内容扫描仍不在此拦截（误伤面大）；请求体摘要扫描见下方（默认关，ZF_EGRESS_SCAN=1 才启用）。
            # 【P2#67 修复 2026-12-04 delta】总闸检查自身异常改 fail-closed：
            # 原逻辑 except→skip=放行，kill_switch 读取失灵即总闸失效。总闸语义=安全侧，
            # 检查不了就当开启处理（拒绝出网），绝不静默放行。
            try:
                import kill_switch as _ks
                _ks_on = _ks.is_on()
            except Exception as _ks_e:
                log.warning('[Proxy] kill_switch check error -> fail-closed 拒绝出网: %r' % _ks_e)
                _ks_on = True
            if _ks_on:
                log.info('[Proxy] kill_switch ON, 拒绝出网 -> %s' % str(target_url or '')[:80])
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
                    # 【P2#66 调用点缓解 2026-12-04 delta】base64 夹带绕过缓解：
                    # 提取正文中疑似 b64 片段解码后一并送扫（egress_gate.py 本体只读保护
                    # 不可改，先在消费点堵住"base64 编码即可走私敏感内容过闸"的路径）。
                    try:
                        import base64 as _b64m
                        import re as _rem
                        _b64_extra = []
                        for _tok in _rem.findall(r'[A-Za-z0-9+/]{40,}={0,2}', _eg_summary):
                            try:
                                _dec = _b64m.b64decode(_tok + '=' * (-len(_tok) % 4))
                                _txt = _dec.decode('utf-8', 'ignore')
                                if _txt and sum(c.isprintable() for c in _txt) / max(len(_txt), 1) > 0.7:
                                    _b64_extra.append(_txt)
                            except Exception:
                                continue
                        if _b64_extra:
                            _eg_summary = (_eg_summary + ' | b64decoded: '
                                           + ' | '.join(_b64_extra))[:6000]
                    except Exception:
                        pass
                    _eg_ret = _eg.check('net', target_url, _eg_summary, actor='proxy')
                    if isinstance(_eg_ret, dict) and _eg_ret.get('decision') == 'block':
                        log.info('[Proxy] egress scan block -> %s | %s' % (str(target_url or '')[:80], _eg_ret.get('reason', '')))
                        self._send_json({'ok': False, 'error': '出网内容扫描拦截: %s' % _eg_ret.get('reason', '')}, 503)
                        return
                except Exception as _eg_e:
                    # 【P2#67 修复 2026-12-04 delta】扫描已显式开启（ZF_EGRESS_SCAN=1）时
                    # 扫描器异常改 fail-closed（原 fail-open 静默放行：高敏环境开关开着
                    # 却因异常失控出域，违背开关初衷）。
                    log.warning('[Proxy] egress scan error -> fail-closed 拒绝出网: %r' % _eg_e)
                    self._send_json({'ok': False, 'error': '出网内容扫描器异常，已按安全策略拒绝本次出网（fail-closed）'}, 503)
                    return
            try:
                import roles_db as _rdb
                _bid = str(body.get('_box_id') or body.get('box_id')
                           or payload.get('_box_id') or payload.get('box_id') or '')
                _rdb.inject_role_into_payload(payload, _bid)
                payload.pop('_box_id', None); payload.pop('box_id', None)
            except (ImportError, OSError, AttributeError, TypeError, ValueError, KeyError) as _re_err:
                log.info('[RolesDB] proxy inject skip: %s' % _re_err)

            # [2026-09-11 fix3] 思考型模型兜底：max_tokens 过小会被 reasoning 耗尽，
            # 导致 finish_reason=length & content_len=0 空回复（日志出现102次）。
            # 非流式 chat 请求且 max_tokens < 8192 时自动放大到 8192。
            try:
                if (isinstance(payload, dict) and payload.get('model')
                        and isinstance(payload.get('messages'), list)
                        and not payload.get('stream')):
                    _mt = payload.get('max_tokens')
                    if _mt and int(_mt) < 8192:
                        payload['max_tokens'] = 8192
                        log.info('[Proxy][fix3] max_tokens %s -> 8192 (model=%s)' % (_mt, payload.get('model')))
            except (TypeError, ValueError, KeyError, AttributeError) as _e:
                log.info('[Proxy][fix3] skip: %s' % _e)

            # 【2026-10-26 修复】官方中转线路（zf_models_relay）需要 X-ZF-Key + X-ZF-User 鉴权，
            # 非流式路径原先未注入，导致 relay 返回 401 unauthorized [diag] no-key | loginUid=0
            # 【P0-2 修复 2026-11-23】判定改 _is_zf_relay_url 固定域名精确匹配，
            # 旧子串判定 'zf_models_relay' in url 可被 https://evil.com/?x=zf_models_relay 骗凭据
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
                            _dbg("server/routes/mixin_proxy.py:L402", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
                except Exception as _zf_e:  # 宽捕理由：relay 状态未知时降级不注入，任何失败不得阻断代理主链（治理v2措施3登记）
                    log.info('[Proxy] relay header inject failed: %r' % _zf_e)

            if not target_url:
                # ===== 详细诊断：记录原始请求体 + headers 摘要，便于排查 endpoint 丢失问题 =====
                try:
                    body_keys = list(body.keys()) if isinstance(body, dict) else []
                    body_preview = json.dumps(body, ensure_ascii=False)[:500] if isinstance(body, dict) else str(body)[:500]
                except (TypeError, ValueError):
                    body_keys = []
                    body_preview = '<无法序列化>'
                header_names = list(headers.keys()) if isinstance(headers, dict) else []
                auth_hdr = headers.get('Authorization', '') if isinstance(headers, dict) else ''
                diag = 'Missing _target_url | body_keys=%s | headers=%s | auth_len=%d | body_preview=%s' % (
                    body_keys, header_names, len(auth_hdr), body_preview
                )
                log.info('[PROXY_DIAG] ' + diag)
                self._send_error(diag, 400)
                return

            # ===== 安全：SSRF 防护，禁止代理到内网地址 =====
            if not _ssrf_check_url(target_url):
                log.info('[Security] blocked SSRF attempt -> %s' % target_url[:100])
                self._send_json({'ok': False, 'error': 'Forbidden: 内网地址不允许通过代理访问'}, 403)
                return

            # ===== 底层引擎预处理（server/engines/ 可插拔，默认 zf_core）=====
            _eng_id = ''
            try:
                import engines_loader
                _eng_id = str(body.get('_engine') or '') or engines_loader.DEFAULT_ENGINE
                try:
                    from routes.mixin_base import db_write_log
                    db_write_log('info', str(body.get('_box_id') or ''), 'engine-request',
                                 '请求进入引擎: %s | target=%s' % (_eng_id, str(target_url)[:80]))
                except (ImportError, sqlite3.Error, OSError, TypeError): logging.debug("swallow", exc_info=True)
                _eng_ctx = {'payload': payload, 'headers': headers,
                            'target_url': target_url, 'project_path': body.get('_project_path'),
                            '_box_id': str(body.get('_box_id') or ''),
                            '_session_id': str(body.get('_session_id') or body.get('_box_id') or '')}
                _eng_ret = engines_loader.run_engine(_eng_id, (payload or {}).get('messages'), _eng_ctx)
                # ===== 自动派发：对端版本的修复请求注入到本次 AI 对话 =====
                try:
                    import repair_inject as _rinj
                    _rinj.inject_into_payload(payload)
                except Exception as _rinj_err:
                    log.error('[RepairInject] 非流式路径注入异常: %s' % _rinj_err)
                if isinstance(_eng_ret, dict):
                    if isinstance(_eng_ret.get('payload'), dict):
                        payload = _eng_ret['payload']
                    if isinstance(_eng_ret.get('headers'), dict):
                        headers = _eng_ret['headers']
                    if _eng_ret.get('target_url'):
                        target_url = _eng_ret['target_url']
            except Exception as _ee:
                log.info('[Engine] preprocess error (fallback passthrough): %s' % _ee)

            # ===== local_loop 引擎：服务端 agent 循环（codex 式单步节奏）=====
            # 引擎带自有工具集时，由 common/agent_loop 驱动「调模型→执行工具→回填→再调模型」
            # 直到无工具调用或 MAX_TURNS，直接把最终 OpenAI 兼容响应返回前端。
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
                        # 还原掩码密钥供循环内上游调用（密钥—端点绑定：只对本线路主机还原）
                        try:
                                                        self._unmask_auth_headers(_headers, target_url)
                        except Exception:
                            logging.debug("swallow", exc_info=True)
                        if not any(k.lower() == 'user-agent' for k in _headers):
                            _headers['User-Agent'] = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
                        _loop_ctx = {'payload': payload, 'headers': _headers,
                                     'target_url': target_url,
                                     'project_path': body.get('_project_path'),
                                     '_session_id': str(body.get('_session_id') or body.get('session_id') or body.get('_box_id') or ''),
                                     '_box_id': str(body.get('_box_id') or '')}
                        # ===== L5 trace 全链路（alpha 2026-12-06 组 collab_1796559924270_f5f0）=====
                        # 生产 agent_loop 单点 trace 生命周期：run=trace，journal 起止行 +
                        # trace JSONL（type=run_event 镜像 start/finish）。失败静默不伤主链路。
                        try:
                            import run_journal as _rj
                            _loop_ctx['_trace_id'] = _rj.run_started(
                                'al-%d' % int(time.time() * 1000), 'agent_loop',
                                session=_loop_ctx.get('_session_id') or '',
                                meta={'engine': _eng_id, 'box': str(body.get('_box_id') or '')})
                        except Exception:
                            _loop_ctx['_trace_id'] = ''
                        _final = _agent_loop.run_agent_loop(
                            _eng_id, _eng_mod, (payload or {}).get('messages'), _loop_ctx)
                        try:
                            import run_journal as _rj2
                            _rj2.run_finished(_loop_ctx.get('_trace_id') or '', 'agent_loop', 'done',
                                              result_snip=str((((_final or {}).get('choices') or [{}])[0].get('message') or {}).get('content') or '')[:400],
                                              trace_id=_loop_ctx.get('_trace_id') or '')
                        except Exception:
                            pass
                        # ===== 引擎循环审计日志：把每轮工具调用写入 app_logs 便于排查 =====
                        try:
                            from routes.mixin_base import db_write_log
                            _turns = []
                            for _m in (payload or {}).get('messages') or []:
                                if isinstance(_m, dict) and _m.get('role') == 'tool':
                                    _turns.append(str(_m.get('content') or '')[:120])
                            db_write_log('info', str(body.get('_box_id') or ''), 'engine-loop-done',
                                         '引擎 %s agent循环完成 | 工具结果数=%d' % (_eng_id, len(_turns)))
                        except (TypeError, KeyError, AttributeError, sqlite3.Error, OSError): logging.debug("swallow", exc_info=True)
                        self._send_json({'ok': True, 'status': 200, 'data': _final})
                        return
                except Exception as _le:
                    log.info('[Engine] agent_loop error (fallback to passthrough): %s' % _le)
                    try:
                        from routes.mixin_base import db_write_log
                        db_write_log('error', str(body.get('_box_id') or ''), 'engine-loop-error',
                                     '引擎 %s agent循环异常回退透传: %s' % (_eng_id, str(_le)[:200]))
                    except Exception: logging.debug("swallow", exc_info=True)
                    # 失败回退普通转发（payload 已被引擎预处理，仍可直连一次）
                    # 【修复】还原被清掉的前端全局工具定义，否则回退后模型收不到任何工具
                    if _saved_tools is not None:
                        payload['tools'] = _saved_tools
                    if _saved_choice is not None:
                        payload['tool_choice'] = _saved_choice

            # ===== 【P1-2 施工队】race worktree 强绑定（P1-2修复：提到 loop_mode 条件之外无条件执行；
            # 此前藏在 `if loop_mode is not None` 内，会话未带 _loop_mode 时绑定不生效，
            # _project_id 会把 cwd 拉回主线。失败直接 400 返回，不走 fallback 直连防漂移）=====
            if body.get('_race_worktree'):
                try:
                    from engines.common.project_ctx import resolve_race_worktree as _rrw
                    _rrw(body)
                except Exception as _rw_err:
                    log.error('[Security][race] worktree 校验失败: %s' % _rw_err)
                    self._send_json({'ok': False, 'error': str(_rw_err)}, 400)
                    return

            # ===== 注入 system prompt(根据 _loop_mode 读 public/prompts/模式X/ 下的 .txt)=====
            loop_mode = body.get('_loop_mode', None)
            if loop_mode is not None and isinstance(payload, dict) and 'messages' in payload:
                # {PROJECT_ROOT} 用对话绑定项目的真实路径替换（阶段C步骤2，见 joined_check 同款逻辑）
                # 【阶段C步骤2】先按 body._project_id 从 DB 查权威项目根
                try:
                    from engines.common.project_ctx import resolve_project_root_from_body as _rp
                    _rp(body)
                except Exception as _pe:
                    logging.debug('project_ctx skip: %s' % _pe)
                sys_content = self._load_loop_mode_system(str(loop_mode), body.get('_project_path'))
                if sys_content:
                    msgs = payload['messages']
                    if isinstance(msgs, list):
                        # 【角色保护】msgs[0] 若是角色注入的 system（带【角色设定·】标记），不要覆盖，
                        # 改为插到其后，角色人设始终保持在最前
                        if msgs and isinstance(msgs[0], dict) and msgs[0].get('role') == 'system' \
                                and '【角色设定·' in str(msgs[0].get('content') or ''):
                            msgs.insert(1, {'role': 'system', 'content': sys_content})
                        elif msgs and isinstance(msgs[0], dict) and msgs[0].get('role') == 'system':
                            msgs[0]['content'] = sys_content
                        else:
                            msgs.insert(0, {'role': 'system', 'content': sys_content})
                # ===== 批量工具调用纪律注入（性能优化：引导模型一回合发多个独立工具调用）=====
                try:
                    from engines.common.batch_discipline import BATCH_DISCIPLINE
                    if isinstance(msgs, list) and msgs and isinstance(msgs[0], dict) \
                            and isinstance(msgs[0].get('content'), str) \
                            and 'batch_tool_discipline' not in msgs[0]['content']:
                        msgs[0]['content'] += BATCH_DISCIPLINE
                except Exception: logging.debug("swallow", exc_info=True)
            # ===== 【对话臃肿提醒】有效提问>5 且 工具调用>150 时，无感注入提示建议新建对话 =====
            try:
                if isinstance(payload, dict) and isinstance(payload.get('messages'), list):
                    _msgs = payload['messages']
                    _user_msgs = [m for m in _msgs
                                  if isinstance(m, dict) and m.get('role') == 'user'
                                  and len(str(m.get('content') or '').strip()) >= 3]
                    _tool_msgs = [m for m in _msgs
                                  if isinstance(m, dict) and (m.get('role') == 'tool'
                                  or (isinstance(m.get('content'), list) and any(
                                      isinstance(_c, dict) and _c.get('type') == 'tool_use'
                                      for _c in m.get('content'))))]
                    if len(_user_msgs) > 5 and len(_tool_msgs) > 150:
                        _hint = (chr(10) + '---' + chr(10) +
                                 '【系统提示】当前对话已包含超过 5 个有效提问和 150 次工具调用，'
                                 '上下文非常臃肿，可能导致响应变慢、质量下降。建议新建一个对话继续任务。')
                        if _msgs and isinstance(_msgs[0], dict) and _msgs[0].get('role') == 'system':
                            if '【系统提示】当前对话已包含' not in str(_msgs[0].get('content') or ''):
                                _msgs[0]['content'] = str(_msgs[0].get('content') or '') + _hint
                                log.info('[FatigueHint] injected (user=%d tool=%d)' % (len(_user_msgs), len(_tool_msgs)))
            except Exception as _fh:
                log.info('[FatigueHint] skip: %s' % _fh)

            # 鏋勯€犺浆鍙戣姹?
                        # ===== 对话模式限制规则（private/chat_mode_rules.json，按模式强制执行）=====
            # 插件模式 limits 覆盖：插件 manifest 的 limits 段优先级最高
            _plugin_limits = None
            try:
                import mode_loader as _ml
                _plugin_limits = _ml.get_limits(loop_mode)
            except (ImportError, AttributeError, TypeError, ValueError):
                _plugin_limits = None
            if chat_mode_rules is not None:
                try:
                    payload = chat_mode_rules.enforce_request_rules(loop_mode, payload, overrides=_plugin_limits)
                except chat_mode_rules.RulesReject as _rr:
                    log.info('[ModeRules] rejected mode=%s: %s' % (_rr.mode, _rr))
                    self._send_json({
                        'ok': False,
                        'status': 400,
                        'error': '【模式规则限制】' + str(_rr),
                        'data': None
                    })
                    return
                except Exception as _re:
                    # 规则模块自身异常不阻断请求，退回原始 payload
                    log.info('[ModeRules] enforce error (skip): %s' % _re)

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
            # 安全：请求头值必须可编码为 latin-1（HTTP 标准）。
            # 先尝试将掩码密钥（••••xxxx）还原为真实密钥（密钥—端点绑定：只对本线路主机还原），
            # 仍无法编码才报错。
            try:
                self._unmask_auth_headers(headers, target_url)
            except (KeyError, TypeError, ValueError, AttributeError) as _um:
                log.info('[Proxy] unmask headers error: %s' % _um)

            # 【charlie 2026-11-29 课题A·辅助模型池韧性】跨请求 key 轮换：
            # unmask 后按「模型名+目标主机」查 key 池，换上池中最健康的 key
            # （跳过冷却中的），并发请求天然分摊到不同 key；成功/失败回填见
            # _kp_mark：429/401/403/5xx 冷却退避，实现轮换+退避+健康检查。
            # 池空/异常零打扰（密钥池防线在 _unmask_auth_headers，本层只做轮换）。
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
                        log.info('[Proxy][KeyPool] rotated key ...%s for %s'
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
                log.info('[Proxy][KeyGuard] 无Authorization头，放行 model=%s（如上游401请检查Key）' % _model_name)
            # 【v5.1.3】Anthropic 协议线路：转换请求体 + 换协议头（x-api-key / anthropic-version）
            _anth_hit = False
            try:
                from common.anthropic_adapter import adapt_proxy_request
                target_url, payload, headers, _anth_hit = adapt_proxy_request(target_url, payload, headers)
                if _anth_hit:
                    log.info('[Proxy] anthropic adapter -> %s' % target_url)
            except ImportError: logging.debug("swallow", exc_info=True)
            except Exception as _anth_e:
                log.info('[Proxy] anthropic adapter error: %r' % _anth_e)

            data = json.dumps(payload, ensure_ascii=True).encode('utf-8')
            req = urllib.request.Request(target_url, data=data, method=method)
            for hk, hv in headers.items():
                try:
                    str(hv).encode('latin-1')
                except UnicodeEncodeError:
                    self._send_json({
                        'ok': False, 'status': 0, 'data': None,
                        'error': ('请求头「%s」包含中文或特殊字符，无法发送。'
                                  '请到「设置大模型」检查该模型的 API Key / 接口地址是否误粘贴了中文说明文字。') % hk
                    })
                    return
                req.add_header(hk, hv)

            # 浏览器 UA 兜底：urllib 默认 UA (Python-urllib/3.x) 会被 Cloudflare 1010 拦截
            # （实测 miaomio.net 403 error code: 1010，加浏览器 UA 后 200 OK）
            if not any(k.lower() == 'user-agent' for k in headers):
                req.add_header('User-Agent', 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')
                req.add_header('Accept', 'application/json, text/plain, */*')

            # 鍙戦€佽姹傦紙甯﹁秴鏃讹級
            try:
                _mls_t0 = time.time()  # 【链路统计】起点
                resp = _urlopen_retry(req, timeout=(chat_mode_rules.get_request_timeout(loop_mode) if chat_mode_rules is not None else 300), tag='Proxy')
                resp_body = resp.read().decode('utf-8', errors='replace')
                resp_status = resp.getcode()
                # 【链路统计】成功/失败 + 耗时（非流式首字≈总耗时）
                try:
                    import model_link_stats as _mls
                    _mls.record(str(payload.get('model') or 'unknown'),
                                resp_status == 200,
                                dur_ms=(time.time() - _mls_t0) * 1000.0,
                                err=('HTTP %d' % resp_status) if resp_status != 200 else '')
                except (sqlite3.Error, OSError, TypeError, ValueError):
                    logging.debug('[model_link_stats] proxy skip', exc_info=True)
                if resp_status == 200:
                    try:
                        import network_guard
                        network_guard.report(True)  # 成功 → 断网计时清零
                    except Exception: logging.debug("swallow", exc_info=True)
                # 解析 JSON；若为 SSE 流式响应则逐行聚合
                # ===== 朱峰通道计费：成功后按 usage 结算（2026-09-20）=====
                try:
                    import zf_proxy_billing as _zpb2
                    _uid, _ = _zpb2.identify_user(headers, payload)
                    try:
                        _rd = json.loads(resp_body)
                    except Exception:
                        _rd = None
                    _usage = _zpb2.extract_usage(_rd) or _zpb2.extract_usage_from_sse(resp_body)
                    if _usage is None and _rd:
                        _usage = _zpb2.estimate_usage_fallback(payload, _rd)
                    _zpb2.settle(_uid, _usage, model=str(payload.get('model') or ''),
                                 request_id=str(body.get('_request_id') or ''), meta={'via': 'proxy'},
                                 target_url=str(body.get('_target_url') or ''))
                except Exception as _zpb_e:
                    logging.debug('[zf_proxy_billing] settle skip: %s' % _zpb_e)
                try:
                    resp_data = json.loads(resp_body)
                    # 非 SSE 响应：检测 finish_reason=length 并标记 _truncated
                    if isinstance(resp_data, dict) and isinstance(resp_data.get('choices'), list) and resp_data['choices']:
                        _c0 = resp_data['choices'][0]
                        if isinstance(_c0, dict) and _c0.get('finish_reason') == 'length':
                            resp_data['_truncated'] = True
                            _c0_msg = _c0.get('message') or {}
                            _c0_content = (_c0_msg.get('content') or '').strip() if isinstance(_c0_msg, dict) else ''
                            log.warning('[Proxy][WARN] 非SSE 输出被截断 finish_reason=length，content_len=%d' % len(_c0_content))
                except json.JSONDecodeError:
                    if resp_status == 200 and ('data:' in resp_body or 'data:' in resp_body.replace('\r', '')):
                        # 流式 SSE 响应：聚合 data: 行
                        sse_choices = []
                        content_parts = []
                        reasoning_parts = []  # 【修复5.1】GLM思考模式 reasoning_content 逐块拼接
                        tool_calls_acc = {}
                        finish_reason = None
                        for line in resp_body.replace('\r', '').split('\n'):
                            line = line.strip()
                            if not line.startswith('data:'):
                                continue
                            payload = line[5:].strip()
                            if not payload or payload == '[DONE]':
                                continue
                            try:
                                chunk = json.loads(payload)
                            except json.JSONDecodeError:
                                continue
                            if not isinstance(chunk, dict):
                                continue
                            if 'choices' in chunk and isinstance(chunk['choices'], list):
                                for c in chunk['choices']:
                                    if not isinstance(c, dict):
                                        continue
                                    if c.get('finish_reason'):
                                        finish_reason = c.get('finish_reason')
                                    delta = c.get('delta') or c.get('message') or {}
                                    if not isinstance(delta, dict):
                                        continue
                                    for _rk in ('reasoning_content', 'reasoning', 'thinking', 'thought'):
                                        if delta.get(_rk):
                                            reasoning_parts.append(delta[_rk])
                                            break
                                    if delta.get('content'):
                                        content_parts.append(delta['content'])
                                    tc = delta.get('tool_calls')
                                    if tc:
                                        for t in tc:
                                            idx = t.get('index', 0)
                                            if idx not in tool_calls_acc:
                                                tool_calls_acc[idx] = {'id': t.get('id') or '', 'type': t.get('type') or 'function', 'function': {'name': '', 'arguments': ''}}
                                            if t.get('id'):
                                                tool_calls_acc[idx]['id'] = t['id']
                                            if t.get('function'):
                                                if t['function'].get('name'):
                                                    tool_calls_acc[idx]['function']['name'] += t['function']['name']
                                                if t['function'].get('arguments'):
                                                    tool_calls_acc[idx]['function']['arguments'] += t['function']['arguments']
                        message = {'role': 'assistant', 'content': ''.join(content_parts)}
                        if reasoning_parts:
                            message['reasoning_content'] = ''.join(reasoning_parts)  # 【修复5.1】思考内容带回前端
                        if tool_calls_acc:
                            message['tool_calls'] = [tool_calls_acc[k] for k in sorted(tool_calls_acc)]
                        if finish_reason == 'length':
                            log.warning('[Proxy][WARN] SSE 输出被截断 finish_reason=length，content_len=%d' % len(message.get('content') or ''))
                        resp_data = {
                            'id': 'chatcmpl-sse',
                            '_sse_aggregated': True,  # 【修复5.1】标记经 SSE 聚合
                            'object': 'chat.completion',
                            'choices': [{'index': 0, 'message': message, 'finish_reason': finish_reason or 'stop'}],
                            '_truncated': finish_reason == 'length',  # 前端据此提示用户输出被截断
                        }
                    else:
                        resp_data = {'raw': resp_body}

                # 【v5.1.3】Anthropic 响应转回 OpenAI 格式再回给前端
                if _anth_hit and resp_status == 200 and isinstance(resp_data, dict) \
                        and isinstance(resp_data.get('content'), list) and not resp_data.get('_sse_aggregated'):
                    try:
                        from common.anthropic_adapter import from_anthropic_response
                        resp_data = from_anthropic_response(resp_data)
                    except Exception as _cve:
                        log.info('[Proxy] anthropic response convert error: %r' % _cve)

                self._send_json({
                    'ok': resp_status == 200,
                    'status': resp_status,
                    'data': resp_data,
                    'raw': resp_body if resp_status != 200 else None
                })
            except urllib.error.HTTPError as e:
                err_body = e.read().decode('utf-8', errors='replace')
                log.info(f'[Proxy] HTTP {e.code}: {err_body[:500]}')
                try:
                    import network_guard
                    network_guard.report(True)  # HTTP 有响应 = 网络通
                except Exception: logging.debug("swallow", exc_info=True)
                self._send_json({
                    'ok': False,
                    'status': e.code,
                    'error': err_body[:2000],
                    'data': None
                })
            except urllib.error.URLError as e:
                log.info(f'[Proxy] URL Error: {e}')
                self._gate_net_err = str(e)   # 【v4.2让道】打标：闸门据此记账触发休整让道
                try:
                    import network_guard
                    network_guard.report(False, str(e.reason))  # 连接失败 → 断网计时
                except Exception: logging.debug("swallow", exc_info=True)
                self._send_json({
                    'ok': False,
                    'status': 0,
                    'error': f'连接失败: {e.reason}',
                    'data': None
                })
            except socket.timeout as e:
                log.info(f'[Proxy] Timeout: {e}')
                self._gate_net_err = str(e)   # 【v4.2让道】打标
                try:
                    import network_guard
                    network_guard.report(False, 'timeout')  # 超时 → 断网计时
                except Exception: logging.debug("swallow", exc_info=True)
                self._send_json({
                    'ok': False,
                    'status': 0,
                    'error': '璇锋眰瓒呮椂锛屽凡缁堟',
                    'data': None
                })

        except Exception as e:
            log.error(f'[Proxy] 异常: {e}')
            self._send_json({'ok': False, 'error': str(e), 'status': 0})

    # ===== 真实流式代理（/api/proxy_stream）：逐行读上游 SSE → 透传浏览器 =====

