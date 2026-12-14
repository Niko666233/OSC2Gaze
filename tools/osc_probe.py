"""OSC 探针：监听一个端口，把收到的消息逐条打印出来。

用途：外设到手后先确认它到底发的是什么地址 / 什么参数顺序，再决定要不要
在 config.json 的 mapping.custom 里加映射。也用来确认转发有没有到位。

    python tools/osc_probe.py --port 9003
    python tools/osc_probe.py --port 9000 --raw     # 同时打印原始字节
"""

from __future__ import annotations

import argparse
import os
import socket
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bridge"))

from osc2gaze.osc import decode_packet  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="OSC 监听探针")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=9003)
    ap.add_argument("--raw", action="store_true", help="额外打印原始字节（十六进制）")
    args = ap.parse_args(argv)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((args.host, args.port))
    sock.settimeout(0.5)
    print(f"监听 {args.host}:{args.port}（Ctrl+C 退出）")

    total = 0
    window = []
    t0 = time.monotonic()
    try:
        while True:
            try:
                data, addr = sock.recvfrom(65535)
            except socket.timeout:
                continue
            now = time.monotonic()
            total += 1
            window.append(now)
            if now - window[0] > 1.0:
                window = [t for t in window if t >= now - 1.0]

            msgs = decode_packet(data)
            head = f"{addr[0]}:{addr[1]}  #{total}  {len(data)}B  {len(window)}/s"
            if not msgs:
                print(f"{head}  [未识别] " + (data[:32].hex() if args.raw else repr(data[:32])))
                continue
            for address, params in msgs:
                vals = ", ".join(f"{p:.4f}" if isinstance(p, float) else repr(p) for p in params)
                print(f"{head}  {address}  [{vals}]" + (f"  raw={data.hex()}" if args.raw else ""))
    except KeyboardInterrupt:
        pass
    finally:
        print(f"\n共 {total} 个包，{time.monotonic() - t0:.1f} 秒。")
        sock.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
