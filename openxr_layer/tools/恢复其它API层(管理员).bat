@echo off
chcp 936 >nul
setlocal
net session >nul 2>&1
if errorlevel 1 (
    echo 这个脚本需要管理员权限。
    echo 请右键本文件，选择「以管理员身份运行」。
    pause
    exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0other_layers.ps1" -Action restore
pause
