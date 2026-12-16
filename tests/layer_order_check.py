"""OpenXR 隐式层顺序自测（不需要管理员：在 HKCU 的临时键上验证 layer_registry.ps1）。

    python tests/layer_order_check.py

验证：写入顺序 = 加载顺序；register 会把本层插到第 0 位且保留其它层原顺序；
重复 register 幂等；unregister 还原原顺序。
"""

from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import tempfile
import winreg

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PS1 = os.path.join(ROOT, "openxr_layer", "layer_registry.ps1")
TEST_KEY = r"Software\OSC2Gaze_OrderTest"

FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global FAIL
    if cond:
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {detail}")


def read_order() -> list:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, TEST_KEY) as k:
        n = winreg.QueryInfoKey(k)[1]
        return [winreg.EnumValue(k, i)[0] for i in range(n)]


def run(action: str, manifest: str) -> int:
    r = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", PS1,
         "-Action", action, "-Manifest", manifest, "-Key", TEST_KEY,
         "-Hive", "CurrentUser", "-NoElevate"],
        capture_output=True, text=True, encoding="gbk", errors="replace")
    if r.returncode != 0:
        print((r.stdout + r.stderr).strip()[:400])
    return r.returncode


def main() -> int:
    others = [r"C:\Program Files\A\a.json", r"C:\Program Files\B\b.json", r"C:\Program Files\C\c.json"]
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, TEST_KEY) as k:
        for name in others:
            winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, 0)

    tmp_dir = pathlib.Path(tempfile.mkdtemp(prefix="osc2gaze_layer_"))
    manifest = tmp_dir / "openxr_layer.json"
    manifest.write_text('{"file_format_version":"1.0.0"}', encoding="utf-8")

    try:
        check("初始顺序 = 写入顺序", read_order() == others, str(read_order()))

        rc = run("register", str(manifest))
        order = read_order()
        check("register 成功", rc == 0, f"rc={rc}")
        check("本层被放到第 0 位",
              bool(order) and os.path.normcase(order[0]) == os.path.normcase(str(manifest)),
              str(order))
        check("其它层保持原相对顺序", order[1:] == others, str(order))

        rc = run("register", str(manifest))
        check("重复 register 幂等", rc == 0 and read_order() == order, str(read_order()))

        rc = run("unregister", str(manifest))
        check("unregister 还原", rc == 0 and read_order() == others, str(read_order()))
        check("重复 unregister 不报错", run("unregister", str(manifest)) == 0)
    finally:
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, TEST_KEY)
        except OSError:
            pass

    print(f"\n失败 {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
