"""安装/连接状态探测（只读，用来在界面上告诉用户"到底装没装、连没连"）。"""

from __future__ import annotations

import json
import os
import winreg
from typing import Any, Dict, List, Optional

__all__ = ["openxr_layer_registered", "openxr_layer_status", "openxr_layers",
           "steamvr_driver_registered", "steamvr_paths"]


def _enum_implicit(hive, hive_name: str) -> List[Dict[str, Any]]:
    """按 loader 真实顺序列出某个配置单元里的隐式层。

    Windows 上 Khronos loader 先枚举 HKLM、再枚举 HKCU，各自按注册表值的
    写入顺序（不是字母序）；先出现 = 离应用更近（topmost）。
    """
    out: List[Dict[str, Any]] = []
    try:
        with winreg.OpenKey(hive, r"Software\Khronos\OpenXR\1\ApiLayers\Implicit") as key:
            count = winreg.QueryInfoKey(key)[1]
            for i in range(count):
                name, value, _ = winreg.EnumValue(key, i)
                out.append({
                    "hive": hive_name,
                    "index": i,
                    "name": name,
                    "value": int(value),
                    "ours": "osc2gaze" in name.lower(),
                })
    except OSError:
        pass
    return out


def openxr_layers() -> List[Dict[str, Any]]:
    """所有隐式层，按 loader 的加载顺序（HKLM 在前）。"""
    return _enum_implicit(winreg.HKEY_LOCAL_MACHINE, "HKLM") + \
        _enum_implicit(winreg.HKEY_CURRENT_USER, "HKCU")


def openxr_layer_status() -> Dict[str, Any]:
    """本层在两层配置单元里的位置，以及总层数（GUI 状态用）。"""
    hklm = _enum_implicit(winreg.HKEY_LOCAL_MACHINE, "HKLM")
    hkcu = _enum_implicit(winreg.HKEY_CURRENT_USER, "HKCU")
    ours_hklm = next((e["index"] for e in hklm if e["ours"]), None)
    ours_hkcu = next((e["index"] for e in hkcu if e["ours"]), None)
    return {
        "hklm": hklm,
        "hkcu": hkcu,
        "hklm_count": len(hklm),
        "ours_hklm": ours_hklm,       # None = 不在 HKLM
        "ours_hkcu": ours_hkcu,       # None = 不在 HKCU
        "topmost": ours_hklm == 0,    # HKLM 第 0 个 = 离应用最近
        "elevated_visible": ours_hklm is not None,
    }


def openxr_layer_registered() -> List[str]:
    """兼容旧接口：返回找到的本层条目（含所在配置单元与位置）。"""
    found: List[str] = []
    for entry in openxr_layers():
        if entry["ours"]:
            found.append(f"{entry['hive']} #{entry['index']} {entry['name']} ({entry['value']})")
    return found


def steamvr_paths() -> Optional[Dict[str, object]]:
    """读 openvrpaths.vrpath（SteamVR 的驱动/配置索引）。"""
    candidates = [
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "openvr", "openvrpaths.vrpath"),
        os.path.join(os.environ.get("PROGRAMFILES(X86)", ""), "Steam", "config", "openvrpaths.vrpath"),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    return json.load(fh)
            except (OSError, json.JSONDecodeError):
                return None
    return None


def steamvr_driver_registered() -> List[str]:
    data = steamvr_paths() or {}
    drivers = data.get("external_drivers") or []
    return [d for d in drivers if isinstance(d, str) and "osc2gaze" in d.lower()]
