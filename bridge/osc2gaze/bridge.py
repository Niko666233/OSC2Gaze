"""桥接核心：收 OSC -> 解析 -> 平滑 -> 写共享内存（+ 原样转发给 VRChat）。

线程模型：
    rx 线程  绑定 UDP 端口，边转发原始字节边解析
    tx 线程  按 output.hz 把最新数据（平滑后）写进共享内存
GUI 只负责改配置与显示状态，全部逻辑在这里，方便无头测试。
"""

from __future__ import annotations

import math
import socket
import threading
import time
from typing import Any, Callable, Dict, Optional, Tuple

from .config import Config
from .filter import Smoother
from .facial import FaceState, is_avatar_param
from .facial import weights as facial_weights
from .face_shm import ACTIVE as FACE_ACTIVE, VALID as FACE_VALID, FaceWriter
from .mapping import DEFAULT_AXIS_MAX_DEG, GazeState, MappingTable
from .mathutil import pitch_yaw_to_dir, pitch_yaw_to_quat
from .osc import decode_packet
from . import vrcface
from .i18n import fmt
from .shm import (CFG_ENABLED, CFG_OPENNESS, VALID_CENTER, VALID_LEFT,
                  VALID_OPENNESS, VALID_RIGHT, VALID_SIMULATED, ShmWriter)

__all__ = ["Bridge"]


class Bridge:
    def __init__(self, cfg: Optional[Config] = None,
                 log: Optional[Callable[[str], None]] = None) -> None:
        self.cfg = cfg or Config()
        self.log = log or (lambda _m: None)

        self.state = GazeState()
        self._lock = threading.Lock()
        self._stats_lock = threading.Lock()

        self.mapping = MappingTable(self.cfg.get("mapping", "custom", []))
        self.smoother = Smoother(
            mode=self.cfg.get("filter", "mode", "oneeuro"),
            alpha=float(self.cfg.get("filter", "alpha", 0.55)),
            min_cutoff=float(self.cfg.get("filter", "min_cutoff", 1.2)),
            beta=float(self.cfg.get("filter", "beta", 0.03)),
        )
        self.writer = ShmWriter()
        self.face = FaceState()
        try:
            self.face_writer: Optional[FaceWriter] = FaceWriter()
        except Exception as exc:  # 共享内存建不出来不该拖垮眼动
            self.face_writer = None
            self.log(fmt("face_shm_fail", exc=exc))

        self._stop = threading.Event()
        self._rx_thread: Optional[threading.Thread] = None
        self._tx_thread: Optional[threading.Thread] = None
        self._sock_in: Optional[socket.socket] = None
        self._sock_fwd: Optional[socket.socket] = None

        self._last_filtered_ts = -1.0
        self._filtered = (0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 1.0, 1.0)  # p, y, lp, ly, rp, ry, lop, rop
        self.running = False
        self.last_error = ""
        self._unknown_addrs: set = set()
        self._unknown_raw: set = set()
        self._blob_warned = False

        self.stats: Dict[str, Any] = {
            "packets": 0,
            "forwarded": 0,
            "forward_errors": 0,
            "parsed": 0,
            "ignored": 0,
            "known_ignored": 0,
            "blobs": 0,
            "rate": 0,
            "last_address": "",
            "last_packet": 0.0,
            "started": 0.0,
        }
        self._rate_window: list[Tuple[float, int]] = []

    # ==================================================================
    # 生命周期
    # ==================================================================
    def start(self) -> None:
        if self.running:
            return
        host = str(self.cfg.get("input", "host", "0.0.0.0"))
        port = int(self.cfg.get("input", "port", 9003))

        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
        except OSError as exc:
            sock.close()
            self.last_error = fmt("bind_failed", addr=f"{host}:{port}", exc=exc)
            self.log(self.last_error)
            raise

        sock.settimeout(0.2)
        self._sock_in = sock
        self._sock_fwd = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._stop.clear()
        self.running = True
        self.stats["started"] = time.monotonic()

        self._rx_thread = threading.Thread(target=self._rx_loop, name="bridge-rx", daemon=True)
        self._tx_thread = threading.Thread(target=self._tx_loop, name="bridge-tx", daemon=True)
        self._rx_thread.start()
        self._tx_thread.start()

        fwd = self.cfg.get("forward")
        fwd_txt = fmt("fwd_on", host=fwd["host"], port=fwd["port"]) if fwd.get("enabled") else fmt("fwd_off")
        self.log(fmt("bridge_started", addr=f"{host}:{port}", fwd=fwd_txt))

    def stop(self) -> None:
        self._stop.set()
        for th in (self._rx_thread, self._tx_thread):
            if th:
                th.join(timeout=1.5)
        self._rx_thread = self._tx_thread = None
        for s in (self._sock_in, self._sock_fwd):
            if s:
                try:
                    s.close()
                except OSError:
                    pass
        self._sock_in = self._sock_fwd = None
        if self.running:
            self.log(fmt("bridge_stopped"))
        self.running = False

    def close(self) -> None:
        self.stop()
        self.writer.close()
        if self.face_writer is not None:
            self.face_writer.close()
            self.face_writer = None

    # ==================================================================
    # 配置热更新（GUI 保存时调用）
    # ==================================================================
    def apply_config(self, cfg: Config) -> None:
        self.cfg = cfg
        self.mapping = MappingTable(cfg.get("mapping", "custom", []))
        self.smoother = Smoother(
            mode=cfg.get("filter", "mode", "oneeuro"),
            alpha=float(cfg.get("filter", "alpha", 0.55)),
            min_cutoff=float(cfg.get("filter", "min_cutoff", 1.2)),
            beta=float(cfg.get("filter", "beta", 0.03)),
        )
        self._last_filtered_ts = -1.0

    # ==================================================================
    # 收包
    # ==================================================================
    def _rx_loop(self) -> None:
        assert self._sock_in is not None
        while not self._stop.is_set():
            try:
                data, _addr = self._sock_in.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break
            if not data:
                continue

            now = time.monotonic()
            self._forward(data)

            messages = decode_packet(data)
            with self._stats_lock:
                self.stats["packets"] += 1
                self.stats["last_packet"] = now
                self._rate_window.append((now, 1))
                if now - self._rate_window[0][0] > 1.0:
                    cutoff = now - 1.0
                    self._rate_window = [e for e in self._rate_window if e[0] >= cutoff]
                self.stats["rate"] = len(self._rate_window)

            if not messages:
                with self._stats_lock:
                    self.stats["ignored"] += 1
                key = data[:16].hex()
                if key not in self._unknown_raw:
                    self._unknown_raw.add(key)
                    self.log(fmt("bad_packet", size=len(data), head=key))
                continue

            with self._lock:
                for address, args in messages:
                    if (address == vrcface.ADDRESS and args
                            and isinstance(args[0], (bytes, bytearray))):
                        # VRChat 原生面捕：一条 102 字节 blob 同时带注视/眼睑/表情
                        if len(args[0]) != vrcface.BLOB_BYTES and not self._blob_warned:
                            self._blob_warned = True
                            self.log(fmt("blob_len", size=len(args[0]), expect=vrcface.BLOB_BYTES))
                        vrcface.apply(self.state, self.face, args[0],
                                      limit_deg=DEFAULT_AXIS_MAX_DEG)
                        self.state.simulated = False
                        self.state.last_time = now
                        self.state.last_address = address
                        with self._stats_lock:
                            self.stats["parsed"] += 1
                            self.stats["blobs"] += 1
                    elif self.mapping.apply(self.state, address, args, now):
                        self.state.simulated = False
                        with self._stats_lock:
                            self.stats["parsed"] += 1
                            self.stats["last_address"] = address
                    elif self.face.apply(address, args):
                        # 面部参数（下颌/嘴/舌/眼睑），走 HTC 面部扩展那条线
                        self.state.simulated = False
                        with self._stats_lock:
                            self.stats["parsed"] += 1
                    elif is_avatar_param(address):
                        # 头像参数空间里的其它量（VRCFT 派生态、Toggle、Active 标志）：
                        # 本工具不消费，但已经原样转发给 VRChat，不算未识别
                        with self._stats_lock:
                            self.stats["known_ignored"] += 1
                    else:
                        with self._stats_lock:
                            self.stats["ignored"] += 1
                        if address not in self._unknown_addrs:
                            self._unknown_addrs.add(address)
                            preview = ", ".join(
                                f"{a:.3f}" if isinstance(a, float) else repr(a) for a in args[:6])
                            self.log(fmt("unknown_addr", addr=address, preview=preview))

    def _forward(self, data: bytes) -> None:
        fwd = self.cfg.get("forward")
        if not fwd.get("enabled") or self._sock_fwd is None:
            return
        target = (str(fwd.get("host", "127.0.0.1")), int(fwd.get("port", 9000)))
        if target == (str(self.cfg.get("input", "host")), int(self.cfg.get("input", "port"))):
            return  # 自己发给自己会无限循环，直接忽略
        try:
            self._sock_fwd.sendto(data, target)   # 原始字节，绝不重新编码
            with self._stats_lock:
                self.stats["forwarded"] += 1
        except OSError as exc:
            with self._stats_lock:
                self.stats["forward_errors"] += 1
            self.last_error = f"转发失败: {exc}"

    # ==================================================================
    # 写共享内存
    # ==================================================================
    def _tx_loop(self) -> None:
        next_t = time.monotonic()
        while not self._stop.is_set():
            try:
                self.publish_once()
            except Exception as exc:  # pragma: no cover - 保命
                self.last_error = f"publish 失败: {exc}"
                self.log(self.last_error)

            hz = max(1.0, float(self.cfg.get("output", "hz", 90)))
            next_t += 1.0 / hz
            sleep = next_t - time.monotonic()
            if sleep > 0:
                time.sleep(sleep)
            else:
                next_t = time.monotonic()

    def publish_once(self, now: Optional[float] = None) -> Dict[str, Any]:
        """算一帧并写进共享内存，返回这一帧的摘要（GUI 显示用）。"""
        now = time.monotonic() if now is None else now
        out = self.cfg.get("output")
        tr = self.cfg.get("transform")
        enabled = bool(out.get("enabled", True))
        timeout_ms = int(out.get("timeout_ms", 800))
        use_openness = bool(out.get("openness", True))
        gain = float(tr.get("gain", 1.0))
        max_deg = float(tr.get("max_deg", 60.0))
        invert_p = bool(tr.get("invert_pitch", False))
        invert_y = bool(tr.get("invert_yaw", False))
        swap = bool(tr.get("swap_eyes", False))
        p_off = float(tr.get("pitch_offset", 0.0))
        y_off = float(tr.get("yaw_offset", 0.0))

        with self._lock:
            age_ms = (now - self.state.last_time) * 1000.0 if self.state.last_time else 1e9
            have = self.state.have_center
            fresh = enabled and have and age_ms <= timeout_ms
            snapshot = self.state.snapshot()
            ts = self.state.last_time

        if fresh and ts != self._last_filtered_ts:
            cp = self.smoother.update("cp", snapshot["center_pitch"], now)
            cy = self.smoother.update("cy", snapshot["center_yaw"], now)
            lp = self.smoother.update("lp", snapshot["left_pitch"], now)
            ly = self.smoother.update("ly", snapshot["left_yaw"], now)
            rp = self.smoother.update("rp", snapshot["right_pitch"], now)
            ry = self.smoother.update("ry", snapshot["right_yaw"], now)
            lop = self.smoother.update("lop", snapshot["left_open"], now)
            rop = self.smoother.update("rop", snapshot["right_open"], now)
            self._filtered = (cp, cy, lp, ly, rp, ry, lop, rop)
            self._last_filtered_ts = ts

        cp, cy, lp, ly, rp, ry, lop, rop = self._filtered
        ps, ys = (-1.0 if invert_p else 1.0), (-1.0 if invert_y else 1.0)
        cp = cp * gain * ps + p_off
        cy = cy * gain * ys + y_off
        lp = lp * gain * ps + p_off
        ly = ly * gain * ys + y_off
        rp = rp * gain * ps + p_off
        ry = ry * gain * ys + y_off
        if swap:
            lp, rp = rp, lp
            ly, ry = ry, ly

        cp = max(-max_deg, min(max_deg, cp))
        cy = max(-max_deg, min(max_deg, cy))
        lp = max(-max_deg, min(max_deg, lp))
        ly = max(-max_deg, min(max_deg, ly))
        rp = max(-max_deg, min(max_deg, rp))
        ry = max(-max_deg, min(max_deg, ry))
        lop = max(0.0, min(1.0, lop))
        rop = max(0.0, min(1.0, rop))
        op = (lop + rop) * 0.5

        center_q = pitch_yaw_to_quat(cp, cy)
        left_q = pitch_yaw_to_quat(lp, ly)
        right_q = pitch_yaw_to_quat(rp, ry)

        valid = 0
        cfg_flags = CFG_ENABLED if enabled else 0
        if fresh:
            valid |= VALID_CENTER | VALID_LEFT | VALID_RIGHT
            if snapshot["have_openness"]:
                valid |= VALID_OPENNESS
                if use_openness:
                    cfg_flags |= CFG_OPENNESS
        if snapshot["simulated"]:
            valid |= VALID_SIMULATED

        self.writer.write(
            center_q=center_q, left_q=left_q, right_q=right_q,
            left_open=lop, right_open=rop,
            origin=(0.0, 0.0, 0.0),                 # 中心注视原点 = 眼根（HMD 局部原点）
            pitch=cp, yaw=cy,
            valid=valid, timeout_ms=timeout_ms, cfg_flags=cfg_flags,
        )

        if self.face_writer is not None:
            face_valid = FACE_VALID | (FACE_ACTIVE if fresh else 0)
            try:
                self.face_writer.write(
                    facial_weights(self.face.snapshot(), lp, ly, rp, ry,
                                   limit_deg=DEFAULT_AXIS_MAX_DEG),
                    valid=face_valid, timeout_ms=timeout_ms)
            except Exception as exc:  # 面部数据坏掉不能连带眼动
                self.log(fmt("face_write_failed", exc=exc))
                self.face_writer = None

        return {
            "fresh": fresh, "age_ms": age_ms, "pitch": cp, "yaw": cy,
            "left_pitch": lp, "left_yaw": ly, "right_pitch": rp, "right_yaw": ry,
            "open": op, "left_open": lop, "right_open": rop,
            "valid": valid, "dir": pitch_yaw_to_dir(cp, cy),
        }

    # ==================================================================
    # 状态查询（GUI / 测试）
    # ==================================================================
    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            snap = self.state.snapshot()
            last = self.state.last_time
        snap["last_time"] = last
        snap["face_count"] = self.face.count
        snap["face_params"] = len(self.face.values)
        snap.update({
            "running": self.running,
            "age_ms": (time.monotonic() - last) * 1000.0 if last else 1e9,
            "stats": dict(self.stats),
            "last_error": self.last_error,
        })
        return snap

    def readers(self) -> Dict[str, Any]:
        sample = self.writer.read_back()
        if sample is None:
            return {"xr_frames": 0, "drv_frames": 0, "xr_age_ms": 1e9, "drv_age_ms": 1e9}
        from .shm import qpc, qpc_ms_between

        now = qpc()
        return {
            "xr_frames": sample.reader_xr_frames,
            "drv_frames": sample.reader_drv_frames,
            "xr_age_ms": qpc_ms_between(now, sample.reader_xr_qpc) if sample.reader_xr_qpc else 1e9,
            "drv_age_ms": qpc_ms_between(now, sample.reader_drv_qpc) if sample.reader_drv_qpc else 1e9,
        }
