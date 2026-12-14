"""OSC 眼追数据模拟器。

硬件还没到手时用它跑通整条链路：桥接转发 / 共享内存 / OpenXR 层 / SteamVR
驱动都能拿真实数据验证。发出的数据就是 VRChat 官方格式，所以也等于一个
"第三方外设"的替身。

模式：
    sine     左右上下正弦扫视（默认）
    circle   画圆
    saccade  随机跳视（模拟人眼扫视 + 微颤）
    manual   手动（GUI 滑块 / 代码设置）
"""

from __future__ import annotations

import math
import random
import threading
import time
from typing import Callable, Optional

from .osc import encode_message

__all__ = ["GazeSimulator", "MODES"]

MODES = ("sine", "circle", "saccade", "manual")


class GazeSimulator:
    def __init__(self, host: str = "127.0.0.1", port: int = 9003,
                 log: Optional[Callable[[str], None]] = None) -> None:
        self.host = host
        self.port = port
        self.log = log or (lambda _msg: None)

        self.mode = "sine"
        self.amplitude = 18.0       # 度
        self.freq = 0.25            # Hz
        self.hz = 60                # 发送频率
        self.blink = True
        self.blink_period = 4.0     # 秒

        # manual 模式的值（GUI 直接改）
        self.manual_pitch = 0.0
        self.manual_yaw = 0.0
        self.manual_closed = 0.0
        # 让正弦/随机模式也能被"接管"
        self.offset_pitch = 0.0
        self.offset_yaw = 0.0
        self.gain = 1.0

        self.sent = 0
        self.last_error = ""
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._sock = None
        self._t0 = time.monotonic()
        self._saccade = (0.0, 0.0)
        self._saccade_next = 0.0

    # -- 生命周期 ---------------------------------------------------------
    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        import socket

        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._stop.clear()
        self._t0 = time.monotonic()
        self._thread = threading.Thread(target=self._loop, name="osc-sim", daemon=True)
        self._thread.start()
        self.log(f"模拟器已启动 -> {self.host}:{self.port} 模式={self.mode}")

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1.0)
            self._thread = None
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        self.log("模拟器已停止")

    # -- 主循环 -----------------------------------------------------------
    def _loop(self) -> None:
        period = 1.0 / max(1.0, float(self.hz))
        next_t = time.monotonic()
        while not self._stop.is_set():
            now = time.monotonic()
            t = now - self._t0
            pitch, yaw = self._angles(t)
            closed = self._blink_amount(t)

            # 双眼带一点点会聚，方便下游检查左右眼是不是真的分开的
            lp, ly = pitch + 1.2, yaw + 1.0
            rp, ry = pitch - 1.2, yaw - 1.0
            try:
                self._send("/tracking/eye/LeftRightPitchYaw", lp, ly, rp, ry)
                self._send("/tracking/eye/EyesClosedAmount", closed)
                self.sent += 1
            except OSError as exc:  # pragma: no cover - 网络异常
                self.last_error = str(exc)
                time.sleep(0.25)

            next_t += period
            sleep = next_t - time.monotonic()
            if sleep > 0:
                time.sleep(sleep)
            else:
                next_t = time.monotonic()

    def _send(self, address: str, *args: float) -> None:
        if self._sock is None:
            return
        self._sock.sendto(encode_message(address, *args), (self.host, self.port))

    # -- 数据生成 ---------------------------------------------------------
    def _angles(self, t: float) -> tuple[float, float]:
        amp = max(0.0, float(self.amplitude))
        if self.mode == "manual":
            p, y = self.manual_pitch, self.manual_yaw
        elif self.mode == "circle":
            w = 2.0 * math.pi * max(0.01, float(self.freq))
            y = amp * math.cos(w * t)
            p = amp * 0.6 * math.sin(w * t)
        elif self.mode == "saccade":
            if t >= self._saccade_next:
                self._saccade = (random.uniform(-amp * 0.7, amp * 0.7),
                                 random.uniform(-amp, amp))
                self._saccade_next = t + random.uniform(0.35, 1.4)
            jump_p, jump_y = self._saccade
            jitter = 0.35 if self.mode == "saccade" else 0.0
            p = jump_p + random.uniform(-jitter, jitter)
            y = jump_y + random.uniform(-jitter, jitter)
        else:  # sine
            w = 2.0 * math.pi * max(0.01, float(self.freq))
            y = amp * math.sin(w * t)
            p = amp * 0.55 * math.sin(w * t * 1.7 + 1.1)
        return (p * self.gain + self.offset_pitch, y * self.gain + self.offset_yaw)

    def _blink_amount(self, t: float) -> float:
        if self.mode == "manual":
            return max(0.0, min(1.0, self.manual_closed))
        if not self.blink:
            return 0.0
        period = max(0.5, float(self.blink_period))
        phase = t % period
        # 每次眨眼 0.14 秒
        if phase < 0.14:
            return math.sin(phase / 0.14 * math.pi)
        return 0.0
