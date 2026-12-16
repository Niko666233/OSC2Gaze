@echo off
setlocal EnableExtensions
chcp 936 >nul
rem ============================================================
rem  OSC2Gaze OpenXR API 层注册（写入 HKLM，需要管理员）
rem
rem  为什么是 HKLM：以管理员身份运行的 OpenXR 应用只读 HKLM 的
rem  Implicit 层，HKCU 里的层对它等于不存在。
rem  为什么排第一个：Windows 隐式层的顺序 = 注册表值的写入顺序，
rem  先写的离应用更近；放最上面，其它读眼追数据的层才会先经过本层。
rem ============================================================
echo 正在注册 OpenXR API 层（会弹 UAC 提示）...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0layer_registry.ps1" -Action register -Manifest "%~dp0openxr_layer.json"
if errorlevel 1 (
    echo [失败] 注册未完成。可手动右键“以管理员身份运行”本脚本。
    if not defined OSC2GAZE_NOPAUSE pause
    exit /b 1
)
if not defined OSC2GAZE_NOPAUSE pause
exit /b 0
