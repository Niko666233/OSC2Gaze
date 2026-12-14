"""VRChat 原生面捕格式 `/tracking/face/v1`（102 字节 blob）的解码。

规格：https://creators.vrchat.com/avatars/face-tracking/osc/
一个 blob 里每个字节对应一个 Unified Expressions 跟踪键，`byte / 255 = 0..1`，
102 个键的顺序固定在下面 `KEYS`（与 VRChat 文档的索引表逐条对应）。

Cymple 在「检测到模型用原生面捕」时**只发这一条地址**，所以眼动、眼睑、表情
全得从这里拆出来：眼球四项算注视角度，`EyeClosed*` 算眼睑，其余进面部表情。
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Sequence

ADDRESS = "/tracking/face/v1"
BLOB_BYTES = 102

# 索引即 VRChat 文档里的 tracking key 下标
KEYS = (
    "EyeLookOutRight", "EyeLookInRight", "EyeLookUpRight", "EyeLookDownRight",
    "EyeLookOutLeft", "EyeLookInLeft", "EyeLookUpLeft", "EyeLookDownLeft",
    "EyeClosedRight", "EyeClosedLeft", "EyeDilationRight", "EyeDilationLeft",
    "EyeConstrictRight", "EyeConstrictLeft", "EyeSquintRight", "EyeSquintLeft",
    "EyeWideRight", "EyeWideLeft", "BrowPinchRight", "BrowPinchLeft",
    "BrowLowererRight", "BrowLowererLeft", "BrowInnerUpRight", "BrowInnerUpLeft",
    "BrowOuterUpRight", "BrowOuterUpLeft", "NasalDilationRight", "NasalDilationLeft",
    "NasalConstrictRight", "NasalConstrictLeft", "CheekSquintRight", "CheekSquintLeft",
    "CheekPuffRight", "CheekPuffLeft", "CheekSuckRight", "CheekSuckLeft",
    "JawOpen", "JawRight", "JawLeft", "JawForward",
    "JawBackward", "JawClench", "JawMandibleRaise",
    "MouthClosed", "LipSuckUpperRight", "LipSuckUpperLeft",
    "LipSuckLowerRight", "LipSuckLowerLeft",
    "LipSuckCornerRight", "LipSuckCornerLeft",
    "LipFunnelUpperRight", "LipFunnelUpperLeft",
    "LipFunnelLowerRight", "LipFunnelLowerLeft",
    "LipPuckerUpperRight", "LipPuckerUpperLeft",
    "LipPuckerLowerRight", "LipPuckerLowerLeft",
    "MouthUpperUpRight", "MouthUpperUpLeft",
    "MouthUpperDeepenRight", "MouthUpperDeepenLeft",
    "NoseSneerRight", "NoseSneerLeft",
    "MouthLowerDownRight", "MouthLowerDownLeft",
    "MouthUpperRight", "MouthUpperLeft",
    "MouthLowerRight", "MouthLowerLeft",
    "MouthCornerPullRight", "MouthCornerPullLeft",
    "MouthCornerSlantRight", "MouthCornerSlantLeft",
    "MouthFrownRight", "MouthFrownLeft",
    "MouthStretchRight", "MouthStretchLeft",
    "MouthDimpleRight", "MouthDimpleLeft",
    "MouthRaiserUpper", "MouthRaiserLower",
    "MouthPressRight", "MouthPressLeft",
    "MouthTightenerRight", "MouthTightenerLeft",
    "TongueOut", "TongueUp", "TongueDown",
    "TongueRight", "TongueLeft", "TongueRoll",
    "TongueBendDown", "TongueCurlUp", "TongueSquish",
    "TongueFlat", "TongueTwistRight", "TongueTwistLeft",
    "SoftPalateClose", "ThroatSwallow",
    "NeckFlexRight", "NeckFlexLeft",
)

assert len(KEYS) == BLOB_BYTES, len(KEYS)


def decode(blob: bytes) -> Optional[Dict[str, float]]:
    """blob -> {跟踪键: 0..1}。长度不足补 0，超长截断（原生格式应当正好 102）。"""
    if not isinstance(blob, (bytes, bytearray)) or not blob:
        return None
    data = bytes(blob[:BLOB_BYTES])
    return {KEYS[i]: data[i] / 255.0 for i in range(len(data))}


def apply(gaze_state, face_state, blob: bytes, *, limit_deg: float = 30.0) -> bool:
    """一条 /tracking/face/v1 同时喂注视、眼睑与面部表情。返回是否可用。"""
    values = decode(blob)
    if values is None:
        return False

    lim = float(limit_deg) if limit_deg else 30.0
    v = values

    # 眼球四项 -> 注视角度（+yaw 右、+pitch 下，与 VRChat 角约定一致）
    left_yaw = (v.get("EyeLookInLeft", 0.0) - v.get("EyeLookOutLeft", 0.0)) * lim
    left_pitch = (v.get("EyeLookDownLeft", 0.0) - v.get("EyeLookUpLeft", 0.0)) * lim
    right_yaw = (v.get("EyeLookOutRight", 0.0) - v.get("EyeLookInRight", 0.0)) * lim
    right_pitch = (v.get("EyeLookDownRight", 0.0) - v.get("EyeLookUpRight", 0.0)) * lim
    gaze_state.set_left_right(left_pitch, left_yaw, right_pitch, right_yaw)

    # 眼睑：1 = 睁。单眼地址，不会被合并值覆盖
    if "EyeClosedLeft" in v or "EyeClosedRight" in v:
        gaze_state.set_open("left", 1.0 - v.get("EyeClosedLeft", 0.0))
        gaze_state.set_open("right", 1.0 - v.get("EyeClosedRight", 0.0))

    face_state.merge(v)
    return True
