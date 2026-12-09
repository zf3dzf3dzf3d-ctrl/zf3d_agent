#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
HTTP 请求处理基类
"""

import json
import os
import re
import traceback
from http.server import BaseHTTPRequestHandler

from config import PUBLIC_DIR, BASE_DIR

class HandlerBase(BaseHTTPRequestHandler):
    """HTTP 请求处理器"""

    # HTTP/1.1 支持 keep-alive 和长连接（SSE 流式必须）
    protocol_version = "HTTP/1.1"

    # 【防连接僵尸 2026-09-22】keep-alive 空闲超时：浏览器对同一主机最多 6 条并发连接，
    # 若某连接的服务端线程卡死后不释放，浏览器复用该"僵尸连接"发请求会永远无响应，
    # 表现为整页「网络卡住」而 curl 直连正常。此处对"请求之间"的空闲 socket 设 120s
    # 超时，超时后连接自动关闭、线程回收，浏览器下次自动重开新连接。
    # 注意：不影响处理中的长请求（超时只作用于两个请求之间的 rfile 等待），
    # SSE 心跳间隔 2~25s，远小于 120s，不受影响。
    timeout = 120

    # 【网络卡顿修复】禁用 Nagle 算法：默认 Nagle 会把 SSE 逐块小包攒批延迟
    # 40~200ms 才发出，与大模型流式输出叠加表现为「与大模型通信被卡住」。
    # 关闭后每个 flush 立即发包，流式输出实时到达前端。
    disable_nagle_algorithm = True

    # 缓冲调小：wfile 每次写尽快落到 socket，配合每写必 flush 保证低延迟
    wbufsize = 0  # 无缓冲直写（BaseHTTPRequestHandler 默认 0，显式声明防被子类覆盖）

    # 【CSP 响应头化 2026-12-03 bravo 值守轮2】纵深防御（delta 审计台账残留项）：
    # index.html L24 的 CSP meta 在 innerHTML 注入场景不生效，响应头是唯一可靠层。
    # 策略与 meta 逐字一致（交集=自身，零回归）；响应已带 CSP 头（如 webproxy 沙箱页
    # mixin_webproxy 的 CSP:sandbox）则跳过不覆盖；异常兜底退化为无头，不影响响应本体。
    # 【fix2#87 评估 2026-12-04】unsafe-inline=内联引导块依赖（去内联挂治理案 nonce 化路线，
    # md-render #92 已禁写 on*）；connect-src http:/https:=用户自配模型端点+本地多端口 LLM
    # （Ollama :11434 等，'self' 仅本页端口）硬依赖，不可白名单化。改策略须 meta/头两处同步。
    _CSP_VALUE = ("default-src 'self'; script-src 'self' 'unsafe-inline'; "
                  "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https:; "
                  "media-src 'self' data: blob: https:; connect-src 'self' ws: wss: http://127.0.0.1:* http://localhost:* https:; "
                  "frame-src 'self' https:; font-src 'self' data:; worker-src 'self' blob:; "
                  "child-src 'self' blob:; object-src 'none'; base-uri 'self'; form-action 'self'")

    def end_headers(self):
        """覆写统一出口：所有响应（static/_send_json/proxy/webproxy）均经此处。
        锁审计：无锁参与，BaseHTTPRequestHandler 单请求单线程，无并发重入风险。"""
        try:
            buf = getattr(self, '_headers_buffer', None)
            if buf:
                already = any(isinstance(h, bytes) and b'content-security-policy' in h.lower()
                              for h in buf)
                if not already:
                    self.send_header('Content-Security-Policy', self._CSP_VALUE)
        except Exception:
            pass  # 兜底：头部注入失败不影响响应本体（退化为现状=仅 meta）
        super().end_headers()
        # 【验证#84 2026-12-04】headers_sent 标记补赋值点：end_headers 是所有响应的
        # 统一出口（static/_send_json/proxy/webproxy 均经此处），经此处即视为响应头已发出。
        # handle_one_request 兜底据此防流式/SSE 二次 send_response 协议污染（原标记永 False=死代码）。
        try:
            self._headers_sent = True
        except Exception:
            pass

    def send_error(self, code, message=None, explain=None):
        """【兜底 2026-10-11】把标准库的 HTML 错误页（手机峰控看到的就是这种乱码 500 页）
        统一替换为项目 JSON 错误格式，前端/APP 才能展示可读信息。"""
        try:
            self._send_json({'ok': False, 'error': str(message or explain or ('HTTP %d' % code))}, code)
        except Exception:
            try:
                super().send_error(code, message, explain)
            except Exception:
                pass

    def handle_one_request(self):
        """【兜底 2026-10-11】捕获 handler 内部漏出的异常（如 _db_lock 超时），
        返回 JSON 500 而不是让标准库甩出乱码 HTML 错误页。"""
        try:
            super().handle_one_request()
        except Exception as _e:
            # 防止本兜底自身递归：只兜一次
            try:
                self.close_connection = True
                # 【审计#84·delta 2026-12-04】headers_sent 防二次响应污染：
                # 流式/SSE 场景响应头和分块可能已发出，此时再 send_response 会
                # 把新状态行拼进流里（协议污染）；Content-Length 模式下重复发送
                # 则让声明长度与实际不符。已发过头就只断连+记日志，不再写 socket。
                if getattr(self, '_headers_sent', False):
                    self.close_connection = True
                    traceback.print_exc()
                    return
                # 安全：对外不回异常原文（可能含内部路径/细节），只回类型描述；详情见日志
                self._send_json({'ok': False, 'error': '服务器内部错误: %s' % type(_e).__name__}, 500)
            except Exception:
                pass
            traceback.print_exc()
            try:
                import io as _io, time as _t
                _log_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', '_err_trace.log')
                with _io.open(_log_path, 'a', encoding='utf-8') as _f:
                    _f.write('\n=== %s ===\n' % _t.strftime('%Y-%m-%d %H:%M:%S'))
                    traceback.print_exc(file=_f)
            except Exception:
                pass

    def log_message(self, format, *args):
        """简化日志"""
        pass

    def handle_error(self, request, client_address):
        """静默客户端中断连接等噪音，仅打印真正的异常"""
        import sys
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionAbortedError, ConnectionResetError, BrokenPipeError, TimeoutError)):
            return
        traceback.print_exc()

    # ===== 安全：跨站请求防护 =====
    # 服务只绑定 127.0.0.1，但恶意网页仍可通过浏览器发起跨站请求（CSRF）。
    # 浏览器对跨域 POST 必带 Origin 头，校验其必须是本机来源即可拦截。
    def _check_origin(self):
        origin = (self.headers.get('Origin') or '').strip()
        if not origin:
            return True  # 同源 fetch/工具调用通常无 Origin（非浏览器客户端）
        host = (self.headers.get('Host') or '').strip()
        if host and origin.rstrip('/') == f'http://{host}':
            return True
        # 【安全修复 2026-11-07】前缀匹配可被 http://127.0.0.1.evil.com 绕过，
        # 改用 security.py 同款严格主机白名单正则。
        # 【审计#16 2026-12-04】再加端口一致性：Origin 端口必须与 Host 端口相同，
        # 本机其他端口的页面不再视为可信源（跨端口 CSRF 收口）。
        import re as _re
        _m = _re.match(r'^https?://([^/:]+)(?::(\d+))?/?$', origin, _re.I)
        if _m and _m.group(1).lower() in ('localhost', '127.0.0.1', '[::1]', '::1'):
            _oport = _m.group(2) or ''
            _hport = ''
            if host:
                _hm = (_re.match(r'^\[(.+?)\]:(\d+)$', host)
                       or _re.match(r'^([^:]+):(\d+)$', host))
                _hport = _hm.group(2) if _hm else ''
            if _oport == _hport:
                return True
        self._send_json({'ok': False, 'error': 'Forbidden: cross-origin request rejected'}, 403)
        return False

    def _drain_body(self):
        """读掉并丢弃当前请求的 body。
        keep-alive 连接上若有 handler 未读 body 就返回响应，残留字节会被
        当作下一个请求的请求行解析，报 501 "Unsupported method ('{}GET')"。
        在分发入口统一排干，根治所有漏读路径。"""
        try:
            if self.headers.get('Transfer-Encoding', '').lower().find('chunked') >= 0:
                self.close_connection = True  # 无法简单排干，直接断开
                return
            length = int(self.headers.get('Content-Length', 0) or 0)
            # 【审计#82·delta 2026-12-04】CL 声明值先做合理性闸：负数/超大（>100MB）
            # 直接断开，既防整数游戏也防用巨声明占内存慢慢读的本地 DoS。
            if length < 0 or length > 100 * 1024 * 1024:
                self.close_connection = True
                return
            if length > 0:
                # body 只读一次并缓存：后续 _read_body() 直接取缓存，
                # 避免"先排干再读取"导致二次读为空、json.loads 报
                # "Expecting value: line 1 column 1"（消息发不出去的根因）。
                raw = self.rfile.read(length)
                self._cached_raw_body = raw
                self._body_consumed = True
                # 【审计#82·delta 2026-12-04】声明/实际一致性检测：按声明读完后
                # socket 仍有立即可读数据 = CL 与实际不符（本地走私面：残留字节
                # 会被 keep-alive 当下一个请求的请求行解析）。标记断开连接。
                try:
                    import select as _sel
                    _sock = getattr(self, 'connection', None)
                    if _sock is not None and _sel.select([_sock], [], [], 0)[0]:
                        self.close_connection = True
                except Exception:
                    pass
        except Exception:
            self.close_connection = True

    def _cached_body(self, length):
        """读取请求体原始字节：优先用 _drain_body() 已缓存的结果。
        排干改造后 body 只能从 socket 读一次；二次 rfile.read 会因
        等不到数据而永久阻塞（连接黑洞、消息发不出去的根因）。"""
        if getattr(self, '_body_consumed', False):
            raw = getattr(self, '_cached_raw_body', None)
            if raw is not None:
                return raw
        return self.rfile.read(length) if length > 0 else b''

    def _read_json(self):
        """Safely read JSON body.
        【审计#83·delta 2026-12-04】解析失败不再静默返回 {}：静默空参会让写端点
        拿着默认值把危险动作当"没填参数"执行掉（如 action 缺省走第一个分支）。
        现在缓存解析状态，调用方可用 _json_error 判断；空 body 仍按 {} 处理
        （GET 式调用无 body 属正常形态），只有"声称有 body 但解析失败"才标记错误。
        """
        self._json_error = None
        try:
            length = int(self.headers.get('Content-Length', 0) or 0)
            raw = self._cached_body(length) if length > 0 else b''
            if not raw:
                return {}
            data = json.loads(raw.decode('utf-8', 'ignore'))
            if not isinstance(data, dict):
                self._json_error = 'body is not a JSON object'
                return {}
            return data
        except Exception as _je:
            self._json_error = 'invalid JSON body: %s' % type(_je).__name__
            return {}

    def _require_json(self):
        """【审计#83 配套】写端点入口可调用：JSON 解析失败时直接 400，
        杜绝"空参走默认动作"的事故面。返回 None 表示可继续（body 正常或无 body）。
        用法：err = self._require_json(); if err: return（_require_json 已回 400）。
        """
        if getattr(self, '_json_error', None):
            try:
                self._send_json({'ok': False, 'error': '请求体 JSON 解析失败: %s' % self._json_error}, 400)
            except Exception:
                pass
            return self._json_error
        return None
    def _send_json(self, data, code=200, extra_headers=None):
        body = json.dumps(data, ensure_ascii=True).encode('utf-8')
        try:
            self.send_response(code)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            # 安全：不再允许任意网站跨域调用本 API（去掉 ACAO: *）。
            # 前端与服务同源，不需要 CORS 头；如需跨域调试，临时手动放开。
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, DELETE, OPTIONS')
            self.send_header('Access-Control-Allow-Headers', 'Content-Type')
            for _hk, _hv in (extra_headers or []):
                self.send_header(_hk, _hv)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # 客户端已断开，无法发送响应，静默忽略
            pass

    def _send_text(self, text, code=200):
        body = str(text).encode('utf-8')
        try:
            self.send_response(code)
            self.send_header('Content-Type', 'text/plain; charset=utf-8')
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, DELETE, OPTIONS')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # 客户端已断开，无法发送响应，静默忽略
            pass

    def _send_error(self, msg, code=400):
        tb_str = traceback.format_exc()
        # 【渗透整改 2026-12-01 V8】彻底不再向客户端回 traceback（即便 QUIET_CONSOLE=False）：
        # 栈帧含内部绝对路径/模块结构，属信息泄露面；排查走服务端日志
        # （data/_err_trace.log + 控制台 print_exc），前端字段保留仅为兼容旧 JS 判空。
        if tb_str and tb_str.strip() and tb_str.strip() != 'NoneType: None':
            try:
                traceback.print_exc()
            except Exception:
                pass
        self._send_json({'ok': False, 'error': msg, 'traceback': None}, code)

    @staticmethod
    def _sanitize_surrogates(obj):
        """递归清洗字符串中的孤立代理项（\ud800-\udfff）。
        JS 端把 emoji 拆成高位/低位代理项传过来时，sqlite3 写库会报
        UnicodeEncodeError: surrogates not allowed，这里统一替换为 U+FFFD。"""
        if isinstance(obj, str):
            if any('\ud800' <= c <= '\udfff' for c in obj):
                return obj.encode('utf-8', errors='replace').decode('utf-8', errors='replace')
            return obj
        if isinstance(obj, dict):
            return {k: HandlerBase._sanitize_surrogates(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [HandlerBase._sanitize_surrogates(v) for v in obj]
        return obj

    @staticmethod
    def _bodydiag_write(s):
        """400 诊断专用落盘（不依赖 stdout——10:44 起服务器 stdout 在 bat 控制台窗口，
        server_stdout.log 已失联）。仅在异常路径触发，正常请求零开销。"""
        try:
            with open(os.path.join(BASE_DIR, 'server', 'logs', 'diag_body_400.log'), 'a', encoding='utf-8') as _f:
                _f.write(s + '\n')
        except Exception:
            pass

    def _decode_body(self, raw):
        """按请求头 charset 解码 body；缺省 UTF-8，失败时容错解码，不再直接 400。"""
        charset = 'utf-8'
        try:
            _ct = (self.headers.get('Content-Type') or '').lower()
            if 'charset=' in _ct:
                charset = _ct.split('charset=', 1)[1].split(';')[0].strip() or 'utf-8'
        except Exception:
            pass
        try:
            return raw.decode(charset)
        except (LookupError, UnicodeDecodeError):
            try:
                return raw.decode('utf-8')
            except UnicodeDecodeError:
                # 【修复 2026-09-22】UTF-8 失败再试 GBK（中文 Windows 客户端常见），
                # 仍失败才容错替换，保证不 400 且中文不乱码。
                try:
                    return raw.decode('gbk')
                except UnicodeDecodeError:
                    return raw.decode('utf-8', errors='replace')

    def _read_body(self):
        length = int(self.headers.get('Content-Length', 0) or 0)
        # 优先使用 _drain_body() 已缓存的一次性读取结果（body 只能从 socket 读一次）
        if length == 0:
            # 【BodyDiag 2026-09-10】代理/池类 POST 却无 Content-Length（或 chunked 被
            # _drain_body 跳过缓存）→ 上层路由 except 吞成空 body → 400 Missing _target_url
            # 的直接来源。只记代理类路径，避免噪音。
            try:
                _p = getattr(self, 'path', '') or ''
                if ('proxy' in _p or 'chat-pool' in _p):
                    import time as _t
                    self._bodydiag_write('[BodyDiag][%s] EMPTY-BODY %s CL=%s TE=%s consumed=%s' % (
                        _t.strftime('%H:%M:%S'), _p,
                        self.headers.get('Content-Length'),
                        self.headers.get('Transfer-Encoding'),
                        getattr(self, '_body_consumed', None)))
            except Exception:
                pass
            # 仍有缓存时（Content-Length 缺失但已读过）不做处理，直接返回空
            return {}
        try:
            if getattr(self, '_body_consumed', False):
                raw = getattr(self, '_cached_raw_body', None)
                if raw is not None:
                    if not raw:
                        return {}
                    return self._sanitize_surrogates(json.loads(self._decode_body(raw)))
            raw = self.rfile.read(length)
            return self._sanitize_surrogates(json.loads(self._decode_body(raw)))
        except Exception as _e:
            # 【BodyDiag 2026-09-10】body 读取/解析异常：记录字节特征后原样抛出，
            # 上层路由的 except 仍会吞成空 body（行为不变），但服务器侧留下定位证据。
            try:
                import time as _t
                import traceback as _tb
                _raw = getattr(self, '_cached_raw_body', None)
                _rlen = len(raw) if 'raw' in dir() else 'undef'
                self._bodydiag_write('[BodyDiag][%s] READ-EX %s CL=%s read_len=%s cached=%s consumed=%s EXC=%r\n%s' % (
                    _t.strftime('%H:%M:%S'), getattr(self, 'path', ''),
                    self.headers.get('Content-Length'),
                    _rlen,
                    (len(_raw) if _raw is not None else 'None'),
                    getattr(self, '_body_consumed', None), _e,
                    _tb.format_exc()[-300:]))
            except Exception:
                pass
            raise

    # ===== 基础工具：读取 / 写入 / 运行 =====
    # 路由: /api/tools/read | /api/tools/write | /api/tools/run
    # 安全策略：
    #   - 路径不限，可读写任意路径
    #   - 运行支持任意 shell 命令，不限超时
    #   - 写入覆盖前自动备份 .bak
    def _safe_project_path(self, rel_path, project_dir=None):
        """将相对路径安全解析到项目目录内，越权返回 None。
        project_dir 优先取传入值，否则回落 BASE_DIR。"""
        base = project_dir or BASE_DIR
        if not rel_path:
            return None
        # 去掉首尾斜杠，防止绝对路径穿越
        rel = rel_path.strip().lstrip('/\\')
        if not rel:
            return None
        # 解析并规范化，确保仍在 base 内
        # 【fix2#205 2026-12-04 charlie】对齐 tool_base.py 口径（normcase+realpath）：
        # 原裸 abspath+commonpath 大小写敏感（Windows 盘符/目录大小写变体可绕过）且
        # 不解 symlink/junction（项目内 junction 指向项目外可逃逸）。realpath 落点
        # 仍须在 normcase(base) 内，双保险一致后放行。
        full = os.path.abspath(os.path.join(base, rel))
        real = os.path.realpath(full)
        base_n, full_n, real_n = os.path.normcase(base), os.path.normcase(full), os.path.normcase(real)
        if os.path.commonpath([base_n, full_n]) != base_n:
            return None
        if os.path.commonpath([base_n, real_n]) != base_n:
            return None
        return full

    # ===== 对话框附件上传：multipart/form-data 二进制分支 =====
    # 【修复 2026-10-26】前端附件上传走 FormData POST /api/tools/upload，而该路径
    # 原先落到下面的 tools 统一分发，被 _read_body() 当 JSON 解析；multipart 的
    # 二进制内容（如 .dmp）甚至不是合法 UTF-8，json.loads 必抛异常 → 前端表现为
    # 「上传失败: xxx.txt - Invalid JSON body」。现单独解析并落盘。
    UPLOAD_MAX_BYTES = 200 * 1024 * 1024

    def _parse_multipart_file(self, body, boundary):
        """极简 multipart 解析：返回 (文件名, 文件字节, {文本字段})。"""
        # 【M2.4 模糊测试修复】boundary 兼容 str/bytes：此前 body(bytes).split(b'--' + str)
        # 会 TypeError 打穿调用方（生产路径传 bytes 无恙，但解析器应对任意入参健壮）
        if isinstance(boundary, str):
            boundary = boundary.encode('latin-1', 'replace')
        fields = {}
        fname, blob = '', None
        for part in body.split(b'--' + boundary):
            if part.startswith(b'\r\n'):
                part = part[2:]
            if not part or part.startswith(b'--'):
                continue
            sep = b'\r\n\r\n'
            idx = part.find(sep)
            if idx < 0:
                continue
            head = part[:idx]
            data = part[idx + len(sep):]
            if data.endswith(b'\r\n'):
                data = data[:-2]
            try:
                head_txt = head.decode('utf-8', 'ignore')
            except Exception:
                head_txt = ''
            fm = re.search(r'filename="([^"]*)"', head_txt)
            if fm:
                fname, blob = fm.group(1), data
                continue
            nm = re.search(r'name="([^"]*)"', head_txt)
            if nm:
                fields[nm.group(1)] = data.decode('utf-8', 'ignore')
        return fname, blob, fields

    def _handle_upload_multipart(self):
        """接收 FormData(file, boxId)，存 public/uploads/chat/<boxId>/，回 path。"""
        import time
        ct = self.headers.get('Content-Type', '') or ''
        m = re.search(r'boundary=([^;]+)', ct)
        if not m:
            self._send_json({'ok': False, 'error': 'need multipart boundary'}, 400)
            return
        try:
            clen = int(self.headers.get('Content-Length') or 0)
        except (TypeError, ValueError):
            clen = 0
        if clen <= 0:
            self._send_json({'ok': False, 'error': 'empty body'}, 400)
            return
        if clen > self.UPLOAD_MAX_BYTES:
            self._send_json({'ok': False, 'error': '文件超过 200MB'}, 413)
            return
        boundary = m.group(1).strip().strip('"').encode()
        # body 已由分发入口 _drain_body 缓存，只能取一次；直接复用缓存原始字节
        body = self._cached_body(clen)
        fname, blob, fields = self._parse_multipart_file(body, boundary)
        if blob is None:
            self._send_json({'ok': False, 'error': 'no file part'}, 400)
            return
        # 安全：只取 basename 并净化字符，防路径穿越；原始名回传供前端显示
        original = os.path.basename((fname or '').replace('\\', '/')) or 'unnamed'
        safe = re.sub(r'\.{2,}', '_', re.sub(r'[^A-Za-z0-9._ -]', '_', original)[:120]).strip('._') or 'unnamed'
        box = re.sub(r'[^A-Za-z0-9_-]', '_', str(fields.get('boxId') or 'default'))[:60].strip('_') or 'default'
        d = os.path.join(PUBLIC_DIR, 'uploads', 'chat', box)
        try:
            os.makedirs(d, exist_ok=True)
            dest = os.path.join(d, '%d_%s' % (int(time.time() * 1000), safe))
            with open(dest, 'wb') as f:
                f.write(blob)
        except Exception as e:
            self._send_json({'ok': False, 'error': '写盘失败: %s' % str(e)[:160]}, 500)
            return
        self._send_json({
            'ok': True,
            'path': dest.replace('\\', '/'),
            'original_name': original,
            'name': original,
            'size': len(blob),
            'url': '/uploads/chat/%s/%s' % (box, os.path.basename(dest)),
        })

    # ===== 工具路由：/api/tools/* =====
    def _handle_tools_post(self, path):
        """统一处理 /api/tools/* POST 请求。
        所有工具统一走 tools 注册表动态分发。
        """
        tools = path.rsplit('/', 1)[-1]
        # multipart 不是 JSON，必须先分流到二进制上传分支
        if 'multipart/form-data' in (self.headers.get('Content-Type') or ''):
            try:
                # 【审计钩子 2026-11-11】multipart 上传也留痕（策划案 v2.1 P1）
                try:
                    from tool_audit_hook import audit_tool_call
                    audit_tool_call(source='http', tool_name=tools,
                                    args_summary='<multipart upload>', result_ok=True)
                except Exception:
                    pass
            except Exception:
                pass
            self._handle_upload_multipart()
            return
        try:
            body = self._read_body()
        except Exception:
            self._send_json({'ok': False, 'error': 'Invalid JSON body'})
            return

        try:
            from tools import get_handler
            from tools.coding.backend.base import ToolContext
            handler_mod = get_handler(tools)
            if handler_mod:
                # 【M1.3】能力策略 http.tool：用户规则 deny 即拒；ask 须 body 携带
                # _policy_ticket（util_ticket 签发、四元绑定核销），缺失/无效 fail-closed 拒绝。
                try:
                    import hashlib as _pol_hl
                    from util_policy import get_default_engine as _pol_eng, check_tool_call as _pol_chk
                    _pol_params = {'tool': str(tools),
                                   'body_sha16': _pol_hl.sha256(json.dumps(
                                       body, ensure_ascii=False, sort_keys=True, default=str,
                                   ).encode('utf-8')).hexdigest()[:16]}
                    _pol_ok, _pol_reason, _pol_dec = _pol_chk(
                        _pol_eng(), 'http.tool', str(tools), _pol_params, body)
                    if not _pol_ok:
                        self._send_json({'ok': False, 'error': '[能力策略] ' + _pol_reason,
                                         'policy': {'action': getattr(_pol_dec, 'action', ''),
                                                    'layer': getattr(_pol_dec, 'layer', ''),
                                                    'tool': str(tools)}})
                        return
                except ImportError as _pol_ie:
                    self._send_json({'ok': False,
                                     'error': '能力策略模块缺失，fail-closed 拒绝: %s' % _pol_ie})
                    return
                ctx = ToolContext(self, body)
                # 【M1 影子探针 2026-11-20】HTTP 链写前记忆推送（模块D·只记录不拦截，失败静默）
                try:
                    from engines.common.prewrite_recall import pre_write_check
                    pre_write_check('http', tools, body)
                except Exception:
                    pass
                handler_mod.handle(body, ctx)
            else:
                self._send_json({'ok': False, 'error': 'Unknown tools: ' + tools})
            # 【审计钩子 2026-11-11】/api/tools/* 收口点统一留痕（策划案 v2.1 P1，失败静默）
            try:
                from tool_audit_hook import audit_tool_call
                audit_tool_call(source='http', tool_name=tools,
                                args_summary=json.dumps(body, ensure_ascii=False) if isinstance(body, dict) else str(body)[:300],
                                result_ok=True, box_id=str((body or {}).get('_box_id', '') if isinstance(body, dict) else ''))
            except Exception:
                pass
        except Exception as e:
            # 【审计钩子 2026-11-11】失败也留痕（ok=false），再原样回错
            try:
                from tool_audit_hook import audit_tool_call
                audit_tool_call(source='http', tool_name=tools,
                                args_summary=str(body)[:300], result_ok=False,
                                result_summary=str(e)[:200])
            except Exception:
                pass
            self._send_json({'ok': False, 'error': 'Tool handler error: ' + str(e)})
