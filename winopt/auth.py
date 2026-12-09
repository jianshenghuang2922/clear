# -*- coding: utf-8 -*-
"""权限模式：用 Windows 账户口令解锁。

**不保存任何口令。** 校验直接调用 advapi32!LogonUserW —— 和登录 Windows 用的是
同一套凭据，所以你不用额外记一个密码，改 Windows 密码它也自动跟着变。

「已解锁」状态记在 data/perm.json，只是免重复输入的便捷标记，不是安全边界：
能改这个文件的人本来就能直接改程序。
"""
import ctypes
import hashlib
import json
import os
import time
from ctypes import wintypes

from . import util

advapi = ctypes.WinDLL("advapi32", use_last_error=True)
secur32 = ctypes.WinDLL("secur32", use_last_error=True)
kernel = ctypes.WinDLL("kernel32", use_last_error=True)

LOGON32_LOGON_INTERACTIVE = 2
LOGON32_LOGON_NETWORK = 3
LOGON32_PROVIDER_DEFAULT = 0

ERR_LOGON_FAILURE = 1326
ERR_NO_SUCH_USER = 1317
ERR_ACCOUNT_RESTRICTION = 1327

advapi.LogonUserW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR,
                              wintypes.LPCWSTR, wintypes.DWORD,
                              wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
advapi.LogonUserW.restype = wintypes.BOOL
advapi.GetUserNameW.argtypes = [wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
advapi.GetUserNameW.restype = wintypes.BOOL
secur32.GetUserNameExW.argtypes = [wintypes.DWORD, wintypes.LPWSTR,
                                   ctypes.POINTER(wintypes.DWORD)]
secur32.GetUserNameExW.restype = wintypes.BOOL
kernel.CloseHandle.argtypes = [wintypes.HANDLE]
kernel.CloseHandle.restype = wintypes.BOOL

_SALT = b"winopt-perm-v1"
TOKEN_KEY = "token"


# ---------------------------------------------------------------- 账户
def current_account():
    """返回 (域, 用户名)。MS 账户关联的本地账户，域就是计算机名。"""
    buf = ctypes.create_unicode_buffer(256)
    n = wintypes.DWORD(256)
    try:
        if secur32.GetUserNameExW(2, buf, ctypes.byref(n)) and "\\" in buf.value:
            dom, usr = buf.value.split("\\", 1)
            return dom, usr
    except Exception:
        pass
    buf2 = ctypes.create_unicode_buffer(256)
    n2 = wintypes.DWORD(256)
    try:
        advapi.GetUserNameW(buf2, ctypes.byref(n2))
    except Exception:
        pass
    return None, buf2.value


def account_label():
    dom, usr = current_account()
    return ("%s\\%s" % (dom, usr)) if dom else usr


def verify_windows(password):
    """校验 Windows 账户口令。成功返回 True。"""
    password = password or ""
    if not password:
        return False
    dom, usr = current_account()
    if not usr:
        return False
    # INTERACTIVE 是正常登录方式；部分账户策略只允许 NETWORK，兜底再试一次
    for logon_type in (LOGON32_LOGON_INTERACTIVE, LOGON32_LOGON_NETWORK):
        ctypes.set_last_error(0)
        token = wintypes.HANDLE()
        ok = advapi.LogonUserW(usr, dom, password, logon_type,
                               LOGON32_PROVIDER_DEFAULT, ctypes.byref(token))
        if ok:
            try:
                kernel.CloseHandle(token)
            except Exception:
                pass
            util.log("权限模式：Windows 凭据校验通过（%s）" % account_label())
            return True
        if ctypes.get_last_error() == ERR_NO_SUCH_USER:
            break
    util.log("权限模式：Windows 凭据校验失败（错误码 %d）"
             % ctypes.get_last_error(), "WARN")
    return False


# ---------------------------------------------------------------- 存储
def _path():
    return os.path.join(util.DATA_DIR, "perm.json")


def _read():
    try:
        with open(_path(), "r", encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception:
        return {}


def _write(data):
    try:
        os.makedirs(util.DATA_DIR, exist_ok=True)
        tmp = _path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, _path())
        return True
    except Exception as e:
        util.log("写入 perm.json 失败：%s" % e, "ERROR")
        return False


def _machine_key():
    guid = ""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SOFTWARE\Microsoft\Cryptography") as k:
            guid = str(winreg.QueryValueEx(k, "MachineGuid")[0])
    except Exception:
        pass
    dom, usr = current_account()
    raw = ("%s|%s|%s" % (guid, dom, usr)).encode("utf-8", "ignore")
    return hashlib.sha256(raw + _SALT).hexdigest()


# ---------------------------------------------------------------- 状态
def mode_enabled():
    return bool(_read().get("mode"))


def set_mode(on):
    d = _read()
    d["mode"] = bool(on)
    if not on:
        d.pop(TOKEN_KEY, None)
    return _write(d)


def unlocked():
    return _read().get(TOKEN_KEY) == _machine_key()


def mark_unlocked():
    d = _read()
    d[TOKEN_KEY] = _machine_key()
    d["at"] = int(time.time())
    d["account"] = account_label()
    return _write(d)


def lock():
    d = _read()
    d.pop(TOKEN_KEY, None)
    return _write(d)


def is_locked():
    return mode_enabled() and not unlocked()


# ---------------------------------------------------------------- Windows Hello
_HELLO = None          # None = 还没检测过


def hello_available():
    """Windows Hello（PIN / 指纹 / 人脸）是否可用。结果缓存。"""
    global _HELLO
    if _HELLO is not None:
        return _HELLO
    try:
        import asyncio
        from winrt.windows.security.credentials.ui import (
            UserConsentVerifier, UserConsentVerifierAvailability as Avail)

        async def check():
            return await UserConsentVerifier.check_availability_async()

        res = asyncio.run(check())
        _HELLO = (int(res) == int(Avail.AVAILABLE))
    except Exception as e:
        util.log("Windows Hello 不可用（将回落到账户口令）：%s" % e)
        _HELLO = False
    return _HELLO


def verify_hello(reason="WinOpt 需要验证你的身份"):
    """弹出 Windows Hello 验证。返回 True 表示通过。

    这个调用会阻塞到用户操作完，**必须在后台线程里跑**，否则界面会假死。
    """
    try:
        import asyncio
        from winrt.windows.security.credentials.ui import (
            UserConsentVerifier, UserConsentVerificationResult as R)

        async def run():
            return await UserConsentVerifier.request_verification_async(reason)

        res = asyncio.run(run())
        ok = (int(res) == int(R.VERIFIED))
        util.log("权限模式：Windows Hello %s" % ("通过" if ok else "未通过"))
        return ok
    except Exception as e:
        util.log("Windows Hello 调用失败：%s" % e, "WARN")
        return False
