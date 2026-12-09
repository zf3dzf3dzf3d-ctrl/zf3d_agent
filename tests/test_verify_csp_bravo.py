# -*- coding: utf-8 -*-
# [收敛共识② 2026-12-03 bravo] 自 tmp/verify_csp_bravo.py 收编入回归套件（内容原样，相对路径按 cwd=项目根 设计）。
# 单跑：python\python.exe -X utf8 tests/test_verify_csp_bravo.py   （工作目录必须是项目根）
# 全套：python\python.exe -X utf8 tests/run_regression_all.py
"""bravo 值守轮2：CSP 响应头化行为验证（沙箱，不拉起服务器）"""
import ast, re, py_compile

py_compile.compile('server/handler_base.py', doraise=True)
print('PYCOMPILE_OK')

src = open('server/handler_base.py', encoding='utf-8').read()
tree = ast.parse(src)
print('AST_PARSE_OK')

cls = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == 'HandlerBase'][0]
csp = None
eh = None
for n in cls.body:
    if isinstance(n, ast.Assign) and any(getattr(t, 'id', None) == '_CSP_VALUE' for t in n.targets):
        csp = ast.literal_eval(n.value)
    if isinstance(n, ast.FunctionDef) and n.name == 'end_headers':
        eh = n
assert csp is not None and eh is not None, 'missing parts'
assert "unsafe-inline" in csp and "object-src 'none'" in csp and 'form-action' in csp
assert "default-src 'self'" in csp
print('CSP_VALUE_OK len=%d' % len(csp))

# end_headers 源码级断言：幂等检查 + 已有CSP跳过 + 异常兜底 + super 调用
esrc = ast.get_source_segment(src, eh)
assert '_headers_buffer' in esrc, 'no idempotence check'
assert 'content-security-policy' in esrc.lower(), 'no already-check'
assert 'except Exception' in esrc, 'no fallback'
assert 'super().end_headers' in esrc, 'no super call'
print('END_HEADERS_STRUCTURE_OK')

# 与 index.html meta 策略逐段一致性（归一化指令集合等价）
meta = [l for l in open('public/index.html', encoding='utf-8').read().splitlines()
        if 'Content-Security-Policy' in l][0]
mm = re.search(r'content="([^"]+)"', meta).group(1)
norm = lambda s: sorted(x.strip() for x in s.split(';') if x.strip())
assert norm(csp) == norm(mm), 'MISMATCH meta vs header'
print('META_HEADER_POLICY_IDENTICAL_OK')

# 行为级：模拟 BaseHTTPRequestHandler 的 _headers_buffer 机制做三场景断言
# 【2026-12-05 装载方式】剥 config 依赖的 AST 先 unparse 成临时模块文件，
# 经 importlib 标准通道装载（spec_from_file_location + exec_module）——
# 语义同原 exec 命名空间方案，但走正规模块装载通道（exec_call 计数 -1）
from http.server import BaseHTTPRequestHandler
import importlib.util, os, tempfile
mod = ast.parse(src)
mod.body = [n for n in mod.body if not (isinstance(n, ast.ImportFrom) and n.module == 'config')]
ast.fix_missing_locations(mod)
_fd, _tmp_py = tempfile.mkstemp(suffix='.py', prefix='zf_hb_core_')
try:
    with os.fdopen(_fd, 'w', encoding='utf-8') as _f:
        _f.write(ast.unparse(mod))
    _spec = importlib.util.spec_from_file_location('handler_base_core', _tmp_py)
    _hbm = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_hbm)
finally:
    os.unlink(_tmp_py)

HB = _hbm.HandlerBase

class Fake(HB):
    """继承真实 HandlerBase：零参 super() 正常工作；标准库 flush 到内存 wfile"""
    def __init__(self):
        import io
        self._headers_buffer = []
        self.request_version = 'HTTP/1.1'
        self.wfile = io.BytesIO()  # 标准 end_headers 会 flush 到这里

def run(case):
    f = Fake()
    if case == 'fresh':
        f.send_header('Server', 'x'); f.send_header('Content-Type', 'text/html')
    elif case == 'already':
        f.send_header('Content-Security-Policy', 'sandbox')
    elif case == 'empty':
        pass
    HB.end_headers(f)
    return f.wfile.getvalue().decode('latin-1')  # 标准库已 flush 到 wfile

h1 = run('fresh')
assert h1.lower().count('content-security-policy:') == 1, 'fresh must inject exactly once'
assert "object-src 'none'" in h1, 'policy value must be present'
h2 = run('already')
assert h2.lower().count('content-security-policy:') == 1, 'existing CSP must not be duplicated'
assert 'sandbox' in h2, 'existing policy must be preserved'
h3 = run('empty')
# 空缓冲场景实测语义：无 send_header → buffer 只有标准库追加的 \r\n 终止符 → 不注入
# （无真实响应头=无响应本体，无需保护；真实 HTTP 响应必先 send_response 产生头缓冲）
assert h3.lower().count('content-security-policy:') == 0, 'no headers → correctly no injection'
print('BEHAVIOR_3SCENARIOS_OK (fresh=inject-once, existing=preserved, empty=no-inject)')

# 异常兜底：注入步骤失败（send_header 爆炸）不影响 super 落盘
import io as _io
class Boom(HB):
    def __init__(self):
        self._headers_buffer = []
        self.request_version = 'HTTP/1.1'
        self.wfile = _io.BytesIO()
    def send_header(self, keyword, value):
        raise TypeError('boom')  # 注入点即爆
b = Boom()
b._headers_buffer.append(b'X: y\r\n')
try:
    HB.end_headers(b)
except TypeError:
    raise SystemExit('FAILBACK_BROKEN: exception leaked')
assert b.wfile.getvalue() == b'X: y\r\n\r\n', 'super must still flush original headers'
print('FALLBACK_OK')
print('ALL_CHECKS_PASSED')
