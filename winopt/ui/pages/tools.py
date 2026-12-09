# -*- coding: utf-8 -*-
"""工具类页面：大文件查找、高级工具。"""
import os
import time
import tkinter as tk
from tkinter import ttk

from ... import util, junk, optimize, sysinfo, tools, rollback
from .. import theme as T
from ..widgets import (Card, Stage, CheckRow, SectionLabel, HintBar, Chip, bar)
from .base import Page

# ================================================================ 大文件
class BigFilesPage(Page):
    title = "大文件查找"
    subtitle = "只读扫描，帮你找出占满 C 盘的大文件。工具不会删除任何文件。"
    cat = "tool"

    def build(self):
        self.header()
        tb = self.toolbar()
        tk.Label(tb, text="盘符", bg=T.CHIP, fg=T.CHIP_TEXT,
                 font=T.F(9)).pack(side="left")
        self.drive = ttk.Combobox(tb, values=["C", "D", "E", "F"], width=4,
                                  state="readonly")
        self.drive.set("C")
        self.drive.pack(side="left", padx=(6, 14))
        tk.Label(tb, text="大于", bg=T.CHIP, fg=T.CHIP_TEXT,
                 font=T.F(9)).pack(side="left")
        self.min_mb = tk.Spinbox(tb, from_=50, to=10240, increment=50, width=7,
                                 font=T.F(10), relief="flat",
                                 highlightthickness=1,
                                 highlightbackground="#3a4660")
        self.min_mb.delete(0, "end")
        self.min_mb.insert(0, "300")
        self.min_mb.pack(side="left", padx=(6, 6))
        tk.Label(tb, text="MB", bg=T.CHIP, fg=T.CHIP_TEXT,
                 font=T.F(9)).pack(side="left", padx=(0, 14))
        T.make_button(tb, "开始扫描", self.scan, on_video=True).pack(side="left")
        T.make_button(tb, "打开所在位置", self.open_selected,
                      kind="default", on_video=True).pack(side="left", padx=8)

        self.hint = HintBar(self, "扫描只读取文件名和大小，不会修改任何内容。",
                            "info")
        self.add(self.hint, pady=(0, 10))

        wrap = Card(self)
        cols = ("size", "mtime", "path")
        self.tree = ttk.Treeview(wrap, columns=cols, show="headings", height=18)
        self.tree.heading("size", text="大小")
        self.tree.heading("mtime", text="修改时间")
        self.tree.heading("path", text="路径")
        self.tree.column("size", width=110, anchor="e")
        self.tree.column("mtime", width=150, anchor="center")
        self.tree.column("path", width=560, anchor="w")
        vsb = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=1, pady=1)
        vsb.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", lambda e: self.open_selected())

        # 右键菜单：找到大文件之后总得能做点什么，只给双击太隐蔽
        self.menu = tk.Menu(self, tearoff=0)
        self.menu.add_command(label="打开所在位置", command=self.open_selected)
        self.menu.add_command(label="复制完整路径", command=self.copy_path)
        self.tree.bind("<Button-3>", self._on_right_click)
        self.add(wrap, pady=(0, 24))

    def _on_right_click(self, e):
        row = self.tree.identify_row(e.y)
        if not row:
            return
        self.tree.selection_set(row)
        self.tree.focus(row)
        try:
            self.menu.tk_popup(e.x_root, e.y_root)
        finally:
            self.menu.grab_release()

    def copy_path(self):
        sel = self.tree.selection()
        if not sel:
            return
        path = self.tree.item(sel[0], "values")[2]
        try:
            self.clipboard_clear()
            self.clipboard_append(path)
            self.hint.set_text("已复制路径：%s" % path, "ok")
        except tk.TclError:
            pass

    def scan(self):
        drive = self.drive.get() or "C"
        try:
            min_mb = int(self.min_mb.get())
        except ValueError:
            min_mb = 300

        def job(ctx):
            deadline = time.time() + 600
            return tools.find_big_files("%s:\\" % drive, min_mb=min_mb,
                                        limit=300, progress=ctx.report,
                                        deadline=deadline)

        def done(files):
            self.tree.delete(*self.tree.get_children())
            for p, sz, mt in files:
                self.tree.insert("", "end", values=(
                    util.human_size(sz),
                    time.strftime("%Y-%m-%d %H:%M", time.localtime(mt)), p))
            total = sum(f[1] for f in files)
            self.hint.set_text(
                "找到 %d 个大于 %d MB 的文件，合计 %s。双击可打开所在文件夹。"
                % (len(files), min_mb, util.human_size(total)),
                "info" if files else "warn")

        self.app.run_task("大文件扫描", job, done)

    def open_selected(self):
        sel = self.tree.selection()
        if not sel:
            return
        path = self.tree.item(sel[0], "values")[2]
        tools.open_in_explorer(path)


# ================================================================ 高级工具
class ToolsPage(Page):
    title = "高级工具"
    subtitle = "系统修复、磁盘整理、网络重置等。带 ⚠ 的操作会影响使用，请看清说明再点。"
    cat = "tool"

    TOOLS = [
        ("sfc", "SFC 系统文件修复", "扫描并修复损坏的系统文件", "safe", "fix"),
        ("dism", "DISM 映像修复", "修复系统映像（需联网，耗时较长）",
         "caution", "fix"),
        ("chkdsk", "CHKDSK 磁盘检查", "只读扫描 C 盘文件系统错误", "safe", "fix"),
        ("defrag", "磁盘优化 / TRIM", "SSD 执行 TRIM，机械盘执行碎片整理",
         "caution", "optimize"),
        ("health", "磁盘健康状态", "查看硬盘 SMART 健康信息", "safe", "tool"),
        ("dns", "清空 DNS 缓存", "解决域名解析异常、上网慢", "safe", "clean"),
        ("clip", "清空剪贴板", "释放剪贴板占用的内存", "safe", "clean"),
        ("explorer", "重启资源管理器", "⚠ 桌面会闪一下，未保存窗口不受影响",
         "caution", "optimize"),
        ("restore", "创建系统还原点", "为当前系统状态留一份快照", "safe", "tool"),
        ("netreset", "重置网络栈", "⚠ 重置 Winsock/IP/防火墙，需重启生效",
         "danger", "fix"),
    ]

    def build(self):
        self.header()
        # 10 张卡合成 1 张两列网格：画布窗口 10 → 1，切页重绘快一倍
        board = Card(self)
        grid = tk.Frame(board, bg=T.PANEL)
        grid.pack(fill="x", padx=14, pady=12)
        grid.columnconfigure(0, weight=1, uniform="tool")
        grid.columnconfigure(1, weight=1, uniform="tool")
        for i, (key, title, desc, risk, cat) in enumerate(self.TOOLS):
            r, c = divmod(i, 2)
            cell = tk.Frame(grid, bg=T.PANEL)
            cell.grid(row=r, column=c, sticky="nsew", padx=(0, 14) if c == 0 else 0,
                      pady=(0, 14))
            head = tk.Frame(cell, bg=T.PANEL)
            head.pack(fill="x")
            tk.Label(head, text=T.CAT_CN[cat], bg=T.CAT_COLOR[cat],
                     fg="#ffffff", font=T.F(8, "bold"), padx=6,
                     pady=1).pack(side="left", padx=(0, 8))
            tk.Label(head, text=title, bg=T.PANEL, fg=T.TEXT,
                     font=T.F(10, "bold")).pack(side="left")
            tk.Label(head, text=T.RISK_CN[risk], bg=T.PANEL,
                     fg=T.RISK_COLOR[risk], font=T.F(8, "bold")).pack(
                side="left", padx=(8, 0))
            tk.Label(cell, text=desc, bg=T.PANEL, fg=T.SUB, font=T.F(9),
                     anchor="w", justify="left", wraplength=T.S(330)).pack(
                fill="x", pady=(5, 8))
            T.make_button(cell, "执行", lambda k=key: self.run_tool(k),
                          kind="primary" if risk == "safe" else "default",
                          padx=14).pack(anchor="w")
        self.add(board, pady=(0, 12))

        out = Card(self, "执行结果")
        self.text = tk.Text(out, height=8, bg="#fbfcfe", fg=T.TEXT,
                            font=T.F(9), relief="flat", wrap="word",
                            padx=14, pady=12)
        self.text.pack(fill="both", expand=True, padx=1, pady=1)
        self.text.insert("end", "点击上方按钮执行工具，结果会显示在这里。\n")
        self.text.configure(state="disabled")
        self.add(out, pady=(4, 24))

    def write(self, msg):
        self.text.configure(state="normal")
        self.text.insert("end", msg + "\n")
        self.text.see("end")
        self.text.configure(state="disabled")

    def run_tool(self, key):
        meta = next(t for t in self.TOOLS if t[0] == key)
        title, risk = meta[1], meta[3]
        if risk in ("danger", "caution") and not self.app.require_auth(title):
            return
        if risk == "danger":
            if not self.app.confirm(
                    title, "重置网络栈会清空自定义网络配置，"
                           "执行后需要重启电脑才能生效。\n\n确定继续？",
                    danger=True, ok_text="我确定重置"):
                return
        elif key == "explorer":
            if not self.app.confirm(title, "资源管理器会重启，桌面图标会短暂消失。"
                                           "确定继续？"):
                return

        def job(ctx):
            if key == "sfc":
                return tools.sfc_scan(progress=ctx.report)
            if key == "dism":
                return tools.dism_restore_health(progress=ctx.report)
            if key == "chkdsk":
                return tools.chkdsk_scan("C:", progress=ctx.report)
            if key == "defrag":
                return tools.optimize_drive("C", progress=ctx.report)
            if key == "health":
                ok, data = tools.disk_health_report(progress=ctx.report)
                if not data:
                    return False, "无法读取磁盘健康信息"
                lines = ["%s | %s | 健康：%s | 状态：%s | %s"
                         % (d["name"], d["media"], d["health"], d["status"],
                            util.human_size(d["size"])) for d in data]
                return ok, "\n".join(lines)
            if key == "dns":
                return tools.flush_dns(progress=ctx.report)
            if key == "clip":
                return tools.clear_clipboard(progress=ctx.report)
            if key == "restore":
                return tools.create_restore_point("WinOpt 手动创建",
                                                  progress=ctx.report)
            if key == "netreset":
                return tools.reset_network(progress=ctx.report)
            if key == "explorer":
                ctx.report("重启资源管理器")
                util.kill_explorer()
                time.sleep(2)
                util.start_explorer()
                return True, "资源管理器已重启"
            return False, "未知工具"

        def done(result):
            ok, msg = result
            self.write("[%s] %s\n%s\n" % (time.strftime("%H:%M:%S"), title,
                                          ("✔ " if ok else "✘ ") + str(msg)))

        self.app.run_task(title, job, done)
