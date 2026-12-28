"""管理台顶部的游戏状态和累计播报统计。"""

import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from ease.game.csv_export import KINDS, export_csv

from .widgets import ACCENT, BORDER, INK, MUTED, WHITE, button, card, label


class RecordsPanel:
    COLORS = {"online": ACCENT, "pending": "#995700", "lost": "#b43229", "unknown": MUTED}

    def __init__(self, parent, store):
        self.store = store
        self.popup = None
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ease-csv")
        self._export = None
        self.bar = card(parent)
        self.bar.pack(fill="x", padx=22, pady=(14, 0))
        self.indicator = label(self.bar, "●  游戏状态待检测", bold=True, color=MUTED,
                               width=27, anchor="w")
        self.indicator.pack(side="left", padx=(18, 0), pady=13)
        button(self.bar, "播报记录", self.open).pack(side="right", padx=12, pady=7)
        self.counters = {}
        for name, color in [("神圣蛋", "#a86900"), ("永恒蛋", "#af3294"),
                            ("绝密蛋", "#00768c"), ("其他", INK)]:
            tk.Frame(self.bar, bg=BORDER, width=1).pack(side="left", fill="y", pady=14)
            field = label(self.bar, "", color=color, bold=True)
            field.pack(side="left", expand=True)
            self.counters[name] = field
        self.refresh()

    def status(self, message, state="unknown"):
        self.indicator.config(text="●  " + message, fg=self.COLORS[state])

    def refresh(self):
        counts = self.store.totals()
        for egg, field in self.counters.items():
            value = counts.pop(egg, 0) if egg != "其他" else sum(counts.values())
            field.config(text=f"{egg}   {value}")
        if self.popup and self.popup.winfo_exists():
            self.rows.delete(*self.rows.get_children())
            for values in self.store.recent(notices=self.kind.current() == 1):
                self.rows.insert("", "end", values=values)

    def _choose_export(self):
        btn = self.export_button
        self.export_menu.tk_popup(btn.winfo_rootx(), btn.winfo_rooty() + btn.winfo_height())

    def _save_csv(self, kind):
        name = KINDS[kind]
        filename = filedialog.asksaveasfilename(
            parent=self.popup, title=f"导出{name} · 全部时间", initialdir=str(Path.home()),
            initialfile=f"EASE-{name}-{datetime.now():%Y%m%d-%H%M%S}.csv",
            defaultextension=".csv", filetypes=[("CSV 文件", "*.csv")], confirmoverwrite=True)
        if not filename:
            return
        path = Path(filename)
        self.export_button.config(state="disabled", text="正在导出…")
        self._export = self._executor.submit(export_csv, self.store.path, path,
                                             kind=kind, overwrite=True)
        self.bar.after(100, self._finish_export, path)

    def _finish_export(self, path):
        if not self._export.done():
            self.bar.after(100, self._finish_export, path)
            return
        job, self._export = self._export, None
        parent = self.bar.winfo_toplevel()
        if self.popup.winfo_exists():
            self.export_button.config(state="normal", text="导出 CSV ▾")
            parent = self.popup
        try:
            count = job.result()
        except Exception as exc:
            messagebox.showerror("CSV 导出失败", str(exc), parent=parent)
        else:
            messagebox.showinfo("CSV 导出完成", f"已导出 {count} 条记录。\n{path}", parent=parent)

    def open(self):
        if self.popup and self.popup.winfo_exists():
            self.popup.lift()
            return
        self.popup = top = tk.Toplevel(self.bar)
        top.title("EASE · 播报记录")
        top.configure(bg=WHITE)
        top.geometry("1220x480")
        top.minsize(680, 300)
        bar = tk.Frame(top, bg=WHITE)
        bar.pack(fill="x", padx=16, pady=14)
        self.kind = ttk.Combobox(bar, state="readonly", width=19,
                                 values=("刷蛋记录", "区域公告（不计数）"))
        self.kind.current(0)
        self.kind.pack(side="left")
        self.kind.bind("<<ComboboxSelected>>", lambda _: self.refresh())
        self.export_button = button(bar, "导出 CSV ▾", self._choose_export, primary=True)
        self.export_button.pack(side="right")
        self.export_menu = tk.Menu(top, tearoff=False)
        for kind, name in KINDS.items():
            self.export_menu.add_command(label=name, command=lambda k=kind: self._save_csv(k))
        if self._export is not None:
            self.export_button.config(state="disabled", text="正在导出…")
        label(bar, "列表显示最近 300 条，CSV 导出完整历史",
              color=MUTED, size=13).pack(side="left", padx=14)
        area = tk.Frame(top, bg=WHITE)
        area.pack(fill="both", expand=True, padx=16, pady=(0, 16))
        columns = ["首次采集时间", "蛋种", "区域", "置信度", "原图坐标 (px)", "分辨率", "识别原文", "设备"]
        self.rows = ttk.Treeview(area, columns=columns, show="headings")
        for name, width in zip(columns, (164, 72, 108, 72, 177, 105, 325, 94)):
            self.rows.heading(name, text=name)
            self.rows.column(name, width=width, minwidth=width, anchor="w")
        scroll = ttk.Scrollbar(area, command=self.rows.yview)
        hscroll = ttk.Scrollbar(area, orient="horizontal", command=self.rows.xview)
        self.rows.config(yscrollcommand=scroll.set, xscrollcommand=hscroll.set)
        hscroll.pack(side="bottom", fill="x")
        scroll.pack(side="right", fill="y")
        self.rows.pack(fill="both", expand=True)
        self.refresh()
