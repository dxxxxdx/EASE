"""Tk 管理台共用的控件及样式。"""

import tkinter as tk

NAVY = "#112139"
INK = "#162940"
MUTED = "#61768c"
ACCENT = "#00776c"
SOFT = "#e5f4f1"
BORDER = "#d9e2ea"
WHITE = "#ffffff"
CANVAS = "#eef3f7"
FONT = "Noto Sans CJK SC"


def font(size=14, bold=False):
    return (FONT, -size, "bold" if bold else "normal")


def card(parent):
    return tk.Frame(parent, bg=WHITE, highlightthickness=1, highlightbackground=BORDER)


def label(parent, text, *, size=14, bold=False, color=INK, **kw):
    return tk.Label(parent, text=text, font=font(size, bold), fg=color,
                    bg=parent["bg"], bd=0, padx=0, pady=0, **kw)


def button(parent, text, command, *, primary=False):
    bg, fg = (ACCENT, WHITE) if primary else (SOFT, ACCENT)
    return tk.Button(parent, text=text, command=command, font=font(14, True),
                     bg=bg, fg=fg, activebackground="#075d58" if primary else "#cde8e2",
                     activeforeground=fg, disabledforeground="#95a8af",
                     borderwidth=0, highlightthickness=0, relief="flat",
                     cursor="hand2", padx=12, pady=7)
