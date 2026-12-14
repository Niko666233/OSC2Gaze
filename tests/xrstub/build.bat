@echo off
rem Build the local stub OpenXR runtime + probe apps (MSVC x64). ASCII only on purpose.
setlocal
cd /d "%~dp0"
call "C:\Program Files\Microsoft Visual Studio\18\Community\VC\Auxiliary\Build\vcvars64.bat" >nul
if errorlevel 1 (
    echo [build] vcvars64 not found
    exit /b 1
)

echo [build] xrstub.dll
cl /nologo /LD /MT /std:c++17 /O2 /EHsc /utf-8 /D_CRT_SECURE_NO_WARNINGS /I..\..\third_party\openxr runtime_stub.cpp /Fe:xrstub.dll /Fo:xrstub.obj
if errorlevel 1 exit /b 1

echo [build] xr_probe.exe
cl /nologo /MT /std:c++17 /O2 /EHsc /utf-8 /D_CRT_SECURE_NO_WARNINGS /I..\..\third_party\openxr xr_probe.cpp /Fe:xr_probe.exe /Fo:xr_probe.obj /link d3d11.lib
if errorlevel 1 exit /b 1

echo [build] fake_loader.exe
cl /nologo /MT /std:c++17 /O2 /EHsc /utf-8 /D_CRT_SECURE_NO_WARNINGS /I..\..\third_party\openxr fake_loader.cpp /Fe:fake_loader.exe /Fo:fake_loader.obj /link d3d11.lib
if errorlevel 1 exit /b 1

if exist xrstub.lib del /q xrstub.lib
if exist xrstub.exp del /q xrstub.exp
echo [build] OK
exit /b 0
