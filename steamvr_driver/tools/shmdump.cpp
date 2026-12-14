/* ============================================================================
 *  OSC2Gaze - shmdump.exe
 *
 *  集成验证工具：打开 Local\OSC2GazeShm_v1，按 10 Hz 连续打印 20 帧解码结果。
 *  没有 Python 写入端时打印 "shm not present" 并以退出码 0 结束。
 * ==========================================================================*/
#include "../../shared/osc2gaze_shm.h"

#include <stdio.h>
#include <string.h>

static void DecodeValid(unsigned v, char* out, size_t n)
{
    out[0] = '\0';
    if (v & OSC2GAZE_VALID_CENTER)    strcat_s(out, n, "C");
    if (v & OSC2GAZE_VALID_LEFT)      strcat_s(out, n, "L");
    if (v & OSC2GAZE_VALID_RIGHT)     strcat_s(out, n, "R");
    if (v & OSC2GAZE_VALID_OPENNESS)  strcat_s(out, n, "O");
    if (v & OSC2GAZE_VALID_SIMULATED) strcat_s(out, n, "S");
    if (!out[0])                      strcat_s(out, n, "-");
}

static void DecodeCfg(unsigned v, char* out, size_t n)
{
    out[0] = '\0';
    if (v & OSC2GAZE_CFG_ENABLED)  strcat_s(out, n, "ENABLED");
    if (v & OSC2GAZE_CFG_OPENNESS) {
        if (out[0]) strcat_s(out, n, "+");
        strcat_s(out, n, "OPENNESS");
    }
    if (!out[0]) strcat_s(out, n, "-");
}

int main()
{
    Osc2GazeShmReader reader;

    /* open() 内部带 250ms 重试退避，外圈再给 ~1.2s 让刚启动的写入端就绪 */
    bool opened = false;
    for (int attempt = 0; attempt < 5; ++attempt) {
        if (reader.open()) {
            opened = true;
            break;
        }
        Sleep(250);
    }
    if (!opened) {
        printf("shm not present\n");
        return 0;
    }

    OSC2GazeSample s = {};
    if (!reader.read(s)) {
        /* 映射存在但还没有合法样本（写入端刚创建/还没写第一帧） */
        printf("shm present but no valid sample yet\n");
        return 0;
    }

    printf("attached to %s (%u bytes, writer_pid=%u)\n", OSC2GAZE_SHM_NAME,
           (unsigned)OSC2GAZE_SHM_BYTES, s.writer_pid);

    for (int i = 1; i <= 20; ++i) {
        if (reader.read(s)) {
            const double age = reader.age_ms(s);
            const bool fresh = reader.is_fresh(s);

            char valid[16], cfg[32];
            DecodeValid(s.valid, valid, sizeof(valid));
            DecodeCfg(s.cfg_flags, cfg, sizeof(cfg));

            printf("[%2d/20] seq=%-6llu age=%7.1fms %s valid=%-5s pitch=%+7.2f yaw=%+7.2f "
                   "quat=(%+.3f,%+.3f,%+.3f,%+.3f) open=(L %.2f R %.2f) cfg=%s\n",
                   i, (unsigned long long)s.seq, age, fresh ? "fresh" : "STALE",
                   valid, (double)s.pitch_deg, (double)s.yaw_deg,
                   (double)s.center_q[0], (double)s.center_q[1],
                   (double)s.center_q[2], (double)s.center_q[3],
                   (double)s.left_open, (double)s.right_open, cfg);
        } else {
            printf("[%2d/20] read failed (torn seq or sample invalidated)\n", i);
        }

        reader.stamp_heartbeat(false);
        if (i < 20)
            Sleep(100); // 10 Hz
    }

    printf("done\n");
    return 0;
}
