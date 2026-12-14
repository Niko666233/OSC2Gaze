"""OSC 地址 -> 注视状态。

默认支持 VRChat 官方文档里全部的眼追地址（EyeTrackVR / Cymple 等外设的
VRChat 输出就是这一套），另外支持配置里的自定义映射表，用来接那些地址
不标准或参数顺序不同的发送端。
"""

from __future__ import annotations

import time
from typing import Any, Dict, Iterable, List, Sequence

from .mathutil import vec_to_pitch_yaw

__all__ = ["GazeState", "MappingTable", "BUILTIN_KINDS"]

# 内置支持的种类（自定义映射表可以复用）
BUILTIN_KINDS = (
    "left_right_pitch_yaw",     # 4 floats: lp, ly, rp, ry
    "center_pitch_yaw",         # 2 floats: p, y
    "center_pitch_yaw_dist",    # 3 floats: p, y, dist
    "center_vec",               # 3 floats: x, y, z（Unity 轴向）
    "center_vec_full",          # 3 floats: x, y, z（长度 = 距离）
    "left_right_vec",           # 6 floats
    "center_normalized_xy",     # 2 floats: x, y ∈ [-1,1]（右正 / 上正），按 max_deg 换算
    "eyes_closed",              # 1 float 0..1（1 = 闭）
    "eyes_open",                # 1 float 0..1（1 = 睁，内部取反）
    # 单轴（一次只来一个 float 的设备，例如 VRChat 头像参数）
    "center_yaw", "center_pitch",
    "left_yaw", "left_pitch",
    "right_yaw", "right_pitch",
)

# 默认把 ±1 归一化值当作 ±30°
DEFAULT_AXIS_MAX_DEG = 30.0

# VRCFT 的「眼睑展开」数值以 0.75 为中立睁眼（0 = 闭，1 = 瞪到最大）
LID_NEUTRAL = 0.75

# VRChat 头像参数（Cymple / VRCFT 一类设备直接发这套，v1 与 v2 两种前缀都存在）
_AVATAR_AXIS: Dict[str, str] = {
    "/avatar/parameters/EyesX": "center_yaw",
    "/avatar/parameters/EyesY": "center_pitch",
    "/avatar/parameters/LeftEyeX": "left_yaw",
    "/avatar/parameters/LeftEyeY": "left_pitch",
    "/avatar/parameters/RightEyeX": "right_yaw",
    "/avatar/parameters/RightEyeY": "right_pitch",
    "/avatar/parameters/v2/EyeX": "center_yaw",
    "/avatar/parameters/v2/EyeY": "center_pitch",
    "/avatar/parameters/v2/EyeLeftX": "left_yaw",
    "/avatar/parameters/v2/EyeLeftY": "left_pitch",
    "/avatar/parameters/v2/EyeRightX": "right_yaw",
    "/avatar/parameters/v2/EyeRightY": "right_pitch",
    # 眼睑开合（1 = 睁）。v2 的 EyeLid 与 v1 的 Expanded* 都以 0.75 为中立睁眼
    "/avatar/parameters/v2/EyeOpenLeft": "left_open",
    "/avatar/parameters/v2/EyeOpenRight": "right_open",
    "/avatar/parameters/v2/EyeOpen": "both_open",
    "/avatar/parameters/v2/EyeLidLeft": "left_lid",
    "/avatar/parameters/v2/EyeLidRight": "right_lid",
    "/avatar/parameters/v2/EyeLid": "both_lid",
    "/avatar/parameters/v2/EyeClosedLeft": "left_closed",
    "/avatar/parameters/v2/EyeClosedRight": "right_closed",
    "/avatar/parameters/v2/EyeClosed": "both_closed",
    "/avatar/parameters/LeftEyeLid": "left_open",
    "/avatar/parameters/RightEyeLid": "right_open",
    "/avatar/parameters/CombinedEyeLid": "both_open",
    "/avatar/parameters/LeftEyeLidExpanded": "left_lid",
    "/avatar/parameters/RightEyeLidExpanded": "right_lid",
    "/avatar/parameters/EyeLidExpanded": "both_lid",
    "/avatar/parameters/LeftEyeLidExpandedSqueeze": "left_lid",
    "/avatar/parameters/RightEyeLidExpandedSqueeze": "right_lid",
    "/avatar/parameters/EyeLidExpandedSqueeze": "both_lid",
}

_BUILTIN: Dict[str, str] = {
    "/tracking/eye/LeftRightPitchYaw": "left_right_pitch_yaw",
    "/tracking/eye/CenterPitchYaw": "center_pitch_yaw",
    "/tracking/eye/CenterPitchYawDist": "center_pitch_yaw_dist",
    "/tracking/eye/CenterVec": "center_vec",
    "/tracking/eye/CenterVecFull": "center_vec_full",
    "/tracking/eye/LeftRightVec": "left_right_vec",
    "/tracking/eye/EyesClosedAmount": "eyes_closed",
}
_BUILTIN.update(_AVATAR_AXIS)


def _f(args: Sequence[Any], i: int, default: float = 0.0) -> float:
    try:
        return float(args[i])
    except (IndexError, TypeError, ValueError):
        return default


class GazeState:
    """最近一次解析出来的注视数据（未平滑、未做增益）。"""

    __slots__ = (
        "center_pitch", "center_yaw",
        "left_pitch", "left_yaw",
        "right_pitch", "right_yaw",
        "have_center", "have_left", "have_right",
        "eyes_closed", "have_openness",
        "left_open", "right_open",
        "left_open_explicit", "right_open_explicit",
        "simulated", "last_address", "last_time",
    )

    def __init__(self) -> None:
        self.center_pitch = 0.0
        self.center_yaw = 0.0
        self.left_pitch = 0.0
        self.left_yaw = 0.0
        self.right_pitch = 0.0
        self.right_yaw = 0.0
        self.have_center = False
        self.have_left = False
        self.have_right = False
        self.eyes_closed = 0.0
        self.have_openness = False
        self.left_open = 1.0
        self.right_open = 1.0
        self.left_open_explicit = False
        self.right_open_explicit = False
        self.simulated = False
        self.last_address = ""
        self.last_time = 0.0

    def reset(self) -> None:
        self.__init__()  # type: ignore[misc]

    def clear_data(self) -> None:
        """设备断流时调用：数据标志清零，保留 last_address 便于排查。"""
        self.have_center = self.have_left = self.have_right = False
        self.have_openness = False

    def set_left_right(self, lp: float, ly: float, rp: float, ry: float) -> None:
        self.left_pitch, self.left_yaw = lp, ly
        self.right_pitch, self.right_yaw = rp, ry
        self.have_left = self.have_right = True
        self.center_pitch = (lp + rp) * 0.5
        self.center_yaw = (ly + ry) * 0.5
        self.have_center = True

    def set_center(self, p: float, y: float) -> None:
        self.center_pitch, self.center_yaw = p, y
        self.have_center = True
        # 只有中心数据时，双眼沿用中心值，避免下游拿不到单眼。
        if not self.have_left:
            self.left_pitch, self.left_yaw = p, y
        if not self.have_right:
            self.right_pitch, self.right_yaw = p, y

    def set_open(self, target: str, value: float) -> None:
        """眼睑开合（1 = 睁）。target 取 left / right / both。

        Cymple 这类设备会同时发合并值（EyeLid）与单眼值（EyeLidLeft/Right），
        所以合并值只在对应眼还没收到单眼数据时才生效——否则闭一只眼会把两只眼
        一起压到 0（曾实测两只眼永远同步）。
        """
        value = 0.0 if value < 0.0 else 1.0 if value > 1.0 else value
        if target in ("left", "both") and (target == "left" or not self.left_open_explicit):
            self.left_open = value
            if target == "left":
                self.left_open_explicit = True
        if target in ("right", "both") and (target == "right" or not self.right_open_explicit):
            self.right_open = value
            if target == "right":
                self.right_open_explicit = True
        self.eyes_closed = 1.0 - (self.left_open + self.right_open) * 0.5
        self.have_openness = True

    def set_axis(self, target: str, axis: str, value: float) -> None:
        """单轴更新（设备一次只发一个分量时用，例如 /avatar/parameters/EyesX）。"""
        if target == "center":
            if axis == "yaw":
                self.center_yaw = value
            else:
                self.center_pitch = value
            self.have_center = True
            if not self.have_left:
                if axis == "yaw":
                    self.left_yaw = value
                else:
                    self.left_pitch = value
            if not self.have_right:
                if axis == "yaw":
                    self.right_yaw = value
                else:
                    self.right_pitch = value
            return

        if target == "left":
            if axis == "yaw":
                self.left_yaw = value
            else:
                self.left_pitch = value
            self.have_left = True
        elif target == "right":
            if axis == "yaw":
                self.right_yaw = value
            else:
                self.right_pitch = value
            self.have_right = True

        # 双眼都到过就顺手算中心（只发单眼的设备也能有中心注视）
        if self.have_left and self.have_right:
            if axis == "yaw":
                self.center_yaw = (self.left_yaw + self.right_yaw) * 0.5
            else:
                self.center_pitch = (self.left_pitch + self.right_pitch) * 0.5
            self.have_center = True

    def snapshot(self) -> Dict[str, Any]:
        return {
            "center_pitch": self.center_pitch,
            "center_yaw": self.center_yaw,
            "left_pitch": self.left_pitch,
            "left_yaw": self.left_yaw,
            "right_pitch": self.right_pitch,
            "right_yaw": self.right_yaw,
            "have_center": self.have_center,
            "have_left": self.have_left,
            "have_right": self.have_right,
            "eyes_closed": self.eyes_closed,
            "have_openness": self.have_openness,
            "left_open": self.left_open,
            "right_open": self.right_open,
            "simulated": self.simulated,
            "last_address": self.last_address,
        }


class MappingTable:
    """把 OSC 消息应用到 GazeState 上。

    custom 里每一项：
        {"address": "/foo", "kind": "center_pitch_yaw",
         "indices": [0, 1], "scale": 1.0, "invert_pitch": false, "invert_yaw": false}
    indices 为该 kind 按顺序取的参数下标（默认按 kind 的自然顺序）。
    """

    def __init__(self, custom: Iterable[Dict[str, Any]] | None = None) -> None:
        self.custom: List[Dict[str, Any]] = [dict(c) for c in (custom or []) if c.get("address")]

    # -- 公共接口 ---------------------------------------------------------
    def apply(self, state: GazeState, address: str, args: Sequence[Any], now: float | None = None) -> bool:
        kind = None
        indices = None
        scale = 1.0
        max_deg = DEFAULT_AXIS_MAX_DEG
        invert_p = invert_y = False

        # 自定义映射优先，便于覆盖内置 / 预设
        for entry in self.custom:
            if entry["address"] == address:
                kind = entry.get("kind") or "center_pitch_yaw"
                indices = entry.get("indices")
                scale = float(entry.get("scale", 1.0))
                max_deg = float(entry.get("max_deg", DEFAULT_AXIS_MAX_DEG))
                invert_p = bool(entry.get("invert_pitch", False))
                invert_y = bool(entry.get("invert_yaw", False))
                break
        if kind is None:
            kind = _BUILTIN.get(address)
        if kind is None:
            return False

        if not self._extract(state, kind, args, indices, scale, invert_p, invert_y, max_deg):
            return False

        state.last_time = time.monotonic() if now is None else now
        state.last_address = address
        return True

    # -- 内部 -------------------------------------------------------------
    @staticmethod
    def _extract(state: GazeState, kind: str, args: Sequence[Any], indices,
                 scale: float, invert_p: bool, invert_y: bool, max_deg: float = 30.0) -> bool:
        idx = list(indices) if indices else None

        def get(n: int, default: float = 0.0) -> float:
            i = idx[n] if idx and n < len(idx) else n
            return _f(args, i, default) * scale

        # 只有 custom 条目才需要额外取反；内置地址一律原样。
        sp = -1.0 if invert_p else 1.0
        sy = -1.0 if invert_y else 1.0

        if kind == "left_right_pitch_yaw":
            state.set_left_right(get(0) * sp, get(1) * sy, get(2) * sp, get(3) * sy)
            return True
        if kind in ("center_pitch_yaw", "center_pitch_yaw_dist"):
            state.set_center(get(0) * sp, get(1) * sy)
            return True
        if kind in ("center_vec", "center_vec_full"):
            p, y = vec_to_pitch_yaw(get(0), get(1), get(2))
            state.set_center(p * sp, y * sy)
            return True
        if kind == "left_right_vec":
            lp, ly = vec_to_pitch_yaw(get(0), get(1), get(2))
            rp, ry = vec_to_pitch_yaw(get(3), get(4), get(5))
            state.set_left_right(lp * sp, ly * sy, rp * sp, ry * sy)
            return True
        if kind == "eyes_closed":
            state.set_open("both", 1.0 - get(0))
            return True
        if kind == "eyes_open":
            state.set_open("both", get(0))
            return True
        if kind in ("left_open", "right_open", "both_open",
                    "left_lid", "right_lid", "both_lid",
                    "left_closed", "right_closed", "both_closed"):
            target, _, mode = kind.rpartition("_")
            v = get(0) * scale
            if mode == "lid":            # 眼睑值：0.75 为中立睁眼
                v = v / LID_NEUTRAL
            elif mode == "closed":
                v = 1.0 - v
            state.set_open(target, v)
            return True
        if kind == "center_normalized_xy":
            limit = float(max_deg) if max_deg else DEFAULT_AXIS_MAX_DEG
            x = max(-1.0, min(1.0, get(0)))    # 右正
            y = max(-1.0, min(1.0, get(1)))    # 上正
            state.set_center(-y * limit * sp, x * limit * sy)
            return True
        if kind in ("center_yaw", "center_pitch", "left_yaw", "left_pitch",
                    "right_yaw", "right_pitch"):
            limit = float(max_deg) if max_deg else DEFAULT_AXIS_MAX_DEG
            target, _, axis = kind.rpartition("_")
            v = get(0) * limit
            # 输入约定：+X = 右，+Y = 上；我们的 pitch 正 = 下，所以纵向要取反
            value = v * sy if axis == "yaw" else -v * sp
            state.set_axis(target, axis, value)
            return True
        return False
