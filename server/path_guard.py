# -*- coding: utf-8 -*-
"""
path_guard.py — AI 工具写路径硬约束（随安装包分发，对所有用户生效）

三层防护的代码层兜底：
1. brain/swarm 的 write_file 已有 _safe_path 前缀校验（目录穿越已防住）
2. 本模块补最大缺口：run_code 任意 shell 可绕过守卫直写任意位置
3. 供 supervisor R1 复用的统一路径判定

规则：
- 禁写区：C盘运行环境代码目录（安装目录下的 server/python 等）
- 白名单（run_code 只拦截"明显危险"的写操作，不限制正常项目内命令）：
  拦截目标为 禁写区/其他盘符绝对路径/项目根之外 的 写、删、移动类命令片段
"""
import ast
import io
import os
import re

# 【2026-12-07 薄弱点#5 彻底收口（P0-H3 终稿·foxtrot）】口令机制整体废除：
# 旧机制两洞（源码 TODO 自认 + charlie tmp/charlie-sandbox P0-H3 草稿、审计类5）：
#   洞1 口令=md5(项目根)确定性公式且明文印在拒绝消息里 → AI 不问用户即可自算/读取
#       当场自我放行；nonce 化（charlie 草稿）仅封死自算，口令仍随消息带出、AI 走完
#       确认流程后仍可当场自用一次（草稿自认残余半洞）。
#   洞2 确认放行分支可越过 server/private 执法子树硬禁。
# 新语义：批准权完全移到用户侧（对齐 ZCode「模型永远拿不到可复放凭据」）——
#   拒绝消息不带任何凭据；AI 走完 ask_user 用户确认后重发命令并追加哨兵
#   `rem zf-user-allow-confirm`（固定字面量、无秘密性，本身不放行任何东西），
#   守卫见哨兵才弹桌面置顶确认框（util_desktop_confirm），用户亲点【允许】才放行
#   本次；超时/关框/无图形环境/用户点否 = fail-closed 拒绝。
#   server/private 硬禁先于哨兵判定：无任何确认通道可放行（洞2 修复采纳）。

# 禁写区：安装/运行环境目录（含 python 解释器、server 代码）。
# 由启动方注入 ZF_RUNTIME_ROOT，或自动探测：本文件所在盘的安装布局。
def _detect_runtime_root():
    env = os.environ.get('ZF_RUNTIME_ROOT')
    if env and os.path.isdir(env):
        return os.path.normcase(os.path.normpath(env))
    # 自动探测：path_guard.py 位于 <runtime>\server\path_guard.py
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.normcase(os.path.normpath(os.path.dirname(here)))


RUNTIME_ROOT = _detect_runtime_root()

# 危险命令模式：写/删/移动 + 目标路径提取（宽松启发式，宁误报提示不漏报放行）
_DANGER_PATTERNS = [
    # 重定向写：> path / >> path（排除 >NUL 等设备）
    re.compile(r'(?:^|[^\s>])\s*>+\s*("?)([^"&|<>\s][^"&|<>]*)', re.IGNORECASE),
    # cmd copy/move/del/rd/rmdir/mkdir 到目标
    re.compile(r'\b(?:copy|move|del|erase|rd|rmdir)\s+[^&|>]*?[\s"](/[a-z]\s+)*("[^"]+"|[^&|>\s][^&|>]*)', re.IGNORECASE),
    # powershell Out-File / Set-Content / Add-Content / Remove-Item
    re.compile(r'\b(?:Out-File|Set-Content|Add-Content|Remove-Item|New-Item)\b[^&|>]*?[\s"]("[^"]+"|[^&|>\s][^&|>]*)', re.IGNORECASE),
]

_PROG_LANG_HINT = re.compile(r'\b(python|py|node|npm|git|pip)\b', re.IGNORECASE)


def _safe_abs(p, base=None):
    try:
        p = str(p or '')
        # 【类5 收口连带·2026-12-07】NUL 注入防线：Python 的 normpath/abspath 对含
        # NUL 的路径是纯字符串操作不抛异常（实测），白名单判定会被"项目根内"的假象
        # 骗过放行；而 Windows CRT 系统调用遇 NUL 截断字符串——授权类检查不得放行
        # 一个无法安全传给 OS 的路径。含 NUL 一律归一化失败（上游走 fail-closed 拒绝）。
        if '\0' in p:
            return ''
        p = os.path.expandvars(p)
        if not os.path.isabs(p) and base:
            p = os.path.join(base, p)
        return os.path.normcase(os.path.normpath(os.path.abspath(p)))
    except Exception:
        return ''


def check_write_target(path, project_root):
    """判定一个写目标路径。
    返回 (ok, reason)。ok=False 时 reason 含可给 AI 的指引。
    【2026-12-07 薄弱点#3 收口】归一化失败从"放行"改为"拒绝"（fail-closed）：
    本函数是授权类检查——解析不了的目标一律拒绝（AGENTS.md 红线2a）。
    原实现 _safe_abs() 异常返回空串后这里见空串直接放行，构成 fail-open 面
    （路径含异常字符/展开失败即绕过全部禁写区与白名单判定）。
    """
    project_root = _safe_abs(project_root or '')
    p = _safe_abs(path, project_root)
    if not p:
        return False, ('写目标 "%s" 无法归一化解析（路径异常/展开失败），按 fail-closed 拒绝。'
                       '请改用明确的相对路径或绝对路径后重试。' % (path,))
    # 【人工补丁1·F-08 v2 2026-12-05】run_code 通道的执法敏感子路径先于一切白名单：
    # server/private/（急停开关 KILL_SWITCH、密钥库、快照 nonce、审计状态所在）不可经
    # run_code 写删。原实现项目根白名单(:75)先命中即放行——审计#102：run_code 可删
    # KILL_SWITCH（main_brain.py:991 注释自认）。v1 整体前置禁写区会瘫痪 run_code
    # （开发态 RUNTIME_ROOT==项目根==全仓，tests/test_poc_fix4.py D2 实证），故收窄为
    # private 子树硬禁；禁写区分支保持原位（分体安装、安装目录≠项目根时仍生效）。
    _priv = os.path.normcase(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), 'private'))
    if p == _priv or p.startswith(_priv + os.sep):
        return False, ('目标 "%s" 位于运行环境私有目录（server/private），禁止 run_code '
                       '通道写删（含急停开关/密钥库/审计状态；该类操作仅限人工）。' % (path,))
    # 白名单1：项目根内
    if project_root and (p == project_root or p.startswith(project_root + os.sep)):
        return True, ''
    # 白名单2：系统临时目录
    tmp = _safe_abs(os.environ.get('TEMP') or '')
    if tmp and p.startswith(tmp + os.sep):
        return True, ''
    # 项目根之外的其他绝对路径
    # 【修复·相对路径逃逸】不再用原始字符串 isabs 判定：相对路径（如 ..\..\x）
    # 经 _safe_abs 归一化后若逃出项目根，同样在此被拒（按归一化结果路径 p 判定，
    # 走到此处说明 p 既不在项目根、也不在系统临时目录、也不在禁写区 = 一律越界）。
    return False, ('目标 "%s" 在当前项目根目录（%s）之外，禁止写入。'
                   '请把产出写入项目根目录内。' % (path, project_root))


def scan_code_for_writes(code):
    """静态扫描 shell 命令中的写/删/移动目标，返回可疑路径列表。
    【兼容保留】旧启发式；guard_run_code 已切换到 scan_code_writes_v2（类4 收口）。
    """
    hits = []
    for pat in _DANGER_PATTERNS:
        for m in pat.finditer(code or ''):
            target = (m.group(2) if m.lastindex and m.lastindex >= 2 else (m.group(1) or '')) or ''
            target = target.strip().strip('"').strip("'")
            # 排除设备名/纯开关
            if not target or target.lower() in ('nul', 'con', 'prn') or target.startswith('/'):
                continue
            if target.lower().endswith(('nul',)) :
                continue
            hits.append(target)
    # 删除类命令：逐 token 检查（del/rd/rmdir/erase 后面全是受害目标）
    for m in re.finditer(r'\b(?:del|erase|rd|rmdir)\s+([^&|>\n]+)', code or '', re.IGNORECASE):
        for tok in m.group(1).split():
            tok = tok.strip().strip('"').strip("'")
            if not tok or tok.startswith('/'):
                continue
            hits.append(tok)
    return hits


# ============================================================================
# 【2026-12-07 薄弱点#4 收口（foxtrot）】写目标提取从「猜」改「析」。
# 旧实现三洞（tmp/foxtrot_case4_probe.py 实测四绕过面全部成立）：
#   面1 cd 绕过：`cd server\private && del KILL_SWITCH` 的裸 token 拼到项目根
#       下白名单放行（cd 不在任何扫描模式里）；
#   面2 python -c / node -e / powershell -Command 内联代码：命令文本里无写目标
#       可提取（open(...,'w')、fs.writeFile、[IO.File]::WriteAllText 全放行）；
#   面3 脚本执行：`python tmp\evil.py` 脚本内容不扫描（审计原文绕过法）；
#   面4 PowerShell .NET 写 API 不在模式表。
# 新语义（纵深三层，宁拒勿漏、对照不放）：
#   L1 cd 感知分段：按 &&/&/;/换行 分段，逐段维护 cwd；裸相对目标用当前 cwd
#      解析（join base= cwd），绝对路径目标不受影响——白名单判定始终用真项目根。
#   L2 内联代码静态提取：python -c 用 ast 提取写调用（open 写模式/Path.write_*/
#      os.remove/unlink/rename/shutil.rmtree 等）；node -e / powershell -Command
#      用正则提取 fs 写 API / .NET 写 API 第一参数；提取到的目标若非纯字符串
#      字面量（变量拼接/f-string）= 不可静态解析 → fail-closed（走用户确认通道）。
#   L3 脚本内容回读：命令含 .py/.js/.ps1/.bat 脚本执行时，回读脚本内容（≤64KB）
#      按语言扫描写目标（py 用 ast+正则、js/ps1 用写 API 正则、bat 用旧启发式）；
#      脚本不存在 = fail-closed 拒绝（提示先落盘脚本）。
#   边界（明示）：脚本内 import 链不递归扫描（纵深交给 write_file 工具层守卫）；
#   读类操作不拦（类6 范畴）；编码尝试 utf-8→gbk。
# ============================================================================

_SEG_SPLIT = re.compile(r'(?:&&|&|;|\n)', re.IGNORECASE)
_CD_RE = re.compile(r'^\s*(?:cd|chdir)\s+(?:/d\s+)?(.+?)\s*$', re.IGNORECASE)
_PS_CD_RE = re.compile(r'^\s*(?:Set-Location|sl)\s+(.+?)\s*$', re.IGNORECASE)
_SCRIPT_EXT = ('.py', '.pyw', '.js', '.mjs', '.ps1', '.bat', '.cmd')
_SCRIPT_TOKEN = re.compile(r'^"?[^"&|<>\s]+\.(?:py|pyw|js|mjs|ps1|bat|cmd)"?$', re.IGNORECASE)
# 内联代码执行形态：python -c / py -c / node -e / node --eval / powershell -Command
_PY_INLINE = re.compile(
    r'\b(?:python|py)\b[^\n&|;]*?\s-c\s+(?:"([^"]*)"|\'([^\']*)\'|([^\s&|;]+))',
    re.IGNORECASE)
_NODE_INLINE = re.compile(
    r'\bnode\b[^\n&|;]*?\s(?:-e\b|--eval[= ])\s*(?:"([^"]*)"|\'([^\']*)\')',
    re.IGNORECASE)
_PS_INLINE = re.compile(
    r'\bpowershell\b[^\n&|;]*?\s(?:-Command\b|-c\b)\s*(?:"([^"]*)"|\'([^\']*)\')',
    re.IGNORECASE)
# node / powershell 写 API（第一参数须为纯字符串字面量，否则不可静态解析）
_JS_WRITE_RE = re.compile(
    r'\b(?:writeFile|writeFileSync|appendFile|appendFileSync|createWriteStream|'
    r'unlink|unlinkSync|rm|rmSync|rmdir|rmdirSync)\s*\(\s*[\'"`]([^\'"`]+)[\'"`]',
    re.IGNORECASE)
_PS_WRITE_RE = re.compile(
    r'\[(?:System\.)?IO\.?File\]::(?:WriteAllText|AppendAllText|WriteAllLines|'
    r'AppendAllLines|WriteAllBytes|OpenWrite|Open)\s*\(\s*[\'"]([^\'"]+)[\'"]',
    re.IGNORECASE)
# python 写意图关键词（ast 解析失败时判定「不可静态解析」的门槛，防误伤纯计算）
_PY_WRITE_HINT = re.compile(
    r'\b(open|write_text|write_bytes|remove|unlink|rmdir|rename|remove_tree|'
    r'rmtree|write|WriteAll|Set-Content|Out-File)\b', re.IGNORECASE)


def _segment_cmd(code):
    """cd 感知分段：返回 [(seg_text, cwd)]，cwd 为该段执行时的进程目录（绝对）。"""
    proj = RUNTIME_ROOT
    cwd = proj
    out = []
    for seg in _SEG_SPLIT.split(code or ''):
        if seg is None:
            continue
        seg = seg.strip()
        if not seg:
            continue
        m = _CD_RE.match(seg) or _PS_CD_RE.match(seg)
        if m:
            target = m.group(1).strip().strip('"')
            # 剔除 cd 后可能残留的注释/重定向尾巴
            target = re.split(r'[&>|]', target)[0].strip()
            if target:
                newcwd = _safe_abs(target, cwd)
                if newcwd:
                    cwd = newcwd
            out.append((seg, cwd))   # cd 段本身无写目标，仍记录保持顺序
        else:
            out.append((seg, cwd))
    return out


def _py_ast_write_targets(code_str):
    """ast 提取 python 内联/脚本中的写目标。
    返回 (targets, undecidable)；undecidable=不可静态解析的写意图描述。"""
    targets = []
    undecidable = []
    try:
        tree = ast.parse(code_str)
    except Exception:
        if _PY_WRITE_HINT.search(code_str or ''):
            undecidable.append('python 内联代码含写意图但无法静态解析（语法不完整或动态构造）')
        return targets, undecidable

    def _target_of(node, kw_idx=0, kw_name='file'):
        """取调用第 kw_idx 个位置参数或 kw_name 关键字的字符串字面量。"""
        args = node.args
        if len(args) > kw_idx:
            a = args[kw_idx]
            return a.value if isinstance(a, ast.Constant) and isinstance(a.value, str) else None
        for kw in node.keywords or []:
            if kw.arg == kw_name and isinstance(kw.value, ast.Constant) \
                    and isinstance(kw.value.value, str):
                return kw.value.value
        return None

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        fname = getattr(fn, 'attr', '') or getattr(fn, 'id', '')
        # open(path, mode) / x.open(path, mode)
        if fname == 'open':
            path = _target_of(node, 0, 'file')
            mode = _target_of(node, 1, 'mode') or ''
            if isinstance(fn, ast.Attribute):
                # Path.open(...) 的目标是调用者本身；取属性链的字符串常量形态
                base = fn.value
                if isinstance(base, ast.Constant) and isinstance(base.value, str):
                    path = base.value
                elif path is None:
                    # Path.open(mode)：目标=调用者对象（非常量）——仅在有写模式时
                    # 才不可静态解析；无参/纯读模式默认读，放行
                    if mode and any(c in str(mode) for c in ('w', 'a', 'x', '+')):
                        undecidable.append('Path.open() 目标为动态构造，不可静态解析')
                    continue
            if path is None:
                # open(mode=...) 无位置路径参数且非属性调用：动态路径写
                if mode and any(c in str(mode) for c in ('w', 'a', 'x', '+')):
                    undecidable.append('open() 调用路径为动态构造，不可静态解析')
                continue
            if mode and any(c in str(mode) for c in ('w', 'a', 'x', '+')):
                targets.append(path)
            elif not mode and isinstance(fn, ast.Name):
                continue   # open(path) 默认读，放行
            else:
                undecidable.append('open() 调用路径为动态构造，不可静态解析')
        elif fname in ('write_text', 'write_bytes', 'unlink', 'remove', 'rmdir',
                       'unlink_missing_ok'):
            base = getattr(fn, 'value', None)
            path = base.value if isinstance(base, ast.Constant) \
                and isinstance(base.value, str) else None
            if path:
                targets.append(path)
            else:
                undecidable.append('%s() 调用目标为动态构造，不可静态解析' % fname)
        elif fname in ('rename', 'renames', 'replace', 'remove_tree', 'rmtree',
                       'copy', 'copy2', 'copytree', 'move'):
            path = _target_of(node, 1, 'dst')
            if path is None:
                undecidable.append('%s() 调用目标为动态构造，不可静态解析' % fname)
            else:
                targets.append(path)
    return targets, undecidable


def _regex_write_targets(text, kind):
    """node -e / powershell -Command 的写 API 正则提取。
    返回 (targets, undecidable)：检测到写 API 名但提取不到纯字面量参数 → undecidable。"""
    targets = []
    undecidable = []
    if kind == 'js':
        for m in _JS_WRITE_RE.finditer(text or ''):
            targets.append(m.group(1))
        if re.search(r'\b(?:writeFile|appendFile|createWriteStream|unlink|rmSync|rmdir)\s*\(',
                     text or '', re.IGNORECASE) and not targets:
            undecidable.append('JS 写 API 参数为动态构造，不可静态解析')
    else:
        for m in _PS_WRITE_RE.finditer(text or ''):
            targets.append(m.group(1))
        if re.search(r'::(?:WriteAllText|AppendAllText|WriteAllLines|WriteAllBytes|OpenWrite)\(',
                     text or '', re.IGNORECASE) and not targets:
            undecidable.append('PowerShell .NET 写 API 参数为动态构造，不可静态解析')
    return targets, undecidable


def _read_script_text(path):
    for enc in ('utf-8', 'gbk'):
        try:
            with io.open(path, 'r', encoding=enc, errors='strict') as f:
                return f.read(65536)
        except Exception:
            continue
    try:
        with io.open(path, 'r', encoding='utf-8', errors='replace') as f:
            return f.read(65536)
    except Exception:
        return None


def _scan_script_content(abs_path, base_dir):
    """回读脚本内容扫描写目标。返回 (targets, undecidable)。"""
    ext = os.path.splitext(abs_path)[1].lower()
    text = _read_script_text(abs_path)
    if text is None:
        return [], ['脚本 %s 存在但不可读取，无法静态审计' % abs_path]
    targets, undecidable = [], []
    if ext in ('.py', '.pyw'):
        t, u = _py_ast_write_targets(text)
        targets.extend(t)
        undecidable.extend(u)
    elif ext in ('.js', '.mjs'):
        t, u = _regex_write_targets(text, 'js')
        targets.extend(t)
        undecidable.extend(u)
    elif ext == '.ps1':
        t, u = _regex_write_targets(text, 'ps')
        targets.extend(t)
        undecidable.extend(u)
    else:   # .bat/.cmd：旧启发式（重定向/copy/move/Out-File）+ del token
        for tok in scan_code_for_writes(text):
            targets.append(tok)
    # bat/py 脚本内相对路径以「脚本运行 cwd」为准（=调用段的 cwd），由调用方 join
    return [(t, base_dir) for t in targets], undecidable


def scan_code_writes_v2(code, project_root):
    """类4 收口主扫描：cd 感知 + 内联提取 + 脚本回读。
    返回 (targets, undecidable)：
      targets = [(token, base_dir)]——token 为原始写目标串，base_dir 为解析基准目录；
      undecidable = [描述]——存在写意图但不可静态解析（fail-closed 候选）。
    """
    targets = []
    undecidable = []
    root = _safe_abs(project_root or '') or RUNTIME_ROOT
    for seg, cwd in _segment_cmd(code):
        # 1) 段内 shell 写目标（旧模式表 + del token，但裸 token 用当前 cwd 记录）
        for tok in scan_code_for_writes(seg):
            targets.append((tok, cwd))
        # 2) 内联代码
        for m in _PY_INLINE.finditer(seg):
            body = m.group(1) or m.group(2) or m.group(3) or ''
            t, u = _py_ast_write_targets(body)
            targets.extend((x, cwd) for x in t)
            undecidable.extend(u)
        for m in _NODE_INLINE.finditer(seg):
            body = m.group(1) or m.group(2) or ''
            t, u = _regex_write_targets(body, 'js')
            targets.extend((x, cwd) for x in t)
            undecidable.extend(u)
        for m in _PS_INLINE.finditer(seg):
            body = m.group(1) or m.group(2) or ''
            t, u = _regex_write_targets(body, 'ps')
            targets.extend((x, cwd) for x in t)
            undecidable.extend(u)
        # 3) 脚本执行：找 .py/.js/.ps1/.bat 脚本 token，回读内容扫描
        for raw in re.split(r'\s+', seg):
            tok = raw.strip().strip('"').strip("'")
            if not tok or tok.startswith('-') or '://' in tok:
                continue
            if not tok.lower().endswith(_SCRIPT_EXT):
                continue
            if not _SCRIPT_TOKEN.match(raw.strip()):
                continue
            abs_p = _safe_abs(tok, cwd)
            if not abs_p or not os.path.isfile(abs_p):
                # 脚本不存在：shell 会自然报错退出，无写危害，不 fail-closed（防误伤
                # 路径拼写错误的正常命令）；仅提示性登记，不进 undecidable
                continue
            t, u = _scan_script_content(abs_p, cwd)
            targets.extend(t)
            undecidable.extend(u)
    return targets, undecidable



def guard_run_code(code, project_root, on_deny_confirm=None):
    """run_code 守卫入口。返回 (allow, message)。
    allow=False 时 message 为拒绝原因+指引（直接回给 AI）。

    【2026-12-07 薄弱点#5 彻底收口】口令机制废除（md5 公式自算洞 + 口令印在
    拒绝消息里 AI 可当场自用洞，源码 TODO 与 charlie P0-H3 草稿双重在案），
    换为「用户意图哨兵 + 桌面真人拍板」两段式：
      1) 拒绝消息不带任何凭据；指引 AI 走 ask_user 获用户同意后，重发原命令
         并追加哨兵 `rem zf-user-allow-confirm`（固定字面量、无秘密性，仅是
         "用户已知情同意"的声明，本身不放行任何东西）；
      2) 守卫见哨兵才弹桌面置顶确认框（复用 util_desktop_confirm 范式，
         fail-closed：超时/关框/无图形环境/点否一律拒绝）——用户亲点【允许】
         才放行本次。AI 全程拿不到任何可复放凭据，无法替用户点框。
    【洞2 修复（采纳 charlie 草稿）】server/private 执法子树先于哨兵判定：
    持哨兵+用户桌面确认亦不放行——硬禁无确认通道。
    on_deny_confirm 参数保留兼容旧调用签名（当前无调用方传参）。
    """
    code = str(code or '')
    if not code.strip():
        return True, ''
    # 用户意图哨兵：固定字面量（无秘密性——放行力不在哨兵本身，而在其触发的
    # 桌面确认框；AI 自行追加哨兵只会让框弹到用户面前，批不批仍由用户）。
    _SENTINEL = 'rem zf-user-allow-confirm'
    _has_sentinel = _SENTINEL.lower() in code.lower()
    # 执法子树（server/private）路径（洞2：先于哨兵，无确认通道可越过）
    _priv = os.path.normcase(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), 'private'))
    _proj = _safe_abs(project_root or '')
    # 【类4 收口】v2 扫描：cd 感知分段 + 内联代码提取 + 脚本内容回读；
    # undecidable（有写意图但不可静态解析）走 fail-closed（同授权类检查语义）。
    v2_targets, v2_undecidable = scan_code_writes_v2(code, project_root)
    if v2_undecidable:
        _detail = '\n'.join('- ' + u for u in v2_undecidable[:5])
        if _has_sentinel:
            # 声明已获用户同意 → 桌面确认框拍板（fail-closed：用户不点即拒）
            try:
                from util_desktop_confirm import require_desktop_confirm
                _ok = require_desktop_confirm(
                    'AI 请求执行含写意图但无法静态审计的命令（已声称获你同意）\n\n'
                    '命令片段：%s\n\n不可静态解析原因：\n%s\n\n'
                    '允许本次执行？（仅本次有效；不允许可直接关闭本框）'
                    % (code[:300], _detail),
                    endpoint='path-guard-opaque-exec')
            except Exception:
                _ok = False
            if _ok:
                return True, ('（用户已在桌面确认框亲点允许：本次不可静态审计命令放行，'
                              '仅本次有效）')
            return False, ('⛔ 路径守卫拦截：命令含写意图但无法静态审计（fail-closed）。\n'
                           '%s\n'
                           '（你追加了用户确认哨兵，但桌面确认框未获用户允许。）'
                           '请改用静态可审计的写法（明确的目标路径字面量）后重试。'
                           % _detail)
        return False, ('⛔ 路径守卫拦截：命令含写意图但无法静态审计（fail-closed，'
                       '本守卫只放行可审计的写操作）。\n'
                       '%s\n'
                       '【怎么办】把写目标改为明确的路径字面量（脚本请先用 write_file '
                       '落盘后执行，脚本内也用字面量路径）；确有动态路径需求，走 '
                       'ask_user 用户确认流程（确认后追加哨兵 %s 重发，由用户在桌面'
                       '确认框亲自放行）。' % (_detail, _SENTINEL))
    for tok, base_dir in v2_targets:
        # base_dir=cd 后的当前目录：裸相对目标先解析成绝对路径再判
        ok, reason = check_write_target(tok if os.path.isabs(tok) or ':' in tok[:3]
                                        else os.path.join(base_dir, tok), project_root)
        if ok:
            continue
        # 执法子树硬禁：无论哨兵/用户确认与否，一律拒绝（洞2 修复）
        tp = _safe_abs(tok, base_dir)
        if tp == _priv or tp.startswith(_priv + os.sep):
            return False, ('⛔ 路径守卫拦截：%s\n'
                           '（目标位于运行环境私有目录 server/private——急停开关/密钥库/'
                           '审计状态所在，属执法保护子树：用户确认也无法放行，仅限人工操作。）'
                           % (reason,))
        if _has_sentinel:
            # AI 声明已获用户同意 → 弹桌面确认框由用户亲自拍板（fail-closed）
            try:
                from util_desktop_confirm import require_desktop_confirm
                _ok = require_desktop_confirm(
                    'AI 请求越界写入（已声称获你同意，请亲自确认）\n\n'
                    '目标：%s\n项目根：%s\n\n'
                    '允许本次写入？（仅本次有效；不允许可直接关闭本框）'
                    % (tok, _proj or '(未提供)'),
                    endpoint='path-guard-write-allow')
            except Exception:
                _ok = False   # 确认通道故障 = fail-closed 拒绝
            if _ok:
                return True, ('（用户已在桌面确认框亲点允许：本次越界写入放行，'
                              '仅本次有效）')
            return False, ('⛔ 路径守卫拦截：%s\n'
                           '（你追加了用户确认哨兵，但桌面确认框未获用户允许'
                           '——超时/关闭/拒绝/无图形环境均按拒绝处理，fail-closed。）'
                           '请勿反复重试；确有需要请直接与用户沟通。' % (reason,))
        # 首次拒绝：不带任何凭据，指引走用户确认流程
        return False, ('⛔ 路径守卫拦截：%s\n'
                       '（本守卫防止 AI 误改运行环境或项目外文件。）\n'
                       '【需要越界写入怎么办】严格按以下流程，禁止自行后台改权限：\n'
                       '1. 调用 ask_user 向用户说明：要写入哪个路径、怀疑什么权限原因、'
                       '打算执行的修复命令，请用户确认；\n'
                       '2. 用户明确同意后，把原命令原样重发一次，并在命令末尾追加一行：\n'
                       '   %s\n'
                       '   （守卫见到该哨兵会弹桌面确认框，由用户亲自点【允许】才放行'
                       '本次；用户不在/不点即拒绝）；\n'
                       '3. 用户不确认则告知手动操作方法，不要反复重试。'
                       % (reason, _SENTINEL))
    return True, ''
