"""最小 OSC 1.0 编解码。

只做本项目用得到的部分：地址 + 类型标签（,f ,i ,s ,b ,T ,F ,d）+ bundle。
转发走的是原始字节，不经过这里的编码，所以即使遇到不认识的类型，
原始数据依然能原封不动地送到 VRChat。
"""

from __future__ import annotations

import struct
from typing import Any, List, Sequence, Tuple

__all__ = ["encode_message", "decode_packet", "decode_message", "OscError"]


class OscError(ValueError):
    pass


def _pad4(n: int) -> int:
    return (4 - (n & 3)) & 3


def _encode_string(s: str) -> bytes:
    raw = s.encode("utf-8")
    return raw + b"\x00" * (1 + _pad4(len(raw) + 1))


def encode_message(address: str, *args: Any) -> bytes:
    """把一条 OSC 消息编码成 bytes。"""
    if not address.startswith("/"):
        raise OscError(f"OSC 地址必须以 / 开头: {address!r}")

    tags = ","
    payload = bytearray()
    for a in args:
        if isinstance(a, bool):
            tags += "T" if a else "F"
        elif isinstance(a, int):
            tags += "i"
            payload += struct.pack(">i", a)
        elif isinstance(a, float):
            tags += "f"
            payload += struct.pack(">f", a)
        elif isinstance(a, str):
            tags += "s"
            payload += _encode_string(a)
        elif isinstance(a, (bytes, bytearray)):
            tags += "b"
            payload += struct.pack(">i", len(a)) + bytes(a) + b"\x00" * _pad4(len(a))
        else:  # pragma: no cover - 调用方 bug
            raise OscError(f"不支持的 OSC 参数类型: {type(a).__name__}")

    return _encode_string(address) + _encode_string(tags) + bytes(payload)


def _read_string(data: bytes, offset: int) -> Tuple[str, int]:
    end = data.find(b"\x00", offset)
    if end < 0:
        raise OscError("OSC 字符串没有结尾")
    s = data[offset:end].decode("utf-8", "replace")
    return s, offset + (end - offset) + 1 + _pad4(end - offset + 1)


def decode_message(data: bytes, offset: int = 0, end: int | None = None) -> Tuple[str, List[Any], int]:
    """解一条消息，返回 (address, args, 下一条消息的偏移)。"""
    if end is None:
        end = len(data)
    address, offset = _read_string(data, offset)
    if not address.startswith("/"):
        raise OscError(f"不是 OSC 消息: {address!r}")

    args: List[Any] = []
    if offset >= end:
        return address, args, offset

    tags, offset = _read_string(data, offset)
    if not tags.startswith(","):
        raise OscError(f"OSC 类型标签缺失: {tags!r}")

    for tag in tags[1:]:
        if tag == "f":
            (v,) = struct.unpack_from(">f", data, offset)
            offset += 4
        elif tag == "d":
            (v,) = struct.unpack_from(">d", data, offset)
            offset += 8
        elif tag == "i":
            (v,) = struct.unpack_from(">i", data, offset)
            offset += 4
        elif tag in "hH":
            (v,) = struct.unpack_from(">H" if tag == "H" else ">q", data, offset)
            offset += 8 if tag == "h" else 4
        elif tag == "s":
            v, offset = _read_string(data, offset)
        elif tag == "b":
            (n,) = struct.unpack_from(">i", data, offset)
            offset += 4
            v = data[offset:offset + n]
            offset += n + _pad4(n)
        elif tag == "T":
            v = True
        elif tag == "F":
            v = False
        elif tag in "NI":
            v = None
        else:
            raise OscError(f"不支持的 OSC 类型标签: {tag!r}")
        args.append(v)

    return address, args, offset


def decode_packet(data: bytes) -> List[Tuple[str, Sequence[Any]]]:
    """解一个 UDP 包，返回其中所有 (address, args)。支持 bundle。"""
    if data.startswith(b"#bundle\x00"):
        out: List[Tuple[str, Sequence[Any]]] = []
        offset = 16  # "#bundle\0" + 8 字节 timetag
        while offset + 4 <= len(data):
            (size,) = struct.unpack_from(">i", data, offset)
            offset += 4
            if size <= 0 or offset + size > len(data):
                break
            out.extend(decode_packet(data[offset:offset + size]))
            offset += size
        return out

    try:
        address, args, _ = decode_message(data)
    except (OscError, struct.error, UnicodeDecodeError):
        return []
    return [(address, args)]
