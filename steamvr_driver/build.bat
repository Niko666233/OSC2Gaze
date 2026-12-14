@echo off
rem ============================================================
rem  OSC2Gaze SteamVR driver - build script (MSVC x64)
rem  run from anywhere:  cmd /c steamvr_driver\build.bat
rem ============================================================
setlocal
cd /d "%~dp0"

call "C:\Program Files\Microsoft Visual Studio\18\Community\VC\Auxiliary\Build\vcvars64.bat" >nul
if errorlevel 1 (
    echo [build] ERROR: vcvars64.bat failed - MSVC x64 environment unavailable.
    exit /b 1
)

if not exist bin\win64 mkdir bin\win64
if not exist obj mkdir obj

echo [build] compiling bin\win64\driver_osc2gaze.dll ...
cl /nologo /LD /std:c++17 /utf-8 /O2 /EHsc /D_CRT_SECURE_NO_WARNINGS /DNDEBUG ^
   /I..\third_party\openvr ^
   src\*.cpp ^
   /Fo:obj\ ^
   /link /OUT:bin\win64\driver_osc2gaze.dll /IMPLIB:obj\driver.lib /DEF:exports.def
if errorlevel 1 (
    echo [build] ERROR: driver_osc2gaze.dll build failed.
    exit /b 1
)

echo [build] compiling bin\shmdump.exe ...
cl /nologo /std:c++17 /utf-8 /O2 /EHsc /D_CRT_SECURE_NO_WARNINGS /DNDEBUG ^
   tools\shmdump.cpp ^
   /Fo:obj\shmdump.obj ^
   /Fe:bin\shmdump.exe ^
   /link /OUT:bin\shmdump.exe
if errorlevel 1 (
    echo [build] ERROR: shmdump.exe build failed.
    exit /b 1
)

echo [build] OK:
echo   bin\win64\driver_osc2gaze.dll
echo   bin\shmdump.exe
endlocal
exit /b 0
