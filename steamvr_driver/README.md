# OSC2Gaze — SteamVR 眼注视驱动（OpenVR shim）

通过 vtable hook `IVRServerDriverHost::TrackedDeviceAdded` 包裹真实 HMD 驱动，
向 SteamVR 注入眼追数据（`Prop_SupportsXrEyeGazeInteraction_Bool` +
`IVRDriverInput::CreateEyeTrackingComponent / UpdateEyeTrackingComponent`）。

数据来源：Python bridge 写入的共享内存 `Local\OSC2GazeShm_v1`（契约见
`shared/osc2gaze_shm.h`，本驱动只读，并回写 reader 心跳）。

## 布局

```
steamvr_driver\
├── driver.vrdrivermanifest      # 驱动清单（注册目录的根必须有它）
├── exports.def                  # 导出无修饰的 HmdDriverFactory
├── build.bat                    # 一键构建（MSVC x64）
├── register_driver.bat          # 注册到 SteamVR（自动定位 vrpathreg.exe）
├── unregister_driver.bat        # 取消注册
├── src\                         # 驱动源码（log / hook / hmd_shim / driver）
├── tools\shmdump.cpp            # 共享内存验证工具
└── bin\
    ├── win64\driver_osc2gaze.dll  # 驱动本体（构建产物）
    └── shmdump.exe                # 集成验证工具（构建产物）
```

## 构建

要求：MSVC 14.51（VS18）+ Windows SDK 10.0.26100。在仓库根目录执行：

```bat
cd steamvr_driver
build.bat
```

产物：`bin\win64\driver_osc2gaze.dll` 与 `bin\shmdump.exe`。
（源码含 UTF-8 中文注释，编译必须带 `/utf-8`，build.bat 已包含。）

## 注册 / 注销

```bat
register_driver.bat      rem 自动定位 vrpathreg.exe 并 adddriver 本目录
unregister_driver.bat    rem removedriver 本目录
```

定位顺序：注册表 `HKLM\SOFTWARE\WOW6432Node\Valve\Steam\InstallPath` →
`%ProgramFiles(x86)%\Steam` → 常见盘符的 `Steam` / `SteamLibrary` 目录。
找不到时会打印中文提示。注册是否成功可用 vrpathreg 验证：

```bat
"C:\Program Files (x86)\Steam\steamapps\common\SteamVR\bin\win64\vrpathreg.exe" show
```

列表里应出现 `OSC2Gaze : ...steamvr_driver\.`。

## 生效

**完全退出并重启 SteamVR**（托盘图标右键 → Quit，或 `vrmonitor` 全退）。
重启后 vrserver 会加载本驱动并 hook 真实 HMD 的注册过程。

## 验证

1. 驱动日志：`%LOCALAPPDATA%\OSC2Gaze\steamvr_driver.log`
   （启动截断、逐行 flush；同样的内容也会镜像到 SteamVR 日志）。
2. SteamVR 日志：`%LOCALAPPDATA%\openvr\vrserver.txt` 里搜 `OSC2Gaze`，
   应能看到 hook 安装与 `TrackedDeviceAdded: HMD ... wrapping` 记录。
3. SteamVR 设置 → 开发者 → 已安装驱动列表里能看到 `OSC2Gaze`。
4. 共享内存链路：先启动 Python bridge（或任意写入端），再运行
   `bin\shmdump.exe`（10 Hz 打印 20 帧解码结果；无写入端时打印
   `shm not present` 并以 0 退出）。
5. VRChat 侧：SteamVR 会向应用宣告 `supportsXrEyeGazeInteraction`，
   VRChat 的眼动追踪（OSC / eyetracking 参数）即可收到注视数据。

## 已知限制

- 只对**实际存在的 HMD** 生效：没有头显连接时没有任何设备可包裹。
- 需要 SteamVR 2.12.14+（带 eye tracking component 的 IVRDriverInput_005）；
  旧运行时会自动降级为直通模式（仅记日志，不影响 SteamVR 运行）。
- 本驱动在 OpenVR 端提供注视 + 眼睑开合；OpenXR 端（openxr_layer/）
  只有注视，没有眼睑。
- hook 只针对 HMD 类设备；手柄/基站等设备完全直通。
- 更新频率 120 Hz；共享内存数据超时或 CFG_ENABLED 未置位时，
  上报 `bActive=bValid=bTracked=false` 且注视方向归零 `(0,0,-1)`。
