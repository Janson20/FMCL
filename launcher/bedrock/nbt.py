"""基岩版 NBT —— 只读解析 ``level.dat`` 的 8 字节头与小端 NBT 根 Compound。

只服务世界元数据展示：支持 1-12 号常用标签，不支持写入。对嵌套深度、标签总数、
单文件大小设上限，脏数据抛 ``NbtError``，由扫描层记为该世界的 ``metaError``，
不能拖垮整个世界列表。字符串按 UTF-8 解码，非法字节替换而不是抛错。
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any, Dict, List, Tuple

TAG_END = 0
TAG_BYTE = 1
TAG_SHORT = 2
TAG_INT = 3
TAG_LONG = 4
TAG_FLOAT = 5
TAG_DOUBLE = 6
TAG_BYTE_ARRAY = 7
TAG_STRING = 8
TAG_LIST = 9
TAG_COMPOUND = 10
TAG_INT_ARRAY = 11
TAG_LONG_ARRAY = 12

MAX_DEPTH = 32
MAX_TAGS = 200000
MAX_LEVEL_DAT_BYTES = 16 * 1024 * 1024


class NbtError(ValueError):
    """NBT 数据损坏或超出解析上限。"""


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0
        self.tags = 0

    def read(self, count: int) -> bytes:
        end = self.pos + count
        if count < 0 or end > len(self.data):
            raise NbtError("unexpected end of nbt data")
        chunk = self.data[self.pos : end]
        self.pos = end
        return chunk

    def u8(self) -> int:
        return self.read(1)[0]

    def i16(self) -> int:
        return struct.unpack("<h", self.read(2))[0]

    def i32(self) -> int:
        return struct.unpack("<i", self.read(4))[0]

    def line_length(self, count: int, minimum: int) -> int:
        if count < 0 or count > (len(self.data) - self.pos) // minimum:
            raise NbtError("invalid nbt array length")
        return count

    def string(self) -> str:
        length = struct.unpack("<H", self.read(2))[0]
        return self.read(length).decode("utf-8", errors="replace")

    def count_tag(self) -> None:
        self.tags += 1
        if self.tags > MAX_TAGS:
            raise NbtError("too many nbt tags")

    def payload(self, tag_type: int, depth: int) -> Any:
        if depth > MAX_DEPTH:
            raise NbtError("nbt nesting too deep")
        self.count_tag()
        if tag_type == TAG_BYTE:
            return struct.unpack("<b", self.read(1))[0]
        if tag_type == TAG_SHORT:
            return self.i16()
        if tag_type == TAG_INT:
            return self.i32()
        if tag_type == TAG_LONG:
            return struct.unpack("<q", self.read(8))[0]
        if tag_type == TAG_FLOAT:
            return struct.unpack("<f", self.read(4))[0]
        if tag_type == TAG_DOUBLE:
            return struct.unpack("<d", self.read(8))[0]
        if tag_type == TAG_BYTE_ARRAY:
            length = self.line_length(self.i32(), 1)
            return self.read(length)
        if tag_type == TAG_STRING:
            return self.string()
        if tag_type == TAG_LIST:
            element_type = self.u8()
            length = self.line_length(self.i32(), 1)
            if length == 0:
                return []
            if element_type == TAG_END or element_type > TAG_LONG_ARRAY:
                raise NbtError("invalid nbt list element type")
            return [self.payload(element_type, depth + 1) for _ in range(length)]
        if tag_type == TAG_COMPOUND:
            result: Dict[str, Any] = {}
            while True:
                child_type = self.u8()
                if child_type == TAG_END:
                    return result
                if child_type > TAG_LONG_ARRAY:
                    raise NbtError("unknown nbt tag type")
                name = self.string()
                result[name] = self.payload(child_type, depth + 1)
        if tag_type == TAG_INT_ARRAY:
            length = self.line_length(self.i32(), 4)
            return list(struct.unpack(f"<{length}i", self.read(length * 4))) if length else []
        if tag_type == TAG_LONG_ARRAY:
            length = self.line_length(self.i32(), 8)
            return list(struct.unpack(f"<{length}q", self.read(length * 8))) if length else []
        raise NbtError(f"unknown nbt tag type {tag_type}")

    def root(self) -> Dict[str, Any]:
        tag_type = self.u8()
        if tag_type != TAG_COMPOUND:
            raise NbtError("nbt root must be a compound")
        self.string()  # 根名（通常为空串）
        value = self.payload(TAG_COMPOUND, 0)
        return value if isinstance(value, dict) else {}


def parse_nbt_bytes(data: bytes) -> Dict[str, Any]:
    """解析裸 NBT（不含 level.dat 的 8 字节头）。"""
    return _Reader(bytes(data)).root()


def parse_level_dat_bytes(data: bytes) -> Tuple[int, Dict[str, Any]]:
    """解析 ``level.dat`` 字节，返回 ``(头版本号, 根 Compound)``。"""
    raw = bytes(data)
    if len(raw) > MAX_LEVEL_DAT_BYTES:
        raise NbtError("level.dat too large")
    if len(raw) < 12:
        raise NbtError("level.dat too short")
    header_version, payload_length = struct.unpack_from("<ii", raw, 0)
    payload = raw[8:]
    if payload_length > 0 and payload_length <= len(payload):
        payload = payload[:payload_length]
    return int(header_version), _Reader(payload).root()


def read_level_dat(path: Path) -> Tuple[int, Dict[str, Any]]:
    """读取并解析世界目录下的 ``level.dat``。"""
    file_path = Path(path)
    try:
        size = file_path.stat().st_size
    except OSError as exc:
        raise NbtError(f"level.dat unreadable: {exc}") from exc
    if size > MAX_LEVEL_DAT_BYTES:
        raise NbtError("level.dat too large")
    try:
        raw = file_path.read_bytes()
    except OSError as exc:
        raise NbtError(f"level.dat unreadable: {exc}") from exc
    return parse_level_dat_bytes(raw)


def as_int(value: Any) -> int | None:
    """宽松取整数（排除 bool 被当作 int）。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    return None


def as_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int,)):
        return bool(value)
    return None


__all__ = [
    "MAX_LEVEL_DAT_BYTES",
    "NbtError",
    "as_bool",
    "as_int",
    "parse_level_dat_bytes",
    "parse_nbt_bytes",
    "read_level_dat",
]
