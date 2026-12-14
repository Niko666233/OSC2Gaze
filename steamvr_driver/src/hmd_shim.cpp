/* ============================================================================
 *  OSC2Gaze - SteamVR eye-gaze shim driver
 *  hmd_shim.cpp - HMD wrapper + 120 Hz shared-memory -> OpenVR pump
 *
 *  Data contract: shared/osc2gaze_shm.h ("Local\OSC2GazeShm_v1", 256 bytes).
 *  The Python bridge (bridge/) is the only writer; this driver only reads.
 *
 *  OpenVR conventions used here:
 *    -Z forward, +X right, +Y up.
 *    VRChat convention from the bridge: +pitch = down, +yaw = right, so
 *      dir = (cos(p)*sin(y), -sin(p), -cos(p)*cos(y)).
 *  Source of the wrap approach: Pimax-EyeTracker-SteamVR (MIT), rewritten.
 * ==========================================================================*/
#include "hmd_shim.h"

#include "log.h"

#include "../../shared/osc2gaze_shm.h"

#include <atomic>
#include <chrono>
#include <cmath>
#include <thread>

namespace osc2gaze {

namespace {

const float kPi = 3.14159265358979323846f;
const char kEyeComponentPath[] = "/eyetracking"; // 路径必须是 /eyetracking，不能带别的

std::atomic<bool> g_shutdown{ false };

/* 每个 vrserver 进程一个 reader（用户态单例足够：所有 HMD shim 共享同一份样本）。 */
Osc2GazeShmReader g_reader;

class HmdShimDriver final : public vr::ITrackedDeviceServerDriver
{
public:
    explicit HmdShimDriver(vr::ITrackedDeviceServerDriver* real) : m_real(real) {}

    ~HmdShimDriver()
    {
        StopThread();
    }

    HmdShimDriver(const HmdShimDriver&) = delete;
    HmdShimDriver& operator=(const HmdShimDriver&) = delete;

    vr::EVRInitError Activate(uint32_t unObjectId) override
    {
        m_deviceIndex = unObjectId;

        try {
            SetupEyeTracking(unObjectId);
        } catch (...) {
            LogLine("Activate: exception during eye-gaze setup, continuing without it");
            m_hasEye = false;
        }

        /* 激活真实设备驱动，结果原样透传给 vrserver。 */
        vr::EVRInitError realError = vr::VRInitError_None;
        try {
            realError = m_real->Activate(unObjectId);
        } catch (...) {
            LogLine("Activate: exception from real HMD driver");
            realError = vr::VRInitError_Driver_Failed;
        }

        LogLine("HMD objectId=%u activated by real driver (err=%d); eye tracking %s",
                unObjectId, (int)realError, m_hasEye ? "ENABLED" : "disabled");

        if (realError == vr::VRInitError_None && m_hasEye) {
            try {
                StartThread();
            } catch (...) {
                LogLine("Activate: could not start update thread, eye tracking disabled");
                m_hasEye = false;
            }
        }
        return realError;
    }

    void Deactivate() override
    {
        LogLine("Deactivate objectId=%u", m_deviceIndex);
        StopThread(); // 先停线程，再碰接口指针
        try {
            m_real->Deactivate();
        } catch (...) {
            LogLine("Deactivate: exception from real HMD driver");
        }
        m_deviceIndex = vr::k_unTrackedDeviceIndexInvalid;
        m_hasEye = false;
        m_input = nullptr;
        m_eyeComponent = 0;
        m_container = 0;
    }

    void EnterStandby() override
    {
        try {
            m_real->EnterStandby();
        } catch (...) {
        }
    }

    void* GetComponent(const char* pchComponentNameAndVersion) override
    {
        try {
            return m_real->GetComponent(pchComponentNameAndVersion);
        } catch (...) {
            return nullptr;
        }
    }

    vr::DriverPose_t GetPose() override
    {
        try {
            return m_real->GetPose();
        } catch (...) {
            vr::DriverPose_t pose = {};
            pose.result = vr::TrackingResult_Calibrating_InProgress;
            pose.poseIsValid = false;
            pose.deviceIsConnected = false;
            return pose;
        }
    }

    void DebugRequest(const char* pchRequest, char* pchResponseBuffer, uint32_t unResponseBufferSize) override
    {
        try {
            m_real->DebugRequest(pchRequest, pchResponseBuffer, unResponseBufferSize);
        } catch (...) {
            if (pchResponseBuffer && unResponseBufferSize)
                pchResponseBuffer[0] = '\0';
        }
    }

private:
    void SetupEyeTracking(uint32_t unObjectId)
    {
        if (!vr::VRProperties()) {
            LogLine("IVRProperties unavailable (objectId=%u), eye tracking disabled", unObjectId);
            return;
        }

        m_container = vr::VRProperties()->TrackedDeviceToPropertyContainer(unObjectId);
        if (!m_container) {
            LogLine("no property container for objectId=%u, eye tracking disabled", unObjectId);
            return;
        }

        /* 对外宣告：这台 HMD 支持 XR 眼注视交互。 */
        vr::VRProperties()->SetBoolProperty(m_container, vr::Prop_SupportsXrEyeGazeInteraction_Bool, true);
        LogLine("Prop_SupportsXrEyeGazeInteraction_Bool=true (container=%llu)",
                (unsigned long long)m_container);

        m_input = vr::VRDriverInput();
        if (!m_input) {
            /* 旧运行时没有 IVRDriverInput_005 —— 记日志后继续跑，不加眼追。 */
            LogLine("IVRDriverInput_005 unavailable (older SteamVR?), running without eye tracking");
            return;
        }

        vr::EVRInputError err = m_input->CreateEyeTrackingComponent(m_container, kEyeComponentPath, &m_eyeComponent);
        if (err != vr::VRInputError_None) {
            LogLine("CreateEyeTrackingComponent failed (err=%d), running without eye tracking", (int)err);
            m_input = nullptr;
            return;
        }

        m_hasEye = true;
        LogLine("eye tracking component created (handle=%llu, path=%s)",
                (unsigned long long)m_eyeComponent, kEyeComponentPath);
    }

    void StartThread()
    {
        m_active = true;
        m_thread = std::thread(&HmdShimDriver::UpdateLoop, this);
    }

    void StopThread()
    {
        m_active = false;
        if (m_thread.joinable())
            m_thread.join();
    }

    void UpdateLoop()
    {
        using clock = std::chrono::steady_clock;
        const auto period =
            std::chrono::duration_cast<clock::duration>(std::chrono::duration<double>(1.0 / 120.0));
        auto next = clock::now();

        LogLine("update thread running at 120 Hz (objectId=%u)", m_deviceIndex);
        while (m_active.load(std::memory_order_relaxed) &&
               !g_shutdown.load(std::memory_order_relaxed)) {
            std::this_thread::sleep_until(next);
            next += period;
            try {
                Tick();
            } catch (...) {
                LogLine("exception in eye-gaze tick, stopping update thread");
                break;
            }
        }
        LogLine("update thread exited (objectId=%u)", m_deviceIndex);
    }

    void Tick()
    {
        if (!m_hasEye || !m_input)
            return;

        OSC2GazeSample s = {};
        vr::VREyeTrackingData_t data = {};

        const bool have = g_reader.read(s);
        const bool usable = have && g_reader.is_fresh(s) &&
                            (s.cfg_flags & OSC2GAZE_CFG_ENABLED) != 0 &&
                            (s.valid & OSC2GAZE_VALID_CENTER) != 0;

        if (usable) {
            data.bActive = true;
            data.bValid = true;
            data.bTracked = true;

            /* VRChat 约定 +pitch 向下 / +yaw 向右 -> OpenVR -Z 前 / +X 右 / +Y 上 */
            const float pitchRad = s.pitch_deg * kPi / 180.0f;
            const float yawRad = s.yaw_deg * kPi / 180.0f;
            const float cp = cosf(pitchRad), sp = sinf(pitchRad);
            const float cy = cosf(yawRad), sy = sinf(yawRad);
            data.vGazeTarget.v[0] = cp * sy;
            data.vGazeTarget.v[1] = -sp;
            data.vGazeTarget.v[2] = -cp * cy;

            data.vGazeOrigin.v[0] = s.origin[0];
            data.vGazeOrigin.v[1] = s.origin[1];
            data.vGazeOrigin.v[2] = s.origin[2];

            /* 只有配置开启眼睑输出（且本帧带眼睑数据）时才宣告 openness 有效 */
            if ((s.cfg_flags & OSC2GAZE_CFG_OPENNESS) && (s.valid & OSC2GAZE_VALID_OPENNESS)) {
                data.flEyeOpenness[0] = s.left_open;
                data.flEyeOpenness[1] = s.right_open;
                data.bEyeOpennessValid = true;
            }
        } else {
            /* 超时 / 未启用 / 无样本：明确告知无效，方向归零。 */
            data.bActive = false;
            data.bValid = false;
            data.bTracked = false;
            data.vGazeTarget.v[0] = 0.0f;
            data.vGazeTarget.v[1] = 0.0f;
            data.vGazeTarget.v[2] = -1.0f;
        }

        m_input->UpdateEyeTrackingComponent(m_eyeComponent, &data, 0.0);
        g_reader.stamp_heartbeat(false); // 让 GUI 能看到“驱动已接入”
    }

    vr::ITrackedDeviceServerDriver* const m_real = nullptr;

    uint32_t m_deviceIndex = vr::k_unTrackedDeviceIndexInvalid;
    vr::PropertyContainerHandle_t m_container = 0;
    vr::IVRDriverInput* m_input = nullptr;
    vr::VRInputComponentHandle_t m_eyeComponent = 0;
    bool m_hasEye = false;

    std::atomic<bool> m_active{ false };
    std::thread m_thread;
};

} // namespace

vr::ITrackedDeviceServerDriver* CreateHmdShim(vr::ITrackedDeviceServerDriver* realDevice)
{
    if (!realDevice)
        return nullptr;
    try {
        return new HmdShimDriver(realDevice);
    } catch (...) {
        LogLine("failed to allocate HmdShimDriver, passing device through");
        return nullptr;
    }
}

void RequestShimShutdown()
{
    g_shutdown.store(true, std::memory_order_relaxed);
}

void ResetShimShutdown()
{
    g_shutdown.store(false, std::memory_order_relaxed);
}

} // namespace osc2gaze
