#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Timestamped source-file backups with bounded retention.

【fix2#112 2026-12-04 delta车道】备份不再落源文件同目录（污染工作区，审计#112），
统一移入系统临时目录 %TEMP%/zf-trash/backups/（保留审计可见性，不入 git 工作区）。
prune 按「同一源文件名」在新目录内保留最近 N 份。
"""

from datetime import datetime
from pathlib import Path
import os
import shutil

MAX_BACKUPS_PER_FILE = 5


def _backup_dir():
    base = os.environ.get('TEMP') or os.environ.get('TMP') or '.'
    d = Path(base) / 'zf-trash' / 'backups'
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        d = Path('.')
    return d


def create_backup(path, max_backups=MAX_BACKUPS_PER_FILE):
    """Copy *path* to a unique .bak timestamp file (in %TEMP%/zf-trash/backups) and prune."""
    source = Path(path)
    if not source.is_file():
        return None
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    backup = _backup_dir() / f'{source.name}.bak.{timestamp}'
    try:
        shutil.copy2(source, backup)
    except OSError:
        return None
    prune_backups(source, max_backups)
    return str(backup)


def prune_backups(path, max_backups=MAX_BACKUPS_PER_FILE):
    """Keep the newest backups (per source filename) in the backup dir."""
    source = Path(path)
    backups = sorted(
        (c for c in _backup_dir().glob(f'{source.name}.bak*') if c.is_file()),
        key=lambda c: c.stat().st_mtime,
        reverse=True,
    )
    for obsolete in backups[max_backups:]:
        try:
            obsolete.unlink()
        except OSError:
            pass
