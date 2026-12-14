"""Cymple / VRCFT 面部参数 → XR_HTC_facial_tracking 权重。

映射思路参考 MIT 许可的 openxr_oscclient（DragonDreams / LordOfDragons 的
`olotFacialTracker.cpp`），但地址表换成 Cymple 实际发的那一套（VRCFT
Unified Expressions），并补上了它没做的眼睛四向与 0.75 中立点换算。

Cymple 除了眼动还发整套面部参数（`/avatar/parameters/v2/...` 与旧前缀各发一遍）。
这里只抽取 OpenXR HTC 面部扩展用得到的语义：14 个眼睛表情 + 37 个嘴部表情。
同命名空间里其它地址（VRCFT 的派生态、Toggle、Active 标志等）不在这里处理，
桥接会把它们当成“已识别但不用”，照原样转发给 VRChat。

索引即 XrEyeExpressionHTC / XrLipExpressionHTC 的枚举值（Khronos 规范）。
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Sequence

PREFIX_V1 = "/avatar/parameters/"
PREFIX_V2 = "/avatar/parameters/v2/"

EYE_COUNT = 14
LIP_COUNT = 37
EXPR_COUNT = EYE_COUNT + LIP_COUNT

# 中立（中性睁眼）的眼睑开合度：VRCFT 的 Expanded/ExpandedSqueeze 以 0.75 为中性
NEUTRAL_LID = 0.75


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if v < lo else hi if v > hi else v


# --------------------------------------------------------------- 参数白名单
# 只列真正要用的名字；v1 / v2 前缀都注册。
_USED_NAMES = (
    # 眼睑开合
    "EyeLid", "EyeLidLeft", "EyeLidRight",
    "EyeLidExpanded", "EyeLidExpandedSqueeze",
    "LeftEyeLidExpandedSqueeze", "RightEyeLidExpandedSqueeze",
    "EyeOpen", "EyeOpenLeft", "EyeOpenRight",
    "EyeClosed", "EyeClosedLeft", "EyeClosedRight",
    "LeftEyeLid", "RightEyeLid",
    # 眼周
    "EyeSquint", "EyeSquintLeft", "EyeSquintRight", "EyesSquint",
    "EyeWide", "EyeWideLeft", "EyeWideRight", "EyeWiden",
    # 下颌
    "JawOpen", "JawLeft", "JawRight", "JawX", "JawForward",
    # 嘴型
    "MouthClosed", "MouthOpen",
    "MouthUpperUpLeft", "MouthUpperUpRight",
    "MouthLowerDownLeft", "MouthLowerDownRight",
    "MouthSmileLeft", "MouthSmileRight",
    "MouthFrownLeft", "MouthFrownRight",
    "MouthSadLeft", "MouthSadRight",
    "LipPucker", "LipPuckerLeft", "LipPuckerRight",
    "LipFunnel",
    "CheekPuffLeft", "CheekPuffRight",
    "CheekSuck", "CheekSuckLeft", "CheekSuckRight",
    "MouthUpperInsideOverturn", "MouthLowerInsideOverturn",
    "MouthLowerOverlay",
    # 舌头
    "TongueOut", "TongueLeft", "TongueRight", "TongueUp", "TongueDown",
    "TongueRoll", "TongueX", "TongueY",
)

_KNOWN: Dict[str, str] = {}
for _name in _USED_NAMES:
    _KNOWN[PREFIX_V1 + _name] = _name
    _KNOWN[PREFIX_V2 + _name] = _name

# 语音/表情空间里的地址一律算“认得”（只是不一定用）
AVATAR_PARAM_PREFIX = PREFIX_V1


def is_avatar_param(address: str) -> bool:
    return address.startswith(AVATAR_PARAM_PREFIX)


# --------------------------------------------------------------- 嘴部映射表
# (HTC 索引, 候选参数名, 取值方式)
#   pos      取正值（负的当 0）
#   neg      取负值（-x，正的当 0）
#   direct   直接 0..1
_LIP_TABLE = (
    (0, ("JawRight",), "pos"),                                   # JAW_RIGHT
    (1, ("JawLeft",), "pos"),                                    # JAW_LEFT
    (2, ("JawForward",), "direct"),                              # JAW_FORWARD
    (3, ("JawOpen",), "direct"),                                 # JAW_OPEN
    (4, ("MouthClosed",), "direct"),                             # MOUTH_APE_SHAPE
    (5, ("MouthUpperUpRight",), "direct"),                       # MOUTH_UPPER_RIGHT
    (6, ("MouthUpperUpLeft",), "direct"),                        # MOUTH_UPPER_LEFT
    (7, ("MouthLowerDownRight",), "direct"),                     # MOUTH_LOWER_RIGHT
    (8, ("MouthLowerDownLeft",), "direct"),                      # MOUTH_LOWER_LEFT
    (9, ("LipFunnel", "MouthUpperInsideOverturn"), "direct"),    # MOUTH_UPPER_OVERTURN
    (10, ("LipFunnel", "MouthLowerInsideOverturn"), "direct"),   # MOUTH_LOWER_OVERTURN
    (11, ("LipPucker",), "direct"),                              # MOUTH_POUT
    (12, ("MouthSmileRight",), "direct"),                        # MOUTH_SMILE_RIGHT
    (13, ("MouthSmileLeft",), "direct"),                         # MOUTH_SMILE_LEFT
    (14, ("MouthFrownRight", "MouthSadRight"), "direct"),        # MOUTH_SAD_RIGHT
    (15, ("MouthFrownLeft", "MouthSadLeft"), "direct"),          # MOUTH_SAD_LEFT
    (16, ("CheekPuffRight",), "direct"),                         # CHEEK_PUFF_RIGHT
    (17, ("CheekPuffLeft",), "direct"),                          # CHEEK_PUFF_LEFT
    (18, ("CheekSuck", "CheekSuckRight", "CheekSuckLeft"), "direct"),   # CHEEK_SUCK
    (19, ("MouthUpperUpRight",), "direct"),                      # MOUTH_UPPER_UPRIGHT
    (20, ("MouthUpperUpLeft",), "direct"),                       # MOUTH_UPPER_UPLEFT
    (21, ("MouthLowerDownRight",), "direct"),                    # MOUTH_LOWER_DOWNRIGHT
    (22, ("MouthLowerDownLeft",), "direct"),                     # MOUTH_LOWER_DOWNLEFT
    (23, ("MouthUpperInsideOverturn",), "direct"),               # MOUTH_UPPER_INSIDE
    (24, ("MouthLowerInsideOverturn",), "direct"),               # MOUTH_LOWER_INSIDE
    (25, ("MouthLowerOverlay",), "direct"),                      # MOUTH_LOWER_OVERLAY
    # 26 / 32 TONGUE_LONGSTEP1/2、27..30 四向、33..36 舌头斜向 morph 在 weights() 里算
    (31, ("TongueRoll",), "direct"),                             # TONGUE_ROLL
)


class FaceState:
    """收集到的面部参数（键 = 去掉 /v2 前缀后的参数名）。"""

    __slots__ = ("values", "last_time", "count")

    def __init__(self) -> None:
        self.values: Dict[str, float] = {}
        self.last_time = 0.0
        self.count = 0

    def apply(self, address: str, args: Sequence[Any]) -> bool:
        name = _KNOWN.get(address)
        if name is None or not args:
            return False
        arg = args[0]
        if isinstance(arg, bool):
            value = 1.0 if arg else 0.0
        elif isinstance(arg, (int, float)):
            value = float(arg)
        else:
            return False
        self.values[name] = value
        self.count += 1
        return True

    def merge(self, values: Dict[str, float]) -> None:
        """整批写入（原生面捕 blob 走这条，102 个键一次到齐）。"""
        self.values.update({k: float(v) for k, v in values.items()})
        self.count += 1

    # ------------------------------------------------------------------
    def snapshot(self) -> Dict[str, float]:
        return dict(self.values)


def _get(values: Dict[str, float], *names: str) -> Optional[float]:
    for name in names:
        if name in values:
            return values[name]
    return None


def _openness(values: Dict[str, float], side: str) -> Optional[float]:
    """该眼睑开合度，0.75 为中立睁眼（0 = 闭，1 = 瞪大）。"""
    if side == "L":
        lid = _get(values, "EyeLidLeft", "LeftEyeLidExpandedSqueeze")
    else:
        lid = _get(values, "EyeLidRight", "RightEyeLidExpandedSqueeze")
    if lid is None:
        lid = _get(values, "EyeLid")
    if lid is not None:
        return _clamp(lid)

    opened = _get(values, "EyeOpenLeft" if side == "L" else "EyeOpenRight")
    if opened is None:
        opened = _get(values, "EyeOpen")
    if opened is None:
        raw = _get(values, "LeftEyeLid" if side == "L" else "RightEyeLid")
        if raw is not None:
            opened = raw
    if opened is not None:
        return _clamp(opened) * NEUTRAL_LID

    closed = _get(values, "EyeClosedLeft" if side == "L" else "EyeClosedRight")
    if closed is None:
        closed = _get(values, "EyeClosed")
    if closed is not None:
        return _clamp(1.0 - _clamp(closed)) * NEUTRAL_LID
    return None


def _squint(values: Dict[str, float], side: str) -> float:
    v = _get(values, "EyeSquintLeft" if side == "L" else "EyeSquintRight")
    if v is None:
        v = _get(values, "EyesSquint", "EyeSquint")
    return _clamp(v) if v is not None else 0.0


def _derive(values: Dict[str, float]) -> Dict[str, float]:
    """补齐 HTC 需要、但 VRCFT 里是「合成」语义的那些键。

    头像参数那套会直接给 MouthSmileLeft / LipPucker 这类名字；原生面捕 blob 只给
    原子键（CornerPull / Dimple / PuckerUpper/Lower…），这里做最小必要的合成，不去乱猜。
    """
    d = values
    if "MouthSmileLeft" in d and "MouthSmileRight" in d and "LipPucker" in d:
        return d
    d = dict(values)

    def mx(*names: str) -> float:
        return max((d.get(n, 0.0) for n in names), default=0.0)

    if "MouthSmileLeft" not in d:
        d["MouthSmileLeft"] = max(d.get("MouthCornerPullLeft", 0.0),
                                  0.5 * (d.get("MouthDimpleLeft", 0.0)
                                         + d.get("MouthStretchLeft", 0.0)))
    if "MouthSmileRight" not in d:
        d["MouthSmileRight"] = max(d.get("MouthCornerPullRight", 0.0),
                                   0.5 * (d.get("MouthDimpleRight", 0.0)
                                          + d.get("MouthStretchRight", 0.0)))
    if "LipPucker" not in d:
        d["LipPucker"] = mx("LipPuckerUpperRight", "LipPuckerUpperLeft",
                            "LipPuckerLowerRight", "LipPuckerLowerLeft")
    if "LipFunnel" not in d:
        d["LipFunnel"] = mx("LipFunnelUpperRight", "LipFunnelUpperLeft",
                            "LipFunnelLowerRight", "LipFunnelLowerLeft")
    if "CheekSuck" not in d:
        d["CheekSuck"] = mx("CheekSuckRight", "CheekSuckLeft")
    if "MouthUpperInsideOverturn" not in d:
        d["MouthUpperInsideOverturn"] = mx("MouthUpperDeepenRight", "MouthUpperDeepenLeft")
    if "MouthLowerInsideOverturn" not in d:
        d["MouthLowerInsideOverturn"] = mx("LipSuckLowerRight", "LipSuckLowerLeft")
    return d


def weights(values: Dict[str, float],
            left_pitch: float = 0.0, left_yaw: float = 0.0,
            right_pitch: float = 0.0, right_yaw: float = 0.0,
            limit_deg: float = 30.0) -> list:
    """算出 51 个 HTC 权重（14 眼 + 37 嘴）。pitch/yaw 单位是度，+down/+right。"""
    lim = float(limit_deg) if limit_deg else 30.0
    values = _derive(values)
    out = [0.0] * EXPR_COUNT

    open_l = _openness(values, "L")
    open_r = _openness(values, "R")
    if open_l is not None:
        out[0] = _clamp((NEUTRAL_LID - open_l) / NEUTRAL_LID)        # LEFT_BLINK
        out[1] = _clamp((open_l - NEUTRAL_LID) / (1.0 - NEUTRAL_LID))  # LEFT_WIDE
    if open_r is not None:
        out[2] = _clamp((NEUTRAL_LID - open_r) / NEUTRAL_LID)        # RIGHT_BLINK
        out[3] = _clamp((open_r - NEUTRAL_LID) / (1.0 - NEUTRAL_LID))  # RIGHT_WIDE
    out[4] = _squint(values, "L")     # LEFT_SQUEEZE
    out[5] = _squint(values, "R")     # RIGHT_SQUEEZE

    # 逐眼视线方向：左眼向左 = OUT，向右 = IN；右眼相反
    out[6] = _clamp(left_pitch / lim)      # LEFT_DOWN
    out[7] = _clamp(right_pitch / lim)     # RIGHT_DOWN
    out[8] = _clamp(-left_yaw / lim)       # LEFT_OUT
    out[9] = _clamp(-right_yaw / lim)      # RIGHT_IN
    out[10] = _clamp(left_yaw / lim)       # LEFT_IN
    out[11] = _clamp(right_yaw / lim)      # RIGHT_OUT
    out[12] = _clamp(-left_pitch / lim)    # LEFT_UP
    out[13] = _clamp(-right_pitch / lim)   # RIGHT_UP

    for index, names, mode in _LIP_TABLE:
        v = _get(values, *names)
        if v is None:
            continue
        if mode == "pos":
            v = max(0.0, v)
        elif mode == "neg":
            v = max(0.0, -v)
        out[EYE_COUNT + index] = _clamp(v)

    # 舌头伸出：长程两段 + 四个斜向 morph
    tongue_out = _clamp(_get(values, "TongueOut") or 0.0)
    up = max(0.0, _get(values, "TongueUp") or 0.0)
    down = max(0.0, _get(values, "TongueDown") or 0.0)
    left = max(0.0, _get(values, "TongueLeft") or 0.0)
    right = max(0.0, _get(values, "TongueRight") or 0.0)
    tx = _get(values, "TongueX")
    if tx is not None:
        left = max(0.0, -tx)
        right = max(0.0, tx)
    ty = _get(values, "TongueY")
    if ty is not None:
        up = max(0.0, ty)
        down = max(0.0, -ty)
    out[EYE_COUNT + 27] = _clamp(left)                                  # TONGUE_LEFT
    out[EYE_COUNT + 28] = _clamp(right)                                 # TONGUE_RIGHT
    out[EYE_COUNT + 29] = _clamp(up)                                    # TONGUE_UP
    out[EYE_COUNT + 30] = _clamp(down)                                  # TONGUE_DOWN
    out[EYE_COUNT + 26] = _clamp(tongue_out / 0.5)                      # LONGSTEP1
    out[EYE_COUNT + 32] = _clamp((tongue_out - 0.5) / 0.5)              # LONGSTEP2
    diag = 0.70710678 * tongue_out
    out[EYE_COUNT + 33] = _clamp(((up * up + right * right) ** 0.5) * diag)     # UPRIGHT
    out[EYE_COUNT + 34] = _clamp(((up * up + left * left) ** 0.5) * diag)       # UPLEFT
    out[EYE_COUNT + 35] = _clamp(((down * down + right * right) ** 0.5) * diag)  # DOWNRIGHT
    out[EYE_COUNT + 36] = _clamp(((down * down + left * left) ** 0.5) * diag)    # DOWNLEFT
    return out
