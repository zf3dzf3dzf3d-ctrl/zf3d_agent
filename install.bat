@echo off
REM =============================================================================
REM ZF3D Agent ∞ - Windows CMD fallback installer
REM 老系统无 PowerShell 5.1 或执行策略被组策略锁死时的兜底：转发 install.ps1。
REM PowerShell 在位时优先原生执行；探测失败则给出明确的手动指引。
REM =============================================================================
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

REM ---- PowerShell 探测（XP 时代无 powershell 的极端场景直接指引）----
where powershell >nul 2>&1
if errorlevel 1 (
    echo [error] 本系统无 PowerShell，无法自动安装。请手动执行：
    echo   1. 安装 Python 3.11+ : winget install Python.Python.3.12
    echo      （或 https://www.python.org/downloads/ 勾选 Add to PATH）
    echo   2. python -m venv .venv
    echo   3. .venv\Scripts\python -m pip install --require-hashes -r server\requirements.lock
    echo   4. .venv\Scripts\python server\doctor.py
    echo   5. .start_web_agent.bat 启动
    exit /b 1
)

REM ---- 转发 install.ps1（透传 Uninstall 参数；Bypass 绕执行策略，对齐 uv 官方安装命令）----
if /i "%~1"=="--uninstall" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "install.ps1" -Uninstall
) else (
    powershell -NoProfile -ExecutionPolicy Bypass -File "install.ps1" %*
)
set "RC=%ERRORLEVEL%"

REM ---- 执行策略被组策略锁死（0xC1 / Component found not registered 等特征）时的兜底指引 ----
if not "%RC%"=="0" (
    echo.
    echo [warn] PowerShell 安装器退出码 %RC%。若因组策略禁止脚本执行，可改用：
    echo   powershell -NoProfile -ExecutionPolicy Bypass -File install.ps1
    echo 或手动五步（见上）。
)
exit /b %RC%
