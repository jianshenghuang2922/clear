# -*- coding: utf-8 -*-
"""权限模式对话框：优先 Windows Hello，其次 Windows 账户口令。"""
import threading
import time
import tkinter as tk

from .. import auth
from . import theme as T


def _raise_to_front(win):
    """把窗口提到前台。

    UserConsentVerifier 只有在调用进程拥有前台窗口时才会真正弹窗，
    光靠 lift()/topmost 只是视觉上置顶，Windows 不认。
    """
    try:
        import ctypes
        hwnd = int(win.winfo_id())
        top = ctypes.windll.user32.GetAncestor(hwnd, 2)      # GA_ROOT
        target = top or hwnd
        ctypes.windll.user32.ShowWindow(target, 9)          # SW_RESTORE
        ctypes.windll.user32.BringWindowToTop(target)
        ctypes.windll.user32.SetForegroundWindow(target)
    except Exception:
        pass
    try:
        win.lift()
        win.focus_force()
    except Exception:
        pass


class PasswordDialog(tk.Toplevel):
    """解锁权限模式。

    Windows Hello 可用时打开即弹 Hello；取消或失败后仍可用账户口令兜底。
    两种方式都不保存任何凭据。
    """

    def __init__(self, parent, title=None, action=None):
        super().__init__(parent)
        self.result = False
        self._busy = False
        self._hello_t0 = 0.0
        self._hello_gen = 0
        self._hello_ok = auth.hello_available()
        self.title(title or "权限模式")
        self.configure(bg=T.PANEL)
        self.resizable(False, False)
        self.transient(parent)

        wrap = tk.Frame(self, bg=T.PANEL)
        wrap.pack(fill="both", expand=True, padx=28, pady=24)

        tk.Label(wrap, text="🔒", bg=T.PANEL, fg=T.ACCENT,
                 font=T.F(20)).pack(anchor="w")
        tk.Label(wrap, text="解锁权限模式", bg=T.PANEL, fg=T.TEXT,
                 font=T.F(13, "bold")).pack(anchor="w", pady=(6, 0))

        tip = "校验通过后本次会话不再询问，口令不会被保存。"
        if action:
            tip = "即将执行：%s\n\n%s" % (action, tip)
        tk.Label(wrap, text=tip, bg=T.PANEL, fg=T.SUB, font=T.F(9),
                 justify="left", anchor="w").pack(fill="x", pady=(6, 14))

        # ---- Windows Hello
        self.hello_btn = None
        if self._hello_ok:
            self.hello_btn = T.make_button(
                wrap, "🔐  用 Windows Hello 验证", self._start_hello)
            self.hello_btn.pack(fill="x", ipady=4)
            tk.Label(wrap, text="支持 PIN、指纹、人脸", bg=T.PANEL, fg=T.FAINT,
                     font=T.F(8)).pack(anchor="w", pady=(4, 14))
            tk.Label(wrap, text="————  或输入账户口令  ————", bg=T.PANEL,
                     fg=T.FAINT, font=T.F(8)).pack(pady=(0, 12))

        # ---- 账户口令
        tk.Label(wrap, text="账户  %s" % auth.account_label(), bg=T.PANEL,
                 fg=T.SUB, font=T.F(9), anchor="w").pack(fill="x")
        self.entry = tk.Entry(wrap, show="●", font=T.F(12), bg="#f4f6fa",
                              fg=T.TEXT, relief="flat", bd=0,
                              highlightthickness=1,
                              highlightbackground="#d7dde8",
                              highlightcolor=T.ACCENT,
                              insertbackground=T.TEXT)
        self.entry.pack(fill="x", ipady=7, pady=(4, 10))

        self.err = tk.Label(wrap, text="", bg=T.PANEL, fg=T.DANGER,
                            font=T.F(9), anchor="w")
        self.err.pack(fill="x", pady=(0, 10))

        btns = tk.Frame(wrap, bg=T.PANEL)
        btns.pack(fill="x")
        self.cancel_btn = T.make_button(btns, "取消", self._cancel,
                                        kind="default")
        self.cancel_btn.pack(side="right")
        self.ok_btn = T.make_button(btns, "解锁", self._ok)
        self.ok_btn.pack(side="right", padx=(0, 10))

        self.bind("<Return>", lambda e: self._ok())
        self.bind("<Escape>", lambda e: self._cancel())
        self.protocol("WM_DELETE_WINDOW", self._cancel)

        self.update_idletasks()
        w = max(480, self.winfo_reqwidth())
        h = self.winfo_reqheight()
        x = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - h) // 3
        self.geometry("%dx%d+%d+%d" % (w, h, max(0, x), max(0, y)))
        self.grab_set()
        if self._hello_ok:
            self.after(120, self._start_hello)
        else:
            self.entry.focus_set()
        self.wait_window(self)

    # ------------------------------------------------------------ Hello
    def _start_hello(self):
        if self._busy or not self._hello_ok:
            return
        self._busy = True
        self._hello_t0 = time.time()
        self._hello_gen += 1
        gen = self._hello_gen
        self.err.configure(text="等待 Windows Hello 验证…（也可直接输入口令）",
                           fg=T.SUB)
        if self.hello_btn:
            self.hello_btn.configure(state="disabled")
        # UserConsentVerifier 要求调用方是前台窗口，否则弹窗可能根本不出现
        _raise_to_front(self)
        box = {}

        def worker():
            box["ok"] = auth.verify_hello("WinOpt 需要验证身份以解锁权限模式")

        threading.Thread(target=worker, daemon=True).start()

        def poll():
            if not self.winfo_exists() or gen != self._hello_gen:
                return
            if "ok" in box:
                self._busy = False
                if self.hello_btn:
                    self.hello_btn.configure(state="normal")
                if box["ok"]:
                    self.result = True
                    self.destroy()
                else:
                    self.err.configure(
                        text="Windows Hello 未通过，可改用账户口令", fg=T.CAUTION)
                    self.entry.focus_set()
                return
            # broker 在某些前台状态下会一直挂着不弹窗，别把用户锁死在等待里
            if self._busy and time.time() - self._hello_t0 > 30:
                self._busy = False
                self._hello_gen += 1          # 作废这一轮，迟到的结果直接丢弃
                if self.hello_btn:
                    self.hello_btn.configure(state="normal")
                self.err.configure(
                    text="Windows Hello 没有响应，请改用账户口令", fg=T.CAUTION)
                self.entry.focus_set()
                return
            self.after(150, poll)

        self.after(150, poll)

    # ------------------------------------------------------------ 口令
    def _ok(self):
        # 不因为 Hello 还在等待就锁住口令输入——两条路并行，谁先通过算谁
        pw = self.entry.get()
        if not pw:
            self.err.configure(text="请输入账户口令", fg=T.DANGER)
            return
        self.err.configure(text="正在校验…", fg=T.SUB)
        self.update_idletasks()
        if auth.verify_windows(pw):
            auth.mark_unlocked()
            self._hello_gen += 1              # 作废还在等待的 Hello
            self.result = True
            self.destroy()
            return
        self.err.configure(text="口令不正确", fg=T.DANGER)
        self.entry.delete(0, "end")
        self.entry.focus_set()

    def _cancel(self):
        self.result = False
        self.destroy()
