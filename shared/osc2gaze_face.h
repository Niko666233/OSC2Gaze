/* ============================================================================
 *  OSC2Gaze - shared memory contract: facial expressions (v1)
 *
 *  Writer : bridge/ (Python, mmap tagname "Local\\OSC2GazeFace_v1")
 *  Readers: openxr_layer/  (XR_HTC_facial_tracking implementation)
 *
 *  weights[] holds the HTC blend shape weightings, ordered exactly like the
 *  XrEyeExpressionHTC (0..13) and XrLipExpressionHTC (0..36) enums, eye
 *  first, lip second.
 *
 *  Keep this file byte-compatible with bridge/osc2gaze/face_shm.py.
 *  sizeof(OSC2GazeFaceSample) == 256, verified by static_assert below.
 * ==========================================================================*/
#ifndef OSC2GAZE_FACE_SHM_H
#define OSC2GAZE_FACE_SHM_H

#include <stdint.h>

#define OSC2GAZE_FACE_SHM_NAME   "Local\\OSC2GazeFace_v1"
#define OSC2GAZE_FACE_MAGIC      0x4643324Fu   /* 'O','2','C','F' little-endian */
#define OSC2GAZE_FACE_VERSION    1u
#define OSC2GAZE_FACE_SHM_BYTES  256u

#define OSC2GAZE_FACE_EYE_COUNT  14u
#define OSC2GAZE_FACE_LIP_COUNT  37u
#define OSC2GAZE_FACE_EXPR_COUNT (OSC2GAZE_FACE_EYE_COUNT + OSC2GAZE_FACE_LIP_COUNT)

/* fields.valid bits */
#define OSC2GAZE_FACE_VALID      0x00000001u  /* weights are populated          */
#define OSC2GAZE_FACE_ACTIVE     0x00000002u  /* tracking source is live        */

typedef struct OSC2GazeFaceSample {
    uint32_t magic;          /* OSC2GAZE_FACE_MAGIC                              */
    uint32_t version;        /* OSC2GAZE_FACE_VERSION                            */
    uint64_t seq;            /* odd while writing (seqlock)                      */
    uint64_t qpc;            /* QueryPerformanceCounter at write                 */
    uint32_t valid;          /* OSC2GAZE_FACE_* bits                             */
    uint32_t timeout_ms;     /* staleness threshold for the readers              */
    uint32_t eye_count;      /* == OSC2GAZE_FACE_EYE_COUNT                       */
    uint32_t lip_count;      /* == OSC2GAZE_FACE_LIP_COUNT                       */

    float    weights[OSC2GAZE_FACE_EXPR_COUNT];  /* eye 0..13, lip 14..50      */

    uint32_t writer_pid;
    uint8_t  pad[8];
} OSC2GazeFaceSample;

#ifdef __cplusplus
static_assert(sizeof(OSC2GazeFaceSample) == OSC2GAZE_FACE_SHM_BYTES,
              "OSC2GazeFaceSample must be 256 bytes");
#endif

#if defined(_WIN32) && defined(__cplusplus)
#include <windows.h>
#include <string.h>

class Osc2GazeFaceReader
{
public:
    Osc2GazeFaceReader() : m_map(nullptr), m_view(nullptr), m_lastTry(0) {}
    ~Osc2GazeFaceReader() { close(); }

    Osc2GazeFaceReader(const Osc2GazeFaceReader&) = delete;
    Osc2GazeFaceReader& operator=(const Osc2GazeFaceReader&) = delete;

    bool open()
    {
        if (m_view) return true;
        uint64_t now = now_qpc();
        if (now && m_lastTry && ticks_to_ms(now - m_lastTry) < 250.0) return false;
        m_lastTry = now ? now : 1;

        m_map = OpenFileMappingA(FILE_MAP_READ, FALSE, OSC2GAZE_FACE_SHM_NAME);
        if (!m_map) return false;
        m_view = MapViewOfFile(m_map, FILE_MAP_READ, 0, 0, OSC2GAZE_FACE_SHM_BYTES);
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
    }

    bool is_open() const { return m_view != nullptr; }

    /* Seqlock read; false when the mapping is missing, torn or the wrong version. */
    bool read(OSC2GazeFaceSample& out)
    {
        if (!open()) return false;
        const volatile OSC2GazeFaceSample* src = (const volatile OSC2GazeFaceSample*)m_view;
        for (int attempt = 0; attempt < 8; ++attempt) {
            uint64_t s1 = src->seq;
            if (s1 & 1ull) { Sleep(0); continue; }
            memcpy((void*)&out, (const void*)src, sizeof(OSC2GazeFaceSample));
            uint64_t s2 = src->seq;
            if (s1 == s2 && !(s2 & 1ull)) {
                if (out.magic != OSC2GAZE_FACE_MAGIC || out.version != OSC2GAZE_FACE_VERSION)
                    return false;
                return true;
            }
        }
        return false;
    }

    double age_ms(const OSC2GazeFaceSample& s) const
    {
        if (!s.qpc) return 1e9;
        uint64_t now = now_qpc();
        if (!now || now < s.qpc) return 1e9;
        return ticks_to_ms(now - s.qpc);
    }

    bool is_fresh(const OSC2GazeFaceSample& s) const
    {
        double limit = s.timeout_ms ? (double)s.timeout_ms : 1000.0;
        if (limit < 40.0) limit = 40.0;
        return age_ms(s) <= limit;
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
    void* m_view;
    uint64_t m_lastTry;
};
#endif /* _WIN32 && __cplusplus */

#endif /* OSC2GAZE_FACE_SHM_H */
