# -*- coding: utf-8 -*-
"""WinOpt 启动入口。

用法：
    python app.py               正常启动（会自动申请管理员权限）
    python app.py --no-elevate  不申请提权（部分功能会受限）
    python app.py --selftest    只读自检，不启动界面
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from winopt import admin, util  # noqa: E402


def _fatal(msg):
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, msg, "WinOpt 启动失败", 0x10)
    except Exception:
        pass
    sys.stderr.write(msg + "\n")


def enable_dpi_awareness():
    """开启 DPI 感知，避免高分屏上界面被系统拉伸发虚。

    必须在创建任何窗口之前调用。
    """
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)      # SYSTEM_DPI_AWARE
        return
    except Exception:
        pass
    try:
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def enable_high_res_timer():
    """把系统计时器精度提到 1ms。

    Windows 默认计时器精度是 15.6ms，tkinter 的 after() 会被量化到这个粒度，
    动画帧调度因此被拖慢一倍以上。提精度后 after(4) 才真的是 4ms。
    """
    try:
        import ctypes
        ctypes.windll.winmm.timeBeginPeriod(1)
        return True
    except Exception:
        return False


def disable_high_res_timer():
    try:
        import ctypes
        ctypes.windll.winmm.timeEndPeriod(1)
    except Exception:
        pass


def selftest():
    """只读自检：验证模块可导入、路径展开正常、扫描可用、打包资源完整。"""
    from winopt import junk, optimize, sysinfo, tools, rollback
    print("模块导入：OK")
    print("管理员权限：%s" % admin.is_admin())
    print("数据目录：%s" % util.DATA_DIR)

    # 打包后的背景资源与图像库
    try:
        from PIL import Image, ImageTk          # noqa: F401
        from winopt.ui.bgvideo import asset_dir
        d = asset_dir()
        n = len([f for f in os.listdir(d) if f.endswith(".jpg")]) \
            if os.path.isdir(d) else 0
        print("Pillow：OK")
        print("背景资源：%s（%d 帧）" % (d, n))
    except Exception as e:
        print("背景资源异常：%s" % e)

    total = 0
    for item in junk.ITEMS:
        r = junk.scan_item(item)
        total += r["size"]
        print("  %-28s %-12s %s" % (item["id"], util.human_size(r["size"]),
                                    r.get("note") or ""))
    print("可清理总量（全部项）：%s" % util.human_size(total))

    states = optimize.list_services()
    print("服务状态读取：%d 个服务" % len(states))
    tasks = optimize.list_tasks()
    print("计划任务读取：%d 个任务" % len(tasks))
    print("启动项：%d 个" % len(optimize.list_startup()))
    print("可移除预装应用：%d 个" % len(optimize.list_bloat_apps()))
    info = sysinfo.collect()
    print("系统：%s / %s" % (info["os"], info["cpu"]))
    for d in info["drives"]:
        print("  %s: 可用 %s / 共 %s" % (d["letter"], util.human_size(d["free"]),
                                     util.human_size(d["total"])))
    print("回滚记录：%d 条" % len(rollback.all_records()))
    try:
        from winopt import auth
        print("权限模式：%s，账户：%s，解锁状态：%s"
              % ("开" if auth.mode_enabled() else "关", auth.account_label(),
                 "已解锁" if auth.unlocked() else "锁定"))
    except Exception as e:
        print("权限模式异常：%s" % e)
    print("自检完成")


def main():
    args = sys.argv[1:]
    if "--selftest" in args:
        selftest()
        return

    util.ensure_dirs()
    from winopt import auth

    if "--lock" in args:
        auth.lock()
        print("已锁定：下次执行清理 / 优化需要 Windows 口令")
        return
    if "--reset-perm" in args:
        auth.set_mode(False)
        auth.lock()
        print("权限模式已重置为关闭")
        return
    if "--check-password" in args:
        i = args.index("--check-password")
        pw = args[i + 1] if i + 1 < len(args) else ""
        print("账户：%s" % auth.account_label())
        print("校验结果：%s" % ("通过" if auth.verify_windows(pw) else "失败"))
        return

    if "--no-elevate" not in args and not admin.is_admin():
        if admin.relaunch_as_admin():
            return
        util.log("用户拒绝了提权请求，将以普通权限运行", "WARN")

    util.log("WinOpt 启动，管理员权限：%s" % admin.is_admin())

    enable_dpi_awareness()
    enable_high_res_timer()
    from winopt.ui.main import App
    app = App(is_admin=admin.is_admin())
    try:
        app.mainloop()
    finally:
        disable_high_res_timer()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        _fatal("启动出错：\n%s" % traceback.format_exc())
