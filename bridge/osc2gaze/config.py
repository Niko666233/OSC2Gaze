"""配置读写（JSON，缺字段自动补默认值，坏文件不致命）。"""

from __future__ import annotations

import copy
import json
import os
from typing import Any, Dict

__all__ = ["DEFAULTS", "Config", "config_path"]

DEFAULTS: Dict[str, Any] = {
    "input": {"host": "0.0.0.0", "port": 9003},
    "forward": {"enabled": True, "host": "127.0.0.1", "port": 9000},
    "output": {"hz": 90, "timeout_ms": 800, "enabled": True, "openness": True},
    "filter": {"mode": "oneeuro", "alpha": 0.55, "min_cutoff": 1.2, "beta": 0.03},
    "transform": {"gain": 1.0, "invert_pitch": False, "invert_yaw": False,
                  "swap_eyes": False, "max_deg": 60.0, "ipd_mm": 64.0,
                  "pitch_offset": 0.0, "yaw_offset": 0.0},
    "mapping": {"custom": []},
    "ui": {"autostart": False, "show_details": False, "lang": ""},
    "simulator": {"mode": "sine", "amplitude": 18.0, "freq": 0.25, "hz": 60,
                  "blink": True, "blink_period": 4.0,
                  "host": "127.0.0.1", "port": 9003, "autostart": False},
}


def config_path() -> str:
    """配置文件放在程序目录下，随包拷走即可。"""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(here, "config.json")


def _merge(base: Dict[str, Any], other: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (other or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


class Config:
    def __init__(self, data: Dict[str, Any] | None = None, path: str | None = None) -> None:
        self.path = path or config_path()
        self.data = _merge(DEFAULTS, data or {})

    # -- 访问 -------------------------------------------------------------
    def get(self, section: str, key: str | None = None, default: Any = None) -> Any:
        sec = self.data.get(section, {})
        if key is None:
            return sec
        return sec.get(key, default)

    def set(self, section: str, key: str, value: Any) -> None:
        self.data.setdefault(section, {})[key] = value

    # -- 持久化 -----------------------------------------------------------
    @classmethod
    def load(cls, path: str | None = None) -> "Config":
        p = path or config_path()
        try:
            with open(p, "r", encoding="utf-8") as fh:
                return cls(json.load(fh), p)
        except FileNotFoundError:
            return cls(None, p)
        except (OSError, json.JSONDecodeError):
            return cls(None, p)

    def save(self, path: str | None = None) -> str:
        p = path or self.path
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, p)
        return p
