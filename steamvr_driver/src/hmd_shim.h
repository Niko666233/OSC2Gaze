/* ============================================================================
 *  OSC2Gaze - SteamVR eye-gaze shim driver
 *  hmd_shim.h - wraps the real HMD device driver and feeds eye-gaze data
 * ==========================================================================*/
#ifndef OSC2GAZE_STEAMVR_HMD_SHIM_H
#define OSC2GAZE_STEAMVR_HMD_SHIM_H

#include <openvr_driver.h>

namespace osc2gaze {

/* Wrap the real HMD device with the eye-gaze shim. Returns nullptr when the
 * shim cannot be created; the caller then registers the original device
 * untouched. */
vr::ITrackedDeviceServerDriver* CreateHmdShim(vr::ITrackedDeviceServerDriver* realDevice);

/* Ask every update thread to exit (belt-and-braces for driver Cleanup, in
 * case vrserver never calls Deactivate on a wrapped device). */
void RequestShimShutdown();

/* Clear the shutdown flag (driver Init), so threads started after an
 * in-process driver restart run normally. */
void ResetShimShutdown();

} // namespace osc2gaze

#endif // OSC2GAZE_STEAMVR_HMD_SHIM_H
