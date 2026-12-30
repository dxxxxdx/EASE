"""唯一的采集任务持有设备、识别状态、内存截图和电池读数。"""

import logging
import math
import os
from collections import deque
from dataclasses import asdict
from threading import Event, Lock, Thread

from ease.capture import DEFAULT_INTERVAL, DEFAULT_KEEP, Frame, FrameBuffer, ScreenshotService
from ease.device import ADBClient, ADBError, BatteryReader
from ease.game.live import run_live
from ease.game.monitor import GameMonitor


class RecentLogs(logging.Handler):
    """保留 GUI 最近的日志，窗口关闭时也不积压无界队列。"""

    def __init__(self):
        super().__init__(logging.INFO)
        self.entries = deque(maxlen=200)
        self.number = 0

    def emit(self, record):
        self.number += 1
        text = getattr(record, "panel_text", None) or record.getMessage()
        self.entries.append((self.number, record.created, record.levelno, text[:800]))

    def since(self, number):
        with self.lock:
            return [entry for entry in self.entries if entry[0] > number]


class Collector:
    def __init__(self, store, log, *, client=None, filter_logger=None):
        self.client = client or ADBClient()
        self.store = store
        self.log = log
        self.filter_logger = filter_logger
        self.logs = RecentLogs()
        self.log.addHandler(self.logs)
        self.frames = FrameBuffer()
        self.lock = Lock()
        self.stop = Event()
        self.failed = Event()
        self.thread = None
        self.closing = False
        self.battery = None
        self.info = dict(pid=os.getpid(), mode=None, device=None, waiting="", battery=None,
                         serial=None, interval=DEFAULT_INTERVAL, keep=DEFAULT_KEEP,
                         devices=[], scan_id=0, records=0, game=["监测已停止", "unknown"])

    def state(self, since=0):
        with self.lock:
            data = dict(self.info)
        data["logs"] = self.logs.since(since)
        return data

    def change(self, **values):
        with self.lock:
            self.info.update(values)

    def command(self, command, *, serial=None, interval=DEFAULT_INTERVAL, keep=DEFAULT_KEEP):
        if command == "pause":
            with self.lock:
                if self.info["mode"] == "capture":
                    self.info["mode"] = "stopping"
                    self.stop.set()
            return
        if command not in ("capture", "once", "connect", "scan"):
            raise ValueError("未知的采集命令")
        if serial is not None and (not isinstance(serial, str) or not serial):
            raise ValueError("无效的设备序列号")
        if not isinstance(interval, (float, int)) or not math.isfinite(interval) or not 0.1 <= interval <= 86400:
            raise ValueError("采集间隔必须为 0.1 到 86400 秒")
        if not isinstance(keep, int) or keep < 1:
            raise ValueError("内存保留张数必须为正整数")
        with self.lock:
            if self.closing or self.info["mode"] is not None:
                raise ValueError("后台任务正在运行，请先停止当前采集")
            self.stop.clear()
            self.battery = None
            self.info.update(mode=command, serial=serial, interval=interval, keep=keep,
                             device=None, waiting="", battery=None, game=["等待设备", "pending"])
            self.thread = Thread(target=self._work, args=(command, serial, interval, keep),
                                 name="ease-capture")
            self.thread.start()

    def _waiting(self, detail):
        self.battery = None
        self.change(device=None, waiting=detail, battery=None, game=["等待有效截图", "pending"])

    def _notify(self, update):
        with self.lock:
            self.info["game"] = [update.message, update.state]
            self.info["records"] += len(update.new_events)

    def _sample(self, device, frame=None):
        if self.battery is None or self.battery.device.serial != device.serial:
            self.battery = BatteryReader(device)
            self.change(device=device.serial, waiting="", battery=None)
        reading = self.battery.poll()
        if reading is not None:
            self.change(battery={**asdict(reading), "time": reading.time.isoformat()})

    def _work(self, mode, serial, interval, keep):
        try:
            if mode == "scan":
                devices = self.client.devices()
                with self.lock:
                    self.info["game"] = ["监测已停止", "unknown"]
                    self.info["devices"] = devices
                    self.info["scan_id"] += 1
                self.log.info("发现 %d 台设备", len(devices))
            elif mode == "capture":
                run_live(self.client, self.store, self.log, self.stop, serial=serial,
                         interval=interval, keep=keep, buffer=self.frames,
                         filter_logger=self.filter_logger, notify=self._notify,
                         on_frame=self._sample, on_wait=self._waiting)
            else:
                device = self.client.connect(serial, first_ready=True)
                self._sample(device)
                self.log.info("已连接 %s", device.serial)
                self.change(game=["游戏状态待检测", "unknown"])
                if mode == "once":
                    path = ScreenshotService(device, keep=keep).save()
                    self.log.info("已保存 %s", path.name)
                    frame = Frame.load(path)
                    self.frames.push(frame, keep)
                    GameMonitor(device.serial, self.store, self.log, notify=self._notify,
                                filter_logger=self.filter_logger).process(frame)
        except (ADBError, OSError) as exc:
            self.log.error("%s", exc)
            self.change(game=["设备不可用", "unknown"])
        except Exception:
            self.log.exception("后台任务异常")
            self.change(game=["后台任务异常", "unknown"])
        finally:
            with self.lock:
                if mode == "capture":
                    if not self.stop.is_set():
                        # 未请求停止却结束时，让主循环退出，由 systemd 重启。
                        self.failed.set()
                    self.info.update(game=["监测已停止", "unknown"], waiting="")
                self.info["mode"] = None

    def close(self):
        with self.lock:
            self.closing = True
            self.stop.set()
        if self.thread:
            self.thread.join()
        self.log.removeHandler(self.logs)
