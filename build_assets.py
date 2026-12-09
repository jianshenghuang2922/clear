# -*- coding: utf-8 -*-
"""生成背景动画素材。

从视频中找出「首末重合」的循环片段，重采样后压暗输出为帧序列，
供界面作为背景循环播放。

用法：
    python build_assets.py "D:\\素材图片\\待定3.mp4"
"""
import json
import os
import sys

import cv2
import numpy as np
from PIL import Image, ImageEnhance, ImageFilter

BASE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(BASE, "assets", "bg")

TARGET_W, TARGET_H = 1280, 800     # 背景输出尺寸（16:10）
OUT_FPS = 60                       # 与源视频一致，原速播放
BRIGHTNESS = 0.70                  # 压暗到 70%，保留原片色彩但让界面文字更稳
BLUR = 0                           # 不做模糊
JPEG_Q = 78


def find_loop(arr, min_len_ratio=0.5):
    """在帧序列中搜索首尾最相似的片段。返回 (start, end, diff)。"""
    total = len(arr)
    min_len = max(60, int(total * min_len_ratio))
    best = None
    for i in range(0, total - min_len):
        ds = np.array([float(np.mean(np.abs(arr[i] - arr[j])))
                       for j in range(i + min_len, total)])
        if ds.size == 0:
            continue
        k = int(np.argmin(ds))
        d = float(ds[k])
        if best is None or d < best[0]:
            best = (d, i, i + min_len + k)
    return best[1], best[2], best[0]


def cover_crop(img, w, h):
    """等比缩放并居中裁剪，铺满 w×h。"""
    iw, ih = img.size
    scale = max(w / iw, h / ih)
    nw, nh = max(w, int(round(iw * scale))), max(h, int(round(ih * scale)))
    img = img.resize((nw, nh), Image.LANCZOS)
    left = (nw - w) // 2
    top = (nh - h) // 2
    return img.crop((left, top, left + w, top + h))


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else r"D:\素材图片\待定3.mp4"
    if not os.path.exists(src):
        print("找不到视频：%s" % src)
        return 1

    cap = cv2.VideoCapture(src)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    frames = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        frames.append(f)
    cap.release()
    total = len(frames)
    if total < 30:
        print("视频帧数过少：%d" % total)
        return 1
    print("源视频：%d 帧，%.2f fps，%dx%d"
          % (total, fps, frames[0].shape[1], frames[0].shape[0]))

    # 用缩小灰度帧搜索循环点
    small = np.stack([
        cv2.cvtColor(cv2.resize(f, (96, 54)), cv2.COLOR_BGR2GRAY).astype(np.float32)
        for f in frames])
    start, end, diff = find_loop(small)
    seg_len = end - start
    print("循环片段：帧 %d → %d（%d 帧，%.2f 秒），首尾差异 %.3f"
          % (start, end, seg_len, seg_len / fps, diff))

    # 按时间重采样到目标帧率（不是简单跳帧，避免播放速度变快/变慢）
    seg_sec = seg_len / fps
    n_out = max(1, int(round(seg_sec * OUT_FPS)))
    picks = [min(end - 1, start + int(round(i * fps / OUT_FPS)))
             for i in range(n_out)]
    print("重采样：%.2f 秒 → %d 帧，播放帧率 %d fps"
          % (seg_sec, len(picks), OUT_FPS))

    os.makedirs(OUT_DIR, exist_ok=True)
    # 不再逐张删除旧帧：运行时优先读资源包，残留的 bg_*.jpg 会被忽略。
    # 需要清空时手动删 assets/bg 下的 bg_*.jpg 即可。

    # 帧数据直接进一个 blob：400 张图意味着 400 次 open，打包后每次启动都要
    # 解压并打开这么多文件；合成一个文件后只需 1 次 open，启动快很多。
    blob_path = os.path.join(OUT_DIR, "bg.bin")
    offsets = []
    with open(blob_path, "wb") as blob:
        for idx, fi in enumerate(picks):
            rgb = cv2.cvtColor(frames[fi], cv2.COLOR_BGR2RGB)
            img = Image.fromarray(rgb)
            img = cover_crop(img, TARGET_W, TARGET_H)
            if BLUR:
                img = img.filter(ImageFilter.GaussianBlur(BLUR))
            img = ImageEnhance.Brightness(img).enhance(BRIGHTNESS)
            import io
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=JPEG_Q)
            data = buf.getvalue()
            offsets.append((blob.tell(), len(data)))
            blob.write(data)
            if idx % 40 == 0:
                print("  生成 %d/%d" % (idx + 1, len(picks)))

    meta = {
        "count": len(picks),
        "fps": OUT_FPS,
        "width": TARGET_W,
        "height": TARGET_H,
        "source": os.path.basename(src),
        "loop_start_frame": start,
        "loop_end_frame": end,
        "loop_diff": round(diff, 3),
        "blob": "bg.bin",
        "offsets": offsets,
    }
    with open(os.path.join(OUT_DIR, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False)

    # 生成应用图标：取首帧人物区域（未压暗）
    try:
        icon_src = Image.fromarray(
            cv2.cvtColor(frames[picks[0]], cv2.COLOR_BGR2RGB))
        iw, ih = icon_src.size
        side = min(iw, ih)
        left = int(iw * 0.30)
        top = max(0, int(ih * 0.10))
        icon = icon_src.crop((left, top, left + int(side * 0.62),
                              top + int(side * 0.62)))
        icon = icon.resize((256, 256), Image.LANCZOS)
        ico_path = os.path.join(BASE, "assets", "winopt.ico")
        icon.save(ico_path, sizes=[(16, 16), (32, 32), (48, 48), (64, 64),
                                   (128, 128), (256, 256)])
        print("图标：%s" % ico_path)
    except Exception as e:
        print("图标生成失败（不影响使用）：%s" % e)

    size = os.path.getsize(blob_path)
    print("完成：%d 帧，%.1f MB → %s"
          % (len(picks), size / 1024 / 1024, blob_path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
