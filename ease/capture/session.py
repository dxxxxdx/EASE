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
RETRY_SECONDS = 2.5


@dataclass(slots=True)
class CaptureSession:
    camera: ScreenshotService | None
    log: logging.Logger
    interval: float = DEFAULT_INTERVAL
    buffer: FrameBuffer = field(default_factory=FrameBuffer)

    def __post_init__(self):
        if not math.isfinite(self.interval) or self.interval < 0.1:
            raise ValueError("截图间隔至少为 0.1 秒")

    def run(self, stop: Event, on_frame: Callable[[Frame], None] | None = None, *,
            connect: Callable[[], ScreenshotService] | None = None,
            on_failure: Callable[[int, str], None] | None = None) -> None:
        """首帧立即采集。断开时重新发现设备，只有停止信号会结束重试。"""
        if self.camera is None and connect is None:
            raise ValueError("缺少截图设备或连接方法")
        deadline = monotonic()
        errors = 0
        previous_error = None
        while not stop.is_set():
            started = monotonic()
            try:
                if self.camera is None:
                    self.camera = connect()
                    if stop.is_set():
                        break
                frame = Frame(self.camera.capture())
            except (ADBError, OSError) as exc:
                if stop.is_set():
                    break
                if connect is not None:
                    self.camera = None
                errors += 1
                detail = str(exc)
                if errors == 1:
                    self.log.warning("暂时无法采集，每 %g 秒自动重试。%s", RETRY_SECONDS, detail)
                if on_failure and (detail != previous_error or errors == 3):
                    on_failure(errors, detail)
                previous_error = detail
                if stop.wait(RETRY_SECONDS):
                    break
                deadline = monotonic()
                continue

            if errors:
                self.log.info("已恢复截图，之前连续失败 %d 次", errors)
                errors = 0
                previous_error = None
            elapsed = (monotonic() - started) * 1000
            self.buffer.push(frame, self.camera.keep)
            self.log.debug("采集耗时 %.0f ms", elapsed)
            if on_frame:
                try:
                    on_frame(frame)
                except Exception:
                    self.log.exception("单帧处理失败，继续采集")

            deadline += self.interval
            now = monotonic()
            if deadline < now:
                deadline += math.ceil((now - deadline) / self.interval) * self.interval
            if stop.wait(max(0, deadline - now)):
                break
