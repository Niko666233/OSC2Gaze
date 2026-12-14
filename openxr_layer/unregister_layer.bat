@echo off
rem ============================================================
rem  OSC2Gaze OpenXR API 层注销脚本
rem  即使键/值本来就不存在，也按成功处理（幂等）。
rem ============================================================
setlocal EnableExtensions
chcp 936 >nul

set "JSON=%~dp0openxr_layer.json"
set "KEY=HKCU\Software\Khronos\OpenXR\1\ApiLayers\Implicit"

reg query "%KEY%" /v "%JSON%" >nul 2>&1
if errorlevel 1 (
    echo [跳过] 未注册：%JSON%
    exit /b 0
)

reg delete "%KEY%" /v "%JSON%" /f >nul 2>&1
if errorlevel 1 (
    echo [错误] 删除失败，可手动执行：
    echo        reg delete "%KEY%" /v "%JSON%" /f
    exit /b 1
)

echo [完成] 已注销 Implicit OpenXR API 层：
echo        %JSON%
exit /b 0
