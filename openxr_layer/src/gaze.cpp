#include "gaze.h"

#include <string.h>

namespace osc2gaze {

GazeSource& Gaze()
{
    static GazeSource s;
    return s;
}

bool GazeSource::AcquireCenterPose(XrPosef& outPose)
{
    OSC2GazeSample s;
    bool ok = false;
    {
        std::lock_guard<std::mutex> guard(m_mutex);
        if (m_reader.read(s)) {
            ok = (s.cfg_flags & OSC2GAZE_CFG_ENABLED) != 0u &&
                 (s.valid & OSC2GAZE_VALID_CENTER) != 0u &&
                 m_reader.is_fresh(s);
            if (ok) {
                outPose.position.x = s.origin[0];
                outPose.position.y = s.origin[1];
                outPose.position.z = s.origin[2];
                outPose.orientation.x = s.center_q[0];
                outPose.orientation.y = s.center_q[1];
                outPose.orientation.z = s.center_q[2];
                outPose.orientation.w = s.center_q[3];
            }
        }
    }
    return ok;
}

void GazeSource::StampHeartbeat()
{
    std::lock_guard<std::mutex> guard(m_mutex);
    m_reader.stamp_heartbeat(true);
}

FaceSource& Face()
{
    static FaceSource s;
    return s;
}

bool FaceSource::Acquire(OSC2GazeFaceSample& out)
{
    bool ok = false;
    std::lock_guard<std::mutex> guard(m_mutex);
    OSC2GazeFaceSample s;
    if (m_reader.read(s) && m_reader.is_fresh(s) && (s.valid & OSC2GAZE_FACE_VALID) != 0u) {
        out = s;
        ok = true;
    }
    return ok;
}

} // namespace osc2gaze
