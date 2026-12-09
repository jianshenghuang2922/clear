# -*- coding: utf-8 -*-
"""记录类页面：还原中心、操作日志。"""
import os
import time
import tkinter as tk
from tkinter import ttk

from ... import util, junk, optimize, sysinfo, tools, rollback
from .. import theme as T
from ..widgets import (Card, Stage, CheckRow, SectionLabel, HintBar, Chip, bar)
from .base import Page

# ================================================================ 还原中心
class RollbackPage(Page):
    title = "还原中心"
    subtitle = "这里记录了工具做过的每一处修改，随时可以撤销"
    cat = ""

    def build(self):
        self.header()
        tb = self.toolbar()
        T.make_button(tb, "刷新", self.refresh, on_video=True).pack(side="left")
        T.make_button(tb, "全部撤销", self.undo_all, kind="danger").pack(
            side="left", padx=8)
        self.hint = HintBar(self, "", "info")
        self.add(self.hint, pady=(0, 10))
        self.refresh()

    def on_show(self):
        self.refresh()

    def refresh(self):
        self.stage.clear("dyn")
        recs = rollback.all_records()
        if not recs:
            self.hint.set_text("目前没有任何修改记录。做过优化后，"
                               "可撤销项会出现在这里。", "ok")
            return
        self.hint.set_text("共 %d 条可撤销记录。撤销后会按原状态恢复。" % len(recs),
                           "info")
        for r in reversed(recs):
            c = Card(self)
            body = tk.Frame(c, bg=T.PANEL)
            body.pack(fill="x", padx=16, pady=12)
            left = tk.Frame(body, bg=T.PANEL)
            left.pack(side="left", fill="x", expand=True)
            head = tk.Frame(left, bg=T.PANEL)
            head.pack(fill="x")
            tk.Label(head, text=r["title"], bg=T.PANEL, fg=T.TEXT,
                     font=T.F(10, "bold"), anchor="w").pack(side="left")
            tk.Label(head, text=r["time"], bg=T.PANEL, fg=T.FAINT,
                     font=T.F(8)).pack(side="left", padx=(10, 0))
            detail = r.get("detail") or ""
            if detail:
                tk.Label(left, text=detail[:180], bg=T.PANEL, fg=T.SUB,
                         font=T.F(8), anchor="w", justify="left",
                         wraplength=T.S(600)).pack(fill="x", pady=(4, 0))
            T.make_button(body, "撤销", lambda rid=r["id"], t=r["title"]:
                          self.undo_one(rid, t), kind="default",
                          padx=12).pack(side="right")
            self.stage.add(c, pady=4, tag="dyn")

    def undo_one(self, rid, title):
        if not self.app.require_auth("撤销修改"):
            return
        if not self.app.confirm("撤销修改", "确定撤销：%s ？" % title):
            return
        self.app.run_task("撤销", lambda ctx: rollback.undo(rid),
                          lambda res: self._after(res, title))

    def _after(self, res, title):
        ok, msg = res
        self.app.toast("%s：%s" % (title, msg), "ok" if ok else "danger")
        self.refresh()

    def undo_all(self):
        recs = rollback.all_records()
        if not recs:
            return
        if not self.app.require_auth("全部撤销"):
            return
        if not self.app.confirm(
                "全部撤销", "将依次撤销全部 %d 条记录，按相反顺序恢复原状态。"
                           "\n\n确定继续？" % len(recs), danger=True):
            return

        def job(ctx):
            ok_n = bad = 0
            msgs = []
            for i, r in enumerate(reversed(recs)):
                ctx.report("(%d/%d) 撤销 %s" % (i + 1, len(recs), r["title"]),
                           i / max(1, len(recs)))
                ok, msg = rollback.undo(r["id"])
                if ok:
                    ok_n += 1
                else:
                    bad += 1
                    msgs.append("%s: %s" % (r["title"], msg))
            return ok_n, bad, msgs

        def done(res):
            ok_n, bad, msgs = res
            msg = "撤销完成：成功 %d 项" % ok_n
            if bad:
                msg += "，失败 %d 项：%s" % (bad, "；".join(msgs[:4]))
            self.app.toast(msg, "ok" if not bad else "warn")
            self.refresh()

        self.app.run_task("全部撤销", job, done)


# ================================================================ 日志
class LogsPage(Page):
    title = "操作日志"
    subtitle = "所有扫描、清理、优化的详细记录"
    cat = ""

    def build(self):
        self.header()
        tb = self.toolbar()
        T.make_button(tb, "刷新", self.refresh, on_video=True).pack(side="left")
        T.make_button(tb, "打开日志文件夹", self.open_dir, kind="default",
                      on_video=True).pack(side="left", padx=8)
        T.make_button(tb, "清空日志", self.clear_log, kind="default",
                      on_video=True).pack(side="left")
        wrap = Card(self)
        self.text = tk.Text(wrap, height=22, bg="#fbfcfe", fg=T.TEXT,
                            font=T.F(9), relief="flat", wrap="none",
                            padx=14, pady=12)
        vsb = ttk.Scrollbar(wrap, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=vsb.set, state="disabled")
        self.text.pack(side="left", fill="both", expand=True, padx=1, pady=1)
        vsb.pack(side="right", fill="y")
        self.add(wrap, pady=(0, 24))
        self.refresh()

    def on_show(self):
        self.refresh()

    def refresh(self):
        util.ensure_dirs()
        content = ""
        if os.path.exists(util.LOG_FILE):
            try:
                with open(util.LOG_FILE, "r", encoding="utf-8",
                          errors="ignore") as f:
                    content = f.read()
            except Exception as e:
                content = "读取日志失败：%s" % e
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("end", content or "（暂无日志）")
        self.text.see("end")
        self.text.configure(state="disabled")

    def open_dir(self):
        util.ensure_dirs()
        try:
            os.startfile(util.DATA_DIR)
        except Exception:
            pass

    def clear_log(self):
        if not self.app.confirm("清空日志", "确定清空全部日志内容？"):
            return
        try:
            with open(util.LOG_FILE, "w", encoding="utf-8") as f:
                f.write("")
        except Exception:
            pass
        self.refresh()
