# -*- coding: utf-8 -*-
"""界面主题：颜色、字体、ttk 样式。"""
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

# ---------------------------------------------------------------- 颜色
BASE = "#0a0e17"         # 窗口底色（视频未覆盖时的兜底）
BG = "#f4f6f9"           # 卡片内部浅色背景（保留给卡片内的次级区域）
PANEL = "#ffffff"        # 卡片背景
BORDER = "#e2e6ee"
TEXT = "#1b2434"
SUB = "#6b7688"
FAINT = "#98a2b3"
ACCENT = "#2563eb"
ACCENT_DARK = "#1d4ed8"

# 浮在视频上的文字与控件
ON_VIDEO = "#ffffff"
ON_VIDEO_SUB = "#b9c4d8"
ON_VIDEO_FAINT = "#8fa0bd"
CHIP = "#18202f"         # 深色工具条 / 按钮底色
CHIP_HOVER = "#232d42"
CHIP_TEXT = "#e6ebf5"

SIDEBAR = "#141b2b"
SIDEBAR_HOVER = "#1f2a40"
SIDEBAR_TEXT = "#c2ccdd"
SIDEBAR_ACTIVE = "#2563eb"

SAFE = "#0f9d58"
CAUTION = "#d97706"
DANGER = "#dc2626"
OK_BG = "#e8f6ee"
WARN_BG = "#fdf3e3"
BAD_BG = "#fdeaea"

RISK_CN = {"safe": "安全", "caution": "谨慎", "danger": "高危"}
RISK_COLOR = {"safe": SAFE, "caution": CAUTION, "danger": DANGER}

# 选项类别：清理 / 优化
CAT_CN = {"clean": "清理", "optimize": "优化", "fix": "修复", "tool": "工具"}
CAT_COLOR = {"clean": "#2563eb", "optimize": "#7c3aed",
             "fix": "#0891b2", "tool": "#475569"}


# ---------------------------------------------------------------- 字体
def pick_family():
    try:
        fams = set(tkfont.families())
        for name in ("Microsoft YaHei UI", "Microsoft YaHei", "微软雅黑",
                     "Segoe UI", "SimSun"):
            if name in fams:
                return name
    except Exception:
        pass
    return "TkDefaultFont"


FAMILY = None
_SCALE = 1.0


def set_scale(s):
    """由 App 在启动时告知当前 DPI 缩放，供 S() 换算像素尺寸。"""
    global _SCALE
    try:
        _SCALE = max(1.0, float(s))
    except Exception:
        _SCALE = 1.0


def S(px):
    """逻辑像素 → 实际像素。

    wraplength / width 这类参数是**像素**，不会跟着 tk scaling 变。
    字号已经按 DPI 放大，这些值如果还写死，换行就会挤成一条条短句。
    """
    return int(round(px * _SCALE))


def F(size=10, weight="normal"):
    global FAMILY
    if FAMILY is None:
        FAMILY = pick_family()
    return (FAMILY, size, weight)


# ---------------------------------------------------------------- 样式
def apply_theme(root):
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass

    root.configure(bg=BG)
    style.configure(".", font=F(10), background=BG, foreground=TEXT)

    style.configure("TFrame", background=BG)
    style.configure("Panel.TFrame", background=PANEL)

    style.configure("TLabel", background=BG, foreground=TEXT, font=F(10))
    style.configure("Panel.TLabel", background=PANEL, foreground=TEXT)
    style.configure("Sub.TLabel", background=PANEL, foreground=SUB, font=F(9))
    style.configure("H1.TLabel", background=BG, foreground=TEXT, font=F(17, "bold"))
    style.configure("H2.TLabel", background=PANEL, foreground=TEXT, font=F(11, "bold"))
    style.configure("Metric.TLabel", background=PANEL, foreground=TEXT,
                    font=F(18, "bold"))
    style.configure("Subtle.TLabel", background=PANEL, foreground=SUB, font=F(9))

    style.configure("TProgressbar", troughcolor="#e6eaf1", background=ACCENT,
                    bordercolor="#e6eaf1", lightcolor=ACCENT, darkcolor=ACCENT,
                    thickness=8)
    style.configure("Panel.Horizontal.TProgressbar", troughcolor="#e6eaf1",
                    background=ACCENT, thickness=8)

    style.configure("Treeview", background=PANEL, fieldbackground=PANEL,
                    foreground=TEXT, rowheight=26, borderwidth=0, font=F(10))
    style.configure("Treeview.Heading", background="#f0f3f8", foreground=TEXT,
                    font=F(10, "bold"), relief="flat")
    style.map("Treeview", background=[("selected", "#e5edff")],
              foreground=[("selected", TEXT)])
    style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])

    style.configure("Vertical.TScrollbar", background="#dfe4ec",
                    troughcolor=BG, bordercolor=BG, arrowcolor=SUB)
    style.configure("TCombobox", fieldbackground=PANEL, background=PANEL)

    return style


def make_button(parent, text, command, kind="primary", width=None, padx=16,
                on_video=False):
    """kind: primary | default | danger | ghost

    on_video=True 时按钮直接浮在视频上，使用深色半透明感底色。
    """
    colors = {
        "primary": (ACCENT, "#ffffff", ACCENT_DARK, "#ffffff"),
        "danger": (DANGER, "#ffffff", "#b91c1c", "#ffffff"),
    }
    if on_video:
        colors["default"] = (CHIP, CHIP_TEXT, CHIP_HOVER, "#ffffff")
        colors["ghost"] = (CHIP, "#8ab4ff", CHIP_HOVER, "#bcd4ff")
    else:
        colors["default"] = ("#ffffff", TEXT, "#eef1f6", TEXT)
        colors["ghost"] = (BG, ACCENT, "#e7ecf5", ACCENT_DARK)
    bg, fg, hover_bg, hover_fg = colors[kind]
    b = tk.Button(parent, text=text, command=command, font=F(10),
                  bg=bg, fg=fg, activebackground=hover_bg,
                  activeforeground=hover_fg, relief="flat", bd=0,
                  highlightthickness=0, cursor="hand2",
                  padx=padx, pady=7)
    if width:
        b.configure(width=width)
    b.bind("<Enter>", lambda e: b.configure(bg=hover_bg, fg=hover_fg))
    b.bind("<Leave>", lambda e: b.configure(bg=bg, fg=fg))
    return b
