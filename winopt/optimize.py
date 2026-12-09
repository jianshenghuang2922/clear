# -*- coding: utf-8 -*-
"""系统优化：服务、计划任务、注册表、启动项、预装应用。

所有修改都通过 rollback.record() 记账，可在"还原中心"一键撤销。
"""
import os
import shutil
import winreg

from . import util, rollback

HIVES = {
    "HKCU": winreg.HKEY_CURRENT_USER,
    "HKLM": winreg.HKEY_LOCAL_MACHINE,
    "HKU": winreg.HKEY_USERS,
}
VTYPES = {
    "dword": winreg.REG_DWORD,
    "qword": winreg.REG_QWORD,
    "sz": winreg.REG_SZ,
    "expand": winreg.REG_EXPAND_SZ,
}
VTYPE_NAMES = {v: k for k, v in VTYPES.items()}

STARTUP_BACKUP = os.path.join(util.DATA_DIR, "startup_backup")


# =============================================================== 注册表
def reg_get(hive, key, name):
    """返回 (value, vtype_name) 或 (None, None)。"""
    try:
        with winreg.OpenKey(HIVES[hive], key, 0, winreg.KEY_READ) as k:
            v, t = winreg.QueryValueEx(k, name)
            return v, VTYPE_NAMES.get(t, "sz")
    except OSError:
        return None, None


def reg_set(hive, key, name, value, vtype="dword"):
    with winreg.CreateKeyEx(HIVES[hive], key, 0,
                            winreg.KEY_SET_VALUE | winreg.KEY_WOW64_64KEY) as k:
        winreg.SetValueEx(k, name, 0, VTYPES[vtype], value)


def reg_del(hive, key, name):
    try:
        with winreg.OpenKey(HIVES[hive], key, 0,
                            winreg.KEY_SET_VALUE | winreg.KEY_WOW64_64KEY) as k:
            winreg.DeleteValue(k, name)
        return True
    except OSError:
        return False


# =============================================================== 服务
SERVICES = [
    dict(name="SysMain", title="超级预读（SysMain）", risk="safe", default=True,
         action="disable",
         desc="把常用程序预加载进内存。SSD 上几乎没收益，反而持续读写磁盘"),
    dict(name="DiagTrack", title="遥测数据收集（DiagTrack）", risk="safe",
         default=True, action="disable",
         desc="微软用户体验遥测服务，后台常驻上传数据"),
    dict(name="dmwappushservice", title="WAP 推送消息路由", risk="safe",
         default=True, action="disable", desc="遥测配套服务，可一并关闭"),
    dict(name="WerSvc", title="Windows 错误报告", risk="safe", default=True,
         action="disable", desc="程序崩溃时收集并上传报告"),
    dict(name="RemoteRegistry", title="远程注册表", risk="safe", default=True,
         action="disable", desc="允许远程修改本机注册表，纯安全风险项"),
    dict(name="PcaSvc", title="程序兼容性助手", risk="safe", default=True,
         action="disable", desc="监控程序安装与运行，误报弹窗的来源"),
    dict(name="WMPNetworkSvc", title="Windows Media Player 网络共享",
         risk="safe", default=True, action="disable",
         desc="几乎没人用的媒体共享服务"),
    dict(name="DiagHost", title="诊断主机服务", risk="safe", default=True,
         action="disable", desc="系统诊断支持，配合遥测关闭"),
    dict(name="WSearch", title="Windows Search 索引", risk="caution",
         default=False, action="disable",
         desc="关闭后文件搜索变慢，但能明显降低磁盘占用与 CPU"),
    dict(name="wuauserv", title="Windows Update 自动更新", risk="caution",
         default=False, action="manual",
         desc="设为手动后不再后台偷跑更新，需要时手动检查"),
    dict(name="DoSvc", title="传递优化（更新 P2P 分发）", risk="caution",
         default=False, action="disable",
         desc="会占用上行带宽给其他电脑分发更新"),
    dict(name="Spooler", title="打印后台处理", risk="caution", default=False,
         action="disable", desc="没有打印机的话可以关闭；有打印机请勿关"),
    dict(name="BITS", title="后台智能传输（BITS）", risk="caution",
         default=False, action="manual", desc="Windows 更新依赖它，建议只设为手动"),
    dict(name="XblAuthManager", title="Xbox Live 认证", risk="caution",
         default=False, action="disable", desc="不玩 Xbox 游戏可关闭"),
    dict(name="XblGameSave", title="Xbox 游戏存档同步", risk="caution",
         default=False, action="disable", desc="不玩 Xbox 游戏可关闭"),
    dict(name="XboxNetApiSvc", title="Xbox 网络服务", risk="caution",
         default=False, action="disable", desc="不玩 Xbox 游戏可关闭"),
    dict(name="XboxGipSvc", title="Xbox 配件服务", risk="caution",
         default=False, action="disable", desc="不玩 Xbox 游戏可关闭"),
    dict(name="TabletInputService", title="触摸键盘与手写面板", risk="caution",
         default=False, action="disable", desc="无触摸屏可关闭"),
    dict(name="WiaRpc", title="图像采集服务", risk="caution", default=False,
         action="disable", desc="不用扫描仪/相机可关闭"),
    dict(name="TrkWks", title="分布式链接跟踪", risk="caution", default=False,
         action="disable", desc="跟踪文件移动与重命名，几乎无实际作用"),
]

SC_START = {"Auto": "auto", "Manual": "demand", "Disabled": "disabled",
            "Boot": "boot", "System": "system"}


def list_services():
    """返回 {name: {display, startmode, state}}。"""
    data = util.run_ps_json(
        "Get-CimInstance Win32_Service | "
        "Select-Object Name,DisplayName,StartMode,State")
    out = {}
    if not data:
        return out
    if isinstance(data, dict):
        data = [data]
    for s in data:
        if not isinstance(s, dict):
            continue
        out[s.get("Name")] = {
            "display": s.get("DisplayName") or s.get("Name"),
            "startmode": s.get("StartMode"),
            "state": s.get("State"),
        }
    return out


def _service_delayed(name):
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Services\%s" % name,
                            0, winreg.KEY_READ) as k:
            v, _ = winreg.QueryValueEx(k, "DelayedAutoStart")
            return bool(v)
    except OSError:
        return False


def apply_service(svc, progress=None):
    """svc: SERVICES 中的一项（或浏览器里临时构造的）。

    action: disable（禁用）/ manual（改为手动）/ auto（恢复自动启动）。
    """
    name = svc["name"]
    states = list_services()
    cur = states.get(name)
    if not cur:
        return False, "服务不存在"
    action = svc.get("action", "disable")
    target = {"disable": "disabled", "manual": "demand",
              "auto": "auto"}.get(action, "disabled")
    cur_mode = cur["startmode"]
    if SC_START.get(cur_mode) == target:
        return True, "已是目标状态，无需修改"
    if progress:
        progress("配置服务 %s" % name)
    rc, _, err = util.run(["sc", "config", name, "start=", target], timeout=120)
    if rc != 0:
        return False, err or "sc config 失败"
    if target == "disabled":
        util.run(["net", "stop", name], timeout=120)
    elif action == "auto" and cur.get("state") != "Running":
        util.run(["net", "start", name], timeout=120)
    undo_start = SC_START.get(cur_mode, "demand")
    if cur_mode == "Auto" and _service_delayed(name):
        undo_start = "delayed-auto"
    rollback.record(
        "service", "服务 %s：%s → %s" % (name, cur_mode,
                                     {"disabled": "已禁用", "demand": "手动",
                                      "auto": "自动"}.get(target, target)),
        {"type": "service", "name": name, "start": undo_start,
         "was_running": cur.get("state") == "Running"},
        svc["title"])
    return True, "已修改为 %s" % {"disabled": "禁用", "demand": "手动",
                                "auto": "自动"}.get(target, target)


# =============================================================== 计划任务
TASKS = [
    dict(path=r"\Microsoft\Windows\Windows Defender\Windows Defender Verification",
         title="Defender 验证任务", risk="safe", default=True,
         desc="Defender 自检任务，关闭后实时防护不受影响"),
    dict(path=r"\Microsoft\Windows\Windows Defender\Windows Defender Cleanup",
         title="Defender 清理任务", risk="safe", default=True,
         desc="清理 Defender 临时文件"),
    dict(path=r"\Microsoft\Windows\Windows Defender\Windows Defender Cache Maintenance",
         title="Defender 缓存维护", risk="safe", default=True,
         desc="定期维护 Defender 缓存，关闭后不影响防护能力"),
    dict(path=r"\Microsoft\Windows\Defrag\ScheduledDefrag",
         title="自动磁盘碎片整理 / TRIM", risk="caution", default=True,
         desc="自动维护会定期整理磁盘。SSD 只需 TRIM，手动执行即可"),
    dict(path=r"\Microsoft\Windows\Maintenance\WinSAT",
         title="WinSAT 系统评估", risk="safe", default=True,
         desc="自动跑分占用 CPU 与磁盘，意义不大"),
    dict(path=r"\Microsoft\Windows\Customer Experience Improvement Program\Consolidator",
         title="CEIP 客户体验计划", risk="safe", default=True,
         desc="向微软上传使用数据"),
    dict(path=r"\Microsoft\Windows\Customer Experience Improvement Program\UsbCeip",
         title="CEIP USB 设备统计", risk="safe", default=True,
         desc="上传 USB 设备使用数据"),
    dict(path=r"\Microsoft\Windows\Application Experience\Microsoft Compatibility Appraiser Exp",
         title="兼容性评估（Appraiser）", risk="safe", default=True,
         desc="为升级兼容性收集数据，是磁盘与 CPU 占用大户之一"),
    dict(path=r"\Microsoft\Windows\Application Experience\PcaPatchDbTask",
         title="兼容性补丁数据库更新", risk="safe", default=True,
         desc="后台更新程序兼容性数据库"),
    dict(path=r"\Microsoft\Windows\DiskDiagnostic\Microsoft-Windows-DiskDiagnosticDataCollector",
         title="磁盘诊断数据收集", risk="safe", default=True,
         desc="收集磁盘健康遥测数据"),
    dict(path=r"\Microsoft\Windows\Feedback\Siuf\DmClient",
         title="反馈与诊断（Siuf DmClient）", risk="safe", default=True,
         desc="上传问题反馈与诊断数据"),
    dict(path=r"\Microsoft\Windows\Feedback\Siuf\DmClientOnScenarioDownload",
         title="反馈场景下载", risk="safe", default=True,
         desc="下载并上传诊断场景数据"),
    dict(path=r"\Microsoft\Windows\Windows Error Reporting\QueueReporting",
         title="Windows 错误报告队列", risk="safe", default=True,
         desc="崩溃报告排队上传"),
    dict(path=r"\Microsoft\Windows\Windows Media Sharing\UpdateLibrary",
         title="媒体库更新", risk="safe", default=True, desc="更新共享媒体库索引"),
    dict(path=r"\Microsoft\Windows\Maps\MapsUpdateTask",
         title="离线地图更新", risk="safe", default=True, desc="自动下载地图数据"),
    dict(path=r"\Microsoft\Windows\Speech\SpeechModelDownloadTask",
         title="语音模型下载", risk="safe", default=True,
         desc="自动下载语音识别模型，占用空间"),
    dict(path=r"\Microsoft\Windows\Power Efficiency Diagnostics\AnalyzeSystem",
         title="电源效率诊断", risk="safe", default=True,
         desc="后台分析功耗并上传"),
    dict(path=r"\Microsoft\Windows\NetTrace\GatherNetworkInfo",
         title="网络信息收集", risk="safe", default=True, desc="收集网络配置遥测"),
    dict(path=r"\Microsoft\Windows\WindowsUpdate\Scheduled Start",
         title="Windows Update 计划启动", risk="caution", default=False,
         desc="关闭后不会自动触发更新检查；建议保留"),
    dict(path=r"\Microsoft\Office\OfficeTelemetryAgentFallBack",
         title="Office 遥测（后台）", risk="safe", default=False,
         desc="Office 2016+ 遥测代理"),
    dict(path=r"\Microsoft\Office\OfficeTelemetryAgentLogOn",
         title="Office 遥测（登录）", risk="safe", default=False,
         desc="Office 2016+ 遥测代理"),
]

TASK_STATE_CN = {
    "Ready": "就绪", "Running": "运行中", "Disabled": "已禁用",
    "Queued": "排队中", "Unknown": "未知",
}


def list_tasks():
    """返回 {fullpath: {path, name, state, desc}}。"""
    data = util.run_ps_json(
        "Get-ScheduledTask | Select-Object TaskPath,TaskName,"
        "@{n='State';e={$_.State.ToString()}},Description")
    out = {}
    if not data:
        return out
    if isinstance(data, dict):
        data = [data]
    for t in data:
        if not isinstance(t, dict):
            continue
        tp = t.get("TaskPath") or "\\"
        tn = t.get("TaskName") or ""
        full = tp + tn
        st = t.get("State")
        out[full] = {
            "path": tp, "name": tn, "state": st,
            "desc": (t.get("Description") or "")[:160],
        }
    return out


def apply_task(task, progress=None):
    full = task["path"]
    states = list_tasks()
    cur = states.get(full)
    if not cur:
        return False, "任务不存在"
    if cur["state"] == "Disabled":
        return True, "已禁用，无需重复操作"
    if progress:
        progress("禁用计划任务 %s" % task["title"])
    tp, tn = _split_task(full)
    rc, out, err = util.run_ps(
        "Disable-ScheduledTask -TaskPath '%s' -TaskName '%s' | Out-Null"
        % (tp, tn), timeout=120)
    if rc != 0 or "error" in (out + err).lower():
        return False, (err or out)[-300:] or "禁用失败"
    rollback.record("task", "禁用计划任务：%s" % task["title"],
                    {"type": "task", "path": full},
                    full)
    return True, "已禁用"


def _split_task(full):
    """拆出 TaskPath 与 TaskName。"""
    idx = full.rfind("\\")
    if idx <= 0:
        return "\\", full.lstrip("\\")
    return full[:idx + 1], full[idx + 1:]


def enable_task(full, progress=None):
    """重新启用计划任务（浏览器里手动恢复用）。返回 (ok, message)。"""
    states = list_tasks()
    cur = states.get(full)
    if not cur:
        return False, "任务不存在"
    if cur["state"] != "Disabled":
        return True, "任务本来就处于启用状态"
    if progress:
        progress("启用计划任务 %s" % full)
    tp, tn = _split_task(full)
    rc, out, err = util.run_ps(
        "Enable-ScheduledTask -TaskPath '%s' -TaskName '%s' | Out-Null"
        % (tp, tn), timeout=120)
    if rc != 0 or "error" in (out + err).lower():
        return False, (err or out)[-300:] or "启用失败"
    return True, "已重新启用"


# =============================================================== 注册表优化
def _op(hive, key, name, value, vtype="dword"):
    return dict(hive=hive, key=key, name=name, value=value, vtype=vtype)


TWEAKS = [
    dict(id="defender_scan", title="关闭 Defender 定时自动扫描", risk="caution",
         default=True, group="性能", kind="defender_scan",
         desc="新版 Windows 已把定时扫描从计划任务移到 Defender 配置里。"
              "关闭后不再每日自动扫描，实时防护不受影响"),
    dict(id="telemetry", title="关闭系统遥测数据收集", risk="safe",
         default=True, group="隐私",
         desc="禁止向微软发送诊断与使用数据（策略级）",
         ops=[_op("HKLM", r"SOFTWARE\Policies\Microsoft\Windows\DataCollection",
                  "AllowTelemetry", 0)]),
    dict(id="adid", title="关闭广告 ID", risk="safe", default=True,
         group="隐私",
         desc="禁止应用使用你的唯一广告标识符做个性化推送",
         ops=[_op("HKCU", r"Software\Microsoft\Windows\CurrentVersion\AdvertisingInfo",
                  "Enabled", 0)]),
    dict(id="tips", title="关闭开始菜单推荐与提示", risk="safe", default=True,
         group="隐私",
         desc="去掉「建议」「小贴士」和自动安装的推荐应用",
         ops=[
             _op("HKCU", r"Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager",
                 "SilentInstalledAppsEnabled", 0),
             _op("HKCU", r"Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager",
                 "SystemPaneSuggestionsEnabled", 0),
             _op("HKCU", r"Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager",
                 "SoftLandingEnabled", 0),
             _op("HKCU", r"Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager",
                 "SubscribedContent-338388Enabled", 0),
             _op("HKCU", r"Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager",
                 "SubscribedContent-338389Enabled", 0),
             _op("HKCU", r"Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager",
                 "SubscribedContent-310093Enabled", 0),
         ]),
    dict(id="bg_apps", title="禁止应用在后台运行", risk="safe", default=True,
         group="性能",
         desc="关闭 UWP 应用后台活动，降低内存与流量占用",
         ops=[_op("HKCU",
                  r"Software\Microsoft\Windows\CurrentVersion\BackgroundAccessApplications",
                  "GlobalUserDisabled", 1)]),
    dict(id="startup_delay", title="取消开机启动项延迟", risk="safe",
         default=True, group="性能",
         desc="开机时不再等待 10 秒才开始加载启动项",
         ops=[_op("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Explorer\Serialize",
                  "StartupDelayInMSec", 0)]),
    dict(id="menu_delay", title="菜单显示无延迟", risk="safe", default=True,
         group="性能", desc="右键菜单展开速度更快",
         ops=[_op("HKCU", r"Control Panel\Desktop", "MenuShowDelay", "0", "sz")]),
    dict(id="autoplay", title="关闭自动播放", risk="safe", default=True,
         group="安全", desc="插入 U 盘/光盘不再自动运行，防autorun 类恶意程序",
         ops=[_op("HKCU",
                  r"Software\Microsoft\Windows\CurrentVersion\Explorer\AutoplayHandlers",
                  "DisableAutoplay", 1)]),
    dict(id="track_docs", title="停止记录最近打开的文件", risk="safe",
         default=False, group="隐私",
         desc="不再在快速访问中留下最近文档记录",
         ops=[_op("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced",
                  "Start_TrackDocs", 0)]),
    dict(id="gamebar", title="关闭 Game Bar 游戏录制", risk="safe",
         default=False, group="性能",
         desc="关闭 Xbox Game Bar 与后台录制，释放 CPU 与磁盘",
         ops=[
             _op("HKCU", r"Software\Microsoft\Windows\CurrentVersion\GameDVR",
                 "AppCaptureEnabled", 0),
             _op("HKCU", r"Software\Microsoft\Windows\CurrentVersion\GameDVR",
                 "GameDVR_Enabled", 0),
             _op("HKLM", r"SOFTWARE\Policies\Microsoft\Windows\GameDVR",
                 "AllowGameDVR", 0),
         ]),
    dict(id="bing_search", title="关闭开始菜单联网搜索", risk="safe",
         default=False, group="隐私",
         desc="搜索框只搜本地文件，不再请求必应",
         ops=[_op("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Search",
                  "BingSearchEnabled", 0)]),
    dict(id="search_highlight", title="关闭搜索框热点内容", risk="safe",
         default=False, group="隐私", desc="去掉任务栏搜索框里的每日热点",
         ops=[_op("HKCU", r"Software\Microsoft\Windows\CurrentVersion\SearchSettings",
                  "IsDynamicSearchBoxEnabled", 0)]),
    dict(id="transparency", title="关闭透明效果", risk="safe", default=False,
         group="性能", desc="任务栏与窗口不再半透明，略微提升流畅度",
         ops=[_op("HKCU",
                  r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
                  "EnableTransparency", 0)]),
    dict(id="visual_fx", title="调整为最佳性能视觉方案", risk="caution",
         default=False, group="性能",
         desc="关闭动画与阴影，界面会变「硬」，老机器提速明显",
         ops=[_op("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Explorer\VisualEffects",
                  "VisualFXSetting", 2)]),
    dict(id="no_auto_reboot", title="更新后不自动重启", risk="safe",
         default=True, group="系统",
         desc="有用户登录时 Windows 更新不会强制重启",
         ops=[_op("HKLM",
                  r"SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate\AU",
                  "NoAutoRebootWithLoggedOnUsers", 1)]),
    dict(id="p2p_update", title="关闭更新 P2P 共享（仅本机下载）", risk="safe",
         default=True, group="网络",
         desc="不再把你的带宽分给其他电脑下载更新",
         ops=[_op("HKLM",
                  r"SOFTWARE\Microsoft\Windows\CurrentVersion\DeliveryOptimization",
                  "DODownloadMode", 0)]),
    dict(id="fast_startup", title="关闭快速启动", risk="caution",
         default=False, group="系统",
         desc="解决部分机器关机不彻底、双系统时间错乱问题；开机会慢几秒",
         ops=[_op("HKLM", r"SYSTEM\CurrentControlSet\Control\Session Manager\Power",
                  "HiberbootEnabled", 0)]),
    dict(id="high_perf", title="切换到高性能电源计划", risk="caution",
         default=False, group="性能",
         desc="CPU 不再降频，功耗与发热上升；台式机推荐",
         cmd=["powercfg", "/setactive",
              "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"],
         undo_cmd=["powercfg", "/setactive",
                   "381b4222-f694-41f0-9685-ff5bb260df2e"],
         check_cmd=["powercfg", "/getactivescheme"],
         check_re="8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c",
         desc_undo="切回平衡电源计划"),
    dict(id="last_access", title="关闭 NTFS 最后访问时间记录", risk="safe",
         default=False, group="性能",
         desc="减少每次读写文件时的元数据写入，SSD 有一定收益",
         cmd=["fsutil", "behavior", "set", "disablelastaccess", "1"],
         undo_cmd=["fsutil", "behavior", "set", "disablelastaccess", "0"],
         check_cmd=["fsutil", "behavior", "query", "disablelastaccess"],
         check_re=r"= 1",
         desc_undo="恢复最后访问时间记录"),
]

TWEAK_MAP = {t["id"]: t for t in TWEAKS}


def defender_scan_day():
    """返回 Defender 定时扫描的星期设置（0 = 从不）。"""
    data = util.run_ps_json("Get-MpPreference | Select-Object ScanScheduleDay")
    if isinstance(data, list):
        data = data[0] if data else None
    if isinstance(data, dict):
        try:
            return int(data.get("ScanScheduleDay"))
        except (TypeError, ValueError):
            return None
    return None


def tweak_applied(t):
    """判断优化项当前是否已生效。"""
    try:
        if t.get("kind") == "defender_scan":
            return defender_scan_day() == 0
        if "ops" in t:
            for o in t["ops"]:
                v, _ = reg_get(o["hive"], o["key"], o["name"])
                if v != o["value"]:
                    return False
            return True
        if "check_cmd" in t:
            import re
            _, out, _ = util.run(t["check_cmd"], timeout=60)
            return bool(re.search(t["check_re"], out))
    except Exception:
        return False
    return False


def apply_tweak(t, progress=None):
    if progress:
        progress("应用优化：%s" % t["title"])
    if t.get("kind") == "defender_scan":
        day = defender_scan_day()
        if day is None:
            return False, "无法读取 Defender 配置（可能未安装 Defender）"
        if day == 0:
            return True, "已生效，无需重复操作"
        rc, out, err = util.run_ps("Set-MpPreference -ScanScheduleDay 0",
                                   timeout=180)
        if rc != 0:
            return False, (err or out)[-300:] or "设置失败"
        rollback.record("command", "关闭 Defender 定时自动扫描",
                        {"type": "ps",
                         "script": "Set-MpPreference -ScanScheduleDay %d" % day},
                        "原扫描日设置=%d（0=从不，8=每天）" % day)
        return True, "已关闭定时扫描（原设置为 %d）" % day
    if tweak_applied(t):
        return True, "已生效，无需重复操作"
    try:
        if "ops" in t:
            undo_ops = []
            for o in t["ops"]:
                old, oldtype = reg_get(o["hive"], o["key"], o["name"])
                undo_ops.append({
                    "hive": o["hive"], "key": o["key"], "name": o["name"],
                    "existed": old is not None, "value": old,
                    "vtype": oldtype or o["vtype"],
                })
                reg_set(o["hive"], o["key"], o["name"], o["value"], o["vtype"])
            rollback.record("registry", "注册表优化：%s" % t["title"],
                            {"type": "registry", "ops": undo_ops},
                            "; ".join("%s\\%s\\%s" % (o["hive"], o["key"], o["name"])
                                      for o in t["ops"]))
            return True, "已写入 %d 项注册表值" % len(t["ops"])
        if "cmd" in t:
            rc, _, err = util.run(t["cmd"], timeout=180)
            if rc != 0:
                return False, err or "命令执行失败"
            rollback.record("command", "系统优化：%s" % t["title"],
                            {"type": "cmd", "cmd": t["undo_cmd"]},
                            " ".join(t["cmd"]))
            return True, "已执行：%s" % " ".join(t["cmd"])
    except PermissionError as e:
        return False, "权限不足: %s" % e
    except Exception as e:
        return False, str(e)
    return False, "未定义的优化项"


# =============================================================== 启动项
RUN_KEYS = [
    ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Run", "当前用户"),
    ("HKLM", r"Software\Microsoft\Windows\CurrentVersion\Run", "所有用户"),
    ("HKLM", r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run",
     "所有用户(32位)"),
]


def _startup_folders():
    appdata = os.environ.get("APPDATA", "")
    progdata = os.environ.get("PROGRAMDATA", "")
    folders = []
    if appdata:
        folders.append((os.path.join(
            appdata, r"Microsoft\Windows\Start Menu\Programs\Startup"), "当前用户"))
    if progdata:
        folders.append((os.path.join(
            progdata, r"Microsoft\Windows\Start Menu\Programs\Startup"),
            "所有用户"))
    return folders


def list_startup():
    """返回启动项列表。每项 dict(id, name, command, source, kind)。"""
    items = []
    for hive, key, label in RUN_KEYS:
        try:
            with winreg.OpenKey(HIVES[hive], key, 0,
                                winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
                i = 0
                while True:
                    try:
                        name, val, _ = winreg.EnumValue(k, i)
                    except OSError:
                        break
                    items.append(dict(
                        id="%s|%s|%s" % (hive, key, name),
                        name=name, command=str(val), source=label,
                        kind="reg", hive=hive, key=key))
                    i += 1
        except OSError:
            continue
    for folder, label in _startup_folders():
        if not os.path.isdir(folder):
            continue
        try:
            for f in os.listdir(folder):
                if f.lower().endswith((".lnk", ".bat", ".cmd", ".exe")):
                    items.append(dict(
                        id="file|%s|%s" % (folder, f),
                        name=f, command=os.path.join(folder, f),
                        source=label + "启动文件夹", kind="file",
                        folder=folder, filename=f))
        except OSError:
            continue
    return items


def disable_startup(item, progress=None):
    if item["kind"] == "reg":
        v, t = reg_get(item["hive"], item["key"], item["name"])
        if v is None:
            return False, "启动项已不存在"
        rollback.record("startup", "禁用启动项：%s" % item["name"],
                        {"type": "startup_reg", "hive": item["hive"],
                         "key": item["key"], "name": item["name"],
                         "value": v, "vtype": t or "sz"},
                        str(v))
        reg_del(item["hive"], item["key"], item["name"])
        return True, "已禁用（重启后不再自启）"
    # 文件型：移动到备份目录
    src = os.path.join(item["folder"], item["filename"])
    if not os.path.exists(src):
        return False, "文件已不存在"
    os.makedirs(STARTUP_BACKUP, exist_ok=True)
    dst = os.path.join(STARTUP_BACKUP, item["filename"])
    try:
        shutil.move(src, dst)
    except Exception as e:
        return False, str(e)
    rollback.record("startup", "禁用启动项：%s" % item["name"],
                    {"type": "startup_file", "src": dst, "dst": src},
                    src)
    return True, "已移出启动文件夹"


# =============================================================== 预装应用
BLOAT_APPS = [
    ("Microsoft.549981C3F5F10", "Cortana"),
    ("Microsoft.BingNews", "必应新闻"),
    ("Microsoft.BingWeather", "必应天气"),
    ("Microsoft.GetHelp", "获取帮助"),
    ("Microsoft.Getstarted", "使用技巧"),
    ("Microsoft.Messaging", "消息"),
    ("Microsoft.Microsoft3DViewer", "3D 查看器"),
    ("Microsoft.MicrosoftOfficeHub", "Office 中心"),
    ("Microsoft.MicrosoftSolitaireCollection", "纸牌合集"),
    ("Microsoft.MixedReality.Portal", "混合现实门户"),
    ("Microsoft.Office.OneNote", "OneNote"),
    ("Microsoft.People", "人脉"),
    ("Microsoft.SkypeApp", "Skype"),
    ("Microsoft.Todos", "Microsoft To Do"),
    ("Microsoft.WindowsFeedbackHub", "反馈中心"),
    ("Microsoft.WindowsMaps", "地图"),
    ("Microsoft.XboxApp", "Xbox 应用"),
    ("Microsoft.XboxGameOverlay", "Xbox 游戏浮层"),
    ("Microsoft.XboxGamingOverlay", "Xbox Game Bar"),
    ("Microsoft.XboxIdentityProvider", "Xbox 身份提供程序"),
    ("Microsoft.XboxSpeechToTextOverlay", "Xbox 语音转文字"),
    ("Microsoft.ZuneMusic", "Groove 音乐"),
    ("Microsoft.ZuneVideo", "电影和电视"),
    ("Clipchamp.Clipchamp", "Clipchamp 视频编辑"),
    ("Microsoft.Windows.DevHome", "Dev Home"),
    ("MicrosoftCorporationII.MicrosoftFamily", "家庭安全"),
    ("Microsoft.OutlookForWindows", "新版 Outlook"),
    ("Microsoft.Windows.Ai.Copilot.Provider", "Copilot 组件"),
    ("Microsoft.Copilot", "Copilot"),
]


def list_bloat_apps():
    """返回已安装的可移除预装应用列表。"""
    data = util.run_ps_json(
        "Get-AppxPackage | Select-Object Name,PackageFullName,Version")
    installed = {}
    if data:
        if isinstance(data, dict):
            data = [data]
        for p in data:
            if isinstance(p, dict) and p.get("Name"):
                installed[p["Name"]] = p
    out = []
    for pkg, title in BLOAT_APPS:
        if pkg in installed:
            out.append(dict(id=pkg, title=title, pkg=pkg,
                            fullname=installed[pkg].get("PackageFullName", ""),
                            version=installed[pkg].get("Version", "")))
    return out


def uninstall_app(app, progress=None):
    if progress:
        progress("卸载 %s" % app["title"])
    script = ("Get-AppxPackage -Name '%s' | Remove-AppxPackage"
              % app["pkg"])
    rc, out, err = util.run_ps(script, timeout=600)
    if rc == 0 and "error" not in (out + err).lower():
        rollback.record("appx", "卸载预装应用：%s" % app["title"],
                        {"type": "note",
                         "text": "需在 Microsoft Store 重新安装：%s" % app["pkg"]},
                        app["fullname"])
        return True, "已卸载"
    return False, (err or out)[-300:] or "卸载失败"


# =============================================================== 撤销
def apply_undo(u):
    """执行撤销动作。返回 (ok, message)。"""
    t = u.get("type")
    try:
        if t == "service":
            name, start = u["name"], u.get("start", "demand")
            rc, _, err = util.run(["sc", "config", name, "start=", start],
                                  timeout=120)
            if rc != 0:
                return False, err or "sc config 失败"
            if u.get("was_running"):
                util.run(["net", "start", name], timeout=120)
            return True, "服务 %s 已恢复为 %s" % (name, start)
        if t == "task":
            tp, tn = _split_task(u["path"])
            rc, out, err = util.run_ps(
                "Enable-ScheduledTask -TaskPath '%s' -TaskName '%s' | Out-Null"
                % (tp, tn), timeout=120)
            ok = rc == 0 and "error" not in (out + err).lower()
            return ok, ("任务已重新启用" if ok else (err or out)[-300:])
        if t == "registry":
            n = 0
            for o in u["ops"]:
                if o.get("existed"):
                    reg_set(o["hive"], o["key"], o["name"], o["value"],
                            o.get("vtype", "dword"))
                else:
                    reg_del(o["hive"], o["key"], o["name"])
                n += 1
            return True, "已恢复 %d 项注册表值" % n
        if t == "startup_reg":
            reg_set(u["hive"], u["key"], u["name"], u["value"],
                    u.get("vtype", "sz"))
            return True, "启动项已恢复"
        if t == "startup_file":
            if not os.path.exists(u["src"]):
                return False, "备份文件丢失"
            os.makedirs(os.path.dirname(u["dst"]), exist_ok=True)
            shutil.move(u["src"], u["dst"])
            return True, "已移回启动文件夹"
        if t == "cmd":
            rc, _, err = util.run(u["cmd"], timeout=180)
            return (rc == 0), ("已恢复" if rc == 0 else err)
        if t == "ps":
            rc, out, err = util.run_ps(u["script"], timeout=180)
            ok = rc == 0
            return ok, ("已恢复" if ok else (err or out)[-300:])
        if t == "note":
            return True, u.get("text", "此操作无法自动撤销")
    except Exception as e:
        return False, str(e)
    return False, "未知撤销类型: %s" % t
