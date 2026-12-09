#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
独立存活探针服务 - health_liveness
【治本·防误关后台】背景：/api/health 原本由主服务 DBHandler 处理，与所有业务请求
（SSE 长连接、上游代理流、数据库读写）共享同一进程的工作线程池与 accept 队列。
当 DB 单写锁长时间被占、或并发把工作线程/backlog 打满时，连这个"纯静态"接口都会
连接超时，导致 network_guard 心跳探针误判"后台全卡死"→ 自动重启 → 表现为
用户口中的"后台被人关了"（实际是自己把还活着的后台误杀重启）。

本模块在【独立线程 + 独立端口】上只回答存活探测，绝不触碰任何业务锁/数据库/全局状态。
只要进程还活着，它就一定应答。心跳探针据此把两类情况分开：
  - 存活端口通   → 进程活着（哪怕业务暂时繁忙/DB 锁）→ 不判死，绝不重启；
  - 存活端口也不通 → 进程真死/僵死 → 才计入失败并在达阈值时重启。

端口约定：liveness_port = api_port + 6 起的第一个空闲端口（8636..8630 段内自动挑选）。
【2026-11-29 端口撞车修复】旧约定 api_port+5 与 port.json 的 plaza_ws_port（=api_port+5=8635，
i聊天广场 WS）撞车：广场先占 → 本探针每次 bind 10048 失败 → 心跳回退"只探业务主端口"判定 →
上游模型 TTFT 高峰（实测 30s~56s）业务端口无响应 → 连续 6 次（3 分钟）误判"后台全卡死"→
自动重启 server.py —— 即"6.2 特别慢 / Failed to fetch / 后台自己重启"的放大器。
反过来若探针先占 8635，广场 WS 起不来 → i聊天广场面板消失。两个子系统抢同一端口，
输赢看启动竞态，两边都是事故。现探针改用 api+6..api+10 候选段（8636-8630），彻底让位。
"""
import os
import json
import time
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from util_log import get_logger

log = get_logger('health_liveness')
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _api_port():
    """读 private/port.json 的 api_port（兼容 port），失败回落 8558。"""
    try:
        with open(os.path.join(BASE_DIR, 'private', 'port.json'), 'r', encoding='utf-8-sig') as f:
            cfg = json.load(f)
        return int(cfg.get('api_port') or cfg.get('port') or 8558)
    except Exception:
        return 8558


LIVENESS_PORT = _api_port() + 5  # 旧默认（注释保留兼容）；真端口由 start() 在候选段内挑选

_server = None
_running = False  # 仅当本模块确实成功 bind + 起线程后置 True
_start_lock = threading.Lock()  # 【fix2#134 2026-12-04】并发 start 的 TOCTOU 消除锁


class _LivenessHandler(BaseHTTPRequestHandler):
    # 不写访问日志，避免高频探测刷屏
    def log_message(self, *args, **kwargs):
        pass

    def do_GET(self):
        # 任何路径都回 200 + 存活 JSON（探针只关心"进程在不在"，不关心路由）
        try:
            body = json.dumps({
                'ok': True,
                'liveness': True,
                'pid': os.getpid(),
                'ts': time.time(),
            }).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Connection', 'close')
            self.end_headers()
            self.wfile.write(body)
        except Exception:
            pass

    # 探针只用 GET，其余方法一律 404（不阻塞）
    def do_POST(self):
        try:
            self.send_error(404)
        except Exception:
            pass


def start():
    """启动独立存活探针线程。非阻塞，bind 失败时静默（探针会据此回退到旧的主端口判定）。
    【2026-11-29 端口撞车修复】不再只试 api_port+5 一个端口：在 api+6..api+10 候选段内
    逐个试 bind，避开 plaza_ws_port(=api+5)。全段失败才放弃（回退旧判定并告警）。"""
    global _server, _running, LIVENESS_PORT
    # 【fix2#134 2026-12-04】check-and-set 原子化：原 if _running: return 是无锁
    # check-then-act，两线程同过检查会双绑/双线程。CAS 后并发第二个 start 直接返回。
    with _start_lock:
        if _running:
            return
        _running = True
    api = _api_port()
    candidates = [api + 6 + i for i in range(5)] + [api + 5]  # 优先新段，最后兜底旧口
    last_err = None
    for port in candidates:
        try:
            # 【fix2#134b 2026-12-04】去掉 probe.bind→close→真bind 两步法（窗口内另一
            # 进程可抢绑）：直接用真实 Server 逐候选尝试绑定，成功即用——绑定时原子
            _server = ThreadingHTTPServer(('127.0.0.1', port), _LivenessHandler)
            _server.daemon_threads = True
            _server.request_queue_size = 32
            LIVENESS_PORT = port
            break
        except Exception as e:
            last_err = e
            _server = None
            continue
    if _server is None:
        _running = False
        log.error('[Liveness] 存活探针启动失败（候选端口 %s 全部占用，不影响启动，心跳将回退到主端口判定）: %s'
                  % (candidates, last_err))
        return
    try:
        t = threading.Thread(target=_server.serve_forever,
                             name='liveness-probe-server', daemon=True)
        t.start()
        _running = True
        log.info('[Liveness] 独立存活探针已启动：127.0.0.1:%d（与业务线程池隔离，专判进程存活；候选段 %s）'
                 % (LIVENESS_PORT, candidates))
    except Exception as e:
        _running = False
        log.error('[Liveness] 存活探针启动失败（不影响启动，心跳将回退到主端口判定）: %s' % e)


def is_running():
    return _running


def liveness_port():
    return LIVENESS_PORT
