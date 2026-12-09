# -*- coding: utf-8 -*-
"""清理类页面：垃圾缓存、预装应用。"""
import os
import time
import tkinter as tk
from tkinter import ttk

from ... import util, junk, optimize, sysinfo, tools, rollback
from .. import theme as T
from ..widgets import (Card, Stage, CheckRow, SectionLabel, HintBar, Chip, bar)
from .base import ChecklistPage

# ================================================================ 垃圾清理
class JunkPage(ChecklistPage):
    title = "垃圾缓存清理"
    subtitle = "只清理系统白名单目录内的缓存与临时文件，不触碰你的文档、图片、桌面"
    cat = "clean"
    scan_text = "扫描垃圾"
    apply_text = "清理所选"
    apply_hint = "点击「扫描垃圾」，扫描结果需要你确认后才会清理。高危项默认不勾选。"
    empty_text = "点击「扫描垃圾」开始统计可清理空间"

    def load(self, ctx):
        res = junk.scan_all(progress=ctx.report)
        rows = []
        for item in junk.ITEMS:
            r = res[item["id"]]
            size = r.get("size", 0)
            if size:
                meta = util.human_size(size)
                sub = "%d 个对象" % r["files"]
                color = T.TEXT
            else:
                meta = r.get("note") or "0 B"
                sub = ""
                color = T.FAINT
            rows.append(dict(
                id=item["id"], group=item["group"], title=item["title"],
                desc=item["desc"], risk=item["risk"], cat="clean",
                default=item["default"], meta=meta, meta_sub=sub,
                meta_color=color, payload=item, size=size))
        self._scan = res
        return rows

    def on_scanned(self, rows):
        total = sum(r["size"] for r in rows)
        safe_total = sum(r["size"] for r in rows if r["risk"] == "safe")
        self.hint.set_text(
            "扫描完成：共发现 %s 可清理空间，其中安全项 %s。"
            "勾选后点击「清理所选」。" % (util.human_size(total),
                                  util.human_size(safe_total)), "info")

    def apply(self, rows, ctx):
        results = []
        freed_total = 0
        for i, r in enumerate(rows):
            ctx.report("(%d/%d) 清理：%s" % (i + 1, len(rows), r["title"]),
                       (i / max(1, len(rows))))
            out = junk.clean_item(r["payload"], progress=ctx.report)
            freed_total += out["freed"]
            ok = out["failed"] == 0 or out["removed"] > 0
            msg = "释放 %s" % util.human_size(out["freed"])
            if out.get("note"):
                msg += "；" + out["note"]
            util.log("清理 [%s] %s" % (r["title"], msg))
            results.append((r, ok, msg))
        self._freed = freed_total
        return results

    def after_apply(self, results):
        self.hint.set_text("清理完成，本次释放 %s。重新扫描可查看剩余空间。"
                           % util.human_size(getattr(self, "_freed", 0)), "ok")
        for w in self.row_widgets:
            if w.checked.get():
                w.set_meta("已清理", T.SAFE)

# ================================================================ 预装应用
class AppxPage(ChecklistPage):
    title = "卸载预装应用"
    subtitle = "移除用不到的自带应用（Xbox、地图、纸牌、Clipchamp 等）"
    cat = "clean"
    scan_text = "读取已安装应用"
    apply_text = "卸载所选"
    apply_hint = "卸载后需要时可在 Microsoft Store 重新安装。这一步不能自动撤销。"
    empty_text = "点击「读取已安装应用」"

    def load(self, ctx):
        ctx.report("读取应用列表")
        apps = optimize.list_bloat_apps()
        rows = []
        for a in apps:
            rows.append(dict(
                id=a["id"], group="可移除的预装应用", title=a["title"],
                desc="%s  ·  版本 %s" % (a["pkg"], a["version"]),
                risk="caution", cat="clean", default=False, meta="已安装",
                meta_sub="", payload=a))
        return rows

    def apply(self, rows, ctx):
        results = []
        for i, r in enumerate(rows):
            ctx.report("(%d/%d) %s" % (i + 1, len(rows), r["title"]),
                       i / max(1, len(rows)))
            ok, msg = optimize.uninstall_app(r["payload"], progress=ctx.report)
            util.log("卸载应用 [%s] %s %s" % (r["title"],
                                          "成功" if ok else "失败", msg))
            results.append((r, ok, msg))
        return results

    def confirm_apply(self, rows):
        msg = ("即将卸载以下 %d 个应用：\n\n%s\n\n"
               "卸载后只能从 Microsoft Store 重新安装，确定继续？"
               % (len(rows), "\n".join("  · " + r["title"] for r in rows)))
        return self.app.confirm("卸载预装应用", msg, danger=False)

    def after_apply(self, results):
        self.do_scan()
