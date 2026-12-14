@echo off
chcp 936 >nul
cd /d "%~dp0"

rem 优先用无控制台的 pyw/pythonw，找不到就退回 py/python（会带一个命令行窗口）
where pyw >nul 2>nul
if %errorlevel%==0 (
    start "" pyw "%~dp0run.py"
    exit /b 0
)
where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw "%~dp0run.py"
    exit /b 0
)
where py >nul 2>nul
if %errorlevel%==0 (
    py "%~dp0run.py"
    exit /b %errorlevel%
)
where python >nul 2>nul
if %errorlevel%==0 (
    python "%~dp0run.py"
    exit /b %errorlevel%
)

echo 没找到 Python。请先安装 Python 3.10+（安装时勾选 Add python.exe to PATH）。
pause
