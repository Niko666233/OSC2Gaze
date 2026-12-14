"""英文界面自检：英文模式下窗口里不应该还残留未翻译的中文。

    python tests/i18n_check.py

判定两条：
  * 界面里所有静态文本（标签/按钮/页签/下拉项）在英文模式下不含中文；
  * `i18n.TEMPLATES` 里每个模板都有 zh 与 en 两份。
"""

from __future__ import annotations

import os
import re
import sys
import tkinter as tk
from tkinter import ttk

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bridge"))

from osc2gaze import i18n  # noqa: E402
from osc2gaze.config import Config  # noqa: E402
from osc2gaze.gui import App  # noqa: E402

CJK = re.compile(r"[\u4e00-\u9fff]")
FOUND: list = []


def walk(widget) -> None:
    for child in widget.winfo_children():
        try:
            if isinstance(child, ttk.Notebook):
                for index in range(child.index("end")):
                    text = child.tab(index, "text")
                    if CJK.search(text or ""):
                        FOUND.append(f"tab: {text}")
            elif isinstance(child, ttk.Combobox):
                for value in child.cget("values") or ():
                    if CJK.search(str(value)) and str(value) not in ("中文", "English"):
                        FOUND.append(f"combo: {value}")
            elif hasattr(child, "cget"):
                text = child.cget("text")
                if CJK.search(str(text or "")):
                    FOUND.append(f"{child.winfo_class()}: {text}")
        except tk.TclError:
            pass
        walk(child)


def width_report(root) -> list:
    """英文串通常更长：窗口宽 960，控件请求宽度别超过 944 太多，否则会被裁。"""
    bad = []
    for child in root.winfo_children():
        for sub in child.winfo_children():
            need = sub.winfo_reqwidth()
            if need > 960:
                bad.append(f"{sub.winfo_class()} reqwidth={need}")
    return bad


def main() -> int:
    bad_templates = [k for k, v in i18n.TEMPLATES.items()
                     if not (v.get("zh") and v.get("en"))]
    print(f"模板 {len(i18n.TEMPLATES)} 个，缺语言：{bad_templates or '无'}")

    i18n.set_lang(i18n.EN)
    cfg = Config({"ui": {"lang": i18n.EN}}, path=os.path.join(
        os.environ.get("TMPDIR", "."), "osc2gaze_i18n.json"))
    root = tk.Tk()
    root.withdraw()
    try:
        App(cfg, root)
        root.update_idletasks()
        walk(root)
    finally:
        try:
            root.destroy()
        except tk.TclError:
            pass

    if FOUND:
        print(f"英文模式下仍有 {len(FOUND)} 处中文：")
        for item in FOUND:
            print("  ", item)
    else:
        print("英文界面：没有残留中文")

    wide_bad = 0
    root_w = tk.Tk()
    root_w.withdraw()
    try:
        i18n.set_lang(i18n.EN)
        cfgw = Config({"ui": {"lang": i18n.EN}}, path=os.path.join(
            os.environ.get("TMPDIR", "."), "osc2gaze_i18nw.json"))
        App(cfgw, root_w)
        root_w.update_idletasks()
        wide = width_report(root_w)
        wide_bad = len(wide)
        print("英文宽度检查：", "OK" if not wide else wide)
    finally:
        try:
            root_w.destroy()
        except tk.TclError:
            pass

    # 运行时切语言：中文界面 -> 切到英文，重建后也不能有中文残留
    switched_bad = 0
    root2 = tk.Tk()
    root2.withdraw()
    try:
        i18n.set_lang(i18n.ZH)
        cfg2 = Config({"ui": {"lang": i18n.ZH}}, path=os.path.join(
            os.environ.get("TMPDIR", "."), "osc2gaze_i18n2.json"))
        app = App(cfg2, root2)
        root2.update_idletasks()
        app.v["ui_lang"].set("English")
        app._on_lang_change()
        root2.update_idletasks()
        FOUND.clear()
        walk(root2)
        switched_bad = len(FOUND)
        if FOUND:
            print("切换语言后仍有中文：", FOUND[:5])
        else:
            print("运行时切到英文：正常")
        if i18n.get_lang() != i18n.EN:
            print("语言状态没切过去")
            switched_bad += 1
        i18n.set_lang(i18n.ZH)
    finally:
        try:
            root2.destroy()
        except tk.TclError:
            pass

    print(f"失败 {len(FOUND) + len(bad_templates) + switched_bad + wide_bad}")
    return 0 if not FOUND and not bad_templates and not switched_bad and not wide_bad else 1


if __name__ == "__main__":
    sys.exit(main())
