@echo off
rem ============================================================
rem  OSC2Gaze OpenXR API 层注册脚本（HKCU，无需管理员）
rem
rem  必须是 Implicit 层：Explicit 只有应用按名字主动请求才会加载，
rem  而没有任何应用会请求本层，注册到 Explicit 等于没装。
rem ============================================================
setlocal EnableExtensions
chcp 936 >nul

set "JSON=%~dp0openxr_layer.json"
set "DLL=%~dp0bin\OSC2GazeLayer.dll"
set "KEY=HKCU\Software\Khronos\OpenXR\1\ApiLayers\Implicit"

if not exist "%JSON%" (
    echo [错误] 找不到清单文件：%JSON%
    exit /b 1
)
if not exist "%DLL%" (
    echo [错误] 找不到 %DLL%
    echo        请先在本目录运行 build.bat 编译 API 层。
    exit /b 1
)

reg add "%KEY%" /v "%JSON%" /t REG_DWORD /d 0 /f >nul 2>&1
if errorlevel 1 (
    echo [错误] 注册失败（写 HKCU 注册表被拒绝）。
    echo        可手动执行：
    echo        reg add "%KEY%" /v "%JSON%" /t REG_DWORD /d 0 /f
    exit /b 1
)

echo [完成] 已注册 Implicit OpenXR API 层（值为 0 = 启用）：
echo        %JSON%
echo 重新启动 OpenXR 应用后生效。临时禁用：设置环境变量 DISABLE_XR_API_LAYER_OSC2GAZE=1
exit /b 0
