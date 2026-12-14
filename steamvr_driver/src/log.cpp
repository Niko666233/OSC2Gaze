/* ============================================================================
 *  OSC2Gaze - SteamVR eye-gaze shim driver
 *  log.cpp - %LOCALAPPDATA%\OSC2Gaze\steamvr_driver.log
 * ==========================================================================*/
#include "log.h"

#include <openvr_driver.h>

#include <windows.h>

#include <mutex>
#include <stdio.h>
#include <string.h>

namespace osc2gaze {

namespace {

std::mutex g_mutex;
FILE* g_file = nullptr;
vr::IVRDriverLog* g_mirror = nullptr;
bool g_inMirror = false;
char g_path[MAX_PATH] = "";

} // namespace

void LogOpen(bool truncate)
{
    std::lock_guard<std::mutex> lock(g_mutex);

    if (g_file) {
        fclose(g_file);
        g_file = nullptr;
    }

    char lad[MAX_PATH] = "";
    if (!GetEnvironmentVariableA("LOCALAPPDATA", lad, MAX_PATH) || !lad[0])
        return; // 日志失败不影响功能

    char dir[MAX_PATH] = "";
    if (_snprintf_s(dir, sizeof(dir), _TRUNCATE, "%s\\OSC2Gaze", lad) <= 0)
        return;
    CreateDirectoryA(dir, nullptr); // 已存在时无害

    char path[MAX_PATH] = "";
    if (_snprintf_s(path, sizeof(path), _TRUNCATE, "%s\\steamvr_driver.log", dir) <= 0)
        return;

    FILE* f = nullptr;
    if (fopen_s(&f, path, truncate ? "w" : "a") != 0 || !f)
        return; // 打不开就静默放弃

    g_file = f;
    strncpy_s(g_path, path, _TRUNCATE);
}

void LogSetMirror(vr::IVRDriverLog* mirror)
{
    std::lock_guard<std::mutex> lock(g_mutex);
    g_mirror = mirror;
}

void LogClose()
{
    std::lock_guard<std::mutex> lock(g_mutex);
    if (g_file) {
        fclose(g_file);
        g_file = nullptr;
    }
    g_mirror = nullptr;
    g_path[0] = '\0';
}

void LogLine(const char* fmt, ...)
{
    if (!fmt)
        return;

    char msg[1024];
    va_list ap;
    va_start(ap, fmt);
    _vsnprintf_s(msg, sizeof(msg), _TRUNCATE, fmt, ap);
    va_end(ap);

    SYSTEMTIME st;
    GetLocalTime(&st);

    char line[1200];
    _snprintf_s(line, sizeof(line), _TRUNCATE,
                "[%04u-%02u-%02u %02u:%02u:%02u.%03u] [%lu] [OSC2Gaze] %s",
                st.wYear, st.wMonth, st.wDay, st.wHour, st.wMinute, st.wSecond,
                st.wMilliseconds, GetCurrentThreadId(), msg);

    std::lock_guard<std::mutex> lock(g_mutex);

    if (g_file) {
        fputs(line, g_file);
        fputc('\n', g_file);
        fflush(g_file); // 每行 flush，崩溃前也能留下现场
    }

    if (g_mirror && !g_inMirror) {
        g_inMirror = true;
        g_mirror->Log(line); // 同时出现在 %LOCALAPPDATA%\openvr\vrserver.txt
        g_inMirror = false;
    }
}

} // namespace osc2gaze
