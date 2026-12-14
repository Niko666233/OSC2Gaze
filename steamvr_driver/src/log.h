/* ============================================================================
 *  OSC2Gaze - SteamVR eye-gaze shim driver
 *  log.h - file logging to %LOCALAPPDATA%\OSC2Gaze\steamvr_driver.log
 *
 *  Logging must never take the driver down: every failure is swallowed and
 *  the driver keeps running without logs.
 * ==========================================================================*/
#ifndef OSC2GAZE_STEAMVR_LOG_H
#define OSC2GAZE_STEAMVR_LOG_H

namespace vr { class IVRDriverLog; }

namespace osc2gaze {

/* Open (or re-open) the log file. truncate=true clears it first; only the
 * first call within the process should truncate (startup truncation). */
void LogOpen(bool truncate);

/* Mirror every line into SteamVR's own driver log (vrserver.txt). The mirror
 * must be detached (nullptr) before the driver context goes away. */
void LogSetMirror(vr::IVRDriverLog* mirror);

void LogClose();

/* printf-style, one line per call, always flushed, mutex-protected.
 * Never throws, never crashes; log failures are silently ignored. */
void LogLine(const char* fmt, ...);

} // namespace osc2gaze

#endif // OSC2GAZE_STEAMVR_LOG_H
