"""单设备管理台。后台线程处理 ADB，主线程只更新 Tk。"""

import logging
import queue
import tkinter as tk
from logging.handlers import QueueHandler
from threading import Event, Thread
from tkinter import ttk

from ease.capture import (
    DEFAULT_INTERVAL, DEFAULT_KEEP, CaptureSession, Frame, FrameBuffer, ScreenshotHistory, ScreenshotService,
)
from ease.core.logger import get_logger
from ease.core.filtered import get_filter_logger
from ease.device import ADBClient, ADBError, BatteryReader
from ease.game.monitor import GameMonitor
from ease.game.store import EggStore
from .battery import BatteryPanel
from .records import RecordsPanel
from .preview import Preview
from .widgets import ACCENT, BORDER, CANVAS, INK, MUTED, NAVY, WHITE, button, card, font, label


class Dashboard:
    def __init__(self, root, client, history, log, store=None, filter_logger=None):
        self.root = root
        self.client = client
        self.history = history
        self.log = log
        self.filter_logger = filter_logger or get_filter_logger()
        self.events = queue.SimpleQueue()
        self.handler = QueueHandler(self.events)
        self.log.addHandler(self.handler)
        self.stop = Event()
        self.busy = False
        self.closing = False
        self.device = None
        self.serials = []

        root.title("EASE  ·  挂机管理台")
        root.configure(bg=CANVAS)
        root.geometry("1240x844")
        root.minsize(960, 760)
        root.protocol("WM_DELETE_WINDOW", self.close)
        style = ttk.Style(root)
        style.theme_use("clam")
        for widget in ("TEntry", "TCombobox"):
            style.configure(widget, bordercolor=BORDER, lightcolor=WHITE, darkcolor=WHITE,
                            padding=5, foreground=INK, arrowcolor=MUTED)
            style.map(widget, fieldbackground=[("disabled", CANVAS), ("readonly", WHITE)],
                      foreground=[("disabled", MUTED)], bordercolor=[("focus", ACCENT)])
        self._header()
        self.store = store or EggStore()
        self.records = RecordsPanel(root, self.store)
        body = tk.Frame(root, bg=CANVAS)
        body.pack(fill="both", expand=True, padx=22, pady=14)
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, minsize=334)
        body.rowconfigure(0, weight=1)
        body.rowconfigure(1, minsize=190)
        self.frames = FrameBuffer()
        self.preview = Preview(body, self.frames)
        self._controls(body)
        self._log_view(body)
        self._enable_controls()
        root.after(80, self._refresh)
        root.after(60, self._drain)
        self.log.info("管理台就绪，等待连接手机")

    def _header(self):
        header = tk.Frame(self.root, bg=NAVY)
        header.pack(fill="x")
        mark = tk.Canvas(header, width=36, height=40, bg=NAVY, highlightthickness=0)
        mark.pack(side="left", padx=(23, 10), pady=13)
        mark.create_polygon(18, 0, 34, 18, 34, 34, 18, 41, 2, 34, 2, 18,
                            smooth=True, fill="#56dfc3")
        for y, width in [(14, 13), (20, 9), (26, 13)]:
            mark.create_line(11, y, 11 + width, y, fill=NAVY, width=3)
        label(header, "EASE", size=23, bold=True, color=WHITE).pack(side="left")
        label(header, "挂机管理台", size=16, color="#c9d7e9").pack(side="left", padx=18)
        self.status = label(header, "●  未连接", color="#bdccdf", bold=True)
        self.status.pack(side="right", padx=24)
        self.battery = BatteryPanel(header)

    def _controls(self, body):
        panel = card(body)
        panel.grid(row=0, column=1, sticky="nsew", padx=(16, 0), pady=(0, 16))
        box = tk.Frame(panel, bg=WHITE, width=292)
        box.pack(padx=20, pady=14, fill="both", expand=True)
        label(box, "设备与采集", size=17, bold=True).pack(anchor="w")
        label(box, "ADB 设备", color=MUTED, size=13).pack(anchor="w", pady=(13, 5))
        line = tk.Frame(box, bg=WHITE)
        line.pack(fill="x")
        self.scan = button(line, "刷新", lambda: self.start("scan"))
        self.scan.pack(side="right", padx=(8, 0))
        self.selector = ttk.Combobox(line, state="readonly", width=14, font=font(14))
        self.selector.pack(fill="both", expand=True)
        self.selector.set("自动选择单台设备")
        self.selector.bind("<<ComboboxSelected>>", lambda _: self._unbind())
        self.connect = button(box, "连接设备", lambda: self.start("connect"))
        self.connect.pack(fill="x", pady=(10, 16))
        tk.Frame(box, height=1, bg=BORDER).pack(fill="x")
        form = tk.Frame(box, bg=WHITE)
        form.pack(fill="x", pady=(13, 10))
        self.fields = []
        for i, (title, value) in enumerate([("间隔（秒）", DEFAULT_INTERVAL), ("内存保留（张）", DEFAULT_KEEP)]):
            form.columnconfigure(i, weight=1, uniform="field")
            pad = (0, 6) if i == 0 else (6, 0)
            label(form, title, color=MUTED, size=13).grid(row=0, column=i, sticky="w", padx=pad)
            entry = ttk.Entry(form, font=font(16), width=8)
            entry.insert(0, str(value))
            entry.grid(row=1, column=i, sticky="ew", padx=pad, pady=(4, 0), ipady=1)
            self.fields.append(entry)
        self.start_button = button(box, "开始采集", self.toggle, primary=True)
        self.start_button.pack(fill="x", pady=5, ipady=4)
        self.once = button(box, "单次截图并保存", lambda: self.start("once"))
        self.once.pack(fill="x", pady=5)
        self.hint = label(box, "仅在手动操作设备时启动 ADB", color=MUTED,
                          size=13, wraplength=285, justify="left")
        self.hint.pack(anchor="w", pady=(7, 0))

    def _log_view(self, body):
        panel = card(body)
        panel.grid(row=1, column=1, sticky="nsew", padx=(16, 0))
        label(panel, "运行日志", bold=True, size=17).pack(anchor="w", padx=17, pady=(14, 6))
        area = tk.Frame(panel, bg=WHITE)
        area.pack(fill="both", expand=True, padx=(17, 9), pady=(0, 12))
        scroll = ttk.Scrollbar(area, orient="vertical")
        scroll.pack(side="right", fill="y")
        self.text = tk.Text(area, state="disabled", font=font(13), bg=WHITE, fg=INK,
                            height=1, width=1, bd=0, highlightthickness=0, wrap="char",
                            spacing3=5, yscrollcommand=scroll.set)
        self.text.pack(fill="both", expand=True)
        scroll.config(command=self.text.yview)
        self.text.tag_configure("time", foreground=MUTED)
        self.text.tag_configure("error", foreground="#b53a31")
        self.formatter = logging.Formatter()

    def _show_log(self, record):
        self.text.config(state="normal")
        stamp = getattr(record, "observed_time", None) or self.formatter.formatTime(record, "%H:%M:%S")
        self.text.insert("end", stamp + "  ", "time")
        tag = "error" if record.levelno >= logging.WARNING else "normal"
        message = getattr(record, "panel_text", None) or record.getMessage()
        if message.startswith("已保存 "):
            # 文件名已包含在磁盘日志中，面板留出空间显示更多记录。
            message = "截图已保存" + (" · " + message.split(" · ")[-1] if " · " in message else "")
        self.text.insert("end", message + "\n", tag)
        self.text.delete("1.0", "end-201l")
        self.text.see("end")
        self.text.config(state="disabled")

    def _unbind(self):
        self.battery.show(None)
        self.device = None
        self.records.status("游戏状态待检测")
        self.hint.config(text="请连接选中的设备")
        self._enable_controls()

    def _enable_controls(self, mode=None):
        self.busy = mode is not None
        state = "disabled" if self.busy else "normal"
        for widget in [self.scan, self.connect, self.once, *self.fields]:
            widget.config(state=state)
        self.selector.config(state="disabled" if self.busy else "readonly")
        running = mode == "capture"
        self.start_button.config(text="停止采集" if running else "开始采集",
                                 state="normal" if running else state,
                                 bg="#b44138" if running else ACCENT)
        if mode:
            status = {"capture": "采集中", "scan": "正在刷新", "connect": "正在连接",
                      "once": "正在截图", "stopping": "正在停止"}[mode]
        else:
            status = "已连接" if self.device else "未连接"
        self.status.config(text="●  " + status, fg="#75ead1" if self.device or mode else "#bdccdf")
        self.connect.config(text="重新检查连接" if self.device else "连接设备")

    def toggle(self):
        if self.busy:
            self.stop.set()
            self._enable_controls("stopping")
        else:
            self.start("capture")

    def start(self, mode):
        if self.busy or self.closing:
            return
        interval, keep = DEFAULT_INTERVAL, DEFAULT_KEEP
        if mode in ("capture", "once"):
            try:
                interval = float(self.fields[0].get())
                keep = int(self.fields[1].get())
                if not 0.1 <= interval <= 86400 or keep < 1:
                    raise ValueError
            except ValueError:
                self.log.error("请填写 0.1–86400 秒的间隔和正整数保留张数")
                return
            self.preview.follow_latest = True
        index = self.selector.current()
        serial = self.serials[index] if index >= 0 else None
        self.stop.clear()
        self.battery.show(None)
        self.records.status("正在检测游戏" if mode in ("capture", "once") else "游戏状态待检测")
        self._enable_controls(mode)
        Thread(target=self._work, args=(mode, serial, interval, keep), daemon=True).start()

    def _work(self, mode, serial, interval, keep):
        monitor = None
        try:
            if mode == "scan":
                self.events.put(("devices", self.client.devices()))
                return
            device = self.client.connect(serial)
            self.events.put(("device", device))
            self.log.info("已连接 %s", device.serial)
            battery = BatteryReader(device)

            def update_battery():
                if not self.stop.is_set():
                    reading = battery.poll()
                    if reading is not None:
                        self.events.put(("battery", reading))

            if mode == "connect":
                update_battery()
                return
            if self.stop.is_set():
                return
            camera = ScreenshotService(device, self.history.directory, keep)
            monitor = GameMonitor(device.serial, self.store, self.log,
                                  filter_logger=self.filter_logger,
                                  notify=lambda update: self.events.put(("game", update)))

            def on_frame(frame):
                # 只通知 Tk 拉取最新缓存。慢速界面不在事件队列中积攒图片。
                self.events.put(("frame", None))
                update_battery()
                monitor.process(frame)

            if mode == "once":
                path = camera.save()
                self.log.info("已保存 %s", path.name)
                frame = Frame.load(path)
                self.frames.push(frame, keep)
                on_frame(frame)
            else:
                session = CaptureSession(camera, self.log, interval, self.frames)
                self.log.info("每 %g 秒采集，内存保留 %d 张", interval, keep)
                session.run(self.stop, on_frame)
                self.log.info("采集已停止")
        except ADBError as exc:
            self.events.put(("device", None))
            if monitor and mode == "capture":
                monitor.capture_failed(str(exc))
            else:
                self.events.put(("unknown", "设备不可用"))
            self.log.error("%s", exc)
        except Exception:
            self.events.put(("unknown", "采集异常，请检查日志"))
            self.log.exception("采集操作失败")
        finally:
            self.events.put(("done", mode))

    def _refresh(self):
        try:
            self.preview.refresh()
        except OSError as exc:
            self.log.error("读取截图目录失败，%s", exc)

    def _drain(self):
        refresh = False
        while not self.events.empty():
            event = self.events.get_nowait()
            if isinstance(event, logging.LogRecord):
                self._show_log(event)
                continue
            key, value = event
            if key == "devices":
                self.device = None
                self.hint.config(text="请选择设备" if value else "未发现设备，请检查 USB 连接")
                self.serials = [serial for serial, _ in value]
                self.selector["values"] = [f"{s}  ·  {state}" for s, state in value]
                self.selector.set("自动选择单台设备")
                if len(value) == 1:
                    self.selector.current(0)
                self.log.info("发现 %d 台设备", len(value))
            elif key == "device":
                self.device = value
                if value:
                    if value.serial not in self.serials:
                        self.serials = [value.serial]
                        self.selector["values"] = [value.serial]
                    self.selector.current(self.serials.index(value.serial))
                    self.hint.config(text=f"当前设备  {value.serial} · 定时采集仅存内存")
                else:
                    self.battery.show(None)
                    self.hint.config(text="连接异常，请检查下方日志")
            elif key == "battery":
                self.battery.show(value)
            elif key == "frame":
                refresh = True
            elif key == "game":
                self.records.status(value.message, value.state)
                if value.new_events:
                    self.records.refresh()
            elif key == "unknown":
                self.records.status(value)
            elif key == "done":
                if value == "capture" and self.stop.is_set():
                    self.records.status("监测已停止")
                self._enable_controls()
        if self.closing and not self.busy:
            self.log.removeHandler(self.handler)
            self.root.destroy()
            return
        if refresh:
            self._refresh()
        self.root.after(60, self._drain)

    def close(self):
        self.closing = True
        self.stop.set()
        self._enable_controls("stopping" if self.busy else None)


def launch() -> int:
    root = tk.Tk()
    Dashboard(root, ADBClient(), ScreenshotHistory(), get_logger())
    root.mainloop()
    return 0
