# -*- coding: utf-8 -*-
"""全量浏览对话框：所有系统服务 / 计划任务，可搜索、可改启动方式。

为什么单独做个对话框而不是塞进页面列表：292 个服务、200 个计划任务如果每条都建
一套 tkinter 控件，光排版就要一两秒。Treeview 是原生控件，塞几千行都不卡，配合
搜索框只渲染命中的行，用起来更接近「系统自带工具」的手感。
"""
import tkinter as tk
from tkinter import ttk

from .. import util, optimize
from . import theme as T

MAX_ROWS = 400          # 一次最多铺多少行，避免搜索结果过宽反而不好找


class _Browser(tk.Toplevel):
    """服务 / 任务浏览器的公共骨架。"""

    title_text = "浏览"
    columns = ()
    widths = ()
    hint_text = ""

    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.items = []                 # [{key, values(与列一一对应), data}]
        self.title(self.title_text)
        self.configure(bg=T.PANEL)
        self.transient(parent)

        wrap = tk.Frame(self, bg=T.PANEL)
        wrap.pack(fill="both", expand=True, padx=16, pady=14)

        top = tk.Frame(wrap, bg=T.PANEL)
        top.pack(fill="x")
        tk.Label(top, text="🔍", bg=T.PANEL, fg=T.FAINT,
                 font=T.F(10)).pack(side="left")
        self.var = tk.StringVar()
        self.entry = tk.Entry(top, textvariable=self.var, font=T.F(10),
                              bg="#f4f6fa", fg=T.TEXT, relief="flat", bd=0,
                              highlightthickness=1,
                              highlightbackground="#d7dde8",
                              highlightcolor=T.ACCENT,
                              insertbackground=T.TEXT)
        self.entry.pack(side="left", fill="x", expand=True, padx=(6, 10),
                        ipady=5)
        self.count = tk.Label(top, text="", bg=T.PANEL, fg=T.FAINT,
                              font=T.F(9))
        self.count.pack(side="right")

        box = tk.Frame(wrap, bg=T.PANEL, highlightbackground=T.BORDER,
                       highlightthickness=1, bd=0)
        box.pack(fill="both", expand=True, pady=(10, 10))
        self.tree = ttk.Treeview(box, columns=self.columns, show="headings",
                                 height=16, selectmode="browse")
        for col, w in zip(self.columns, self.widths):
            self.tree.heading(col, text=col)
            self.tree.column(col, width=w, anchor="w")
        vsb = ttk.Scrollbar(box, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=1, pady=1)
        vsb.pack(side="right", fill="y")

        bar = tk.Frame(wrap, bg=T.PANEL)
        bar.pack(fill="x")
        tk.Label(bar, text=self.hint_text, bg=T.PANEL, fg=T.SUB,
                 font=T.F(9), justify="left", anchor="w").pack(side="left")
        T.make_button(bar, "关闭", self.destroy,
                      kind="default").pack(side="right")
        self._build_actions(bar)

        self.var.trace_add("write", lambda *a: self._queue())
        self._job = None
        self.entry.bind("<Escape>", lambda e: self.var.set(""))

        self.update_idletasks()
        w = max(720, min(980, parent.winfo_width() - 160))
        h = max(480, min(660, parent.winfo_height() - 140))
        x = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - h) // 3
        self.geometry("%dx%d+%d+%d" % (w, h, max(0, x), max(0, y)))
        self.grab_set()
        self.entry.focus_set()

    # ---------------------------------------------------------- 子类实现
    def _build_actions(self, bar):
        pass

    def load_items(self):
        raise NotImplementedError

    def set_selected(self):
        raise NotImplementedError

    # ---------------------------------------------------------- 列表
    def start(self):
        self.app.run_task(self.title_text, lambda ctx: self.load_items(),
                          self._loaded)

    def _loaded(self, items):
        self.items = items
        self._fill()

    def _queue(self):
        if self._job:
            try:
                self.after_cancel(self._job)
            except Exception:
                pass
        self._job = self.after(180, self._fill)

    def _fill(self):
        self._job = None
        kw = self.var.get().strip().lower()
        self.tree.delete(*self.tree.get_children())
        shown = 0
        for it in self.items:
            if kw and kw not in it["hay"]:
                continue
            if shown >= MAX_ROWS:
                break
            self.tree.insert("", "end", iid=it["key"], values=it["values"])
            shown += 1
        total = len(self.items)
        if kw:
            self.count.configure(text="命中 %d / 共 %d 项%s" % (
                shown, total, "（仅显示前 %d 项）" % MAX_ROWS
                if shown >= MAX_ROWS else ""))
        else:
            self.count.configure(text="共 %d 项" % total)

    def _selected(self):
        sel = self.tree.selection()
        if not sel:
            self.app.toast("请先选中一行", "warn")
            return None
        key = sel[0]
        for it in self.items:
            if it["key"] == key:
                return it
        return None

    def _run(self, title, fn):
        def done(res):
            ok, msg = res
            self.app.toast(msg if ok else "失败：%s" % msg,
                           "ok" if ok else "danger")
            if ok:
                self.start()          # 重新读一遍状态，列表里的「当前状态」才不会过期

        self.app.run_task(title, fn, done)

    # ---------------------------------------------------------- 子对话框
    # 本窗口持有 grab，直接弹确认框 / 口令框会让新窗口点不动，
    # 所以每次先让出 grab，关掉子窗口再拿回来。
    def _with_grab(self, fn):
        try:
            self.grab_release()
        except Exception:
            pass
        try:
            return fn()
        finally:
            try:
                self.grab_set()
            except Exception:
                pass

    def _confirm(self, title, message, ok_text="确定"):
        return self._with_grab(
            lambda: self.app.confirm(title, message, ok_text=ok_text))

    def _auth(self, action):
        return self._with_grab(lambda: self.app.require_auth(action))


class ServiceBrowser(_Browser):
    title_text = "全部系统服务"
    columns = ("名称", "显示名", "启动类型", "状态")
    widths = (200, 300, 110, 90)
    hint_text = "选中一行后可直接改启动方式。改动会记进「还原中心」，可撤销。"

    def load_items(self):
        states = optimize.list_services()
        out = []
        for name in sorted(states):
            st = states[name]
            running = "运行中" if st["state"] == "Running" else "已停止"
            values = [name, st["display"], st["startmode"], running]
            out.append(dict(key=name, values=values, data=st,
                            hay=" ".join(values).lower()))
        return out

    def _build_actions(self, bar):
        T.make_button(bar, "恢复自动", lambda: self.set_selected("auto"),
                      kind="default").pack(side="right", padx=(0, 8))
        T.make_button(bar, "改为手动", lambda: self.set_selected("manual"),
                      kind="default").pack(side="right", padx=(0, 8))
        T.make_button(bar, "禁用启动", lambda: self.set_selected("disable"),
                      kind="primary").pack(side="right", padx=(0, 8))

    def set_selected(self, action):
        item = self._selected()
        if not item:
            return
        name, display = item["key"], item["values"][1]
        cn = {"disable": "禁用启动", "manual": "改为手动",
              "auto": "恢复自动"}[action]
        if action == "disable":
            if not self._confirm(
                    "禁用服务：%s" % display,
                    "服务 %s 将被设为「禁用」并停止运行。\n\n"
                    "依赖它的功能可能失效（例如打印、蓝牙、网络共享）。"
                    "改动会记入还原中心，可随时撤销。" % name,
                    ok_text="禁用"):
                return
        if not self._auth(cn):
            return
        svc = {"name": name, "title": display, "action": action,
               "risk": "caution"}
        self._run("%s %s" % (cn, name),
                  lambda ctx: optimize.apply_service(svc, progress=ctx.report))


class TaskBrowser(_Browser):
    title_text = "全部计划任务"
    columns = ("任务", "状态", "路径")
    widths = (260, 100, 380)
    hint_text = "选中一行后可禁用 / 重新启用。改动会记进「还原中心」，可撤销。"

    def load_items(self):
        tasks = optimize.list_tasks()
        out = []
        for full in sorted(tasks):
            t = tasks[full]
            state = optimize.TASK_STATE_CN.get(t["state"], t["state"])
            values = [t["name"], state, full]
            out.append(dict(key=full, values=values, data=t,
                            hay=" ".join(values).lower()))
        return out

    def _build_actions(self, bar):
        T.make_button(bar, "重新启用", self._enable,
                      kind="default").pack(side="right", padx=(0, 8))
        T.make_button(bar, "禁用任务", self._disable,
                      kind="primary").pack(side="right", padx=(0, 8))

    def _disable(self):
        item = self._selected()
        if not item:
            return
        full, name = item["key"], item["values"][0]
        if not self._confirm(
                "禁用计划任务：%s" % name,
                "任务 %s 将不再定时触发。\n\n系统更新、备份等依赖它的功能"
                "可能受影响。改动会记入还原中心。" % full,
                ok_text="禁用"):
            return
        if not self._auth("禁用计划任务"):
            return
        task = {"path": full, "title": name}
        self._run("禁用任务 %s" % name,
                  lambda ctx: optimize.apply_task(task, progress=ctx.report))

    def _enable(self):
        item = self._selected()
        if not item:
            return
        full, name = item["key"], item["values"][0]
        if not self._auth("启用计划任务"):
            return
        self._run("启用任务 %s" % name,
                  lambda ctx: optimize.enable_task(full, progress=ctx.report))
