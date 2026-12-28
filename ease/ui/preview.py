"""最近截图与本地预览。所有 PhotoImage 操作都在 Tk 主线程。"""

import math
import tkinter as tk

from ease.capture import FrameBuffer
from .widgets import ACCENT, BORDER, INK, MUTED, NAVY, WHITE, button, card, label


def fit(image, width, height):
    scale = max(1, math.ceil(max(image.width() / width, image.height() / height)))
    return image.subsample(scale) if scale > 1 else image


class Preview:
    def __init__(self, parent, history: FrameBuffer, save_snapshot):
        self.history = history
        self.selected = None
        self.follow_latest = True
        self.original = None
        self.thumbnails = {}
        self.resize_job = None
        self.frames = []

        panel = card(parent)
        panel.grid(row=0, column=0, sticky="nsew", pady=(0, 16))
        bar = tk.Frame(panel, bg=WHITE)
        bar.pack(fill="x", padx=18, pady=13)
        label(bar, "画面预览", size=17, bold=True).pack(side="left")
        self.info = label(bar, "", color=MUTED, size=13)
        self.info.pack(side="right")
        self.stage = tk.Canvas(panel, bg="#0b1422", bd=0, highlightthickness=0,
                               width=1, height=1)
        self.stage.pack(fill="both", expand=True)
        self.stage.bind("<Configure>", self._resize)

        strip = card(parent)
        strip.grid(row=1, column=0, sticky="nsew")
        header = tk.Frame(strip, bg=WHITE)
        header.pack(fill="x", padx=18, pady=(14, 10))
        label(header, "最近截图", size=17, bold=True).pack(side="left")
        self.snapshot = button(header, "保存最近 5 帧", save_snapshot)
        self.snapshot.pack(side="right", padx=(14, 0))
        self.snapshot.config(state="disabled")
        self.latest = label(header, "回到最新", color=ACCENT, cursor="hand2", bold=True)
        self.latest.pack(side="right")
        self.latest.bind("<Button-1>", lambda _: self._select(0))
        self.row = tk.Frame(strip, bg=WHITE)
        self.row.pack(fill="both", expand=True, padx=13, pady=(0, 14))
        self.tiles = []
        self.row.rowconfigure(0, weight=1)
        for i in range(5):
            self.row.columnconfigure(i, weight=1, uniform="thumb")
            tile = tk.Frame(self.row, bg=WHITE, highlightthickness=2, highlightbackground=BORDER)
            tile.grid(row=0, column=i, sticky="nsew", padx=4)
            tile.pack_propagate(False)
            caption = label(tile, "", color=MUTED, size=13)
            caption.pack(side="bottom", pady=3)
            thumb = tk.Label(tile, bg=NAVY, bd=0, fg="#8497ab")
            thumb.pack(fill="both", expand=True)
            for widget in (thumb, caption):
                widget.bind("<Button-1>", lambda _, index=i: self._select(index))
            self.tiles.append((tile, thumb, caption))

    def _resize(self, event):
        if self.resize_job:
            self.stage.after_cancel(self.resize_job)
        self.resize_job = self.stage.after(70, self._draw)

    def _draw(self):
        self.resize_job = None
        w, h = self.stage.winfo_width(), self.stage.winfo_height()
        self.stage.delete("all")
        if self.original and w > 1 and h > 1:
            self.scaled = fit(self.original, w, h)
            self.stage.create_image(w // 2, h // 2, image=self.scaled)
        else:
            self.stage.create_text(w // 2, h // 2, fill="#adbed2",
                                   text="图片无法读取" if self.frames else "等待首帧 · 请连接手机并允许 USB 调试")

    def _select(self, index):
        if index < len(self.frames):
            self.follow_latest = index == 0
            self.selected = self.frames[index]
            self.refresh()

    def refresh(self):
        frames = self.history.recent()[:5]
        self.frames = frames
        if self.selected not in frames:
            self.follow_latest = True
        if self.follow_latest:
            self.selected = next(iter(frames), None)
        self.thumbnails = {p: v for p, v in self.thumbnails.items() if p in frames}
        self.original = None
        self.info.config(text="暂无截图")
        for i, (tile, thumb, caption) in enumerate(self.tiles):
            frame = frames[i] if i < len(frames) else None
            active = frame and frame == self.selected
            tile.config(highlightbackground=ACCENT if active else BORDER)
            caption.config(text=frame.time.strftime("%T") if frame else "—", fg=ACCENT if active else INK)
            thumb.config(cursor="hand2" if frame else "", text="—", image="")
            if not frame:
                continue
            if active or frame not in self.thumbnails:
                try:
                    raw = tk.PhotoImage(master=self.stage, data=frame.png, format="png")
                except tk.TclError:
                    thumb.config(text="无法读取")
                    continue
                if active:
                    self.original = raw
                    kind = "已保存" if frame.path else "内存"
                    self.info.config(text=f"{kind}    {frame.time:%m-%d  %T}     ·     {raw.width()} × {raw.height()}")
                self.thumbnails[frame] = fit(raw, max(90, thumb.winfo_width()), max(48, thumb.winfo_height()))
            thumb.config(image=self.thumbnails[frame])
        if self.resize_job:
            self.stage.after_cancel(self.resize_job)
        self._draw()
