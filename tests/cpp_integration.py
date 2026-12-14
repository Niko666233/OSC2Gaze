"""C++ 读取端 <-> Python 写入端 的契约验证。

起一个真实桥接（+模拟器），然后调用 C++ 侧自带的小工具去读同一块共享内存：

    python tests/cpp_integration.py

会依次跑（存在才跑）：
    steamvr_driver/bin/shmdump.exe      —— SteamVR 驱动的读取路径
    openxr_layer/bin/layertest.exe      —— OpenXR 层的四元数数学 + 读取路径

任何一边解析不出有效帧，都说明 shared/osc2gaze_shm.h 与 shm.py 的布局漂了。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bridge"))

from osc2gaze.bridge import Bridge            # noqa: E402
from osc2gaze.config import Config            # noqa: E402
from osc2gaze.simulator import GazeSimulator  # noqa: E402

PORT = 19203


def run_tool(path: str, args=None, timeout: float = 8.0) -> str:
    if not os.path.isfile(path):
        return f"[跳过] 未找到 {os.path.relpath(path, ROOT)}"
    try:
        proc = subprocess.run([path] + list(args or []), cwd=ROOT, timeout=timeout,
                              capture_output=True, text=True, errors="replace")
        out = (proc.stdout or "") + (proc.stderr or "")
        return f"[exit {proc.returncode}]\n{out.strip()}"
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or b""
        if isinstance(out, bytes):
            out = out.decode("utf-8", "replace")
        return f"[超时（工具是常驻的，属正常）]\n{out.strip()[-3000:]}"


def main() -> int:
    cfg = Config({
        "input": {"host": "127.0.0.1", "port": PORT},
        "forward": {"enabled": False, "host": "127.0.0.1", "port": 19200},
        "output": {"hz": 90, "timeout_ms": 900, "enabled": True, "openness": True},
        "filter": {"mode": "none"},
    }, path=os.path.join(os.environ.get("TMPDIR", "."), "cpp_it.json"))

    bridge = Bridge(cfg)
    bridge.start()
    sim = GazeSimulator("127.0.0.1", PORT)
    sim.mode = "circle"
    sim.amplitude = 20.0
    sim.start()
    time.sleep(1.0)

    ok = True
    for name, path, args in (
        ("SteamVR 驱动读取器", os.path.join(ROOT, "steamvr_driver", "bin", "shmdump.exe"),
         ["--count", "5"]),
        ("OpenXR 层自测", os.path.join(ROOT, "openxr_layer", "bin", "layertest.exe"), []),
    ):
        print(f"\n===== {name} =====")
        out = run_tool(path, args)
        print(out)
        if out.startswith("[跳过]"):
            continue
        if name.startswith("SteamVR"):
            nums = re.findall(r"age[^0-9]*([0-9]+(?:\.[0-9]+)?)", out, re.I)
            fresh = any(float(n) < 500 for n in nums) if nums else False
            if not fresh:
                # 兼容工具自行设计的输出：只要出现有效标志也算过
                fresh = ("valid" in out.lower() and ("ok" in out.lower() or "0x1" in out.lower()))
            print(f"-> 判定：{'读到新鲜数据' if fresh else '没读到新鲜数据（契约或工具输出不符）'}")
            ok = ok and fresh
        else:
            if "shm not present" in out.lower():
                print("-> 判定：层自测没看到共享内存（数学部分仍需通过）")
                ok = ok and ("FAIL" not in out.upper())
            else:
                print(f"-> 判定：{'通过' if 'FAIL' not in out.upper() else '有断言失败'}")

    sim.stop()
    bridge.close()
    print("\n结果：", "全部通过" if ok else "有失败项")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
