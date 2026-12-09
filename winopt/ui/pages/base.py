# -*- coding: utf-8 -*-
"""页面基类：普通页面与「扫描-勾选-执行」清单页。"""
import os
import time
import tkinter as tk
from tkinter import ttk

from ... import util, junk, optimize, sysinfo, tools, rollback
from .. import theme as T
from ..widgets import (Card, Stage, CheckRow, SectionLabel, HintBar, Chip, bar)

# ================================================================ 基类
class Page(tk.Frame):
    title = ""
    subtitle = ""
    cat = "optimize"          # 页面类别：clean / optimize / tool / ""

    def __init__(self, app, parent):
        super().__init__(parent, bg=T.BASE)
        self.app = app
        self.stage = Stage(self, app)
        self.stage.pack(fill="both", expand=True)
        # 整个页面一次性建好再排版，避免每 add 一个控件就重排一遍（n² 开销）
        self.stage.hold()
        try:
            self.build()
        finally:
            self.stage.release()

    def build(self):
        pass

    def on_show(self):
        pass

    # ---------- 通用部件（都加入舞台） ----------
    def header(self):
        wrap = tk.Frame(self, bg=T.BASE)
        head = tk.Frame(wrap, bg=T.BASE)
        head.pack(fill="x")
        if self.cat:
            tk.Label(head, text=T.CAT_CN.get(self.cat, self.cat),
                     bg=T.CAT_COLOR.get(self.cat, T.SUB), fg="#ffffff",
                     font=T.F(9, "bold"), padx=8, pady=2).pack(
                side="left", padx=(0, 10))
        tk.Label(head, text=self.title, bg=T.BASE, fg=T.ON_VIDEO,
                 font=T.F(17, "bold"), anchor="w").pack(side="left")
        if self.subtitle:
            tk.Label(wrap, text=self.subtitle, bg=T.BASE, fg=T.ON_VIDEO_SUB,
                     font=T.F(9), anchor="w", justify="left",
                     wraplength=T.S(900)).pack(fill="x", pady=(6, 0))
        self.stage.add(wrap, pady=(0, 12))
        return wrap

    def toolbar(self):
        tb = Chip(self)
        inner = tk.Frame(tb, bg=T.CHIP)
        inner.pack(fill="x", padx=10, pady=8)
        self.stage.add(tb, pady=(0, 10))
        return inner

    def add(self, widget, **kw):
        return self.stage.add(widget, **kw)

    def add_row(self, widgets, **kw):
        return self.stage.add_row(widgets, **kw)


# ================================================================ 通用清单页
class ChecklistPage(Page):
    """扫描 -> 勾选 -> 执行的通用页面。"""

    scan_text = "扫描"
    apply_text = "执行所选"
    empty_text = "点击「%s」开始" % scan_text
    apply_hint = "请先扫描"
    searchable = False          # 子类置 True 即在工具条里出现搜索框
    search_hint = "搜索"
    auto_scan = True            # 切到本页就自动扫描，不用再点「读取/扫描」

    def __init__(self, app, parent):
        self.rows = []
        self.row_widgets = []
        self.scanned = False
        self._search_job = None
        super().__init__(app, parent)

    # ---------- 子类实现 ----------
    def load(self, ctx):
        raise NotImplementedError

    def apply(self, rows, ctx):
        raise NotImplementedError

    def after_apply(self, results):
        pass

    # ---------- 布局 ----------
    def build(self):
        self.header()
        tb = self.toolbar()
        self.tb = tb

        self.btn_scan = T.make_button(tb, self.scan_text, self.do_scan,
                                      on_video=True)
        self.btn_scan.pack(side="left")
        self.btn_rec = T.make_button(tb, "勾选推荐项", self.select_recommended,
                                     kind="default", on_video=True)
        self.btn_rec.pack(side="left", padx=8)
        self.btn_all = T.make_button(tb, "全选", self.select_all,
                                     kind="default", on_video=True)
        self.btn_all.pack(side="left")
        self.btn_none = T.make_button(tb, "清空", self.select_none,
                                      kind="default", on_video=True)
        self.btn_none.pack(side="left", padx=8)
        self.btn_apply = T.make_button(tb, self.apply_text, self.do_apply,
                                       kind="primary")
        self.btn_apply.pack(side="right")

        self.search_var = None
        if self.searchable:
            self.search_var = tk.StringVar()
            box = tk.Frame(tb, bg="#ffffff", highlightbackground="#2a3550",
                           highlightthickness=1, bd=0)
            box.pack(side="left", padx=(14, 0))
            tk.Label(box, text="🔍", bg="#ffffff", fg=T.FAINT,
                     font=T.F(9)).pack(side="left", padx=(8, 0))
            self.search_entry = tk.Entry(box, textvariable=self.search_var,
                                         width=16, font=T.F(9), bg="#ffffff",
                                         fg=T.TEXT, relief="flat", bd=0,
                                         insertbackground=T.TEXT)
            self.search_entry.pack(side="left", padx=(4, 8), ipady=4)
            self.search_var.trace_add("write",
                                      lambda *a: self._queue_filter())
            self.search_entry.bind("<Escape>",
                                   lambda e: self.search_var.set(""))

        self.hint = HintBar(self, self.apply_hint, "info")
        self.stage.add(self.hint, pady=(0, 10))
        self.update_apply_btn()

    # ---------- 工具 ----------
    def selected_rows(self):
        return [w.data for w in self.row_widgets if w.checked.get()]

    def update_apply_btn(self):
        n = len(self.selected_rows())
        self.btn_apply.configure(text="%s（%d）" % (self.apply_text, n))
        self.btn_apply.configure(state="normal" if n else "disabled")

    def render(self, rows):
        self.rows = rows
        self._render_view()
        self.update_apply_btn()

    # ---------- 搜索过滤 ----------
    def _keyword(self):
        if not self.search_var:
            return ""
        return self.search_var.get().strip().lower()

    def _queue_filter(self):
        """输入时防抖，避免每敲一个字就重建一遍行控件。"""
        if self._search_job:
            try:
                self.after_cancel(self._search_job)
            except Exception:
                pass
        self._search_job = self.after(220, self._render_view)

    def _view_rows(self):
        kw = self._keyword()
        if not kw:
            return self.rows
        out = []
        for r in self.rows:
            hay = " ".join(str(r.get(k, "")) for k in
                           ("title", "desc", "group", "meta", "meta_sub"))
            if kw in hay.lower():
                out.append(r)
        return out

    def _render_view(self):
        self._search_job = None
        self.row_widgets = []
        self.stage.hold()
        try:
            self._render_rows(self._view_rows())
        finally:
            self.stage.release()
        self.update_apply_btn()

    def _render_rows(self, rows):
        self.stage.clear("dyn")
        if not rows:
            msg = "没有匹配「%s」的项" % self.search_var.get().strip() \
                if self._keyword() else "没有可处理的项目"
            self.stage.add(tk.Label(self, text=msg, bg=T.BASE,
                                    fg=T.ON_VIDEO_FAINT, font=T.F(10)),
                           pady=30, tag="dyn")
            return
        cur_group = None
        for r in rows:
            if r.get("group") != cur_group:
                cur_group = r.get("group")
                if cur_group:
                    self.stage.add(SectionLabel(self, cur_group),
                                   pady=(12, 6), tag="dyn")
            w = CheckRow(self, r,
                         on_change=lambda _w: self.update_apply_btn())
            self.stage.add(w, pady=3, tag="dyn")
            self.row_widgets.append(w)

    def select_recommended(self):
        for w in self.row_widgets:
            w.set_checked(bool(w.data.get("default")))
        self.update_apply_btn()

    def select_all(self):
        for w in self.row_widgets:
            w.set_checked(True)
        self.update_apply_btn()

    def select_none(self):
        for w in self.row_widgets:
            w.set_checked(False)
        self.update_apply_btn()

    # ---------- 动作 ----------
    def on_show(self):
        """切到清单页就自动扫一遍，省掉手动点「扫描」这一步。"""
        if self.auto_scan and not self.scanned:
            self.after(100, lambda: self._auto_scan(0))

    def _auto_scan(self, tries):
        if self.scanned or not self.winfo_viewable():
            return
        if getattr(self.app, "busy", None):
            # 启动时概览页正在采集系统信息，等它让出任务队列
            if tries < 40:
                self.after(200, lambda: self._auto_scan(tries + 1))
            return
        self.do_scan()

    def do_scan(self):
        self.app.run_task(self.scan_text, lambda ctx: self.load(ctx),
                          self._on_loaded)

    def _on_loaded(self, rows):
        self.scanned = True
        self.render(rows)
        self.on_scanned(rows)

    def on_scanned(self, rows):
        pass

    def do_apply(self):
        rows = self.selected_rows()
        if not rows:
            return
        if not self.app.require_auth(self.apply_text):
            return
        if not self.confirm_apply(rows):
            return
        self.app.run_task(self.apply_text, lambda ctx: self.apply(rows, ctx),
                          self.on_applied)

    def confirm_apply(self, rows):
        titles = "\n".join("  · %s" % r["title"] for r in rows[:12])
        more = "\n  …等共 %d 项" % len(rows) if len(rows) > 12 else ""
        danger = [r for r in rows if r.get("risk") == "danger"]
        msg = "即将对以下 %d 项执行操作：\n\n%s%s" % (len(rows), titles, more)
        if danger:
            msg += ("\n\n⚠ 其中包含 %d 项高危操作：\n%s\n\n"
                    "这些操作不可逆，请确认你清楚后果。"
                    % (len(danger), "\n".join("  · " + r["title"]
                                              for r in danger)))
        return self.app.confirm(self.apply_text, msg, danger=bool(danger))

    def on_applied(self, results):
        ok = sum(1 for _, o, _ in results if o)
        bad = [r for r in results if not r[1]]
        msg = "完成：成功 %d 项" % ok
        if bad:
            msg += "，失败 %d 项" % len(bad)
        self.hint.set_text(msg, "ok" if not bad else "warn")
        self._report_failures(bad)
        self.after_apply(results)

    # 非管理员会话里最常撞到的失败原因，单独拎出来说清楚，
    # 否则用户只看到"失败"却不知道为什么（真实原因埋在日志里）
    _DENY_HINTS = ("拒绝访问", "access is denied", "access denied",
                   "requires elevation", "需要提升", "0x5", "错误 5",
                   "权限不足", "请求的操作需要提升")

    def _report_failures(self, bad):
        if not bad:
            return
        denied = [r for r in bad
                  if any(h in str(r[2]).lower() for h in self._DENY_HINTS)]
        lines = ["%s —— %s" % (r[0]["title"], r[2]) for r in bad[:5]]
        more = len(bad) - 5
        text = "失败 %d 项：\n%s" % (len(bad), "\n".join("  · " + s
                                                      for s in lines))
        if more > 0:
            text += "\n  …等 %d 项" % (more + 5)
        if denied:
            text += ("\n\n其中 %d 项是权限不足。以管理员身份重新运行本程序"
                     "（右键 → 以管理员身份运行）后再试。" % len(denied))
            self.hint.set_text(text, "danger")
        else:
            self.hint.set_text(text, "warn")
        for r, _ok, why in bad:
            for w in self.row_widgets:
                if w.data is r:
                    w.set_meta("失败", T.DANGER)
                    break
        util.log("失败明细：%s" % "; ".join(
            "%s(%s)" % (r[0]["title"], r[2]) for r in bad), "WARN")
