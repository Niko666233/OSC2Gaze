"""界面布局截图（开发期用）：逐个页签抓图，便于肉眼/视觉模型检查裁切。"""

import os
import sys
import time
import tkinter as tk

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bridge"))

from PIL import ImageGrab  # noqa: E402

from osc2gaze.config import Config  # noqa: E402
from osc2gaze.gui import App  # noqa: E402

OUT = os.path.dirname(os.path.abspath(__file__))


def main() -> int:
    root = tk.Tk()
    app = App(Config(None), root=root)
    root.update()
    for _ in range(20):
        root.update()
        time.sleep(0.05)

    x, y = root.winfo_rootx(), root.winfo_rooty()
    w, h = root.winfo_width(), root.winfo_height()

    for idx, name in enumerate(("io", "out", "sim", "log")):
        app.nb.select(idx)
        root.update()
        for _ in range(6):
            root.update()
            time.sleep(0.05)
        img = ImageGrab.grab(bbox=(x, y, x + w, y + h))
        path = os.path.join(OUT, f"gui_{idx}_{name}.png")
        img.save(path)
        print(f"{path}  {img.size}")

    # 顺带报告控件是否越界
    root_h = root.winfo_height()
    for idx, frame in enumerate((app.tab_io, app.tab_out, app.tab_sim, app.tab_log)):
        app.nb.select(idx)
        root.update()
        for child in frame.winfo_children():
            bottom = child.winfo_rooty() - y + child.winfo_height()
            if bottom > root_h - 8:
                print(f"  [溢出] 页 {idx} 控件 {child.winfo_class()} 底边 {bottom} > {root_h - 8}")

    app.on_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
