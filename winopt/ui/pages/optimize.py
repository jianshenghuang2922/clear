# -*- coding: utf-8 -*-
"""优化类页面：服务、计划任务、系统设置、启动项。"""
import os
import time
import tkinter as tk
from tkinter import ttk

from ... import util, junk, optimize, sysinfo, tools, rollback
from .. import theme as T
from ..widgets import (Card, Stage, CheckRow, SectionLabel, HintBar, Chip, bar)
from .base import ChecklistPage

# ================================================================ 服务优化
class ServicesPage(ChecklistPage):
    title = "服务优化"
    subtitle = "关闭后台常驻但没什么用的系统服务；每次修改都会记账，可在「还原中心」撤销"
    cat = "optimize"
    scan_text = "读取服务状态"
    apply_text = "应用所选"
    apply_hint = "「安全」级可直接勾选；「谨慎」级会影响功能，请先读描述。"
    empty_text = "点击「读取服务状态」"
    searchable = True

    MODE_CN = {"Auto": "自动启动", "Manual": "手动", "Disabled": "已禁用",
               "Boot": "引导启动", "System": "系统"}

    def build(self):
        super().build()
        T.make_button(self.tb, "全部服务…", self.open_browser,
                      kind="default", on_video=True).pack(
            side="left", padx=(14, 0))

    def open_browser(self):
        from ..browser import ServiceBrowser
        ServiceBrowser(self.winfo_toplevel(), self.app).start()

    def load(self, ctx):
        ctx.report("读取服务列表")
        states = optimize.list_services()
        rows = []
        for svc in optimize.SERVICES:
            st = states.get(svc["name"])
            if not st:
                continue
            rows.append(dict(
                id=svc["name"], group="可优化的系统服务",
                title="%s（%s）" % (svc["title"], svc["name"]),
                desc=svc["desc"], risk=svc["risk"], cat="optimize",
                default=svc["default"],
                meta=self.MODE_CN.get(st["startmode"], st["startmode"]),
                meta_sub=("运行中" if st["state"] == "Running" else "已停止"),
                meta_color=(T.SAFE if st["startmode"] == "Disabled" else T.TEXT),
                payload=svc))
        return rows

    def apply(self, rows, ctx):
        results = []
        for i, r in enumerate(rows):
            ctx.report("(%d/%d) %s" % (i + 1, len(rows), r["title"]),
                       i / max(1, len(rows)))
            ok, msg = optimize.apply_service(r["payload"], progress=ctx.report)
            util.log("服务优化 [%s] %s %s" % (r["title"],
                                          "成功" if ok else "失败", msg))
            results.append((r, ok, msg))
        return results

    def after_apply(self, results):
        self.do_scan()


# ================================================================ 计划任务
class TasksPage(ChecklistPage):
    title = "计划任务优化"
    subtitle = "关掉自动碎片整理、遥测上传、Defender 维护等后台定时任务"
    cat = "optimize"
    scan_text = "读取计划任务"
    apply_text = "禁用所选"
    apply_hint = "禁用后任务不再定时触发；实时防护不受影响。可随时在「还原中心」重新启用。"
    empty_text = "点击「读取计划任务」"
    searchable = True

    def build(self):
        super().build()
        T.make_button(self.tb, "全部任务…", self.open_browser,
                      kind="default", on_video=True).pack(
            side="left", padx=(14, 0))

    def open_browser(self):
        from ..browser import TaskBrowser
        TaskBrowser(self.winfo_toplevel(), self.app).start()

    def load(self, ctx):
        ctx.report("读取计划任务列表（可能需要几秒）")
        states = optimize.list_tasks()
        rows = []
        for t in optimize.TASKS:
            st = states.get(t["path"])
            if not st:
                continue
            cn = optimize.TASK_STATE_CN.get(st["state"], st["state"])
            rows.append(dict(
                id=t["path"], group="可禁用的后台任务", title=t["title"],
                desc=t["desc"] + "\n" + t["path"], risk=t["risk"],
                cat="optimize", default=t["default"], meta=cn,
                meta_sub="已禁用" if st["state"] == "Disabled" else "生效中",
                meta_color=(T.SAFE if st["state"] == "Disabled" else T.TEXT),
                payload=t))
        return rows

    def apply(self, rows, ctx):
        results = []
        for i, r in enumerate(rows):
            ctx.report("(%d/%d) %s" % (i + 1, len(rows), r["title"]),
                       i / max(1, len(rows)))
            ok, msg = optimize.apply_task(r["payload"], progress=ctx.report)
            util.log("任务优化 [%s] %s %s" % (r["title"],
                                          "成功" if ok else "失败", msg))
            results.append((r, ok, msg))
        return results

    def after_apply(self, results):
        self.do_scan()


# ================================================================ 系统设置
class TweaksPage(ChecklistPage):
    title = "系统设置优化"
    subtitle = "定时扫描、遥测、后台应用、开始菜单推荐、自动播放等系统级设置"
    cat = "optimize"
    scan_text = "检测当前状态"
    apply_text = "应用所选"
    apply_hint = "「已生效」表示当前已是优化后状态，无需重复应用。"
    empty_text = "点击「检测当前状态」"

    def load(self, ctx):
        rows = []
        for t in optimize.TWEAKS:
            ctx.report("检测：%s" % t["title"])
            applied = optimize.tweak_applied(t)
            rows.append(dict(
                id=t["id"], group=t.get("group", "其他"), title=t["title"],
                desc=t["desc"], risk=t["risk"], cat="optimize",
                default=t["default"] and not applied,
                meta="已生效" if applied else "未生效",
                meta_sub="",
                meta_color=T.SAFE if applied else T.CAUTION,
                payload=t))
        return rows

    def apply(self, rows, ctx):
        results = []
        for i, r in enumerate(rows):
            ctx.report("(%d/%d) %s" % (i + 1, len(rows), r["title"]),
                       i / max(1, len(rows)))
            ok, msg = optimize.apply_tweak(r["payload"], progress=ctx.report)
            util.log("设置优化 [%s] %s %s" % (r["title"],
                                          "成功" if ok else "失败", msg))
            results.append((r, ok, msg))
        return results

    def after_apply(self, results):
        self.do_scan()


# ================================================================ 启动项
class StartupPage(ChecklistPage):
    title = "开机启动项"
    subtitle = "禁用后重启电脑不再自动运行；原配置已备份，可随时恢复"
    cat = "optimize"
    scan_text = "读取启动项"
    apply_text = "禁用所选"
    apply_hint = "建议只禁用你确认不需要开机自启的程序。禁用后软件仍可手动打开。"
    empty_text = "点击「读取启动项」"
    searchable = True

    def load(self, ctx):
        ctx.report("读取注册表与启动文件夹")
        items = optimize.list_startup()
        rows = []
        for it in items:
            rows.append(dict(
                id=it["id"], group="来源：%s" % it["source"],
                title=it["name"], desc=it["command"], risk="caution",
                cat="optimize", default=False, meta="开机自启", meta_sub="",
                payload=it))
        return rows

    def apply(self, rows, ctx):
        results = []
        for i, r in enumerate(rows):
            ctx.report("(%d/%d) %s" % (i + 1, len(rows), r["title"]),
                       i / max(1, len(rows)))
            ok, msg = optimize.disable_startup(r["payload"], progress=ctx.report)
            util.log("启动项 [%s] %s %s" % (r["title"],
                                         "成功" if ok else "失败", msg))
            results.append((r, ok, msg))
        return results

    def after_apply(self, results):
        self.do_scan()
