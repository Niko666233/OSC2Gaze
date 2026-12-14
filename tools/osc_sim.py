"""独立 OSC 眼追模拟器（不开 GUI 也能造数据）。

    python tools/osc_sim.py --port 9003                    # 正弦，默认 60Hz
    python tools/osc_sim.py --mode saccade --amp 25 --hz 90
    python tools/osc_sim.py --mode manual --pitch -10 --yaw 15 --closed 0.8

发出的就是 VRChat 官方格式（/tracking/eye/LeftRightPitchYaw + EyesClosedAmount），
所以它等价于一个"虚拟外设"，可以用来验证桥接、OpenXR 层、SteamVR 驱动。
"""

from __future__ import annotations

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bridge"))

from osc2gaze.simulator import MODES, GazeSimulator  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="OSC 眼追模拟器")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=9003)
    ap.add_argument("--mode", default="sine", choices=MODES)
    ap.add_argument("--amp", type=float, default=18.0, help="幅度（度）")
    ap.add_argument("--freq", type=float, default=0.25, help="波形频率（Hz）")
    ap.add_argument("--hz", type=float, default=60.0, help="发送频率")
    ap.add_argument("--no-blink", action="store_true")
    ap.add_argument("--blink-period", type=float, default=4.0)
    ap.add_argument("--pitch", type=float, default=0.0, help="manual 模式俯仰")
    ap.add_argument("--yaw", type=float, default=0.0, help="manual 模式偏航")
    ap.add_argument("--closed", type=float, default=0.0, help="manual 模式闭眼 0..1")
    args = ap.parse_args(argv)

    sim = GazeSimulator(args.host, args.port, log=lambda m: print(m, flush=True))
    sim.mode = args.mode
    sim.amplitude = args.amp
    sim.freq = args.freq
    sim.hz = args.hz
    sim.blink = not args.no_blink
    sim.blink_period = args.blink_period
    sim.manual_pitch = args.pitch
    sim.manual_yaw = args.yaw
    sim.manual_closed = args.closed
    sim.start()
    print(f"发送到 {args.host}:{args.port}，模式 {sim.mode}，Ctrl+C 退出。", flush=True)
    try:
        while True:
            time.sleep(1.0)
            print(f"\r已发送 {sim.sent} 帧", end="", flush=True)
    except KeyboardInterrupt:
        print()
    finally:
        sim.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
