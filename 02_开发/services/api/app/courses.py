# -*- coding: utf-8 -*-
"""课程上下文：一门课 = 一个飞书 base。

- 课程注册表存在本地库 course 表，base_token 与 9 张表 ID 都在库里，代码不再写死；
- 每个请求通过 ?course= 选择课程，用 contextvar 传递，避免并发请求串课；
- 没设上下文时用默认课程（旧库《路由交换技术》），保证老调用点行为不变。
"""

from __future__ import annotations

import contextvars
import time

from app import store

DEFAULT_ID = "rs-2026f"

# 九个逻辑表对应的键（本地库 tables JSON 与前端课程管理弹窗共用同一套键）
KEYS = ("stu", "classroom", "practice", "att_sum", "att_sess", "att_bad",
        "proj", "progress", "taskplan")

SEED = [
    {
        "id": "rs-2026f", "name": "路由交换技术", "term_id": "2026-2027-1",
        "term_name": "2026—2027 上", "base_token": "YOUR_BASE_TOKEN",
        "tables": {"stu": "YOUR_TABLE_ID", "classroom": "YOUR_TABLE_ID",
                   "practice": "YOUR_TABLE_ID", "att_sum": "YOUR_TABLE_ID",
                   "att_sess": "YOUR_TABLE_ID", "att_bad": "YOUR_TABLE_ID",
                   "proj": "YOUR_TABLE_ID", "progress": "YOUR_TABLE_ID",
                   "taskplan": "YOUR_TABLE_ID", "gongjia": "YOUR_TABLE_ID"},
        "classes": ["计网25级01班", "计网25级02班", "计网25级60班", "计应25级01班"],
        "enabled": True, "sort": 1,
    },
    {
        "id": "sra-2026f", "name": "交换路由技术应用", "term_id": "2026-2027-1",
        "term_name": "2026—2027 上", "base_token": "YOUR_BASE_TOKEN",
        "tables": {"stu": "YOUR_TABLE_ID", "classroom": "YOUR_TABLE_ID",
                   "practice": "YOUR_TABLE_ID", "att_sum": "YOUR_TABLE_ID",
                   "att_sess": "YOUR_TABLE_ID", "att_bad": "YOUR_TABLE_ID",
                   "proj": "YOUR_TABLE_ID", "progress": "YOUR_TABLE_ID",
                   "taskplan": "YOUR_TABLE_ID"},
        "classes": ["计网25级02班", "计网25级60班"],
        "enabled": True, "sort": 2,
    },
]

_current: contextvars.ContextVar[str] = contextvars.ContextVar("course_id", default="")
_cache: dict = {"at": 0.0, "items": None}
_TTL = 5.0


def ensure_seed() -> None:
    """首次启动把两门课写进注册表；已有记录不覆盖。"""
    if not store.course_all():
        for c in SEED:
            store.course_save(c)


def clear_cache() -> None:
    _cache.update(at=0.0, items=None)


def all(enabled_only: bool = False) -> list[dict]:
    now = time.time()
    if _cache["items"] is None or now - _cache["at"] > _TTL:
        _cache.update(at=now, items=store.course_all())
    items = _cache["items"]
    return [c for c in items if c.get("enabled")] if enabled_only else items


def get(cid: str = "") -> dict:
    """取课程；找不到或注册表为空时回落到默认课程，绝不让调用方拿到空 base。"""
    cid = (cid or "").strip()
    if cid:
        hit = next((c for c in all() if c["id"] == cid), None)
        if hit:
            return hit
    hit = next((c for c in all() if c["id"] == DEFAULT_ID), None)
    if hit:
        return hit
    return SEED[0]


def use(cid: str) -> contextvars.Token:
    """请求级切换课程，配合 reset(token) 使用。"""
    return _current.set((cid or "").strip())


def reset(token: contextvars.Token) -> None:
    try:
        _current.reset(token)
    except (ValueError, LookupError):
        _current.set("")


def current_id() -> str:
    cid = _current.get() or ""
    if cid:
        return cid
    items = all(enabled_only=True) or all()
    return items[0]["id"] if items else DEFAULT_ID


def current() -> dict:
    return get(current_id())


def base_token(cid: str = "") -> str:
    return (get(cid).get("base_token") or "") if cid else (current().get("base_token") or "")


def table(key: str, cid: str = "") -> str:
    c = get(cid) if cid else current()
    return (c.get("tables") or {}).get(key) or ""
