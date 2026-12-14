"""平滑滤波。

眼追外设（尤其基于摄像头的 EyeTrackVR）抖动很大，直接把原始角度喂给
头显/游戏会让人头晕，所以默认开启 One Euro（在慢速注视时重平滑、快速
扫视时低延迟）。
"""

from __future__ import annotations

import math
import time
from typing import Dict

__all__ = ["OneEuroFilter", "Smoother"]


class OneEuroFilter:
    """Casiez 等人的 One Euro 滤波器（标量版）。"""

    __slots__ = ("min_cutoff", "beta", "d_cutoff", "_x_prev", "_dx_prev", "_t_prev")

    def __init__(self, min_cutoff: float = 1.2, beta: float = 0.03, d_cutoff: float = 1.0) -> None:
        self.min_cutoff = float(min_cutoff)
        self.beta = float(beta)
        self.d_cutoff = float(d_cutoff)
        self._x_prev: float | None = None
        self._dx_prev = 0.0
        self._t_prev: float | None = None

    def reset(self) -> None:
        self._x_prev = None
        self._dx_prev = 0.0
        self._t_prev = None

    @staticmethod
    def _alpha(cutoff: float, dt: float) -> float:
        tau = 1.0 / (2.0 * math.pi * max(cutoff, 1e-6))
        return 1.0 / (1.0 + tau / max(dt, 1e-6))

    def __call__(self, x: float, t: float | None = None) -> float:
        now = time.monotonic() if t is None else t
        if self._x_prev is None or self._t_prev is None:
            self._x_prev = float(x)
            self._t_prev = now
            return float(x)

        dt = max(now - self._t_prev, 1e-4)
        self._t_prev = now

        dx = (x - self._x_prev) / dt
        a_d = self._alpha(self.d_cutoff, dt)
        dx_hat = a_d * dx + (1.0 - a_d) * self._dx_prev
        self._dx_prev = dx_hat

        cutoff = self.min_cutoff + self.beta * abs(dx_hat)
        a = self._alpha(cutoff, dt)
        x_hat = a * x + (1.0 - a) * self._x_prev
        self._x_prev = x_hat
        return x_hat


class Smoother:
    """按通道名维护滤波状态，mode: none / ema / oneeuro。"""

    def __init__(self, mode: str = "oneeuro", alpha: float = 0.55,
                 min_cutoff: float = 1.2, beta: float = 0.03) -> None:
        self.mode = mode
        self.alpha = float(alpha)
        self.min_cutoff = float(min_cutoff)
        self.beta = float(beta)
        self._state: Dict[str, object] = {}

    def reset(self) -> None:
        self._state.clear()

    def update(self, key: str, value: float, t: float) -> float:
        if self.mode == "none":
            return float(value)

        if self.mode == "ema":
            prev = self._state.get(key)
            if prev is None:
                self._state[key] = float(value)
                return float(value)
            a = max(0.01, min(1.0, self.alpha))
            out = a * float(value) + (1.0 - a) * float(prev)
            self._state[key] = out
            return out

        filt = self._state.get(key)
        if filt is None:
            filt = OneEuroFilter(self.min_cutoff, self.beta)
            self._state[key] = filt
        return filt(float(value), t)  # type: ignore[operator]
