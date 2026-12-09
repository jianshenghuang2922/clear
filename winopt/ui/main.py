# -*- coding: utf-8 -*-
"""主窗口：侧边导航、页面切换、后台任务、确认弹窗、背景视频。"""
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk

from .. import auth
from .. import util
from . import theme as T
from . import pages as P
from .authdlg import PasswordDialog
from .bgvideo import BackgroundVideo
from .widgets import Stage

NAV = [
    ("概览", [
        ("overview", "系统概览", "◎"),
    ]),
    ("清理", [
        ("junk", "垃圾清理", "🧹"),
        ("appx", "预装应用", "📦"),
    ]),
    ("优化", [
        ("services", "服务优化", "⚙"),
        ("tasks", "计划任务", "⏱"),
        ("tweaks", "系统设置", "🎛"),
        ("startup", "启动项", "🚀"),
    ]),
    ("工具", [
        ("bigfiles", "大文件查找", "🔍"),
        ("tools", "高级工具", "🛠"),
    ]),
    ("记录", [
        ("rollback", "还原中心", "↩"),
        ("logs", "操作日志", "📄"),
    ]),
]

PAGE_CLASSES = {
    "overview": P.OverviewPage,
    "junk": P.JunkPage,
    "services": P.ServicesPage,
    "tasks": P.TasksPage,
    "tweaks": P.TweaksPage,
    "startup": P.StartupPage,
    "appx": P.AppxPage,
    "bigfiles": P.BigFilesPage,
    "tools": P.ToolsPage,
    "rollback": P.RollbackPage,
    "logs": P.LogsPage,
}


def _dpi_scale():
    """返回当前显示器缩放系数（1.0 = 100%）。"""
    try:
        import ctypes
        hdc = ctypes.windll.user32.GetDC(0)
        dpi = ctypes.windll.gdi32.GetDeviceCaps(hdc, 88)   # LOGPIXELSX
        ctypes.windll.user32.ReleaseDC(0, hdc)
        return max(1.0, dpi / 96.0)
    except Exception:
        return 1.0


class Ctx:
    """后台任务上下文。"""

    def __init__(self, app):
        self.app = app

    def report(self, text=None, frac=None):
        self.app.q.put(("progress", text, frac))

    def log(self, msg):
        util.log(msg)


class ConfirmDialog(tk.Toplevel):
    def __init__(self, parent, title, message, danger=False, ok_text="确定"):
        super().__init__(parent)
        self.result = False
        self.title(title)
        self.configure(bg=T.PANEL)
        self.resizable(False, False)
        self.transient(parent)

        wrap = tk.Frame(self, bg=T.PANEL)
        wrap.pack(fill="both", expand=True, padx=24, pady=22)

        head = tk.Frame(wrap, bg=T.PANEL)
        head.pack(fill="x")
        color = T.DANGER if danger else T.ACCENT
        tk.Label(head, text="⚠" if danger else "确认", bg=T.PANEL, fg=color,
                 font=T.F(13, "bold")).pack(side="left")
        tk.Label(head, text=title, bg=T.PANEL, fg=T.TEXT,
                 font=T.F(12, "bold")).pack(side="left", padx=(8, 0))

        tk.Label(wrap, text=message, bg=T.PANEL, fg=T.TEXT, font=T.F(10),
                 justify="left", anchor="w", wraplength=520).pack(
            fill="x", pady=(14, 20))

        btns = tk.Frame(wrap, bg=T.PANEL)
        btns.pack(fill="x")
        T.make_button(btns, "取消", self._cancel, kind="default").pack(
            side="right")
        T.make_button(btns, ok_text, self._ok,
                      kind="danger" if danger else "primary").pack(
            side="right", padx=(0, 10))

        self.bind("<Escape>", lambda e: self._cancel())
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.update_idletasks()
        w = self.winfo_reqwidth()
        h = self.winfo_reqheight()
        x = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - h) // 3
        self.geometry("+%d+%d" % (max(0, x), max(0, y)))
        self.grab_set()
        self.wait_window(self)

    def _ok(self):
        self.result = True
        self.destroy()

    def _cancel(self):
        self.result = False
        self.destroy()


class App(tk.Tk):
    def __init__(self, is_admin=False):
        super().__init__()
        self.is_admin = is_admin
        self.q = queue.Queue()
        self.busy = None
        self.sysinfo_cache = None
        self.pages = {}
        self.nav_buttons = {}
        self.current = None
        self.scale = _dpi_scale()
        T.set_scale(self.scale)
        self.perm_on = auth.mode_enabled()
        self.authed = (not self.perm_on) or auth.unlocked()
        self.bg = BackgroundVideo(self)
        self._last_input = time.time()
        self._focused = True

        self.title("WinOpt 系统清理与优化")
        w, h = int(1240 * self.scale), int(790 * self.scale)
        self.geometry("%dx%d" % (w, h))
        self.minsize(int(1080 * self.scale), int(660 * self.scale))
        self.configure(bg=T.BASE)
        self._apply_tk_scaling()
        T.apply_theme(self)
        self._center(w, h)

        self._build_statusbar()
        self._build_sidebar()
        self._build_content()

        util.add_log_hook(lambda line: self.q.put(("log", line, None)))
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._bind_idle_tracking()
        self.after(60, self._poll)
        self.after(300, self.bg.start)
        self.show_page("overview")

    # ------------------------------------------------------------ 空闲节流
    def _bind_idle_tracking(self):
        """记录最后一次用户操作，并跟踪窗口是否在前台。

        背景动画是持续重绘，实测空闲时能吃掉两个核。没人看的时候没必要跑满帧。
        """
        for seq in ("<Motion>", "<Button>", "<Key>", "<MouseWheel>"):
            self.bind_all(seq, self._touch, add="+")
        self.bind("<FocusIn>", lambda e: self._set_focus(True))
        self.bind("<FocusOut>", lambda e: self._set_focus(False))

    def _touch(self, _e=None):
        self._last_input = time.time()

    def _idle_seconds(self):
        """距离用户上一次真实操作过了多少秒。

        不能用 Tk 的 <Motion> 计时：背景在不停重绘，光标底下的控件一变就会
        合成 Motion 事件，空闲计时会被永久刷新，降帧永远不生效。
        GetLastInputInfo 读的是系统级最后一次键鼠输入，最准。
        """
        try:
            import ctypes
            from ctypes import wintypes

            class LASTINPUTINFO(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.UINT),
                            ("dwTime", wintypes.DWORD)]

            li = LASTINPUTINFO()
            li.cbSize = ctypes.sizeof(LASTINPUTINFO)
            if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):
                tick = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
                return max(0.0, ((tick - li.dwTime) & 0xFFFFFFFF) / 1000.0)
        except Exception:
            pass
        return time.time() - self._last_input

    def _set_focus(self, on):
        self._focused = bool(on)
        if on:
            self._last_input = time.time()

    def bg_fps_cap(self):
        """背景动画的目标帧率上限。"""
        if self.busy:
            return 8
        if not self._focused:
            return 8
        idle = self._idle_seconds()
        if idle > 8:
            return 12
        if idle > 3:
            return 20
        return 60

    def _apply_tk_scaling(self):
        """把 Tk 的「磅 → 像素」换算对齐真实 DPI。

        Tk 默认按 96 DPI（scaling=1.333）换算，在 150% 缩放的屏幕上字号会
        明显偏小、笔画发虚。这里按实际 DPI 重设，字体才会以正确的像素高度
        交给 GDI 渲染，中文字形才会清晰。
        """
        try:
            self.tk.call("tk", "scaling", self.scale * 96.0 / 72.0)
        except Exception:
            pass

    def _center(self, w, h):
        self.update_idletasks()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        w, h = min(w, sw - 40), min(h, sh - 80)
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 3)
        self.geometry("%dx%d+%d+%d" % (w, h, x, y))

    # ------------------------------------------------------------ 布局
    def _build_sidebar(self):
        side = Stage(self, self, padx=12, pady=14)
        side.configure(width=int(216 * self.scale))
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        self.side = side

        brand = tk.Frame(side, bg=T.BASE)
        tk.Label(brand, text="WinOpt", bg=T.BASE, fg="#ffffff",
                 font=T.F(16, "bold"), anchor="w").pack(fill="x")
        tk.Label(brand, text="系统清理与优化", bg=T.BASE, fg=T.SIDEBAR_TEXT,
                 font=T.F(9), anchor="w").pack(fill="x", pady=(2, 0))
        side.add(brand, pady=(0, 6))

        txt = "管理员权限" if self.is_admin else "普通权限"
        col = "#34d399" if self.is_admin else "#fbbf24"
        side.add(tk.Label(side, text="● " + txt, bg=T.BASE, fg=col,
                          font=T.F(8), anchor="w"), pady=(0, 10))

        for group, items in NAV:
            side.add(tk.Label(side, text=group, bg=T.BASE, fg="#6f7f9c",
                              font=T.F(8, "bold"), anchor="w"),
                     pady=(8, 2))
            for key, label, icon in items:
                b = tk.Button(side, text="  %s  %s" % (icon, label),
                              bg=T.CHIP, fg=T.SIDEBAR_TEXT,
                              activebackground=T.CHIP_HOVER,
                              activeforeground="#ffffff", relief="flat", bd=0,
                              highlightthickness=0, anchor="w", font=T.F(10),
                              cursor="hand2", padx=14, pady=5,
                              command=lambda k=key: self.show_page(k))
                b.key = key
                b.bind("<Enter>", lambda e, btn=b: self._hover(btn, True))
                b.bind("<Leave>", lambda e, btn=b: self._hover(btn, False))
                self.nav_buttons[key] = b
                side.add(b, pady=1)

        # 背景动画开关
        self.bg_btn = tk.Button(side, text="背景动画：开", bg=T.CHIP,
                                fg=T.SIDEBAR_TEXT, relief="flat", bd=0,
                                highlightthickness=0, anchor="w",
                                font=T.F(9), cursor="hand2", padx=14, pady=5,
                                command=self._toggle_bg)
        self.bg_btn.key = None
        self.bg_btn.bind("<Enter>",
                         lambda e: self.bg_btn.configure(bg=T.CHIP_HOVER))
        self.bg_btn.bind("<Leave>", lambda e: self.bg_btn.configure(bg=T.CHIP))
        side.add(self.bg_btn, pady=(12, 0))

        # 权限模式
        self.perm_btn = tk.Button(side, text="权限模式：关", bg=T.CHIP,
                                  fg=T.SIDEBAR_TEXT, relief="flat", bd=0,
                                  highlightthickness=0, anchor="w",
                                  font=T.F(9), cursor="hand2", padx=14, pady=5,
                                  command=self._toggle_perm)
        self.perm_btn.key = None
        self.perm_btn.bind("<Enter>",
                           lambda e: self.perm_btn.configure(bg=T.CHIP_HOVER))
        self.perm_btn.bind("<Leave>",
                           lambda e: self.perm_btn.configure(bg=T.CHIP))
        side.add(self.perm_btn, pady=(6, 0))

        self.lock_btn = tk.Button(side, text="🔓 输入口令解锁", bg=T.CHIP,
                                  fg="#8ab4ff", relief="flat", bd=0,
                                  highlightthickness=0, anchor="w",
                                  font=T.F(9), cursor="hand2", padx=14, pady=5,
                                  command=self._perm_action)
        self.lock_btn.key = None
        self.lock_btn.bind("<Enter>",
                           lambda e: self.lock_btn.configure(bg=T.CHIP_HOVER))
        self.lock_btn.bind("<Leave>",
                           lambda e: self.lock_btn.configure(bg=T.CHIP))
        side.add(self.lock_btn, pady=(2, 0))
        self._refresh_perm_ui()

    # ------------------------------------------------------------ 权限模式
    def _refresh_perm_ui(self):
        try:
            if not self.perm_on:
                self.perm_btn.configure(text="权限模式：关", fg=T.SIDEBAR_TEXT)
                self.lock_btn.configure(text="🔓 未开启", fg="#8fa0bd")
            elif self.authed:
                self.perm_btn.configure(text="权限模式：已解锁", fg="#34d399")
                self.lock_btn.configure(text="🔒 立即锁定", fg="#fbbf24")
            else:
                self.perm_btn.configure(text="权限模式：已锁定", fg="#fbbf24")
                self.lock_btn.configure(text="🔓 输入 Windows 口令", fg="#8ab4ff")
        except Exception:
            pass

    def _toggle_perm(self):
        if not self.perm_on:
            # 直接弹 Windows Hello；不可用时才回落到账户口令
            if not self.unlock("开启权限模式"):
                return
            auth.set_mode(True)
            self.perm_on = True
            self.authed = True
            self.toast("权限模式已开启：执行清理 / 优化前需要验证身份", "ok")
        else:
            if not self.confirm(
                    "关闭权限模式",
                    "关闭后执行清理 / 优化不再需要口令。\n\n"
                    "下次重新开启时，输一次 Windows 口令即可。",
                    ok_text="关闭"):
                return
            auth.set_mode(False)
            self.perm_on = False
            self.authed = True
            self.toast("权限模式已关闭", "info")
        util.log("权限模式：%s" % ("开" if self.perm_on else "关"))
        self._refresh_perm_ui()

    # ------------------------------------------------------------ 身份验证
    def _bring_to_front(self):
        """把主窗口提到前台。

        UserConsentVerifier 只在调用进程拥有前台窗口时才真正弹窗，
        lift()/topmost 在 Windows 看来不算前台。
        """
        try:
            import ctypes
            hwnd = int(self.winfo_id())
            top = ctypes.windll.user32.GetAncestor(hwnd, 2)   # GA_ROOT
            target = top or hwnd
            ctypes.windll.user32.ShowWindow(target, 9)        # SW_RESTORE
            ctypes.windll.user32.BringWindowToTop(target)
            ctypes.windll.user32.SetForegroundWindow(target)
        except Exception:
            pass
        try:
            self.lift()
            self.focus_force()
        except Exception:
            pass

    def _hello_verify(self, action=None):
        """直接弹 Windows Hello，返回是否通过。阻塞到用户操作完。"""
        reason = "WinOpt 需要验证身份" + ("：%s" % action if action else "")
        self.toast("请完成 Windows Hello 验证…", "info")
        self._bring_to_front()
        box = {}
        threading.Thread(
            target=lambda: box.setdefault("ok", auth.verify_hello(reason)),
            daemon=True).start()
        var = tk.IntVar(value=0)

        def poll():
            if "ok" in box:
                var.set(1)
            else:
                self.after(120, poll)

        self.after(120, poll)
        self.after(20000, lambda: var.set(1))     # 兜底，别把界面卡死
        try:
            self.wait_variable(var)
        except Exception:
            pass
        return bool(box.get("ok"))

    def _is_foreground(self):
        """当前进程是否真的持有前台窗口。

        UserConsentVerifier 只给前台进程弹窗；不是前台时它会一直挂着不返回，
        用户就只看到"请完成验证"然后干等。这种情况下直接走口令，别试 Hello。
        """
        try:
            import ctypes
            hwnd = int(self.winfo_id())
            top = ctypes.windll.user32.GetAncestor(hwnd, 2) or hwnd
            return ctypes.windll.user32.GetForegroundWindow() == top
        except Exception:
            return True

    def unlock(self, action=None):
        """验证身份。Hello 可用就直接弹 Hello，否则（或失败）回落到账户口令。"""
        if auth.hello_available() and self._is_foreground() \
                and self._hello_verify(action):
            auth.mark_unlocked()
            self.authed = True
            self._refresh_perm_ui()
            return True
        # Hello 不可用 / 不在前台 / 用户取消 —— 给一次账户口令的机会
        dlg = PasswordDialog(self, "输入 Windows 账户口令", action=action)
        if dlg.result:
            self.authed = True
            self._refresh_perm_ui()
            return True
        return False

    def _perm_action(self):
        if not self.perm_on:
            return
        if self.authed:
            if not self.confirm("立即锁定",
                                "锁定后，执行清理 / 优化前需要重新验证身份。\n\n"
                                "只读的扫描、查看、日志不受影响。",
                                ok_text="锁定"):
                return
            auth.lock()
            self.authed = False
            self.toast("已锁定：执行清理 / 优化需要重新验证", "warn")
        else:
            if self.unlock("解锁权限模式"):
                self.toast("已解锁", "ok")
        self._refresh_perm_ui()

    def require_auth(self, action="该操作"):
        """执行破坏性操作前的守卫。返回 True 表示可以继续。"""
        if not self.perm_on or self.authed:
            return True
        if self.unlock(action):
            return True
        self.toast("权限模式未解锁，已取消：%s" % action, "warn")
        return False

    def _toggle_bg(self):
        on = not self.bg.enabled
        self.bg.set_enabled(on)
        self.bg_btn.configure(text="背景动画：%s" % ("开" if on else "关"))

    def _hover(self, btn, entering):
        if getattr(btn, "key", None) == self.current:
            return
        btn.configure(bg=T.CHIP_HOVER if entering else T.CHIP)

    def _build_content(self):
        self.content = tk.Frame(self, bg=T.BASE)
        self.content.pack(side="left", fill="both", expand=True)

    def _build_statusbar(self):
        bar = tk.Frame(self, bg="#0d1322", height=int(38 * self.scale),
                       highlightbackground="#222c42", highlightthickness=1)
        bar.pack(side="bottom", fill="x")
        bar.pack_propagate(False)
        self.status = tk.Label(bar, text="就绪", bg="#0d1322",
                               fg=T.ON_VIDEO_SUB, font=T.F(9), anchor="w")
        self.status.pack(side="left", padx=16)
        self.progress = ttk.Progressbar(bar, mode="determinate",
                                        length=int(260 * self.scale),
                                        maximum=100)
        self.progress.pack(side="right", padx=16)
        self.toast_label = tk.Label(bar, text="", bg="#0d1322", fg="#34d399",
                                    font=T.F(9), anchor="e")
        self.toast_label.pack(side="right", padx=10)

    # ------------------------------------------------------------ 导航
    def show_page(self, key):
        if key not in PAGE_CLASSES:
            return
        if self.current:
            self.pages[self.current].pack_forget()
        if key not in self.pages:
            self.pages[key] = PAGE_CLASSES[key](self, self.content)
        self.pages[key].pack(fill="both", expand=True)
        self.current = key
        for k, b in self.nav_buttons.items():
            active = (k == key)
            b.configure(bg=T.SIDEBAR_ACTIVE if active else T.CHIP,
                        fg="#ffffff" if active else T.SIDEBAR_TEXT)
        try:
            self.pages[key].on_show()
        except Exception as e:
            util.log("页面刷新失败: %s" % e, "ERROR")

    # ------------------------------------------------------------ 任务
    def run_task(self, title, fn, on_done=None):
        if self.busy:
            self.toast("正在执行：%s，请稍候" % self.busy, "warn")
            return
        self.busy = title
        self.progress.configure(mode="determinate", value=0)
        self.status.configure(text="正在执行：%s" % title, fg="#8ab4ff")
        ctx = Ctx(self)

        def worker():
            try:
                res = fn(ctx)
                self.q.put(("done", on_done, res))
            except Exception as e:
                import traceback
                util.log("任务 [%s] 异常: %s" % (title, traceback.format_exc()),
                         "ERROR")
                self.q.put(("error", on_done, str(e)))

        threading.Thread(target=worker, daemon=True).start()

    def _poll(self):
        try:
            while True:
                kind, a, b = self.q.get_nowait()
                if kind == "progress":
                    text, frac = a, b
                    if text:
                        self.status.configure(text="正在执行：%s" % text)
                    if frac is not None:
                        self.progress.configure(mode="determinate",
                                                value=frac * 100)
                    else:
                        self.progress.configure(mode="indeterminate")
                        self.progress.start(12)
                elif kind == "log":
                    pass
                elif kind == "done":
                    self._finish(a, b, None)
                elif kind == "error":
                    self._finish(a, None, b)
        except queue.Empty:
            pass
        self.after(60, self._poll)

    def _finish(self, cb, res, err):
        self.busy = None
        try:
            self.progress.stop()
        except Exception:
            pass
        self.progress.configure(mode="determinate", value=0)
        if err:
            self.status.configure(text="执行出错：%s" % err, fg=T.DANGER)
            self.toast("执行出错：%s" % err, "danger")
            if cb:
                try:
                    cb(None)
                except Exception:
                    pass
            return
        self.status.configure(text="就绪", fg=T.ON_VIDEO_SUB)
        if cb:
            try:
                cb(res)
            except Exception as e:
                import traceback
                util.log("回调异常: %s" % traceback.format_exc(), "ERROR")
                self.toast("界面更新出错：%s" % e, "danger")

    # ------------------------------------------------------------ 交互
    def confirm(self, title, message, danger=False, ok_text="确定"):
        return ConfirmDialog(self, title, message, danger, ok_text).result

    def toast(self, msg, level="ok"):
        color = {"ok": "#34d399", "warn": "#fbbf24", "danger": "#f87171",
                 "info": "#8ab4ff"}.get(level, T.ON_VIDEO_SUB)
        self.toast_label.configure(text=msg, fg=color)
        self.after(8000, lambda: self.toast_label.configure(text=""))

    def _on_close(self):
        if self.busy:
            if not ConfirmDialog(self, "退出",
                                 "任务「%s」还在执行，现在退出会中断操作。\n\n"
                                 "确定退出？" % self.busy, danger=True).result:
                return
        self.bg.stop()
        self.destroy()
