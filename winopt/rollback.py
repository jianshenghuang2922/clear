# -*- coding: utf-8 -*-
"""回滚中心：所有修改先记账，可一键撤销。"""
import json
import os
import time
import threading

from . import util

_lock = threading.RLock()
_cache = None


def _load():
    global _cache
    if _cache is not None:
        return _cache
    util.ensure_dirs()
    if os.path.exists(util.ROLLBACK_FILE):
        try:
            with open(util.ROLLBACK_FILE, "r", encoding="utf-8") as f:
                _cache = json.load(f)
        except Exception:
            _cache = []
    else:
        _cache = []
    return _cache


def _save():
    with _lock:
        try:
            with open(util.ROLLBACK_FILE, "w", encoding="utf-8") as f:
                json.dump(_cache, f, ensure_ascii=False, indent=2)
        except Exception as e:
            util.log("回滚日志写入失败: %s" % e, "ERROR")


def record(kind, title, undo, detail=""):
    """undo: 一个 dict，描述如何撤销。返回记录 id。"""
    with _lock:
        data = _load()
        rid = "%s-%d" % (kind, int(time.time() * 1000))
        data.append({
            "id": rid,
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "kind": kind,
            "title": title,
            "detail": detail,
            "undo": undo,
        })
        _save()
        util.log("已记录可回滚操作: %s (%s)" % (title, kind))
        return rid


def all_records():
    with _lock:
        return list(_load())


def remove(rid):
    with _lock:
        data = _load()
        for i, r in enumerate(data):
            if r["id"] == rid:
                data.pop(i)
                _save()
                return True
    return False


def undo(rid):
    """执行撤销。返回 (ok, message)。"""
    with _lock:
        data = _load()
        rec = next((r for r in data if r["id"] == rid), None)
    if not rec:
        return False, "记录不存在"
    try:
        from . import optimize
        ok, msg = optimize.apply_undo(rec["undo"])
    except Exception as e:
        ok, msg = False, str(e)
    if ok:
        remove(rid)
        util.log("已撤销: %s -> %s" % (rec["title"], msg))
    else:
        util.log("撤销失败: %s -> %s" % (rec["title"], msg), "ERROR")
    return ok, msg
