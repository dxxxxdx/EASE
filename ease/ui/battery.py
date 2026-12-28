"""管理台顶部的电量和电池功率。"""

import tkinter as tk

from ease.device import BatteryReading
from .widgets import NAVY, WHITE, label


class BatteryPanel:
    def __init__(self, parent):
        box = tk.Frame(parent, bg=NAVY)
        box.pack(side="right", padx=(8, 6))
        self.icon = tk.Canvas(box, bg=NAVY, width=32, height=20, highlightthickness=0)
        self.icon.pack(side="left", padx=(0, 8))
        self.level = label(box, "", color=WHITE, bold=True)
        self.level.pack(side="left")
        self.state = label(box, "", size=13, color="#c9d7e9")
        self.state.pack(side="left", padx=(8, 0))
        tk.Frame(box, bg="#456078", width=1, height=18).pack(side="left", padx=16)
        self.power = label(box, "", color=WHITE, bold=True)
        self.power.pack(side="left")
        self.updated = label(box, "", size=12, color="#b6c6db")
        self.updated.pack(side="left", padx=(12, 0))
        self.show(None)

    def show(self, reading: BatteryReading | None):
        percent = reading.percent if reading else None
        watts = reading.watts if reading else None
        self.icon.delete("all")
        color = "#96abc2" if percent is None else "#ffbf65" if percent <= 20 else "#62e1bf"
        self.icon.create_rectangle(1, 3, 27, 17, outline=color, width=2)
        self.icon.create_rectangle(29, 7, 31, 13, outline="", fill=color)
        if percent:
            self.icon.create_rectangle(4, 6, 4 + max(1, round(percent / 5)), 14, outline="", fill=color)
        self.level.config(text=f"电量 {percent}%" if percent is not None else "电量 —")
        self.power.config(text=f"电池功率 {watts:.2f} W" if watts is not None else "电池功率 —")
        self.state.config(text=reading.status if reading else "")
        self.updated.config(text=reading.time.strftime("%H:%M:%S") if reading else "")
