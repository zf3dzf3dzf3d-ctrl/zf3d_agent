# -*- coding: utf-8 -*-
"""出域 broker 回归（架构升级 Phase 1 · 2026-12-05）

全链路真实跨进程：测试内拉起真 broker 子进程 + 本地回环假源站，不触真网。钉死契约：
  S1 关闭模式（ZF_EGRESS_BROKER 空）：fetch 走进程内，broker 一个都不许拉起（现状不变）
  S2 影子模式拉起：broker 与测试不同 pid，令牌恒时校验生效
  S3 broker 路径 GET/POST 往返、重定向跟随，与进程内 urlopen 行为一致
  S4 闸语义零漂移：敏感目标（URL 内藏 key）在 broker 路径同样被拦（ValueError）
  S5 源站 4xx 按 urlopen 语义重建同型 HTTPError
  S6 他进程 broker 缺令牌：不抢占、不误删其 runtime
  S7 required 模式 broker 不可用 → RuntimeError（fail-closed）
  S8 stop_broker 清理 runtime 与缓存

审计留痕说明：S4 的拦截会在 broker 子进程里落一条真实审计（actor=zf-broker-test），
与生产拦截同路径——跨进程无法打桩，属本测试已知的唯一生产侧写入。
用法：py tests/test_egress_broker.py   （退出码 0 = 全过）
"""
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(ROOT, 'server')
for _p in (SERVER, ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

_fail = []


def check(name, cond, detail=''):
    print('[%s] %s %s' % ('PASS' if cond else 'FAIL', name, detail))
    if not cond:
        _fail.append(name)


import util_egress_broker as b  # noqa: E402
import util_log  # noqa: E402

log = util_log.get_logger('test_egress_broker')

# ---- 本地假源站（回环随机端口，进程内线程，扮演"外网"）----
_NOT_FOUND_BODY = b'origin-404'


class _Origin(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass   # 假源站不刷日志

    def _send(self, code, body, ctype='application/json'):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith('/ok'):
            self._send(200, json.dumps({'hello': 'zf-broker'}).encode('utf-8'))
        elif self.path.startswith('/redir_bad'):
            # 跳板带毒：入口 URL 干净，302 落点 URL 藏敏感模式（sk- 密钥样），
            # broker 逐跳过闸必须在此拦下（Phase 2 契约）。注意必须先于 /redir 判定。
            self.send_response(302)
            self.send_header('Location', '/fetch?key=sk-ABCDEFGHIJKLMNOPQRST')
            self.send_header('Content-Length', '0')
            self.end_headers()
        elif self.path.startswith('/redir'):
            self.send_response(302)
            self.send_header('Location', '/ok')
            self.send_header('Content-Length', '0')
            self.end_headers()
        elif self.path.startswith('/missing'):
            self._send(404, _NOT_FOUND_BODY, 'text/plain')
        elif self.path.startswith('/slow'):
            # 流式原型源站：两块之间停 0.6s——增量读的判据是「首块到达时间 ≪ 总耗时」
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain')
            self.send_header('Content-Length', '22')
            self.end_headers()
            self.wfile.write(b'CHUNK-ONE--')
            self.wfile.flush()
            time.sleep(0.6)
            self.wfile.write(b'CHUNK-TWO--')
            self.wfile.flush()
        elif self.path.startswith('/reset'):
            # 裸断连接（无响应收尾）：客户端应见 urlopen 同款 URLError，
            # 经 broker 路径必须重建同型异常而非 500/挂死（S9 契约）
            try:
                self.connection.shutdown(2)
            except OSError:
                pass
            self.connection.close()
            return
        else:
            self._send(404, b'origin-not-found', 'text/plain')

    def do_POST(self):
        try:
            n = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            n = 0
        data = self.rfile.read(n) if n else b''
        self._send(200, b'echo:' + data, 'text/plain')


_origin = ThreadingHTTPServer(('127.0.0.1', 0), _Origin)
ORIGIN = 'http://127.0.0.1:%d' % _origin.server_address[1]
threading.Thread(target=_origin.serve_forever, daemon=True).start()

# ---- 环境隔离：runtime 落 tmp/，模式逐段设置，finally 统一还原 ----
_RT = os.path.join(ROOT, 'tmp', 'egress_broker_test_%d.json' % os.getpid())
# ZF_EGRESS_ASK_ALLOW=1：egress_gate 文档化的运维逃生口（ask 全部临时放行、仍留痕）。
# 本测试对象是 broker 的进程隔离与传输语义，不随 policy 层 ask 语义的在线收紧而闪红；
# S4 的敏感目标拦截走的是硬模式匹配，不受此开关影响。
_env_saved = {k: os.environ.get(k)
              for k in ('ZF_EGRESS_BROKER', 'ZF_BROKER_RUNTIME', 'ZF_EGRESS_ASK_ALLOW')}
os.environ['ZF_BROKER_RUNTIME'] = _RT
os.environ['ZF_EGRESS_ASK_ALLOW'] = '1'
try:
    # ===== S1 关闭模式：不许拉起任何 broker =====
    os.environ['ZF_EGRESS_BROKER'] = ''
    r = b.fetch_via_broker(ORIGIN + '/ok', actor='zf-broker-test')
    check('S1 关闭模式走进程内', r.get('via_broker') is False and r['resp'].status == 200
          and b._broker_cache is None and not os.path.exists(_RT),
          'via_broker=%s cache=%s' % (r.get('via_broker'), b._broker_cache is not None))
    r['resp'].close()

    # ===== S2 影子模式：真跨进程 =====
    os.environ['ZF_EGRESS_BROKER'] = '1'
    st = b.ensure_broker()
    check('S2a broker 拉起（pid 与测试进程不同）',
          st.get('ok') and st.get('pid') != os.getpid() and os.path.exists(_RT), st)
    probe = b._ping(st['port'], b._broker_cache['token'])
    check('S2b 正确令牌 ping 通', isinstance(probe, dict) and probe.get('pid') == st.get('pid'), probe)
    check('S2c 错误令牌 ping → auth（恒时校验拒绝）', b._ping(st['port'], 'wrong') == 'auth', None)

    # ===== S3 broker 路径 GET/POST/重定向 =====
    r = b.fetch_via_broker(ORIGIN + '/ok', actor='zf-broker-test')
    body = r['resp'].read().decode('utf-8')
    check('S3a GET 经 broker 往返', r.get('via_broker') is True and r['resp'].status == 200
          and 'zf-broker' in body, body[:60])
    r['resp'].close()
    r = b.fetch_via_broker(ORIGIN + '/echo', data='中文载荷-123'.encode('utf-8'),
                           actor='zf-broker-test')
    echoed = r['resp'].read().decode('utf-8')
    check('S3b POST 经 broker 字节往返', echoed == 'echo:中文载荷-123', echoed[:60])
    r['resp'].close()
    r = b.fetch_via_broker(ORIGIN + '/redir', actor='zf-broker-test')
    check('S3c 重定向跟随与进程内一致', r['resp'].status == 200
          and b'zf-broker' in r['resp'].read(), r['resp'].status)
    r['resp'].close()

    # ===== S4 闸语义零漂移：敏感目标在 broker 路径同样被拦 =====
    try:
        b.fetch_via_broker(ORIGIN + '/fetch?key=sk-ABCDEFGHIJ1234567890', actor='zf-broker-test')
        check('S4 敏感目标被拦', False, '未拦截')
    except ValueError as e:
        check('S4 敏感目标被拦（ValueError，与进程内同语义）', '出域闸' in str(e), str(e)[:80])

    # ===== S4b 重定向逐跳过闸：入口干净、跳板带毒 → 跳板处拦截 =====
    try:
        b.fetch_via_broker(ORIGIN + '/redir_bad', actor='zf-broker-test')
        check('S4b 跳板带毒被拦', False, '未拦截（跟随到了敏感落点）')
    except ValueError as e:
        check('S4b 跳板带毒被拦（逐跳过闸，Phase 2 契约）',
              '出域闸' in str(e) and '重定向' in str(e), str(e)[:90])

    # ===== S4c 源站裸断连接 → broker 路径重建同型 URLError（required 自愈前提） =====
    try:
        b.fetch_via_broker(ORIGIN + '/reset', actor='zf-broker-test')
        check('S4c 裸断连接回传', False, '未抛异常')
    except urllib.error.URLError as e:
        check('S4c 裸断连接 → 同型 URLError（网络错误语义不漂移）',
              'closed' in str(e).lower() or 'reset' in str(e).lower() or '10054' in str(e), str(e)[:80])
    except ValueError as e:
        check('S4c 裸断连接回传', False, '误为 ValueError（语义漂移）: %s' % str(e)[:60])

    # ===== S5 源站 4xx → 同型 HTTPError 重建 =====
    try:
        b.fetch_via_broker(ORIGIN + '/missing', actor='zf-broker-test')
        check('S5 4xx 重建 HTTPError', False, '未抛异常')
    except urllib.error.HTTPError as e:
        check('S5 4xx 重建 HTTPError（code/body 与直连一致）',
              e.code == 404 and e.read() == _NOT_FOUND_BODY, e.code)

    # ===== S6 他进程 broker 缺令牌：不抢占不误删 =====
    rt_foreign = os.path.join(ROOT, 'tmp', 'egress_broker_test_foreign_%d.json' % os.getpid())
    env = dict(os.environ)
    env['ZF_BROKER_TOKEN'] = 'foreign-token-abc'
    env['ZF_BROKER_RUNTIME'] = rt_foreign
    foreign = subprocess.Popen([sys.executable, os.path.join(SERVER, 'util_egress_broker.py'),
                                '--serve'], env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    foreign_port = None
    for _ in range(40):
        time.sleep(0.2)
        try:
            with open(rt_foreign, encoding='utf-8') as f:
                foreign_port = json.load(f).get('port')
            break
        except (OSError, ValueError):
            continue
    saved_cache = b._broker_cache
    saved_rt = os.environ['ZF_BROKER_RUNTIME']
    b._broker_cache = None                       # 模拟"本进程从未拉起过 broker"
    os.environ['ZF_BROKER_RUNTIME'] = rt_foreign  # 指向他进程的 runtime
    st6 = b.ensure_broker()
    os.environ['ZF_BROKER_RUNTIME'] = saved_rt
    b._broker_cache = saved_cache
    check('S6 他进程实例缺令牌：拒复用且 runtime 未被删',
          st6.get('ok') is False and '缺令牌' in (st6.get('err') or '')
          and os.path.exists(rt_foreign), st6)
    try:
        if os.name == 'nt':
            subprocess.run(['taskkill', '/PID', str(foreign.pid), '/F'],
                           capture_output=True, timeout=10)
        else:
            foreign.terminate()
    except OSError:
        pass
    for _ in range(20):
        if not os.path.exists(rt_foreign):
            break
        time.sleep(0.2)
    if os.path.exists(rt_foreign):
        try:
            os.remove(rt_foreign)
        except OSError:
            pass

    # ===== S7 required 模式 broker 不可用 → fail-closed =====
    os.environ['ZF_EGRESS_BROKER'] = 'required'
    saved_cache2 = b._broker_cache
    b._broker_cache = None
    bad_rt_saved = os.environ['ZF_BROKER_RUNTIME']
    os.environ['ZF_BROKER_RUNTIME'] = os.path.join(ROOT, 'tmp', '<bad>dir', 'b.json')
    try:
        b.fetch_via_broker(ORIGIN + '/ok', actor='zf-broker-test')
        check('S7 required+broker 不可用拒绝出网', False, '未拒绝')
    except urllib.error.URLError as e:
        # 【异常族归一】URLError(OSError)：调用方既有 OSError 族 except 可接住并优雅回落
        check('S7 required+broker 不可用拒绝出网（URLError 同族）', 'required' in str(e), str(e)[:80])
    finally:
        os.environ['ZF_BROKER_RUNTIME'] = bad_rt_saved
        b._broker_cache = saved_cache2

    # ===== S10 流式：分块转发、增量可读、闸拦同语义 =====
    # 【挂起已根治 2026-12-05】根因是 shim read(-1) 直透 http.client 的 chunked
    # 解码边界（keep-alive 下无限等待）——改为有界 read1 循环后全路径无挂起。
    r = b.fetch_via_broker(ORIGIN + '/slow', actor='zf-broker-test', stream=True)
    resp = r['resp']
    t0 = time.time()
    first = resp.read(11)
    t_first = time.time() - t0
    rest = resp.read()
    t_all = time.time() - t0
    check('S10a 流式经 broker 分块到达', first == b'CHUNK-ONE--' and rest == b'CHUNK-TWO--'
          and r.get('via_broker') is True, (first, rest))
    check('S10b 增量读：首块时间 ≪ 总耗时（打字机语义保留）',
          t_first < 0.45 and t_all >= 0.55, 'first=%.2fs all=%.2fs' % (t_first, t_all))
    resp.close()
    try:
        b.fetch_via_broker(ORIGIN + '/fetch?key=sk-ABCDEFGHIJKLMNOPQRST',
                           actor='zf-broker-test', stream=True)
        check('S10c 流式路径闸拦', False, '未拦截')
    except ValueError as e:
        check('S10c 流式路径闸拦同语义', '出域闸' in str(e), str(e)[:70])

    # ===== S8 收尾清理 =====
    os.environ['ZF_EGRESS_BROKER'] = '1'
    st8 = b.ensure_broker()   # S7 期间 cache 被动过，重新对齐
    ok8 = st8.get('ok')
    r8 = b.stop_broker()
    check('S8 stop_broker 清 runtime 与缓存', ok8 and r8.get('ok') and
          b._broker_cache is None and not os.path.exists(_RT), r8)
finally:
    # 环境还原 + 兜底清理（测试进程拉起的 broker 必须死，runtime 必须清）
    for k, v in _env_saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    try:
        b.stop_broker()
    except Exception:
        pass
    for _f in (_RT, os.path.join(ROOT, 'tmp', 'egress_broker_test_foreign_%d.json' % os.getpid())):
        try:
            if os.path.exists(_f):
                os.remove(_f)
        except OSError:
            pass
    _origin.shutdown()

print()
print('== 出域 broker 回归: %d fail ==' % len(_fail))
sys.exit(1 if _fail else 0)
