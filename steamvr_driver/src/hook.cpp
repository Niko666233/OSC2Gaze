/* ============================================================================
 *  OSC2Gaze - SteamVR eye-gaze shim driver
 *  hook.cpp - IVRServerDriverHost_006::TrackedDeviceAdded vtable patch
 *
 *  IVRServerDriverHost_006 declares TrackedDeviceAdded as its first virtual
 *  function, i.e. vtable slot 0. That layout has been stable across SteamVR
 *  releases, so instead of a Detours trampoline we simply swap the slot:
 *
 *      vtable[0] = HookedTrackedDeviceAdded   (original kept for forwarding)
 *
 *  A member function and a free function taking `this` as first argument
 *  share the same x64 calling convention, so the replacement is ABI-safe.
 * ==========================================================================*/
#include "hook.h"

#include "hmd_shim.h"
#include "log.h"

#include <openvr_driver.h>

#include <intrin.h>
#include <atomic>

namespace osc2gaze {

namespace {

using vr::ETrackedDeviceClass;
using vr::EVRInitError;
using vr::IVRServerDriverHost;
using vr::ITrackedDeviceServerDriver;

using TrackedDeviceAddedFn =
    bool(__fastcall*)(IVRServerDriverHost*, const char*, ETrackedDeviceClass, ITrackedDeviceServerDriver*);

std::atomic<void**> g_vtable{ nullptr };
std::atomic<void*> g_original{ nullptr };
std::atomic<HMODULE> g_ourModule{ nullptr };

/* Copy the return address at hook entry so we can identify the caller's
 * module. The hook itself must not be inlined for this to stay valid. */
bool IsCallerOurOwnModule(void* returnAddress)
{
    HMODULE hCaller = nullptr;
    if (!GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS |
                                GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                            (LPCSTR)returnAddress, &hCaller))
        return false;
    return hCaller == g_ourModule.load(std::memory_order_acquire);
}

bool OverwriteSlot(void** slot, void* value)
{
    DWORD oldProtect = 0;
    if (!VirtualProtect(slot, sizeof(void*), PAGE_READWRITE, &oldProtect)) {
        LogLine("hook: VirtualProtect failed (gle=%lu)", GetLastError());
        return false;
    }
    InterlockedExchangePointer((volatile PVOID*)slot, value);
    DWORD tmp = 0;
    VirtualProtect(slot, sizeof(void*), oldProtect, &tmp);
    return true;
}

__declspec(noinline) bool __fastcall HookedTrackedDeviceAdded(IVRServerDriverHost* self,
                                                              const char* pchDeviceSerialNumber,
                                                              ETrackedDeviceClass eDeviceClass,
                                                              ITrackedDeviceServerDriver* pDriver)
{
    void* returnAddress = _ReturnAddress();

    ITrackedDeviceServerDriver* deviceToRegister = pDriver;
    try {
        /* 只 shim HMD，且只 shim别人驱动的调用；自己 DLL 内部的调用直通。 */
        if (pDriver && eDeviceClass == vr::TrackedDeviceClass_HMD &&
            !IsCallerOurOwnModule(returnAddress)) {
            LogLine("TrackedDeviceAdded: HMD serial=%s -> wrapping with eye-gaze shim",
                    pchDeviceSerialNumber ? pchDeviceSerialNumber : "(null)");
            ITrackedDeviceServerDriver* shim = CreateHmdShim(pDriver);
            if (shim)
                deviceToRegister = shim;
        }
    } catch (...) {
        /* 任何异常都绝不把设备弄丢：退回原始指针。 */
        LogLine("TrackedDeviceAdded: exception in hook, passing device through unmodified");
        deviceToRegister = pDriver;
    }

    TrackedDeviceAddedFn original =
        reinterpret_cast<TrackedDeviceAddedFn>(g_original.load(std::memory_order_acquire));
    if (!original)
        return false;
    return original(self, pchDeviceSerialNumber, eDeviceClass, deviceToRegister);
}

} // namespace

void SetOurModuleHandle(HMODULE h)
{
    g_ourModule.store(h, std::memory_order_release);
}

bool InstallTrackedDeviceAddedHook()
{
    if (!vr::VRDriverContext()) {
        LogLine("hook: driver context not initialized, eye-gaze shim disabled");
        return false;
    }

    EVRInitError eError = vr::VRInitError_None;
    void* host = vr::VRDriverContext()->GetGenericInterface(vr::IVRServerDriverHost_Version, &eError);
    if (!host) {
        LogLine("hook: %s unavailable (err=%d) - eye-gaze shim disabled, driver stays pass-through",
                vr::IVRServerDriverHost_Version, (int)eError);
        return false;
    }

    void** vtable = *reinterpret_cast<void***>(host);
    if (!vtable || !vtable[0]) {
        LogLine("hook: invalid vtable on IVRServerDriverHost - disabled");
        return false;
    }

    if (vtable[0] == reinterpret_cast<void*>(&HookedTrackedDeviceAdded))
        return true; // 已装好（Init 可能被调用多次）

    void* original = vtable[0];
    /* Publish the trampoline *before* the slot points at us: the hook reads
     * g_original on entry, and another thread may already be calling it. */
    g_original.store(original, std::memory_order_release);
    if (!OverwriteSlot(&vtable[0], reinterpret_cast<void*>(&HookedTrackedDeviceAdded))) {
        g_original.store(nullptr, std::memory_order_release);
        return false; // 失败原因已在 OverwriteSlot 里记日志
    }

    g_vtable.store(vtable, std::memory_order_release);

    LogLine("hook: IVRServerDriverHost::TrackedDeviceAdded hooked (host=%p vtable=%p original=%p)",
            host, (void*)vtable, original);
    return true;
}

void RemoveTrackedDeviceAddedHook()
{
    void** vtable = (void**)g_vtable.exchange(nullptr);
    void* original = g_original.exchange(nullptr);
    if (!vtable || !original)
        return;

    DWORD oldProtect = 0;
    if (!VirtualProtect(&vtable[0], sizeof(void*), PAGE_READWRITE, &oldProtect)) {
        LogLine("unhook: VirtualProtect failed (gle=%lu) - vtable left hooked", GetLastError());
        return;
    }

    void* prev = InterlockedCompareExchangePointer((volatile PVOID*)&vtable[0], original,
                                                   (PVOID)&HookedTrackedDeviceAdded);
    DWORD tmp = 0;
    VirtualProtect(&vtable[0], sizeof(void*), oldProtect, &tmp);

    if (prev == (PVOID)&HookedTrackedDeviceAdded)
        LogLine("unhook: TrackedDeviceAdded restored to %p", original);
    else
        LogLine("unhook: vtable slot was replaced by a third party (%p), left untouched", prev);
}

} // namespace osc2gaze
