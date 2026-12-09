# -*- coding: utf-8 -*-
"""系统信息采集。"""
import ctypes
import ctypes.wintypes as wt
import os
import platform
import time

from . import util, optimize


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wt.DWORD), ("dwMemoryLoad", wt.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def memory():
    m = MEMORYSTATUSEX()
    m.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    return dict(total=m.ullTotalPhys, avail=m.ullAvailPhys,
                load=m.dwMemoryLoad)


def uptime_seconds():
    try:
        ms = ctypes.windll.kernel32.GetTickCount64()
        return ms / 1000.0
    except Exception:
        return 0


def cpu_name():
    v, _ = optimize.reg_get(
        "HKLM", r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
        "ProcessorNameString")
    return v or platform.processor() or "未知"


def os_name():
    key = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
    v, _ = optimize.reg_get("HKLM", key, "ProductName")
    build, _ = optimize.reg_get("HKLM", key, "CurrentBuild")
    ubr, _ = optimize.reg_get("HKLM", key, "UBR")
    try:
        b = int(build or 0)
    except ValueError:
        b = 0
    name = v or "Windows"
    # 注册表里 Win11 仍写着 Windows 10，按内部版本号纠正
    if b >= 22000 and "Windows 10" in name:
        name = name.replace("Windows 10", "Windows 11")
    return "%s（内部版本 %s.%s）" % (name, build or "?", ubr or "0")


def drives():
    out = []
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    for i, letter in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
        if not (mask >> i) & 1:
            continue
        root = "%s:\\" % letter
        dtype = ctypes.windll.kernel32.GetDriveTypeW(root)
        if dtype != 3:            # 只处理本地固定磁盘
            continue
        try:
            st = os.statvfs(root)
            total = st.f_blocks * st.f_frsize
            free = st.f_bavail * st.f_frsize
        except Exception:
            try:
                import shutil
                t, u, f = shutil.disk_usage(root)
                total, free = t, f
            except Exception:
                continue
        out.append(dict(letter=letter, total=total, free=free,
                        used=total - free))
    return out


def disk_media():
    """返回 {盘符: 'SSD'/'HDD'}。"""
    data = util.run_ps_json(
        "Get-PhysicalDisk | Select-Object DeviceId,MediaType,Size,FriendlyName")
    out = {}
    if not data:
        return out
    if isinstance(data, dict):
        data = [data]
    for d in data:
        if isinstance(d, dict):
            out[d.get("DeviceId")] = d.get("MediaType")
    return out


def disk_health():
    """返回磁盘健康信息列表。"""
    data = util.run_ps_json(
        "Get-PhysicalDisk | Select-Object FriendlyName,MediaType,"
        "HealthStatus,OperationalStatus,Size")
    if not data:
        return []
    if isinstance(data, dict):
        data = [data]
    res = []
    for d in data:
        if isinstance(d, dict):
            res.append(dict(
                name=d.get("FriendlyName"),
                media=d.get("MediaType"),
                health=d.get("HealthStatus"),
                status=d.get("OperationalStatus"),
                size=d.get("Size") or 0))
    return res


def defender_status():
    data = util.run_ps_json(
        "Get-MpComputerStatus | Select-Object AMServiceEnabled,"
        "RealTimeProtectionEnabled,AntivirusEnabled,SignatureAge")
    if not data:
        return None
    if isinstance(data, list):
        data = data[0]
    return dict(service=data.get("AMServiceEnabled"),
                realtime=data.get("RealTimeProtectionEnabled"),
                antivirus=data.get("AntivirusEnabled"),
                sig_age=data.get("SignatureAge"))


def restore_enabled():
    data = util.run_ps_json(
        "Get-ComputerRestorePoint -ErrorAction SilentlyContinue | "
        "Select-Object -First 1 SequenceNumber")
    rc, out, _ = util.run_ps(
        "(Get-CimInstance -Namespace root/default -ClassName "
        "SystemRestoreConfig -ErrorAction SilentlyContinue) | "
        "Select-Object -First 1 -ExpandProperty RPSessionInterval")
    return bool(out.strip())


def collect():
    mem = memory()
    info = dict(
        os=os_name(),
        cpu=cpu_name(),
        cores=os.cpu_count() or 1,
        mem_total=mem["total"],
        mem_avail=mem["avail"],
        mem_load=mem["load"],
        uptime=uptime_seconds(),
        drives=drives(),
    )
    try:
        info["startup_count"] = len(optimize.list_startup())
    except Exception:
        info["startup_count"] = 0
    try:
        info["defender"] = defender_status()
    except Exception:
        info["defender"] = None
    try:
        info["media"] = disk_media()
    except Exception:
        info["media"] = {}
    return info


def fmt_uptime(sec):
    sec = int(sec)
    d, rem = divmod(sec, 86400)
    h, rem = divmod(rem, 3600)
    m, _ = divmod(rem, 60)
    if d:
        return "%d 天 %d 小时 %d 分" % (d, h, m)
    return "%d 小时 %d 分" % (h, m)
