/* ============================================================================
 *  OSC2Gaze - SteamVR eye-gaze shim driver
 *  hook.h - vtable hook on IVRServerDriverHost::TrackedDeviceAdded
 *
 *  No Detours dependency: the vtable slot (slot 0 for _006) is patched
 *  in place with VirtualProtect and the original function pointer is kept
 *  for forwarding. Cleanup() must restore the slot.
 * ==========================================================================*/
#ifndef OSC2GAZE_STEAMVR_HOOK_H
#define OSC2GAZE_STEAMVR_HOOK_H

#include <windows.h>

namespace osc2gaze {

/* Remember our own HMODULE (called from DllMain) so the hook can ignore
 * TrackedDeviceAdded calls originating from this DLL. */
void SetOurModuleHandle(HMODULE h);

/* Patch the vtable slot. Returns false when hooking was not possible; that
 * is logged and the driver keeps running in pass-through mode. */
bool InstallTrackedDeviceAddedHook();

/* Restore the original vtable slot (call from Cleanup). */
void RemoveTrackedDeviceAddedHook();

} // namespace osc2gaze

#endif // OSC2GAZE_STEAMVR_HOOK_H
