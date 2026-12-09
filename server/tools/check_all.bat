@echo off
chcp 65001 >nul
rem check_all.bat — 提交前统一护栏检查（分层 + 禁exec + 提示词单源）
rem 用 %~dp0 相对定位，避免中文路径经 set 硬编码后在 cmd 代码页下乱码
cd /d "%~dp0"
set "PY=%~dp0..\..\python\python.exe"
rem 2026-12-02 锐评P0 bravo#7：热更一致性自检（非阻断——退出码只提醒不拦提交；⚠清单强制过目，改 .py 须重启 server 才生效）。放链首：静态闸 fail-fast 红灯时链尾提醒不可达，提醒类必须最先跑
"%PY%" check_hot_reload.py || echo [check_all] ⚠ 上方为热更一致性提醒（NEED_RESTART/进程探测失败），完成消息必须声明运行时是否已生效，此处不阻断提交。
rem 2026-12-02 锐评P1 bravo#8：散落备份盘点（非阻断——--list 退出码1仅提醒，收池/gc 一键命令留用户拍板）
"%PY%" bak_pool.py --list || echo [check_all] ⚠ 上方为散落备份清单（收池: %PY% bak_pool.py --collect --yes｜到期清理: %PY% bak_pool.py --gc --days 7 --yes｜回滚: --rollback --yes），此处不阻断提交。
"%PY%" check_layering.py || goto :fail
"%PY%" check_no_exec.py || goto :fail
"%PY%" check_prompt_sync.py || goto :fail
rem 2026-11-29 锐评#9：护栏挂上最小冒烟测试集（导入全模块+路由注册表+无密钥断言+AST 解包防线）
"%PY%" "..\tests\smoke_test.py" || goto :fail
"%PY%" "..\tests\test_no_bare_unpack_none.py" || goto :fail
rem 2026-11-29 锐评C1（第4条AST护栏）：裸 except:pass 黑洞——拦新增静默吞异常，存量白名单渐进清
"%PY%" check_bare_except.py || goto :fail
rem 2026-12-01 bravo 值守v2：白名单指纹键机制回归（漂移免疫/序号区分/内容敏感）
"%PY%" "..\tests\test_bare_except_fingerprint.py" || goto :fail
rem 2026-12-02 值守轮2 alpha（锐评A3）：前端调试残留护栏——console.log/debug + 裸 debugger 拦新增，存量基线渐进清
"%PY%" check_frontend_debug.py || goto :fail
rem 2026-12-02 值守轮2 alpha：前端调试护栏夹具回归（新增拦截/基线豁免/指纹漂移免疫/--defend 防呆）
"%PY%" "..\tests\test_frontend_debug_fixture.py" || goto :fail
echo [check_all] 全部护栏+冒烟测试通过。
exit /b 0
:fail
echo [check_all] 护栏检查未通过，禁止提交。
exit /b 1
