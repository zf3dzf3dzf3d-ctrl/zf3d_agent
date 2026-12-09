# -*- coding: utf-8 -*-
"""pool_worker：池 Turn 的上游收发（池系统 v1.0）。

本模块把 routes/mixin_proxy.py 的 _handle_proxy_impl（聚合非流式）与
routes/mixin_proxy_stream.py 的 _handle_proxy_stream_impl（SSE 流式）的
"预处理 + 发送 + 解析"逻辑复刻为事件回调（emit）驱动版。

【重要原则】不改 mixin_proxy / mixin_proxy_stream 一行代码（v4.2 刚修稳的关键路径）。
池是平行新路径，出问题关 private/chat_pool.json 的 enabled 即回旧路。
两种模式的行为与旧路径逐字段对齐（响应形状/错误文案/重试语义），保证：
  - 前端现有解析器零改动可消费
  - e2e 对照测试可以锁行为

差异点（有意为之，见设计文档 §6/§10）：
  - 连接池模式：http.client 直连 + keep-alive 复用 + 死连接重建重试一次
  - 取消：Turn.cancel_evt 置位即中止上游读取（旧路径靠浏览器断连被动中止）
  - 观测：解析上游 usage（含 cached_tokens），随 done 事件与 app_logs 落地
"""

def _dbg(where, e):
    """受控调试钩子【吞异常治理 2026-12-02 bravo】：默认 no-op（行为等价 pass）；
    设 ZF_DEBUG=1 时打印被吞掉的异常，供排查。不引入日志洪水。
    【吞异常治理 2026-12-06 charlie】logging 自带 handler 异常隔离（不向调用方抛），
    去 try 直调。【拷贝同步 2026-12-07 delta】全路由 72 份受控钩子对齐唯一真源 _shared.py。"""
    import os
    if os.environ.get("ZF_DEBUG"):
        log.info(f"[zf-dbg] {where}: {type(e).__name__}: {e}")

import json
import socket
import sqlite3  # 【治理v2措施3】异常收窄显式依赖

# 【修复 2026-12-04】run_upstream 的两处成功/失败回填（L544/L564）引用 key_pool._kp_mark，
# 但本模块此前从未导入过 key_pool（课题A接线时只有函数内 import key_pool as _kp 别名）。
# 旧代码靠宽泛异常捕获把 NameError 静默吞掉潜伏至今；181723d6 吞异常治理收窄捕获元组
# （不含 NameError）后正式引爆：上游每返回一次错误状态，池轮次即以
# NameError: name 'key_pool' is not defined 崩掉，且真实上游错误被一并吞没。
import key_pool  # noqa: F401  供 _kp_mark 回填使用（函数内另有 as _kp 别名做轮换）

from routes._shared import *   # noqa: F401,F403  _ssrf_check_url/_urlopen_retry/_SSL_CTX/chat_mode_rules 等
from util_log import get_logger

log = get_logger('pool_worker')


def _extract_usage(u):
    """从上游 usage 里抽观测数据（多家字段名防御性兼容）。"""
    if not isinstance(u, dict):
        return {}
    out = {'prompt_tokens': int(u.get('prompt_tokens') or 0),
           'completion_tokens': int(u.get('completion_tokens') or 0)}
    cached = 0
    d = u.get('prompt_tokens_details')
    if isinstance(d, dict):
        cached = d.get('cached_tokens') or 0
    if not cached:
        cached = u.get('cached_tokens') or u.get('prompt_cache_hit_tokens') or 0
    try:
        out['cached_tokens'] = int(cached or 0)
    except (TypeError, ValueError):
        out['cached_tokens'] = 0
    if u.get('total_tokens'):
        try:
            out['total_tokens'] = int(u['total_tokens'])
        except (TypeError, ValueError, KeyError) as e:  # 吞异常治理 2026-12-02 bravo
            _dbg("server/routes/pool_worker.py:L47", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
    return out


def _unmask(headers, target_url=''):
    """掩码密钥（••••xxxx）还原为真实密钥——复用 MixinProxy 的静态方法。

    密钥—端点绑定（2026-11-24）：真实密钥只发给该线路配置的主机，目标对不上时掩码原样转发。"""
    try:
        from routes.mixin_proxy import MixinProxy
        MixinProxy._unmask_auth_headers(headers, target_url)
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        log.info('[ChatPool] unmask headers error: %s' % e)


def _prep_headers(headers, is_stream):
    """latin-1 头校验 + 浏览器 UA 兜底。返回 (ok, err_msg)。"""
    for hk, hv in (headers or {}).items():
        try:
            str(hv).encode('latin-1')
        except UnicodeEncodeError:
            return False, ('请求头「%s」包含中文或特殊字符，无法发送。'
                           '请到「设置大模型」检查该模型的 API Key 是否误粘贴了中文。' % hk)
    if not any(k.lower() == 'user-agent' for k in (headers or {})):
        headers['User-Agent'] = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                                 'AppleWebKit/537.36 (KHTML, like Gecko) '
                                 'Chrome/131.0.0.0 Safari/537.36')
        if is_stream:
            headers['Accept'] = 'text/event-stream, application/json, */*'
        else:
            headers['Accept'] = 'application/json, text/plain, */*'
    if is_stream and not any(k.lower() == 'content-type' for k in (headers or {})):
        headers['Content-Type'] = 'application/json'
    return True, ''


def _engine_preprocess(body, payload, headers, is_stream, box_id):
    """底层引擎预处理（与旧两条路径一致）+ repair_inject。
    own_tools 引擎在 chat_pool.submit 已排除，此处仅常规 zf_core 形态。"""
    target_url = body.get('_target_url', '')
    # ===== 角色注入：聊天池路径同样按 box_id 注入角色 system 提示词 =====
    try:
        import roles_db as _rdb
        _rdb.inject_role_into_payload(payload, str(body.get('_box_id') or box_id or ''))
    except (ImportError, OSError, AttributeError, TypeError, ValueError, KeyError) as _re_err:
        log.info('[RolesDB] pool inject skip: %s' % _re_err)
    try:
        import engines_loader
        eng_id = str(body.get('_engine') or '') or engines_loader.DEFAULT_ENGINE
        try:
            from routes.mixin_base import db_write_log
            db_write_log('info', box_id, 'engine-request' if not is_stream else 'engine-request-stream',
                         '[pool] 请求进入引擎: %s | target=%s' % (eng_id, str(target_url)[:80]))
        except (ImportError, sqlite3.Error, OSError, TypeError) as e:  # 吞异常治理 2026-12-02 bravo
            _dbg("server/routes/pool_worker.py:L101", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
        eng_ctx = {'payload': payload, 'headers': headers,
                   'target_url': target_url, 'project_path': body.get('_project_path'),
                   '_box_id': box_id,
                   '_session_id': str(body.get('_session_id') or body.get('box_id') or '')}
        eng_ret = engines_loader.run_engine(eng_id, (payload or {}).get('messages'), eng_ctx)
        try:
            import repair_inject as _rinj
            _rinj.inject_into_payload(payload)
        except Exception as _rinj_err:
            log.error('[RepairInject] 池路径注入异常: %s' % _rinj_err)
        if isinstance(eng_ret, dict):
            # 【修复401·2026-09-10】zf_core 等引擎返回的就是传入的 ctx 本身：
            # eng_ret['headers'] 与 headers 是同一个对象，先 clear() 会把两者一起
            # 清空，再 update 已被清空的自己 → Authorization 等请求头全丢，
            # 上游一律 401（missing or invalid）。合并前必须排除同一对象。
            _ret_payload = eng_ret.get('payload')
            if isinstance(_ret_payload, dict) and _ret_payload is not payload:
                payload.clear()
                payload.update(_ret_payload)
            _ret_headers = eng_ret.get('headers')
            if isinstance(_ret_headers, dict) and _ret_headers is not headers:
                # 【P1#49 修复 2026-12-04 bravo】原 clear()+update() 两步非原子：
                # update 中途异常会留下半空 headers（Authorization 已丢）→ 上游 401，
                # 且外层 except fallback 用残缺头直通，修复无从谈起。改为先浅拷贝
                # 新头（拷贝失败则 headers 原样保留，无破坏），再 clear+update。
                _nh = dict(_ret_headers)
                headers.clear()
                headers.update(_nh)
            if eng_ret.get('target_url'):
                body['_target_url'] = eng_ret['target_url']
    except Exception as _ee:
        log.info('[ChatPool] engine preprocess error (fallback passthrough): %s' % _ee)


def _loop_mode_inject(body, payload):
    """系统提示词注入（仅非流式路径有此逻辑——与旧路径逐行对齐）。
    【P1-2修复】race worktree 强绑定已上移到 run_upstream 顶层（不可被吞异常处），
    此处不再做 race 校验——原来 raise 发生在 try 内会被 except 吞掉，继续用
    DB 权威 _project_id 解析回主线，形成假保证。"""
    loop_mode = body.get('_loop_mode', None)
    if loop_mode is None or not isinstance(payload, dict) or 'messages' not in payload:
        return None, None
    try:
        try:
            from engines.common.project_ctx import resolve_project_root_from_body as _rp
            _rp(body)
        except (ImportError, OSError, AttributeError, TypeError, ValueError, KeyError) as _pe:
            log.info('[ChatPool] project_ctx skip: %s' % _pe)
        from routes.mixin_proxy_stream import MixinProxyStream
        sys_content = MixinProxyStream._load_loop_mode_system(
            None, str(loop_mode), body.get('_project_path'))
    except (ImportError, OSError, AttributeError, TypeError, ValueError, KeyError) as _me:
        log.info('[ChatPool] loop_mode system load failed: %s' % _me)
        sys_content = None
    if sys_content and isinstance(payload['messages'], list):
        msgs = payload['messages']
        # 【角色保护】msgs[0] 若是角色注入的 system（带【角色设定·】标记），不要覆盖，插到其后
        if msgs and isinstance(msgs[0], dict) and msgs[0].get('role') == 'system' \
                and '【角色设定·' in str(msgs[0].get('content') or ''):
            msgs.insert(1, {'role': 'system', 'content': sys_content})
        elif msgs and isinstance(msgs[0], dict) and msgs[0].get('role') == 'system':
            msgs[0]['content'] = sys_content
        else:
            msgs.insert(0, {'role': 'system', 'content': sys_content})
    return loop_mode, sys_content


def run_upstream(body, turn, emit):
    """执行一轮上游请求。emit(kind, data) 负责落槽位事件缓冲。

    返回 (ok, err, net_err, usage)：
      ok      —— 业务成败（False 且非取消 → worker 判 failed）
      net_err —— 网络级失败描述（非空 → 闸门让道记账，与旧路径同义）
      usage   —— 上游用量观测（含 cached_tokens）
    """
    box_id = str(body.get('_box_id') or '')
    target_url = str(body.get('_target_url', '') or '')
    method = str(body.get('_method', 'POST') or 'POST')
    headers = dict(body.get('_headers', {}) or {})
    payload = body.get('_body', {})
    if not isinstance(payload, dict):
        payload = {}
    is_stream = bool(payload.get('stream'))
    net_err = ''
    usage = {}
    cancel = turn['cancel_evt']

    def _fail_local(msg, status=403):
        # 与旧路径同形错误（SSRF 拦截等）
        if is_stream:
            emit('error', {'ok': False, 'status': status, 'error': msg})
        else:
            emit('result', {'result': {'ok': False, 'status': status,
                                       'error': msg, 'data': None}})
        return False, msg, '', {}

    # ===== 安全：SSRF 防护（照搬旧路径） =====
    if not _ssrf_check_url(target_url):
        log.info('[ChatPool] blocked SSRF attempt -> %s' % target_url[:100])
        return _fail_local('Forbidden: 内网地址不允许通过代理访问')

    # ===== 引擎预处理（与旧路径一致） =====

    # ===== 【P1-2 施工队】race worktree 强绑定（顶层、不可被吞异常处）=====
    # 施工现场消失时直接拒绝请求，绝不兜底回主线；校验放最前，_project_id
    # 在此之前不被消费，杜绝后续 DB 权威解析回主线。
    if body.get('_race_worktree'):
        try:
            from engines.common.project_ctx import resolve_race_worktree as _rrw
            _rrw(body)
        except Exception as _rw_err:
            log.error('[ChatPool] race worktree 校验失败: %s' % _rw_err)
            return _fail_local('施工队施工现场校验失败: %s' % _rw_err, status=400)

    # ===== 【协作通气 v3.2 #5】hear 旁听注入（顶层：流式/非流式双形态生效）=====
    # 失败静默：协作注入任何异常不阻断正式请求链。挂载点=plugins/route.collab
    # （一切皆插件·v4 §3.2；插件未载入时 ImportError 静默跳过，零风险）。
    try:
        from collab_inject import collab_hear_inject as _chi
        _chi(body, payload, is_stream, box_id=box_id, log=log)
        # 【6.3 插话透传·尾注 v2】顶部旁听在超长机械循环中易被模型惯性无视（用户实录：
        # 协作插话送达但被无视、进度卡死）。补一条尾部 user 强制注入：把本轮注入内容以
        # 「最高优先级响应要求」再钉一次到消息序列末尾，模型生成前最后看到的文本。
        if isinstance(payload, dict):
            _tl = payload.get('messages')
            if isinstance(_tl, list) and _tl and isinstance(_tl[-1], dict) and str(_tl[-1].get('role') or '') == 'user':
                _tail_orig = _tl[-1].get('content')
                _tail_text = ''
                if isinstance(_tail_orig, str):
                    _tail_text = _tail_orig
                elif isinstance(_tail_orig, list):
                    for _tp in _tail_orig:
                        if isinstance(_tp, dict) and _tp.get('type') == 'text':
                            _tail_text = str(_tp.get('text') or '')
                            break
                _hl = payload.get('_collab_injected_texts') or []
                _has_new = any(str(x or '') not in _tail_text for x in _hl)
                if _has_new:
                    _tail_extra = '\n\n【协作旁听·强制响应】上方[协作旁听]系统消息中有发给你（%s）的未回应定向插话/同伴动向，属最高优先级：请在本轮工具调用前，先按插话要求处理（ack 回执/回答问题），再继续原任务。若与本轮任务无关可继续，但不得静默无视。' % (str(body.get('_collab_codename') or ''))
                    _tc = _tl[-1]['content']
                    if isinstance(_tc, str):
                        _tl[-1]['content'] = _tc + _tail_extra
                    elif isinstance(_tc, list):
                        _tc.append({'type': 'text', 'text': _tail_extra})
    except (TypeError, KeyError, IndexError, AttributeError) as _ci_err:
        log.info('[ChatPool][CollabInject] skip: %s' % _ci_err)

    _engine_preprocess(body, payload, headers, is_stream, box_id)
    target_url = str(body.get('_target_url', '') or target_url)
    # 引擎预处理可能改写 _target_url（审计 2026-11-23）：采纳新 URL 后按入口同款校验复检，
    # 防引擎把目标改写到内网地址绕过 SSRF 防护。
    if not _ssrf_check_url(target_url):
        log.info('[ChatPool] blocked SSRF attempt (post-engine) -> %s' % target_url[:100])
        return _fail_local('Forbidden: 内网地址不允许通过代理访问')

    # ===== 模式分歧点（与旧路径逐行对齐） =====
    loop_mode = None
    if not is_stream:
        # 非流式：loop_mode 系统提示词注入 + 对话模式限制规则
        loop_mode, _ = _loop_mode_inject(body, payload)
        _plugin_limits = None
        try:
            import mode_loader as _ml
            _plugin_limits = _ml.get_limits(loop_mode)
        except (ImportError, AttributeError, TypeError, ValueError):
            _plugin_limits = None
        if chat_mode_rules is not None:
            try:
                payload = chat_mode_rules.enforce_request_rules(
                    loop_mode, payload, overrides=_plugin_limits)
            except chat_mode_rules.RulesReject as _rr:
                log.info('[ChatPool][ModeRules] rejected mode=%s: %s' % (_rr.mode, _rr))
                emit('result', {'result': {'ok': False, 'status': 400,
                                           'error': '【模式规则限制】' + str(_rr),
                                           'data': None}})
                return False, str(_rr), '', {}
            except (ImportError, AttributeError, TypeError, ValueError, KeyError) as _re:
                log.info('[ChatPool][ModeRules] enforce error (skip): %s' % _re)
    else:
        # 流式：强制 stream=true
        try:
            payload['stream'] = True
        except TypeError as e:  # 吞异常治理 2026-12-02 bravo
            _dbg("server/routes/pool_worker.py:L280", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】

    # 剥离对话级私有字段（下划线开头：_engine/_project_id/_project_path 等，不发给上游）
    try:
        for _k in [k for k in payload if k.startswith('_')]:
            payload.pop(_k, None)
    except (TypeError, AttributeError) as e:  # 吞异常治理 2026-12-02 bravo
        _dbg("server/routes/pool_worker.py:L287", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】

    # ===== 头部处理（与旧路径一致：unmask + latin-1 校验 + UA 兜底） =====
    _unmask(headers, target_url)

    # 【charlie 2026-11-29 课题A·辅助模型池韧性】真实主路径（chat_pool worker）的
    # 跨请求 key 轮换：unmask 后按「模型名|主机」查池换健康 key；并发分摊+冷却退避。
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
                log.info('[ChatPool][KeyPool] rotated key ...%s for %s'
                         % (_newk[-4:], _kp_reqid))
    except Exception as _kpe:
        _kp_reqid = ''
        # 【P0-5 修复 2026-12-04】原 logging.debug 引用未导入的 logging——key 轮换异常时
        # except 分支自身抛 NameError 掩盖真实错误。改用模块统一 log。
        log.debug('[KeyPool] rotate skip: %s' % _kpe)
    h_ok, h_err = _prep_headers(headers, is_stream)
    if not h_ok:
        if is_stream:
            emit('error', {'ok': False, 'status': 0, 'error': h_err})
        else:
            emit('result', {'result': {'ok': False, 'status': 0,
                                       'error': h_err, 'data': None}})
        return False, h_err, '', {}

    # ===== 【P0 观测】流式注入 stream_options.include_usage，让上游回 usage =====
    # 不认该字段的上游会报 400：按 host 记入降级白名单，之后不再注入。
    so_retry = False
    if is_stream:
        try:
            from urllib.parse import urlparse as _up
            _host = (_up(target_url).hostname or '')
            import cache_watch as _cw
            if _host and _cw.so_allowed(_host):
                payload['stream_options'] = {'include_usage': True}
                so_retry = True   # 若上游 400，剥离后重试一次
        except (AttributeError, TypeError, ValueError, KeyError) as e:  # 吞异常治理 2026-12-02 bravo
            _dbg("server/routes/pool_worker.py:L330", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】

    # 【P1a 前缀稳定化】tools 按函数名排序，保证多次请求字节一致 → 前缀缓存更易命中
    try:
        if isinstance(payload.get('tools'), list) and len(payload['tools']) > 1:
            payload['tools'] = sorted(
                payload['tools'],
                key=lambda t: (((t or {}).get('function') or {}).get('name') or ''))
    except (TypeError, KeyError, AttributeError) as e:  # 吞异常治理 2026-12-02 bravo
        _dbg("server/routes/pool_worker.py:L339", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】

    # 规范化序列化：键排序 + 剔除易变字段 → 字节稳定，前缀缓存更易命中
    try:
        import cache_watch
        data = cache_watch.serialize_payload(payload)
    except (ImportError, TypeError, ValueError, OSError):
        data = json.dumps(payload, ensure_ascii=True).encode('utf-8')

    # ===== 超时（与旧路径一致：非流式按模式规则，流式 300s） =====
    if not is_stream and chat_mode_rules is not None:
        timeout = chat_mode_rules.get_request_timeout(loop_mode)
    else:
        timeout = 300

    # ===== 发送：连接池（默认）或 _urlopen_retry（回退模式） =====
    use_pool = False
    try:
        import chat_pool
        use_pool = bool(chat_pool.cfg().get('conn_pool', {}).get('enabled'))
    except (ImportError, AttributeError, TypeError, KeyError):
        use_pool = False

    pooled_resp = None
    resp = None
    try:
        if use_pool:
            import conn_pool
            resp = conn_pool.open_pooled(target_url, method, data, headers,
                                          timeout, _SSL_CTX)
            pooled_resp = resp
        else:
            req = urllib.request.Request(target_url, data=data, method=method)
            for hk, hv in headers.items():
                req.add_header(hk, hv)
            resp = _urlopen_retry(req, timeout=timeout,
                                  tag='PoolStream' if is_stream else 'PoolProxy')
    except urllib.error.HTTPError as e:
        # 仅 urllib 路径会走到这（http.client 不对 4xx/5xx 抛错）
        err_body = ''
        try:
            err_body = e.read().decode('utf-8', errors='replace')
        except (OSError, AttributeError, ValueError) as e:  # 吞异常治理 2026-12-02 bravo
            _dbg("server/routes/pool_worker.py:L382", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
        # 【P0 降级】上游不认 stream_options 报 400 → 剥离后重试一次，并拉黑该 host
        if so_retry and getattr(e, 'code', 0) == 400 and 'stream_options' in (err_body or ''):
            try:
                from urllib.parse import urlparse as _up
                import cache_watch as _cw
                _cw.so_block(_up(target_url).hostname or '')
            except (ImportError, ValueError, TypeError, AttributeError, OSError) as e:  # 吞异常治理 2026-12-02 bravo
                _dbg("server/routes/pool_worker.py:L390", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
            payload.pop('stream_options', None)
            so_retry = False
            data = json.dumps(payload, ensure_ascii=True).encode('utf-8')
            log.info('[ChatPool] stream_options rejected (400) -> 剥离重试 + host 拉黑')
            try:
                if use_pool:
                    import conn_pool
                    resp = conn_pool.open_pooled(target_url, method, data, headers,
                                                  timeout, _SSL_CTX)
                    pooled_resp = resp
                else:
                    req = urllib.request.Request(target_url, data=data, method=method)
                    for hk, hv in headers.items():
                        req.add_header(hk, hv)
                    resp = _urlopen_retry(req, timeout=timeout,
                                          tag='PoolStream' if is_stream else 'PoolProxy')
            except (OSError, ValueError) as e2:
                log.error('[ChatPool] stream_options 重试失败: %s' % e2)
                if is_stream:
                    emit('error', {'ok': False, 'status': 0, 'error': '连接失败: %s' % e2})
                else:
                    emit('result', {'result': {'ok': False, 'status': 0,
                                               'error': '连接失败: %s' % e2, 'data': None}})
                return False, str(e2), '', {}
        log.info('[ChatPool] HTTP %s: %s' % (e.code, err_body[:500]))
        try:
            import network_guard
            network_guard.report(True)   # HTTP 有响应 = 网络通（与旧路径同义）
        except (ImportError, OSError, AttributeError, TypeError) as e:  # 吞异常治理 2026-12-02 bravo
            _dbg("server/routes/pool_worker.py:L420", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
        if is_stream:
            emit('error', {'ok': False, 'status': e.code, 'error': err_body[:2000]})
        else:
            emit('result', {'result': {'ok': False, 'status': e.code,
                                       'error': err_body[:2000], 'data': None}})
        return False, 'HTTP %s' % e.code, '', {}
    except (urllib.error.URLError,) as e:
        net_err = str(e)
        try:
            import network_guard
            network_guard.report(False, str(getattr(e, 'reason', e)))
        except (ImportError, OSError, AttributeError, TypeError) as e:  # 吞异常治理 2026-12-02 bravo
            _dbg("server/routes/pool_worker.py:L433", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
        log.info('[ChatPool] URL Error: %s' % e)
        if is_stream:
            emit('error', {'ok': False, 'status': 0,
                           'error': '连接失败: %s' % getattr(e, 'reason', e)})
        else:
            emit('result', {'result': {'ok': False, 'status': 0,
                                       'error': '连接失败: %s' % getattr(e, 'reason', e),
                                       'data': None}})
        return False, str(e), net_err, {}
    except socket.timeout as e:
        net_err = str(e)
        try:
            import network_guard
            network_guard.report(False, 'timeout')
        except (ImportError, OSError, AttributeError, TypeError) as e:  # 吞异常治理 2026-12-02 bravo
            _dbg("server/routes/pool_worker.py:L449", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
        log.info('[ChatPool] Timeout: %s' % e)
        if is_stream:
            emit('error', {'ok': False, 'status': 0, 'error': '请求超时，已终止'})
        else:
            emit('result', {'result': {'ok': False, 'status': 0,
                                       'error': '请求超时，已终止', 'data': None}})
        return False, 'timeout', net_err, {}
    except (OSError, ValueError) as e:
        # 连接池路径的连接类错误（http.client 直连：拒连/重置/TLS 等）。
        # 包成 URLError 形状（'<urlopen error ...>'），让闸门 _is_net_error
        # 的让道识别器能认出来（旧路径天然带此前缀，池必须对齐）。
        net_err = str(urllib.error.URLError(e))
        try:
            import network_guard
            network_guard.report(False, str(e))
        except (ImportError, OSError, AttributeError, TypeError) as e:  # 吞异常治理 2026-12-02 bravo
            _dbg("server/routes/pool_worker.py:L466", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
        log.info('[ChatPool] connect error: %s' % e)
        if is_stream:
            emit('error', {'ok': False, 'status': 0, 'error': '连接失败: %s' % e})
        else:
            emit('result', {'result': {'ok': False, 'status': 0,
                                       'error': '连接失败: %s' % e, 'data': None}})
        return False, str(e), net_err, {}

    # ===== http.client 路径的 4xx/5xx（urllib 路径在上面已抛 HTTPError 处理） =====
    _so_retried = False
    while pooled_resp is not None and resp.status >= 400 and not _so_retried:
        err_body = ''
        try:
            err_body = resp.read().decode('utf-8', errors='replace')
            resp._pool_eof = True   # 错误体也读到流尾：连接可复用
        except (OSError, AttributeError, ValueError) as e:  # 吞异常治理 2026-12-02 bravo
            _dbg("server/routes/pool_worker.py:L483", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
        try:
            import conn_pool
            conn_pool.release_pooled(resp, healthy=True)
        except (ImportError, OSError, AttributeError, TypeError) as e:  # 吞异常治理 2026-12-02 bravo
            _dbg("server/routes/pool_worker.py:L488", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
        log.info('[ChatPool] HTTP %s: %s' % (resp.status, err_body[:500]))
        # 【P0 降级】上游不认 stream_options 报 400 → 剥离后重试一次，并拉黑该 host
        if so_retry and resp.status == 400 and 'stream_options' in (err_body or ''):
            try:
                from urllib.parse import urlparse as _up
                import cache_watch as _cw
                _cw.so_block(_up(target_url).hostname or '')
            except (ImportError, ValueError, TypeError, AttributeError, OSError) as e:  # 吞异常治理 2026-12-02 bravo
                _dbg("server/routes/pool_worker.py:L497", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
            payload.pop('stream_options', None)
            so_retry = False
            _so_retried = True
            data = json.dumps(payload, ensure_ascii=True).encode('utf-8')
            log.info('[ChatPool] stream_options rejected (400) -> 剥离重试 + host 拉黑')
            try:
                import conn_pool
                resp = conn_pool.open_pooled(target_url, method, data, headers,
                                              timeout, _SSL_CTX)
                pooled_resp = resp
                status = resp.status
                try:
                    ctype = (resp.headers.get('Content-Type') or '').lower()
                except (AttributeError, TypeError):
                    ctype = ''
                continue   # 重试成功发出 → 回到状态判断（200 则走正常读取流程）
            except (OSError, ValueError) as e2:
                log.error('[ChatPool] stream_options 重试失败: %s' % e2)
                if is_stream:
                    emit('error', {'ok': False, 'status': 0, 'error': '连接失败: %s' % e2})
                else:
                    emit('result', {'result': {'ok': False, 'status': 0,
                                               'error': '连接失败: %s' % e2, 'data': None}})
                return False, str(e2), '', {}
        # 【修复 2026-10-17】原此处为 break，其后整个错误上报块是死代码：
        # 上游 4xx/5xx 错误被静默吞掉 → 前端"发不出去也不报错"。
        try:
            import network_guard
            network_guard.report(True)
        except (ImportError, OSError, AttributeError, TypeError) as e:  # 吞异常治理 2026-12-02 bravo
            _dbg("server/routes/pool_worker.py:L528", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
        if getattr(resp, 'status', None) == 429:
            try:
                _ra = (resp.headers or {}).get('Retry-After')
                if _ra:
                    key_pool.mark_retry_after(float(_ra))  # 【fix2#208】429 真实 Retry-After 透传
            except (ValueError, AttributeError, TypeError):
                pass
        try:
            _kp_hint = _auth_tail(headers)
            key_pool._kp_mark(resp.status, _kp_hint, _kp_reqid)
        except (AttributeError, TypeError, ValueError, KeyError) as e:  # 吞异常治理 2026-12-02 bravo
            _dbg("server/routes/pool_worker.py:L533", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
        if is_stream:
            emit('error', {'ok': False, 'status': resp.status,
                           'error': err_body[:2000]})
        else:
            emit('result', {'result': {'ok': False, 'status': resp.status,
                                       'error': err_body[:2000], 'data': None}})
        return False, 'HTTP %s' % resp.status, '', {}

    try:
        import network_guard
        network_guard.report(True)   # 连接成功 → 计时清零
    except (ImportError, OSError, AttributeError, TypeError) as e:  # 吞异常治理 2026-12-02 bravo
        _dbg("server/routes/pool_worker.py:L546", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】

    # 【修复 2026-12-04】status 原在此回填之后才赋值（L575），正常成功路径上从未绑定；
    # key_pool 可导入后，_kp_mark(status,...) 参数求值会抛 UnboundLocalError（不在捕获元组）
    # → 每个成功的池请求都会在成功回填处崩掉。先取真实 status 再回填。
    status = resp.getcode() if hasattr(resp, 'getcode') else resp.status

    # 【课题A】成功回填（连接成功即记 200：池健康分+1）
    try:
        _kp_hint = _auth_tail(headers)
        key_pool._kp_mark(status, _kp_hint, _kp_reqid)
    except (AttributeError, TypeError, ValueError, KeyError) as e:  # 吞异常治理 2026-12-02 bravo
        _dbg("server/routes/pool_worker.py:L553", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
    ctype = ''
    try:
        ctype = (resp.headers.get('Content-Type') or '').lower()
    except (AttributeError, TypeError):
        ctype = ''

    # ================================================================
    # 非流式模式：整读 + 解析（SSE 响应则聚合——照搬 _handle_proxy_impl）
    # ================================================================
    if not is_stream:
        try:
            resp_body = resp.read().decode('utf-8', errors='replace')
            resp._pool_eof = True   # 自然读到流尾：连接可归还复用
            resp_status = status
            if resp_status == 200:
                try:
                    import network_guard
                    network_guard.report(True)
                except (ImportError, OSError, AttributeError, TypeError) as e:  # 吞异常治理 2026-12-02 bravo
                    _dbg("server/routes/pool_worker.py:L575", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
            if pooled_resp is not None:
                try:
                    import conn_pool
                    conn_pool.release_pooled(resp, healthy=True)
                except (ImportError, OSError, AttributeError, TypeError) as e:  # 吞异常治理 2026-12-02 bravo
                    _dbg("server/routes/pool_worker.py:L581", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
            try:
                resp_data = json.loads(resp_body)
                if isinstance(resp_data, dict):
                    u = resp_data.get('usage')
                    if u:
                        usage = _extract_usage(u)
                    if isinstance(resp_data.get('choices'), list) and resp_data['choices']:
                        _c0 = resp_data['choices'][0]
                        if isinstance(_c0, dict) and _c0.get('finish_reason') == 'length':
                            resp_data['_truncated'] = True
            except json.JSONDecodeError:
                if resp_status == 200 and 'data:' in resp_body:
                    # 流式 SSE 响应：聚合（照搬旧逻辑）
                    content_parts = []
                    reasoning_parts = []
                    tool_calls_acc = {}
                    finish_reason = None
                    for line in resp_body.replace('\r', '').split('\n'):
                        line = line.strip()
                        if not line.startswith('data:'):
                            continue
                        chunk_str = line[5:].strip()
                        if not chunk_str or chunk_str == '[DONE]':
                            continue
                        try:
                            chunk = json.loads(chunk_str)
                        except json.JSONDecodeError:
                            continue
                        if not isinstance(chunk, dict):
                            continue
                        if chunk.get('usage'):
                            usage = _extract_usage(chunk['usage'])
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
                                            tool_calls_acc[idx] = {'id': t.get('id') or '',
                                                                   'type': t.get('type') or 'function',
                                                                   'function': {'name': '', 'arguments': ''}}
                                        if t.get('id'):
                                            tool_calls_acc[idx]['id'] = t['id']
                                        if t.get('function'):
                                            if t['function'].get('name'):
                                                tool_calls_acc[idx]['function']['name'] += t['function']['name']
                                            if t['function'].get('arguments'):
                                                tool_calls_acc[idx]['function']['arguments'] += t['function']['arguments']
                    message = {'role': 'assistant', 'content': ''.join(content_parts)}
                    if reasoning_parts:
                        message['reasoning_content'] = ''.join(reasoning_parts)
                    if tool_calls_acc:
                        message['tool_calls'] = [tool_calls_acc[k] for k in sorted(tool_calls_acc)]
                    resp_data = {
                        'id': 'chatcmpl-sse',
                        '_sse_aggregated': True,
                        'object': 'chat.completion',
                        'choices': [{'index': 0, 'message': message,
                                     'finish_reason': finish_reason or 'stop'}],
                        '_truncated': finish_reason == 'length',
                    }
                else:
                    resp_data = {'raw': resp_body}
            emit('result', {'result': {'ok': resp_status == 200,
                                       'status': resp_status,
                                       'data': resp_data,
                                       'raw': resp_body if resp_status != 200 else None}})
            return (resp_status == 200), '', net_err, usage
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as e:
            log.error('[ChatPool] 非流式读取异常: %s' % e)
            emit('result', {'result': {'ok': False, 'status': 0,
                                       'error': str(e), 'data': None}})
            return False, str(e), net_err, {}

    # ================================================================
    # 流式模式：上游 SSE 逐行转发（照搬 _handle_proxy_stream_impl 的切行逻辑）
    # ================================================================
    is_sse = ('text/event-stream' in ctype) or ('event-stream' in ctype)
    if not is_sse:
        # 非 SSE 上游：一次性读完包成 result（对应旧路径 done 事件）
        try:
            body_txt = resp.read().decode('utf-8', errors='replace')
            resp._pool_eof = True   # 自然读到流尾：连接可归还复用
            try:
                resp_data = json.loads(body_txt)
            except ValueError:
                resp_data = {'raw': body_txt}
            if isinstance(resp_data, dict) and resp_data.get('usage'):
                usage = _extract_usage(resp_data['usage'])
            emit('result', {'result': {'ok': status == 200, 'status': status,
                                       'data': resp_data}})
            if pooled_resp is not None:
                try:
                    import conn_pool
                    conn_pool.release_pooled(resp, healthy=True)
                except (ImportError, OSError, AttributeError, TypeError) as e:  # 吞异常治理 2026-12-02 bravo
                    _dbg("server/routes/pool_worker.py:L692", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
            return (status == 200), '', net_err, usage
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as e:
            log.error('[ChatPool] 流式非SSE读取异常: %s' % e)
            emit('error', {'ok': False, 'status': 0, 'error': str(e)})
            return False, str(e), net_err, {}

    buf = b''
    sock_errs = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError)
    try:
        while True:
            if cancel.is_set():
                # 主动取消：关上游（丢弃连接），由 worker 落 done(cancelled)
                try:
                    if pooled_resp is not None:
                        import conn_pool
                        conn_pool.release_pooled(resp, healthy=False)
                    resp.close()
                except (OSError, ImportError, AttributeError, TypeError) as e:  # 吞异常治理 2026-12-02 bravo
                    _dbg("server/routes/pool_worker.py:L711", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
                return False, 'cancelled', net_err, usage
            try:
                chunk = resp.read1(4096)
            except AttributeError:
                chunk = resp.read(4096)
            if not chunk:
                resp._pool_eof = True   # 自然读到流尾：连接可归还复用
                break
            buf += chunk
            while b'\n' in buf:
                idx = buf.find(b'\n')
                line_b = buf[:idx]
                buf = buf[idx + 1:]
                line = line_b.decode('utf-8', errors='replace').rstrip('\r')
                if line.strip() == '':
                    continue
                # 逐行转发（data: 行同时窥探 usage 供观测）
                emit('chunk', {'text': line})
                if line.startswith('data:'):
                    payload_str = line[5:].strip()
                    if payload_str and payload_str != '[DONE]':
                        try:
                            obj = json.loads(payload_str)
                            if isinstance(obj, dict) and obj.get('usage'):
                                usage = _extract_usage(obj['usage'])
                        except (ValueError, TypeError) as e:  # 吞异常治理 2026-12-02 bravo
                            _dbg("server/routes/pool_worker.py:L738", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
    except sock_errs as e:  # 吞异常治理 2026-12-02 bravo
        # 【断流如实记账 2026-12-04】上游中途断流不再无声：net_err 非空让闸门 AIMD
        # 记一次网络失败、done 事件带 net_err=True 供观测。ok 保持 True（半截内容
        # 已流向客户端，由前端按 _truncated 自动续写；此处改判 failed 会触发整轮重发）。
        net_err = 'stream broken: %s' % e
        _dbg("server/routes/pool_worker.py:L740", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
    except (OSError, ValueError, TypeError) as e:
        log.info('[ChatPool] stream error: %s' % e)
    finally:
        try:
            if pooled_resp is not None:
                import conn_pool
                conn_pool.release_pooled(resp, healthy=not cancel.is_set())
            resp.close()
        except (OSError, ImportError, AttributeError, TypeError) as e:  # 吞异常治理 2026-12-02 bravo
            _dbg("server/routes/pool_worker.py:L750", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
    return True, '', net_err, usage
 
# ---- charlie 2026-11-29 课题A：key 池接线辅助 ----
def _auth_tail(headers):
    """取当前 Authorization 的尾号4位（_kp_mark 定位是哪把 key 发出的）。"""
    try:
        _h = str(headers.get('Authorization') or '')
        _s = _h.replace('Bearer', '').replace('bearer', '').strip()
        return _s[-4:] if len(_s) >= 4 else ''
    except (AttributeError, TypeError):
        return ''
