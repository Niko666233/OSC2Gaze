"""角度 / 四元数工具。

坐标系约定（两边都写过，别搞混）：

* VRChat / Unity（OSC 输入）：左手系，+X 右、+Y 上、+Z 前；pitch 正 = 向下，
  yaw 正 = 向右。
* OpenXR / OpenVR（输出）：右手系，+X 右、+Y 上、-Z 前。

因为两者的"上"和"右"同向，只有"前"相差一个符号，所以同一个方向向量
在两个坐标系里的表达式只差 z 的符号：

    dir_unity = ( cos(p)sin(y), -sin(p),  cos(p)cos(y) )
    dir_xr    = ( cos(p)sin(y), -sin(p), -cos(p)cos(y) )

四元数按 OpenXR 约定构造：R = Ry(-yaw) * Rx(-pitch)，即把 (0,0,-1)
（正前方）旋到注视方向上，不带 roll。
"""

from __future__ import annotations

import math
from typing import Tuple

__all__ = [
    "pitch_yaw_to_dir",
    "pitch_yaw_to_quat",
    "quat_rotate",
    "quat_mul",
    "quat_normalize",
    "vec_to_pitch_yaw",
]

Quat = Tuple[float, float, float, float]


def pitch_yaw_to_dir(pitch_deg: float, yaw_deg: float) -> Tuple[float, float, float]:
    """VRChat（pitch 向下为正 / yaw 向右为正）-> 单位方向向量（OpenXR/OpenVR 轴向）。"""
    p = math.radians(pitch_deg)
    y = math.radians(yaw_deg)
    cp, sp = math.cos(p), math.sin(p)
    return (cp * math.sin(y), -sp, -cp * math.cos(y))


def quat_mul(a: Quat, b: Quat) -> Quat:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )


def quat_normalize(q: Quat) -> Quat:
    n = math.sqrt(sum(c * c for c in q))
    if n <= 1e-12:
        return (0.0, 0.0, 0.0, 1.0)
    return (q[0] / n, q[1] / n, q[2] / n, q[3] / n)


def pitch_yaw_to_quat(pitch_deg: float, yaw_deg: float) -> Quat:
    """VRChat 角度 -> OpenXR 姿态四元数 (x, y, z, w)。"""
    hy = math.radians(-yaw_deg) * 0.5
    hp = math.radians(-pitch_deg) * 0.5
    qy = (0.0, math.sin(hy), 0.0, math.cos(hy))
    qx = (math.sin(hp), 0.0, 0.0, math.cos(hp))
    return quat_normalize(quat_mul(qy, qx))


def quat_rotate(q: Quat, v: Tuple[float, float, float]) -> Tuple[float, float, float]:
    """用四元数旋转一个向量（v' = q * v * q^-1，用展开式）。"""
    x, y, z, w = q
    vx, vy, vz = v
    # t = 2 * (q_vec x v)
    tx = 2.0 * (y * vz - z * vy)
    ty = 2.0 * (z * vx - x * vz)
    tz = 2.0 * (x * vy - y * vx)
    return (
        vx + w * tx + (y * tz - z * ty),
        vy + w * ty + (z * tx - x * tz),
        vz + w * tz + (x * ty - y * tx),
    )


def vec_to_pitch_yaw(vx: float, vy: float, vz: float) -> Tuple[float, float]:
    """VRChat 的 HMD 局部方向向量（+Z 前）-> (pitch, yaw) 度。

    /tracking/eye/CenterVec 之类发的是 Unity 轴向，所以这里按 +Z 前反算。
    """
    n = math.sqrt(vx * vx + vy * vy + vz * vz)
    if n <= 1e-9:
        return (0.0, 0.0)
    vx, vy, vz = vx / n, vy / n, vz / n
    pitch = -math.degrees(math.asin(max(-1.0, min(1.0, vy))))
    yaw = math.degrees(math.atan2(vx, vz))
    return (pitch, yaw)
