/* ============================================================================
 *  OSC2Gaze - shared memory contract (v1)
 *
 *  Writer : bridge/ (Python, mmap tagname "Local\\OSC2GazeShm_v1")
 *  Readers: openxr_layer/  (OpenXR API layer DLL)
 *           steamvr_driver/ (SteamVR driver shim DLL)
 *
 *  Keep this file byte-compatible with bridge/osc2gaze/shm.py.
 *  sizeof(OSC2GazeSample) == 256, verified by static_assert below.
 * ==========================================================================*/
#ifndef OSC2GAZE_SHM_H
#define OSC2GAZE_SHM_H

#include <stdint.h>

#define OSC2GAZE_SHM_NAME    "Local\\OSC2GazeShm_v1"
#define OSC2GAZE_MAGIC       0x5A47324Fu   /* 'O','2','G','Z' little-endian */
#define OSC2GAZE_VERSION     1u
#define OSC2GAZE_SHM_BYTES   256u

/* sample.valid bits */
#define OSC2GAZE_VALID_CENTER     0x00000001u
#define OSC2GAZE_VALID_LEFT       0x00000002u
#define OSC2GAZE_VALID_RIGHT      0x00000004u
#define OSC2GAZE_VALID_OPENNESS   0x00000008u
#define OSC2GAZE_VALID_SIMULATED  0x00000010u

/* sample.cfg_flags bits (set by the bridge GUI / config) */
#define OSC2GAZE_CFG_ENABLED      0x00000001u
#define OSC2GAZE_CFG_OPENNESS     0x00000002u

/* Minimum age under which a sample is considered live regardless of timeout_ms. */
#define OSC2GAZE_MIN_FRESH_MS     40.0

/* Natural 8-byte alignment is load-bearing: the 64-bit reader fields land on
 * offset 128 and the struct ends at 256. Do NOT add #pragma pack here. */

typedef struct OSC2GazeSample {
    uint32_t magic;          /* OSC2GAZE_MAGIC                                   */
    uint32_t version;        /* OSC2GAZE_VERSION                                 */
    uint64_t seq;            /* odd while writing (seqlock)                      */
    uint64_t qpc;            /* QueryPerformanceCounter at write                 */
    uint32_t valid;          /* OSC2GAZE_VALID_* bits                            */
    uint32_t flags;          /* reserved for future use                          */

    float    center_q[4];    /* x,y,z,w  OpenXR right-handed (+X right +Y up -Z fwd) */
    float    left_q[4];      /* per-eye, same convention                         */
    float    right_q[4];
    float    left_open;      /* 0 = closed, 1 = open                             */
    float    right_open;
    float    origin[3];      /* gaze origin (meters) in HMD-local, OpenXR axes   */
    float    pitch_deg;      /* VRChat convention: +down                         */
    float    yaw_deg;        /* VRChat convention: +right                        */

    uint32_t timeout_ms;     /* staleness threshold for the readers              */
    uint32_t writer_pid;
    uint32_t cfg_flags;      /* OSC2GAZE_CFG_* bits                              */
    uint32_t reserved0;

    /* Readers stamp these so the GUI can show "layer/driver attached". */
    uint64_t reader_xr_frames;
    uint64_t reader_xr_qpc;
    uint64_t reader_drv_frames;
    uint64_t reader_drv_qpc;

    uint8_t  pad[96];        /* zero; keeps the struct at 256 bytes              */
} OSC2GazeSample;

#ifdef __cplusplus
static_assert(sizeof(OSC2GazeSample) == OSC2GAZE_SHM_BYTES, "OSC2GazeSample must be 256 bytes");
#endif

#if defined(_WIN32) && defined(__cplusplus)
/* ---------------------------------------------------------------------------
 *  Header-only reader. Usage:
 *
 *      Osc2GazeShmReader reader;
 *      reader.open();                      // retries internally, cheap
 *      OSC2GazeSample s;
 *      if (reader.read(s)) { ... }         // false = no mapping / nothing yet
 *      double age = reader.age_ms(s);      // seconds since the write
 * ------------------------------------------------------------------------- */
#include <windows.h>
#include <string.h>
#include <atomic>

class Osc2GazeShmReader
{
public:
    Osc2GazeShmReader() : m_map(nullptr), m_view(nullptr), m_writable(false), m_lastTry(0) {}
    ~Osc2GazeShmReader() { close(); }

    Osc2GazeShmReader(const Osc2GazeShmReader&) = delete;
    Osc2GazeShmReader& operator=(const Osc2GazeShmReader&) = delete;

    /* Opens (or re-opens) the mapping. Returns true when a view is available. */
    bool open()
    {
        if (m_view) return true;
        uint64_t now = now_qpc();
        /* Back off to one attempt per 250 ms so readers can poll every frame. */
        if (now && m_lastTry && ticks_to_ms(now - m_lastTry) < 250.0) return false;
        m_lastTry = now ? now : 1;

        m_map = OpenFileMappingA(FILE_MAP_ALL_ACCESS, FALSE, OSC2GAZE_SHM_NAME);
        m_writable = true;
        if (!m_map) {
            m_map = OpenFileMappingA(FILE_MAP_READ, FALSE, OSC2GAZE_SHM_NAME);
            m_writable = false;
        }
        if (!m_map) return false;

        m_view = MapViewOfFile(m_map, m_writable ? FILE_MAP_ALL_ACCESS : FILE_MAP_READ, 0, 0, OSC2GAZE_SHM_BYTES);
        if (!m_view) {
            CloseHandle(m_map);
            m_map = nullptr;
            return false;
        }
        return true;
    }

    void close()
    {
        if (m_view) { UnmapViewOfFile(m_view); m_view = nullptr; }
        if (m_map) { CloseHandle(m_map); m_map = nullptr; }
        m_writable = false;
    }

    bool is_open() const { return m_view != nullptr; }

    /* Seqlock read: copies the sample, rejects torn writes. */
    bool read(OSC2GazeSample& out)
    {
        if (!open()) return false;
        const volatile OSC2GazeSample* src = (const volatile OSC2GazeSample*)m_view;
        for (int attempt = 0; attempt < 8; ++attempt) {
            uint64_t s1 = src->seq;
            if (s1 & 1ull) { Sleep(0); continue; }
            memcpy((void*)&out, (const void*)src, sizeof(OSC2GazeSample));
            uint64_t s2 = src->seq;
            if (s1 == s2 && !(s2 & 1ull)) {
                if (out.magic != OSC2GAZE_MAGIC || out.version != OSC2GAZE_VERSION) return false;
                return true;
            }
        }
        return false;
    }

    /* ms since the sample was published (infinity-ish when qpc is unknown). */
    double age_ms(const OSC2GazeSample& s) const
    {
        if (!s.qpc) return 1e9;
        uint64_t now = now_qpc();
        if (!now || now < s.qpc) return 1e9;
        return ticks_to_ms(now - s.qpc);
    }

    /* Age limit for the sample; falls back to 1 second when the writer is silent. */
    static double fresh_limit_ms(const OSC2GazeSample& s)
    {
        double t = s.timeout_ms ? (double)s.timeout_ms : 1000.0;
        return t < OSC2GAZE_MIN_FRESH_MS ? OSC2GAZE_MIN_FRESH_MS : t;
    }

    bool is_fresh(const OSC2GazeSample& s) const { return age_ms(s) <= fresh_limit_ms(s); }

    /* Best-effort liveness stamp for the GUI ("OpenXR layer attached"). */
    void stamp_heartbeat(bool openxr)
    {
        if (!m_writable || !m_view) return;
        OSC2GazeSample* dst = (OSC2GazeSample*)m_view;
        uint64_t now = now_qpc();
        if (openxr) { InterlockedIncrement64((volatile LONG64*)&dst->reader_xr_frames); dst->reader_xr_qpc = now; }
        else        { InterlockedIncrement64((volatile LONG64*)&dst->reader_drv_frames); dst->reader_drv_qpc = now; }
    }

    static uint64_t now_qpc()
    {
        LARGE_INTEGER li;
        if (!QueryPerformanceCounter(&li)) return 0;
        return (uint64_t)li.QuadPart;
    }

    static double ticks_to_ms(uint64_t ticks)
    {
        LARGE_INTEGER f;
        if (!QueryPerformanceFrequency(&f) || !f.QuadPart) return 0.0;
        return (double)ticks * 1000.0 / (double)f.QuadPart;
    }

private:
    HANDLE m_map;
    void*  m_view;
    bool   m_writable;
    uint64_t m_lastTry;
};
#endif /* _WIN32 && __cplusplus */

#endif /* OSC2GAZE_SHM_H */
