# -*- coding: utf-8 -*-
"""可复用组件：舞台（视频背景 + 浮动内容）、卡片、勾选行、提示条。"""
import tkinter as tk
from tkinter import ttk

from . import theme as T


class Card(tk.Frame):
    """白底卡片，浮在视频背景之上。"""

    def __init__(self, parent, title=None, **kw):
        super().__init__(parent, bg=T.PANEL, highlightbackground=T.BORDER,
                         highlightthickness=1, bd=0, **kw)
        if title:
            tk.Label(self, text=title, bg=T.PANEL, fg=T.TEXT,
                     font=T.F(11, "bold"), anchor="w").pack(
                fill="x", padx=16, pady=(14, 0))


class Stage(tk.Frame):
    """滚动舞台：底层是循环播放的背景视频，内容以窗口项形式浮在上面。

    只有卡片本身有底色，卡片之间的空隙会透出视频。
    """

    def __init__(self, parent, app=None, padx=26, pady=22, **kw):
        super().__init__(parent, bg=T.BASE, **kw)
        self.app = app
        self.padx = padx
        self.top = pady
        self.items = []                 # 记录字典，见 add / add_row
        self._laying = False
        self._pending = None
        self._holding = 0

        self.canvas = tk.Canvas(self, bg=T.BASE, highlightthickness=0, bd=0)
        self.vsb = ttk.Scrollbar(self, orient="vertical",
                                 command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self._vsb_shown = False

        self._bg_item = self.canvas.create_image(0, 0, anchor="nw")
        if app is not None and getattr(app, "bg", None) is not None:
            # 侧边栏与内容区共享同一帧的切片，接缝处连续，不会割裂
            app.bg.add_target(self.canvas, self._bg_item)

        self.canvas.bind("<Configure>", self._on_configure)
        self.bind("<Enter>", lambda e: self.canvas.bind_all("<MouseWheel>",
                                                            self._wheel))
        self.bind("<Leave>", lambda e: self.canvas.unbind_all("<MouseWheel>"))

    # ------------------------------------------------------------ 批量布局
    def hold(self):
        """批量添加期间暂停排版，避免一条一条地往下堆（视觉上就是"跳"）。"""
        self._holding += 1

    def release(self):
        self._holding = max(0, self._holding - 1)
        if self._holding == 0:
            self._layout()
            self.scroll_top()

    # ------------------------------------------------------------ 布局
    def add(self, widget, pady=0, padx=0, tag="static"):
        """把控件加入舞台。pady 可为 int 或 (上, 下)。"""
        item = self.canvas.create_window(0, 0, window=widget, anchor="nw",
                                         state="hidden")
        self.items.append({"kind": "single", "widget": widget, "item": item,
                           "pady": pady, "padx": padx, "tag": tag})
        if not self._holding:
            self._layout()
        return widget

    def add_row(self, widgets, gap=10, pady=0, padx=0, tag="static"):
        """把若干控件等宽并排成一行（空隙透出视频）。"""
        items = [self.canvas.create_window(0, 0, window=w, anchor="nw",
                                           state="hidden")
                 for w in widgets]
        self.items.append({"kind": "row", "widgets": widgets, "items": items,
                           "gap": gap, "pady": pady, "padx": padx, "tag": tag})
        if not self._holding:
            self._layout()
        return widgets

    def clear(self, tag=None):
        """移除内容。tag 为 None 时清空全部，否则只移除该标签的内容。"""
        keep = []
        for rec in self.items:
            if tag is not None and rec["tag"] != tag:
                keep.append(rec)
                continue
            try:
                if rec["kind"] == "single":
                    self.canvas.delete(rec["item"])
                    rec["widget"].destroy()
                else:
                    for it, w in zip(rec["items"], rec["widgets"]):
                        self.canvas.delete(it)
                        w.destroy()
            except tk.TclError:
                pass
        self.items = keep
        self._layout()

    def _on_configure(self, _=None):
        if self._holding:
            return
        if self._pending:
            self.after_cancel(self._pending)
        self._pending = self.after(40, self._layout)

    def _layout(self):
        if self._laying or self._holding:
            return
        self._laying = True
        try:
            w = self.canvas.winfo_width()
            if w < 80:
                w = 1000

            # 第一遍：只把宽度定下来（高度依赖宽度，所以宽度必须先全部设好）
            plan = []
            for rec in self.items:
                padx = rec["padx"]
                if rec["kind"] == "single":
                    width = max(60, w - 2 * padx)
                    try:
                        self.canvas.itemconfigure(rec["item"], width=width)
                    except tk.TclError:
                        pass
                    plan.append([(rec["widget"], rec["item"], padx)])
                else:
                    ws, items = rec["widgets"], rec["items"]
                    n = len(ws)
                    gap = rec["gap"]
                    each = max(40, (w - 2 * padx - gap * (n - 1)) // n)
                    row = []
                    for i, (wd, it) in enumerate(zip(ws, items)):
                        try:
                            self.canvas.itemconfigure(it, width=each)
                        except tk.TclError:
                            pass
                        row.append((wd, it, padx + i * (each + gap)))
                    plan.append(row)

            # 只刷新一次 idle 队列：所有控件一起算出真实高度。
            # 之前每个控件刷一次，等于把整窗重绘重复了 N 遍，是页面打开慢的主因。
            try:
                self.canvas.update_idletasks()
            except tk.TclError:
                pass

            # 第二遍：按真实高度定位
            y = self.top
            for rec, row in zip(self.items, plan):
                pady = rec["pady"]
                pt, pb = pady if isinstance(pady, tuple) else (pady, pady)
                y += pt
                h = 0
                for wd, it, x in row:
                    try:
                        hh = wd.winfo_reqheight()
                    except tk.TclError:
                        hh = 0
                    try:
                        self.canvas.coords(it, x, y)
                    except tk.TclError:
                        pass
                    if hh > h:
                        h = hh
                y += h + pb
            total = y + 24
            self.canvas.configure(scrollregion=(0, 0, w, total))
            # 排版全部完成后再统一显示，避免看到控件从上往下逐个出现
            for rec in self.items:
                if rec["kind"] == "single":
                    self.canvas.itemconfigure(rec["item"], state="normal")
                else:
                    for it in rec["items"]:
                        self.canvas.itemconfigure(it, state="normal")
            need = total > self.canvas.winfo_height() + 4
            if need and not self._vsb_shown:
                self.vsb.pack(side="right", fill="y")
                self._vsb_shown = True
            elif not need and self._vsb_shown:
                self.vsb.pack_forget()
                self._vsb_shown = False
        finally:
            self._laying = False

    def _wheel(self, e):
        self.canvas.yview_scroll(int(-1 * (e.delta / 120)), "units")

    def scroll_top(self):
        self.canvas.yview_moveto(0)


class CheckRow(tk.Frame):
    """一行可勾选条目：勾选框 + 类别标签 + 标题/描述 + 右侧信息 + 风险标签。"""

    def __init__(self, parent, data, on_change=None, **kw):
        super().__init__(parent, bg=T.PANEL, highlightbackground=T.BORDER,
                         highlightthickness=1, bd=0, **kw)
        self.data = data
        self.on_change = on_change
        self.checked = tk.BooleanVar(value=bool(data.get("default")))
        self.enabled = data.get("selectable", True)
        self.configure(cursor="hand2" if self.enabled else "arrow")
        self._build()
        self._refresh()

    def _build(self):
        left = tk.Frame(self, bg=T.PANEL)
        left.pack(side="left", fill="x", expand=True, padx=(14, 8), pady=10)

        self.box = tk.Label(left, text="☐", bg=T.PANEL, fg=T.FAINT,
                            font=T.F(14), width=2, anchor="w")
        self.box.pack(side="left")

        textbox = tk.Frame(left, bg=T.PANEL)
        textbox.pack(side="left", fill="x", expand=True, padx=(4, 0))

        title_row = tk.Frame(textbox, bg=T.PANEL)
        title_row.pack(fill="x")

        # 类别标签：明确标明这是「清理」还是「优化」
        cat = self.data.get("cat")
        if cat:
            tk.Label(title_row, text=T.CAT_CN.get(cat, cat),
                     bg=T.CAT_COLOR.get(cat, T.SUB), fg="#ffffff",
                     font=T.F(8, "bold"), padx=6, pady=1).pack(
                side="left", padx=(0, 8))

        self.title = tk.Label(title_row, text=self.data.get("title", ""),
                              bg=T.PANEL, fg=T.TEXT, font=T.F(10, "bold"),
                              anchor="w")
        self.title.pack(side="left")
        risk = self.data.get("risk")
        if risk:
            tk.Label(title_row, text=T.RISK_CN.get(risk, risk),
                     bg=T.PANEL, fg=T.RISK_COLOR.get(risk, T.SUB),
                     font=T.F(8, "bold")).pack(side="left", padx=(8, 0))

        desc = self.data.get("desc", "")
        if desc:
            self.desc = tk.Label(textbox, text=desc, bg=T.PANEL, fg=T.SUB,
                                 font=T.F(9), anchor="w", justify="left",
                                 wraplength=T.S(600))
            self.desc.pack(fill="x", pady=(3, 0))

        right = tk.Frame(self, bg=T.PANEL)
        right.pack(side="right", padx=(8, 16))
        self.meta = tk.Label(right, text=self.data.get("meta", ""),
                             bg=T.PANEL, fg=T.TEXT, font=T.F(10, "bold"),
                             anchor="e", width=15)
        self.meta.pack()
        sub = self.data.get("meta_sub", "")
        if sub:
            tk.Label(right, text=sub, bg=T.PANEL, fg=T.FAINT, font=T.F(8),
                     anchor="e").pack()

        if self.enabled:
            for w in (self, left, textbox, title_row, self.title, self.box):
                w.bind("<Button-1>", self._toggle)

    def _toggle(self, _=None):
        if not self.enabled:
            return
        self.checked.set(not self.checked.get())
        self._refresh()
        if self.on_change:
            self.on_change(self)

    def _refresh(self):
        bg = "#f5f8ff" if self.checked.get() else T.PANEL
        self.box.configure(text="☑" if self.checked.get() else "☐",
                           fg=T.ACCENT if self.checked.get() else T.FAINT,
                           bg=bg)
        self.configure(bg=bg)
        self.title.configure(bg=bg)
        if self.data.get("meta_color"):
            self.meta.configure(fg=self.data["meta_color"])

    def set_checked(self, v):
        self.checked.set(bool(v))
        self._refresh()

    def set_meta(self, text, color=None):
        self.meta.configure(text=text)
        if color:
            self.meta.configure(fg=color)
            self.data["meta_color"] = color


class SectionLabel(tk.Label):
    """分组小标题，直接浮在视频上。"""

    def __init__(self, parent, text, **kw):
        super().__init__(parent, text=text, bg=T.BASE, fg=T.ON_VIDEO_FAINT,
                         font=T.F(9, "bold"), anchor="w", **kw)


class HintBar(tk.Frame):
    """提示条。level: info | warn | danger | ok"""

    COLORS = {
        "info": ("#eaf1ff", T.ACCENT),
        "warn": (T.WARN_BG, T.CAUTION),
        "danger": (T.BAD_BG, T.DANGER),
        "ok": (T.OK_BG, T.SAFE),
    }

    def __init__(self, parent, text, level="info", **kw):
        bg, fg = self.COLORS.get(level, self.COLORS["info"])
        super().__init__(parent, bg=bg, **kw)
        self.label = tk.Label(self, text=text, bg=bg, fg=fg, font=T.F(9),
                              anchor="w", justify="left", wraplength=T.S(900))
        self.label.pack(fill="x", padx=12, pady=8)

    def set_text(self, text, level=None):
        if level:
            bg, fg = self.COLORS.get(level, self.COLORS["info"])
            self.configure(bg=bg)
            self.label.configure(bg=bg, fg=fg)
        self.label.configure(text=text)


class Chip(tk.Frame):
    """深色工具条容器，浮在视频上。"""

    def __init__(self, parent, **kw):
        super().__init__(parent, bg=T.CHIP, highlightbackground="#2a3550",
                         highlightthickness=1, bd=0, **kw)


def bar(parent, value, color=T.ACCENT, height=8, bg="#e9edf3"):
    """简易进度条（用 Frame 模拟）。value 0~1。"""
    outer = tk.Frame(parent, bg=bg, height=height)
    outer.pack_propagate(False)
    fill = tk.Frame(outer, bg=color)
    fill.place(relx=0, rely=0, relheight=1, relwidth=max(0.0, min(1.0, value)))
    outer.fill = fill
    outer.set = lambda v, c=None: (
        fill.place_configure(relwidth=max(0.0, min(1.0, v))),
        fill.configure(bg=c or color))
    return outer
