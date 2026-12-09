# -*- coding: utf-8 -*-
"""系统概览页。"""
import os
import time
import tkinter as tk
from tkinter import ttk

from ... import util, junk, optimize, sysinfo, tools, rollback
from .. import theme as T
from ..widgets import (Card, Stage, CheckRow, SectionLabel, HintBar, Chip, bar)
from .base import Page

# ================================================================ 概览
class OverviewPage(Page):
    title = "系统概览"
    subtitle = "先体检，再决定清理和优化什么。所有操作都需要你点确认。"
    cat = ""

    def build(self):
        self._shown_at = 0.0
        self.refresh()

    def on_show(self):
        self.refresh()

    def refresh(self, force=False):
        # 刚采集过就直接复用，别每次切回来都整页重建（那是"跳"的主因）
        if (not force and self.app.sysinfo_cache is not None
                and time.time() - self._shown_at < 20):
            self.stage.scroll_top()
            return
        if self.app.sysinfo_cache is None:
            self.stage.hold()
            try:
                self.stage.clear()
                self.stage.add(
                    tk.Label(self, text="正在采集系统信息…", bg=T.BASE,
                             fg=T.ON_VIDEO_FAINT, font=T.F(10)), pady=40)
            finally:
                self.stage.release()
            self.app.run_task("采集系统信息",
                              lambda ctx: sysinfo.collect(), self._loaded)
            return
        self._render(self.app.sysinfo_cache)

    def _loaded(self, info):
        self.app.sysinfo_cache = info
        self._render(info)

    def _render(self, info):
        self.stage.hold()
        try:
            self._build_content(info)
        finally:
            self._shown_at = time.time()
            self.stage.release()

    def _build_content(self, info):
        self.stage.clear()
        self.header()

        # ---- 指标卡
        c_drive = next((d for d in info["drives"] if d["letter"] == "C"),
                       info["drives"][0] if info["drives"] else None)
        cards = []
        if c_drive:
            cards.append(("C 盘可用空间", util.human_size(c_drive["free"]),
                          "共 %s" % util.human_size(c_drive["total"]),
                          c_drive["free"] / max(1, c_drive["total"])))
        cards.append(("内存占用", "%d%%" % info["mem_load"],
                      "可用 %s / 共 %s" % (util.human_size(info["mem_avail"]),
                                       util.human_size(info["mem_total"])),
                      info["mem_load"] / 100.0))
        cards.append(("开机启动项", str(info["startup_count"]), "越多开机越慢",
                      min(1.0, info["startup_count"] / 20.0)))
        cards.append(("已运行", sysinfo.fmt_uptime(info["uptime"]), "系统运行时长",
                      0))

        # 四张指标卡合成一张：画布窗口从 4 个减到 1 个，切页重绘明显更快
        panel = Card(self)
        body = tk.Frame(panel, bg=T.PANEL)
        body.pack(fill="x", padx=16, pady=14)
        for i, (label, value, sub, frac) in enumerate(cards):
            body.columnconfigure(i, weight=1, uniform="metric")
            col = tk.Frame(body, bg=T.PANEL)
            col.grid(row=0, column=i, sticky="nsew",
                     padx=(0, 18) if i < len(cards) - 1 else 0)
            tk.Label(col, text=label, bg=T.PANEL, fg=T.SUB,
                     font=T.F(9), anchor="w").pack(fill="x")
            tk.Label(col, text=value, bg=T.PANEL, fg=T.TEXT,
                     font=T.F(19, "bold"), anchor="w").pack(fill="x",
                                                            pady=(4, 2))
            tk.Label(col, text=sub, bg=T.PANEL, fg=T.FAINT,
                     font=T.F(8), anchor="w").pack(fill="x")
            if frac:
                color = T.SAFE if frac > 0.25 else (
                    T.CAUTION if frac > 0.1 else T.DANGER)
                bar(col, frac, color=color).pack(fill="x", pady=(10, 0))
        self.add(panel, pady=(0, 14))

        # ---- 快速操作
        quick = Card(self, "快速操作")
        qb = tk.Frame(quick, bg=T.PANEL)
        qb.pack(fill="x", padx=16, pady=(10, 16))
        self.restore_var = tk.BooleanVar(value=True)
        tk.Checkbutton(qb, text="操作前自动创建系统还原点（推荐，约 1~3 分钟）",
                       variable=self.restore_var, bg=T.PANEL, fg=T.TEXT,
                       activebackground=T.PANEL, selectcolor=T.PANEL,
                       font=T.F(9), bd=0, highlightthickness=0).pack(anchor="w")
        row = tk.Frame(qb, bg=T.PANEL)
        row.pack(fill="x", pady=(12, 0))
        T.make_button(row, "清理：一键清理垃圾（仅安全项）",
                      self.quick_clean).pack(side="left")
        T.make_button(row, "优化：一键优化系统（仅推荐项）",
                      self.quick_optimize).pack(side="left", padx=10)
        T.make_button(row, "打开还原中心",
                      lambda: self.app.show_page("rollback"),
                      kind="default").pack(side="left")
        self.quick_msg = tk.Label(qb, text="", bg=T.PANEL, fg=T.SUB,
                                  font=T.F(9), anchor="w", justify="left")
        self.quick_msg.pack(fill="x", pady=(10, 0))
        self.add(quick, pady=(0, 14))

        # ---- 磁盘
        disk = Card(self, "磁盘使用情况")
        db = tk.Frame(disk, bg=T.PANEL)
        db.pack(fill="x", padx=16, pady=(10, 16))
        for d in info["drives"]:
            r = tk.Frame(db, bg=T.PANEL)
            r.pack(fill="x", pady=6)
            pct = d["used"] / max(1, d["total"])
            head = tk.Frame(r, bg=T.PANEL)
            head.pack(fill="x")
            tk.Label(head, text="%s: 盘" % d["letter"], bg=T.PANEL, fg=T.TEXT,
                     font=T.F(10, "bold")).pack(side="left")
            tk.Label(head, text="已用 %s / %s（%d%%）"
                     % (util.human_size(d["used"]), util.human_size(d["total"]),
                        int(pct * 100)),
                     bg=T.PANEL, fg=T.SUB, font=T.F(9)).pack(side="right")
            color = T.SAFE if pct < 0.75 else (T.CAUTION if pct < 0.9 else T.DANGER)
            bar(r, pct, color=color).pack(fill="x", pady=(6, 0))
        self.add(disk, pady=(0, 14))

        # ---- 系统信息
        si = Card(self, "系统信息")
        sb = tk.Frame(si, bg=T.PANEL)
        sb.pack(fill="x", padx=16, pady=(10, 16))
        rows = [("操作系统", info["os"]),
                ("处理器", "%s（%d 线程）" % (info["cpu"], info["cores"])),
                ("内存", "%s（当前占用 %d%%）"
                 % (util.human_size(info["mem_total"]), info["mem_load"])),
                ("权限", "管理员" if self.app.is_admin else "普通用户（部分功能受限）")]
        dfn = info.get("defender")
        if dfn:
            rows.append(("Defender 实时防护",
                         "已开启" if dfn.get("realtime") else "已关闭"))
        for k, v in rows:
            r = tk.Frame(sb, bg=T.PANEL)
            r.pack(fill="x", pady=3)
            tk.Label(r, text=k, bg=T.PANEL, fg=T.SUB, font=T.F(9),
                     width=16, anchor="w").pack(side="left")
            tk.Label(r, text=v, bg=T.PANEL, fg=T.TEXT, font=T.F(9),
                     anchor="w").pack(side="left", fill="x", expand=True)
        self.add(si, pady=(0, 14))

        # ---- 建议
        adv = Card(self, "优化建议")
        ab = tk.Frame(adv, bg=T.PANEL)
        ab.pack(fill="x", padx=16, pady=(10, 16))
        tips = []
        if c_drive and c_drive["free"] < c_drive["total"] * 0.15:
            tips.append(("danger", "C 盘空间紧张（剩余不足 15%）",
                         "清理垃圾", "junk", "clean"))
        if info["startup_count"] > 8:
            tips.append(("warn", "开机启动项 %d 个偏多" % info["startup_count"],
                         "管理启动项", "startup", "optimize"))
        if dfn and not dfn.get("realtime"):
            tips.append(("danger", "Defender 实时防护处于关闭状态",
                         "查看服务", "services", "optimize"))
        tips.append(("info", "关闭自动扫描、自动碎片整理与遥测上传",
                     "优化计划任务", "tasks", "optimize"))
        tips.append(("info", "关闭后台应用、开始菜单推荐与广告 ID",
                     "系统设置优化", "tweaks", "optimize"))
        tips.append(("info", "清理浏览器缓存、临时文件与系统日志",
                     "扫描垃圾", "junk", "clean"))
        for level, text, btn, page, cat in tips:
            r = tk.Frame(ab, bg=T.PANEL)
            r.pack(fill="x", pady=4)
            dot = {"danger": T.DANGER, "warn": T.CAUTION, "info": T.ACCENT}[level]
            tk.Label(r, text="●", bg=T.PANEL, fg=dot,
                     font=T.F(9)).pack(side="left", padx=(0, 8))
            tk.Label(r, text=T.CAT_CN[cat], bg=T.CAT_COLOR[cat], fg="#ffffff",
                     font=T.F(8, "bold"), padx=6, pady=1).pack(
                side="left", padx=(0, 8))
            tk.Label(r, text=text, bg=T.PANEL, fg=T.TEXT, font=T.F(9),
                     anchor="w").pack(side="left", fill="x", expand=True)
            T.make_button(r, btn, lambda p=page: self.app.show_page(p),
                          kind="ghost", padx=10).pack(side="right")
        self.add(adv, pady=(0, 24))

    # ---------- 一键动作
    def _restore_point(self, ctx, enabled):
        """enabled 必须在主线程读取后传入：Tk 变量不能跨线程访问。"""
        if not enabled:
            return True
        ok, msg = tools.create_restore_point("WinOpt 一键优化前",
                                             progress=ctx.report)
        util.log("还原点：%s %s" % ("成功" if ok else "失败", msg))
        return ok, msg

    def quick_clean(self):
        if not self.app.require_auth("一键清理"):
            return
        if not self.app.confirm(
                "一键清理垃圾",
                "将扫描并清理所有「安全」级垃圾缓存项。\n\n"
                "不会动你的文档、图片、桌面和已安装的软件。\n"
                "高危项（Windows.old、还原点、回收站）不会被处理。",
                ok_text="开始"):
            return
        want_restore = bool(self.restore_var.get())

        def job(ctx):
            rp = self._restore_point(ctx, want_restore)
            ctx.report("扫描垃圾缓存")
            res = junk.scan_all(progress=ctx.report)
            targets = [i for i in junk.ITEMS
                       if i["risk"] == "safe" and i["default"]
                       and res[i["id"]]["size"] > 0]
            freed = 0
            n = len(targets)
            for i, item in enumerate(targets):
                ctx.report("(%d/%d) 清理 %s" % (i + 1, n, item["title"]),
                           i / max(1, n))
                out = junk.clean_item(item, progress=ctx.report)
                freed += out["freed"]
                util.log("一键清理 [%s] 释放 %s"
                         % (item["title"], util.human_size(out["freed"])))
            return rp, freed, n

        def done(result):
            rp, freed, n = result
            rpmsg = ""
            if isinstance(rp, tuple):
                rpmsg = "\n系统还原点：%s" % ("已创建" if rp[0] else rp[1])
            self.quick_msg.configure(
                text="清理完成：处理 %d 项，共释放 %s。%s"
                % (n, util.human_size(freed), rpmsg), fg=T.SAFE)
            self.app.sysinfo_cache = None
            self.refresh()

        self.app.run_task("一键清理", job, done)

    def quick_optimize(self):
        if not self.app.require_auth("一键优化"):
            return
        if not self.app.confirm(
                "一键优化系统",
                "将应用所有「推荐」项：\n"
                "  · 关闭 SysMain、遥测、错误报告等后台服务\n"
                "  · 禁用自动碎片整理、遥测上传等计划任务\n"
                "  · 关闭 Defender 定时扫描、后台应用、开始菜单推荐等设置\n\n"
                "所有修改都会记账，可在「还原中心」一键撤销。",
                ok_text="开始优化"):
            return
        want_restore = bool(self.restore_var.get())

        def job(ctx):
            rp = self._restore_point(ctx, want_restore)
            ok_n = bad_n = 0
            msgs = []
            svc_states = optimize.list_services()
            svc_list = [s for s in optimize.SERVICES
                        if s["default"] and s["name"] in svc_states]
            task_states = optimize.list_tasks()
            task_list = [t for t in optimize.TASKS
                         if t["default"] and t["path"] in task_states]
            tw_list = [t for t in optimize.TWEAKS if t["default"]]
            total = len(svc_list) + len(task_list) + len(tw_list)
            cur = 0
            for s in svc_list:
                cur += 1
                ctx.report("(%d/%d) 服务 %s" % (cur, total, s["title"]),
                           cur / max(1, total))
                ok, msg = optimize.apply_service(s)
                ok_n += ok
                bad_n += (not ok)
                if not ok:
                    msgs.append("%s: %s" % (s["title"], msg))
            for t in task_list:
                cur += 1
                ctx.report("(%d/%d) 任务 %s" % (cur, total, t["title"]),
                           cur / max(1, total))
                ok, msg = optimize.apply_task(t)
                ok_n += ok
                bad_n += (not ok)
                if not ok:
                    msgs.append("%s: %s" % (t["title"], msg))
            for t in tw_list:
                cur += 1
                ctx.report("(%d/%d) 设置 %s" % (cur, total, t["title"]),
                           cur / max(1, total))
                ok, msg = optimize.apply_tweak(t)
                ok_n += ok
                bad_n += (not ok)
                if not ok:
                    msgs.append("%s: %s" % (t["title"], msg))
            return rp, ok_n, bad_n, msgs

        def done(result):
            rp, ok_n, bad_n, msgs = result
            text = "优化完成：成功 %d 项" % ok_n
            if bad_n:
                text += "，失败 %d 项：\n%s" % (bad_n, "\n".join(msgs[:6]))
            if isinstance(rp, tuple):
                text += "\n系统还原点：%s" % ("已创建" if rp[0] else rp[1])
            text += "\n可在「还原中心」查看并撤销任何一项。"
            self.quick_msg.configure(text=text,
                                     fg=T.SAFE if not bad_n else T.CAUTION)
            self.app.sysinfo_cache = None
            self.refresh()

        self.app.run_task("一键优化", job, done)
