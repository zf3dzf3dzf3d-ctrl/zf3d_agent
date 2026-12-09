# -*- coding: utf-8 -*-
"""Mixin: 热更新（自动拆分自 handler_routes.py，方法体未改动）"""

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


from util_log import get_logger

log = get_logger('hotreload')
# 【审计#88·delta 2026-12-04】manual_reload 进程级节流：该端点回环免 token，
# 脚本循环反复触发会不停热替换模块、放大 MRO 漂移窗口。全局最小间隔 3s、
# 同模块最小间隔 10s；超频 429 语义拒绝（SSE 订阅不受影响）。
import threading as _mr_th
import time as _mr_time
_MR_LOCK = _mr_th.Lock()
_MR_LAST_ANY = [0.0]
_MR_LAST_MOD = {}

class MixinHotreload(MixinBase):
    def _handle_hot_reload_sse(self):
        """GET /api/hot-reload/sse - stream hot reload events."""
        from hot_reload import get_hot_reloader
        hr = get_hot_reloader()
        if not hr:
            self._send_error('hot reload engine not started', 503)
            return

        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Cache-Control', 'no-cache')
        self.send_header('Connection', 'keep-alive')
        # [20261106 安全收敛] 移除 Access-Control-Allow-Origin: *：本端点与前端同源，无需 CORS 放行
        self.send_header('X-Accel-Buffering', 'no')
        self.end_headers()
        # 【关键】给该 SSE 连接设写超时：手机峰控切后台等导致对端停读时，
        # 写阻塞最多 15 秒即抛超时判死，绝不无限占用线程/拖垮广播。
        try:
            self.connection.settimeout(15.0)
        except Exception as e:  # 吞异常治理 2026-12-02 bravo
            _dbg("server/routes/mixin_hotreload.py:L30", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】

        # 注册一个 SSE 客户端
        hr.add_sse_client(self.wfile)

        # 心跳间隔可配（默认 10s，避开常见反代的 30s 空闲切断 + 浏览器代理 60s 切断）
        try:
            from config import SSE_HEARTBEAT_SEC
            _hb = max(2.0, min(float(SSE_HEARTBEAT_SEC), 25.0))
        except Exception:
            _hb = 10.0

        import time as _time
        import socket as _sock
        import select as _sel
        _sock_errs = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError, ValueError)
        try:
            while True:
                # 用短轮询 + select 同时承担「心跳发送」「检测客户端断开」
                # 不再用 _time.sleep(15) 那种「写失败才知道断了」的被动策略
                try:
                    _r, _, _ = _sel.select([self.connection], [], [], _hb)
                except _sock_errs:
                    break
                except Exception:
                    # select 澶辫触鏃堕€€化为 sleep 兜底
                    _time.sleep(_hb)
                    _r = []

                # 娌℃湁鍙事件 = 到了心跳时间
                if _r:
                    # 客户端发来数据：SSE 是单向推送，正常不该有入站数据。
                    # 旧逻辑只 MSG_PEEK 不消费 -> select 恒可读 -> 忙等死循环烧 CPU。
                    # 现在直接判定连接异常，断开重连。
                    try:
                        _data = self.connection.recv(1, _sock.MSG_PEEK)
                        if not _data:
                            break
                    except _sock_errs:
                        break
                    except Exception as e:  # 吞异常治理 2026-12-02 bravo
                        _dbg("server/routes/mixin_hotreload.py:L71", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
                    # 有真实入站数据 = 异常连接，主动断开（浏览器会自动重连干净的 SSE）
                    break

                if not _r:
                    try:
                        self.wfile.write(b': heartbeat\n\n')
                        self.wfile.flush()
                    except _sock_errs:
                        break
                    except Exception as e:
                        log.error(f'[SSE] 心跳写入异常: {e}')
                        traceback.print_exc()
                        # 鍗曟失败涓嶉€€出，保持连接（避鍏?reload 时偶发抖鍔ㄨ鎵€有窗鍙ｇ线）
                        continue
        except _sock_errs as e:  # 吞异常治理 2026-12-02 bravo
            _dbg("server/routes/mixin_hotreload.py:L87", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
        except Exception as e:
            log.info(f'[SSE] 涓诲惊鐜紓甯? {e}')
            traceback.print_exc()
        finally:
            try:
                hr.remove_sse_client(self.wfile)
            except Exception as e:  # 吞异常治理 2026-12-02 bravo
                _dbg("server/routes/mixin_hotreload.py:L95", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
            # 优雅关闭：先关闭写方向并排空缓冲，避免 RST 导致浏览器报 ERR_CONNECTION_RESET
            try:
                self.connection.shutdown(socket.SHUT_WR)
            except Exception as e:  # 吞异常治理 2026-12-02 bravo
                _dbg("server/routes/mixin_hotreload.py:L100", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
            try:
                self.connection.settimeout(0.5)
                while self.connection.recv(1024):
                    pass
            except Exception as e:  # 吞异常治理 2026-12-02 bravo
                _dbg("server/routes/mixin_hotreload.py:L106", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】


    def _handle_hot_reload_status(self):
        """Return hot-reload engine status."""
        from hot_reload import get_hot_reloader
        hr = get_hot_reloader()
        if not hr:
            self._send_json({'ok': False, 'error': 'hot reload engine not started'})
            return
        self._send_json({'ok': True, 'status': hr.get_status()})


    def _handle_hot_reload_manual(self):
        """Manually reload a hot-reload module."""
        from hot_reload import get_hot_reloader
        hr = get_hot_reloader()
        if not hr:
            self._send_json({'ok': False, 'error': 'hot reload engine not started'})
            return
        try:
            body = self._read_body()
            module_name = body.get('module', None)
            # 【审计#88·delta 2026-12-04】节流判定（锁内只做查改，发送在锁外）
            _now = _mr_time.time()
            with _MR_LOCK:
                _gap_any = _now - _MR_LAST_ANY[0]
                _gap_mod = _now - _MR_LAST_MOD.get(str(module_name), 0.0)
                _allow = (_gap_any >= 3.0) and (_gap_mod >= 10.0)
                if _allow:
                    _MR_LAST_ANY[0] = _now
                    _MR_LAST_MOD[str(module_name)] = _now
            if not _allow:
                self._send_json({'ok': False,
                                 'error': 'rate-limited: manual reload 节流（全局≥3s/同模块≥10s），防回环重放放大 MRO 漂移窗口【审计#88】'})
                return
            result = hr.manual_reload(module_name)
            self._send_json(result)
        except Exception as e:
            self._send_json({'ok': False, 'error': str(e)})

    # ============================================================
    # 通用存根（工具系统已剥离，仅保留 200 占位以兼容旧前端）
    # ============================================================

