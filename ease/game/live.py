"""管理台和命令行共用的常驻采集流程。"""

import logging
from collections.abc import Callable
from threading import Event

from ease.capture import DEFAULT_INTERVAL, DEFAULT_KEEP, CaptureSession, Frame, FrameBuffer, ScreenshotService
from ease.device import ADBClient, ADBDevice
from .monitor import GameMonitor, Update
from .store import EggStore


def run_live(client: ADBClient, store: EggStore, log: logging.Logger, stop: Event, *,
             serial: str | None = None, interval: float = DEFAULT_INTERVAL, keep: int = DEFAULT_KEEP,
             buffer: FrameBuffer | None = None, filter_logger=None,
             notify: Callable[[Update], None] | None = None,
             on_frame: Callable[[ADBDevice, Frame], None] | None = None,
             on_wait: Callable[[str], None] | None = None) -> None:
    session = CaptureSession(None, log, interval, buffer if buffer is not None else FrameBuffer(keep))
    monitor = None

    def connect():
        return ScreenshotService(client.connect(serial, first_ready=True), keep=keep)

    def failed(count, detail):
        if on_wait:
            on_wait(detail)
        if count == 3 and monitor is not None:
            monitor.capture_failed(f"连续 3 次未能截图，自动重试中。{detail}")

    def process(frame):
        nonlocal monitor
        device = session.camera.device
        if on_frame:
            on_frame(device, frame)
        # 相同手机恢复时沿用监测状态，避免重复报警。换机后独立标记事件来源。
        if monitor is None or monitor.device != device.serial:
            monitor = GameMonitor(device.serial, store, log, notify=notify, filter_logger=filter_logger)
            log.info("已开始采集设备 %s", device.serial)
        monitor.process(frame)

    log.info("持续采集 %s，每 %g 秒一帧，内存保留 %d 张", serial or "首台可用设备", interval, keep)
    session.run(stop, process, connect=connect, on_failure=failed)
    log.info("采集已停止")
