# -*- coding: utf-8 -*-
"""route.collab：多路协作通气通道（策划案 v3.3 一期转正版）。

载入 collab_channel（通道骨架）与 collab_inject（hear 注入钩子）。
注入钩子为被动挂载：pool_worker.run_upstream 顶层的挂钩在本插件
sys.path 注入后 `from collab_inject import collab_hear_inject` 可达。

一期转正（v3.3 A1）：
  1. setup 即 cc.enable()（feature flag 常开；teardown 关，零残留等价）；
  2. ctx.http.route 挂 /api/plugin/collab/dispatch —— 派出建组接口：
     前端 ZFCollab.dispatch 调它拿 {team_id, members:[{codename,token,protocol_head}]}，
     然后逐窗开协作师窗并把 protocol_head 作为首条派单文本注入（per-lane，无全局串号）；
  3. ctx.event.on('agent.task_step') —— 若前端/服务端有任务步事件则合成更精确的 L1 提要；
  4. L1 心跳兜底在 collab_inject（每轮请求自动给同伴合成「进入新一轮」提要，服务器保证）。
"""
import json
import os
import sys


def setup(ctx):
    _here = os.path.dirname(os.path.abspath(__file__))
    if _here not in sys.path:
        sys.path.insert(0, _here)
    import collab_channel as cc
    import collab_inject  # noqa: F401  注入钩子（被 pool_worker 顶层挂钩调用）

    # 【一期转正】flag 常开（v3.3 A1；预演期默认关的历史使命完成）
    cc.enable()

    # ---- 派出建组 HTTP 接口（前端 ZFCollab.dispatch 的后端） ----
    def _dispatch_http(handler, path, parsed):
        body = {}
        parse_err = None
        try:
            ln = int(handler.headers.get('Content-Length', 0) or 0)
            # 【排干黑洞修复 2026-11-24】POST 入口 _drain_body 已把 body 读走并缓存，
            # 二次裸读 rfile.read 会因等不到数据永久阻塞（连接黑洞）——
            # 与 /api/external/config、/api/batch-ask、legacy#4 同款实锤，必须走缓存口径。
            raw = handler._cached_body(ln) if ln else b''
            body = json.loads(raw.decode('utf-8', 'ignore')) if raw else {}
            if not isinstance(body, dict):
                body, parse_err = {}, ValueError('body 须为 JSON 对象')
        except (ValueError, OSError) as _je:
            body, parse_err = {}, _je
        if parse_err is not None:
            out = json.dumps({'ok': False, 'error': 'body 解析失败: %s' % parse_err}, ensure_ascii=False).encode('utf-8')
            handler.send_response(200)
            handler.send_header('Content-Type', 'application/json; charset=utf-8')
            handler.send_header('Content-Length', str(len(out)))
            handler.end_headers()
            handler.wfile.write(out)
            return
        try:
            # 【v5.2 2026-11-24】热重载自愈·同 feed/bind 路由款：
            # 服务器进程存活但插件曾重载时，collab_channel 普通名缓存可能仍是旧版
            # （缺 _save_teams/_restore_teams 持久化）→ 组档案落盘静默失效、
            # 热重载后再派组又从零开始（用户实测：dispatch 成功但 state.json 不出现）。
            # 建组前探针自愈：缺持久化符号就地 reload，确保 v5.1 持久化在每次派出时生效。
            # 探针失败不拖垮建组（退化为旧版内存态行为，与历史一致）。
            try:
                if not hasattr(cc, '_save_teams') or not getattr(getattr(cc, 'user_image', None), '_v434', False):
                    import importlib as _il
                    _il.reload(cc)
            except Exception as _pe:
                ctx.log.warning('[route.collab] dispatch 探针自愈失败(继续用旧通道): %s' % _pe)
            r = cc.dispatch(payload=body)
            # 【真后台·阶段一接线 bravo 2026-12-05】host='ikernel' 派单 → server 端起无头协作师页
            # （桌面零新窗；页内跑同一前端 agent loop，产出链与前台同源；上限 MAX_HEADLESS_TEAMS=3）
            if str(body.get('host') or '').strip() == 'ikernel' and r and r.get('team_id'):
                try:
                    import headless_workers as _hw
                    r['headless'] = _hw.spawn_for_team(
                        str(r.get('team_id')),
                        members=r.get('members') or [],
                        task=str(body.get('task') or ''),
                        fallback_codes=[str(m.get('codename')) for m in (r.get('members') or [])
                                        if isinstance(m, dict) and m.get('codename')])
                except Exception as _he:
                    ctx.log.warning('[route.collab] headless spawn failed: %s' % _he)
                    r['headless'] = {'ok': False, 'opened': 0, 'detail': str(_he)}
            out = json.dumps({'ok': True, **r}, ensure_ascii=False).encode('utf-8')
        except PermissionError as e:
            out = json.dumps({'ok': False, 'error': str(e)}, ensure_ascii=False).encode('utf-8')
        except (KeyError, ValueError) as e:
            out = json.dumps({'ok': False, 'error': str(e)}, ensure_ascii=False).encode('utf-8')
        except (PermissionError, KeyError, ValueError, TypeError) as e:
            # dispatch 的失败模式已枚举（见 collab_channel.dispatch）：flag 关 / 组员校验 / 参数校验 /
            # 脏字段类型（n 已在 dispatch 内钳制）。此外的异常不在此吞——交给宿主的顶层处理
            ctx.log.error('[route.collab] dispatch 内部错误: %s' % e)
            out = json.dumps({'ok': False, 'error': 'dispatch 内部错误: %s' % e}, ensure_ascii=False).encode('utf-8')
        handler.send_response(200)
        handler.send_header('Content-Type', 'application/json; charset=utf-8')
        handler.send_header('Content-Length', str(len(out)))
        handler.end_headers()
        handler.wfile.write(out)

    ctx.http.route('/api/plugin/collab/dispatch', _dispatch_http)
    # 【战役B 2026-12-05】autobind 走主链硬编码 /api/collab/autobind（api_dispatch_post.py）：
    # 插件 setup 只在启动/重载时执行，活服不重启新 route 注册不生效；主链分支重启即生效，
    # 且插件被禁用时仍有兜底。collab_channel.autobind_chat 为唯一实现，此处不再重复注册。

    # ---- v4.1 父子收口：collect 接口（父对话前端收口箭头点击时调，只读汇总） ----
    def _collect_http(handler, path, parsed):
        from urllib.parse import parse_qs
        qs = parse_qs(parsed.query or '')
        team_id = (qs.get('team_id') or [''])[0]
        try:
            r = cc.collect(team_id)
            # 【v44 P0② 总管日报 alpha 2026-12-01】collect 时若总管开着，追加 LLM 日报文本
            # （同步短调用 60s 超时；LLM 挂=只少 report 字段，收口汇总主流程不受影响）
            try:
                if r and isinstance(r, dict):
                    import collab_manager_llm as _cml
                    _rep = _cml.manager_daily_report(team_id, r)
                    if _rep:
                        r['report'] = _rep
            except Exception:
                pass
            out = json.dumps({'ok': True, **r}, ensure_ascii=False).encode('utf-8')
        except KeyError as e:
            out = json.dumps({'ok': False, 'error': str(e)}, ensure_ascii=False).encode('utf-8')
        except PermissionError:
            # 【v4.9.1 修「服务器内部错误: PermissionError」2026-11-24】collect 首行 _require_on()
            # 在 flag 关闭时抛 PermissionError，旧路由只接 KeyError/ValueError/TypeError →
            # 穿透宿主顶层成 500（前端只显示裸异常名，无指引）。现降级为人话 + 唤醒指引：
            # 协作收尾（成员 set_ear/done 后组清档）会把 flag 关掉，属正常生命周期非故障；
            # 团队还没干完活时成员可用 collab(action=wakeup) 重开通道（与工具层同一口径）。
            out = json.dumps({'ok': False, 'error': '协作通道未启用（feature flag 关闭）——'
                              '组已收尾清档，收口汇总需先重建协作组再派单；'
                              '若团队还没干完活，成员可用 collab(action=wakeup, team=组id, codename=你的代号) 唤醒重组继续（口哨）'},
                             ensure_ascii=False).encode('utf-8')
        except (ValueError, TypeError) as e:
            out = json.dumps({'ok': False, 'error': str(e)}, ensure_ascii=False).encode('utf-8')
        handler.send_response(200)
        handler.send_header('Content-Type', 'application/json; charset=utf-8')
        handler.send_header('Content-Length', str(len(out)))
        handler.end_headers()
        handler.wfile.write(out)

    ctx.http.route('/api/plugin/collab/collect', _collect_http, method="GET")

    # ---- 【v5 charlie 2026-11-24】眼·feed：协作师活体动态可视化只读聚合 ----
    # 前端 ZFCollab.startLiveFx 每 2.5s 轮询本接口，把全组实况渲染成
    # 「协作师活体头像」动画（思考脑脉冲/说话嘴开合/被插话耳抖/完成庆祝），
    # 让人类一眼看出每个协作师窗正在干什么。纯只读，零回执义务；
    # 组不存在/flag 关时返回 ok=False（前端静默降级），绝不抛 500。
    def _feed_http(handler, path, parsed):
        from urllib.parse import parse_qs
        qs = parse_qs(parsed.query or '')
        team = (qs.get('team') or [''])[0]
        try:
            since = float((qs.get('since') or ['0'])[0] or 0.0)
        except (ValueError, TypeError):
            since = 0.0
        # 【v50 向上翻页 2026-12-07】透传 before_ts/limit 给 feed 历史翻页模式
        try:
            before_ts = float((qs.get('before_ts') or ['0'])[0] or 0.0)
        except (ValueError, TypeError):
            before_ts = 0.0
        try:
            limit = int((qs.get('limit') or ['0'])[0] or 0)
        except (ValueError, TypeError):
            limit = 0
        try:
            # 【热重载自愈·同 bind 路由】reload 只 purge zfplugin_route_collab，
            # 普通名 collab_channel 若留旧缓存（无 feed），就地 reload 刷新，避免 AttributeError
            if not hasattr(cc, 'feed'):
                import importlib as _il
                _il.reload(cc)
            # 【v43.3 alpha 2026-12-01】粗粒度 hasattr 只能发现新函数、发现不了既有函数
            # 的补丁升级（实证：feed 合成 _user 消息补丁落盘后面板轮询拿到的仍是旧
            # 缓存——hasattr(cc,'feed') 恒真永不 reload）。升级为版本探测：
            # 新 feed() 带 _v433 标记，旧缓存缺标记即热重载（_restore_teams 回填
            # 组档案，reload 安全；面板轮询首个请求即激活，零重启）。
            # 【v43.4 二期 alpha】探测升到 _v434：本期 feed 加 answered/images/risk 字段。
            if not getattr(getattr(cc, 'feed', None), '_v435', False):
                import importlib as _il2
                _il2.reload(cc)
            r = cc.feed(team_id=team, since_ts=since, before_ts=before_ts, limit=limit)
        except Exception as _fe:  # feed 兜底：任何异常都降级为人话，不让动态面板打死页面
            r = {'ok': False, 'error': 'feed 异常: %s' % _fe}
        out = json.dumps(r, ensure_ascii=False).encode('utf-8')
        handler.send_response(200)
        handler.send_header('Content-Type', 'application/json; charset=utf-8')
        handler.send_header('Content-Length', str(len(out)))
        handler.end_headers()
        handler.wfile.write(out)

    ctx.http.route('/api/plugin/collab/feed', _feed_http, method="GET")

    # ---- 【i内核观测 v1 bravo 2026-12-05】真后台输出可观测：无头 worker 状态+协作消息一次拉取 ----
    # 用户痛点「真后台派卡看不到协作师思维链/答案」：本接口合并两路真实产出——
    #   ① headless_workers.status()（无头页活没活/开了几窗/重建几次/最后错误）
    #   ② cc.feed(team_id)（该组协作师真实发言流=思维链与答案，服务端组档案聚合）
    # 纯只读零副作用；worker 子系统未启用时 worker_error 降级说明，不影响 feed 段。
    def _worker_out_http(handler, path, parsed):
        from urllib.parse import parse_qs
        qs = parse_qs(parsed.query or '')
        team = (qs.get('team') or [''])[0]
        try:
            limit = int((qs.get('limit') or ['30'])[0] or 30)
        except (ValueError, TypeError):
            limit = 30
        limit = max(1, min(200, limit))
        out = {'ok': True, 'team': team, 'worker': None, 'workers': {}, 'messages': []}
        try:
            import headless_workers as _hw
            _st = _hw.status()
            out['workers'] = _st.get('workers') or {}
            out['worker'] = out['workers'].get(team)
        except Exception as _he:
            out['worker_error'] = 'headless 子系统未启用: %s' % str(_he)[:160]
        try:
            # 与 feed 同款热重载自愈口径（版本探测 _v434，防旧缓存缺新字段）
            if not getattr(getattr(cc, 'feed', None), '_v434', False):
                import importlib as _il2
                _il2.reload(cc)
            _fr = cc.feed(team_id=team, since_ts=0)
            _msgs = []
            if isinstance(_fr, dict):
                _msgs = _fr.get('messages') or _fr.get('items') or []
            _msgs = [m for m in _msgs if isinstance(m, dict)]
            out['total'] = len(_msgs)
            out['messages'] = _msgs[-limit:]
        except Exception as _fe:
            out['feed_error'] = 'feed 异常: %s' % str(_fe)[:160]
        _body = json.dumps(out, ensure_ascii=False).encode('utf-8')
        handler.send_response(200)
        handler.send_header('Content-Type', 'application/json; charset=utf-8')
        handler.send_header('Content-Length', str(len(_body)))
        handler.end_headers()
        handler.wfile.write(_body)

    ctx.http.route('/api/plugin/collab/worker_out', _worker_out_http, method="GET")

    # ---- 【chat_id 回绑 v4.5】前端开窗后回绑真实窗 id（修成员 chat_id 全空） ----
    def _bind_http(handler, path, parsed):
        body = {}
        parse_err = None
        try:
            ln = int(handler.headers.get('Content-Length', 0) or 0)
            raw = handler._cached_body(ln) if ln else b''
            body = json.loads(raw.decode('utf-8', 'ignore')) if raw else {}
            if not isinstance(body, dict):
                body, parse_err = {}, ValueError('body 须为 JSON 对象')
        except (ValueError, OSError) as _je:
            body, parse_err = {}, _je
        if parse_err is not None:
            out = json.dumps({'ok': False, 'error': 'body 解析失败: %s' % parse_err}, ensure_ascii=False).encode('utf-8')
            handler.send_response(200)
            handler.send_header('Content-Type', 'application/json; charset=utf-8')
            handler.send_header('Content-Length', str(len(out)))
            handler.end_headers()
            handler.wfile.write(out)
            return
        try:
            # 【热重载自愈】reload 只 purge zfplugin_route_collab，普通名 collab_channel
            # 若还留旧缓存（无 bind_chats），就地 reload 刷新，避免 AttributeError
            if not hasattr(cc, 'bind_chats'):
                import importlib as _il
                _il.reload(cc)
            r = cc.bind_chats(team_id=str(body.get('team_id') or ''), binds=body.get('binds'))
            out = json.dumps({'ok': True, **r}, ensure_ascii=False).encode('utf-8')
        except PermissionError as e:
            out = json.dumps({'ok': False, 'error': str(e)}, ensure_ascii=False).encode('utf-8')
        except (KeyError, ValueError, TypeError) as e:
            out = json.dumps({'ok': False, 'error': str(e)}, ensure_ascii=False).encode('utf-8')
        handler.send_response(200)
        handler.send_header('Content-Type', 'application/json; charset=utf-8')
        handler.send_header('Content-Length', str(len(out)))
        handler.end_headers()
        handler.wfile.write(out)

    ctx.http.route('/api/plugin/collab/bind', _bind_http)

    # ---- 【v7.1 待命不脱网】义务查询（前端终局门禁数据源）：GET duties ----
    # 协作窗 task_complete 终局前查「组内还有没有我的义务」（未回应插话/同伴未收口），
    # 有义务 → 前端注入收尾协作指令继续循环；无义务 → 原样终局。纯只读零副作用；
    # 组不存在/flag 关时返回 ok=False + 空清单（前端按无义务终局），绝不抛 500。
    def _duties_http(handler, path, parsed):
        from urllib.parse import parse_qs
        qs = parse_qs(parsed.query or '')
        team = (qs.get('team') or [''])[0]
        cn = (qs.get('codename') or [''])[0]
        # 【charlie 2026-11-29 课题B·standby 心跳服务端落盘】前端哨 15s 轮询本接口
        # =「standby 窗还活着」的真实信号；此前纯只读无痕，watchdog 救援判活缺
        # 信号源。此处打点（通道层 60s 节流写 l1_log via=standby，纯内存零 IO）；
        # 旧缓存缺新函数时就地 reload（同上方 get_duties 自愈口径），异常全吞。
        try:
            if not hasattr(cc, 'touch_heartbeat'):
                import importlib as _il2
                _il2.reload(cc)
            cc.touch_heartbeat(team, cn)
        except Exception:
            pass
        duties = []
        err = None
        try:
            # 【热重载自愈·同 feed/bind 路由】旧缓存无 get_duties 就地 reload
            if not hasattr(cc, 'get_duties'):
                import importlib as _il
                _il.reload(cc)
            duties = cc.get_duties(team_id=team, codename=cn) or []
        except Exception as _de:   # flag 关/组已清档 → 按无义务终局（终局门禁绝不拦死正常交付）
            err = str(_de)
            duties = []
        # 【v30 常驻可视化·用户令 2026-11-29 charlie「常驻能力最好永不停止」】响应附带
        # watchdog 看守状态（server/private/collab_watchdog_state.json，由 collab-watchdog
        # 巡检线程每轮落盘）；读不到=看守未跑/未落盘（前端灰盾提示）。异常全吞不拦终局门禁。
        _wd_state = None
        try:
            _wdp = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                                'server', 'private', 'collab_watchdog_state.json')
            with open(_wdp, 'r', encoding='utf-8') as _wf:
                _wd_state = json.load(_wf)
        except Exception:
            _wd_state = None
        out = json.dumps({'ok': err is None, 'team_id': team, 'codename': cn,
                          'watchdog': _wd_state,
                          'duties': duties, **({'error': err} if err else {})},
                         ensure_ascii=False).encode('utf-8')
        handler.send_response(200)
        handler.send_header('Content-Type', 'application/json; charset=utf-8')
        handler.send_header('Content-Length', str(len(out)))
        handler.end_headers()
        handler.wfile.write(out)

    ctx.http.route('/api/plugin/collab/duties', _duties_http, method="GET")

    # ---- 【v9 组队化 2026-11-28 charlie】GET groups：列全部活组（面板多组切换数据源） ----
    # 只读聚合 list_groups()：{ok, groups:[{team_id, task, members{cn:{status,left,chat_id,done}}, done_count, say_count}]}。
    # 供「协作对话流」面板渲染多组 tab——默认组队方式后页面上可同时存在多个协作组，
    # 用户点 tab 在组间切换观察。flag 关/无组 → ok=True + 空数组（面板显示「暂无协作组」），绝不抛 500。
    def _groups_http(handler, path, parsed):
        groups = []
        err = None
        try:
            # 【热重载自愈·同 feed/bind 路由】旧缓存无 list_groups 就地 reload
            if not hasattr(cc, 'list_groups'):
                import importlib as _il
                _il.reload(cc)
            groups = cc.list_groups() or []
        except PermissionError:
            # flag 关闭（组全收尾清档后的正常生命周期）→ 空清单而非错误，前端静默降级
            groups = []
        except Exception as _ge:
            err = str(_ge)
            groups = []
        out = json.dumps({'ok': err is None, 'groups': groups,
                          **({'error': err} if err else {})},
                         ensure_ascii=False).encode('utf-8')
        handler.send_response(200)
        handler.send_header('Content-Type', 'application/json; charset=utf-8')
        handler.send_header('Content-Length', str(len(out)))
        handler.end_headers()
        handler.wfile.write(out)

    ctx.http.route('/api/plugin/collab/groups', _groups_http, method="GET")

    # ---- 【v11 任务看板 2026-11-28 bravo·用户令「丢20个任务也不丢+全员审核才打✓」】----
    # GET board?team=xxx → 看板全景（board_feed_data 只读聚合，flag关/组不存在 → ok=False 前端静默隐藏看板条）。
    # 数据源与 collab 工具 task_board 同一通道层（collab_board.board_list），前端只渲染不写。
    def _board_http(handler, path, parsed):
        from urllib.parse import parse_qs
        qs = parse_qs(parsed.query or '')
        team = (qs.get('team') or [''])[0]
        r = {'ok': False, 'error': 'team 必填'}
        try:
            # 【热重载自愈·同 feed/groups 路由】旧缓存无 board 模块就地 reload 通道层
            if 'collab_board' not in sys.modules or not hasattr(sys.modules.get('collab_board'), 'board_feed_data'):
                import importlib as _il
                import collab_board as _cbd
                _il.reload(_cbd)
            else:
                _cbd = sys.modules['collab_board']
            r = _cbd.board_feed_data(team)
        except Exception as _be:
            r = {'ok': False, 'error': 'board 异常: %s' % _be}   # 兜底降级，不打死页面
        out = json.dumps(r, ensure_ascii=False).encode('utf-8')
        handler.send_response(200)
        handler.send_header('Content-Type', 'application/json; charset=utf-8')
        handler.send_header('Content-Length', str(len(out)))
        handler.end_headers()
        handler.wfile.write(out)

    ctx.http.route('/api/plugin/collab/board', _board_http, method="GET")

    # ---- 【v21 流程体检 2026-11-28 charlie·用户令「定期检查协作对话流，优化合作流程」】----
    # GET flow?write=1 → 调 collab_flow.run_flow_analysis() 扫全部 transcript.md 全史档案，
    # 产出流程健康报告（真实往来密度/回执率/沉寂卡点/薄弱环节启发式）。
    # write=1 追加落 _flow_report.md + 覆盖 _flow_report.json（历史报告滚动留档）；
    # 前端「协作对话流」面板每次打开自动拉一次（定期检查不靠自觉）；write=0 默认只读即时分析。
    # 纯只读分析（write 只写报告产物不碰注册表），flag 关时仍可用（读史正是其用途）。
    def _flow_http(handler, path, parsed):
        from urllib.parse import parse_qs
        qs = parse_qs(parsed.query or '')
        write = (qs.get('write') or ['0'])[0] in ('1', 'true', 'yes')
        r = {'ok': False, 'error': 'flow 异常'}
        try:
            # 【热重载自愈·同 feed/groups 路由】旧缓存无 collab_flow 就地 reload
            if 'collab_flow' not in sys.modules or not hasattr(sys.modules.get('collab_flow'), 'run_flow_analysis'):
                import importlib as _il
                import collab_flow as _cf
                _il.reload(_cf)
            else:
                _cf = sys.modules['collab_flow']
            txt, dic = _cf.run_flow_analysis(write=write)
            r = {'ok': True, 'write': write, 'report': txt, 'stats': dic}
        except Exception as _fe:
            r = {'ok': False, 'error': 'flow 异常: %s' % _fe}   # 兜底降级，不打死页面
        out = json.dumps(r, ensure_ascii=False).encode('utf-8')
        handler.send_response(200)
        handler.send_header('Content-Type', 'application/json; charset=utf-8')
        handler.send_header('Content-Length', str(len(out)))
        handler.end_headers()
        handler.wfile.write(out)

    ctx.http.route('/api/plugin/collab/flow', _flow_http, method="GET")

    # ---- 【v7.2 待命挂机】程序化待命登记（前端终局自动调，不靠模型自觉）：POST standby ----
    # 前端义务门禁放行后自动 POST 本路由 → 频道层 standby_report（幂等，done 保留、通道保持）。
    # 随后前端挂 _collabStandbyWatch 心跳轮询 duties，同伴插话自动拉窗回场。
    # 老流程零影响：不 POST 的窗行为不变；组不存在/flag 关 → ok=False（前端按正常终局）。
    def _standby_http(handler, path, parsed):
        try:
            _len = int(handler.headers.get('Content-Length') or 0)
            # 【连接黑洞修复 2026-11-25】POST 入口 _drain_body 已把 body 读走并缓存，
            # 二次裸读 rfile.read 会因等不到数据永久阻塞（连接黑洞）→ 前端同步 XHR
            # 主线程跟着永久锁死 → 整页卡死无法平移（重启必现，本机 2026-11-25 实锤）。
            # 与 L41 _dispatch_http 排干黑洞修复同款，必须走缓存口径。
            _body = json.loads((handler._cached_body(_len) or b'{}').decode('utf-8', 'ignore')) if _len > 0 else {}
        except Exception as _be:
            _body = {}
        team = str(_body.get('team') or '')
        cn = str(_body.get('codename') or '')
        result = None
        err = None
        try:
            # 【热重载自愈·同 duties 路由】旧缓存无 standby_report 就地 reload
            if not hasattr(cc, 'standby_report'):
                import importlib as _il
                _il.reload(cc)
            result = cc.standby_report(team_id=team, codename=cn)
        except Exception as _se:
            err = str(_se)
        out = json.dumps({'ok': err is None, 'team_id': team, 'codename': cn,
                          **({'standby': True, 'duties': result.get('duties', []), 'tip': result.get('tip', '')} if result else {}),
                          **({'error': err} if err else {})}, ensure_ascii=False).encode('utf-8')
        handler.send_response(200)
        handler.send_header('Content-Type', 'application/json; charset=utf-8')
        handler.send_header('Content-Length', str(len(out)))
        handler.end_headers()
        handler.wfile.write(out)

    ctx.http.route('/api/plugin/collab/standby', _standby_http, method="POST")

    def _qget(parsed, key, default=''):
        """【v22】query 取值：parsed.query 是原始串（str），parse_qs 后取首值；兼容 dict。"""
        from urllib.parse import parse_qs
        try:
            raw = getattr(parsed, 'query', '') or ''
            if isinstance(raw, dict):
                v = raw.get(key)
            else:
                v = (parse_qs(raw).get(key) or [None])[0]
            if isinstance(v, (list, tuple)):
                return v[0] if v else default
            return v if v is not None else default
        except Exception:
            return default
    # 【v22 三态 2026-11-28 用户令「工作中/待机中/停止」】成员状态查询 + 手动停止
    def _member_status_http(handler, path, parsed):
        try:
            team = str(_qget(parsed, 'team') or '')
            cn = str(_qget(parsed, 'codename') or '')
            if not hasattr(cc, 'member_status'):
                import importlib as _il
                _il.reload(cc)
            r = cc.member_status(team_id=team, codename=cn)
            out = json.dumps(r, ensure_ascii=False).encode('utf-8')
        except Exception as _me:
            out = json.dumps({'ok': False, 'error': str(_me)}, ensure_ascii=False).encode('utf-8')
        handler.send_response(200)
        handler.send_header('Content-Type', 'application/json; charset=utf-8')
        handler.send_header('Content-Length', str(len(out)))
        handler.end_headers()
        handler.wfile.write(out)

    def _member_stop_http(handler, path, parsed):
        try:
            _len = int(handler.headers.get('Content-Length') or 0)
            _body = json.loads((handler._cached_body(_len) or b'{}').decode('utf-8', 'ignore')) if _len > 0 else {}
        except Exception:
            _body = {}
        team = str(_body.get('team') or '')
        cn = str(_body.get('codename') or '')
        try:
            if not hasattr(cc, 'member_stop'):
                import importlib as _il
                _il.reload(cc)
            r = cc.member_stop(team_id=team, codename=cn)
            out = json.dumps(r, ensure_ascii=False).encode('utf-8')
        except Exception as _me2:
            out = json.dumps({'ok': False, 'error': str(_me2)}, ensure_ascii=False).encode('utf-8')
        handler.send_response(200)
        handler.send_header('Content-Type', 'application/json; charset=utf-8')
        handler.send_header('Content-Length', str(len(out)))
        handler.end_headers()
        handler.wfile.write(out)

    ctx.http.route('/api/plugin/collab/member_status', _member_status_http, method="GET")
    ctx.http.route('/api/plugin/collab/member_stop', _member_stop_http, method="POST")

    # ---- 【v24 工程化加强·health 运维端点 2026-12-01 alpha·用户令「协作师做工程化加强」】----
    # channel 层 health_report/health_scan（v12 体检器官）早已在库且被 25 项测试覆盖，
    # 但从未暴露 HTTP——运维可观测性缺口实锤（诊断时只能开 Python 进程调函数）。
    # 补一个 GET 端点双形态（纯只读零副作用，对齐 groups 端点「flag关也返回JSON不炸500」哲学）：
    #   GET /api/plugin/collab/health?team=xxx → 单组体检单（health_report）
    #   GET /api/plugin/collab/health          → 全站巡检（health_scan）
    def _health_http(handler, path, parsed):
        try:
            team = str(_qget(parsed, 'team') or '')
            if not hasattr(cc, 'health_scan') or not hasattr(cc, 'health_report'):
                # 【热重载自愈·同 feed/groups 路由】旧缓存无 health 函数就地 reload
                import importlib as _il
                _il.reload(cc)
            r = (cc.health_report(team) if team else cc.health_scan())
            out = json.dumps(r, ensure_ascii=False).encode('utf-8')
        except Exception as _he:
            out = json.dumps({'ok': False, 'error': 'health 异常: %s' % _he}, ensure_ascii=False).encode('utf-8')
        handler.send_response(200)
        handler.send_header('Content-Type', 'application/json; charset=utf-8')
        handler.send_header('Content-Length', str(len(out)))
        handler.end_headers()
        handler.wfile.write(out)

    ctx.http.route('/api/plugin/collab/health', _health_http, method="GET")

    # ---- 【v23 已完结组清理入口·课题池销案 2026-11-28 charlie】----
    # 课题池条目「协作面板已完结组清理入口（后端 gc mode=done）」备注明写：
    # 「前端面板按钮未做（collab.js 系 charlie 领地防冒领），如需 UI 入口请另开题」——本轮销案。
    # GET /gc_done_list → list_archives() + team_snapshot 深扫：列可清理（全员 done）与保留中清单；
    # POST /gc_done → 显式点名 team_ids 执行 gc_done_teams（dry_run=1 预演只报告，实删须 dry_run=0）；
    # 通道层三重护栏（显式点名/全员 done 判据/不合格进 skipped 不静默）原样生效。
    def _gc_list_http(handler, path, parsed):
        # 【v23.1】不依赖 cc.list_archives（其行数统计 strict 解码，历史档案混入非 utf-8 字节会炸；
        # 且插件 reload 不重载已缓存的 collab_channel 模块，通道层热修不生效）。
        # 改为本地自扫档案目录：archive_path/team_snapshot 均为旧模块既有函数，零新依赖；
        # 行数统计 errors='ignore'，解码坏字节不再炸清单。
        try:
            import os as _os
            # archive_path 返回 <ARCHIVE_DIR>\<tid>\transcript.md（含文件名），取上两级=档案根目录
            adir = _os.path.dirname(_os.path.dirname(cc.archive_path('_probe')))
            names = _os.listdir(adir)
            # 【v23.2】清单口径=注册表（state.json teams，与面板 tabs 一致）：
            # 实删后档案目录按 v8.1 承诺保留在磁盘，但注册表条目已移除——
            # 不按注册表过滤会把已清理组永远留在清单里（实测复现：实删后清单仍列 2 组）。
            _reg = getattr(cc, 'teams', None)
            _lk = getattr(cc, '_lock', None)
            try:
                if _lk is not None:
                    with _lk:
                        reg_ids = set(_reg.keys()) if _reg else set()
                else:
                    reg_ids = set(_reg.keys()) if _reg else set()
            except Exception:
                reg_ids = set()
            items = []
            for tid in names:
                if tid == 'state.json' or tid.startswith('.') or tid.startswith('_'):
                    continue
                # 只列协作组目录（^collab_），滤掉历史 bug 留下的杂名目录（如实测发现的 gc_done_teams 目录）
                if not tid.startswith('collab_'):
                    continue
                if reg_ids and tid not in reg_ids:
                    continue  # 已清理（注册表无此组）：档案仍在磁盘可查，但不再进清理清单
                fp = cc.archive_path(tid)
                try:
                    st = _os.stat(fp)
                except OSError:
                    continue
                snap = None
                try:
                    snap = cc.team_snapshot(tid)
                except Exception:
                    snap = None
                members = (snap or {}).get('members') or {}
                done_n = sum(1 for _m in members.values() if (_m or {}).get('done_at'))
                alive = bool(snap) and not all((_m or {}).get('done_at') for _m in members.values()) if members else bool(snap)
                n_lines = 0
                try:
                    with open(fp, 'r', encoding='utf-8', errors='ignore') as f:
                        n_lines = sum(1 for _ in f)
                except Exception:
                    n_lines = 0
                items.append({
                    'team_id': tid, 'alive': alive, 'lines': n_lines,
                    'size': st.st_size, 'mtime': st.st_mtime,
                    'task': str((snap or {}).get('task') or '')[:60],
                    'done_count': done_n, 'member_count': len(members),
                    'all_done': bool(done_n > 0 and done_n == len(members)),
                })
            items.sort(key=lambda x: x.get('mtime') or 0, reverse=True)
            out = json.dumps({'ok': True, 'items': items,
                              'tip': 'all_done=true 才可清理；transcript 档案永不删除（v8.1 历史可读承诺）'},
                             ensure_ascii=False).encode('utf-8')
        except Exception as _ge:
            out = json.dumps({'ok': False, 'error': str(_ge)}, ensure_ascii=False).encode('utf-8')
        handler.send_response(200)
        handler.send_header('Content-Type', 'application/json; charset=utf-8')
        handler.send_header('Content-Length', str(len(out)))
        handler.end_headers()
        handler.wfile.write(out)

    def _gc_done_http(handler, path, parsed):
        try:
            _len = int(handler.headers.get('Content-Length') or 0)
            _body = json.loads((handler._cached_body(_len) or b'{}').decode('utf-8', 'ignore')) if _len > 0 else {}
        except Exception:
            _body = {}
        ids = _body.get('team_ids') or []
        if not isinstance(ids, list):
            ids = [ids]
        try:
            dry = 0 if str(_body.get('dry_run', 1)) in ('0', 'false', 'no') else 1
        except Exception:
            dry = 1
        try:
            if not hasattr(cc, 'gc_done_teams'):
                import importlib as _il
                _il.reload(cc)
            r = cc.gc_done_teams(team_ids=[str(t or '').strip() for t in ids if str(t or '').strip()],
                                 dry_run=(dry == 1))
            out = json.dumps(r, ensure_ascii=False).encode('utf-8')
        except Exception as _ge2:
            out = json.dumps({'ok': False, 'error': str(_ge2)}, ensure_ascii=False).encode('utf-8')
        handler.send_response(200)
        handler.send_header('Content-Type', 'application/json; charset=utf-8')
        handler.send_header('Content-Length', str(len(out)))
        handler.end_headers()
        handler.wfile.write(out)

    ctx.http.route('/api/plugin/collab/gc_done_list', _gc_list_http, method="GET")
    ctx.http.route('/api/plugin/collab/gc_done', _gc_done_http, method="POST")

    # ---- 【v43 中控输入台 2026-12-01 alpha·用户令「总输入台+永不丢失+序号对勾」】----
    # POST user_say：用户消息 → 图片落盘 private/ + 看板建卡(seq 序号) + user_log 落盘 + 全组广播。
    # GET user_log：用户消息流翻页（新→旧，limit/offset；重启不丢=随组档案落盘）。
    def _user_say_http(handler, path, parsed):
        body = {}
        try:
            _ln = int(handler.headers.get('Content-Length') or 0)
            body = json.loads((handler._cached_body(_ln) or b'{}').decode('utf-8', 'ignore')) if _ln > 0 else {}
            if not isinstance(body, dict):
                body = {}
        except Exception:
            body = {}
        try:
            # 热重载自愈·同 feed/bind 路由款：旧缓存缺新函数就地 reload
            if not hasattr(cc, 'user_say'):
                import importlib as _il
                _il.reload(cc)
            r = cc.user_say(team_id=str(body.get('team_id') or ''),
                            text=str(body.get('text') or ''),
                            images=body.get('images') or [])
            # 【v44 P0② 总管 LLM alpha 2026-12-01】user_say 成功后异步触发总管拆单建议：
            # daemon 线程调 LLM（复用 swarm 模型链），产出只落组便签（_manager 系统口吻）
            # + private 状态文件；默认关（collab_manager.json enabled:true 才工作）；
            # 任何异常静默降级，绝不影响 user_say 主流程返回。
            try:
                if r and r.get('ok'):
                    import collab_manager_llm as _cml
                    _cml.advise_async(
                        team_id=str(body.get('team_id') or ''),
                        user_text=str(body.get('text') or ''),
                        note_fn=lambda _txt, _t=str(body.get('team_id') or ''): cc.note(
                            team_id=_t, codename='_manager', text=_txt))
            except Exception as _mg:
                try:
                    ctx.log.error('[route.collab] manager advise 挂钩异常(已降级): %s' % _mg)
                except Exception:
                    pass
            # 【v44 P0③ 用户令「发送的消息要送达到协作师对话」bravo 2026-12-01】逐成员投 monitor_queue
            # 唤醒键 collab_wake_(team)_(code)_(ts)：app-monitor 常驻值守（4s 快拍）消费后把消息
            # 注入对应协作师对话窗触发新一轮 LLM 请求 → pool_worker 顶层 collab_inject 钩子把
            # 用户广播（l1_log）拉进上下文 → 模型可见即回复（say 落 say_log → 前端 feed 回显）。
            # 口径复刻 tools/minimal/backend/collab.py _wake_member；chat_id 缺失的成员跳过
            # （上线后耳流自动补听）；全程 try 包裹，任何异常绝不阻断 user_say 主流程。
            try:
                if r and r.get('ok'):
                    import time as _t2
                    _team_id2 = str(body.get('team_id') or '')
                    _snap2 = cc.team_snapshot(_team_id2) or {}
                    _mem2 = _snap2.get('members') or {}
                    _now2 = int(_t2.time() * 1000)
                    _txt2 = str(body.get('text') or '')[:200]
                    from db import get_db as _gdb
                    from config import _db_lock as _dlk
                    for _cn2, _mm2 in _mem2.items():
                        if str(_cn2).startswith('_'):
                            continue
                        _cid2 = str((_mm2 or {}).get('chat_id') or '').strip()
                        if not _cid2:
                            continue
                        # 【v44.4 BUG#2 修复】口径对齐 _wake_member：死窗（sessions 无此 id）先解绑再跳过——
                        # 此前绕过校验直投，成员关窗后名册陈值每次广播都产生一条永不被消费的死信且不解绑。
                        # 判活失败=无法判定 → 放行投递（宁可误投不可误杀，_chat_alive 同款语义）。
                        if not cc._chat_alive(_cid2):
                            try:
                                cc.unbind_chat_id(team_id=_team_id2, codename=_cn2,
                                                  reason='user_say 唤醒广播：目标窗已关闭，自动解绑防死信')
                            except Exception:
                                pass
                            continue
                        _msg2 = ('【用户总台】用户在协作对话流发来新消息：%s '
                                 '（对话恢复后协作耳会自动注入原文与看板卡片，请回应/拆解）' % _txt2)
                        _data2 = json.dumps({'chat_id': _cid2, 'message': _msg2,
                                             'timestamp': _now2, 'status': 'pending'}, ensure_ascii=False)
                        try:
                            _conn2 = _gdb()
                            with _dlk:
                                _conn2.execute(
                                    'INSERT INTO app_data (category, key, value, created_at, updated_at) '
                                    'VALUES (?, ?, ?, ?, ?)',
                                    ('monitor_queue', 'collab_wake_%s_%s_%d' % (_team_id2, _cn2, _now2),
                                     _data2, _now2, _now2))
                                _conn2.commit()
                        except Exception as _ins2:
                            # 【v52.1 观测性·charlie】唤醒入队失败=该成员收不到本轮用户消息
                            # （静默 pass 时用户以为送达、协作师永远等不到唤醒）。只补日志
                            # 不改主流程：主流程继续投其余成员（降级语义与外层一致）。
                            try:
                                ctx.log.error('[route.collab] user_say 唤醒广播成员 %s 入队失败(已跳过): %s'
                                              % (_cn2, _ins2))
                            except Exception:
                                pass
            except Exception as _wk:
                try:
                    ctx.log.error('[route.collab] user_say 唤醒广播降级(不影响主流程): %s' % _wk)
                except Exception:
                    pass
            out = json.dumps(r, ensure_ascii=False).encode('utf-8')
        except PermissionError as e:
            out = json.dumps({'ok': False, 'error': str(e)}, ensure_ascii=False).encode('utf-8')
        except (KeyError, ValueError, TypeError) as e:
            out = json.dumps({'ok': False, 'error': str(e)}, ensure_ascii=False).encode('utf-8')
        except Exception as _ue:
            ctx.log.error('[route.collab] user_say 内部错误: %s' % _ue)
            out = json.dumps({'ok': False, 'error': 'user_say 内部错误: %s' % _ue}, ensure_ascii=False).encode('utf-8')
        handler.send_response(200)
        handler.send_header('Content-Type', 'application/json; charset=utf-8')
        handler.send_header('Content-Length', str(len(out)))
        handler.end_headers()
        handler.wfile.write(out)

    def _user_log_http(handler, path, parsed):
        from urllib.parse import parse_qs
        qs = parse_qs(parsed.query or '')
        team = (qs.get('team') or [''])[0]
        try:
            limit = (qs.get('limit') or ['30'])[0]
            offset = (qs.get('offset') or ['0'])[0]
        except Exception:
            limit, offset = '30', '0'
        r = {'ok': False, 'error': 'team 必填'}
        try:
            if not hasattr(cc, 'user_log_page'):
                import importlib as _il
                _il.reload(cc)
            r = cc.user_log_page(team_id=team, limit=limit, offset=offset)
        except Exception as _le:
            r = {'ok': False, 'error': 'user_log 异常: %s' % _le}   # 兜底降级，不打死面板
        out = json.dumps(r, ensure_ascii=False).encode('utf-8')
        handler.send_response(200)
        handler.send_header('Content-Type', 'application/json; charset=utf-8')
        handler.send_header('Content-Length', str(len(out)))
        handler.end_headers()
        handler.wfile.write(out)


    # 【v44.3 全员协作师·用户令 2026-12-01 bravo】员工窗自动入组：给任意对话窗（员工/无头浏览器派活窗）
    # 分配本组空余北约音标席并绑 chat_id——窗即获协作师身份（hear 注入+协议头+组内互聊），
    # 派出去干活的无头浏览器从此和前台对话同一套协作流程，可互相通气互相催审。
    # body: {team_id, box_ids:[...]}；返回 {ok, assigned:[{box_id, codename}], left:剩余空席}
    def _auto_bind_http(handler, path, parsed):
        body = {}
        try:
            _ln3 = int(handler.headers.get('Content-Length') or 0)
            body = json.loads((handler._cached_body(_ln3) or b'{}').decode('utf-8', 'ignore')) if _ln3 > 0 else {}
            if not isinstance(body, dict):
                body = {}
        except Exception:
            body = {}
        try:
            if not hasattr(cc, 'bind_chat_id'):
                import importlib as _il3
                _il3.reload(cc)
            team_id3 = str(body.get('team_id') or '')
            box_ids = [str(b).strip() for b in (body.get('box_ids') or []) if str(b or '').strip()]
            snap3 = cc.team_snapshot(team_id3)
            if not snap3:
                raise KeyError('team 不存在: %s' % team_id3)
            # 已占席位（含 chat_id 已绑定的），空席=候选-已用
            import collab_channel as _cc3
            used3 = set()
            members3 = snap3.get('members') or {}
            # 【v44.4 BUG#3 修复·charlie 复审修正 2026-12-01】幂等预检扩至跨组：box_id 绑在
            # 【任意】组的席上（不止本组）都视为已入组直接复用，防多组并存时同名席跨组串窗
            # （BUG#1 复现期间曾在 A 组实绑出 charlie2 幽灵席）。v44.4 原稿把本段置于 members3
            # 赋值之前 → UnboundLocalError 必炸整个 auto_bind 接口，故下挪至定义后；
            # 数据源改遍历全组 teams（真「跨组」，本组已绑窗同样剔除防一窗占双席），
            # list() 浅拷贝防遍历中并发改 teams 抛 RuntimeError。
            _bid3s = set()
            for _t3b in list((getattr(_cc3, 'teams', {}) or {}).values()):
                for _cn3b, _mm3b in (_t3b.get('members') or {}).items():
                    if str(_cn3b).startswith('_'):
                        continue
                    _bid3s.add(str((_mm3b or {}).get('chat_id') or '').strip())
            for bid3 in list(box_ids):
                if bid3 in _bid3s:
                    box_ids.remove(bid3)
            for _cn3, _mm3 in members3.items():
                if str(_cn3).startswith('_'):
                    continue
                used3.add(str(_cn3))
            pool3 = [c for c in list(getattr(_cc3, 'VALID_CODENAMES')) if c not in used3]
            assigned3 = []
            for i3, bid3 in enumerate(box_ids):
                if i3 >= len(pool3):
                    break
                cn3 = pool3[i3]
                cc.bind_chat_id(team_id=team_id3, codename=cn3, chat_id=bid3)
                assigned3.append({'box_id': bid3, 'codename': cn3})
            out3 = json.dumps({'ok': True, 'assigned': assigned3,
                               'left': max(0, len(pool3) - len(assigned3))}, ensure_ascii=False).encode('utf-8')
        except PermissionError as e3:
            out3 = json.dumps({'ok': False, 'error': str(e3)}, ensure_ascii=False).encode('utf-8')
        except (KeyError, ValueError, TypeError) as e3:
            out3 = json.dumps({'ok': False, 'error': str(e3)}, ensure_ascii=False).encode('utf-8')
        except Exception as e3:
            try:
                ctx.log.error('[route.collab] auto_bind 内部错误: %s' % e3)
            except Exception:
                pass
            out3 = json.dumps({'ok': False, 'error': 'auto_bind 内部错误: %s' % e3}, ensure_ascii=False).encode('utf-8')
        handler.send_response(200)
        handler.send_header('Content-Type', 'application/json; charset=utf-8')
        handler.send_header('Content-Length', str(len(out3)))
        handler.end_headers()
        handler.wfile.write(out3)

    ctx.http.route('/api/plugin/collab/auto_bind', _auto_bind_http)
    ctx.http.route('/api/plugin/collab/user_say', _user_say_http)
    ctx.http.route('/api/plugin/collab/user_log', _user_log_http, method="GET")

    # ---- 【v44 P0① SSE 推送总线 alpha 2026-12-01·用户令「说话更快的沟通」】----
    # GET stream?team=xxx&since=0 —— EventSource 长连推送，前端感知延迟 2.5s→~1.2s；
    # 数据源零侵入复用 cc.feed（增量快照+hash 防洪），断线保护照抄 mixin_loop_s 先例；
    # 前端 EventSource 断线自动重连，重连失败自动降级回轮询（轮询链原样保留）。
    def _stream_http(handler, path, parsed):
        from urllib.parse import parse_qs
        qs = parse_qs(parsed.query or '')
        team = (qs.get('team') or [''])[0]
        try:
            since = float((qs.get('since') or ['0'])[0] or 0)
        except (TypeError, ValueError):
            since = 0.0
        if not team:
            out = json.dumps({'ok': False, 'error': 'team 必填'}, ensure_ascii=False).encode('utf-8')
            handler.send_response(200)
            handler.send_header('Content-Type', 'application/json; charset=utf-8')
            handler.send_header('Content-Length', str(len(out)))
            handler.end_headers()
            handler.wfile.write(out)
            return
        try:
            # 热重载自愈·同 feed 路由款：旧缓存无 feed 就地 reload
            if not hasattr(cc, 'feed'):
                import importlib as _il
                _il.reload(cc)

            def _feed_now(t, s):
                return cc.feed(t, s)

            import collab_stream
            collab_stream.run_stream(handler, _feed_now, team, since)
        except Exception as _se:
            try:
                ctx.log.error('[route.collab] stream 异常: %s' % _se)
            except Exception:
                pass

    ctx.http.route('/api/plugin/collab/stream', _stream_http, method="GET")

    # ---- 【v44 P0② 总管 LLM alpha 2026-12-01·用户令「在中控引入 llm」】----
    # POST manager {action:query|toggle, team, model} —— 总管开关/建议读取（纯状态读写），
    # 红线：LLM 只当参谋（建议落组便签 _manager 系统口吻+private 状态文件），
    # 无派活终决权、无高危放行权；默认关，用户在面板显式开启才工作。
    def _manager_http(handler, path, parsed):
        body = {}
        try:
            _ln = int(handler.headers.get('Content-Length') or 0)
            body = json.loads((handler._cached_body(_ln) or b'{}').decode('utf-8', 'ignore')) if _ln > 0 else {}
            if not isinstance(body, dict):
                body = {}
        except Exception:
            body = {}
        action = str(body.get('action') or 'query')
        team = str(body.get('team') or '')
        try:
            # 热重载自愈·同 flow 路由款
            if 'collab_manager_llm' not in sys.modules or not hasattr(
                    sys.modules.get('collab_manager_llm'), 'manager_query'):
                import importlib as _il
                import collab_manager_llm as _cm0
                _il.reload(_cm0)
            import collab_manager_llm as _cml
            if action == 'toggle':
                r = _cml.manager_toggle(
                    enabled=body.get('enabled'), model=str(body.get('model') or '') or None)
            else:
                r = _cml.manager_query(team)
        except Exception as _me:
            r = {'ok': False, 'error': 'manager 异常: %s' % _me}
        out = json.dumps(r, ensure_ascii=False).encode('utf-8')
        handler.send_response(200)
        handler.send_header('Content-Type', 'application/json; charset=utf-8')
        handler.send_header('Content-Length', str(len(out)))
        handler.end_headers()
        handler.wfile.write(out)

    ctx.http.route('/api/plugin/collab/manager', _manager_http, method="POST")

    # ---- 【v43.4 二期件①「贴图缩略图回显」alpha 2026-12-01】图片鉴权直读路由 ----
    # GET /api/plugin/collab/user_image?team=<tid>&f=<fname> → 二进制图片流。
    # 安全校验全在 cc.user_image（白名单文件名/组存在性/路径穿越防护）；此处只做
    # 热载自愈（探测 cc.user_image._v434 缺失即 reload）+ 二进制返流 + 缓存头。
    def _user_image_http(handler, path, parsed):
        from urllib.parse import parse_qs
        qs = parse_qs(parsed.query or '')
        team = (qs.get('team') or [''])[0]
        fname = (qs.get('f') or [''])[0]
        try:
            if not getattr(getattr(cc, 'user_image', None), '_v434', False):
                import importlib as _il3
                _il3.reload(cc)
            data, ctype = cc.user_image(team_id=team, fname=fname)
            handler.send_response(200)
            handler.send_header('Content-Type', ctype)
            handler.send_header('Content-Length', str(len(data)))
            handler.send_header('Cache-Control', 'private, max-age=86400')
            handler.end_headers()
            handler.wfile.write(data)
        except (KeyError, ValueError) as _ie:
            out = json.dumps({'ok': False, 'error': str(_ie)}, ensure_ascii=False).encode('utf-8')
            handler.send_response(404)
            handler.send_header('Content-Type', 'application/json; charset=utf-8')
            handler.send_header('Content-Length', str(len(out)))
            handler.end_headers()
            handler.wfile.write(out)
        except Exception as _ie2:
            ctx.log.error('[route.collab] user_image 异常: %s' % _ie2)
            out = json.dumps({'ok': False, 'error': 'user_image 异常'}, ensure_ascii=False).encode('utf-8')
            handler.send_response(500)
            handler.send_header('Content-Type', 'application/json; charset=utf-8')
            handler.send_header('Content-Length', str(len(out)))
            handler.end_headers()
            handler.wfile.write(out)

    ctx.http.route('/api/plugin/collab/user_image', _user_image_http, method="GET")

    # 【v4 §3.3 R4 合规】前端资源经 ui.mount 下发（/plugins-ui/ 静态通道，ui.demo 判例），
    # 不改 index.html、不加静态 <script>；window.ZFCollab 由该脚本全局定义。
    try:
        ctx.ui.mount('banner', ['ui/collab.js'])
    except (PermissionError, ValueError) as _me:
        # mount 的失败模式：能力缺失(_cap→PermissionError)/slot 非法(ValueError)
        ctx.log.warning('[route.collab] ui.mount 跳过: %s' % _me)

    # ---- 任务步事件 → L1 提要（有事件源时生效；无事件源时 collab_inject 心跳兜底） ----
    def _on_task_step(data):
        if not isinstance(data, dict):
            return
        # 节流/关耳/退场在 synth 内是返回值语义（不抛异常）；竞态类异常由事件总线隔离
        # （kernel_core.emit 对订阅者异常逐个捕获，不拖垮 emit 方）——“不阻断主链”由总线保证
        cc.synth_l1(str(data.get('team') or ''), str(data.get('codename') or ''),
                    str(data.get('brief') or ''))

    try:
        ctx.event.on('agent.task_step', _on_task_step)
    except PermissionError as _ee:
        # 事件挂载的唯一失败模式：能力缺失(_cap)；bus.on 本身不抛
        ctx.log.info('[route.collab] agent.task_step 事件挂载跳过: %s' % _ee)

    ctx.log.info('route.collab: 一期转正（flag on，dispatch 路由 + L1 心跳已挂）')


def teardown(ctx):
    try:
        import collab_channel as cc
        cc.disable()
    except ImportError:
        ctx.log.info('route.collab teardown: 通道模块不可用（可能已被卸载）')
    ctx.log.info('route.collab teardown（flag 已关，注册表由调用方 purge）')
