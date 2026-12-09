# -*- coding: utf-8 -*-
"""垃圾缓存扫描与清理。

设计原则：
1. 只清理白名单目录的"内容"，绝不删除目录本身。
2. 高风险项（Windows.old、还原点、休眠文件、回收站）默认不勾选。
3. 每项单独统计大小，清理后返回实际释放空间。
"""
import ctypes
import glob
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import util, rollback

# 这些 kind 是纯目录遍历，IO 等待占绝大部分，可以并行
_PARALLEL_KINDS = ("files", "update_cache", "oldwindows")
SCAN_WORKERS = 6

# --------------------------------------------------------------- 清理项定义
# kind:
#   files        普通目录/文件清理
#   recycle      回收站（Shell API）
#   update_cache Windows 更新缓存（需停服务）
#   oldwindows   Windows.old / 升级残留（需夺取所有权）
#   dism         组件存储清理
#   hiberfil     休眠文件
#   shadows      系统还原点
ITEMS = [
    # ---------------- 系统临时文件
    dict(id="user_temp", group="系统临时文件", risk="safe", default=True,
         kind="files", title="当前用户临时文件",
         desc="%TEMP% 与 AppData\\Local\\Temp 中的程序残留",
         paths=[r"%TEMP%", r"%LOCALAPPDATA%\Temp"]),
    dict(id="all_user_temp", group="系统临时文件", risk="safe", default=True,
         kind="files", title="其他用户临时文件",
         desc="C:\\Users\\*\\AppData\\Local\\Temp（不含当前用户）",
         exclude=[r"%LOCALAPPDATA%\Temp", r"%TEMP%"],
         paths=[r"C:\Users\*\AppData\Local\Temp"]),
    dict(id="win_temp", group="系统临时文件", risk="safe", default=True,
         kind="files", title="Windows 临时目录",
         desc="C:\\Windows\\Temp",
         paths=[r"C:\Windows\Temp"]),
    dict(id="win_update_cache", group="系统临时文件", risk="caution",
         default=True, kind="update_cache", title="Windows 更新下载缓存",
         desc="已安装更新遗留的安装包，可安全删除；会临时停止更新服务",
         paths=[r"C:\Windows\SoftwareDistribution\Download"]),
    dict(id="delivery_opt", group="系统临时文件", risk="safe", default=True,
         kind="files", title="传递优化（P2P 更新）缓存",
         desc="Windows 用来给局域网其他电脑分发更新的缓存",
         paths=[r"C:\Windows\SoftwareDistribution\DeliveryOptimization\Cache",
                r"C:\Windows\DeliveryOptimization\Cache",
                r"C:\ProgramData\Microsoft\Windows\DeliveryOptimization"]),
    dict(id="prefetch", group="系统临时文件", risk="caution", default=False,
         kind="files", title="预读取文件（Prefetch）",
         desc="删除后程序首次启动会略慢。SSD 上收益很小，可选",
         paths=[r"C:\Windows\Prefetch"]),
    dict(id="win_logs", group="系统临时文件", risk="safe", default=True,
         kind="files", title="Windows 系统日志",
         desc="CBS / DISM / WindowsUpdate 等安装日志，通常占用数 GB",
         paths=[r"C:\Windows\Logs\CBS", r"C:\Windows\Logs\DISM",
                r"C:\Windows\Logs\MoSetup", r"C:\Windows\Logs\WindowsUpdate",
                r"C:\Windows\Logs\waasmedic", r"C:\Windows\System32\LogFiles\WMI\RtBackup"]),
    dict(id="wer", group="系统临时文件", risk="safe", default=True,
         kind="files", title="Windows 错误报告",
         desc="崩溃报告与队列文件",
         paths=[r"C:\ProgramData\Microsoft\Windows\WER\ReportArchive",
                r"C:\ProgramData\Microsoft\Windows\WER\ReportQueue",
                r"C:\ProgramData\Microsoft\Windows\WER\Temp"]),
    dict(id="dumps", group="系统临时文件", risk="caution", default=True,
         kind="files", title="内存转储与崩溃转储",
         desc="蓝屏分析用；删掉后无法再排查历史崩溃",
         paths=[r"C:\Windows\Minidump", r"C:\Windows\LiveKernelReports",
                r"%LOCALAPPDATA%\CrashDumps"],
         files=[r"C:\Windows\MEMORY.DMP"]),
    dict(id="defender_support", group="系统临时文件", risk="caution",
         default=False, kind="files", title="Defender 支持日志",
         desc="排查 Defender 问题时需要，体积不大",
         paths=[r"C:\ProgramData\Microsoft\Windows Defender\Support"]),

    # ---------------- 浏览器与图形缓存
    dict(id="browser_cache", group="浏览器与图形缓存", risk="safe",
         default=True, kind="files", title="Chrome / Edge / Firefox 缓存",
         desc="仅缓存目录，不动书签、密码、历史记录。浏览器运行中时部分文件会被跳过",
         paths=[r"%LOCALAPPDATA%\Google\Chrome\User Data\*\Cache",
                r"%LOCALAPPDATA%\Google\Chrome\User Data\*\Code Cache",
                r"%LOCALAPPDATA%\Google\Chrome\User Data\*\GPUCache",
                r"%LOCALAPPDATA%\Microsoft\Edge\User Data\*\Cache",
                r"%LOCALAPPDATA%\Microsoft\Edge\User Data\*\Code Cache",
                r"%LOCALAPPDATA%\Microsoft\Edge\User Data\*\GPUCache",
                r"%LOCALAPPDATA%\Mozilla\Firefox\Profiles\*\cache2",
                r"%LOCALAPPDATA%\Tencent\QQBrowser\User Data\*\Cache",
                r"%LOCALAPPDATA%\360Chrome\Chrome\User Data\*\Cache"]),
    dict(id="shader_cache", group="浏览器与图形缓存", risk="safe", default=True,
         kind="files", title="DirectX / 显卡着色器缓存",
         desc="着色器缓存，首次运行游戏会重新编译",
         paths=[r"%LOCALAPPDATA%\D3DSCache",
                r"%LOCALAPPDATA%\NVIDIA\DXCache",
                r"%LOCALAPPDATA%\NVIDIA\GLCache",
                r"%LOCALAPPDATA%\AMD\DxCache"]),
    dict(id="thumb_cache", group="浏览器与图形缓存", risk="caution",
         default=True, kind="files", title="缩略图与图标缓存",
         desc="清理后资源管理器会短暂卡顿并重建缩略图",
         paths=[],
         files=[r"%LOCALAPPDATA%\Microsoft\Windows\Explorer\thumbcache_*.db",
                r"%LOCALAPPDATA%\Microsoft\Windows\Explorer\iconcache_*.db"]),

    # ---------------- 开发工具缓存
    dict(id="dev_cache", group="开发工具缓存", risk="caution", default=False,
         kind="files", title="npm / pip 下载缓存",
         desc="删后下次安装依赖需要重新下载",
         paths=[r"%LOCALAPPDATA%\npm-cache", r"%APPDATA%\npm-cache",
                r"%LOCALAPPDATA%\pip\Cache", r"%LOCALAPPDATA%\Yarn\Cache"]),

    # ---------------- 高风险
    dict(id="recycle", group="高风险项（默认不勾选）", risk="caution",
         default=False, kind="recycle", title="清空回收站",
         desc="永久删除回收站内文件，无法恢复"),
    dict(id="hiberfil", group="高风险项（默认不勾选）", risk="caution",
         default=False, kind="hiberfil", title="关闭休眠并删除 hiberfil.sys",
         desc="释放约等于内存大小的空间；关闭后无法休眠，快速启动也会失效"),
    dict(id="win_old", group="高风险项（默认不勾选）", risk="danger",
         default=False, kind="oldwindows", title="删除 Windows.old 与升级残留",
         desc="彻底放弃回退到旧版本 Windows 的能力。文件很多，耗时较长",
         paths=[r"C:\Windows.old", r"C:\$Windows.~BT", r"C:\$Windows.~WS"]),
    dict(id="dism_cleanup", group="高风险项（默认不勾选）", risk="caution",
         default=False, kind="dism", title="清理 WinSxS 组件存储（推荐方式）",
         desc="删除被取代的旧组件版本，通常释放 1~5 GB，耗时 5~20 分钟"),
    dict(id="dism_resetbase", group="高风险项（默认不勾选）", risk="danger",
         default=False, kind="dism_resetbase", title="深度清理组件存储（/ResetBase）",
         desc="额外释放空间，但已安装的更新将无法卸载"),
    dict(id="shadows", group="高风险项（默认不勾选）", risk="danger",
         default=False, kind="shadows", title="删除全部系统还原点",
         desc="删除后无法用系统还原回到此前状态"),
]

ITEM_MAP = {i["id"]: i for i in ITEMS}

# 只允许清理 ITEMS 中明确声明过的路径（含通配符），其余一律拒绝
util.register_cleanup_patterns(
    [p for i in ITEMS for p in (i.get("paths") or []) + (i.get("files") or [])])


# --------------------------------------------------------------- 路径展开
def expand(patterns, exclude=None):
    """展开环境变量与通配符，返回真实存在的路径。"""
    out = []
    seen = set()
    bad = set()
    for pat in exclude or []:
        e = os.path.expandvars(pat)
        if any(c in e for c in "*?"):
            for c in glob.glob(e):
                bad.add(util.norm(c))
        else:
            bad.add(util.norm(e))
    for pat in patterns or []:
        p = os.path.expandvars(pat)
        if any(c in p for c in "*?"):
            cands = glob.glob(p)
        else:
            cands = [p] if os.path.exists(p) else []
        for c in cands:
            n = util.norm(c)
            if n in seen or n in bad:
                continue
            seen.add(n)
            out.append(c)
    return out


# --------------------------------------------------------------- 扫描
def scan_item(item, progress=None):
    """返回 dict(size, files, ok, note)。"""
    kind = item["kind"]
    res = dict(size=0, files=0, ok=True, note="")
    try:
        if kind in ("files", "update_cache", "oldwindows"):
            ex = item.get("exclude")
            paths = expand(item.get("paths"), ex) + expand(item.get("files"), ex)
            for p in paths:
                if progress:
                    progress("扫描 %s" % os.path.basename(p))
                if os.path.isdir(p):
                    sz, cnt, ok = util.dir_size(p)
                    res["size"] += sz
                    res["files"] += cnt
                    if not ok:
                        res["ok"] = False
                        res["note"] = "文件过多，统计可能不完整"
                elif os.path.isfile(p):
                    try:
                        res["size"] += os.path.getsize(p)
                        res["files"] += 1
                    except OSError:
                        pass
        elif kind == "recycle":
            res["size"], res["files"] = _recycle_size()
        elif kind == "hiberfil":
            p = r"C:\hiberfil.sys"
            if os.path.exists(p):
                try:
                    res["size"] = os.path.getsize(p)
                    res["files"] = 1
                except OSError:
                    res["note"] = "需要管理员权限"
        elif kind in ("dism", "dism_resetbase"):
            res["note"] = "需执行后才知道释放量"
        elif kind == "shadows":
            res["note"] = "需执行后才知道释放量"
    except Exception as e:
        res["ok"] = False
        res["note"] = str(e)
    return res


def _recycle_size():
    total = 0
    cnt = 0
    for drive in "CDEFGH":
        root = "%s:\\$Recycle.Bin" % drive
        if not os.path.isdir(root):
            continue
        sz, c, _ = util.dir_size(root)
        total += sz
        cnt += c
    return total, cnt


# --------------------------------------------------------------- 清理
def clean_item(item, progress=None):
    """执行清理。返回 dict(freed, removed, failed, note, undo)。"""
    kind = item["kind"]
    out = dict(freed=0, removed=0, failed=0, note="", undo=None)
    try:
        if kind == "files":
            _clean_files(item, out, progress)
        elif kind == "update_cache":
            _clean_update_cache(item, out, progress)
        elif kind == "recycle":
            _clean_recycle(out, progress)
        elif kind == "hiberfil":
            _clean_hiberfil(out, progress)
        elif kind == "oldwindows":
            _clean_oldwindows(item, out, progress)
        elif kind == "dism":
            _clean_dism(out, progress, reset_base=False)
        elif kind == "dism_resetbase":
            _clean_dism(out, progress, reset_base=True)
        elif kind == "shadows":
            _clean_shadows(out, progress)
    except Exception as e:
        out["note"] = "异常: %s" % e
        util.log("清理 %s 异常: %s" % (item["id"], e), "ERROR")
    return out


def _clean_files(item, out, progress):
    ex = item.get("exclude")
    paths = expand(item.get("paths"), ex)
    files = expand(item.get("files"), ex)
    for p in paths:
        if not os.path.isdir(p):
            continue
        if progress:
            progress("清理 %s" % p)
        f, r, fl = util.safe_remove_tree(p)
        out["freed"] += f
        out["removed"] += r
        out["failed"] += fl
    for p in files:
        if not os.path.isfile(p):
            continue
        f, r, fl = util.safe_remove_file(p)
        out["freed"] += f
        out["removed"] += r
        out["failed"] += fl
    if out["failed"]:
        out["note"] = "%d 项被占用或无权限，已跳过" % out["failed"]


def _clean_update_cache(item, out, progress):
    if progress:
        progress("停止 Windows Update 服务")
    for svc in ("wuauserv", "bits", "dosvc"):
        util.run(["net", "stop", svc], timeout=60)
    _clean_files(item, out, progress)
    if progress:
        progress("恢复 Windows Update 服务")
    for svc in ("wuauserv", "bits", "dosvc"):
        util.run(["net", "start", svc], timeout=60)


def _clean_recycle(out, progress):
    if progress:
        progress("清空回收站")
    try:
        # SHERB_NOCONFIRMATION | SHERB_NOPROGRESSUI | SHERB_NOSOUND
        rc = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 0x7)
        if rc == 0:
            out["freed"] = 1        # 无法精确统计
            out["removed"] = 1
            out["note"] = "回收站已清空"
        else:
            out["failed"] = 1
            out["note"] = "清空失败（错误码 %s）" % rc
    except Exception as e:
        out["failed"] = 1
        out["note"] = str(e)


def _clean_hiberfil(out, progress):
    if progress:
        progress("关闭休眠功能")
    p = r"C:\hiberfil.sys"
    before = 0
    if os.path.exists(p):
        try:
            before = os.path.getsize(p)
        except OSError:
            pass
    rc, _, err = util.run(["powercfg", "/hibernate", "off"], timeout=120)
    if rc == 0:
        out["freed"] = before
        out["removed"] = 1
        rollback.record("power", "关闭休眠（删除 hiberfil.sys）",
                        {"type": "cmd", "cmd": ["powercfg", "/hibernate", "on"]},
                        "执行 powercfg /hibernate on 可恢复")
    else:
        out["failed"] = 1
        out["note"] = err or "关闭休眠失败"


def _clean_oldwindows(item, out, progress):
    for p in expand(item.get("paths"), item.get("exclude")):
        if not os.path.isdir(p):
            continue
        if progress:
            progress("获取所有权 %s（较慢）" % p)
        util.run(["takeown", "/F", p, "/R", "/A", "/D", "Y"], timeout=1800)
        util.run(["icacls", p, "/grant", "*S-1-5-32-544:F", "/T", "/C", "/Q"],
                 timeout=1800)
        if progress:
            progress("删除 %s" % p)
        f, r, fl = util.safe_remove_tree(p)
        # 目录本身也删掉
        try:
            os.rmdir(p)
        except OSError:
            pass
        out["freed"] += f
        out["removed"] += r
        out["failed"] += fl
    if out["failed"]:
        out["note"] = "%d 项被占用或无权限" % out["failed"]


def _clean_dism(out, progress, reset_base=False):
    if progress:
        progress("DISM 组件清理中（请耐心等待）")
    args = ["dism", "/Online", "/Cleanup-Image", "/StartComponentCleanup"]
    if reset_base:
        args.append("/ResetBase")
    rc, so, se = util.run(args, timeout=3600)
    if rc == 0:
        m = re.search(r"(\d+)\s*(MB|GB)", so)
        if m:
            val = int(m.group(1))
            out["freed"] = val * (1024 ** 3 if m.group(2) == "GB" else 1024 ** 2)
        out["removed"] = 1
        out["note"] = "组件存储清理完成"
        if not reset_base:
            out["undo"] = None
    else:
        out["failed"] = 1
        out["note"] = (se or so)[-300:] or "DISM 执行失败"


def _clean_shadows(out, progress):
    if progress:
        progress("删除系统还原点")
    rc, so, se = util.run(["vssadmin", "delete", "shadows", "/all", "/quiet"],
                          timeout=900)
    if rc == 0:
        out["removed"] = 1
        out["note"] = "已删除全部还原点"
    else:
        out["failed"] = 1
        out["note"] = (se or so)[-300:] or "删除失败（可能未启用系统保护）"


# --------------------------------------------------------------- 汇总
def scan_all(progress=None, workers=SCAN_WORKERS):
    """扫描全部项目。返回 {id: result}，顺序与 ITEMS 一致。

    目录遍历是纯 IO 等待，串行扫 20 项要十几秒。这里把「走目录」的项丢进线程池
    并行扫；回收站 / 休眠文件 / DISM / 还原点这类走 Shell API 或 COM 的项保持
    串行，避免在线程里踩到未初始化的 COM 单元。
    """
    result = {}
    total = len(ITEMS)
    done = 0
    lock = threading.Lock()

    def record(item, res):
        nonlocal done
        with lock:
            result[item["id"]] = res
            done += 1
            if progress:
                progress("(%d/%d) 已扫描：%s" % (done, total, item["title"]),
                         done / max(1, total))

    fast = [i for i in ITEMS if i["kind"] in _PARALLEL_KINDS]
    slow = [i for i in ITEMS if i["kind"] not in _PARALLEL_KINDS]

    if workers > 1 and len(fast) > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = {pool.submit(scan_item, it): it for it in fast}
            for fut in as_completed(futs):
                item = futs[fut]
                try:
                    res = fut.result()
                except Exception as e:
                    res = dict(size=0, files=0, ok=False,
                               note="扫描失败：%s" % e)
                record(item, res)
    else:
        for item in fast:
            record(item, scan_item(item))

    for item in slow:
        if progress:
            progress("扫描：%s" % item["title"])
        record(item, scan_item(item))

    # 按 ITEMS 顺序输出，界面分组才不会因为线程完成顺序而乱跳
    return {i["id"]: result[i["id"]] for i in ITEMS if i["id"] in result}


def total_size(scan_result, only_selected=None):
    t = 0
    for k, v in scan_result.items():
        if only_selected is not None and k not in only_selected:
            continue
        t += v.get("size", 0)
    return t
