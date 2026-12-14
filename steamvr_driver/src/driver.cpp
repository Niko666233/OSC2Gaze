/* ============================================================================
 *  OSC2Gaze - SteamVR eye-gaze shim driver
 *  driver.cpp - IServerTrackedDeviceProvider + HmdDriverFactory entry point
 *
 *  Robustness contract: this DLL is loaded by SteamVR (vrserver.exe) on every
 *  startup. Nothing here may take SteamVR down:
 *    - every entry point is wrapped in try/catch,
 *    - if the driver context, IVRServerDriverHost or the hook are unavailable
 *      we log and still return VRInitError_None (no hook == no eye tracking,
 *      but SteamVR keeps running),
 *    - Cleanup always un-hooks the vtable.
 * ==========================================================================*/
#include <openvr_driver.h>

#include "hmd_shim.h"
#include "hook.h"
#include "log.h"

#include <windows.h>

#include <atomic>
#include <string.h>

namespace {

using namespace vr;
using osc2gaze::LogLine;

std::atomic<bool> g_logOpened{ false };
bool g_contextOk = false;

class Osc2GazeDriver final : public IServerTrackedDeviceProvider
{
public:
    EVRInitError Init(IVRDriverContext* pDriverContext) override
    {
        try {
            /* 进程内第一次 Init 截断日志，之后追加。 */
            osc2gaze::LogOpen(!g_logOpened.exchange(true));
        } catch (...) {
        }

        /* 服务器驱动上下文：失败也要让 SteamVR 正常起来。 */
        g_contextOk = false;
        try {
            EVRInitError ctxError = InitServerDriverContext(pDriverContext);
            if (ctxError != VRInitError_None) {
                LogLine("Init: InitServerDriverContext failed (err=%d) - driver disabled, SteamVR continues",
                        (int)ctxError);
                return VRInitError_None; // 绝不让 SteamVR 起不来
            }
            g_contextOk = true;
        } catch (...) {
            LogLine("Init: exception in InitServerDriverContext - driver disabled");
            return VRInitError_None;
        }

        /* 顺带把日志镜像进 vrserver.txt，方便用 OSC2Gaze 关键字检索。 */
        try {
            EVRInitError eError = VRInitError_None;
            auto* driverLog =
                (IVRDriverLog*)VRDriverContext()->GetGenericInterface(IVRDriverLog_Version, &eError);
            if (driverLog)
                osc2gaze::LogSetMirror(driverLog);
        } catch (...) {
        }

        LogLine("=== OSC2Gaze SteamVR eye-gaze shim starting (pid=%lu) ===", GetCurrentProcessId());

        try {
            osc2gaze::ResetShimShutdown(); // 同进程内驱动重启后线程要能再跑
        } catch (...) {
        }

        bool hooked = false;
        try {
            hooked = osc2gaze::InstallTrackedDeviceAddedHook();
        } catch (...) {
            LogLine("Init: exception while installing hook");
            hooked = false;
        }

        /* 要求：hook 失败也要返回 VRInitError_None（不 hook 只是不工作）。 */
        LogLine("Init: %s", hooked ? "hook installed, eye-gaze injection armed"
                                   : "hook unavailable - running in pass-through mode");
        return VRInitError_None;
    }

    void Cleanup() override
    {
        try {
            osc2gaze::LogSetMirror(nullptr); // 上下文即将失效，先摘掉镜像
            osc2gaze::RequestShimShutdown(); // 兜底：让所有更新线程退出
            osc2gaze::RemoveTrackedDeviceAddedHook(); // 必须还原 vtable
        } catch (...) {
        }

        try {
            if (g_contextOk)
                CleanupDriverContext();
        } catch (...) {
        }
        g_contextOk = false;

        LogLine("Cleanup: done");
        try {
            osc2gaze::LogClose();
        } catch (...) {
        }
    }

    const char* const* GetInterfaceVersions() override { return k_InterfaceVersions; }

    void RunFrame() override {}
    bool ShouldBlockStandbyMode() override { return false; }
    void EnterStandby() override {}
    void LeaveStandby() override {}
};

Osc2GazeDriver g_driver;

} // namespace

/* vrserver 通过该 C 导出加载驱动；必须无修饰导出（exports.def）。 */
extern "C" __declspec(dllexport) void* HmdDriverFactory(const char* pInterfaceName, int* pReturnCode)
{
    try {
        if (pInterfaceName && strcmp(pInterfaceName, vr::IServerTrackedDeviceProvider_Version) == 0)
            return &g_driver;
    } catch (...) {
        if (pReturnCode)
            *pReturnCode = vr::VRInitError_Init_InterfaceNotFound;
        return nullptr;
    }

    if (pReturnCode)
        *pReturnCode = vr::VRInitError_Init_InterfaceNotFound;
    return nullptr;
}

BOOL APIENTRY DllMain(HMODULE hModule, DWORD ul_reason_for_call, LPVOID /*lpReserved*/)
{
    if (ul_reason_for_call == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(hModule);
        osc2gaze::SetOurModuleHandle(hModule);
    }
    return TRUE;
}
