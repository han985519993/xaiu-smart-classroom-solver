@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem 优先使用 py 启动器（Windows 官方推荐），否则回退到 PATH 里的 python。
set "PY=python"
where py >nul 2>nul
if not errorlevel 1 set "PY=py -3"

%PY% main.py %*
if errorlevel 1 echo.
if errorlevel 1 echo 运行结束，返回码 %errorlevel%。若提示缺少模块，请先执行：%PY% -m pip install -r requirements.txt
pause
