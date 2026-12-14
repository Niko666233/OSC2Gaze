@echo off
rem ============================================================
rem  OSC2Gaze SteamVR 驱动注销脚本
rem  自动定位 vrpathreg.exe 并执行: vrpathreg removedriver <本目录>
rem ============================================================
setlocal EnableExtensions
chcp 65001 >nul
set "VRPATHREG="

rem -- 1) 注册表: HKLM\SOFTWARE\WOW6432Node\Valve\Steam\InstallPath
for /f "tokens=1,2,*" %%A in ('reg query "HKLM\SOFTWARE\WOW6432Node\Valve\Steam" /v InstallPath 2^>nul') do (
    if /i "%%A"=="InstallPath" if exist "%%C\steamapps\common\SteamVR\bin\win64\vrpathreg.exe" (
        set "VRPATHREG=%%C\steamapps\common\SteamVR\bin\win64\vrpathreg.exe"
    )
)

rem -- 2) %%ProgramFiles(x86)%%\Steam
if not defined VRPATHREG if exist "%ProgramFiles(x86)%\Steam\steamapps\common\SteamVR\bin\win64\vrpathreg.exe" (
    set "VRPATHREG=%ProgramFiles(x86)%\Steam\steamapps\common\SteamVR\bin\win64\vrpathreg.exe"
)

rem -- 3) 常见盘符的 Steam / SteamLibrary 目录
for %%D in (C D E F G H) do (
    if not defined VRPATHREG if exist "%%D:\Steam\steamapps\common\SteamVR\bin\win64\vrpathreg.exe" (
        set "VRPATHREG=%%D:\Steam\steamapps\common\SteamVR\bin\win64\vrpathreg.exe"
    )
    if not defined VRPATHREG if exist "%%D:\SteamLibrary\steamapps\common\SteamVR\bin\win64\vrpathreg.exe" (
        set "VRPATHREG=%%D:\SteamLibrary\steamapps\common\SteamVR\bin\win64\vrpathreg.exe"
    )
)

if not defined VRPATHREG (
    echo [错误] 未找到 vrpathreg.exe。
    echo        请先安装 SteamVR，或手动指定路径执行:
    echo        "<SteamVR>\bin\win64\vrpathreg.exe" adddriver "%~dp0."
    exit /b 1
)

echo 使用 vrpathreg: "%VRPATHREG%"
"%VRPATHREG%" removedriver "%~dp0."
if errorlevel 1 (
    echo [错误] 驱动移除失败（removedriver 退出码 %errorlevel%）。
    echo        可尝试以管理员身份重新运行本脚本。
    exit /b 1
)

echo [完成] 已移除驱动注册: %~dp0.
echo 请完全退出并重启 SteamVR 后生效。
endlocal
exit /b 0
