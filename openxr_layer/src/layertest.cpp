/* ============================================================================
 *  layertest.exe - OSC2Gaze layer self-test (no OpenXR loader involved)
 *
 *  (a) Pure math assertion: rotating (0,0,-1) by the shared-memory
 *      center_q (written by bridge/ as Ry(-yaw)*Rx(-pitch), see
 *      bridge/osc2gaze/mathutil.py) yields the same direction as the
 *      closed-form pitch/yaw expression. Tolerance 1e-4.
 *  (b) Opens the shared memory and prints one decoded frame; prints
 *      "shm not present" and exits 0 when no writer is running.
 * ==========================================================================*/

#include <cmath>
#include <cstdio>
#include <cstring>

#include "../../shared/osc2gaze_shm.h"

namespace {

const double kPi = 3.14159265358979323846;

/* ---- same conventions as bridge/osc2gaze/mathutil.py ---- */

void quat_mul(const double a[4], const double b[4], double out[4])
{
    const double ax = a[0], ay = a[1], az = a[2], aw = a[3];
    const double bx = b[0], by = b[1], bz = b[2], bw = b[3];
    out[0] = aw * bx + ax * bw + ay * bz - az * by;
    out[1] = aw * by - ax * bz + ay * bw + az * bx;
    out[2] = aw * bz + ax * by - ay * bx + az * bw;
    out[3] = aw * bw - ax * bx - ay * by - az * bz;
}

void quat_normalize(double q[4])
{
    const double n = std::sqrt(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3]);
    if (n <= 1e-12) {
        q[0] = q[1] = q[2] = 0.0;
        q[3] = 1.0;
        return;
    }
    q[0] /= n;
    q[1] /= n;
    q[2] /= n;
    q[3] /= n;
}

/* Writer convention: q = normalize(Ry(-yaw) * Rx(-pitch)), x,y,z,w order. */
void pitch_yaw_to_quat(double pitch_deg, double yaw_deg, double q[4])
{
    const double hy = (-yaw_deg * kPi / 180.0) * 0.5;
    const double hp = (-pitch_deg * kPi / 180.0) * 0.5;
    const double qy[4] = {0.0, std::sin(hy), 0.0, std::cos(hy)};
    const double qx[4] = {std::sin(hp), 0.0, 0.0, std::cos(hp)};
    quat_mul(qy, qx, q);
    quat_normalize(q);
}

/* v' = q * v * q^-1 (expanded form, matches mathutil.quat_rotate). */
void quat_rotate(const double q[4], const double v[3], double out[3])
{
    const double x = q[0], y = q[1], z = q[2], w = q[3];
    const double vx = v[0], vy = v[1], vz = v[2];
    const double tx = 2.0 * (y * vz - z * vy);
    const double ty = 2.0 * (z * vx - x * vz);
    const double tz = 2.0 * (x * vy - y * vx);
    out[0] = vx + w * tx + (y * tz - z * ty);
    out[1] = vy + w * ty + (z * tx - x * tz);
    out[2] = vz + w * tz + (x * ty - y * tx);
}

/* Closed form: dir = (cp*sin(yaw), -sin(pitch), -cp*cos(yaw)). */
void pitch_yaw_to_dir(double pitch_deg, double yaw_deg, double out[3])
{
    const double p = pitch_deg * kPi / 180.0;
    const double y = yaw_deg * kPi / 180.0;
    out[0] = std::cos(p) * std::sin(y);
    out[1] = -std::sin(p);
    out[2] = -std::cos(p) * std::cos(y);
}

} // namespace

int main()
{
    /* ------------------------------------------------ (a) math assertion */
    static const double kSamples[][2] = {
        {0.0, 0.0},    {10.0, 0.0},   {-15.0, 25.0}, {30.0, -40.0},
        {5.0, 90.0},   {-25.0, 180.0},{45.0, -120.0},{-89.0, 45.0},
        {17.5, -67.5}, {-42.0, 12.0},
    };
    const double forward[3] = {0.0, 0.0, -1.0}; /* OpenXR -Z forward */
    int fails = 0;

    std::printf("(a) center_q rotation vs analytic pitch/yaw direction (tol 1e-4)\n");
    for (const auto& s : kSamples) {
        double q[4];
        pitch_yaw_to_quat(s[0], s[1], q);

        double got[3], want[3];
        quat_rotate(q, forward, got);
        pitch_yaw_to_dir(s[0], s[1], want);

        double err = 0.0;
        for (int i = 0; i < 3; ++i) {
            const double d = std::fabs(got[i] - want[i]);
            if (d > err) {
                err = d;
            }
        }
        const bool ok = err < 1e-4;
        if (!ok) {
            ++fails;
        }
        std::printf("  pitch=%+7.2f yaw=%+7.2f  dir=(%+.6f,%+.6f,%+.6f) "
                    "expected=(%+.6f,%+.6f,%+.6f) err=%.2e %s\n",
                    s[0], s[1], got[0], got[1], got[2], want[0], want[1], want[2], err,
                    ok ? "ok" : "FAIL");
    }
    if (fails == 0) {
        std::printf("  PASS: all %zu samples below 1e-4\n", sizeof(kSamples) / sizeof(kSamples[0]));
    } else {
        std::printf("  FAIL: %d sample(s) exceeded 1e-4\n", fails);
    }

    /* --------------------------------------------- (b) shared memory read */
    std::printf("(b) shared memory \"%s\"\n", OSC2GAZE_SHM_NAME);
    Osc2GazeShmReader reader;
    OSC2GazeSample s;
    if (!reader.read(s)) {
        std::printf("  shm not present\n");
        return fails == 0 ? 0 : 1;
    }

    const bool fresh = reader.is_fresh(s);
    const bool enabled = (s.cfg_flags & OSC2GAZE_CFG_ENABLED) != 0;
    const bool center = (s.valid & OSC2GAZE_VALID_CENTER) != 0;

    double q[4] = {s.center_q[0], s.center_q[1], s.center_q[2], s.center_q[3]};
    quat_normalize(q);
    double dir[3];
    quat_rotate(q, forward, dir);

    std::printf("  frame: seq=%llu age=%.1fms fresh=%s writer_pid=%u timeout_ms=%u\n",
                (unsigned long long)s.seq, reader.age_ms(s), fresh ? "yes" : "NO",
                s.writer_pid, s.timeout_ms);
    std::printf("  valid=0x%08x (center=%s) cfg_flags=0x%08x (enabled=%s)\n",
                s.valid, center ? "yes" : "no", s.cfg_flags, enabled ? "yes" : "no");
    std::printf("  pitch=%.2f yaw=%.2f origin=(%.3f, %.3f, %.3f) m\n",
                s.pitch_deg, s.yaw_deg, s.origin[0], s.origin[1], s.origin[2]);
    std::printf("  center_q=(%.4f, %.4f, %.4f, %.4f) -> dir=(%+.4f, %+.4f, %+.4f)\n",
                s.center_q[0], s.center_q[1], s.center_q[2], s.center_q[3],
                dir[0], dir[1], dir[2]);
    std::printf("  eye openness L=%.2f R=%.2f\n", s.left_open, s.right_open);

    reader.stamp_heartbeat(true); /* reader_xr_* heartbeat for the bridge GUI */
    std::printf("  heartbeat stamped (reader_xr)\n");

    return fails == 0 ? 0 : 1;
}
