"""OSC2Gaze —— 把第三方眼追外设的 VRChat 格式 OSC 数据转成 OpenXR / OpenVR 眼追。

模块：
    osc        最小 OSC 1.0 编解码
    mapping    OSC 地址 -> 注视状态
    filter     平滑（One Euro / EMA）
    mathutil   角度与四元数
    shm        共享内存契约（与 shared/osc2gaze_shm.h 对应）
    bridge     收包 -> 平滑 -> 写共享内存 + 原样转发
    simulator  OSC 眼追数据模拟器（无硬件也能全链路自测）
    config     配置读写
"""

__version__ = "1.0.0"
APP_NAME = "OSC2Gaze"
