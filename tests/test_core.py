# -*- coding: utf-8 -*-
"""核心逻辑回归测试。

跑法：
    python -m unittest discover -s tests -v

这些用例覆盖的是「改坏了会静默出错」的部分：路径护栏、权限状态机、回滚记账、
舞台排版不变量、背景切片连续性、并行扫描与串行结果一致。
不需要管理员权限，也不会修改系统设置。
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

from winopt import auth, junk, rollback, util          # noqa: E402


class TempDataDir(unittest.TestCase):
    """把数据目录指到临时目录，测试不碰真实配置。"""

    def setUp(self):
        self._old_data = util.DATA_DIR
        self._old_rollback = util.ROLLBACK_FILE
        self.tmp = tempfile.mkdtemp(prefix="winopt-test-")
        util.DATA_DIR = self.tmp
        util.ROLLBACK_FILE = os.path.join(self.tmp, "rollback.json")
        rollback._cache = None

    def tearDown(self):
        util.DATA_DIR = self._old_data
        util.ROLLBACK_FILE = self._old_rollback
        rollback._cache = None
        shutil.rmtree(self.tmp, ignore_errors=True)


# ================================================================ 路径护栏
class TestPathGuard(unittest.TestCase):
    """清理路径必须精确命中白名单，绝不能因为参数错误删到系统目录。"""

    def setUp(self):
        self._old = list(util.ALLOWED_PATTERNS)
        util.ALLOWED_PATTERNS[:] = []

    def tearDown(self):
        util.ALLOWED_PATTERNS[:] = self._old

    def test_reject_drive_root(self):
        util.register_cleanup_patterns(["C:\\"])
        self.assertFalse(util.is_safe_cleanup_target("C:\\"))

    def test_reject_windows_dir(self):
        util.register_cleanup_patterns(["C:\\Windows\\*"])
        self.assertFalse(util.is_safe_cleanup_target("C:\\Windows"))
        self.assertFalse(util.is_safe_cleanup_target("C:\\Windows\\System32"))

    def test_reject_personal_docs(self):
        util.register_cleanup_patterns([r"C:\Users\*\Documents\*"])
        self.assertFalse(util.is_safe_cleanup_target(
            r"C:\Users\someone\Documents\论文"))

    def test_empty_whitelist_rejects_everything(self):
        self.assertFalse(util.is_safe_cleanup_target(
            os.path.join(tempfile.gettempdir(), "x")))

    def test_accept_registered_temp(self):
        tmp = tempfile.gettempdir()
        util.register_cleanup_patterns([os.path.join(tmp, "*")])
        self.assertTrue(util.is_safe_cleanup_target(os.path.join(tmp, "abc")))

    def test_trailing_garbage_rejected(self):
        tmp = tempfile.gettempdir()
        util.register_cleanup_patterns([os.path.join(tmp, "only-this")])
        self.assertFalse(util.is_safe_cleanup_target(
            os.path.join(tmp, "only-this-evil")))


# ================================================================ 目录统计
class TestDirSize(unittest.TestCase):
    def test_counts_all_files(self):
        tmp = tempfile.mkdtemp(prefix="winopt-size-")
        try:
            for i in range(5):
                with open(os.path.join(tmp, "f%d.bin" % i), "wb") as f:
                    f.write(b"x" * 1000)
            os.makedirs(os.path.join(tmp, "sub"))
            with open(os.path.join(tmp, "sub", "g.bin"), "wb") as f:
                f.write(b"y" * 500)
            total, count, ok = util.dir_size(tmp)
            self.assertTrue(ok)
            self.assertEqual(count, 6)
            self.assertEqual(total, 5500)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ================================================================ 权限状态机
class TestAuthState(TempDataDir):
    def test_mode_toggle(self):
        self.assertFalse(auth.mode_enabled())
        auth.set_mode(True)
        self.assertTrue(auth.mode_enabled())
        auth.set_mode(False)
        self.assertFalse(auth.mode_enabled())

    def test_unlock_flow(self):
        auth.set_mode(True)
        self.assertFalse(auth.unlocked())
        self.assertTrue(auth.is_locked())
        auth.mark_unlocked()
        self.assertTrue(auth.unlocked())
        self.assertFalse(auth.is_locked())
        auth.lock()
        self.assertTrue(auth.is_locked())

    def test_turning_off_clears_token(self):
        auth.set_mode(True)
        auth.mark_unlocked()
        auth.set_mode(False)
        self.assertFalse(auth.unlocked())

    def test_token_is_machine_bound(self):
        """伪造 perm.json 里的 token 不应通过（它不是明文口令）。"""
        auth.set_mode(True)
        with open(auth._path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        data["token"] = "forged"
        with open(auth._path(), "w", encoding="utf-8") as f:
            json.dump(data, f)
        self.assertFalse(auth.unlocked())

    def test_empty_password_rejected(self):
        self.assertFalse(auth.verify_windows(""))


# ================================================================ 回滚记账
class TestRollback(TempDataDir):
    def test_record_and_list(self):
        rid = rollback.record("registry", "测试项", {"type": "registry",
                                                    "ops": []})
        self.assertTrue(rid)
        self.assertEqual(len(rollback.all_records()), 1)
        self.assertEqual(rollback.all_records()[0]["title"], "测试项")

    def test_remove(self):
        rid = rollback.record("registry", "测试项", {"type": "registry",
                                                    "ops": []})
        self.assertTrue(rollback.remove(rid))
        self.assertEqual(rollback.all_records(), [])

    def test_undo_missing_record(self):
        ok, msg = rollback.undo("not-exist")
        self.assertFalse(ok)
        self.assertIn("不存在", msg)

    def test_persist_across_cache_reset(self):
        rollback.record("registry", "持久化", {"type": "registry", "ops": []})
        rollback._cache = None
        self.assertEqual(len(rollback.all_records()), 1)


# ================================================================ 并行扫描
class TestParallelScan(unittest.TestCase):
    """并行扫描必须和串行得到完全一样的结果，顺序也不能乱。"""

    def setUp(self):
        self._old_items = junk.ITEMS
        self.tmp = tempfile.mkdtemp(prefix="winopt-scan-")
        items = []
        for i in range(6):
            d = os.path.join(self.tmp, "d%d" % i)
            os.makedirs(d)
            with open(os.path.join(d, "a.bin"), "wb") as f:
                f.write(b"x" * (100 * (i + 1)))
            items.append(dict(id="t%d" % i, title="测试项 %d" % i,
                              kind="files", paths=[d], risk="safe",
                              default=True, desc="", group="测试"))
        junk.ITEMS = items

    def tearDown(self):
        junk.ITEMS = self._old_items
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_parallel_matches_serial(self):
        serial = junk.scan_all(workers=1)
        parallel = junk.scan_all(workers=4)
        self.assertEqual(list(serial), list(parallel))
        self.assertEqual([serial[k]["size"] for k in serial],
                         [parallel[k]["size"] for k in parallel])
        self.assertEqual(parallel["t3"]["size"], 400)

    def test_order_follows_items(self):
        res = junk.scan_all(workers=4)
        self.assertEqual(list(res), ["t%d" % i for i in range(6)])


# ================================================================ 舞台排版
class TestStageLayout(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        self.tk = tk
        self.root = tk.Tk()
        self.root.geometry("900x600")
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()

    def test_hold_defers_layout(self):
        from winopt.ui.widgets import Stage
        stage = Stage(self.root)
        stage.pack(fill="both", expand=True)
        self.root.update_idletasks()
        stage.hold()
        for i in range(5):
            stage.add(self.tk.Label(stage, text="行 %d" % i))
        # 批量添加期间不该产生排版（否则就是用户看到的"从上往下跳"）
        self.assertEqual(list(stage.canvas.coords(stage.items[0]["item"])),
                         [0.0, 0.0])
        stage.release()
        ys = [stage.canvas.coords(rec["item"])[1] for rec in stage.items]
        self.assertEqual(ys, sorted(ys))
        self.assertEqual(len(set(ys)), len(ys), "行位置不能重叠")

    def test_scrollregion_covers_content(self):
        from winopt.ui.widgets import Stage
        stage = Stage(self.root)
        stage.pack(fill="both", expand=True)
        self.root.update_idletasks()
        stage.hold()
        for i in range(20):
            stage.add(self.tk.Label(stage, text="行 %d" % i))
        stage.release()
        x0, y0, x1, y1 = [float(v) for v in
                          str(stage.canvas["scrollregion"]).split()]
        self.assertGreater(y1, y0)
        last_y = stage.canvas.coords(stage.items[-1]["item"])[1]
        self.assertGreater(y1, last_y)

    def test_clear_by_tag_keeps_static(self):
        from winopt.ui.widgets import Stage
        stage = Stage(self.root)
        stage.add(self.tk.Label(stage, text="静态"))
        stage.add(self.tk.Label(stage, text="动态"), tag="dyn")
        stage.clear("dyn")
        self.assertEqual(len(stage.items), 1)
        self.assertEqual(stage.items[0]["tag"], "static")


# ================================================================ 背景切片
class TestBackgroundSlice(unittest.TestCase):
    """侧栏与内容区必须来自同一帧的连续切片，否则接缝处会割裂。"""

    def _src(self, w=1280, h=800):
        from PIL import Image
        img = Image.new("RGB", (w, h))
        px = img.load()
        for y in range(h):
            for x in range(0, w, 8):
                c = (x * 255 // w, y * 255 // h, 128)
                for dx in range(8):
                    if x + dx < w:
                        px[x + dx, y] = c
        return img

    def test_sizes_match_canvas(self):
        from winopt.ui.bgvideo import BackgroundVideo
        src = self._src()
        specs = [(1, 0, 0, 324, 1133), (2, 324, 0, 1536, 1133)]
        out = {}
        for spec in specs:
            cid, img = BackgroundVideo._one(src, spec, 1860, 1133)
            out[cid] = img
        self.assertEqual(out[1].size, (324, 1133))
        self.assertEqual(out[2].size, (1536, 1133))

    def test_seam_is_continuous(self):
        from winopt.ui.bgvideo import BackgroundVideo
        src = self._src()
        _c1, left = BackgroundVideo._one(src, (1, 0, 0, 300, 400), 1200, 400)
        _c2, right = BackgroundVideo._one(src, (2, 300, 0, 900, 400), 1200, 400)
        # 左块最后一列与右块第一列应该来自相邻像素，差值极小
        diffs = []
        for y in range(0, 400, 37):
            a = left.getpixel((left.width - 1, y))
            b = right.getpixel((0, y))
            diffs.append(sum(abs(a[i] - b[i]) for i in range(3)))
        self.assertLess(max(diffs), 40, "接缝两侧颜色跳变过大")


if __name__ == "__main__":
    unittest.main(verbosity=2)
