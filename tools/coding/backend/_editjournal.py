# -*- coding: utf-8 -*-
"""
_editjournal - 编辑历史日志与 undo（编辑精度二期 U，alpha 2026-12-06）

职责：replace_text 每次成功替换后登记 {path, backup_path, ts}；undo_last_edit
按日志回溯该文件最近一次编辑，用其备份恢复，并从日志销账（防重复 undo 回滚过深）。

设计红线：
- 日志只增不改（undo 只销账该文件最近条目），崩溃安全：append 一行一事务；
- 恢复用 os.replace（同盘原子）；恢复后再 forget_path（readguard 指纹失效），
  下次读放行——undo 后 AI 必须重读才能再改，闭环安全；
- 无备份条目（backup=False 的编辑）不可 undo，如实报错，不猜。
"""
import io
import json
import os
import threading

from tools.coding.backend._readguard import forget_path

_JOURNAL = os.path.join('tmp', 'edit-journal.jsonl')
_MAX_ENTRIES = 200  # 环形上限：超限丢最旧（防 tmp 无限膨胀）

# ── 并发保护（编辑精度三期 alpha 补强 2026-12-06）────────────────────────
# 真实场景：多协作窗并发编辑（各自独立 Python 进程）+ 进程内多线程。
# record_edit/undo_last_edit 都是 read-modify-write，无锁时后写者覆盖前写者
# → 丢 undo 条目（实测：多窗并发跑测试 journal 一秒内成对条目互相覆盖）。
# 双层锁：进程内 threading.Lock + 跨进程 advisory 文件锁（Windows msvcrt /
# POSIX fcntl），锁域覆盖「读-改-写」全过程。
_thread_lock = threading.Lock()

try:
    import msvcrt  # noqa: F401  Windows
    _FLAVOR = 'win'
except ImportError:  # 非 Windows
    try:
        import fcntl  # noqa: F401  POSIX
        _FLAVOR = 'posix'
    except ImportError:
        _FLAVOR = 'none'


class _flock:
    """跨进程 advisory 锁（best-effort：无实现平台时退化为仅进程内锁）。"""

    def __enter__(self):
        _thread_lock.acquire()
        self._f = None
        if _FLAVOR == 'none':
            return self
        lock_path = _JOURNAL + '.lock'
        try:
            os.makedirs(os.path.dirname(lock_path), exist_ok=True)
            self._f = io.open(lock_path, 'a+b')
            if _FLAVOR == 'win':
                msvcrt.locking(self._f.fileno(), msvcrt.LK_LOCK, 1)
            else:
                fcntl.flock(self._f.fileno(), fcntl.LOCK_EX)
        except Exception:
            # 锁文件不可用（只读盘等）→ 降级为仅进程内锁，不阻断主链路
            try:
                if self._f:
                    self._f.close()
            except Exception:
                pass
            self._f = None
        return self

    def __exit__(self, *exc):
        try:
            if self._f is not None:
                self._f.seek(0)
                if _FLAVOR == 'win':
                    msvcrt.locking(self._f.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(self._f.fileno(), fcntl.LOCK_UN)
        except Exception:
            pass
        finally:
            try:
                if self._f is not None:
                    self._f.close()
            except Exception:
                pass
            _thread_lock.release()
        return False


def _load():
    if not os.path.exists(_JOURNAL):
        return []
    try:
        with io.open(_JOURNAL, 'r', encoding='utf-8') as f:
            entries = []
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    entries.append(json.loads(ln))
                except Exception:
                    pass  # 坏行跳过，日志只增不重写
        return entries
    except Exception:
        return []


def _save(entries):
    os.makedirs(os.path.dirname(_JOURNAL), exist_ok=True)
    if len(entries) > _MAX_ENTRIES:
        entries = entries[-_MAX_ENTRIES:]
    tmp = _JOURNAL + '.swp'
    with io.open(tmp, 'w', encoding='utf-8') as f:
        for e in entries:
            f.write(json.dumps(e, ensure_ascii=False) + '\n')
    os.replace(tmp, _JOURNAL)


def _key(path):
    return os.path.normcase(os.path.abspath(str(path or '')))


def record_edit(path, backup_path):
    """成功替换后登记。backup_path 为 None（backup=False）时也记录，但 undo 会拒。"""
    with _flock():
        entries = _load()
        entries.append({'path': _key(path), 'backup': backup_path,
                        'ts': os.path.getmtime(path) if os.path.exists(path) else 0})
        _save(entries)


def undo_last_edit(path):
    """回滚 path 最近一次已登记的编辑。返回 (ok, message, restored_path)。

    并发安全（三期 alpha 补强）：整个「读-改-恢复-销账」序列在 _flock 锁域内
    执行，跨进程/跨线程的并发 undo 与 record_edit 不再互相覆盖丢条目。
    """
    k = _key(path)
    with _flock():
        entries = _load()
        idx = None
        for i in range(len(entries) - 1, -1, -1):
            if entries[i].get('path') == k:
                idx = i
                break
        if idx is None:
            return False, '该文件没有可撤销的编辑记录（或记录已被清理/撤销过）', None
        e = entries.pop(idx)
        bk = e.get('backup')
        if not bk or not os.path.exists(bk):
            # 有记录无备份（backup=False 编辑过）→ 销账该条但如实报不可恢复
            _save(entries)
            return False, '最近一次编辑未启用备份（backup=False），无法撤销（记录已销账）', None
        try:
            with io.open(bk, 'r', encoding='utf-8') as _pf:  # 可读性预检（with 确保句柄即释，Windows 下未关句柄会阻断 os.replace）
                _pf.read()
            try:
                os.replace(bk, k)
            except OSError:
                # 跨盘（备份区在 C: 回收区，目标在项目盘）：copy2 过桥后同盘原子换名
                import shutil
                bridge = k + '.undo-bridge.tmp'
                shutil.copy2(bk, bridge)
                os.replace(bridge, k)
                try:
                    os.remove(bk)  # 过桥成功后清理源备份，保持「恢复即销备份」语义
                except OSError:
                    pass
        except Exception as ex:
            # 恢复失败：不销账（journal 保持原样），该编辑仍可重试撤销
            return False, '恢复失败：%s' % ex, None
        try:
            forget_path(k)  # readguard 指纹失效：undo 后必须重读再改，防陈旧盲改
        except Exception:
            pass
        _save(entries)
        return True, '已回滚最近一次编辑（备份 %s → 原位恢复）' % os.path.basename(bk), k


def history(path, limit=10):
    """查询该文件编辑历史（新→旧）。"""
    k = _key(path)
    out = []
    for e in reversed(_load()):
        if e.get('path') == k:
            out.append({'ts': e.get('ts'), 'backup': e.get('backup')})
            if len(out) >= limit:
                break
    return out
