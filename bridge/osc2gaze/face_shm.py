"""面部表情共享内存写入端（契约见 shared/osc2gaze_face.h）。

与 shm.py 保持同样的 seqlock 写法：seq 奇数表示正在写，偶数表示稳定。
"""

from __future__ import annotations

import mmap
import os
import struct
from typing import Sequence

from .shm import qpc

SHM_NAME = "Local\\OSC2GazeFace_v1"
MAGIC = 0x4643324F          # 'O','2','C','F'
VERSION = 1
SIZE = 256

EYE_COUNT = 14
LIP_COUNT = 37
EXPR_COUNT = EYE_COUNT + LIP_COUNT

VALID = 0x00000001
ACTIVE = 0x00000002

FMT = "<IIQQIIII" + f"{EXPR_COUNT}f" + "I8x"
assert struct.calcsize(FMT) == SIZE, struct.calcsize(FMT)


class FaceWriter:
    def __init__(self, name: str = SHM_NAME, size: int = SIZE) -> None:
        self.name = name
        self.size = size
        self._mm = mmap.mmap(-1, size, tagname=name)
        self._seq = 0
        self.pid = os.getpid()
        self._mm[:] = b"\x00" * size
        self.write([0.0] * EXPR_COUNT, valid=0)

    def close(self) -> None:
        try:
            self._mm.close()
        except (BufferError, ValueError):
            pass

    def write(self, weights: Sequence[float], *, valid: int = 0,
              timeout_ms: int = 1000) -> None:
        values = list(weights)[:EXPR_COUNT]
        if len(values) < EXPR_COUNT:
            values += [0.0] * (EXPR_COUNT - len(values))
        self._seq += 2
        blob = struct.pack(FMT, MAGIC, VERSION, self._seq, qpc(), int(valid),
                           int(timeout_ms), EYE_COUNT, LIP_COUNT,
                           *[float(v) for v in values], self.pid)
        odd = struct.pack("<Q", self._seq | 1)
        self._mm[8:16] = odd
        self._mm[:8] = blob[:8]
        self._mm[16:] = blob[16:]
        self._mm[8:16] = struct.pack("<Q", self._seq)

    def read_back(self) -> dict:
        fields = struct.unpack(FMT, self._mm[:SIZE])
        return {
            "magic": fields[0], "version": fields[1], "seq": fields[2],
            "valid": fields[4], "eye": list(fields[8:8 + EYE_COUNT]),
            "lip": list(fields[8 + EYE_COUNT:8 + EXPR_COUNT]),
        }
