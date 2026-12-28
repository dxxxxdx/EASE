"""连接画面识别、状态指示、记录和通知。仅在采集线程处理画面。"""

import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from threading import Thread
from typing import Callable

from ease import hooks
from ease.capture import Frame
from ease.core.filtered import FilterLog, get_filter_logger
from ease.vision import MIN_CONFIDENCE
from ease.vision.recognizer import Reading, Recognizer
from .events import DisconnectEvent, EggEvent
from .store import EggStore


@dataclass(frozen=True, slots=True)
class Update:
    state: str
    message: str
    new_events: tuple[EggEvent, ...] = ()


def frame_time(path: Path | Frame) -> datetime:
    if isinstance(path, Frame):
        return path.time
    try:
        return datetime.strptime(path.stem, "%Y%m%d_%H%M%S_%f").astimezone()
    except ValueError:
        return datetime.fromtimestamp(path.stat().st_mtime).astimezone()


class GameMonitor:
    def __init__(self, device: str, store: EggStore, log: logging.Logger, *,
                 notify: Callable[[Update], None] | None = None,
                 live: bool = True, recognizer=None, filter_logger=None):
        self.device = device
        self.store = store
        self.log = log
        self.notify = notify
        self.live = live
        self._home_logged = False
        self.recognizer = recognizer or Recognizer()
        self.filters = None
        if live or filter_logger is not None:
            self.filters = FilterLog(device, filter_logger or get_filter_logger(), store.MERGE_SECONDS)
        self.misses = 0
        self.lost = False

    def _dispatch(self, callback, event):
        if not self.live:
            return

        def invoke():
            try:
                callback(event)
            except Exception:
                self.log.exception("报警回调执行失败")

        Thread(target=invoke, name="ease-alert", daemon=False).start()

    def _publish(self, update: Update):
        if self.notify:
            self.notify(update)
        return update

    def _lost(self, event: DisconnectEvent):
        if not self.lost:
            self.lost = True
            self._dispatch(hooks.on_disconnect, event)
        message = event.detail if event.reason == "home_missing" else "截图连续失败 · 自动重试中"
        return self._publish(Update("lost", message))

    def capture_failed(self, detail: str):
        """持续失败时通知一次，采集任务继续等待设备。"""
        return self._lost(DisconnectEvent(datetime.now().astimezone(), self.device,
                                          "capture_failed", detail, None))

    def process(self, path: Path | Frame):
        try:
            reading = self.recognizer.read(path)
            return self.observe(path, reading)
        except Exception:
            self.log.exception("识别或写入记录失败，继续采集")
            return self._publish(Update("unknown", "识别异常，请检查日志"))

    def observe(self, path: Path | Frame, reading: Reading):
        when = frame_time(path)
        screenshot = path.path if isinstance(path, Frame) else path
        if self.filters:
            if not reading.online:
                self.filters.write(when, "回家模板未通过", "回家", reading.size,
                                   reading.home_score, reading.home_box, level=logging.WARNING)
            if reading.ocr_error:
                self.filters.write(when, "OCR 异常", reading.ocr_error, reading.size, level=logging.ERROR)
            for row in reading.rejected:
                level = logging.WARNING if row.confidence < MIN_CONFIDENCE else logging.INFO
                self.filters.write(when, row.reason, row.text, reading.size, row.confidence,
                                   row.box, level=level)
        if not reading.online:
            self.misses += 1
            if self.misses < 3:
                return self._publish(Update("pending", f"未见回家 {self.misses}/3"))
            return self._lost(DisconnectEvent(
                when, self.device, "home_missing", "连续 3 帧未见回家，疑似掉线", screenshot
            ))

        if self.lost:
            self.log.info("已重新识别到回家按钮")
        if self.misses or not self._home_logged:
            self.log.info("回家模板 %.1f%% · %s · %d×%d", reading.home_score * 100,
                          reading.home_box, *reading.size)
            self._home_logged = True
        self.lost = False
        self.misses = 0
        if reading.ocr_error:
            self.log.error("聊天栏 OCR 失败，%s", reading.ocr_error)
            return self._publish(Update("pending", "回家可见 · OCR 异常"))

        events = [
            EggEvent(when, msg.egg, msg.region, msg.text, msg.confidence,
                     self.device, screenshot, msg.box, reading.size, msg.is_notice)
            for msg in reading.announcements
        ]
        inserted = self.store.record_frame(events)
        added = []
        for event, is_new in zip(events, inserted, strict=True):
            if is_new:
                added.append(event)
                kind = "区域公告" if event.is_notice else "刷新"
                self.log.info("%s · %s · %s · %s · %s · %d×%d · %.1f%%",
                              when.strftime("%F %T"), kind, event.region, event.egg,
                              event.box, *event.size, event.confidence * 100,
                              extra={"observed_time": when.strftime("%T"),
                                     "panel_text": f"{event.region} · {event.egg}"})
                if not event.is_notice and event.egg == "神圣蛋":
                    self._dispatch(hooks.on_sacred_egg, event)
            elif self.filters:
                self.filters.write(when, "五分钟内重复", event.text, reading.size, event.confidence,
                                   event.box, key=(event.region, event.egg, event.is_notice))
        return self._publish(Update("online", f"回家可见 · 匹配 {reading.home_score:.0%}", tuple(added)))
