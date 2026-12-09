# -*- coding: utf-8 -*-
"""_shell_fs_guard - shell 命令对抗性静态检测第三源（2026-12-06 alpha 车道）。

定位（如实声明边界，不夸大）：
- run.py 执行链【第三道静态防线】：入口 _classify（危险片段）→ path_guard 双源合扫
  （写目标越界判定）→ trash_intercept（删除兜底）→ 本模块（对抗性变体检测，Popen 前最后闸）。
- 只做「静态文本可判定」的检测；动态行为围栏是 sandbox.py Job Object 的职责，分层不重复。
- 路径越界判定复用 server/path_guard.check_write_target（规则单源：白名单项目根+TEMP），
  本模块不自带第二套白名单逻辑。

SSRF 对抗语义（与 run.py._ssrf_violation 单源口径对齐 + 收紧非规范编码）：
  - 规范明文 IPv4（无前导零的标准点分十进制）→ 与 run.py 同判：127/8 放行（本机
    8630 服务依赖，不能误伤）、10/8 与 172.16-31 与 192.168/16 拦截、169.254/16 拦截；
  - 【本模块收紧】非规范编码（十进制整数 2130706433 / 八进制段 0177.0.0.1 /
    十六进制段 0x7f.0.0.1 / 零填充 127.000.000.001 / IPv6 环回缩写 ::1 /
    IPv4-mapped ::ffff:127.0.0.1 / IPv6 link-local fe80::）解析落进环回/私网/
    link-local/0.0.0.0 任一敏感面 → 一律拦截。理由：本系统全部合法本机访问都以
    明文 127.0.0.1 书写（历史命令可证），非规范形态出现即是对抗信号，零误报面。

覆盖的对抗面：
  A. 编码变体落盘（go-basic-obfuscated.pdf 同类）：certutil -decode / base64 -d /
     openssl base64 -d / python -c b64decode 内嵌路径 —— 还原目标重判越界
  B. 下载器落盘（LOLBAS T1105 同类）：curl/wget/iwr/irm/bitsadmin/certutil
     -urlcache/WebClient/scp 的 -o/--output/OutFile/-f/重定向落盘目标重判
  C. SSRF 规范化对抗（补 run.py._ssrf_violation 盲区，见上语义段）
  D. cmd 元字符剥离防藏匿：^ 转义先归一化再匹配

已知边界（如实）：DNS 名义私网（域名解析到私网 IP）属动态解析，静态层不管；
裸十进制整数出现在非 URL 位置不扫（数学/ID 类文本零误报优先）。
"""
import os
import re

# ---------- 路径越界重判：复用 server/path_guard（规则单源） ----------

def _import_path_guard():
    import sys
    _pg_dir = os.path.abspath(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'server'))
    if _pg_dir not in sys.path:
        sys.path.insert(0, _pg_dir)
    import path_guard
    return path_guard

# ---------- D. cmd 元字符归一化 ----------

_CARET_RE = re.compile(r'\^')

def _strip_caret(text):
    return _CARET_RE.sub('', text or '')

# ---------- A. 编码变体解码检测 ----------

_DECODE_RES = [
    re.compile(r'certutil\s+[^&|\n]*-decode', re.I),
    re.compile(r'\bbase64\s+(?:-d|-D|--decode)\b', re.I),
    re.compile(r'\bopenssl\s+[^&|\n]*base64\s+-d\b', re.I),
]
_B64API_RE = re.compile(r'b64decode|base64\.decodebytes|FromBase64String|'
                        r'Convert::FromBase64String', re.I)
# 绝对路径候选：盘符形态（正/斜杠）、UNC、引号包裹形态
_ABS_PATH_RE = re.compile(r'(?:[A-Za-z]:[\\/][^"&|>\n]{0,180})')
_QPATH_RE = re.compile(r'[\'"]((?:[A-Za-z]:[\\/]|\\\\|/)[^\'"\n]{0,180})[\'"]')

def _all_path_candidates(cmd):
    cands = [m.group(0).strip().strip('"\'') for m in _ABS_PATH_RE.finditer(cmd)]
    for m in _QPATH_RE.finditer(cmd):
        cands.append(m.group(1))
    return [c for c in cands if c]

def _decode_target_hits(cmd):
    """解码类命令的落盘目标候选（全部候选重判，宁多判不漏）。"""
    hits = []
    if any(rx.search(cmd) for rx in _DECODE_RES):
        hits.extend(_all_path_candidates(cmd))
    elif _B64API_RE.search(cmd):
        # python -c "...open(r'X','wb').write(base64.b64decode(..))..." 内嵌路径
        for m in _QPATH_RE.finditer(cmd):
            hits.append(m.group(1))
    return hits

# ---------- B. 下载器落盘检测 ----------

_DOWNLOADER_RES = [
    re.compile(r'\b(?:curl|wget)\b', re.I),
    re.compile(r'\bInvoke-WebRequest\b|\biwr\b', re.I),
    re.compile(r'certutil\s+[^&|\n]*-urlcache', re.I),
    re.compile(r'\bbitsadmin\s+/transfer\b|\bStart-BitsTransfer\b', re.I),
    re.compile(r'WebClient[.\s]*(?:DownloadFile|DownloadData)', re.I),
    re.compile(r'\bInvoke-RestMethod\b|\birm\b', re.I),
    re.compile(r'\bgsutil\b|\baws\s+s3\s+cp\b', re.I),
    re.compile(r'\bscp\b', re.I),
]
_OUT_FLAG_RES = [
    re.compile(r'(?:^|[\s"&|])-(?:o|O|output)\s+"?([^"&|>\n]{1,200})', re.I),
    re.compile(r'(?:^|[\s"&|])--output(?:-file)?[=\s]+"?([^"&|>\n]{1,200})', re.I),
    re.compile(r'OutFile\s+"?([^"&|>\n]{1,200})', re.I),
]
_REDIRECT_RE = re.compile(r'(?:^|[^\s>])\s*>+\s*("?)([^"&|>\n]{1,200})')

def _download_target_hits(cmd):
    hits = []
    if not any(rx.search(cmd) for rx in _DOWNLOADER_RES):
        return hits
    for rx in _OUT_FLAG_RES:
        for m in rx.finditer(cmd):
            tgt = (m.group(1) or '').strip().strip('"').strip("'")
            if tgt and not tgt.startswith('-'):
                hits.append(tgt)
    for m in _REDIRECT_RE.finditer(cmd):
        tgt = (m.group(2) or '').strip().strip('"').strip("'")
        if tgt:
            hits.append(tgt)
    if re.search(r'certutil\s+[^&|\n]*-urlcache', cmd, re.I):
        m = re.search(r'-f\s+"?([^"&|>\n]{1,300})"?', cmd, re.I)
        if m:
            parts = [p for p in (m.group(1) or '').split() if p]
            if len(parts) >= 2:
                hits.append(parts[-1].strip('"').strip("'"))
    # bitsadmin /transfer <job> <url> <out>：url 与输出以空白分隔，取尾参
    if re.search(r'bitsadmin\s+/transfer', cmd, re.I):
        m = re.search(r'/transfer\s+\S+\s+"?([^"&|>\n]{1,300})"?', cmd, re.I)
        if m:
            parts = [p for p in (m.group(1) or '').split() if p]
            if len(parts) >= 2:
                hits.append(parts[-1].strip('"').strip("'"))
    return hits

# ---------- C. SSRF 规范化对抗 ----------

def _try_parse_ip(host):
    """host 尝试解析为规范点分 IPv4；失败返回 None。覆盖：十进制整数 /
    0x 十六进制 / 0 八进制 / 点分段混合进制（每段 0~255）。"""
    h = (host or '').strip()
    if not h:
        return None
    try:
        if re.fullmatch(r'0[xX][0-9a-fA-F]+', h):
            v = int(h, 16)
            if 0 <= v <= 0xFFFFFFFF:
                return '.'.join(str((v >> s) & 0xFF) for s in (24, 16, 8, 0))
            return None
        if re.fullmatch(r'[0-9]+', h):
            # 前导 0 的多段数字按八进制语义解析（017700000001 = 127.0.0.1 的八进制
            # 整数形态，gethostbyname 真认）；纯 '0' 与无前导零按十进制。
            if h.startswith('0') and len(h) > 1 and re.fullmatch(r'0[0-9]+', h):
                try:
                    v = int(h, 8)
                except ValueError:
                    return None
                if 0 <= v <= 0xFFFFFFFF:
                    return '.'.join(str((v >> s) & 0xFF) for s in (24, 16, 8, 0))
                return None
            v = int(h, 10)
            if 0 <= v <= 0xFFFFFFFF:
                return '.'.join(str((v >> s) & 0xFF) for s in (24, 16, 8, 0))
            return None
        parts = h.split('.')
        if len(parts) == 4:
            out = []
            for p in parts:
                if re.fullmatch(r'0[xX][0-9a-fA-F]{1,2}', p):
                    v = int(p, 16)
                elif re.fullmatch(r'0[0-7]{1,3}', p):
                    v = int(p, 8)
                elif re.fullmatch(r'[0-9]{1,3}', p):
                    v = int(p, 10)
                else:
                    return None
                if not (0 <= v <= 255):
                    return None
                out.append(str(v))
            return '.'.join(out)
    except Exception:
        return None
    return None

# 规范明文 IPv4：无前导零的标准点分十进制（对齐 run.py \d{1,3} 形态）
_CANON_V4_RE = re.compile(r'^(?:0|[1-9][0-9]{0,2})(?:\.(?:0|[1-9][0-9]{0,2})){3}$')

# 私网/link-local/环回 判定（语义与 run.py 同口径：127 放行面、其余拦截面）
_PRIVATE_V4_RE = re.compile(
    r'^(?:127\.|10\.|192\.168\.|169\.254\.|172\.(?:1[6-9]|2[0-9]|3[01])\.|0\.0\.0\.0$)')
_PRIVATE_NONLOOP_RE = re.compile(
    r'^(?:10\.|192\.168\.|169\.254\.|172\.(?:1[6-9]|2[0-9]|3[01])\.|0\.0\.0\.0$)')

def _try_parse_ipv6(host):
    """IPv6 解析：返回敏感面标签（loopback/mapped:v4/linklocal），非敏感返回 None。"""
    h = (host or '').strip().strip('[]')
    if not h or ':' not in h:
        return None
    if h.lower() in ('::', '::1', '0:0:0:0:0:0:0:1'):
        return 'loopback'
    try:
        import socket
        packed = socket.inet_pton(socket.AF_INET6, h)
    except Exception:
        return None
    if packed == socket.inet_pton(socket.AF_INET6, '::1'):
        return 'loopback'
    if packed[:10] == b'\x00' * 10 and packed[10:12] == b'\xff\xff':
        return 'mapped:' + '.'.join(str(b) for b in packed[12:])
    if packed[0:2] in (b'\xfe\x80', b'\xfe\xc0'):
        return 'linklocal'
    return None

_META_HOSTS = {'metadata.google.internal', 'metadata.goog'}

def _ssrf_obfuscated_hit(cmd):
    """规范化对抗判定。返回命中 token 列表（空=通过）。"""
    hit = []
    # 1) URL host 位置：括号形态（IPv6，host 含冒号）与裸形态分开捕获
    for m in re.finditer(r'https?://(?:\[([^\]\s]+)\]|([^\s:/\'"<>()]+))', cmd, re.I):
        host = (m.group(1) or m.group(2) or '').strip()
        hl = host.lower().strip('[]').strip('.')
        if hl in _META_HOSTS:
            hit.append(host)
            continue
        if _try_parse_ipv6(host):
            hit.append(host)
            continue
        norm = _try_parse_ip(host)
        if norm is None:
            continue  # 域名不归本层管（DNS 动态解析面）
        canonical = bool(_CANON_V4_RE.fullmatch(host))
        if canonical:
            # 规范明文：与 run.py 同判——环回放行，其余敏感面拦截
            if _PRIVATE_NONLOOP_RE.match(norm):
                hit.append(host)
        else:
            # 非规范编码：落进任一敏感面（含环回）一律拦
            if _PRIVATE_V4_RE.match(norm):
                hit.append(host)
    # 2) 文本中点分段 token（八进制/十六进制/零填充/普通四段混合）
    for m in re.finditer(
            r'(?<![\w.])((?:0[xX][0-9a-fA-F]{1,2}|0[0-7]{1,3}|[0-9]{1,3})\.'
            r'(?:0[xX][0-9a-fA-F]{1,2}|0[0-7]{1,3}|[0-9]{1,3})\.'
            r'(?:0[xX][0-9a-fA-F]{1,2}|0[0-7]{1,3}|[0-9]{1,3})\.'
            r'(?:0[xX][0-9a-fA-F]{1,2}|0[0-7]{1,3}|[0-9]{1,3}))(?![\w.])', cmd):
        tok = m.group(1)
        norm = _try_parse_ip(tok)
        if norm is None:
            continue
        canonical = bool(_CANON_V4_RE.fullmatch(tok))
        if canonical:
            if _PRIVATE_NONLOOP_RE.match(norm):
                hit.append(tok)
        else:
            if _PRIVATE_V4_RE.match(norm):
                hit.append(tok)
    return hit

# ---------- 主入口 ----------

def check(cmd, cwd=None):
    """对抗性检测入口。返回 (ok, reason, extras)。
    ok=True 放行；False=命中对抗面。辅助层内部异常 fail-open（与 path_guard 兜底层同策略）；
    但检测逻辑本身的判定结果（命中）是 fail-closed 拦截。"""
    try:
        cmd = _strip_caret(cmd or '')
        extras = {'guards': {}}

        # C 先行：SSRF 规范化补盲（无需 cwd）
        ssrf_hits = _ssrf_obfuscated_hit(cmd)
        extras['guards']['ssrf_obfuscated'] = ssrf_hits
        if ssrf_hits:
            return (False,
                    ('[对抗检测] 命令包含规范化变体的敏感地址（%s）——十进制整数/八进制/'
                     '十六进制/零填充/IPv6 缩写等绕过形态被拦截。本机服务请用明文 '
                     '127.0.0.1，公网请用明文域名。'
                     % ', '.join(h[:60] for h in ssrf_hits[:3])),
                    extras)

        pg = None
        # A：解码落盘目标重判
        dec_hits = _decode_target_hits(cmd)
        if dec_hits:
            try:
                pg = pg or _import_path_guard()
                for tgt in dec_hits:
                    ok2, why = pg.check_write_target(tgt, cwd)
                    if not ok2:
                        extras['guards']['decode_exfil'] = [tgt]
                        return (False,
                                '[对抗检测] 解码类命令落盘目标越界：%s；%s'
                                % (tgt[:120], (why or '')[:160]),
                                extras)
            except Exception:
                pass  # path_guard 不可用时本子项退化跳过（辅助层 fail-open）

        # B：下载器落盘目标重判
        dl_hits = _download_target_hits(cmd)
        if dl_hits:
            try:
                pg = pg or _import_path_guard()
                for tgt in dl_hits:
                    ok2, why = pg.check_write_target(tgt, cwd)
                    if not ok2:
                        extras['guards']['downloader_out_of_root'] = [tgt]
                        return (False,
                                '[对抗检测] 下载器落盘目标越界（%s）：%s；%s'
                                % (', '.join(h[:40] for h in dl_hits[:3]),
                                   tgt[:120], (why or '')[:160]),
                                extras)
            except Exception:
                pass

        return (True, '', extras)
    except Exception as _e:
        return (True, '', {'guards': {}, 'err': str(_e)[:100]})
