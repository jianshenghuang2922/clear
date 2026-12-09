# -*- coding: utf-8 -*-
"""管理员权限检测与自我提权。"""
import ctypes
import os
import sys

from . import util


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin():
    """用 UAC 重新以管理员身份启动自身。"""
    try:
        exe = sys.executable
        # pythonw 启动时不弹黑框
        if exe.lower().endswith("python.exe"):
            w = exe[:-len("python.exe")] + "pythonw.exe"
            if os.path.exists(w):
                exe = w
        script = os.path.abspath(sys.argv[0])
        params = '"%s"' % script
        if len(sys.argv) > 1:
            params += " " + " ".join('"%s"' % a for a in sys.argv[1:])
        ret = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", exe, params, os.path.dirname(script), 1)
        return ret > 32
    except Exception as e:
        util.log("提权失败: %s" % e, "ERROR")
        return False
