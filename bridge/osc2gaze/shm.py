"""共享内存契约（写入端）。

布局必须与 shared/osc2gaze_shm.h 完全一致：256 字节、自然 8 字节对齐。
偏移表（字节）：
     0 magic (u32)        4 version (u32)      8  seq (u64)
    16 qpc (u64)         24 valid (u32)       28 flags (u32)
    32 center_q (4f)     48 left_q (4f)       64 right_q (4f)
    80 left_open (f)     84 right_open (f)    88 origin (3f)
   100 pitch_deg (f)    104 yaw_deg (f)      108 timeout_ms (u32)
   112 writer_pid (u32) 116 cfg_flags (u32)  120 reserved0 (u32)
   124 padding (4)      128 reader_xr_frames (u64) ... 160 pad -> 256
"""

from __future__ import annotations

import ctypes
import mmap
import os
import struct
import time
from typing import Optional, Sequence

__all__ = [
    "SHM_NAME", "MAGIC", "VERSION", "SIZE", "FMT",
    "VALID_CENTER", "VALID_LEFT", "VALID_RIGHT", "VALID_OPENNESS", "VALID_SIMULATED",
    "CFG_ENABLED", "CFG_OPENNESS",
    "qpc", "qpc_freq", "qpc_ms_between",
    "ShmWriter", "ShmReader", "Sample",
]

SHM_NAME = "Local\\OSC2GazeShm_v1"
MAGIC = 0x5A47324F          # 'O','2','G','Z'
VERSION = 1
SIZE = 256

VALID_CENTER = 0x1
VALID_LEFT = 0x2
VALID_RIGHT = 0x4
VALID_OPENNESS = 0x8
VALID_SIMULATED = 0x10

CFG_ENABLED = 0x1
CFG_OPENNESS = 0x2

FMT = "<IIQQII12f2f3f2fIIII4x4Q96x"
assert struct.calcsize(FMT) == SIZE, struct.calcsize(FMT)

# 字段顺序便于下面 pack_into 时对照
_FIELDS = (
    "magic", "version", "seq", "qpc", "valid", "flags",
    "center_q", "left_q", "right_q",
    "left_open", "right_open", "origin", "pitch", "yaw",
    "timeout_ms", "writer_pid", "cfg_flags", "reserved0",
    "reader_xr_frames", "reader_xr_qpc", "reader_drv_frames", "reader_drv_qpc",
)

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.QueryPerformanceCounter.argtypes = [ctypes.POINTER(ctypes.c_longlong)]
_k32.QueryPerformanceCounter.restype = ctypes.c_int
_k32.QueryPerformanceFrequency.argtypes = [ctypes.POINTER(ctypes.c_longlong)]
_k32.QueryPerformanceFrequency.restype = ctypes.c_int

# 这些必须显式声明，否则 64 位句柄会被截断成 int，OpenFileMapping 一定失败
_k32.OpenFileMappingA.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_char_p]
_k32.OpenFileMappingA.restype = ctypes.c_void_p
_k32.MapViewOfFile.argtypes = [ctypes.c_void_p, ctypes.c_uint32,
                               ctypes.c_uint32, ctypes.c_uint32, ctypes.c_size_t]
_k32.MapViewOfFile.restype = ctypes.c_void_p
_k32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
_k32.UnmapViewOfFile.restype = ctypes.c_int
_k32.CloseHandle.argtypes = [ctypes.c_void_p]
_k32.CloseHandle.restype = ctypes.c_int

_FREQ = ctypes.c_longlong()
_k32.QueryPerformanceFrequency(ctypes.byref(_FREQ))
_FREQ_HZ = float(_FREQ.value) or 1.0


def qpc() -> int:
    v = ctypes.c_longlong()
    _k32.QueryPerformanceCounter(ctypes.byref(v))
    return int(v.value)


def qpc_freq() -> float:
    return _FREQ_HZ


def qpc_ms_between(newer: int, older: int) -> float:
    return (newer - older) * 1000.0 / _FREQ_HZ


class Sample:
    """读出来的一帧（字段名与共享内存一致）。"""

    __slots__ = _FIELDS

    def __init__(self, **kw):
        for name in _FIELDS:
            setattr(self, name, kw.get(name))
        if self.center_q is None:
            self.center_q = (0.0, 0.0, 0.0, 1.0)
        if self.left_q is None:
            self.left_q = (0.0, 0.0, 0.0, 1.0)
        if self.right_q is None:
            self.right_q = (0.0, 0.0, 0.0, 1.0)
        if self.origin is None:
            self.origin = (0.0, 0.0, 0.0)

    def age_ms(self) -> float:
        return qpc_ms_between(qpc(), int(self.qpc or 0))

    def is_fresh(self) -> bool:
        limit = max(float(self.timeout_ms or 1000), 40.0)
        return self.age_ms() <= limit

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return (f"Sample(seq={self.seq} age={self.age_ms():.1f}ms valid=0x{int(self.valid or 0):x} "
                f"pitch={self.pitch:.2f} yaw={self.yaw:.2f} open={self.left_open:.2f}/"
                f"{self.right_open:.2f} q={self.center_q[0]:.3f},{self.center_q[1]:.3f},"
                f"{self.center_q[2]:.3f},{self.center_q[3]:.3f})")


class ShmWriter:
    """创建并写入命名共享内存（Python 端是唯一的写入者）。"""

    def __init__(self, name: str = SHM_NAME, size: int = SIZE) -> None:
        self.name = name
        self.size = size
        self._mm = mmap.mmap(-1, size, tagname=name)
        self._seq = 0
        self.pid = os.getpid()
        # 先写一个全零的合法头，避免读者在第一帧看到垃圾
        self._mm[:] = b"\x00" * size
        self.write(valid=0, cfg_flags=CFG_ENABLED, timeout_ms=1000)

    # ------------------------------------------------------------------
    def close(self) -> None:
        try:
            self._mm.close()
        except (BufferError, ValueError):
            pass

    def write(self, *, center_q: Sequence[float] = (0.0, 0.0, 0.0, 1.0),
              left_q: Sequence[float] = (0.0, 0.0, 0.0, 1.0),
              right_q: Sequence[float] = (0.0, 0.0, 0.0, 1.0),
              left_open: float = 1.0, right_open: float = 1.0,
              origin: Sequence[float] = (0.0, 0.0, 0.0),
              pitch: float = 0.0, yaw: float = 0.0,
              valid: int = 0, flags: int = 0,
              timeout_ms: int = 1000, cfg_flags: int = CFG_ENABLED) -> None:
        self._seq += 2
        blob = struct.pack(
            FMT, MAGIC, VERSION, self._seq, qpc(), valid, flags,
            *center_q, *left_q, *right_q,
            float(left_open), float(right_open), *origin, float(pitch), float(yaw),
            int(timeout_ms), self.pid, int(cfg_flags), 0,
            0, 0, 0, 0,
        )
        # seqlock：先写奇数 seq 表示"正在写"，写完再补偶数
        odd = struct.pack("<Q", self._seq | 1)
        self._mm[8:16] = odd
        self._mm[:8] = blob[:8]          # magic/version，只在这两个位置存放
        self._mm[16:] = blob[16:]
        self._mm[8:16] = struct.pack("<Q", self._seq)

    # ------------------------------------------------------------------
    def read_back(self) -> Optional[Sample]:
        """读回自己写的一帧（GUI 显示 Readers 心跳也用它）。"""
        return _unpack(self._mm[:SIZE])


class ShmReader:
    """跨进程读取（工具/测试用；C++ 侧是 header-only 的 Osc2GazeShmReader）。"""

    def __init__(self, name: str = SHM_NAME) -> None:
        self.name = name
        self._handle = None
        self._view = None
        self.open()

    def open(self) -> bool:
        if self._view:
            return True
        FILE_MAP_READ = 0x0004
        self._handle = _k32.OpenFileMappingA(FILE_MAP_READ, 0, self.name.encode("ascii"))
        if not self._handle:
            return False
        ptr = _k32.MapViewOfFile(self._handle, FILE_MAP_READ, 0, 0, SIZE)
        if not ptr:
            _k32.CloseHandle(self._handle)
            self._handle = None
            return False
        self._view = ptr
        return True

    def read(self) -> Optional[Sample]:
        if not self.open():
            return None
        buf = ctypes.string_at(self._view, SIZE)
        for _ in range(8):
            seq1 = struct.unpack_from("<Q", buf, 8)[0]
            if seq1 & 1:
                time.sleep(0.001)
                buf = ctypes.string_at(self._view, SIZE)
                continue
            sample = _unpack(buf)
            seq2 = struct.unpack_from("<Q", ctypes.string_at(self._view, SIZE), 8)[0]
            if seq1 == seq2 and sample is not None:
                return sample
            buf = ctypes.string_at(self._view, SIZE)
        return _unpack(buf)

    def close(self) -> None:
        if self._view:
            _k32.UnmapViewOfFile(ctypes.c_void_p(self._view))
            self._view = None
        if self._handle:
            _k32.CloseHandle(self._handle)
            self._handle = None


def _unpack(buf: bytes) -> Optional[Sample]:
    fields = struct.unpack(FMT, buf)
    values = {}
    i = 0
    for name in ("magic", "version", "seq", "qpc", "valid", "flags"):
        values[name] = fields[i]
        i += 1
    for name in ("center_q", "left_q", "right_q"):
        values[name] = tuple(fields[i:i + 4])
        i += 4
    for name in ("left_open", "right_open"):
        values[name] = fields[i]
        i += 1
    values["origin"] = tuple(fields[i:i + 3])
    i += 3
    for name in ("pitch", "yaw"):
        values[name] = fields[i]
        i += 1
    for name in ("timeout_ms", "writer_pid", "cfg_flags", "reserved0"):
        values[name] = fields[i]
        i += 1
    for name in ("reader_xr_frames", "reader_xr_qpc", "reader_drv_frames", "reader_drv_qpc"):
        values[name] = fields[i]
        i += 1
    if values["magic"] != MAGIC or values["version"] != VERSION:
        return None
    return Sample(**values)
