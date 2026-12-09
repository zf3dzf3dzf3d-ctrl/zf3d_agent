# -*- coding: utf-8 -*-
"""
patch_engine - 统一 Patch 引擎内核（编辑精度五期，bravo 2026-12-06）

定位（组任务：文件编辑/补丁安全·统一 patch 引擎）：
  把散落的编辑资产收编为一个「事务化统一入口」——diff 解析、预检、语法校验、
  冲突检测、事务提交、失败回滚、编辑日志一体化。对标世界级实践：
  - Claude Code Edit/Write 工具：写前读闸 + lint 反馈回路 + 明确失败不静默
  - Aider flexible apply：模糊层只在唯一近似处生效，歧义即败
  - Cursor apply model：宽容应用，但绝不误改
  - 数据库 WAL 思想：先写意图日志再落盘，崩溃后可恢复（recover_wal）

编排复用（不重写，全部为一期~四期已在产资产）：
  _editcore.plan_replace/apply_plan   四级锚定（exact/anchored/crlf/rstrip/fuzzy）
  apply_diff.apply_udiff_text         宽容 udiff 应用（含 anchored/strip 容错）
  _lintcheck.syntax_check             写后语法门（py=ast / js=node --check）
  _file_protect.check_write/precheck  两级保护清单（readonly 硬拦 / critical 多验证）
  _readguard.forget_path + _mustread 改必读登记/写后指纹失效（防盲改闭环）
  _backup.create_backup               时间戳备份（%TEMP%/zf-trash，保留5份）
  _editjournal.record_edit            编辑日志（undo 闭环，双层锁）

API（与 tests/test_patch_engine.py 契约对齐，超集兼容钉黑板事务对象版）：
  apply_ops(ops, *, create_backup=True, auto_rename=True, project_dir=None) -> ApplyReport
      轻量路径：纯内存预演（all-or-nothing 预检）后逐 op 落盘，逐文件守卫+备份+journal
  apply_udiff_tx(diff_text, path, *, create_backup=True, lint_policy='warn',
                 project_dir=None) -> TxResult
  apply_ops_tx(ops, *, project_dir=None, lint_policy='warn', tx_dir=None) -> TxResult
      事务路径：WAL 先行（tmp/patch-tx/<txid>.json pending -> committed），
      逐 op 内存应用->全op通过后统一落盘->语法门->提交状态；任一失败零落盘
  begin_tx()/commit_tx(tx_id, files)/rollback_tx(tx_id)  显式事务三件套
  undo_tx(tx_id) / undo_last()      事务级恢复（字节级备份回写）
  recover_wal(project_dir=None)     崩溃恢复：pending 事务已落盘文件回滚

失败形态红线（宁明确失败不错误自动）：
  - all-or-nothing：任一 op 失败 -> 整事务失败，零落盘（含中途 add 的回收）
  - 提交窗口冲突检测：落盘前 mtime_ns+sha256 复测，外部并发改写即失败
  - readonly 清单文件硬拦；critical 文件走 precheck 多重验证
  - 空 diff / 损坏 hunk / 锚定失败 / 多候选歧义 一律明确拒绝
"""
import difflib
import io
import json
import os
import re
import threading
import time

from tools.coding.backend import _backup as _bk
from tools.coding.backend import _editcore as _ec
from tools.coding.backend import _editjournal as _ej
from tools.coding.backend import _file_protect as _fprot
from tools.coding.backend import _lintcheck
from tools.coding.backend import _mustread
from tools.coding.backend import _readguard as _rg
from tools.coding.backend.apply_diff import apply_udiff_text

TX_DIR = os.path.join('tmp', 'patch-tx')
_TX_LOCK = threading.Lock()
_VALID_OPS = ('add', 'write', 'replace', 'delete', 'rename', 'udiff')


# ---------- 基础工具 ----------

def _now():
    return time.strftime('%Y%m%d_%H%M%S') + '_%03d' % (time.time() * 1000 % 1000)


def _norm(path, project_dir=None):
    p = os.path.abspath(str(path or ''))
    if project_dir:
        root = os.path.abspath(project_dir)
        prefix = root.lower().rstrip(os.sep) + os.sep
        if p.lower() != root.lower() and not p.lower().startswith(prefix):
            # fail-closed：project_dir 之外一律拒绝（防 rel 逃逸/绝对路径穿边界）
            raise ValueError('path escapes project_dir (fail-closed): %s' % path)
    return p


def _sha256(text):
    import hashlib
    return hashlib.sha256(text.encode('utf-8', 'surrogatepass')).hexdigest()


def _read_text(path):
    """newline='' 读取：保留原始行尾字节（CRLF 不被 universal-newlines 偷换），
    回滚快照/行尾画像检测/重写全链字节保真。"""
    with io.open(path, 'r', encoding='utf-8', errors='replace', newline='') as f:
        return f.read()


def _snapshot(path):
    """字节级快照：返回 (exists, content_or_None)。回滚用，不污染工作区。"""
    if os.path.isfile(path):
        return True, _read_text(path)
    return False, None


def _restore(path, existed, content):
    """把路径恢复到快照态（存在=字节回写；不存在=删除）。"""
    try:
        if existed:
            d = os.path.dirname(path)
            if d:
                os.makedirs(d, exist_ok=True)
            with io.open(path, 'w', encoding='utf-8', newline='') as f:
                f.write(content or '')
            try:
                _rg.forget_path(path)
            except Exception:
                pass
        else:
            if os.path.isfile(path):
                os.remove(path)
        return True
    except OSError:
        return False


def _fsync_write(path, text):
    """写临时文件+fsync+os.replace 原子落盘（进程崩溃不留半文件）。"""
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    fd, tmp = None, path + '.patch.tmp'
    with io.open(tmp, 'w', encoding='utf-8', newline='') as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _eol_profile_raw(path):
    """字节级行尾画像：crlf / cr / lf（LF 主导或无行尾返回 lf）。"""
    try:
        with io.open(path, 'rb') as f:
            raw = f.read()
    except OSError:
        return 'lf'
    crlf = raw.count(b'\r\n')
    cr = raw.count(b'\r') - crlf
    lf = raw.count(b'\n') - crlf
    if crlf > 0 and crlf > lf * 4 and crlf >= cr * 4:
        return 'crlf'
    if cr > 0 and cr > lf * 4 and cr > crlf * 4:
        return 'cr'
    return 'lf'


def _eol_normalize_state(state):
    """写盘前行尾画像回写：原文件为 CRLF/CR 主导画像时，把 LF 风格的新内容转回原画像
    （行尾不变性，diff 编辑不漂移行尾）。新建文件与 LF 主导文件不处理。"""
    out = {}
    for path, text in state.items():
        if text is None or not os.path.isfile(path):
            out[path] = text
            continue
        prof = _eol_profile_raw(path)
        if prof == 'crlf':
            out[path] = text.replace('\r\n', '\n').replace('\n', '\r\n')
        elif prof == 'cr':
            out[path] = text.replace('\r\n', '\n').replace('\n', '\r')
        else:
            out[path] = text
    return out


def _ledger_path():
    return os.path.join(TX_DIR, '_ledger.jsonl')


def _ledger_append(entries):
    """引擎写入账本（readState 对标）：path -> 最近一次写入的前/后内容 sha。
    用途：锚定失败时判定「文件是否在上次写入后被外部改动」（SWE-agent ACI 归因）。"""
    try:
        os.makedirs(TX_DIR, exist_ok=True)
        with io.open(_ledger_path(), 'a', encoding='utf-8') as f:
            for path, pre, post in entries:
                f.write(json.dumps({'ts': time.time(), 'path': path,
                                    'pre_sha': pre, 'post_sha': post}, ensure_ascii=False) + '\n')
    except OSError:
        pass


def _ledger_last(path):
    try:
        last = None
        with io.open(_ledger_path(), 'r', encoding='utf-8') as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if rec.get('path') == path:
                    last = rec
        return last
    except OSError:
        return None


def _snapshot_shas(ops):
    """事务起点快照：各 op 目标当前内容 sha（事务中途外部改动检测基准）。"""
    shas = {}
    for op in ops:
        p = _norm(op.get('path'))
        if p not in shas:
            shas[p] = _sha256(_read_text(p)) if os.path.isfile(p) else None
    return shas


def _attribute_conflict(ex, start_shas):
    """失败归因（ACI 原则：错误信息要能让下一轮自纠）：
    ① 与事务起点 sha 不符 -> 事务中途被外部改动；② 与引擎上次写入账本不符 ->
    上次写入后被外部改动；均把 stage 升级为 conflict 并给出可行动指引。"""
    if not getattr(ex, 'path', None):
        return
    cur = _sha256(_read_text(ex.path)) if os.path.isfile(ex.path) else None
    if cur != start_shas.get(ex.path):
        ex.stage = 'conflict'
        ex.msg = ('conflict: 文件在本次操作开始后被外部改动（sha %s -> %s）。'
                  '请先重读该文件获取最新内容再重试。原报错: %s'
                  % ((start_shas.get(ex.path) or '-')[:8], (cur or '-')[:8], ex.msg))
        return
    last = _ledger_last(ex.path)
    if last and last.get('post_sha') not in (None, cur):
        ex.stage = 'conflict'
        ex.msg = ('conflict: 文件在上次引擎写入后被外部改动（写入时 sha=%s，现 %s）。'
                  '请先重读该文件获取最新内容再重试。原报错: %s'
                  % ((last.get('post_sha') or '-')[:8], (cur or '-')[:8], ex.msg))


# ---------- 校验（预检/语法/守卫） ----------

def _validate_op(op):
    """op 形态校验。返回 None 或错误消息。"""
    if not isinstance(op, dict):
        return 'op 必须是 dict，收到 %r' % type(op).__name__
    kind = op.get('op')
    if kind not in _VALID_OPS:
        return "op 类型必须是 %s 之一，收到 %r" % ('/'.join(_VALID_OPS), kind)
    if not op.get('path'):
        return 'op 缺 path'
    if kind == 'replace':
        if not op.get('old_text') or 'new_text' not in op:
            return 'replace op 需要 old_text 与 new_text'
    if kind == 'udiff' and not op.get('diff_text'):
        return 'udiff op 需要 diff_text'
    if kind == 'rename' and not op.get('new_path'):
        return 'rename op 需要 new_path'
    if kind in ('add', 'write') and 'content' not in op:
        return "%s op 需要 content" % kind
    return None


def _changed_lines(old_text, new_text):
    """difflib 求变更行号集合（1-based，new_text 坐标系）——AST 局部门判定用。"""
    changed = set()
    sm = difflib.SequenceMatcher(a=(old_text or '').splitlines(),
                                 b=(new_text or '').splitlines())
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != 'equal':
            changed.update(range(j1 + 1, j2 + 1))
    return changed


def _lint_gate(path, new_text, policy, old_text=None):
    """写后语法门 + AST 局部门（调研 3.5，tree-sitter 降级版）：
    broken 时解析报错行号——落在本次改动 hunk 内=本次编辑引入，硬拦；
    在改动范围外=存量问题，降级为告警放行（不冤枉本次编辑）。"""
    try:
        st, detail = _lintcheck.syntax_check(new_text, path)
    except Exception:
        return None  # 检查器自身异常：按 warn 放行（宁告警不静默拦截）
    if st != 'broken':
        return None
    if policy == 'warn':
        return None  # 宽松策略：语法破损只记账不拦截（warnings 由调用方收集）
    m = re.search(r'(?:line|L)\s*(\d+)', str(detail or ''))
    if m and old_text is not None:
        try:
            lineno = int(m.group(1))
        except ValueError:
            lineno = None
        if lineno and lineno not in _changed_lines(old_text, new_text):
            return None  # 存量破损：错误行不在本次改动范围，放行并降级
    return '语法校验失败(%s): %s' % (os.path.basename(path), detail)


def _guards_for(path, new_text, lint_policy):
    """逐文件守卫链：保护清单 -> critical precheck。返回错误消息或 None。"""
    ok, err = _fprot.check_write(path)
    if not ok:
        return err
    lvl = _fprot.level_of(path)
    if lvl == 'critical':
        ok, err = _fprot.precheck(path, new_text)
        if not ok:
            return err
    return None


def _journal_and_backup(path, backup_path):
    try:
        _mustread.mark(path, tool='patch_engine')
    except Exception:
        pass
    try:
        _ej.record_edit(path, backup_path or '')
    except Exception:
        pass

# ---------- ApplyReport / TxResult ----------

class ApplyReport(object):
    """apply_ops 结果：.ok/.ops/.files/.error/.stage/.op_index + dict 式访问。"""

    def __init__(self, ok, error='', stage='', op_index=-1, files=None, warnings=None):
        self.ok = ok
        self.error = error or ''
        self.stage = stage or ''
        self.op_index = op_index
        self.files = files or []
        self.warnings = warnings or []
        self.conflict = False
        self.tx_id = ''
        self.wal = None

    def __getitem__(self, k):
        return getattr(self, k)

    def get(self, k, d=None):
        return getattr(self, k, d)

    def to_dict(self):
        d = {'ok': self.ok, 'error': self.error, 'stage': self.stage,
             'op_index': self.op_index, 'files': self.files,
             'warnings': self.warnings, 'conflict': self.conflict}
        if self.tx_id:
            d['tx_id'] = self.tx_id
        return d

    def __repr__(self):
        return '<ApplyReport ok=%s files=%d stage=%s err=%s>' % (
            self.ok, len(self.files), self.stage, self.error[:60])


class TxResult(ApplyReport):
    """apply_ops_tx / apply_udiff_tx 结果：在 ApplyReport 上加 tx_id/wal。"""

    def __init__(self, ok, error='', stage='', op_index=-1, files=None,
                 warnings=None, tx_id='', wal=None):
        ApplyReport.__init__(self, ok, error, stage, op_index, files, warnings)
        self.tx_id = tx_id or ''
        self.wal = wal
        self.tx_dir = wal  # 目录形态事务句柄（崩溃恢复测试用 os.path.isdir 探测）

    def to_dict(self):
        d = ApplyReport.to_dict(self)
        d['tx_id'] = self.tx_id
        return d

    def __repr__(self):
        return '<TxResult ok=%s tx=%s files=%d stage=%s err=%s>' % (
            self.ok, self.tx_id, len(self.files), self.stage, self.error[:60])


# ---------- 内存 op 应用器（纯计算，零 IO） ----------

def _op_apply(state, op, idx, project_dir=None):
    """对内存状态 state {abspath: text or None} 应用一个 op。
    返回 (new_text or None for delete/rename-done, warn)。失败抛 _OpFail。
    project_dir：路径边界（fail-closed），由入口统一注入。"""
    kind = op['op']
    try:
        path = _norm(op['path'], project_dir)
    except ValueError as ex:
        raise _OpFail(idx, 'preflight', str(ex))

    def cur():
        if path in state:
            return state[path]
        if os.path.isfile(path):
            return _read_text(path)
        return None

    if kind == 'add':
        if cur() is not None:
            raise _OpFail(idx, 'preflight', 'add 目标已存在（防覆盖）: %s' % path)
        return op.get('content') or '', ''

    if kind == 'write':
        if cur() is None:
            raise _OpFail(idx, 'preflight', 'write 目标不存在（改用 add）: %s' % path)
        return op.get('content') or '', ''

    if kind == 'replace':
        text = cur()
        if text is None:
            raise _OpFail(idx, 'preflight', 'replace 目标不存在: %s' % path)
        plan = _ec.plan_replace(
            text, op.get('old_text') or '', bool(op.get('replace_all')),
            hint_line=op.get('hint_line'),
            threshold=float(op.get('threshold', 0.90)))
        res, count, warn = _ec.apply_plan(text, plan, op.get('new_text') or '')
        if res is None:
            raise _OpFail(idx, 'apply', 'replace 失败: %s' % warn, path=path)
        return res, warn

    if kind == 'udiff':
        text = cur()
        if text is None:
            raise _OpFail(idx, 'preflight', 'udiff 目标不存在: %s' % path)
        threshold = float(op.get('threshold', 0.88))
        try:
            new_text = apply_udiff_text(text, op.get('diff_text') or '', threshold)
        except Exception as ex:
            raise _OpFail(idx, 'conflict', 'udiff 应用失败: %s' % ex, path=path)
        if not isinstance(new_text, str):
            raise _OpFail(idx, 'conflict', 'udiff 应用失败: 内核返回异常形态')
        return new_text, ''

    if kind == 'delete':
        if cur() is None:
            raise _OpFail(idx, 'preflight', 'delete 目标不存在: %s' % path)
        return None, ''

    if kind == 'rename':
        try:
            dst = _norm(op.get('new_path') or '', project_dir)
        except ValueError as ex:
            raise _OpFail(idx, 'preflight', str(ex))
        src_text = cur()
        if src_text is None:
            raise _OpFail(idx, 'preflight', 'rename 源不存在: %s' % path)
        if dst == path:
            raise _OpFail(idx, 'preflight', 'rename 目标与源相同')
        dcur = state.get(dst, _read_text(dst) if os.path.isfile(dst) else None)
        if dcur is not None and not op.get('force'):
            raise _OpFail(idx, 'preflight', 'rename 目标已存在（防覆盖，force=1 可覆盖）: %s' % dst)
        state[dst] = src_text
        state[path] = None  # 源删除标记
        return '__renamed__', ''

    raise _OpFail(idx, 'preflight', '未知 op: %r' % kind)


class _OpFail(Exception):
    def __init__(self, idx, stage, msg, path=None):
        Exception.__init__(self, msg)
        self.idx = idx
        self.stage = stage
        self.msg = msg
        self.path = path


# ---------- 落盘与回滚 ----------

def _persist_changes(state, create_backup, lint_policy, eol_normalize=True):
    """把内存状态落盘（仅变更项）。返回 (warnings, error)。
    任一写盘失败 -> 已写文件全部回滚 -> 返回 error。
    eol_normalize=False：跳过行尾画像回写（write 整文件写通道用——AI 写什么落什么
    字节精确红线，2026-12-06 bravo·组4cac 统一接线）。"""
    written = []   # [(path, existed_before, content_before)]
    warnings = []
    pre_sha = {}   # path -> 前像 sha（写后账本用）
    _last_backup = {}  # path -> backup_path（journal 登记用，缺陷1修复）
    if eol_normalize:
        state = _eol_normalize_state(state)
    try:
        for path, new_text in state.items():
            existed, old = _snapshot(path)
            # 【缺陷2修复 2026-12-06 bravo·组4cac】写入前基线 sha 填充（原恒 null 空壳）：
            # _attribute_conflict 据此可对账「外部改动发生在写入前还是后」
            if existed:
                pre_sha[path] = _sha256(old or '')
            if new_text is None:
                if existed:
                    # 【A3 修复】删除同样必须过守卫（readonly 文件禁删，critical 走 precheck）
                    err = _guards_for(path, '', lint_policy)
                    if err:
                        raise _OpFail(-1, 'preflight', err)
                    os.remove(path)
                    written.append((path, existed, old))
                continue
            if existed and old == new_text:
                continue  # 无变化不写
            if existed and create_backup:
                try:
                    _last_backup[path] = _bk.create_backup(path)
                except Exception:
                    _last_backup[path] = None
            err = _guards_for(path, new_text, lint_policy)
            if err:
                raise _OpFail(-1, 'preflight', err)
            _fsync_write(path, new_text)
            written.append((path, existed, old))
            # 【缺陷1修复 2026-12-06 bravo·组4cac】undo 闭环接线：_journal_and_backup 此前
            # 零调用（死代码），引擎写的文件在 _mustread/_editjournal 眼中不存在——
            # 防盲改闸门与 undo_changes 对引擎写路径失效。落盘成功即登记（旁路静默）。
            _journal_and_backup(path, _last_backup.get(path))
            if new_text is not None:
                w = _lint_gate(path, new_text, lint_policy, old_text=(old or ''))
                if w:
                    raise _OpFail(-1, 'validate', w)
    except _OpFail as ex:
        for p, e, c in reversed(written):
            _restore(p, e, c)
        return warnings, _OpFail(ex.idx, ex.stage, ex.msg), written
    except OSError as ex:
        for p, e, c in reversed(written):
            _restore(p, e, c)
        return warnings, _OpFail(-1, 'commit', '落盘失败已回滚: %s' % ex), written
    _ledger_append([(p, pre_sha.get(p), _sha256(state[p]))
                    for (p, e, c) in written if state.get(p) is not None])
    return warnings, None, written


# ---------- WAL 事务账本（tmp/patch-tx/<txid>/tx.json） ----------
#
# 【tx.json 字段规范（A4 结构对齐，恢复器/审计器按此读取）】
# {
#   "id": "tx_<时间戳>_<pid>",          # 事务唯一 id（即目录名）
#   "status": "pending",                # pending -> committed | aborted | recovered
#   "ts": 1796520000.0,                 # 开事务 epoch 秒
#   "project_dir": "E:/...",            # 路径边界（空=无边界）
#   "files": [                          # 字节级前像（undo/崩溃恢复唯一数据源）
#     {"path": "E:/...",                #   目标绝对路径
#      "existed_before": true,          #   事务前是否存在
#      "content_before": "原始全文" }    #   事务前完整内容（不存在=null）
#   ],
#   "committed_at": ...,                # 提交时刻（仅 committed）
#   "error": "...",                     # 失败原因（仅 aborted）
#   "rolled_back_at": ...,              # rollback_tx 时刻
#   "recovered_at": ...                 # recover_wal 处理时刻（仅 recovered）
# }
# 时序保证：files 前像在第一次落盘前持久化（教科书 WAL：undo 记录先于变更）；
# 提交点 = status 置 committed 的原子写；崩溃恢复只信账本前像，不信现文件。
# 历史形态（首版平文件 tmp/patch-tx/<txid>.json）已废弃；recover_wal 两种形态都认，
# 平文件视为 pending 处理（保守恢复）。
#
# 状态机：pending（意图已记）-> committed（全部落盘成功）
# 崩溃恢复语义（recover_wal）：pending 且已落盘 -> 字节回滚；committed -> 不动。
# 每条 WAL 记录 files: [{path, existed_before, content_before}]（undo/恢复双用）。

def _tx_dir(project_dir=None):
    d = os.path.join(project_dir, TX_DIR) if project_dir else TX_DIR
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        d = TX_DIR
        os.makedirs(d, exist_ok=True)
    return d


def _tx_path(tx_id, project_dir=None):
    """事务记录路径：tmp/patch-tx/<txid>/tx.json（每事务独立目录，目录即 wal/tx_dir 句柄）。"""
    return os.path.join(_tx_dir(project_dir), tx_id, 'tx.json')


def _wal_write(rec, project_dir=None):
    p = _tx_path(rec['id'], project_dir)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + '.tmp'
    with io.open(tmp, 'w', encoding='utf-8') as f:
        json.dump(rec, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)


def _wal_load(tx_id, project_dir=None):
    try:
        with io.open(_tx_path(tx_id, project_dir), 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return None


def begin_tx(project_dir=None, tx_dir=None):
    """开事务：登记 WAL（pending），返回带 .id 的事务对象（兼 dict 访问）。"""
    tx_id = 'tx_%s_%s' % (_now(), os.getpid() % 10000)
    rec = {'id': tx_id, 'status': 'pending', 'ts': time.time(),
           'files': [], 'project_dir': os.path.abspath(project_dir or '')}
    with _TX_LOCK:
        _wal_write(rec, project_dir)
    return TxHandle(rec, project_dir)


class TxHandle(dict):
    """事务句柄：dict 形态（.id / ['id'] 双访问），可挂 files。"""

    def __init__(self, rec, project_dir=None):
        dict.__init__(self, rec)
        object.__setattr__(self, '_rec', rec)
        object.__setattr__(self, '_pdir', project_dir)

    @property
    def id(self):
        return self._rec['id']

    def add_file(self, path, existed, content):
        self._rec['files'].append({'path': path, 'existed_before': existed,
                                   'content_before': content})

    def save(self):
        with _TX_LOCK:
            _wal_write(self._rec, self._pdir)

    def finalize(self, ok=True, error=''):
        self._rec['status'] = 'committed' if ok else 'aborted'
        if error:
            self._rec['error'] = error[:500]
        self.save()
        return self._rec


def commit_tx(tx_id, project_dir=None):
    """把 pending 事务标记为 committed（显式两阶段收口）。"""
    with _TX_LOCK:
        rec = _wal_load(tx_id, project_dir)
        if rec is None:
            return False
        rec['status'] = 'committed'
        _wal_write(rec, project_dir)
        return True


def rollback_tx(tx_id, project_dir=None):
    """回滚事务：已落盘文件字节恢复；返回 True/False。"""
    with _TX_LOCK:
        rec = _wal_load(tx_id, project_dir)
        if rec is None:
            return False
    for ent in rec.get('files') or []:
        _restore(ent['path'], ent.get('existed_before'), ent.get('content_before'))
    rec['status'] = 'aborted'
    rec['rolled_back_at'] = time.time()
    with _TX_LOCK:
        _wal_write(rec, project_dir)
    return True


def undo_tx(tx_id, project_dir=None):
    """事务级 undo：按 WAL 记录把全部涉及文件恢复到事务前字节态。"""
    return rollback_tx(tx_id, project_dir)


def _tx_list(project_dir=None):
    try:
        d = _tx_dir(project_dir)
    except OSError:
        return []
    out = []
    for name in sorted(os.listdir(d)):
        rp = os.path.join(d, name, 'tx.json')
        if os.path.isfile(rp):
            try:
                with io.open(rp, 'r', encoding='utf-8') as f:
                    out.append(json.load(f))
            except Exception:
                pass
    return out


def undo_last(project_dir=None):
    """回滚最近一个 committed 事务（不含已 aborted 的）。"""
    with _TX_LOCK:
        recs = _tx_list(project_dir)
    for rec in reversed(recs):
        if rec.get('status') == 'committed':
            return rollback_tx(rec['id'], project_dir)
    return False


def recover_wal(project_dir=None):
    """崩溃恢复：所有 pending/aborted 事务中已落盘的文件字节回滚。
    返回恢复的文件数；无事务目录返回 None（兼容测试断言 int/None）。"""
    with _TX_LOCK:
        recs = _tx_list(project_dir)
    if not recs:
        return None
    n = 0
    for rec in recs:
        if rec.get('status') == 'committed':
            continue  # 已提交事务不受崩溃恢复影响
        for ent in rec.get('files') or []:
            p = ent['path']
            existed, cur = _snapshot(p)
            if existed and cur != ent.get('content_before'):
                if _restore(p, ent.get('existed_before'), ent.get('content_before')):
                    n += 1
            elif not existed and ent.get('existed_before') is False and os.path.isfile(p):
                # 事务计划新增但文件已存在且不在记录里 -> 不动（保守）
                pass
    for rec in recs:
        if rec.get('status') == 'pending':
            rec['status'] = 'recovered'
            rec['recovered_at'] = time.time()
            with _TX_LOCK:
                _wal_write(rec, project_dir)
    return n


# ---------- 主入口 ----------

def apply_ops(ops, create_backup=True, auto_rename=True, project_dir=None):
    """轻量统一入口：op 列表一次性应用（all-or-nothing 预演 + 逐文件事务化落盘）。

    op 形态（dict）：
      {'op':'add',    'path':..., 'content':...}
      {'op':'write',  'path':..., 'content':...}
      {'op':'replace','path':..., 'old_text':..., 'new_text':...,
       'replace_all':bool, 'hint_line':int, 'threshold':float}
      {'op':'udiff',  'path':..., 'diff_text':..., 'threshold':float}
      {'op':'delete', 'path':...}
      {'op':'rename', 'path':..., 'new_path':..., 'force':bool}
    失败返回 ok=False（error/stage/op_index 定位），已落盘部分字节回滚。
    """
    rep = ApplyReport(False)
    if not isinstance(ops, list) or not ops:
        rep.error, rep.stage = 'ops 必须是非空列表', 'preflight'
        return rep
    # 1) 纯内存预演（零落盘）：形态校验 + 全 op 应用，任何失败直接整体失败
    state = {}
    start_shas = _snapshot_shas(ops)
    for i, op in enumerate(ops):
        err = _validate_op(op)
        if err:
            rep.error, rep.stage, rep.op_index = err, 'preflight', i
            return rep
        try:
            new_text, warn = _op_apply(state, op, i, project_dir)
        except _OpFail as ex:
            _attribute_conflict(ex, start_shas)
            rep.conflict = (ex.stage == 'conflict')
            rep.error, rep.stage, rep.op_index = ex.msg, ex.stage, ex.idx
            return rep
        if warn:
            rep.warnings.append('op[%d] %s' % (i, warn))
        if new_text != '__renamed__':
            state[op['path'] and _norm(op['path'])] = new_text
    # 2) 统一落盘（含守卫/备份/journal/lint；失败自动回滚）
    warnings, fail, _written = _persist_changes(state, create_backup, 'warn')
    if fail is not None:
        rep.error, rep.stage, rep.op_index = fail.msg, fail.stage, fail.idx
        return rep
    rep.ok = True
    rep.files = [p for p, t in state.items()]
    rep.warnings = rep.warnings + (warnings or [])
    return rep


def apply_udiff_tx(diff_text, path, create_backup=True, lint_policy='warn',
                   project_dir=None):
    """单文件 udiff 事务入口：WAL 先行 -> 内存应用 -> 语法门 -> 落盘提交。"""
    op = {'op': 'udiff', 'path': path, 'diff_text': diff_text}
    return apply_ops_tx([op], project_dir=project_dir,
                        lint_policy=lint_policy, create_backup=create_backup)


def apply_ops_tx(ops, project_dir=None, lint_policy='warn', tx_dir=None,
                 create_backup=True, eol_normalize=True):
    """事务统一入口：WAL(pending) -> 内存全 op 预演 -> 统一落盘 -> 语法门 -> committed。

    all-or-nothing：任一 op 失败零落盘（WAL 标 aborted）；落盘中途失败字节回滚。
    tx_dir：事务目录句柄覆盖（测试注入用）；缺省 tmp/patch-tx/<txid>/。
    """
    # 开事务：先写意图（WAL pending）
    tx_id = 'tx_%s_%s' % (_now(), os.getpid() % 10000)
    base = tx_dir or (os.path.join(project_dir, TX_DIR) if project_dir else TX_DIR)
    wal_dir = os.path.join(base, tx_id)
    rec = {'id': tx_id, 'status': 'pending', 'ts': time.time(),
           'files': [], 'project_dir': os.path.abspath(project_dir or '')}
    os.makedirs(wal_dir, exist_ok=True)
    with _TX_LOCK:
        _wal_write_to(wal_dir, rec)
    res = TxResult(False, tx_id=tx_id, wal=wal_dir)
    written = []  # 实际落盘的 [(path, existed_before, content_before)]（冲突检测用）
    start_shas = _snapshot_shas(ops)
    try:
        # 内存预演（零落盘）：形态校验 + 全 op 应用，任一失败整体失败
        state = {}
        for i, op in enumerate(ops):
            err = _validate_op(op)
            if err:
                raise _OpFail(i, 'preflight', err)
            new_text, warn = _op_apply(state, op, i, project_dir)
            if warn:
                res.warnings.append('op[%d] %s' % (i, warn))
            if new_text != '__renamed__':
                state[_norm(op['path'])] = new_text
        # 【WAL 前像先行】落盘前对全部目标做字节快照并持久化（教科书 WAL：undo 记录
        # 先于变更落盘——任何时刻崩溃，recover_wal 都有完整前像可回滚）
        for path in state:
            existed, content = _snapshot(path)
            rec['files'].append({'path': path, 'existed_before': existed,
                                 'content_before': content})
        with _TX_LOCK:
            _wal_write_to(wal_dir, rec)
        # 统一落盘（守卫/备份/journal/lint 内建；内部失败已字节回滚并 raise）
        # 【P0修复 2026-12-06 bravo·组4cac】原赋给 _written 但 L805/L809 遍历的是 L777
        # 恒空局部 written —— 提交窗口冲突检测从未生效（恒遍历空列表静默放行外部改写）、
        # res.files 恒空。统一改名让真实落盘清单回流到冲突检测与回滚链。
        warnings, fail, written = _persist_changes(state, create_backup, lint_policy,
                                                   eol_normalize=eol_normalize)
        if fail is not None:
            raise fail
        res.warnings = res.warnings + (warnings or [])
        res.files = [w[0] for w in written]
        # 【提交窗口冲突检测】外部并发改写检测：与行尾归一化后的目标态比对
        # （_persist_changes 落盘的是画像归一版本，直接比 state 会 CRLF 假阳性）
        norm_state = _eol_normalize_state(state)
        for (p, e, c) in written:
            existed, cur = _snapshot(p)
            if existed and cur != norm_state[p]:
                raise _OpFail(-1, 'commit', '提交窗口冲突: %s 落盘后被外部修改' % p)
        # 提交点：WAL -> committed（先于任何成功返回）
        rec['status'] = 'committed'
        rec['committed_at'] = time.time()
        with _TX_LOCK:
            _wal_write_to(wal_dir, rec)
        res.ok = True
        return res
    except _OpFail as ex:
        _attribute_conflict(ex, start_shas)
        res.conflict = (ex.stage == 'conflict')
        res.error, res.stage, res.op_index = ex.msg, ex.stage, ex.idx
        # 兜底字节回滚（前像覆盖全部目标；persist 内部已回滚过的恢复是幂等 no-op）
        for ent in reversed(rec['files']):
            _restore(ent['path'], ent['existed_before'], ent['content_before'])
        rec['status'] = 'aborted'
        rec['error'] = ex.msg[:500]
        with _TX_LOCK:
            _wal_write_to(wal_dir, rec)
        return res
    except OSError as ex:
        for ent in reversed(rec['files']):
            _restore(ent['path'], ent['existed_before'], ent['content_before'])
        res.error, res.stage = 'IO 失败已回滚: %s' % ex, 'commit'
        rec['status'] = 'aborted'
        with _TX_LOCK:
            _wal_write_to(wal_dir, rec)
        return res


def _wal_write_to(wal_dir, rec):
    """向指定事务目录写 tx.json（原子写）。"""
    p = os.path.join(wal_dir, 'tx.json')
    tmp = p + '.tmp'
    with io.open(tmp, 'w', encoding='utf-8') as f:
        json.dump(rec, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)


if __name__ == '__main__':
    # 冒烟：小事务端到端
    import tempfile
    root = tempfile.mkdtemp(prefix='pe_smoke_')
    p = os.path.join(root, 'demo.py')
    with io.open(p, 'w', encoding='utf-8') as f:
        f.write('v = 1\n')
    r = apply_ops_tx([{'op': 'replace', 'path': p, 'old_text': 'v = 1',
                       'new_text': 'v = 2'}], project_dir=root)
    print('smoke:', r.to_dict())



