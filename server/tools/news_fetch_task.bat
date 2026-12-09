@echo off
rem 2026-12-01 bravo (topic bravo#1 python-path unification): this file used to
rem hardcode the OLD install dir (6.0.0). Now uses %~dp0 relative paths, same
rem style as check_all.bat. NOTE: keep this file pure-ASCII without chcp --
rem chcp 65001 + non-ASCII comments causes cmd batch parser pointer misalignment
rem (a comment fragment like "l.bat" got executed as a command, verified today).
cd /d "%~dp0"
set "PY=%~dp0..\..\python\python.exe"
"%PY%" -X utf8 "%~dp0news_fetch_rss.py" > "%~dp0..\logs\news_fetch_last.log" 2>&1
