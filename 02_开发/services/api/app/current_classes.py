# -*- coding: utf-8 -*-
"""当前学期班级/课程注册表：一切以学习通课表为准，配置只做兜底。

每学期课程都不同，所以课程名、班级号、课程号、人数都不能写死：
- 课程名取课表条目的 name（如「交换路由技术应用」），不再统一成「路由交换技术」；
- 班级名单取整学期课表里出现过的班级，新班号不会再因为不在配置里被跳过；
- 人数优先用兜底配置里的已知人数，其次按飞书「学生表」同班人数统计。
"""

from __future__ import annotations

import re
import threading
import time

from app.config import FALLBACK_CLASSES
from app.connectors import chaoxing, lark

_CACHE: dict = {"at": 0.0, "items": None}
_LOCK = threading.Lock()
_TTL = 600          # 10 分钟内复用，避免每次建签都打一次课表接口


def norm_class(name: str) -> str:
    """班名归一：25级计网02班 / 计网25级02班 → 计网02班。"""
    s = (name or "").replace(" ", "")
    s = re.sub(r"\d{2}级", "", s)
    return s


def classes(force: bool = False) -> list[dict]:
    """按当前学期课表返回班级注册表（同一 classId 一条）。"""
    now = time.time()
    with _LOCK:
        if not force and _CACHE["items"] is not None and now - _CACHE["at"] < _TTL:
            return _CACHE["items"]

        cfg = {str(c["classId"]): dict(c) for c in FALLBACK_CLASSES}
        counts: dict[str, int] = {}
        for r in (lark.roster() or {}).values():
            k = norm_class(r.get("cls"))
            counts[k] = counts.get(k, 0) + 1

        out: dict[str, dict] = {}
        lessons, _note = chaoxing.fetch_lessons()
        for it in lessons or []:
            cid = str(it.get("classId") or "")
            if not cid:
                continue
            base = cfg.get(cid, {})
            name = base.get("className") or it.get("className") or ""
            out[cid] = {
                "className": name,
                "classId": cid,
                "courseId": it.get("courseId") or base.get("courseId"),
                "fid": it.get("fid") or base.get("fid") or 40106,
                "students": base.get("students") or counts.get(norm_class(name), 0),
                "course": it.get("courseName") or base.get("course") or "",
            }
        for cid, c in cfg.items():
            out.setdefault(cid, c)

        items = list(out.values())
        _CACHE.update(at=now, items=items)
        return items


def clear_cache() -> None:
    with _LOCK:
        _CACHE.update(at=0.0, items=None)


def find(class_id: str) -> dict | None:
    cid = str(class_id or "")
    return next((c for c in classes() if c["classId"] == cid), None)


def course_for(cls_name: str) -> str:
    """按飞书/配置任一种班名写法反查课程名。"""
    k = norm_class(cls_name)
    for c in classes():
        if norm_class(c["className"]) == k:
            return c.get("course") or ""
    return ""
