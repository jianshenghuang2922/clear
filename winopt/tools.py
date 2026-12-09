# -*- coding: utf-8 -*-
"""高级工具：修复、整理、网络、还原点、大文件扫描。"""
import os
import time

from . import util, rollback


# --------------------------------------------------------------- 修复类
def sfc_scan(progress=None):
    if progress:
        progress("SFC 系统文件扫描中（约 5~15 分钟）")
    rc, out, err = util.run(["sfc", "/scannow"], timeout=3600)
    ok = rc == 0 and "did not find any integrity violations" in out.lower() \
        or "未发现任何完整性冲突" in out
    if "successfully repaired" in out.lower() or "成功修复" in out:
        return True, "发现并修复了损坏的系统文件，建议重启"
    if ok:
        return True, "系统文件完整，无需修复"
    return False, (out or err)[-400:] or "SFC 执行失败"


def dism_restore_health(progress=None):
    if progress:
        progress("DISM 映像修复中（需联网，约 10~30 分钟）")
    rc, out, err = util.run(["dism", "/Online", "/Cleanup-Image",
                             "/RestoreHealth"], timeout=3600)
    if rc == 0:
        return True, "映像修复完成"
    return False, (err or out)[-400:] or "DISM 失败"


def chkdsk_scan(drive="C:", progress=None):
    if progress:
        progress("检查 %s 磁盘错误（只读扫描）" % drive)
    rc, out, err = util.run(["chkdsk", drive, "/scan", "/perf"], timeout=3600)
    if rc == 0:
        return True, "%s 未发现文件系统错误" % drive
    if rc == 3:
        return False, "%s 发现错误，需要重启后修复" % drive
    return False, (out or err)[-400:] or "检查失败"


# --------------------------------------------------------------- 磁盘
def optimize_drive(letter, progress=None):
    """SSD 执行 TRIM，HDD 执行碎片整理。"""
    from . import sysinfo
    media = sysinfo.disk_media()
    # 简化：统一使用 /O（对 SSD 等价于 TRIM，对 HDD 为碎片整理）
    if progress:
        progress("优化 %s: 盘（可能需要较长时间）" % letter)
    rc, out, err = util.run(["defrag", "%s:" % letter, "/O"], timeout=3600)
    if rc == 0:
        return True, "%s: 盘优化完成" % letter
    return False, (out or err)[-400:] or "优化失败"


def disk_health_report(progress=None):
    from . import sysinfo
    if progress:
        progress("读取磁盘健康状态")
    return True, sysinfo.disk_health()


# --------------------------------------------------------------- 网络
def flush_dns(progress=None):
    rc, out, _ = util.run(["ipconfig", "/flushdns"], timeout=60)
    return (rc == 0), ("DNS 缓存已清空" if rc == 0 else "执行失败")


def reset_network(progress=None):
    """重置 Winsock 与 IP 协议栈，需重启生效。"""
    if progress:
        progress("重置 Winsock")
    util.run(["netsh", "winsock", "reset"], timeout=180)
    if progress:
        progress("重置 IP 协议栈")
    util.run(["netsh", "int", "ip", "reset"], timeout=180)
    if progress:
        progress("重置防火墙策略")
    util.run(["netsh", "advfirewall", "reset"], timeout=180)
    return True, "网络栈已重置，重启电脑后生效"


def clear_clipboard(progress=None):
    try:
        import ctypes
        if ctypes.windll.user32.OpenClipboard(None):
            ctypes.windll.user32.EmptyClipboard()
            ctypes.windll.user32.CloseClipboard()
            return True, "剪贴板已清空"
    except Exception:
        pass
    util.run(["cmd", "/c", "echo off | clip"], timeout=30)
    return True, "剪贴板已清空"


# --------------------------------------------------------------- 还原点
def create_restore_point(desc="WinOpt 优化前备份", progress=None):
    if progress:
        progress("创建系统还原点（约 1~3 分钟）")
    util.run_ps("Enable-ComputerRestore -Drive 'C:\\'", timeout=120)
    rc, out, err = util.run_ps(
        "Checkpoint-Computer -Description '%s' -RestorePointType "
        "'MODIFY_SETTINGS'" % desc, timeout=900)
    if rc == 0 and not err:
        return True, "系统还原点已创建：%s" % desc
    return False, (err or out)[-300:] or "创建失败（系统保护可能未启用）"


# --------------------------------------------------------------- 大文件
SKIP_DIRS = {
    r"c:\windows\winsxs", r"c:\windows\system32", r"c:\$recycle.bin",
    r"c:\system volume information", r"c:\windows\assembly",
}


def find_big_files(root="C:\\", min_mb=200, limit=200, progress=None,
                   deadline=None):
    """只读扫描：找出超大文件。返回 [(path, size, mtime)]。"""
    min_bytes = min_mb * 1024 * 1024
    found = []
    root = os.path.abspath(root)
    stack = [root]
    while stack:
        d = stack.pop()
        if deadline and time.time() > deadline:
            break
        try:
            with os.scandir(d) as it:
                for e in it:
                    try:
                        if e.is_symlink():
                            continue
                        if e.is_dir(follow_symlinks=False):
                            if util.norm(e.path) not in SKIP_DIRS:
                                stack.append(e.path)
                            continue
                        st = e.stat(follow_symlinks=False)
                        if st.st_size >= min_bytes:
                            found.append((e.path, st.st_size, st.st_mtime))
                    except OSError:
                        continue
        except OSError:
            continue
        if progress and len(found) % 20 == 0:
            progress("已发现 %d 个大文件…" % len(found))
        if len(found) > limit * 20:
            break
    found.sort(key=lambda x: x[1], reverse=True)
    return found[:limit]


def open_in_explorer(path):
    """在资源管理器中定位并选中文件。"""
    try:
        if os.path.isfile(path):
            # explorer /select, 会打开父目录并高亮这个文件
            # （explorer 即使成功也常返回非 0，所以不看返回码）
            import subprocess
            subprocess.Popen('explorer /select,"%s"' % path)
            return True
        os.startfile(path)
        return True
    except Exception:
        return False
