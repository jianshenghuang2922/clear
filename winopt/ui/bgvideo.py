# -*- coding: utf-8 -*-
"""背景视频层：循环播放预先生成的帧序列。

帧序列由 build_assets.py 从视频中截取「首末重合」的循环片段生成，
因此首尾衔接无缝。这里只负责按画布尺寸等比裁剪并刷新到各个画布。

性能设计（关键）：
1. 解码 / 缩放 / 裁剪全部放到后台线程。Pillow 在这些操作期间会释放 GIL，
   所以主线程不会被卡住。
2. 每帧只解码一次、只缩放一次：按所有画布所需的最大比例缩放到一张中间图，
   各画布再从中间图上裁切，避免重复计算。
3. PhotoImage 复用 .paste()，不每帧新建 Tk 图像对象（8.7ms → 1.4ms）。
4. 自适应节流：上一帧还没算完就跳过，绝不阻塞 UI 线程。
5. 有后台任务在执行时自动降帧，把 CPU 让给扫描/清理。
"""
import io
import json
import os
import queue
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from PIL import Image, ImageTk

_STOP = object()


def asset_dir():
    """兼容 PyInstaller 打包后的资源路径。"""
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    else:
        base = os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))))
    return os.path.join(base, "assets", "bg")


class BackgroundVideo:
    def __init__(self, app):
        self.app = app
        self.dir = asset_dir()
        self.paths = []
        self.fps = 24
        self.targets = []          # [(canvas, item_id)]
        self.photos = {}           # id(canvas) -> PhotoImage
        self.index = 0
        self.enabled = True
        self.running = False
        self._fh = None            # 资源包文件句柄（blob 模式）
        self._offsets = []
        self._io_lock = threading.Lock()

        self._jobs = queue.Queue(maxsize=2)
        self._results = queue.Queue()
        self._worker = None
        self._pool = ThreadPoolExecutor(max_workers=4,
                                        thread_name_prefix="bg-tile")
        self._pending = 0
        self._submit_at = 0.0
        self._ticking = False
        self._dbg = os.environ.get("WINOPT_DEBUG_FPS") == "1"
        self._frames = 0
        self._dbg_apply = 0.0
        self._dbg_work = 0.0
        self._dbg_at = time.time()
        self._cap = self.fps
        self._load()

    def _load(self):
        if not os.path.isdir(self.dir):
            return
        meta_path = os.path.join(self.dir, "meta.json")
        meta = {}
        if os.path.exists(meta_path):
            try:
                with open(meta_path, "r", encoding="utf-8") as f:
                    meta = json.load(f) or {}
                self.fps = int(meta.get("fps", 24)) or 24
            except Exception:
                meta = {}

        # 优先用单文件资源包：400 张图要 open 400 次，打包成 exe 后每次启动
        # 都要解压并打开这么多文件；一个 blob 只需 1 次 open，还能顺序读。
        blob_name = meta.get("blob")
        offsets = meta.get("offsets") or []
        if blob_name and offsets:
            blob_path = os.path.join(self.dir, blob_name)
            try:
                self._fh = open(blob_path, "rb")
                self._offsets = [(int(a), int(b)) for a, b in offsets]
                self.paths = [blob_path] * len(self._offsets)
                return
            except Exception as e:
                self._fh = None
                self._offsets = []
                from .. import util
                util.log("背景资源包打开失败，回落到逐帧读取：%s" % e, "WARN")

        files = sorted(f for f in os.listdir(self.dir)
                       if f.startswith("bg_") and f.endswith(".jpg"))
        self.paths = [os.path.join(self.dir, f) for f in files]

    def _read_frame(self, idx):
        """取出第 idx 帧的字节流。资源包模式下只有一个文件句柄。

        seek+read 不是原子操作，加锁避免两个线程读到串帧。
        """
        if self._fh is not None and idx < len(self._offsets):
            off, size = self._offsets[idx]
            with self._io_lock:
                self._fh.seek(off)
                data = self._fh.read(size)
            return io.BytesIO(data)
        return self.paths[idx]

    @property
    def available(self):
        return bool(self.paths)

    # ------------------------------------------------------------ 目标管理
    def add_target(self, canvas, item_id):
        """登记一个需要背景的画布。

        所有画布共享「整窗一张图」：按各自在窗口中的位置从同一帧上切下来，
        所以侧边栏和内容区永远是同一帧、同一缩放、同一亮度，接缝处连续。
        """
        for c, _it in self.targets:
            if c is canvas:
                return
        self.targets.append((canvas, item_id))

    def remove_target(self, canvas):
        self.targets = [t for t in self.targets if t[0] is not canvas]
        self._drop_photo(canvas)

    def _drop_photo(self, canvas):
        """销毁画布上的大图。

        注意：Pillow 的 PhotoImage 析构时会执行 `image delete`，如果画布项还挂着
        这个名字，该项会变成空白。所以必须先解绑再释放，否则切页会闪黑一下。
        """
        cid = id(canvas)
        photo = self.photos.pop(cid, None)
        if photo is None:
            return
        try:
            for c, item in list(self.targets):
                if c is canvas:
                    canvas.itemconfigure(item, image="")
        except Exception:
            pass
        del photo

    # ------------------------------------------------------------ 播放控制
    def start(self):
        if not self.available or self.running:
            return
        self.running = True
        self._start_worker()
        self._ensure_ticking()

    def stop(self):
        self.running = False
        self._ticking = False
        try:
            self._jobs.put_nowait(_STOP)
        except queue.Full:
            pass

    def set_enabled(self, on):
        self.enabled = bool(on)
        if self.enabled:
            self._request_now()

    def _request_now(self):
        """立即请求一帧（用于刚打开开关 / 刚切页时不留黑）。"""
        self._pending = 0
        self._submit_at = 0.0
        if not self.running:
            self.running = True
            self._start_worker()
        self._ensure_ticking()

    def force_refresh(self):
        if self.paths:
            self._request_now()

    def _ensure_ticking(self):
        if not self._ticking:
            self._ticking = True
            self._tick()

    # ------------------------------------------------------------ 主线程循环
    def _tick(self):
        if not self.running:
            self._ticking = False
            return
        self._apply()

        now = time.perf_counter()
        cap = self.fps
        try:
            cap = min(cap, int(self.app.bg_fps_cap()))
        except Exception:
            pass
        self._cap = cap
        base = 1.0 / max(1, cap)
        if getattr(self.app, "busy", None):
            base = max(base, 1 / 8.0)          # 有任务在跑时降到 8fps

        # 流水线：允许后台提前算下一帧，主线程画当前帧，两者重叠。
        # _pending 是「已提交但还没贴图」的帧数，最多领先 1 帧。
        if self.enabled and self.paths and (now - self._submit_at) >= base:
            if self._pending and (now - self._submit_at) > 0.8:
                self._pending = 0                # 后台异常，强制恢复
            if self._pending < 2:
                self._submit()

        self.app.after(6, self._tick)

    def _submit(self):
        """收集所有可见画布在窗口中的位置，交给后台切成同一帧的不同切片。"""
        try:
            bx = self.app.winfo_rootx()
            by = self.app.winfo_rooty()
        except Exception:
            return
        specs = []
        for canvas, _item in list(self.targets):
            try:
                if not canvas.winfo_exists() or not canvas.winfo_viewable():
                    continue
                w, h = canvas.winfo_width(), canvas.winfo_height()
                if w < 10 or h < 10:
                    continue
                cx = canvas.winfo_rootx() - bx
                cy = canvas.winfo_rooty() - by
            except Exception:
                continue
            specs.append((id(canvas), cx, cy, w, h))
        if not specs:
            self._submit_at = time.perf_counter()
            return
        idx = self.index
        self.index = (self.index + 1) % len(self.paths)
        try:
            self._jobs.put_nowait((idx, specs))
        except queue.Full:
            return
        self._pending += 1
        self._submit_at = time.perf_counter()

    def _apply(self):
        out = None
        while True:
            try:
                out = self._results.get_nowait()
            except queue.Empty:
                break
            self._pending = max(0, self._pending - 1)
        if not out:
            return
        t0 = time.perf_counter() if self._dbg else 0.0
        if self._dbg:
            self._frames += 1
            now = time.time()
            if now - self._dbg_at >= 2.0:
                from .. import util
                util.log("背景帧率：%.1f fps（目标 %d，贴图 %.2f ms/帧，"
                         "后台 %.1f ms/帧）"
                         % (self._frames / (now - self._dbg_at),
                            getattr(self, "_cap", self.fps),
                            self._dbg_apply / max(1, self._frames),
                            self._dbg_work / max(1, self._frames)))
                self._frames = 0
                self._dbg_apply = 0.0
                self._dbg_work = 0.0
                self._dbg_at = now
        for canvas, item in list(self.targets):
            img = out.get(id(canvas))
            if img is None:
                continue
            try:
                if not canvas.winfo_exists():
                    continue
                photo = self.photos.get(id(canvas))
                if (photo is None or photo.width() != img.width
                        or photo.height() != img.height):
                    photo = ImageTk.PhotoImage(img)
                    self.photos[id(canvas)] = photo
                else:
                    photo.paste(img)
                canvas.itemconfigure(item, image=photo)
            except Exception:
                continue
        if self._dbg:
            self._dbg_apply += (time.perf_counter() - t0) * 1000

    # ------------------------------------------------------------ 后台线程
    def _start_worker(self):
        if self._worker is not None and self._worker.is_alive():
            return
        self._worker = threading.Thread(target=self._work, daemon=True,
                                        name="bg-video")
        self._worker.start()

    def _work(self):
        while True:
            job = self._jobs.get()
            if job is _STOP:
                break
            idx, specs = job
            t0 = time.perf_counter() if self._dbg else 0.0
            out = {}
            try:
                with Image.open(self._read_frame(idx)) as raw:
                    src = raw.convert("RGB")
                # 整窗虚拟尺寸：所有画布的外接矩形
                vw = max(s[1] + s[3] for s in specs)
                vh = max(s[2] + s[4] for s in specs)
                # 解码一次，各画布的切片并行做（Pillow 重采样时释放 GIL）
                futs = [self._pool.submit(self._one, src, s, vw, vh)
                        for s in specs]
                for f in futs:
                    try:
                        cid, img = f.result()
                    except Exception:
                        continue
                    out[cid] = img
            except Exception:
                out = {}
            if out:
                self._results.put(out)
            if self._dbg:
                self._dbg_work += (time.perf_counter() - t0) * 1000

    def _compose(self, idx, specs):
        """同步合成一帧（测试用；正式播放走后台线程）。"""
        try:
            with Image.open(self._read_frame(idx)) as raw:
                src = raw.convert("RGB")
        except Exception:
            return None
        vw = max(s[1] + s[3] for s in specs)
        vh = max(s[2] + s[4] for s in specs)
        out = {}
        for spec in specs:
            cid, img = self._one(src, spec, vw, vh)
            out[cid] = img
        return out

    @staticmethod
    def _one(src, spec, vw, vh):
        """从「整窗覆盖图」上切出某个画布的那一块。

        先按整窗尺寸算一次 cover 缩放，再按画布在窗口中的偏移取切片，
        因此相邻画布拼起来就是完整的一张图，不会有错位或亮度断层。
        """
        cid, cx, cy, w, h = spec
        iw, ih = src.size
        s = max(vw / iw, vh / ih)
        # 整窗覆盖图在源图坐标系里的左上角
        ox = (iw * s - vw) / 2.0
        oy = (ih * s - vh) / 2.0
        if abs(s - 1.0) < 1e-3 and (cx, cy, w, h) == (0, 0, iw, ih):
            return cid, src
        box = ((ox + cx) / s, (oy + cy) / s,
               (ox + cx + w) / s, (oy + cy + h) / s)
        # 夹到源图范围内，防止浮点误差导致越界
        box = (max(0.0, box[0]), max(0.0, box[1]),
               min(float(iw), box[2]), min(float(ih), box[3]))
        return cid, src.resize((w, h), Image.BILINEAR, box=box)
