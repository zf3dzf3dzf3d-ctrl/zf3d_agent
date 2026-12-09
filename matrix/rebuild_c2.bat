@echo off
chcp 65001 >nul
set P=E:\朱峰智能体无限\朱峰社区智能体无限_6.1.0\python\python.exe
set I=E:\朱峰智能体无限\朱峰智能体无限_6.2.0\matrix\ingest_v2.py
%P% -X utf8 -m py_compile E:\朱峰智能体无限\朱峰智能体无限_6.2.0\matrix\paper.py E:\朱峰智能体无限\朱峰智能体无限_6.2.0\matrix\skill_lib.py
if errorlevel 1 exit /b 1
echo ATOMIC_OK
%P% -X utf8 %I% --mode exp --run v2_feed_c2
if errorlevel 1 exit /b 1
%P% -X utf8 %I% --mode dialog --run v2_feed_c2
if errorlevel 1 exit /b 1
%P% -X utf8 %I% --mode intent --run v2_feed_c2
if errorlevel 1 exit /b 1
%P% -X utf8 %I% --mode bug --run v2_feed_c2
if errorlevel 1 exit /b 1
%P% -X utf8 %I% --mode dialog2 --run v2_feed_c2
if errorlevel 1 exit /b 1
%P% -X utf8 %I% --mode mem --run v2_feed_c2
if errorlevel 1 exit /b 1
%P% -X utf8 %I% --mode llm --run v2_feed_c2
if errorlevel 1 exit /b 1
echo ALL_SEVEN_DONE
