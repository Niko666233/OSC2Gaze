# 架构说明

## 1. 为什么分成三块

眼追数据要进两个完全不同的 API，两者的"入口"形态也完全不同：

| 目标 | 入口 | 形态 |
| --- | --- | --- |
| OpenXR | `XR_EXT_eye_gaze_interaction` + `XR_HTC_facial_tracking` | **API 层 DLL**，拦截实例/动作/空间查询/面部追踪 |
| SteamVR (OpenVR) | `IVRDriverInput::UpdateEyeTrackingComponent` | **驱动 DLL**，被 `vrserver.exe` 加载 |

它们都只能被各自的宿主进程加载，不能是同一个进程里的东西；而 OSC 收包、滤波、
校准、模拟这些都需要一个能常驻、能改配置、能画界面的地方。所以：

```
Python 进程（bridge）  ──写──▶  命名共享内存 256B  ──读──▶  OpenXR 层 DLL（在游戏进程里）
                                                  ──读──▶  SteamVR 驱动 DLL（在 vrserver 里）
```

共享内存是唯一耦合点，格式固定在 `shared/osc2gaze_shm.h`，Python 侧对应
`bridge/osc2gaze/shm.py`。两端都做了 seqlock（`seq` 奇数 = 正在写），读端不会
读到撕裂的一帧。

面部表情走**第二条**共享内存 `Local\OSC2GazeFace_v1`（`shared/osc2gaze_face.h` ↔
`bridge/osc2gaze/face_shm.py`）：256 字节，`weights[51]` 按下标对应
`XrEyeExpressionHTC`(0..13) 与 `XrLipExpressionHTC`(0..36)。之所以不塞进那块 256 字节，
是为了不动已经稳定下来的眼追契约与两个已有读取端。

## 2. 共享内存布局（256 字节）

| 偏移 | 大小 | 字段 | 说明 |
| --- | --- | --- | --- |
| 0 | 4 | `magic` | `0x5A47324F`（'O2GZ'） |
| 4 | 4 | `version` | 1 |
| 8 | 8 | `seq` | 写入计数，奇数表示写入中 |
| 16 | 8 | `qpc` | 写入时刻的 `QueryPerformanceCounter` |
| 24 | 4 | `valid` | bit0 中心 / bit1 左眼 / bit2 右眼 / bit3 眼睑 / bit4 模拟数据 |
| 28 | 4 | `flags` | 保留 |
| 32 | 16 | `center_q[4]` | 中心注视四元数 x,y,z,w（OpenXR 右手系） |
| 48 | 16 | `left_q[4]` | 左眼 |
| 64 | 16 | `right_q[4]` | 右眼 |
| 80 | 4 | `left_open` | 0=闭 1=开 |
| 84 | 4 | `right_open` |  |
| 88 | 12 | `origin[3]` | 注视原点（眼根，HMD 局部，米） |
| 100 | 4 | `pitch_deg` | VRChat 约定（+下） |
| 104 | 4 | `yaw_deg` | VRChat 约定（+右） |
| 108 | 4 | `timeout_ms` | 读端判失效的阈值 |
| 112 | 4 | `writer_pid` | 写入者 PID |
| 116 | 4 | `cfg_flags` | bit0 启用 / bit1 输出眼睑 |
| 120 | 4 | `reserved0` |  |
| 128 | 32 | reader 心跳 | `xr_frames/xr_qpc/drv_frames/drv_qpc`，读端每帧自增，GUI 用它显示"谁连上了" |
| 160 | 96 | `pad` | 补到 256 |

> 注意：**不要给这个结构加 `#pragma pack`**。自然 8 字节对齐时 64 位心跳字段
> 正好落在偏移 128，`static_assert(sizeof == 256)` 会替你把关。

## 3. Python 桥接（`bridge/`）

两个线程：

* **rx**：`recvfrom` → 先 `sendto` 原始字节（转发，绝不重新编码）→ 再解析 OSC 更新
  `GazeState`。解析失败只统计，不影响转发。
* **tx**：按 `output.hz` 取最新状态 → 只在"有新数据"时进滤波器（避免同一帧被反复
  平滑）→ 应用增益/反向/限幅 → 算四元数 → 写共享内存。数据过期就写 `valid=0`，
  下游自然回退。

滤波默认 One Euro：慢速注视时重平滑压抖，快速扫视时降低延迟。`Smoother` 按通道
（中心/左/右/眼睑）各自维护状态。

GUI 只做两件事：改配置、显示状态；所有逻辑都能在 `--headless` 下跑，因此
`tests/test_core.py` 可以在没有界面、没有硬件的情况下验证整条链路。

## 4. OpenXR API 层（`openxr_layer/`）

宿主是游戏进程，通过 loader 的隐式层机制在 Khronos 注册表里被发现。

关键点（也是这类层最容易踩坑的地方）：

1. `xrNegotiateLoaderApiLayerInterface` 导出，汇报接口版本并交出
   `getInstanceProcAddr` / `createApiLayerInstance`。
2. `createApiLayerInstance` 里**把 `XR_EXT_eye_gaze_interaction` 从扩展列表过滤掉**
   再往下传 —— 下游运行时（比如 SteamVR 的旧版本）不认识它，直接传会创建失败。
3. `xrEnumerateInstanceExtensionProperties` 不需要自己拦截：loader 会把清单 JSON 里
   `instance_extensions` 声明的扩展合并进结果。
4. `xrGetSystemProperties`：遍历 `next` 链，把
   `XrSystemEyeGazeInteractionPropertiesEXT::supportsEyeGazeInteraction` 填 `XR_TRUE`。
5. `xrSuggestInteractionProfileBindings`：针对
   `/interaction_profiles/ext/eye_gaze_interaction` 只记录 action 并返回成功，不转发
   （下游运行时可能不认这个 profile）；其它 profile 原样转发。
6. `xrCreateActionSpace` / `xrCreateReferenceSpace`：记录 `space -> (instance, action)`，
   转发给下游照常创建（下游会把未知路径动作当成永远未跟踪的 pose action，不报错）。
7. `xrGetActionStatePose` / `xrLocateSpace`：命中我们记录的 gaze action 时，用共享内存
   的数据覆盖结果；`XrEyeGazeSampleTimeEXT` 用请求的 `time` 近似填充。
8. 任何异常都必须吞掉（返回 `XR_ERROR_RUNTIME_FAILURE`），否则就是"游戏崩在层里"。

姿态直接从 `center_q`（OpenXR 四元数）取，位置取 `origin`；数据超时或未启用时
`locationFlags=0`、`isActive=XR_FALSE`。

## 5. SteamVR 驱动 shim（`steamvr_driver/`）

OpenVR 的眼追输入接口 `IVRDriverInput::CreateEyeTrackingComponent` 要求传入
**HMD 的 property container**，而第三方驱动拿不到别人的 container —— 这就是
mbucchia 的 Pimax 方案要"shim 掉真实驱动"的原因。

流程：

1. `driver.vrdrivermanifest` 里 `alwaysActivate: true` + `hmd_presence: ["*.*"]`，
   保证 SteamVR 每次启动都加载本驱动。
2. `Init()` 里 `VR_INIT_SERVER_DRIVER_CONTEXT`，然后拿到
   `IVRServerDriverHost_006`，用 `VirtualProtect` 把 vtable 第 0 槽
   （`TrackedDeviceAdded`）换成自己的函数，保存原指针。
3. 任何驱动调用 `TrackedDeviceAdded(..., TrackedDeviceClass_HMD, driver)` 时，如果
   调用方模块不是我们自己，就用 `HmdShimDriver` 包一层再交给原函数。
4. `HmdShimDriver::Activate()`：`Prop_SupportsXrEyeGazeInteraction_Bool = true`、
   `CreateEyeTrackingComponent(container, "/eyetracking")`，然后才调用真实驱动的
   `Activate()`（顺序很关键，Pimax 一类的驱动会在 Activate 里改属性）。
5. 120 Hz 的更新线程读共享内存，填 `VREyeTrackingData_t`（origin/target 在 HMD 局部
   空间，-Z 前）并 `UpdateEyeTrackingComponent`。
6. `Deactivate()` 停线程并转发；`Cleanup()` 还原 vtable。

因为 `alwaysActivate`，这个 DLL 在每一台装了 SteamVR 的机器上都会加载，所以所有
路径都做了"失败就降级、绝不阻断 SteamVR 启动"的处理。

## 6. 两条输出路径的关系

* 应用是 **OpenXR**（包括 SteamVR 作为 OpenXR 运行时的场合）：数据来自 API 层。
  SteamVR 2.8.3+ 自己也会广告 `XR_EXT_eye_gaze_interaction`，但只有当驱动设置了
  `Prop_SupportsXrEyeGazeInteraction_Bool` 时才有数据；两条路都装时 API 层的覆写
  优先级更高（因为它直接改 `xrLocateSpace` 的返回值）。
* 应用是**纯 OpenVR**（老 VR 游戏、SteamVR 原生应用）：只能走驱动 shim。
* 应用是 **VRChat 的 OSC 头像**：走转发，完全不经过共享内存。

## 7. 数据与坐标约定

VRChat（Unity，左手系，+Z 前）：`pitch` 正 = 向下，`yaw` 正 = 向右。

```
dir_unity = ( cos(p)·sin(y), -sin(p),  cos(p)·cos(y) )
dir_xr    = ( cos(p)·sin(y), -sin(p), -cos(p)·cos(y) )     // OpenXR/OpenVR：-Z 前
q         = Ry(-yaw) · Rx(-pitch)                          // 把 (0,0,-1) 旋到 dir_xr
```

## 8. 自测矩阵

| 层 | 验证方式 | 是否需要硬件 |
| --- | --- | --- |
| OSC 编解码 / 映射 / 数学 | `tests/test_core.py` | 否 |
| 共享内存布局（Python ↔ C 结构） | 同上 + C++ 侧 `static_assert` + `shmdump.exe` | 否 |
| 模拟器 → 桥接 → 转发 | `tests/test_core.py`（假 VRChat 收包） | 否 |
| 驱动加载与 OpenVR 注入 | `steamvr_driver.log`、`vrserver.txt` | **需要 HMD** |
| OpenXR 层生效 | OpenXR Explorer 看扩展/`openxr_layer.log` | **需要运行时** |
| 真实外设 | `tools/osc_probe.py` 看地址 | **需要外设** |
