"""验证 tools/ 下的两个工具在真实运行中的输出（开发期自检）。"""

import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bridge"))

from osc2gaze.bridge import Bridge      # noqa: E402
from osc2gaze.config import Config      # noqa: E402
from osc2gaze.simulator import GazeSimulator  # noqa: E402

cfg = Config({
    "input": {"host": "127.0.0.1", "port": 19103},
    "forward": {"enabled": True, "host": "127.0.0.1", "port": 19100},
    "output": {"hz": 90, "timeout_ms": 800, "enabled": True, "openness": True},
    "filter": {"mode": "oneeuro"},
}, path=os.path.join(os.environ.get("TMPDIR", "."), "probe_test.json"))

bridge = Bridge(cfg, log=print)
bridge.start()
sim = GazeSimulator("127.0.0.1", 19103, log=print)
sim.start()
time.sleep(0.6)

print("\n=== osc_probe （假装成 VRChat，听转发端口）===")
for cmd in ([sys.executable, os.path.join(ROOT, "tools", "osc_probe.py"), "--port", "19100"],):
    try:
        subprocess.run(cmd, timeout=3, capture_output=True, text=True)
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or b"")
        if isinstance(out, bytes):
            out = out.decode("utf-8", "replace")
        print("\n".join(out.splitlines()[:8]))
        print("... (已截断)")

print("\n=== shm_watch ===")
try:
    proc = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "shm_watch.py"),
                           "--count", "4", "--hz", "8"], timeout=6, capture_output=True, text=True)
    print(proc.stdout.strip() or proc.stderr.strip())
except subprocess.TimeoutExpired as exc:
    print(exc.stdout)

sim.stop()
bridge.close()
print("\n完成")
