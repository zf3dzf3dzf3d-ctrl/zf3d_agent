@echo off
rem 2026-12-01 bravo (topic bravo#1 python-path unification): %~dp0 relative
rem paths, same style as news_fetch_task.bat / check_all.bat. Keep pure-ASCII,
rem no chcp (see news_fetch_task.bat header for the parser misalignment trap).
cd /d "%~dp0"
set "PY=%~dp0..\..\python\python.exe"
"%PY%" "%~dp0port_patrol.py"
