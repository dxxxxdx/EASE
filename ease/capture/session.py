"""命令行和 Tk 共用的定时截图任务。"""

import logging
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from threading import Event
from time import monotonic

from ease.device import ADBError
from .frame import Frame, FrameBuffer
from .screenshot import ScreenshotService

DEFAULT_INTERVAL = 2.5


@dataclass(slots=True)
class CaptureSession:
    camera: ScreenshotService
    log: logging.Logger
    interval: float = DEFAULT_INTERVAL
    buffer: FrameBuffer = field(default_factory=FrameBuffer)

    def __post_init__(self):
        if not math.isfinite(self.interval) or self.interval < 0.1:
            raise ValueError("截图间隔至少为 0.1 秒")

    def run(self, stop: Event, on_frame: Callable[[Frame], None] | None = None) -> None:
        """立即拍第一帧，以开始时间计时。慢帧跳过错过的时隙。"""
        deadline = monotonic()
        errors = 0
        while not stop.is_set():
            started = monotonic()
            try:
                frame = Frame(self.camera.capture())
            except ADBError as exc:
                errors += 1
                if errors >= 3:
                    raise ADBError(f"连续 3 次采集失败，已停止。{exc}") from exc
                self.log.warning("跳过本次截图，%s", exc)
            else:
                errors = 0
                elapsed = (monotonic() - started) * 1000
                self.buffer.push(frame, self.camera.keep)
                self.log.debug("采集耗时 %.0f ms", elapsed)
                if on_frame:
                    on_frame(frame)

            deadline += self.interval
            now = monotonic()
            if deadline < now:
                deadline += math.ceil((now - deadline) / self.interval) * self.interval
            if stop.wait(max(0, deadline - now)):
                break
