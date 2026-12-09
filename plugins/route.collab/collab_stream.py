# -*- coding: utf-8 -*-
"""collab_stream.py —— v44 P0① SSE 推送总线（alpha 2026-12-01）

用户令「说话更快的沟通」：协作对话流前端从 2.5s 轮询升级为 SSE 毫秒级推送。

设计（全部复刻系统内成熟先例，零新依赖）：
- 响应形态照抄 routes/mixin_loop_s.py L98-132（text/event-stream + 断线保护 + 收流条件）
- 数据源零侵入：循环调用既有 cc.feed(team_id, since_ts)（collab_channel.py L2570），
  不动任何锁/日志/水位语义；feed 本就线程安全（_lock RLock）
- 防洪：全量快照剥离时钟字段后做稳定 JSON 序列化 hash 比对，内容无变化不推帧
- 断线保护：客户端断开时 handler.wfile.write 抛异常 → break 让 ThreadingHTTPServer
  收尾（server_runtime_shared.QuietHTTPServer 静默 ConnectionReset，不刷 crash.log）
- 保活：每约 18s 一条 SSE 注释 ping 行（规范注释帧，任何客户端自动忽略）
- 收流：20 分钟无变化即收（对齐 mixin_loop_s idle>2400×0.5s 口径）
- 红线：只读。本模块零写副作用（不落盘、不动组档案、不占通知额度）

handler 侧由 plugins/route.collab/main.py 注册 GET /api/plugin/collab/stream?team=xxx
前端 EventSource 断线自动重连（EventSource 原生行为），重连失败时前端自动降级回轮询。

【v44.1 找茬修复 alpha 2026-12-01】两大毛病（tests/test_v44_foundbugs.py 定罪）：
- BUG-1 原推命名事件（event: feed）而前端只挂 onmessage——按 SSE 规范命名事件
  不进 onmessage，通道=「连接活着、数据全丢」。修复：全部改默认事件（无 event 行），
  onmessage 直接可收；gone/bye 语义前端已有 j.ok 判断天然兼容，前端零改动。
- BUG-3 原对整个 feed 快照做 hash，而快照必带 now（实时钟）与 server_ts（单调钟，
  每轮必变）——hash 每轮必变，防洪永远失效，SSE 退化成 1.2s 全量帧广播。
  修复：hash 前剥离 now/server_ts 两个时钟字段，真实内容变化才推帧。
"""
import json
import time

# ---- 可调参数（环境变量覆盖不引入，保持插件零配置可用） ----
POLL_INTERVAL = 1.2      # 后端内部轮询 feed 的节奏（秒）。SSE 下行=有变化才推，
                         # 前端感知延迟 ≈ POLL_INTERVAL（1.2s 内），远优于原 2.5s+网络往返
PING_EVERY = 15          # 每多少个空轮次发一次 ping 注释行（约 18s 一条）
MAX_IDLE_POLLS = 1000    # 空闲收流上限：1000 × 1.2s ≈ 20 分钟（对齐 loop_s 口径）

# feed 快照里「每轮必变」的时钟字段：hash 前剥离（剥离后内容不变=hash 不变=不推帧）
_VOLATILE_KEYS = ('now', 'server_ts')


def _stable_hash(payload):
    """稳定序列化摘要：剥离时钟字段 + dict 键排序后 hash，内容不变则摘要不变。"""
    try:
        slim = {k: v for k, v in payload.items() if k not in _VOLATILE_KEYS}
        s = json.dumps(slim, ensure_ascii=False, sort_keys=True, default=str)
    except Exception:
        s = str(payload)
    return str(hash(s))


def build_frames(payload, last_hash):
    """把一次 feed 快照转成（可能为空的）SSE 帧列表。

    返回 (frames, new_hash)，帧元组 (event_name, data)：
    - event_name=None 表示默认事件（不写 event: 行）→ 前端 onmessage 可收
      【v44.1 修复 BUG-1：不再用命名事件——前端 onmessage 收不到命名事件帧】
    - payload.ok=False（组不存在/flag 关）→ frames=[gone 默认事件帧]，
      data 内嵌 ok:false，前端既有 onmessage 的 !j.ok 分支自动关闭订阅降级轮询
    - 内容 hash（剥离时钟字段后）== last_hash → frames=[]（不推帧，省带宽）
    - 否则 frames=[一条默认事件帧]，data=feed 全量快照 JSON（feed 自带 -30 截断），
      前端 fsRender 整体渲染，语义与轮询完全一致
    """
    if not payload or not payload.get('ok'):
        return [(None, json.dumps({'ok': False, 'type': 'gone'},
                                  ensure_ascii=False))], last_hash
    h = _stable_hash(payload)
    if h == last_hash:
        return [], last_hash
    # 推全量快照（feed 本身已带 -30 截断），前端直接整体渲染，语义与轮询完全一致
    return [(None, json.dumps(payload, ensure_ascii=False))], h


def run_stream(handler, feed_fn, team_id, since_ts=0.0):
    """SSE 主循环。feed_fn(team_id, since_ts)->dict 由调用方注入（main.py 闭包传 cc.feed，
    含热重载版本探测逻辑——保持与既有 feed 路由同款自愈行为）。

    本函数负责头之后的帧写入。
    """
    handler.send_response(200)
    handler.send_header('Content-Type', 'text/event-stream; charset=utf-8')
    handler.send_header('Cache-Control', 'no-cache')
    handler.send_header('Connection', 'keep-alive')
    try:
        handler.end_headers()
    except Exception:
        return  # 头都发不出去=连接已死

    def _write(event, data):
        # 【v44.1】event=None → 不写 event: 行 = SSE 默认事件，前端 onmessage 可收；
        # event=':ping' 这类以 : 开头视为注释行（规范注释帧，任何客户端自动忽略）
        if event:
            if event.startswith(':'):
                handler.wfile.write(('%s\n\n' % event).encode('utf-8'))
            else:
                handler.wfile.write(('event: %s\ndata: %s\n\n' % (event, data)).encode('utf-8'))
        else:
            handler.wfile.write(('data: %s\n\n' % data).encode('utf-8'))
        handler.wfile.flush()

    last_hash = ''
    idle = 0
    since = float(since_ts or 0.0)
    try:
        # 首帧：立即推一次当前快照（前端秒出全量，不等下一个变化）
        frames, last_hash = build_frames(_safe_feed(feed_fn, team_id, since), last_hash)
        if frames:
            try:
                _first0 = json.loads(frames[0][1])
            except Exception:
                _first0 = {}
            _write(*frames[0])
            if _first0.get('ok') is False:
                return  # 组不存在/flag 关：发完 gone 帧即收，客户端自动降级轮询
        while True:
            time.sleep(POLL_INTERVAL)
            payload = _safe_feed(feed_fn, team_id, since)
            frames, last_hash = build_frames(payload, last_hash)
            # gone/bye 判定：解析首帧 data，ok:false 即收流通知（鲁棒，不靠字符串匹配）
            if frames:
                try:
                    _first = json.loads(frames[0][1])
                except Exception:
                    _first = {}
                if _first.get('ok') is False:
                    _write(*frames[0])
                    break
            if frames:
                idle = 0
                # 水位前推：feed 返回 server_ts，下轮 since 用它做增量（says 按 ts 过滤）
                try:
                    since = float(payload.get('server_ts') or since)
                except (TypeError, ValueError):
                    pass
                for ev, d in frames:
                    _write(ev, d)
            else:
                idle += 1
                if idle % PING_EVERY == 0:
                    _write(':ping', '')   # SSE 注释行保活（不触发前端任何回调）
                if idle > MAX_IDLE_POLLS:
                    # 收流通知：默认事件 data ok:false——前端既有 !j.ok 分支自动关连接
                    _write(None, json.dumps({'ok': False, 'type': 'bye',
                                             'idle_timeout': True},
                                            ensure_ascii=False))
                    break
    except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError, OSError):
        pass  # 客户端断开=正常退出（QuietHTTPServer 已静默同类异常）
    except Exception:
        pass  # SSE 收流通道绝不反向炸服务器：任何异常都只是结束本连接
    finally:
        try:
            handler.close_connection = True
        except Exception:
            pass


def _safe_feed(feed_fn, team_id, since):
    """feed 异常降级为 ok=False（对齐 main.py _feed_http 的兜底哲学）。"""
    try:
        return feed_fn(team_id, since) or {'ok': False}
    except Exception as e:
        return {'ok': False, 'error': 'feed 异常: %s' % e}
