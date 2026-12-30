"""Tk 管理台通过本机接口查看和控制独立的采集服务。"""

import logging
import os
import queue
import tkinter as tk
from datetime import datetime
from logging.handlers import QueueHandler
from threading import Thread
from tkinter import ttk

from ease.capture import DEFAULT_INTERVAL, DEFAULT_KEEP
from ease.capture.snapshot import save_snapshot
from ease.core.paths import SCREENSHOT_DIR
from ease.device import BatteryReading
from ease.game.store import EggReader
from .connection import Connection
from .battery import BatteryPanel
from .records import RecordsPanel
from .preview import Preview
from .widgets import ACCENT, BORDER, CANVAS, INK, MUTED, NAVY, WHITE, button, card, font, label


class Dashboard:
    def __init__(self, root, store=None):
        self.root = root
        self.events = queue.SimpleQueue()
        self.connection = Connection(self.events)
        self.log = logging.Logger("ease.dashboard")
        self.log.addHandler(QueueHandler(self.events))
        self.closing = self.saving = self.connected = False
        self.mode = None
        self.pending = False
        self.settings = self.version = self.scan_id = None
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
        self.store = store or EggReader()
        self.records = RecordsPanel(root, self.store)
        body = tk.Frame(root, bg=CANVAS)
        body.pack(fill="both", expand=True, padx=22, pady=14)
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, minsize=334)
        body.rowconfigure(0, weight=1)
        body.rowconfigure(1, minsize=190)
        self.preview = Preview(body, self._snapshot)
        self._controls(body)
        self._log_view(body)
        self._offline()
        self.preview.refresh()
        root.after(60, self._drain)
        self.connection.start()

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
        self.selector["values"] = ["自动 · 首台可用"]
        self.selector.current(0)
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
        self.hint = label(box, "自动等待已授权的 ADB 设备", color=MUTED,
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
        self.hint.config(text="点击开始采集，后台将使用所选设备")

    def _controls_state(self, mode):
        self.mode = mode
        idle = self.connected and mode is None
        for widget in [self.scan, self.connect, self.once, *self.fields]:
            widget.config(state="normal" if idle else "disabled")
        self.selector.config(state="readonly" if idle else "disabled")
        running = mode == "capture"
        self.start_button.config(text="停止采集" if running else "开始采集",
                                 state="normal" if running or idle else "disabled",
                                 bg="#b44138" if running else ACCENT)

    def _offline(self):
        self.connected = False
        self._controls_state(None)
        self.status.config(text="●  后台未连接", fg="#ffd88a")
        self.records.status("等待采集服务", "unknown")
        self.battery.show(None)
        self.hint.config(text="正在连接后台。若服务已停止，请运行 ./start.sh collector")

    def _submit(self, command, **options):
        self.pending = True
        self._controls_state("pending")
        self.connection.submit(command, **options)

    def toggle(self):
        if self.mode == "capture":
            self._submit("pause")
        else:
            self.start("capture")

    def start(self, mode):
        if not self.connected or self.mode is not None or self.closing:
            return
        try:
            interval = float(self.fields[0].get())
            keep = int(self.fields[1].get())
            if not 0.1 <= interval <= 86400 or keep < 1:
                raise ValueError
        except ValueError:
            self.log.error("请填写 0.1–86400 秒的间隔和正整数保留张数")
            return
        index = self.selector.current()
        serial = self.serials[index - 1] if index > 0 else None
        self.preview.follow_latest = True
        self._submit(mode, serial=serial, interval=interval, keep=keep)

    def _snapshot(self):
        if self.saving or self.closing:
            return
        # 先在按钮回调中取得不可变帧的引用，磁盘变慢也不会改变这组截图。
        frames = self.preview.frames[:5]
        if not frames:
            self.log.info("还没有可保存的截图")
            return
        self.saving = True
        self.preview.snapshot.config(state="disabled", text="保存中…")

        def write():
            try:
                directory = save_snapshot(frames, SCREENSHOT_DIR)
                self.log.info("快照已保存 %d 张 · %s", len(frames), directory)
            except OSError as exc:
                self.log.error("快照保存失败，%s", exc)
            finally:
                self.events.put(("snapshot_done", None))

        Thread(target=write, name="ease-snapshot", daemon=False).start()

    def _sync_settings(self, data):
        scan_id = data["pid"], data["scan_id"]
        settings = data["pid"], data["interval"], data["keep"], data["serial"]
        if self.settings != settings:
            for field, value in zip(self.fields, settings[1:3]):
                field.config(state="normal")
                field.delete(0, "end")
                field.insert(0, str(value))
        if self.scan_id != scan_id or self.settings != settings:
            values = ["自动 · 首台可用"]
            self.serials = []
            for serial, state in data["devices"]:
                self.serials.append(serial)
                values.append(f"{serial}  ·  {state}")
            serial = data["serial"]
            if serial and serial not in self.serials:
                self.serials.append(serial)
                values.append(serial)
            self.selector["values"] = values
            self.selector.current(self.serials.index(serial) + 1 if serial else 0)
            self.scan_id, self.settings = scan_id, settings

    def _apply(self, data, frames):
        self.connected = True
        self._sync_settings(data)
        mode = data["mode"]
        self._controls_state("pending" if self.pending else mode)
        device = data["device"]
        waiting = data["waiting"]
        state = {"scan": "正在刷新", "connect": "正在连接", "once": "正在截图",
                 "stopping": "正在停止", None: "采集已暂停"}.get(mode, "采集中")
        if mode == "capture" and (waiting or not device):
            state = "等待设备"
        self.status.config(text=f"●  {state}", fg="#ffd88a" if waiting else "#75ead1")
        if waiting:
            hint = f"{waiting[:68]} · 后台自动重试中"
        elif mode == "capture":
            hint = f"{device or '连接中'} · 关闭窗口后后台继续采集"
        else:
            hint = "当前设备 " + device if device else "可选择设备并开始采集"
        self.hint.config(text=hint)
        battery = data["battery"]
        if battery:
            battery["time"] = datetime.fromisoformat(battery["time"])
        self.battery.show(BatteryReading(**battery) if battery else None)
        self.records.status(*data["game"])
        version = data["pid"], data["records"]
        if version != self.version:
            self.records.refresh()
            self.version = version
        if frames != self.preview.frames:
            self.preview.refresh(frames)
        if not self.saving:
            self.preview.snapshot.config(state="normal" if frames else "disabled")
        for _, created, level, text in data["logs"]:
            record = logging.LogRecord("ease", level, "", 0, text, (), None)
            record.created = created
            self._show_log(record)

    def _drain(self):
        while not self.events.empty():
            event = self.events.get_nowait()
            if isinstance(event, logging.LogRecord):
                self._show_log(event)
                continue
            key, value = event
            if key == "present" and not self.closing:
                self.root.deiconify()
                self.root.lift()
            elif key == "shutdown":
                self.close()
            elif key in ("state", "ack"):
                if key == "ack":
                    self.pending = False
                self._apply(*value)
            elif key == "offline":
                self.pending = False
                self._offline()
            elif key == "error":
                self.pending = False
                self.log.error("%s", value)
            elif key == "snapshot_done":
                self.saving = False
                self.preview.snapshot.config(state="normal", text="保存最近 5 帧")
        if self.closing and not self.saving:
            self.root.destroy()
            return
        self.root.after(60, self._drain)

    def close(self):
        self.closing = True
        self.connection.close()


def launch() -> int:
    root = tk.Tk()
    dashboard = Dashboard(root)
    if os.environ.get("EASE_SYSTEMD") == "1" and os.environ.get("NOTIFY_SOCKET"):
        from .service import attach
        attach(root, dashboard.events)
    root.mainloop()
    return 0
