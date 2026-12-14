"""安装/连接状态探测（只读，用来在界面上告诉用户"到底装没装、连没连"）。"""

from __future__ import annotations

import json
import os
import winreg
from typing import Dict, List, Optional

__all__ = ["openxr_layer_registered", "steamvr_driver_registered", "steamvr_paths"]


def openxr_layer_registered() -> List[str]:
    """查 HKCU\\Software\\Khronos\\OpenXR\\1\\ApiLayers\\Implicit 下指向本项目的层。"""
    found: List[str] = []
    key_path = r"Software\Khronos\OpenXR\1\ApiLayers\Implicit"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            count = winreg.QueryInfoKey(key)[1]
            for i in range(count):
                name, value, _ = winreg.EnumValue(key, i)
                if "OSC2Gaze" in name or "osc2gaze" in name.lower():
                    found.append(f"{name} ({value})")
    except OSError:
        pass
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
