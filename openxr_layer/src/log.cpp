#include "log.h"

#include <windows.h>
#include <cstdio>
#include <atomic>
#include <mutex>

namespace osc2gaze {
namespace {

std::mutex g_mutex;
FILE* g_file = nullptr;
std::atomic<bool> g_tried{false};
std::atomic<bool> g_enabled{false};

} // namespace

void LogInit()
{
    if (g_tried.exchange(true)) {
        return;
    }

    /* Any failure here just leaves logging disabled. */
    try {
        char path[MAX_PATH];
        const UINT n = GetEnvironmentVariableA("LOCALAPPDATA", path, MAX_PATH);
        if (n == 0 || n >= MAX_PATH) {
            return;
        }

        char dir[MAX_PATH];
        if (_snprintf_s(dir, sizeof(dir), _TRUNCATE, "%s\\OSC2Gaze", path) < 0) {
            return;
        }
        CreateDirectoryA(dir, nullptr); /* may already exist */

        char file[MAX_PATH];
        if (_snprintf_s(file, sizeof(file), _TRUNCATE, "%s\\openxr_layer.log", dir) < 0) {
            return;
        }

        FILE* f = nullptr;
        if (fopen_s(&f, file, "w") != 0 || !f) { /* "w" = truncate at layer start */
            return;
        }

        {
            std::lock_guard<std::mutex> guard(g_mutex);
            g_file = f;
        }
        g_enabled.store(true, std::memory_order_relaxed);
        /* NOTE: LogF must be called OUTSIDE the g_mutex scope above - it locks
         * the same non-recursive mutex itself. */
        LogF("=== OSC2Gaze OpenXR API layer loaded (pid %lu) ===",
             static_cast<unsigned long>(GetCurrentProcessId()));
    }
    catch (...) {
        g_enabled.store(false, std::memory_order_relaxed);
    }
}

void LogF(const char* fmt, ...)
{
    if (!g_enabled.load(std::memory_order_relaxed)) {
        return;
    }
    try {
        char msg[1024];
        va_list ap;
        va_start(ap, fmt);
        _vsnprintf_s(msg, sizeof(msg), _TRUNCATE, fmt, ap);
        va_end(ap);

        SYSTEMTIME st;
        GetLocalTime(&st);

        char line[1200];
        _snprintf_s(line, sizeof(line), _TRUNCATE,
                    "[%04u-%02u-%02u %02u:%02u:%02u.%03u] [%lu] %s\n",
                    st.wYear, st.wMonth, st.wDay,
                    st.wHour, st.wMinute, st.wSecond, st.wMilliseconds,
                    static_cast<unsigned long>(GetCurrentThreadId()), msg);

        std::lock_guard<std::mutex> guard(g_mutex);
        if (!g_file) {
            return;
        }
        fputs(line, g_file);
        fflush(g_file);
    }
    catch (...) {
        /* Never let logging break the layer. */
        g_enabled.store(false, std::memory_order_relaxed);
    }
}

} // namespace osc2gaze
