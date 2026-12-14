"""OSC2Gaze 启动器。

    python run.py              # 打开图形界面
    python run.py --headless   # 无界面运行桥接（可配 --sim 同时跑模拟器）
    python run.py --selftest   # 界面冒烟自测（不进入 mainloop）
"""

from __future__ import annotations

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from osc2gaze import APP_NAME, __version__          # noqa: E402
from osc2gaze import i18n                           # noqa: E402
from osc2gaze.bridge import Bridge                  # noqa: E402
from osc2gaze.config import Config                  # noqa: E402
from osc2gaze.simulator import GazeSimulator        # noqa: E402


def _headless(cfg: Config, with_sim: bool) -> int:
    def log(msg: str) -> None:
        print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)

    bridge = Bridge(cfg, log=log)
    bridge.start()
    sim = None
    if with_sim:
        sim = GazeSimulator(str(cfg.get("simulator", "host")), int(cfg.get("simulator", "port")), log=log)
        sim.mode = str(cfg.get("simulator", "mode", "sine"))
        sim.amplitude = float(cfg.get("simulator", "amplitude", 18.0))
        sim.start()

    log("Press Ctrl+C to quit." if i18n.get_lang() == i18n.EN else "按 Ctrl+C 退出。")
    try:
        while True:
            time.sleep(0.5)
            snap = bridge.snapshot()
            st = snap["stats"]
            ok = "yes" if snap["have_center"] and snap["age_ms"] < 900 else "no"
            if i18n.get_lang() == i18n.EN:
                print(f"\rvalid={ok} packets={st['packets']} fwd={st['forwarded']} "
                      f"pitch={snap['center_pitch']:+7.2f} yaw={snap['center_yaw']:+7.2f}   ",
                      end="", flush=True)
            else:
                ok_zh = "是" if ok == "yes" else "否"
                print(f"\r有效={ok_zh} "
                      f"收包={st['packets']} 转发={st['forwarded']} "
                      f"俯仰={snap['center_pitch']:+7.2f} 偏航={snap['center_yaw']:+7.2f}   ",
                      end="", flush=True)
    except KeyboardInterrupt:
        print()
    finally:
        if sim:
            sim.stop()
        bridge.close()
    return 0


def _selftest() -> int:
    """真起一次 Tk（不 mainloop），检查窗口和主要控件都建起来了。"""
    import tkinter as tk

    from osc2gaze.gui import App

    root = tk.Tk()
    root.withdraw()
    app = App(Config(None, path=os.path.join(os.path.dirname(__file__), "config.json")), root=root)
    report = []
    for _ in range(12):
        root.update()
        time.sleep(0.05)
    for name in ("nb", "txt", "btn_start", "btn_stop", "btn_sim_start", "lbl_status"):
        ok = hasattr(app, name)
        report.append(f"{name}: {'ok' if ok else 'MISSING'}")
    tabs = app.nb.tabs()
    report.append(f"tabs: {len(tabs)}")
    geom = (root.winfo_width(), root.winfo_height())
    report.append(f"window: {geom}")
    app.on_close()
    text = "\n".join(report)
    print(text)
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "selftest.txt")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(text + "\n")
    return 0 if all("MISSING" not in r for r in report) and len(tabs) == 4 else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=f"{APP_NAME} {__version__}")
    ap.add_argument("--headless", action="store_true", help="不打开界面，直接运行桥接")
    ap.add_argument("--sim", action="store_true", help="headless 时同时启动模拟器")
    ap.add_argument("--selftest", action="store_true", help="界面冒烟自测 / UI smoke test")
    ap.add_argument("--lang", choices=["zh", "en"], help="强制界面语言 / force UI language")
    args = ap.parse_args(argv)

    cfg = Config.load()
    i18n.set_lang(args.lang or cfg.get("ui", "lang", "") or i18n.detect())
    if args.selftest:
        return _selftest()
    if args.headless:
        return _headless(cfg, args.sim)

    from osc2gaze.gui import run as run_gui

    run_gui(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
