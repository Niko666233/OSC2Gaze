@echo off
setlocal EnableExtensions
chcp 936 >nul
rem ============================================================
rem  OSC2Gaze OpenXR API 层注销（HKLM 与 HKCU 都清，幂等）
rem ============================================================
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0layer_registry.ps1" -Action unregister -Manifest "%~dp0openxr_layer.json"
if errorlevel 1 (
    echo [失败] 注销未完成。可手动右键“以管理员身份运行”本脚本。
    if not defined OSC2GAZE_NOPAUSE pause
    exit /b 1
)
if not defined OSC2GAZE_NOPAUSE pause
exit /b 0
