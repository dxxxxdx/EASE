"""有界内存截图缓存。预览和识别共享不可变的 PNG 字节。"""

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from threading import Lock

from .history import DEFAULT_KEEP


@dataclass(frozen=True, slots=True, eq=False)
class Frame:
    png: bytes = field(repr=False)
    time: datetime = field(default_factory=lambda: datetime.now().astimezone())
    path: Path | None = None

    @classmethod
    def load(cls, path: Path):
        try:
            when = datetime.strptime(path.stem, "%Y%m%d_%H%M%S_%f").astimezone()
        except ValueError:
            when = datetime.fromtimestamp(path.stat().st_mtime).astimezone()
        return cls(path.read_bytes(), when, path)


class FrameBuffer:
    def __init__(self, keep=DEFAULT_KEEP):
        self._frames = deque(maxlen=keep)
        self._lock = Lock()

    def push(self, frame: Frame, keep: int):
        if keep < 1:
            raise ValueError("至少保留一帧")
        with self._lock:
            if self._frames.maxlen != keep:
                self._frames = deque(self._frames, maxlen=keep)
            self._frames.append(frame)

    def recent(self) -> list[Frame]:
        with self._lock:
            return list(reversed(self._frames))
