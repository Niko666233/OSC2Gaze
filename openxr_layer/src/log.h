/* OSC2Gaze OpenXR API layer - crash-proof logging.
 *
 * Logs to %LOCALAPPDATA%\OSC2Gaze\openxr_layer.log, truncated at process
 * start, flushed after every line, timestamped with thread id.
 * Logging must NEVER affect functionality: every failure path is swallowed
 * and the layer keeps running with logging disabled.
 */
#pragma once

namespace osc2gaze {

/* Idempotent; call at every entry point. First call opens (truncates) the log. */
void LogInit();

/* printf-style line writer. Never throws, never blocks functionality. */
void LogF(const char* fmt, ...);

} // namespace osc2gaze
