"""共享内存监视器：直接读 Local\\OSC2GazeShm_v1，验证桥接是否在正确输出。

    python tools/shm_watch.py
    python tools/shm_watch.py --hz 4      # 慢一点看

能看到 seq / 数据年龄 / valid 位 / 角度 / 四元数 / 眼睑 / 读取端心跳，
是不开游戏时确认"数据真的写进去了"的最直接办法。
"""

from __future__ import annotations

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bridge"))

from osc2gaze.shm import (VALID_CENTER, VALID_LEFT, VALID_OPENNESS, VALID_RIGHT,
                          VALID_SIMULATED, ShmReader)  # noqa: E402


def flags(valid: int) -> str:
    names = []
    for bit, name in ((VALID_CENTER, "C"), (VALID_LEFT, "L"), (VALID_RIGHT, "R"),
                      (VALID_OPENNESS, "O"), (VALID_SIMULATED, "S")):
        if valid & bit:
            names.append(name)
    return "".join(names) or "-"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="共享内存监视器")
    ap.add_argument("--hz", type=float, default=5.0)
    ap.add_argument("--count", type=int, default=0, help="抓多少帧后退出（0 = 一直跑）")
    args = ap.parse_args(argv)

    reader = ShmReader()
    if not reader.open():
        print("打不开 Local\\OSC2GazeShm_v1 —— 桥接还没启动？")
        return 1

    print("seq     age(ms)  valid  pitch   yaw     quat(x,y,z,w)                 open  reader帧(xr/drv)")
    n = 0
    try:
        while True:
            s = reader.read()
            if s is None:
                print("（读到无效数据，等下一帧）")
            else:
                q = s.center_q
                print(f"{s.seq:<7} {s.age_ms():7.1f}  {flags(int(s.valid)):<5}  "
                      f"{s.pitch:+6.2f}  {s.yaw:+6.2f}  "
                      f"({q[0]:+.3f},{q[1]:+.3f},{q[2]:+.3f},{q[3]:+.3f})  "
                      f"{s.left_open:.2f}  {s.reader_xr_frames}/{s.reader_drv_frames}")
            n += 1
            if args.count and n >= args.count:
                break
            time.sleep(1.0 / max(0.5, args.hz))
    except KeyboardInterrupt:
        pass
    finally:
        reader.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
