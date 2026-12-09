#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""trash - 删除缓冲垃圾箱（删除 ≠ 真删：先进 system/trash 并登记数据库，可随时找回）

规则：
  1. move_to_trash(): 把文件/目录移入垃圾箱并在 trash_items 表登记（删除动作的统一入口）
  2. restore():       按 id 恢复到原路径（目标被占用时自动加后缀，绝不覆盖现有文件）
  3. purge():         强制删除（用户明确说"强制删除/彻底删除"才调用），真删并清掉登记
  4. auto_cleanup():  超过 TRASH_RETENTION_DAYS（默认30天）的条目自动真删（低频后台执行）

目录结构：system/trash/YYYYMMDD/<序号>_<原名>
数据库表：trash_items（见 db.py _init_db_inner）
"""
import os
import time
import shutil
import re
import sqlite3

from util_log import get_logger

log = get_logger('trash')

TOOL_NAME = 'trash'

# 垃圾箱根目录：system/trash（遵守 docs/文件位置规范.md，过程产物不进项目根目录）
TRASH_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         'system', 'trash')

# 默认保留天数：超过后 auto_cleanup 自动真删
TRASH_RETENTION_DAYS = 30


def _now_ms():
    return int(time.time() * 1000)


def _safe_rollback(conn):
    """回滚失败只记日志不上抛：回收站各操作此处都在「向上抛业务原异常」的清理路径里，
    再上抛回滚异常会掩盖真因；但回滚失败意味着连接可能已失效/事务卡死，
    必须留痕否则后续 mystery 故障无从追查（原实现静默吞掉，2026-12-05 补日志）。"""
    try:
        conn.rollback()
    except sqlite3.Error as e:
        log.warning('trash 回滚失败（连接可能已失效，原异常照常上抛）: %s', e)


# 【分库修复 2026-11-23】删除自有建表逻辑 _ensure_db_table()：trash_items 表统一由
# db.py 体系（_init_table_common）建在 apps 库并随启动清扫归位（SPLIT_DBS.md）。
# 旧逻辑直连 config.DB_PATH（=chat 库）CREATE IF NOT EXISTS，会在 chat 库反复造出
# 影子表，导致运行期读写与 apps 库真表(454行)脱节。本模块所有连接改走 db.get_db()。


def trash_path():
    """返回垃圾箱根目录（确保存在）"""
    os.makedirs(TRASH_DIR, exist_ok=True)
    return TRASH_DIR


def _unique_dst(directory, name):
    """目录内取名不冲突：name -> name(2) -> name(3)..."""
    dst = os.path.join(directory, name)
    if not os.path.exists(dst):
        return dst
    base, ext = os.path.splitext(name)
    i = 2
    while True:
        dst = os.path.join(directory, '%s(%d)%s' % (base, i, ext))
        if not os.path.exists(dst):
            return dst
        i += 1


def _dir_size(path):
    total = 0
    if os.path.isfile(path):
        try:
            return os.path.getsize(path)
        except OSError:
            return 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def _same_tree(a, b):
    """判断 a 是否在 b 目录树内。跨盘符时 commonpath 会抛 ValueError，按不在树内处理。"""
    try:
        return os.path.commonpath([a, b]) == b
    except ValueError:
        return False


def move_to_trash(path, source='unknown', conn=None):
    """把文件/目录移入垃圾箱并登记。返回登记记录 dict；失败抛异常。

    path:        要删除的原始路径
    source:      来源标识，如 'fs_ops' / 'project_record' / 'chat_delete'
    conn:        可传入外部 sqlite 连接（事务一致性）；不传则自开自管
    """
    src = os.path.realpath(path)
    if not os.path.exists(src):
        raise FileNotFoundError('目标不存在: ' + src)

    # 防套娃：禁止把垃圾箱内部内容/垃圾箱自身再移入垃圾箱，
    # 否则旧版本目录里的 trash 会被层层复制，体积指数级膨胀。
    _tp_root = os.path.realpath(trash_path())
    if src == _tp_root or _same_tree(src, _tp_root):
        # src 在 trash 内部（或就是 trash 本身）：直接真删，不入箱登记。
        # 注意：删除失败必须抛出而非静默，否则会"假成功"（历史教训：.git 只读对象删不掉）
        errs = []
        if os.path.isdir(src):
            shutil.rmtree(src, onerror=lambda e: errs.append(e))
        else:
            try:
                os.remove(src)
            except OSError as e:
                errs.append(e)
        if errs:
            raise OSError('trash 内部真删失败(%d项): %s | 首个错误: %s'
                          % (len(errs), src, errs[0]))
        return {'id': None, 'orig_path': src, 'trash_path': src,
                'name': os.path.basename(src), 'size': 0, 'is_dir': os.path.isdir(src),
                'deleted_at': _now_ms(), 'expires_at': _now_ms(),
                'source': source or 'trash_internal_purge'}

    own = conn is None
    if own:
        # 【分库修复 2026-11-23】改走 db.get_db()：ATTACH 全分库后裸表名 trash_items
        # 自动落 apps 库（row_factory=Row 已由 get_db 设置）。线程本地池化连接：
        # own 分支只 commit 不 close；出错显式 rollback（替代旧 close 的隐式回滚）。
        from db import get_db
        conn = get_db()
        conn.row_factory = sqlite3.Row
    try:
        day = time.strftime('%Y%m%d')
        day_dir = os.path.join(trash_path(), day)
        os.makedirs(day_dir, exist_ok=True)
        tpath = _unique_dst(day_dir, os.path.basename(src) or 'unnamed')

        # 同盘 rename 秒完成；跨盘 fallback copy+rm。
        # 【孤儿盲区修复 2026-11-30】copytree 中途失败（典型：磁盘满）会留下半成品目录，
        # 既有 except 直接吞掉异常向上抛、半成品 tpath 留在垃圾箱却无 DB 登记——
        # auto_cleanup 只按 trash_items 表清理，孤儿将永生（历史事故：20261130/unnamed 52GB）。
        try:
            shutil.move(src, tpath)
        except (OSError, shutil.Error):
            if os.path.isdir(src):
                try:
                    shutil.copytree(src, tpath)
                    shutil.rmtree(src, ignore_errors=True)
                except Exception:
                    # 半成品必须就地清掉，防止孤儿目录永生吃满磁盘
                    try:
                        shutil.rmtree(tpath, ignore_errors=True)
                    except OSError as e:
                        # 尽力而为的清理：清不掉就留痕（孤儿目录需人工处理），原异常照常上抛
                        log.warning('trash 半成品目录清理失败 %s: %s', tpath, e)
                    raise
            else:
                try:
                    shutil.copy2(src, tpath)
                    os.remove(src)
                except Exception:
                    try:
                        if os.path.exists(tpath):
                            os.remove(tpath)
                    except OSError as e:
                        # 尽力而为的清理：清不掉就留痕（半成品文件需人工处理），原异常照常上抛
                        log.warning('trash 半成品文件清理失败 %s: %s', tpath, e)
                    raise

        size = _dir_size(tpath)
        is_dir = 1 if os.path.isdir(tpath) else 0
        now = _now_ms()
        expires = now + TRASH_RETENTION_DAYS * 86400 * 1000
        cur = conn.execute(
            '''INSERT INTO trash_items
               (orig_path, trash_path, name, size, is_dir, deleted_at, expires_at, source, restored)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)''',
            [src, tpath, os.path.basename(tpath), size, is_dir, now, expires, source])
        item_id = cur.lastrowid
        if own:
            conn.commit()
        return {'id': item_id, 'orig_path': src, 'trash_path': tpath,
                'name': os.path.basename(tpath), 'size': size,
                'is_dir': bool(is_dir), 'deleted_at': now,
                'expires_at': expires, 'source': source}
    except Exception:
        if own:
            _safe_rollback(conn)
        raise


def restore(item_id, conn=None):
    """按 id 从垃圾箱恢复到原路径。返回 dict；垃圾箱物理文件已丢失时抛 FileNotFoundError。"""
    own = conn is None
    if own:
        # 【分库修复 2026-11-23】同 move_to_trash：改走 db.get_db() 落 apps 库真表
        from db import get_db
        conn = get_db()
        conn.row_factory = sqlite3.Row
    try:
        row = conn.execute('SELECT * FROM trash_items WHERE id=?', [item_id]).fetchone()
        if row is None:
            raise KeyError('垃圾箱无此记录 id=%s' % item_id)
        tpath = row['trash_path']
        if not os.path.exists(tpath):
            raise FileNotFoundError('垃圾箱文件已不存在(可能已被清理): ' + tpath)
        orig = row['orig_path']
        parent = os.path.dirname(orig)
        os.makedirs(parent, exist_ok=True)
        dst = orig
        if os.path.exists(dst):
            # 原位已被新文件占用：恢复到旁边，绝不覆盖
            dst = _unique_dst(parent, row['name'] or os.path.basename(tpath))
        shutil.move(tpath, dst)
        conn.execute('UPDATE trash_items SET restored=1, trash_path=? WHERE id=?', [dst, item_id])
        if own:
            conn.commit()
        return {'id': item_id, 'restored_to': dst}
    except Exception:
        if own:
            _safe_rollback(conn)
        raise


def purge(item_id, conn=None):
    """强制彻底删除（真删）。用户明确要求"强制删除/彻底删除"时才调用。"""
    own = conn is None
    if own:
        # 【分库修复 2026-11-23】同 move_to_trash：改走 db.get_db() 落 apps 库真表
        from db import get_db
        conn = get_db()
        conn.row_factory = sqlite3.Row
    try:
        row = conn.execute('SELECT * FROM trash_items WHERE id=?', [item_id]).fetchone()
        if row is None:
            raise KeyError('垃圾箱无此记录 id=%s' % item_id)
        tpath = row['trash_path']
        if os.path.isdir(tpath):
            shutil.rmtree(tpath, ignore_errors=True)
        elif os.path.exists(tpath):
            try:
                os.remove(tpath)
            except OSError:
                pass
        conn.execute('DELETE FROM trash_items WHERE id=?', [item_id])
        if own:
            conn.commit()
        return {'id': item_id, 'purged': True, 'path': tpath}
    except Exception:
        if own:
            _safe_rollback(conn)
        raise


def list_items(include_restored=False, conn=None):
    """列出垃圾箱条目（恢复过的默认不显示）"""
    own = conn is None
    if own:
        # 【分库修复 2026-11-23】同 move_to_trash：改走 db.get_db() 落 apps 库真表
        from db import get_db
        conn = get_db()
        conn.row_factory = sqlite3.Row
    try:
        sql = 'SELECT * FROM trash_items'
        if not include_restored:
            sql += ' WHERE restored=0'
        sql += ' ORDER BY deleted_at DESC'
        rows = conn.execute(sql).fetchall()
        return [dict(r) for r in rows]
    except Exception:
        if own:
            _safe_rollback(conn)
        raise


def auto_cleanup(now=None):
    """清理超过保留期的垃圾箱条目。返回 {'purged': n, 'errors': [...]}。
    由 server 启动线程/定期任务低频调用，每次自己开短连接。"""
    if now is None:
        now = _now_ms()
    purged, errors = 0, []
    try:
        # 【分库修复 2026-11-23】同 move_to_trash：改走 db.get_db() 落 apps 库真表
        from db import get_db
        conn = get_db()
        conn.row_factory = sqlite3.Row
    except Exception as e:
        return {'purged': 0, 'errors': ['打开数据库失败: ' + str(e)]}
    try:
        rows = conn.execute(
            'SELECT id, trash_path FROM trash_items WHERE restored=0 AND expires_at<=?',
            [now]).fetchall()
        for r in rows:
            tpath = r['trash_path']
            try:
                if os.path.isdir(tpath):
                    shutil.rmtree(tpath, ignore_errors=True)
                elif os.path.exists(tpath):
                    os.remove(tpath)
                conn.execute('DELETE FROM trash_items WHERE id=?', [r['id']])
                purged += 1
            except Exception as e:
                errors.append('id=%s: %s' % (r['id'], e))
        conn.commit()
    except Exception as e:
        errors.append(str(e))
        _safe_rollback(conn)
    # get_db() 返回线程本地池化连接：不 close（与全站连接池约定一致）
    # 顺手清空的日期目录
    try:
        for d in os.listdir(trash_path()):
            full = os.path.join(trash_path(), d)
            if os.path.isdir(full) and not os.listdir(full):
                os.rmdir(full)
    except OSError:
        pass
    # 【孤儿盲区修复 2026-11-30】扫描未登记的孤儿目录/文件：
    # move_to_trash 的 copytree 中途失败（磁盘满等）会留下无 DB 登记的半成品，
    # 上面的 expires_at 清理永远覆盖不到它们。按目录名日期超龄即真删，
    # 兜底（目录名无日期/日期目录本身）按目录 mtime 超龄判断。孤儿保留期与正常条目一致。
    orphans = 0
    try:
        _tp_root = trash_path()
        for d in os.listdir(_tp_root):
            full = os.path.join(_tp_root, d)
            if not os.path.isdir(full):
                # 根下的散落文件（intercept.log 等运行日志除外）：按 mtime 超龄清
                if d in ('intercept.log',):
                    continue
                try:
                    if now - os.path.getmtime(full) > TRASH_RETENTION_DAYS * 86400 * 1000:
                        os.remove(full)
                        orphans += 1
                except OSError:
                    pass
                continue
            # 目录名含日期（YYYYMMDD）→ 按目录日期判断是否整目录超龄
            m = re.match(r'^(\d{8})$', d)
            if m:
                try:
                    dir_age_days = (time.mktime(time.strptime(m.group(1), '%Y%m%d'))
                                    and (now / 1000 - time.mktime(time.strptime(m.group(1), '%Y%m%d'))) / 86400)
                except Exception:
                    dir_age_days = None
                if dir_age_days is not None and dir_age_days > TRASH_RETENTION_DAYS:
                    try:
                        shutil.rmtree(full, ignore_errors=True)
                        orphans += 1
                    except Exception:
                        pass
                    continue
                # 当天/未超龄的日期目录：扫内部子项（unnamed 半成品等无登记条目）
                orphans += _purge_orphans_in(full, now)
            else:
                # 无日期命名的异常目录（如 unnamed）：按 mtime 超龄整删
                try:
                    if now - os.path.getmtime(full) > TRASH_RETENTION_DAYS * 86400 * 1000:
                        shutil.rmtree(full, ignore_errors=True)
                        orphans += 1
                except OSError:
                    pass
    except Exception as _oe:
        errors.append('orphan_scan: ' + str(_oe))
    return {'purged': purged + orphans, 'errors': errors}


def _purge_orphans_in(day_dir, now_ms):
    """清 day_dir 内未登记的孤儿子项：DB 已登记的 trash_path 保留，其余按 mtime 超龄真删。
    返回清理数。保守策略：登记表里出现的任何路径一律不动。"""
    orphans = 0
    registered = set()
    try:
        from db import get_db
        conn = get_db()
        for r in conn.execute('SELECT trash_path FROM trash_items').fetchall():
            v = r[0] if isinstance(r, (tuple, list)) else r['trash_path']
            if v:
                # normcase：Windows 大小写/斜杠归一，防登记路径大小写差异导致保护失效
                registered.add(os.path.normcase(os.path.normpath(os.path.abspath(v))))
    except Exception:
        return 0  # 查不到登记表时宁可不清，绝不误删已登记条目
    try:
        for name in os.listdir(day_dir):
            full = os.path.normcase(os.path.normpath(os.path.abspath(os.path.join(day_dir, name))))
            if full in registered:
                continue
            try:
                if now_ms - os.path.getmtime(full) > TRASH_RETENTION_DAYS * 86400 * 1000:
                    if os.path.isdir(full):
                        shutil.rmtree(full, ignore_errors=True)
                    else:
                        os.remove(full)
                    orphans += 1
            except OSError:
                pass
    except OSError:
        pass
    return orphans
