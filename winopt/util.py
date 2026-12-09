# -*- coding: utf-8 -*-
"""通用工具：日志、命令执行、路径安全检查。"""
import os
import sys
import time
import shutil
import subprocess
import threading
import datetime

APP_NAME = "WinOpt"


def _base_dir():
    """项目根目录。打包成 exe 后，日志与回滚记录必须写在 exe 同级目录，
    否则会落到 PyInstaller 的临时解压目录里，重启就丢。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


BASE_DIR = _base_dir()
DATA_DIR = os.path.join(BASE_DIR, "data")
LOG_FILE = os.path.join(DATA_DIR, "winopt.log")
ROLLBACK_FILE = os.path.join(DATA_DIR, "rollback.json")

_lock = threading.Lock()
_log_hooks = []          # GUI 日志回调


def ensure_dirs():
    os.makedirs(DATA_DIR, exist_ok=True)


def add_log_hook(fn):
    _log_hooks.append(fn)


def log(msg, level="INFO"):
    line = "[%s] [%s] %s" % (
        datetime.datetime.now().strftime("%H:%M:%S"), level, msg)
    with _lock:
        try:
            ensure_dirs()
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass
        for fn in list(_log_hooks):
            try:
                fn(line)
            except Exception:
                pass


def human_size(n):
    if n is None:
        return "-"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024.0 or unit == "TB":
            if unit == "B":
                return "%d B" % int(n)
            return "%.2f %s" % (n, unit)
        n /= 1024.0
    return "%.2f TB" % n


def _decode(b):
    if b is None:
        return ""
    for enc in ("utf-8", "gbk", "latin-1"):
        try:
            return b.decode(enc)
        except Exception:
            continue
    return b.decode("utf-8", "ignore")


CREATE_NO_WINDOW = 0x08000000


def run(cmd, timeout=600, cwd=None):
    """执行命令，返回 (returncode, stdout, stderr)。"""
    try:
        p = subprocess.run(
            cmd, capture_output=True, timeout=timeout, cwd=cwd,
            creationflags=CREATE_NO_WINDOW)
        return p.returncode, _decode(p.stdout).strip(), _decode(p.stderr).strip()
    except subprocess.TimeoutExpired:
        return -1, "", "timeout"
    except FileNotFoundError as e:
        return -2, "", str(e)
    except Exception as e:
        return -3, "", str(e)


def run_ps(script, timeout=600):
    """执行 PowerShell 脚本。"""
    return run(["powershell", "-NoProfile", "-NonInteractive",
                "-ExecutionPolicy", "Bypass", "-Command", script],
               timeout=timeout)


def run_ps_json(script, timeout=300):
    """执行 PowerShell 并解析 JSON 输出。"""
    import json
    rc, out, err = run_ps(
        "$ErrorActionPreference='SilentlyContinue';" + script +
        " | ConvertTo-Json -Depth 4 -Compress", timeout=timeout)
    if not out:
        return None
    try:
        return json.loads(out)
    except Exception:
        # 多行输出时取最后一行 JSON
        for line in reversed(out.splitlines()):
            line = line.strip()
            if line.startswith("[") or line.startswith("{"):
                try:
                    return json.loads(line)
                except Exception:
                    continue
        return None


# ---------------------------------------------------------------- 路径安全

FORBIDDEN_ROOTS = {
    "c:\\windows", "c:\\windows\\system32", "c:\\windows\\syswow64",
    "c:\\program files", "c:\\program files (x86)", "c:\\programdata",
    "c:\\users", "c:\\", "d:\\", "e:\\", "f:\\",
    "c:\\boot", "c:\\recovery", "c:\\efi", "c:\\$recycle.bin",
}

# 用户个人目录：无论如何都不允许被清理工具触碰
SENSITIVE_SEGMENTS = {"desktop", "documents", "downloads", "pictures",
                      "videos", "music", "onedrive", "contacts", "favorites"}

# 由 junk 模块在导入时注册：只有明确声明过的路径才允许清理
ALLOWED_PATTERNS = []


def register_cleanup_patterns(patterns):
    """注册允许清理的路径模式（由 junk.ITEMS 派生）。"""
    import fnmatch
    seen = set()
    for pat in patterns:
        p = os.path.expandvars(pat)
        n = norm(p)
        if n in seen:
            continue
        seen.add(n)
        ALLOWED_PATTERNS.append(n)


def norm(p):
    return os.path.normcase(os.path.abspath(p))


def is_safe_cleanup_target(path):
    """清理目标必须精确匹配已注册的清理路径，绝不能是盘根、系统目录或个人目录。"""
    import fnmatch
    if not path:
        return False
    ap = os.path.abspath(path)
    if len(ap) <= 3:                       # 例如 C:\
        return False
    p = norm(ap)
    if p in FORBIDDEN_ROOTS:
        return False
    parts = [x for x in p.split(os.sep) if x]
    # 任何包含个人敏感目录段的路径一律拒绝
    if len(parts) > 3 and parts[1] == "users":
        if any(seg in SENSITIVE_SEGMENTS for seg in parts[3:]):
            return False
    if not ALLOWED_PATTERNS:
        return False
    return any(fnmatch.fnmatch(p, pat) for pat in ALLOWED_PATTERNS)


def dir_size(path, max_files=2_000_000):
    """统计目录大小（不跟随符号链接）。返回 (bytes, files, ok)。

    用 os.scandir 而不是 os.walk + os.path.getsize：Windows 上 scandir 的
    DirEntry 会缓存目录枚举时带回的文件大小，省掉每个文件一次 stat 系统调用。
    实测回收站 42 万个文件：11.2 秒 → 3.6 秒。
    """
    total = 0
    count = 0
    stack = [path]
    try:
        while stack:
            cur = stack.pop()
            try:
                with os.scandir(cur) as it:
                    for e in it:
                        try:
                            if e.is_dir(follow_symlinks=False):
                                stack.append(e.path)
                            elif e.is_file(follow_symlinks=False):
                                total += e.stat(follow_symlinks=False).st_size
                                count += 1
                        except OSError:
                            continue
                        if count >= max_files:
                            return total, count, False
            except OSError:
                continue
    except Exception:
        return total, count, False
    return total, count, True


def safe_remove_tree(path):
    """删除目录内容（保留目录本身）。返回 (freed_bytes, removed, failed)。"""
    if not is_safe_cleanup_target(path):
        log("拒绝清理非白名单路径: %s" % path, "WARN")
        return 0, 0, 1
    freed = removed = failed = 0
    try:
        entries = list(os.scandir(path))
    except Exception:
        return 0, 0, 1
    for e in entries:
        try:
            if e.is_dir(follow_symlinks=False):
                sz, _, _ = dir_size(e.path)
                shutil.rmtree(e.path, ignore_errors=False)
                freed += sz
                removed += 1
            else:
                try:
                    sz = e.stat(follow_symlinks=False).st_size
                except OSError:
                    sz = 0
                os.remove(e.path)
                freed += sz
                removed += 1
        except PermissionError:
            failed += 1
        except OSError:
            # 占用中的文件：尝试去只读属性再删
            try:
                os.chmod(e.path, 0o700)
                if os.path.isdir(e.path):
                    shutil.rmtree(e.path, ignore_errors=True)
                else:
                    os.remove(e.path)
                removed += 1
            except Exception:
                failed += 1
    return freed, removed, failed


def safe_remove_file(path):
    if not is_safe_cleanup_target(path):
        return 0, 0, 1
    try:
        sz = os.path.getsize(path)
    except OSError:
        sz = 0
    try:
        os.remove(path)
        return sz, 1, 0
    except Exception:
        return 0, 0, 1


def kill_explorer():
    run(["taskkill", "/f", "/im", "explorer.exe"], timeout=30)


def start_explorer():
    try:
        subprocess.Popen(["explorer.exe"],
                         creationflags=CREATE_NO_WINDOW)
    except Exception:
        pass
