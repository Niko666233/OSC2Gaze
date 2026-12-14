/* OSC2Gaze OpenXR API layer - shared memory gaze source.
 *
 * Thin thread-safe wrapper around the header-only Osc2GazeShmReader from
 * shared/osc2gaze_shm.h (do not re-implement the mapping/seqlock here).
 */
#pragma once

#include <mutex>

#include <openxr/openxr.h>

#include "../../shared/osc2gaze_face.h"
#include "../../shared/osc2gaze_shm.h"

namespace osc2gaze {

class GazeSource
{
public:
    /* True when the sample is enabled, carries a valid center gaze, and is
     * fresh; then outPose holds origin + orientation in HMD-local OpenXR axes.
     * On false, outPose is untouched (caller should use an identity pose). */
    bool AcquireCenterPose(XrPosef& outPose);

    /* Best-effort liveness stamp for the bridge GUI; no-op when read-only. */
    void StampHeartbeat();

private:
    std::mutex m_mutex;
    Osc2GazeShmReader m_reader; /* open() retries internally, cheap */
};

GazeSource& Gaze();

/* Facial expression source (XR_HTC_facial_tracking weights). Shares the
 * header-only reader contract from shared/osc2gaze_face.h. */
class FaceSource
{
public:
    /* Copies the newest weights into out when the sample is enabled and fresh. */
    bool Acquire(OSC2GazeFaceSample& out);

private:
    std::mutex m_mutex;
    Osc2GazeFaceReader m_reader;
};

FaceSource& Face();

} // namespace osc2gaze
