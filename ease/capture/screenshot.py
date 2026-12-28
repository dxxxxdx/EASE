"""从 Android 读取一帧 PNG，按需保存到本机。"""

import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

from ease.core.paths import SCREENSHOT_DIR
from ease.device import ADBDevice, ADBError
from .history import DEFAULT_KEEP, ScreenshotHistory


@dataclass(slots=True)
class ScreenshotService:
    """从指定手机读取 PNG，只有调用 save() 才会写入文件。"""

    device: ADBDevice
    directory: Path = SCREENSHOT_DIR
    keep: int = DEFAULT_KEEP

    def capture(self) -> bytes:
        data = self.device.run("exec-out", "screencap", "-p")
        _check_png(data)
        return data

    def save(self) -> Path:
        return ScreenshotHistory(self.directory).store(self.capture(), self.keep)


def _check_png(data: bytes) -> None:
    """检查 PNG 分块及校验和，避免把 ADB 错误文本或中断的传输当作截图。"""
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ADBError("截图失败，手机没有返回 PNG 图像")
    offset = 8
    has_pixels = False
    view = memoryview(data)
    while offset + 12 <= len(data):
        size, kind = struct.unpack_from(">I4s", data, offset)
        end = offset + 8 + size
        if end + 4 > len(data):
            break
        if offset == 8 and (kind != b"IHDR" or size != 13):
            break
        if zlib.crc32(view[offset + 4:end]) != struct.unpack_from(">I", data, end)[0]:
            break
        if kind == b"IDAT" and size:
            has_pixels = True
        if kind == b"IEND":
            if has_pixels and size == 0 and end + 4 == len(data):
                return
            break
        offset = end + 4
    raise ADBError("截图失败，PNG 数据不完整或已损坏")
